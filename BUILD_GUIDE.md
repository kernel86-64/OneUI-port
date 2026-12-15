# Build Guide: One UI 9.5 Beta for Pixel 6 Pro (`raven`)

This guide is written for both human builders and AI coding agents. All steps, file paths, and SHA-256 checksums have been verified on an actual build and physical Pixel 6 Pro (`raven`, slot `_a`).

---

## 0. Host Requirements & Tooling

- Linux x86_64 (XFS or Btrfs with reflink support is recommended to speed up incremental EROFS builds and reduce SSD wear).
- Free disk space: **~40–50 GB** (input firmware, extracted trees, repacked images, final `super`/ZIP).
- Required tools: `python3`, `git`, `adb`, `fastboot`, `lpmake`, `avbtool`, `lz4`, `debugfs`, `zip`, `gzip`, `aapt2`, `zipalign`, `apksigner`, JDK 17 (`tools/jdk17`), `smali`/`baksmali` (`tools/smali/`), Android NDK r23b (`tools/ndk/`), `mkfs.erofs` (`tools/pinned/mkfs.erofs`), `payload_dumper` (`tools/payload_dumper`).
- Clone the upstream port kit into the repository root:
  ```bash
  git clone https://github.com/Theimposter65/pixel-oneui9-port-kit.git
  git -C pixel-oneui9-port-kit checkout 1fac181751c9d4cbb7c41a322b2f424b8cd88b86
  ```
- Fetch AOSP policy/VINTF verification tools (`secilc`, `checkvintf`):
  ```bash
  python3 scripts/fetch_aosp_tools.py
  ```

---

## 1. Obtaining & Reconstructing the One UI 9.5 Beta Donor (`S947BXXU6ZZKN`)

One UI 9.5 beta for `SM-S947B` (Galaxy S26) is distributed as an **A/B delta OTA** on top of the full One UI 9.0 firmware **`S947BXXS6BZK1`**. You must first reconstruct the full `S947BXXU6ZZKN` partition images from both inputs:

1. **Base One UI 9.0 Firmware (`SM-S947B`, `S947BXXS6BZK1`)**:
   - Download the full `AP_S947BXXS6BZK1_...` / `CSC_OXM_S947BOXM6BZK1_...` firmware (e.g., via `samloader`), unpack `super.img`, and place the raw `system.img`, `system_ext.img`, `product.img`, and `vendor.img` into `inputs/samsung/S947BXXS6BZK1/`.
   - Expected base `S947BXXS6BZK1` SHA-256 hashes:
     - `system.img`: `1ff492547ab57db630ed2aa688b0c70a8db37904e119020caf7c8e087926a6f8` (`8946999296` bytes)
     - `system_ext.img`: `c112f1a6a1958b8df9448214631f46ae55a41506110a7d40f041eba2e0693a11` (`167436288` bytes)
     - `product.img`: `7e7099600d7dff81a2cd426298b0e2cddee61ab8c6859cc91999d6f9402add55` (`1647083520` bytes)
     - `vendor.img`: `0172000476cdcf12df27985884d48a810a597fe55ad47439e7ceae5f44c4cde8` (`3471085568` bytes)

2. **Delta OTA to One UI 9.5 Beta (`S947BXXS6BZK1_S947BXXU6ZZKN.zip`)**:
   - Place the OTA ZIP at `inputs/samsung/S947BXXS6BZK1_S947BXXU6ZZKN.zip` (`delta-qb-id=QB37445671`).
   - Expected OTA ZIP SHA-256: `1da554ac549ca774b3e29d5bc312638730ded980200167751e68ae5a682698a4` (`3507209371` bytes).

3. **Reconstruct `S947BXXU6ZZKN`**:
   ```bash
   python3 scripts/reconstruct_donor.py \
     --ota inputs/samsung/S947BXXS6BZK1_S947BXXU6ZZKN.zip \
     --ota-sha256 1da554ac549ca774b3e29d5bc312638730ded980200167751e68ae5a682698a4 \
     --base inputs/samsung/S947BXXS6BZK1 \
     --output inputs/samsung/S947BXXU6ZZKN
   ```
   The script runs `payload_dumper --source-dir` and verifies every source and target image against the OTA protobuf manifest:
   - `system.img`: `6162314a5ab31db98629ede65f8e462141ea5a26ef56f0286cde0c060675868c` (`8799166464` bytes)
   - `system_ext.img`: `8f2e9b33ab19dc4f49f0ed028a5668737e324486f02d228fa6b10e67fcb7ac35` (`178634752` bytes)
   - `product.img`: `25b8ddc7044be4ab9e82e372685d47925d03200e0db3c0737c34d7123e1eac44` (`1708912640` bytes)
   - `vendor.img`: `c3bb39bb1850eacfd7bda0bd9282cd1506000115062a191c617af57a42fb45f8` (`3422400512` bytes)

---

## 2. Stock Pixel 6 Pro (`raven`) Base

1. Download the Google Pixel 6 Pro (`raven`) factory image **Android 17 QPR1 `CP3A.261005.002.A1`** and extract it to `inputs/google/raven-CP3A.261005.002.A1/`:
   ```bash
   python3 scripts/extract_google_factory.py
   ```
   This provides `boot.img`, `dtbo.img`, `vendor.img`, `vendor_dlkm.img`, `vendor_boot.img`, `vbmeta*.img`, plus stock Pixel components extracted from `system_ext.img`:
   - `EdgeTPU App Service` (`bin/hw/vendor.google.edgetpu_app_service@1.0-service`, `.rc`, VINTF manifest, `lib64/com.google.edgetpu_*.so`)
   - `ShannonIms` (`priv-app/ShannonIms/ShannonIms.apk` + `etc/permissions/com.shannon.imsservice.xml`)
2. (For hybrid LineageOS Recovery) Place a **LineageOS 24.0 (`raven`)** `vendor_boot.img` at `inputs/raven-installed-20261212/vendor_boot_a.img`.

---

## 3. Patching & Building Partitions

> **Important (DEX 041 Multi-DEX Containers)**: In One UI 9.5 (`S947BXXU6ZZKN`), `framework.jar` packs 7 logical DEX 041 members inside one ZIP entry and `services.jar` packs 3. Do not use tools that only rewrite the first DEX member. All scripts here use `scripts/java/DexRoundTrip.java` + `DexPatchAudit.java` with full class verification.

### 3.1. Repack Base EROFS Images (Slim LZ4HC) & VINTF
Repack donor `system`, `product`, and `system_ext` with the 4 stock `raven` VINTF compatibility matrices:
- `scripts/repack_framework.py`
- `scripts/prepare_raven_vintf.py`
- `scripts/raven_slim.py` (debloats according to [`config/raven-slim-system.txt`](config/raven-slim-system.txt) and [`config/raven-slim-product.txt`](config/raven-slim-product.txt) with `lz4hc` compression, 16 KiB clusters — freeing ~900 MiB in `google_dynamic_partitions_a`).

### 3.2. `system_a` Patches (`services.jar` & Native Binaries)
Chained `services.jar` patches (each builds on top of the previous output JAR):
1. `scripts/build_services_core.py` — core framework adaptations for `raven`.
2. `scripts/prepare_fingerprint_reset.py`, `scripts/prepare_raven_fod_geometry.py`, `scripts/build_udfps_bridge.py`, `scripts/prepare_udfps_wiring.py` — Goodix UDFPS (`720, 2361`, radius `142`, [`patches/android/RavenUdfpsPointerBridge.java`](patches/android/RavenUdfpsPointerBridge.java), `LOCAL_HBM=1` eliminating `FP Maskview`).
3. `scripts/prepare_raven_vibration.py`, `scripts/scale_raven_ringtone_haptics.py`, `scripts/build_raven_vibrator.py` — CS40L25 haptics, `VibrationThread`/`StepSegment` crash fix, and ringtone vibration.
4. `scripts/prepare_raven_display_res.py` — native `1440×3120 (560 dpi)` ↔ `1080×2340 (420 dpi)` switching from One UI Settings.
5. `scripts/prepare_raven_ssrm_suppress.py` — suppresses the `SSRM Warning` dialog in `WindowManagerService.addWindow` and `relayoutWindow` (`View.GONE`, `alpha=0`, `dimAmount=0`, clears `FLAG_DIM_BEHIND`), keeping `SDHMS` alive and preserving stock Pixel thermal management.

Native binary patches and services in `system_a`:
- `scripts/prepare_raven_keystore_rot.py` + `scripts/prepare_raven_keystore_attestation.py` — `keystore2` (`get_rot_value` and returning `UNIMPLEMENTED` instead of aborting when `ISehKeyMintExtension` is absent).
- `scripts/prepare_raven_vaultkeeper.py` + `scripts/prepare_raven_engmode.py` — fast `-1` return (<1 ms) when Samsung `ISehVaultKeeper` / `ISehEngmode` HALs are absent.
- `scripts/prepare_raven_bluetooth.py`, `scripts/prepare_raven_telephony.py`, `scripts/prepare_raven_cameraserver.py`, `scripts/prepare_raven_features.py`.
- `pixel_tap_to_wake` from `pixel-oneui9-port-kit/compat/pixel-tap-to-wake/` (`/system/bin/pixel_tap_to_wake` + `.rc`).
- **Keep `system/bin/init` 100% stock unpatched Samsung ZZKN** for real SELinux Enforcing.

### 3.3. `vendor_a` Patches
- `scripts/build_raven_vendor.py`, `scripts/build_raven_bootstrap_vendor.py`, `scripts/build_raven_extensions.py`:
  - Base: stock `raven` `vendor.img` (`CP3A.261005.002.A1`).
  - Adds EROFS fstabs, `ISehHealth` / `ISehFingerprint` adapters (matching S26 AIDL hashes), `ro.sf.init.lcd_density=560`, independent `vendor.raven.bootanim_ns`, 3 stock `_sec` audio XMLs, and bind-mounted `libvkmanager.so` / `libengmode.so`.
  - Disables 32-bit CAS/OMX services (`arm64`-only port).

### 3.4. `product_a` Patches
- Install [`patches/init/raven-usb-debug.rc`](patches/init/raven-usb-debug.rc) to `/product/etc/init/raven-usb-debug.rc`:
  - **Does not override `sys.usb.configfs`** (preserves `2` from vendor `init.gs101.usb.rc`), allowing **MTP + ADB via Pixel USB Gadget HAL** out of the box.
- Place your authorized host ADB public key at `/product/etc/security/adb_keys` (preserve the `/adb_keys` symlink).

### 3.5. `system_ext_a` Patches (EdgeTPU + NFC + ShannonIms + SELinux Enforcing)
1. **EdgeTPU App Service** (from stock `raven` `system_ext.img`) — fast Pixel Camera cold start (~1.1 s) and native DarwiNN TFLite.
2. **NFC (`ST21NFC`)**: `scripts/prepare_raven_nfc_overlay.py` builds the signed static RRO `RavenNfcOverlay.apk` (`bool/enable_oem_extension=false`) + [`patches/overlays/allowed-raven-nfc-overlay.xml`](patches/overlays/allowed-raven-nfc-overlay.xml).
3. **VoLTE / `ShannonIms` & eSIM**:
   - Extract `priv-app/ShannonIms/ShannonIms.apk` and `etc/permissions/com.shannon.imsservice.xml` from stock `raven` `system_ext.img`.
   - Add [`patches/overlays/raven-shannon-ims.xml`](patches/overlays/raven-shannon-ims.xml) to `etc/sysconfig/`.
   - Add [`patches/init/raven-shannon-ims.rc`](patches/init/raven-shannon-ims.rc) to `etc/init/` (auto-binds `com.shannon.imsservice` on slot 0 and disables only `com.samsung.euicc/.service.EuiccServiceImpl` so `EuiccConnector` uses stock `com.google.android.euicc` while keeping Samsung's SIM Manager working).
4. **SELinux Enforcing (`enforce=1`)**:
   ```bash
   python3 scripts/prepare_raven_sepolicy.py
   ```
   Applies the curated rules in [`patches/selinux/`](patches/selinux/):
   - `raven-enforcing-additions.cil` — all enforcing rules (`vendor_ims_app` + `userfaultfd`, `init ↔ system_server` `BitTube` `fd/socket` for Tap to Wake, `edgetpu_app_service`, `cameraserver`, `SDHMS`, `SystemUI`, `SCPM`).
   - `raven-seapp-additions.txt` — 13 Samsung OEM UIDs (`5004..6011`, `isPrivApp=true`) + native `vendor_ims_app` domain for `com.shannon.imsservice`.
   - `raven-service-contexts-additions.txt` — maps `com.google.edgetpu.IEdgeTpuAppService/default` to `edgetpu_app_service`.
   - Offline-verifies the entire compiled policy with `tools/aosp/secilc`.

---

## 4. Building Hybrid `vendor_boot` with LineageOS 24.0 Recovery

```bash
python3 scripts/prepare_raven_vendor_boot.py
python3 scripts/prepare_raven_enforcing_boot.py
python3 scripts/prepare_raven_lineage_recovery_boot.py
```

`prepare_raven_lineage_recovery_boot.py`:
- **Preserves byte-identical** from stock `raven` `CP3A.261005.002.A1`: enforcing kernel cmdline (no `enforcing=0` / `permissive`), DTB, bootconfig, `[1] kind=3 (dlkm)` fragment, and the entire `first_stage_ramdisk/` (with EROFS `fstab.gs101` / `fstab.gs101-fips`).
- **Embeds** **LineageOS 24.0 Recovery** (UI, `recovery`, `minadbd`, `update_engine_sideload`, `fastbootd`) with `system/etc/recovery.fstab` patched to `erofs`.
- Adds a fresh unsigned AVB footer (`--algorithm NONE`) and verifies with `avbtool verify_image`.

---

## 5. Packaging & Flashing

### Build Flashable ZIP (for LineageOS Recovery)
```bash
python3 scripts/package_raven_flashable_zip.py
```
Outputs `out/release-raven-oneui95-beta-v1/OneUI-9.5-beta-raven-flashable.zip`, `SHA256SUMS.txt`, and `manifest.json`:
- Builds `super.img` via `lpmake` (`super=8531214336`, `group=8527020032`, slot `_a`), splits it into 512 MiB gzip chunks (`images/super.part00.gz`..`partNN.gz` to avoid 4 GiB `unzip` limits), and bundles `vendor_boot.img`, `boot.img`, `dtbo.img`, `vbmeta.img`.
- `META-INF/com/google/android/update-binary` streams chunks directly into `/dev/block/by-name/super` without unpacking to `/tmp`, then writes `vendor_boot_a`, `boot_a`, `dtbo_a`, and `vbmeta_a`.

### Flash via LineageOS Recovery
1. Ensure the bootloader is unlocked and active slot is `a` (`fastboot getvar current-slot`).
2. Boot LineageOS Recovery → `Apply Update` → `Apply from ADB`:
   ```bash
   adb sideload OneUI-9.5-beta-raven-flashable.zip
   ```
3. On a clean install over another ROM: `Factory reset` → `Format data/factory reset` → `Reboot system now`.

### Flash via `fastboot` / `fastbootd` (Alternative)
```bash
# In bootloader:
fastboot --set-active=a
fastboot flash --disable-verity --disable-verification vbmeta_a out/boot/raven-vbmeta-debug-v1.img
fastboot flash boot_a inputs/google/raven-CP3A.261005.002.A1/boot.img
fastboot flash dtbo_a inputs/google/raven-CP3A.261005.002.A1/dtbo.img
fastboot flash vendor_boot_a out/boot/raven-vendor_boot-lineage-recovery-v1.img

# In fastbootd (fastboot reboot fastboot):
fastboot flash system_a out/repacked/system-raven-slim-enforcing-v7.img
fastboot flash system_ext_a out/repacked/system_ext-raven-shannon-v28.img
fastboot flash product_a out/repacked/product-raven-slim-mtp-v2.img
fastboot flash vendor_a out/vendor/raven-bootstrap-v4.img
fastboot flash vendor_dlkm_a inputs/google/raven-CP3A.261005.002.A1/vendor_dlkm.img
fastboot reboot
```

### Enable DSDS (for eSIM)
```bash
adb root
adb shell setprop persist.radio.multisim.config dsds
adb reboot
```

---

## 6. Notes for AI Agents

- **Run heavy EROFS/`lpmake` jobs serially** (use `scripts/run_io_limited.py` on SATA SSDs).
- **Never skip `secilc` validation** after modifying `patches/selinux/raven-enforcing-additions.cil`; a CIL compile error will prevent booting in Enforcing mode.
- **Do not set `ro.revision=0`** to silence `SSRM Warning` — doing so activates Exynos SIOP tables in `SDHMS` which throw `NullPointerException` (missing `ISehHyPer`) and trigger `RescueParty` warm reboots. Use the `WindowManagerService.relayoutWindow` patch (`scripts/prepare_raven_ssrm_suppress.py`) instead.
- **Do not disable the entire `com.samsung.euicc` package** — Samsung's `SimCardMgrActivity` queries its `ContentProvider`. Disable only `com.samsung.euicc/.service.EuiccServiceImpl`.
- On Tensor (`gs101`), `pstore` does not persist across crashes; use `fastboot oem ramdump stage_file <kernel.log|RAMDUMP_MSG.txt>` for kernel diagnostics.
