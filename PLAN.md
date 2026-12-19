# Porting Architecture & Milestones — One UI 1.1 on Samsung Galaxy Note 1 (`GT-N7000`)

## 1. Objective & Strategy
- **Target OS:** Samsung One UI 1.1 (Android 9.0 Pie)
- **Base (kernel, vendor HALs, Mali-400 EGL, Bionic/linker):** LineageOS 16.0 for `GT-N7000` (`n7000`, Exynos 4210)
- **Donor (One UI 1.1 userspace):** `oneui11_ja3gxx_v4.0.zip` (`SM-J730FM` `J730FMXXU5CSEE` port for `GT-I9500`)
- **Build methodology:** Scripted, reproducible binary hybrid port (`scripts/build_hybrid.py`, `scripts/build_shims.py`, `scripts/fetch_deps.py`, `patches/overlays/generate_pureblack_overlays.py`).

## 2. GT-N7000 (`exynos4210`) Hardware Constraints
1. **CPU (Cortex-A9 ARMv7-A, 32-bit):**
   - Lacks ARMv8-A 32-bit instructions (`SDIV`/`UDIV`, `VRINT*`, `VCVT*`, `LDAEX`/`STLEX`, `SEVL`) used by donor binaries compiled for Cortex-A53/A15.
   - Solved via out-of-tree kernel module `patches/armv8_emu/armv8_emu.ko` using `register_undef_hook()` in Linux 3.0.101.
2. **GPU & Display (Mali-400 MP4 GLES 2.0 + `s3cfb` + `s6e8aa0` AMOLED):**
   - Base `/system/lib/hw/hwcomposer.exynos4.so` drives `s3cfb` via `S3CFB_WIN_CONFIG`, which natively programs Exynos 4210 FIMD hardware register `WIN_RGB_ORDER(win) = WIN_RGB_ORDER_REVERSE (0x800)` at `0x11c02020` for `HAL_PIXEL_FORMAT_RGBA_8888` from the very first frame (including bootanimation, zero GPU color-matrix overhead).
   - Mali-400 `libMali.so` crashes with NULL `ANativeWindowBuffer` during `ColorFade` EGL teardown → fixed via binary guard in `patches/mali_fix/patch_libmali.py`.
   - Base `/system/lib/hw/hwcomposer.exynos4.so` (adapted via `HWC2On1Adapter`) is mandatory so `SurfaceFlinger::setPowerMode` invokes `ioctl(fb0, FBIOBLANK, FB_BLANK_POWERDOWN)` — powering down `s6e8aa0`, `s3cfb`/MIPI-DSI, `mxt540e` touchscreen, `sec_touchkey`, `wacom_i2c`, `bcmdhd` suspend filters, and `pegasusq` `CPU1` hotplug before offline `PM_SUSPEND_MEM` cuts `VMIPI`/touchkey LDOs (`libhwc2onfbadapter.so`'s `setPowerMode` is a no-op). `lights.smdk4210.so` only writes `/sys/class/backlight/panel/brightness` and `/sys/class/sec/sec_touchkey/brightness`.
3. **Partitions & `/vendor`:**
   - No separate `/vendor` partition (`fstab.smdk4210` uses `/vendor -> /system/vendor`).
   - Requires repartitioned PIT with 1.5–2.0 GiB `/system` (e.g., via Lanchon REPIT).
4. **Memory (1 GB RAM / ~771 MiB usable):**
   - Configured with 512 MiB zRAM (`swappiness=100`, `page-cluster=0`), tuned LMK `minfree`, debloated Knox/Bixby/OMC, Device Care (`com.samsung.android.lool`) disabled by default, and responsive `pegasusq` tuning.

## 3. Completed Milestones
- **M1 (Boot & Graphics):** `repack_boot.py` LZMA `boot.img` repack, `armv8_emu.ko` auto-load, `libMali.so` ColorFade fix, native FIMD `WIN_RGB_ORDER` hardware `RGBA_8888` via `hwcomposer.exynos4.so`, `libgui.so` / `libgu0.so` shim.
- **M2 (Core Hardware & Connectivity):**
  - Wi-Fi `bcmdhd` + `netd` (`libnetd_sec_shim.so`, `libwpa_bcmdhd_fix.so` deferring PTK past EAPOL 4/4).
  - 3G/HSDPA SIM, voice & mobile data (`libsecril-n7000.so` wrapping `libsecril-shim.so`).
  - Audio (`audio_policy_configuration.xml` at 48 kHz, base `media_codecs*.xml`, Earpiece/Speaker/Proximity).
  - Camera HAL1 (`camera.provider@2.4` passthrough + `FilterProvider`), Bluetooth, Vibrator (sysfs), Brightness 1:1 & Touchkey LEDs.
- **M3 (UX Polish, PureBlack AMOLED & Ecosystem):**
  - 37 static PureBlack `#000000` RRO overlays covering all Samsung One UI apps & `SystemUI` (with `PackageManagerService` SystemUI overlay filter removed).
  - microG `GmsCore` + signature spoofing + `Aurora Store` + `Aurora Services` (`priv-app`) + `F-Droid`.
  - Chromium System WebView `138.0.7204.63` (`armeabi-v7a`) + `jQuarks` browser.
  - One UI 6.1 Sans font, Galaxy A9 (2018) One UI 1.0 `wallpaper-res.apk`, authentic 2011 `Over_the_Horizon_2011.ogg`, GT-N7000 `2500 mAh` `power_profile.xml`, and `pm_async=0` anti-SoD fix.
