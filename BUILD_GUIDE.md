# Руководство по сборке One UI 9.5 Beta для Pixel 6 Pro (`raven`)

Эта инструкция рассчитана как на человека, так и на ИИ-агента. Все шаги, пути и SHA-256 контрольные суммы верифицированы на реальной сборке и физическом Pixel 6 Pro (`raven`, слот `_a`).

---

## 0. Требования к хосту и инструменты

- Linux x86_64 (желательно XFS или Btrfs с поддержкой reflink — экономит время и износ SSD при инкрементальных сборках EROFS).
- Свободное место на диске: **~40–50 ГБ** (исходные образы + распаковка + финальный `super`/ZIP).
- Установленные утилиты: `python3`, `git`, `adb`, `fastboot`, `lpmake`, `avbtool`, `lz4`, `debugfs`, `zip`, `gzip`, `aapt2`, `zipalign`, `apksigner`, JDK 17 (`tools/jdk17`), `smali`/`baksmali` (`tools/smali/`), Android NDK r23b (`tools/ndk/`), `mkfs.erofs` (`tools/pinned/mkfs.erofs`), `payload_dumper` (`tools/payload_dumper`).
- Клонируйте upstream-инструментарий рядом в корень репозитория:
  ```bash
  git clone https://github.com/Theimposter65/pixel-oneui9-port-kit.git
  git -C pixel-oneui9-port-kit checkout 1fac181751c9d4cbb7c41a322b2f424b8cd88b86
  ```
- Получите AOSP-инструменты (`secilc`, `checkvintf`):
  ```bash
  python3 scripts/fetch_aosp_tools.py
  ```

---

## 1. Получение и склейка донора One UI 9.5 Beta (`S947BXXU6ZZKN`)

One UI 9.5 beta для `SM-S947B` (Galaxy S26) распространяется как **A/B delta OTA** поверх полной прошивки One UI 9.0 **`S947BXXS6BZK1`**. Поэтому сначала нужно реконструировать полные образы `S947BXXU6ZZKN` из двух источников:

1. **Базовая прошивка One UI 9.0 (`SM-S947B`, `S947BXXS6BZK1`)**:
   - Скачайте полную прошивку `AP_S947BXXS6BZK1_...` / `CSC_OXM_S947BOXM6BZK1_...` (например, через `samloader`), распакуйте `super.img` и извлеките из него базовые `system.img`, `system_ext.img`, `product.img`, `vendor.img` в `inputs/samsung/S947BXXS6BZK1/`.
   - Ожидаемые SHA-256 базы `S947BXXS6BZK1`:
     - `system.img`: `1ff492547ab57db630ed2aa688b0c70a8db37904e119020caf7c8e087926a6f8` (`8946999296` Б)
     - `system_ext.img`: `c112f1a6a1958b8df9448214631f46ae55a41506110a7d40f041eba2e0693a11` (`167436288` Б)
     - `product.img`: `7e7099600d7dff81a2cd426298b0e2cddee61ab8c6859cc91999d6f9402add55` (`1647083520` Б)
     - `vendor.img`: `0172000476cdcf12df27985884d48a810a597fe55ad47439e7ceae5f44c4cde8` (`3471085568` Б)

2. **Дельта-OTA до One UI 9.5 beta (`S947BXXS6BZK1_S947BXXU6ZZKN.zip`)**:
   - Положите архив в `inputs/samsung/S947BXXS6BZK1_S947BXXU6ZZKN.zip` (`delta-qb-id=QB37445671`).
   - Ожидаемый SHA-256 OTA-архива: `1da554ac549ca774b3e29d5bc312638730ded980200167751e68ae5a682698a4` (`3507209371` Б).

3. **Реконструкция (склейка) `S947BXXU6ZZKN`**:
   ```bash
   python3 scripts/reconstruct_donor.py \
     --ota inputs/samsung/S947BXXS6BZK1_S947BXXU6ZZKN.zip \
     --ota-sha256 1da554ac549ca774b3e29d5bc312638730ded980200167751e68ae5a682698a4 \
     --base inputs/samsung/S947BXXS6BZK1 \
     --output inputs/samsung/S947BXXU6ZZKN
   ```
   Скрипт вызывает `payload_dumper --source-dir` и автоматически сверяет SHA-256 всех 4 исходных и 4 целевых образов против манифеста OTA:
   - `system.img`: `6162314a5ab31db98629ede65f8e462141ea5a26ef56f0286cde0c060675868c` (`8799166464` Б)
   - `system_ext.img`: `8f2e9b33ab19dc4f49f0ed028a5668737e324486f02d228fa6b10e67fcb7ac35` (`178634752` Б)
   - `product.img`: `25b8ddc7044be4ab9e82e372685d47925d03200e0db3c0737c34d7123e1eac44` (`1708912640` Б)
   - `vendor.img`: `c3bb39bb1850eacfd7bda0bd9282cd1506000115062a191c617af57a42fb45f8` (`3422400512` Б)

---

## 2. Стоковая база Pixel 6 Pro (`raven`)

1. Скачайте заводской образ Google Pixel 6 Pro (`raven`) **Android 17 QPR1 `CP3A.261005.002.A1`** и распакуйте в `inputs/google/raven-CP3A.261005.002.A1/` с помощью:
   ```bash
   python3 scripts/extract_google_factory.py
   ```
   Отсюда берутся: `boot.img`, `dtbo.img`, `vendor.img`, `vendor_dlkm.img`, `vendor_boot.img`, `vbmeta*.img`, а также родные компоненты из `system_ext.img`:
   - `EdgeTPU App Service` (`bin/hw/vendor.google.edgetpu_app_service@1.0-service`, `.rc`, VINTF manifest, `lib64/com.google.edgetpu_*.so`)
   - `ShannonIms` (`priv-app/ShannonIms/ShannonIms.apk` + `etc/permissions/com.shannon.imsservice.xml`)
2. (Для гибридного LineageOS Recovery) Положите `vendor_boot.img` от **LineageOS 24.0 (`raven`)** в `inputs/raven-installed-20261212/vendor_boot_a.img`.

---

## 3. Патчинг и сборка разделов

> **Важно про DEX 041**: в доноре One UI 9.5 (`S947BXXU6ZZKN`) `framework.jar` содержит 7 логических DEX 041 внутри одного ZIP-файла, а `services.jar` — 3. Не используйте утилиты, перезаписывающие только первый DEX! Все наши скрипты используют `scripts/java/DexRoundTrip.java` + `DexPatchAudit.java` с полной верификацией всех классов.

### 3.1. Подготовка базовых EROFS разделов (Slim LZ4HC) и VINTF
1. Перепакуйте донорские `system`, `product`, `system_ext` с добавлением 4 стоковых VINTF-матриц `raven`:
   - `scripts/repack_framework.py`
   - `scripts/prepare_raven_vintf.py`
   - `scripts/raven_slim.py` (деблоат по [`config/raven-slim-system.txt`](config/raven-slim-system.txt) и [`config/raven-slim-product.txt`](config/raven-slim-product.txt) со сжатием `lz4hc`, кластер 16 КБ — освобождает ~900 МиБ в группе `google_dynamic_partitions_a`).

### 3.2. Патчи `system_a` (`services.jar` + нативные бинари)
Цепочка патчей `services.jar` (каждый следующий строится поверх предыдущего):
1. `scripts/build_services_core.py` — базовые правки для `raven`.
2. `scripts/prepare_fingerprint_reset.py` + `scripts/prepare_raven_fod_geometry.py` + `scripts/build_udfps_bridge.py` + `scripts/prepare_udfps_wiring.py` — Goodix UDFPS (координаты `720, 2361`, радиус `142`, мост [`patches/android/RavenUdfpsPointerBridge.java`](patches/android/RavenUdfpsPointerBridge.java), `LOCAL_HBM=1` без `FP Maskview`).
3. `scripts/prepare_raven_vibration.py` + `scripts/scale_raven_ringtone_haptics.py` + `scripts/build_raven_vibrator.py` — виброотклик CS40L25, исправление падения `VibrationThread`/`StepSegment` и рингтонов.
4. `scripts/prepare_raven_display_res.py` — честное переключение `1440×3120 (560 dpi)` ↔ `1080×2340 (420 dpi)` из Настроек One UI.
5. `scripts/prepare_raven_ssrm_suppress.py` — подавление всплывающего окна `SSRM Warning` в `WindowManagerService.addWindow` и `relayoutWindow` (`View.GONE`, `alpha=0`, `dimAmount=0`, очистка `FLAG_DIM_BEHIND`), при сохранении живого `SDHMS` и родной термозащиты Pixel.

Нативные патчи и сервисы в `system_a`:
- `scripts/prepare_raven_keystore_rot.py` + `scripts/prepare_raven_keystore_attestation.py` — `keystore2` (`get_rot_value` и возврат `UNIMPLEMENTED` вместо `abort` при отсутствии `ISehKeyMintExtension`).
- `scripts/prepare_raven_vaultkeeper.py` + `scripts/prepare_raven_engmode.py` — быстрый возврат `-1` (<1 мс) при отсутствии Samsung `ISehVaultKeeper` / `ISehEngmode`.
- `scripts/prepare_raven_bluetooth.py`, `scripts/prepare_raven_telephony.py`, `scripts/prepare_raven_cameraserver.py`, `scripts/prepare_raven_features.py`.
- `pixel_tap_to_wake` из `pixel-oneui9-port-kit/compat/pixel-tap-to-wake/` (`/system/bin/pixel_tap_to_wake` + `.rc`).
- **`system/bin/init` остаётся 100% стоковым Samsung ZZKN (без патча permissive!)** — для реального SELinux Enforcing.

### 3.3. Патчи `vendor_a`
- `scripts/build_raven_vendor.py` + `scripts/build_raven_bootstrap_vendor.py` + `scripts/build_raven_extensions.py`:
  - База — стоковый `raven` `vendor.img` (`CP3A.261005.002.A1`).
  - Добавляются EROFS `fstab`, адаптеры `ISehHealth` / `ISehFingerprint` (с актуальными S26 AIDL-хешами), `ro.sf.init.lcd_density=560`, независимый сервис `vendor.raven.bootanim_ns`, 3 стоковых `_sec` audio XML, и bind-mount патчи `libvkmanager.so` / `libengmode.so`.
  - Отключаются 32-битные CAS/OMX сервисы (порт `arm64`-only).

### 3.4. Патчи `product_a`
- Устанавливается [`patches/init/raven-usb-debug.rc`](patches/init/raven-usb-debug.rc) в `/product/etc/init/raven-usb-debug.rc`:
  - **Не переопределяет `sys.usb.configfs`** (оставляет `2` из вендорного `init.gs101.usb.rc`), благодаря чему **MTP и ADB работают одновременно через USB Gadget HAL** из коробки.
- Авторизованный ключ ADB кладётся в `/product/etc/security/adb_keys` (симлинк `/adb_keys` сохраняется).

### 3.5. Патчи `system_ext_a` (EdgeTPU + NFC + ShannonIms + SELinux Enforcing)
1. **EdgeTPU App Service** (из стока `raven` `system_ext.img`) — быстрый старт Pixel Camera (~1.1 с) и нативный DarwiNN TFLite.
2. **NFC (`ST21NFC`)**: `scripts/prepare_raven_nfc_overlay.py` собирает подписанный статический RRO `RavenNfcOverlay.apk` (`bool/enable_oem_extension=false`) + [`patches/overlays/allowed-raven-nfc-overlay.xml`](patches/overlays/allowed-raven-nfc-overlay.xml).
3. **VoLTE / `ShannonIms` + eSIM**:
   - Извлеките `priv-app/ShannonIms/ShannonIms.apk` и `etc/permissions/com.shannon.imsservice.xml` из стокового `raven` `system_ext.img`.
   - Добавьте [`patches/overlays/raven-shannon-ims.xml`](patches/overlays/raven-shannon-ims.xml) в `etc/sysconfig/`.
   - Добавьте [`patches/init/raven-shannon-ims.rc`](patches/init/raven-shannon-ims.rc) в `etc/init/` (автопривязка `com.shannon.imsservice` на слот 0 и отключение только `com.samsung.euicc/.service.EuiccServiceImpl`, чтобы `EuiccConnector` использовал родной `com.google.android.euicc`, а «Диспетчер SIM-карт» не падал).
4. **SELinux Enforcing (`enforce=1`)**:
   ```bash
   python3 scripts/prepare_raven_sepolicy.py
   ```
   Применяет готовые проверенные дополнения из [`patches/selinux/`](patches/selinux/):
   - `raven-enforcing-additions.cil` — все правила для Enforcing (включая `vendor_ims_app` + `userfaultfd`, `init ↔ system_server` `BitTube` `fd/socket` для Tap to Wake, `edgetpu_app_service`, `cameraserver`, `SDHMS`, `SystemUI`, `SCPM`).
   - `raven-seapp-additions.txt` — 13 Samsung OEM UIDs (`5004..6011`, `isPrivApp=true`) + родной домен `vendor_ims_app` для `com.shannon.imsservice`.
   - `raven-service-contexts-additions.txt` — маппинг `com.google.edgetpu.IEdgeTpuAppService/default -> edgetpu_app_service`.
   - Автоматически проверяет сборку всей политики через `tools/aosp/secilc`.

---

## 4. Сборка гибридного `vendor_boot` с LineageOS 24.0 Recovery

```bash
python3 scripts/prepare_raven_vendor_boot.py
python3 scripts/prepare_raven_enforcing_boot.py
python3 scripts/prepare_raven_lineage_recovery_boot.py
```

Скрипт `prepare_raven_lineage_recovery_boot.py`:
- **Сохраняет byte-identical** из стокового `raven` `CP3A.261005.002.A1`: enforcing cmdline (без `enforcing=0` / `permissive`), DTB, bootconfig, фрагмент `[1] kind=3 (dlkm)` и весь `first_stage_ramdisk/` (с EROFS `fstab.gs101` / `fstab.gs101-fips`).
- **Встраивает** `LineageOS 24.0 Recovery` (UI, `recovery`, `minadbd`, `update_engine_sideload`, `fastbootd`) с пропатченным на `erofs` файлом `system/etc/recovery.fstab`.
- Переподписывает AVB footer (`--algorithm NONE`) и проверяет через `avbtool verify_image`.

---

## 5. Упаковка прошиваемого ZIP и прошивка

### Сборка прошиваемого ZIP (для LineageOS Recovery)
```bash
python3 scripts/package_raven_flashable_zip.py
```
Создаёт `out/release-raven-oneui95-beta-v1/OneUI-9.5-beta-raven-flashable.zip` + `SHA256SUMS.txt` + `manifest.json`:
- Внутри `lpmake` собирает `super.img` (`super=8531214336`, `group=8527020032`, слот `_a`), режет на чанки `images/super.partXX.gz` по 512 МиБ (без проблем с 4 ГБ лимитом `unzip`), и кладёт `vendor_boot.img`, `boot.img`, `dtbo.img`, `vbmeta.img`.
- `META-INF/com/google/android/update-binary` потоково стримит чанки прямо в `/dev/block/by-name/super` без распаковки в `/tmp`, затем шьёт `vendor_boot_a`, `boot_a`, `dtbo_a`, `vbmeta_a`.

### Прошивка через LineageOS Recovery
1. Убедитесь, что загрузчик разблокирован и активный слот — `a` (`fastboot getvar current-slot`).
2. Загрузитесь в LineageOS Recovery → `Apply Update` → `Apply from ADB`:
   ```bash
   adb sideload OneUI-9.5-beta-raven-flashable.zip
   ```
3. При чистой установке поверх другой ОС: `Factory reset` → `Format data/factory reset` → `Reboot system now`.

### Прошивка через `fastboot` / `fastbootd` (альтернатива)
```bash
# В bootloader:
fastboot --set-active=a
fastboot flash --disable-verity --disable-verification vbmeta_a out/boot/raven-vbmeta-debug-v1.img
fastboot flash boot_a inputs/google/raven-CP3A.261005.002.A1/boot.img
fastboot flash dtbo_a inputs/google/raven-CP3A.261005.002.A1/dtbo.img
fastboot flash vendor_boot_a out/boot/raven-vendor_boot-lineage-recovery-v1.img

# В fastbootd (fastboot reboot fastboot):
fastboot flash system_a out/repacked/system-raven-slim-enforcing-v7.img
fastboot flash system_ext_a out/repacked/system_ext-raven-shannon-v28.img
fastboot flash product_a out/repacked/product-raven-slim-mtp-v2.img
fastboot flash vendor_a out/vendor/raven-bootstrap-v4.img
fastboot flash vendor_dlkm_a inputs/google/raven-CP3A.261005.002.A1/vendor_dlkm.img
fastboot reboot
```

### Пост-установочная настройка DSDS (для eSIM)
Если eSIM нужен сразу:
```bash
adb root
adb shell setprop persist.radio.multisim.config dsds
adb reboot
```

---

## 6. Заметки для ИИ-агентов

- **Не запускайте** несколько тяжёлых сборок EROFS/`lpmake` параллельно — используйте `scripts/run_io_limited.py` и серийное выполнение.
- **Никогда не теряйте** `secilc`-проверку при изменении `patches/selinux/raven-enforcing-additions.cil`: ошибка компиляции политики приведёт к отказу загрузки в Enforcing.
- **Не меняйте** `ro.revision` на `0` ради скрытия `SSRM Warning` — это включает Exynos SIOP-таблицы в `SDHMS` и вызывает `NullPointerException` + `RescueParty` ребут. Используйте патч `WindowManagerService.relayoutWindow` (`scripts/prepare_raven_ssrm_suppress.py`).
- **Не отключайте целиком** `com.samsung.euicc` — «Диспетчеру SIM-карт» нужен его `ContentProvider`; отключайте только компонент `com.samsung.euicc/.service.EuiccServiceImpl`.
- Для отладки ядра на Tensor `pstore` не сохраняется; используйте `fastboot oem ramdump stage_file <kernel.log|RAMDUMP_MSG.txt>`.
