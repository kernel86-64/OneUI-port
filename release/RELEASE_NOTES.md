# [ROM][9.0][One UI 1.1][UNOFFICIAL] Samsung One UI 1.1 Port for Galaxy Note (`GT-N7000` / `n7000`) — v1.0

| Field | Details |
|---|---|
| **Device** | Samsung Galaxy Note (`GT-N7000` / `n7000`, 2011) |
| **SoC / Hardware** | Samsung Exynos 4210 (Dual-Core 1.4 GHz ARMv7-A Cortex-A9), Mali-400 MP4 (OpenGL ES 2.0), 1 GB RAM (771 MiB usable) |
| **Android / One UI Version** | Android 9.0 Pie (`PPR1.180610.011`) — Samsung One UI 1.1 |
| **Base Firmware / Kernel** | Unofficial LineageOS 16.0 (`20210211`, Linux `3.0.101-hikuii597-ge604934cd02`, non-Treble) |
| **Donor Firmware** | Samsung Galaxy J7 (2017) `SM-J730FM` (`J730FMXXU5CSEE`, `oneui11_ja3gxx_v4.0` 32-bit port) |
| **Release Status** | Unofficial / Enthusiast Release (`v1.0`) — SELinux Permissive |
| **Source & Build System** | [`kernel86-64/OneUI-port` (`n7000-1.1` branch)](https://github.com/kernel86-64/OneUI-port/tree/n7000-1.1) |

---

## Disclaimer

```text
Your warranty is long expired.
Flashing custom ROMs, custom kernels, and repartitioning eMMC (RePIT) carries inherent risk.
Back up your /efs partition (IMEI/NV data) and all personal data on internal storage before proceeding:
Lanchon RePIT wipes and reformats /system, /data, /preload, and internal /sdcard.
This project is an enthusiast hardware/software engineering port for a 2011 flagship and is provided "AS IS".
```

---

## Overview & Key Engineering Highlights

Running Samsung **One UI 1.1 (Android 9.0 Pie)** on the 2011 **Galaxy Note (`GT-N7000`)** required bridging an eight-year architectural gap across CPU ISA, GPU, modem, Wi-Fi, audio, power management, and PMIC drivers:

- **Kernel-Mode ARMv8-on-ARMv7 Instruction Emulator (`armv8_emu.ko`):** Donor One UI 1.1 binaries contain 32-bit ARMv8-A, VFPv4, and AdvSIMD instructions absent on Cortex-A9. A freestanding LKM hooks `register_undef_hook` to trap and emulate `SDIV`/`UDIV`, `VFMA`/`VFMS`/`VFNMA`/`VFNMS`, `VSEL`, `VMAXNM`/`VMINNM`, `VRINT{A,N,P,M,Z,R,X}`, and `VCVT{A,N,P,M}` in both ARM and Thumb-2 (including IT blocks).
- **Native Hardware `RGBA_8888` Scanout & Mali-400 Stability:** Uses Exynos 4210 FIMD hardware byte-order reversal (`S3CFB_WIN_CONFIG` `WIN_RGB_ORDER_REVERSE`) via `hwcomposer.exynos4.so` for zero-overhead accurate colors from frame #1 of the 25 FPS boot animation and properly colored screenshots, paired with a binary patch to `libMali.so` preventing `ColorFade` NULL-buffer dereference crashes.
- **Full Deep Sleep & `FBIOBLANK` Power Management:** Proper `HWC2On1Adapter` → `FBIOBLANK` (`FB_BLANK_POWERDOWN`) signaling suspends all 15 kernel `fb_notifier` drivers (AMOLED panel, touch panel, touchkeys, FIMD power domain, `bcmdhd` Wi-Fi filter) and hotplugs `CPU1` offline during screen-off sleep without Screen-of-Death (SoD) hangs or idle battery drain.
- **Custom Native HALs, RIL Wrapper & MAX8997 5-Level Torch LKM:** Purpose-built shims for `GT-N7000` modem (`libsecril-n7000.so`), `bcmdhd` WPA2 4-way handshake (`libwpa_bcmdhd_fix.so`), 1:1 panel & touchkey backlight (`lights.smdk4210.so`), `memtrack.smdk4210.so`, and a kernel module (`n7000_flash.ko`) driving the `MAX8997` PMIC 4-bit current DAC across all 5 brightness levels of One UI's Quick Settings torch slider.
- **Pre-UI First-Boot Cortex-A9 AOT `speed` Compilation:** `PackageManagerService` compiles 32 core UI, SetupWizard, telephony, messaging, resident, and store packages directly to Cortex-A9 native machine code during the initial *"Starting Android / Optimizing apps"* boot screen so the UI is responsive immediately upon unlock.

---

## Hardware & Feature Matrix

### What's Working (Tested & Verified on `GT-N7000`)
- **Boot & Stability:** Clean cold boot (~54 s after first-boot AOT), stable sleep/wake cycles, 512 MiB zRAM, `ROW` eMMC I/O scheduler.
- **Display & GPU:** 1280×800 WXGA Super AMOLED at native `RGBA_8888`, Mali-400 MP4 OpenGL ES 2.0 HWUI acceleration, screenshots/screen capture, 25 FPS `.qmg` boot/shutdown animations.
- **Touchscreen, S-Pen & Buttons:** Capacitive touchscreen (`mXT540E`), Wacom S-Pen digitizer input (`sec_e-pen`), hardware Home/Volume/Power buttons, capacitive Menu/Back keys with 1.5 s auto-off LED backlight and haptic feedback.
- **Telephony & Mobile Data (2G / 3G / HSDPA+):** SIM detection, PIN, IMEI/baseband reporting, 0–4 status bar signal bars, mobile data (`pdp0`), voice calls (earpiece, loudspeaker switch, microphone), USSD, SMS, and Samsung `*#0*#` hardware diagnostic codes.
- **Wi-Fi, Bluetooth & GNSS:** Wi-Fi 802.11a/b/g/n WPA/WPA2-PSK (`bcmdhd` PTK key-install timing race resolved), Bluetooth pairing/audio/file transfer, GPS/GLONASS positioning.
- **Audio & Media:** Loudspeaker, in-call earpiece, microphones, 48 kHz pitch-matched `AudioFlinger`/HAL routing (no slow/low-pitched audio), OMX video/audio decoding & encoding, authentic 2011 *Over the Horizon* ringtone.
- **Cameras & 5-Level Flashlight:** Rear 8 MP camera (photo, autofocus, flash, video recording), front 2 MP camera, and **5-level hardware torch brightness control** (`15.6` / `62.4` / `109.2` / `171.6` / `249.6 mA` via `MAX8997` PMIC) in the One UI Quick Settings panel.
- **Sensors & Charging:** Proximity sensor, ambient light sensor (auto-brightness + 1:1 manual slider), accelerometer, gyroscope, magnetometer, fuelgauge (`2500 mAh` `power_profile.xml`), online & offline charging.
- **One UI Experience & Preinstalled Apps:**
  - True `#000000` PureBlack AMOLED dark mode across 37 Samsung system packages & Quick Settings (third-party Material apps remain untouched)
  - One UI 6.1 Sans system font & Galaxy A9 (2018) One UI 1.0 wallpapers
  - Samsung Weather (`com.sec.android.daemonapp`)
  - **microG Services Core (`GmsCore`)** with signature spoofing enabled
  - **Aurora Store + privileged Aurora Services** (rootless background app installation) & **F-Droid**
  - **Android System WebView `138.0.7204.63`** (final Chromium WebView release supporting Android 9) & **jQuarks** browser

### Untested (Expected to Work, Not Physically Verified)
- **3.5 mm Wired Headphone Jack (`sec_jack`):** Kernel jack-detection driver, mixer paths, and 48 kHz audio policy routes from the LineageOS 16.0 base are intact and expected to work, **but have not been physically tested with wired 3.5 mm headphones/headsets**.
- **External microSD Card Slot (`mmcblk1`):** Kernel SDHCI/MMC driver, `vold` fstab rules, and `sdcardfs` support are intact from the LineageOS 16.0 base and expected to work, **but no physical microSD card was tested during bring-up**.

### What Does NOT Work
- **Samsung Knox / Secure Folder / Samsung Pay / Samsung Pass:** Stripped and permanently unsupported (`ro.config.knox=0`, custom kernel/bootloader, no modern TrustZone/VaultKeeper hardware).
- **Proprietary Google Play Services & Google Play Store:** Intentionally excluded in favor of **microG + Aurora Store**. Full Google Play Services exhausts the 771 MiB usable RAM budget, and the proprietary Play Store APK crashes microG on this target.
- **MHL / HDMI TV-Out & FM Radio:** Legacy proprietary Samsung Exynos 4 blobs are incompatible with Android 9. (Note: international `GT-N7000` hardware does not have NFC.)
- **SELinux Enforcing:** Kernel and userspace run in **SELinux Permissive** mode.

### Known Quirks & Hardware Limitations
1. **Mandatory 2 GiB `/system` Repartitioning (RePIT):** Stock `GT-N7000` `/system` (`FACTORYFS`) is only ~852 MiB, whereas One UI 1.1 requires ~1.46 GiB in `/system`. You **must** apply the included 2 GiB Lanchon RePIT package before flashing the ROM.
2. **First Boot Duration (~12–15 Minutes):** After a clean flash / `Format Data`, the device spends ~12–15 minutes on *"Starting Android / Optimizing app X of 121"* while `dex2oat` AOT-compiles 32 core system packages to native Cortex-A9 `speed`. Do not interrupt first boot. Normal reboots take **~54 seconds**.
3. **2011 Hardware Limits (771 MiB Usable RAM / Dual-Core Cortex-A9 / GLES 2.0):** Mali-400 MP4 is an OpenGL ES 2.0 GPU (apps/games requiring OpenGL ES 3.0+ or Vulkan cannot run), ARMv8 instructions are trapped in software via `armv8_emu.ko`, and heavy multitasking is constrained by 1 GB physical RAM. Samsung *Device Care* (`com.samsung.android.lool`) is installed but disabled by default on first boot to save ~48 MiB RAM (re-enable anytime with `adb shell pm enable com.samsung.android.lool`).
4. **In-Call Proximity Screen Behavior:** Covering the proximity sensor during a phone call dims the screen and blocks accidental touches via One UI `InCallUI` rather than cutting panel power completely.
5. **USB 3.x Host Controller Sensitivity:** Exynos 4210 Download Mode and Recovery USB gadgets can stall on certain modern xHCI USB 3.x ports during large transfers. If `heimdall` or `adb sideload` stalls at 0%, switch to a USB 2.0 port or connect through a USB 2.0 hub.

---

## Release Files & SHA-256 Checksums

| File | Purpose | Size | SHA-256 |
|---|---|---|---|
| **`OneUI-1.1-Android9-GT-N7000-v1.0.zip`** | Main flashable One UI 1.1 ROM (includes `/system`, `/vendor`, and `boot.img`) | 883 MiB | `a709d253561c5b2760342a1ae51cf639c63be9114e8668d14fa57c3deb54b17d` |
| **`UNZIP-ME_Lanchon-REPIT-2GB-System-GT-N7000.zip`** | **Unzip once on PC first!** Contains `lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip` (wrapped so GitHub does not mangle `=` and `+` in the filename, which Lanchon RePIT parses at runtime) | 806 KiB | `cc9694a2136dd051f8091adf2b6b776ae2ae1baa48478747adecc14a21727b2f` |
| *(inner RePIT zip after unzipping)* | `lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip` (`FACTORYFS=2 GiB`, `DATAFS=12.4 GiB` emulated storage, `UMS=8 MiB` ext4, `HIDDEN=8 MiB`) | 806 KiB | `25c76cf8eb92b2833f85dc512706f179be880aa8a77de745d297c13aef4e863f` |
| **`boot.img`** | Patched One UI 1.1 kernel (`3.0.101`) + ramdisk + embedded Android 9 LineageOS 16.0 Recovery (`KERNEL` / `mmcblk0p5`, for Heimdall) | 7.63 MiB | `362d089ede4cb0493b6b69635c71d363de98ed2a80fbbc18fccf08e8013dee62` |
| **`twrp-3.3.1-1-isorec-n7000.img`** | IsoRec TWRP 3.3.1-1 recovery image (`RECOVERY` / `mmcblk0p6`, required to run Lanchon RePIT via touch UI) | 5.68 MiB | `f6c5bb806b6e4e0754d5600f8c941a71fb3ffcb0b8cd1464bd1d06e4d1b57272` |
| **`OneUI-1.1-GT-N7000-Kernel-Odin.tar`** | Odin-flashable `.tar` (`AP`/`PDA` slot) wrapping `boot.img` as `zImage` for Windows users bootstrapping from Stock TouchWiz | 7.64 MiB | `3b0a53e2065122c91d06b5b2eb7be9e99be1ff045ca252e4070fca76a2c73df9` |
| **`boot_n7000-twrp-3.3.1-1-isorec.zip`** | Recovery-flashable IsoRec TWRP 3.3.1-1 + LOS 16.0 kernel bundle (useful for Odin users installing IsoRec TWRP onto `mmcblk0p6` from embedded recovery before running RePIT) | 13.8 MiB | `01373f64a4ad8b292c4dc15c1cb4262b1bf0c2e36dddd58a9e7227d91a9cf24f` |
| **`clear_isorec.bin`** | Optional 4 KiB zero image for `heimdall flash --RECOVERY clear_isorec.bin` to clear IsoRec `mmcblk0p6` and boot into the embedded Android 9 LineageOS Recovery (`adb sideload` friendly) | 4.0 KiB | `ad7facb2586fc6e966c004d7d1d16b024f5805ff7cb47c7a85dabd8b48892ca7` |
| **`SHA256SUMS.txt`** | Plain-text SHA-256 manifest for all release files | 818 B | — |

---

## Installation Instructions

### Step 0 — Unzip the RePIT Archive on Your Computer
Unzip **`UNZIP-ME_Lanchon-REPIT-2GB-System-GT-N7000.zip`** once on your PC to obtain:
```text
lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip
```
> **Important:** Keep that exact inner filename with `=` and `+` intact — Lanchon RePIT reads its partition parameters directly from its `.zip` filename.

---

### Step 1 — Bootstrap Kernel & IsoRec TWRP (Skip if You Already Have IsoRec TWRP + a 2 GiB `/system` Layout)

#### Option A: Using Heimdall (Linux / macOS / Windows)
1. Boot `GT-N7000` into **Download Mode** (`Vol- + Home + Power`, then `Vol+` to confirm).
2. Flash `boot.img` (`KERNEL`) and `twrp-3.3.1-1-isorec-n7000.img` (`RECOVERY`):
   ```bash
   heimdall flash --KERNEL boot.img --RECOVERY twrp-3.3.1-1-isorec-n7000.img --no-reboot
   ```
3. Hold `Power` (or re-insert the battery) and immediately hold **`Vol+ + Home + Power`** until **TWRP 3.3.1-1** appears.

#### Option B: Using Odin on Windows (Coming from Stock Firmware)
1. Boot into **Download Mode** (`Vol- + Home + Power` → `Vol+`).
2. In Odin, load **`OneUI-1.1-GT-N7000-Kernel-Odin.tar`** into **`AP`** (or **`PDA`**), uncheck *Auto Reboot*, and click **Start**.
3. Reboot directly into Recovery (**`Vol+ + Home + Power`**), which boots the embedded LineageOS Recovery, and flash **`boot_n7000-twrp-3.3.1-1-isorec.zip`** (via `Apply update` → `ADB sideload` or SD card), then *Reboot to Recovery* to enter **IsoRec TWRP 3.3.1-1**.

---

### Step 2 — Repartition eMMC to 2 GiB `/system` + Emulated Storage (One-Time Only)
> **Warning:** This wipes internal storage (`/sdcard`), `/data`, `/system`, and `/preload`. Back up `/efs` in TWRP first!

1. In **TWRP 3.3.1-1**, push or copy `lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip` to **`/tmp/`** (or place it on an external microSD card):
   ```bash
   adb push "lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip" /tmp/
   ```
2. In TWRP, tap **Install** → navigate to `/tmp` → flash `lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip`.
   *(If flashing from microSD, the first flash copies RePIT to `/tmp` and exits with instructions to flash it again from `/tmp` — simply tap Install from `/tmp` to execute repartitioning.)*
3. Once RePIT finishes (`2 GiB /system`, `12.4 GiB /data`), go to **Wipe** → **Format Data** → type `yes` (and wipe **Cache** / **Dalvik**).

---

### Step 3 — Flash One UI 1.1 (`OneUI-1.1-Android9-GT-N7000-v1.0.zip`)
1. In **TWRP** (via **Advanced → ADB Sideload** or from `/data` / microSD) — *or* in the embedded **LineageOS Recovery** (if you flashed `--RECOVERY clear_isorec.bin` for modern USB 3.0 `adb sideload` compatibility):
   ```bash
   adb sideload OneUI-1.1-Android9-GT-N7000-v1.0.zip
   ```
2. Tap **Reboot System**.
3. Wait **~12–15 minutes** on first boot while *"Starting Android / Optimizing app X of 121"* completes pre-UI Cortex-A9 AOT compilation. Subsequent boots take under a minute.

---

## Credits & Acknowledgments
- **hikuii / leewp14 / rINanDO & the LineageOS `galaxys2-common` / `n7000` maintainers** — Linux `3.0.101` Exynos 4210 kernel, hardware HALs, and IsoRec foundation
- **BlackBirdOS / `ja3gxx` One UI 1.1 porting team** — `SM-J730FM` 32-bit One UI 1.1 donor base
- **Lanchon** — IsoRec & Lanchon RePIT live repartitioning toolkit for Exynos 4210 devices
- **microG Team, Rahul Kumar Patel (Aurora Store / Services), F-Droid, oF2pks (jQuarks)** — open-source userspace ecosystem
- **kernel86-64** — `GT-N7000` One UI 1.1 hybrid port, `armv8_emu.ko`, `n7000_flash.ko`, native shims, `services.jar` patches, and PureBlack RRO suite
