# One UI 9.5 Beta Port for Google Pixel 6 Pro (`raven`)

Порт **Samsung One UI 9.5 beta** (донор: Galaxy S26 `SM-S947B`, сборка `S947BXXU6ZZKN`, Android 17 QPR2 / SDK 37.2) поверх стокового железа/вендора/ядра **Google Pixel 6 Pro (`raven`)** (`CP3A.261005.002.A1`, Android 17 QPR1 / SDK 37.1) в реальном **SELinux Enforcing (`enforce=1`)**.

Построено с опорой на инструментарий [`pixel-oneui9-port-kit`](https://github.com/Theimposter65/pixel-oneui9-port-kit) (базовая ревизия `1fac181751c9d4cbb7c41a322b2f424b8cd88b86`), адаптировано и верифицировано на физическом Pixel 6 Pro (`raven`).

## Статус (проверено на физическом Pixel 6 Pro)

| Подсистема | Статус | Примечание |
|---|---|---|
| Загрузка + SELinux | **Работает** | Реальный **SELinux Enforcing (`enforce=1`)**, 100% стоковый Samsung `init`, 0 крашей, старт ~45–54 с |
| Дисплей | **Работает** | 120 Гц, нативное переключение `1440×3120 (560 dpi)` ↔ `1080×2340 (420 dpi)` из Настроек, автояркость |
| AOD / DOZE | **Работает** | LTPO Low-Power `LP: 1440x3120@10`, выход в `On@120` без чёрного экрана |
| Tap to Wake | **Работает** | `pixel_tap_to_wake` + `Proximity Gated Single Tap Gesture` в SELinux Enforcing |
| Goodix UDFPS | **Работает** | Регистрация и разблокировка, фикс тёмного локскрина (`LOCAL_HBM=1`, без `FP Maskview`) |
| Связь (Модем / pSIM) | **Работает** | Регистрация в сети, LTE, мобильные данные, входящие/исходящие звонки |
| VoLTE / IMS (`ShannonIms`) | **Подготовлено** | Родной Pixel `ShannonIms.apk` в нативном домене `vendor_ims_app`, автопривязка на слот 0 при загрузке (зависит от поддержки VoLTE оператором/SIM) |
| eSIM (`DSDS`) | **Работает** | `persist.radio.multisim.config=dsds`, родной `com.google.android.euicc` (`result=0, slotId=1`), `SimCardMgrActivity` не падает |
| Wi-Fi & Hotspot | **Работает** | 2.4 / 5 ГГц, SoftAP (`wlan2`) одновременно со STA (`wlan0`) |
| Bluetooth | **Работает** | A2DP (музыка) и HFP (звонки через гарнитуру) |
| Звук и вибрация | **Работает** | Динамики, стерео-микрофоны (`bottom` + `back`), CS40L25 тактильный отклик и рингтоны без крашей |
| Камера + EdgeTPU | **Работает** | Pixel Camera: фото, 60 fps видео, холодный старт ~1.1 с, нативный DarwiNN TFLite EdgeTPU |
| NFC (`ST21NFC`) | **Работает** | `RavenNfcOverlay` (отключает ожидание `SecNfc`), подтверждено чтение ISO-DEP карты в Enforcing |
| GPS (`GNSS`) | **Готово** | Все 4 демона Broadcom BCM4776 (`lhd`, `gpsd`, `scd`, `hal_gnss`), L1+L5 |
| USB / MTP | **Работает** | `sys.usb.configfs=2` (USB Gadget HAL), MTP + ADB из коробки |
| `SSRM Warning` | **Исправлено** | Скрыт в `WindowManagerService.relayoutWindow` (`View.GONE`, `alpha=0`, `dimAmount=0`), `SDHMS` стабилен, родная термозащита Pixel сохранена |
| Recovery | **Работает** | Гибридный `vendor_boot` v4: стоковые `CP3A` `first_stage_ramdisk`/DTB/DLKM + **LineageOS 24.0 Recovery** |
| Google Play / GMS | **Работает** | Вход в аккаунт и установка приложений |

> **Ограничения**: сборка `arm64`-only (`zygote64`, 32-битные приложения не поддерживаются); аппаратная аттестация/Google Pay и Samsung Digital Key не гарантируются на разблокированном загрузчике.

## Структура репозитория

- [`BUILD_GUIDE.md`](BUILD_GUIDE.md) — полная пошаговая инструкция сборки (для человека и ИИ-агента), включая склейку One UI 9.5 beta из One UI 9.0 + delta OTA.
- [`config/`](config/) — измеренная геометрия `raven.json` и списки деблоата Slim LZ4HC (`raven-slim-system.txt`, `raven-slim-product.txt`).
- [`patches/`](patches/) — патчи фреймворка/нативных библиотек (`android/`), SELinux Enforcing (`selinux/`), init-скрипты (`init/`) и sysconfig allowlist (`overlays/`).
- [`scripts/`](scripts/) — все скрипты реконструкции донора, патчинга DEX 041 (`scripts/java/`), сборки разделов (`system`, `product`, `system_ext`, `vendor`, `vendor_boot`) и упаковки прошиваемого ZIP.

## Быстрый старт

См. подробную пошаговую инструкцию в **[`BUILD_GUIDE.md`](BUILD_GUIDE.md)**.
