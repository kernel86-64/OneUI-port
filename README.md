# One UI 9.5 Beta Port for Google Pixel 6 Pro (`raven`)

Port of **Samsung One UI 9.5 beta** (donor: Galaxy S26 `SM-S947B`, build `S947BXXU6ZZKN`, Android 17 QPR2 / SDK 37.2) on top of **Google Pixel 6 Pro (`raven`)** stock `CP3A.261005.002.A1` vendor/hardware + **`haru86hm-rel6`** custom Linux `6.1.177` kernel running in real **SELinux Enforcing (`enforce=1`)**.

Built using [`pixel-oneui9-port-kit`](https://github.com/Theimposter65/pixel-oneui9-port-kit) (baseline commit `1fac181751c9d4cbb7c41a322b2f424b8cd88b86`), adapted and verified on a physical Pixel 6 Pro (`raven`).

## Status (Verified on Physical Pixel 6 Pro)

| Subsystem | Status | Notes |
|---|---|---|
| Kernel | **Working** | **`haru86hm-rel6`** (`Linux 6.1.177-rel6-86hm`, non-KSU release) with `vendor.memtrack-default` restored in `raven-bootstrap.rc`; stock `6.1.162` also supported |
| Boot & SELinux | **Working** | Real **SELinux Enforcing (`enforce=1`)**, 0 SELinux AVC denials, 100% stock unpatched Samsung `init`, ~50 s boot |
| Display | **Working** | 120 Hz, native `1440×3120 (560 dpi)` ↔ `1080×2340 (420 dpi)` switching from Settings UI (resolution persists across reboots), stock Pixel 6 Pro rounded corners (`67/66`), 7.0 mm status bar, centered `@dp` camera cutout (`RavenDisplayOverlay.apk`), stock auto-brightness |
| AOD / DOZE | **Working** | LTPO Low-Power `LP: 1440x3120@10`, clean wake to `On@120` with no black screen |
| Tap to Wake | **Working** | `pixel_tap_to_wake` + `Proximity Gated Single Tap Gesture` under SELinux Enforcing |
| Goodix UDFPS | **Working** | Enrollment and unlock, dark lockscreen fixed (`LOCAL_HBM=1`, no `FP Maskview`), `RavenSystemUIPinOverlay.apk` RRO lifts PIN/pattern bouncer above the optical sensor |
| Cellular (Modem / pSIM) | **Working** | Network registration, LTE, mobile data, incoming/outgoing voice calls, `SIM card status` fully populated via dynamic `ril.ICC_TYPE0/1` sync from `gsm.sim.state` |
| VoLTE / IMS (`ShannonIms`) | **Prepared** | Stock Pixel `ShannonIms.apk` running in native `vendor_ims_app` domain, auto-bound to slot 0 on boot (requires carrier/SIM VoLTE support) |
| eSIM (`DSDS`) | **Working** | `persist.radio.multisim.config=dsds` baked in, stock `com.google.android.euicc` (`result=0, slotId=1`), `SimCardMgrActivity` opens cleanly; use Google eSIM UI below to add profiles |
| Wireless PowerShare | **Working** | Redirected to Pixel `/sys/class/power_supply/wireless/device/rtx` + live `ISehHealth` status (`rtx` / `is_rtx_connected`) |
| USB-C Moisture Detection | **Working** | Live `max77759` `contaminant_detection_status` polling bridged into `ISehHealth.batteryEvent` bit `0x1` |
| Battery Information | **Working** | Real Battery Health % (`charge_full / charge_full_design`), real cycle count (`batt_discharge_level`), and manufacture date (`HwParamBattQR`) populated in Settings → Battery Information |
| Developer Options | **Working** | Fixed crash, ANR, and 10 s open delay (`logd.logpersistd.enable=true`, `ro.boot.kg.bit=00`, `logpersistd_logging_prop` SELinux rule) |
| Wi-Fi & Hotspot | **Working** | 2.4 / 5 GHz, SoftAP (`wlan2`) concurrent with STA (`wlan0`) |
| Bluetooth | **Working** | A2DP (media playback) and HFP (headset voice calls) |
| Audio & Haptics | **Working** | Speakers, stereo mics (`bottom` + `back`), CS40L25 haptics with native `ISehVibrator` V5 → CS40L25 SEP translator (`raven_vibrator_ext.cpp`, `MOTOR_LINEAR_1030` / `prebakedHapticPattern`, multi-pulse looped ringtone/notification patterns + crisp UI primitives), raven-calibrated `situation_audio_policy_volumes_sec.xml` |
| Camera & EdgeTPU | **Working** | Stock Pixel Camera (`GoogleCamera`) + `PixelCameraServices` + 6 Pixel camera framework JARs preinstalled (Samsung Camera removed); photo, 60 fps video, ~0.9 s cold start, native DarwiNN TFLite EdgeTPU |
| NFC (`ST21NFC`) | **Working** | `RavenNfcOverlay` (disables `SecNfc` wait), ISO-DEP card read verified under Enforcing |
| GPS (`GNSS`) | **Ready** | All 4 Broadcom BCM4776 daemons (`lhd`, `gpsd`, `scd`, `hal_gnss`) active, dual-band L1+L5 |
| USB / MTP / ADB | **Working** | `sys.usb.configfs=2` (USB Gadget HAL), MTP out of the box; early-boot ADB stops automatically on `sys.boot_completed=1` unless USB debugging is enabled |
| `SSRM Warning` | **Fixed** | Suppressed in `WindowManagerService.relayoutWindow` (`View.GONE`, `alpha=0`, `dimAmount=0`), `SDHMS` stays alive, stock Pixel thermal protection preserved |
| Branding | **Configured** | Product display name set to `Pixel 6 Pro` (`SEC_FLOATING_FEATURE_SETTINGS_CONFIG_BRAND_NAME`) while preserving `SM-S947B` / `m2sxxx` for Samsung services |
| Recovery | **Working** | Hybrid `vendor_boot` v4: `haru86hm-rel6` DTB + `CP3A` `first_stage_ramdisk`/DLKM + **LineageOS 24.0 Recovery** |
| Google Play / GMS | **Working** | Google account sign-in and Play Store app installs |

> **Known Limitations**: `arm64`-only (`zygote64`, 32-bit apps are not supported); hardware attestation / Google Pay and Samsung Digital Key are not guaranteed on an unlocked bootloader.

## Repository Layout

- [`BUILD_GUIDE.md`](BUILD_GUIDE.md) — full step-by-step build instructions (for humans and AI agents), including reconstructing One UI 9.5 beta from One UI 9.0 + delta OTA.
- [`config/`](config/) — measured Pixel 6 Pro geometry (`raven.json`) and Slim LZ4HC debloat lists (`raven-slim-system.txt`, `raven-slim-product.txt`).
- [`patches/`](patches/) — framework/native patches (`android/`), SELinux Enforcing rules (`selinux/`), init scripts (`init/`), and sysconfig allowlists (`overlays/`).
- [`scripts/`](scripts/) — donor reconstruction, DEX 041 patching tools (`scripts/java/`), partition builders (`system`, `product`, `system_ext`, `vendor`, `vendor_boot`), and flashable ZIP packager.

## Adding an eSIM Profile

Samsung's built-in **SIM Manager → Add eSIM** button invokes Samsung's proprietary LPA UI (`LuiActivity`), which does not talk to the Pixel eUICC chip. Instead, launch the stock Google eSIM manager directly via ADB (or any Activity Launcher app on the device):

```bash
adb shell am start -n com.google.android.euicc/com.android.euicc.ui.settings.CurrentProfileListActivity
```

## Quick Start

Follow the complete step-by-step guide in **[`BUILD_GUIDE.md`](BUILD_GUIDE.md)**.
