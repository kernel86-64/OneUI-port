# Samsung One UI 1.1 (Android 9.0 Pie) Port for Galaxy Note 1 (`GT-N7000`)

Hybrid port of **Samsung One UI 1.1 (Android 9.0 Pie)** onto the 2011 **Samsung Galaxy Note 1 (`GT-N7000` / `n7000`)** — Exynos 4210 dual-core Cortex-A9 (ARMv7-A 32-bit, **no ARMv8 instructions**), Mali-400 MP4 (GLES 2.0), 1 GB RAM (771 MiB usable).

- **Base (kernel 3.0.101, vendor HALs, Mali-400 EGL, Bionic/linker):** `lineage-16.0-20210211-UNOFFICIAL-n7000.zip`
- **Donor (One UI 1.1 userspace):** `oneui11_ja3gxx_v4.0.zip` (`SM-J730FM` `J730FMXXU5CSEE` port for `GT-I9500`)

---

## Working Hardware & Features (Verified Live on `GT-N7000`)

| Subsystem | Status | Implementation |
|---|---|---|
| **Cold boot & ARMv8 emulation** | Working (~65 s) | Out-of-tree kernel module [`patches/armv8_emu/armv8_emu.ko`](patches/armv8_emu/) traps/emulates ARMv8-A 32-bit instructions (`SDIV`/`UDIV`, `VRINT*`, `VCVT*`, `LDAEX`/`STLEX`, `SEVL`, etc.) on Cortex-A9 |
| **Display, Colors & Sleep/Wake** | Working | Base `hwcomposer.exynos4.so` (hardware `S3CFB_WIN_CONFIG` `WIN_RGB_ORDER` `RGBA_8888` DMA + `FBIOBLANK` power-down for all 15 kernel `fb_notifier` drivers + `CPU1` hotplug), Mali-400 NULL-buffer guard ([`patch_libmali.py`](patches/mali_fix/patch_libmali.py)), `pm_async=0` |
| **Wi-Fi (bcmdhd) + Internet** | Working | Donor `netd` + [`libnetd_sec_shim.c`](shims/libnetd_sec_shim.c) + [`libwpa_bcmdhd_fix.c`](shims/libwpa_bcmdhd_fix.c) (defers PTK `NEW_KEY`/`SET_KEY` until after EAPOL 4/4 TX) |
| **3G/HSDPA SIM, Voice & Mobile Data** | Working | [`libsecril_n7000_wrap.c`](shims/libsecril_n7000_wrap.c) wraps `libsecril-shim.so`: blocks crashing OEM SIM requests `10007..10011`, pads/sanitizes `SignalStrength` (`0x50` B + `signalBar` `0..4`), normalizes `DATA_REGISTRATION_STATE` |
| **Audio (Speaker, Earpiece, Mic, 48 kHz Ringtones)** | Working | [`audio_policy_configuration.xml`](patches/audio/audio_policy_configuration.xml) at 48 kHz (matches Samsung `AudioFlinger`), base `media_codecs*.xml`, authentic 2011 `Over_the_Horizon_2011.ogg` |
| **Camera & 5-Level Torch** | Working | `camera.provider@2.4` passthrough (`legacy/0`) + `FilterProvider` + [`n7000_flash.ko`](patches/flash_drv/n7000_flash.c) (`/sys/class/camera/flash/rear_flash` driving MAX8997 PMIC 16-step `15.6..250 mA` current DAC across all 5 One UI levels) |
| **Brightness 1:1 & Touchkey LEDs** | Working | Custom [`lights_n7000.c`](shims/lights_n7000.c) (`HMI` HAL) + `PowerManagerService` `DIRTY_USER_ACTIVITY` patch |
| **Vibrator & Haptics** | Working | `VibratorService.smali` direct sysfs `/sys/class/timed_output/vibrator/enable` |
| **Bluetooth & Proximity Sensor** | Working | Base HALs + `Telecom` earpiece routing |
| **PureBlack `#000000` AMOLED Theme** | Working | 37 static RRO overlays ([`generate_pureblack_overlays.py`](patches/overlays/generate_pureblack_overlays.py)) for all Samsung apps & `SystemUI` (3rd-party Material apps untouched) |
| **One UI 6.1 Sans Font** | Working | Static Android 9 `Roboto-*.ttf` weights instantiated from `OneUISans-VF.ttf` |
| **microG + Aurora Store + Aurora Services + F-Droid** | Working | Signature spoofing in `services.jar`, `AuroraServices` in `priv-app` with `INSTALL_PACKAGES`/`DELETE_PACKAGES` |
| **WebView & Browser** | Working | Chromium System WebView `138.0.7204.63` (`armeabi-v7a`, last release supporting Android 9 API 28) + `jQuarks` |
| **Wallpapers & Battery Profile** | Working | Galaxy A9 (2018) One UI 1.0 `wallpaper-res.apk` + GT-N7000 `2500 mAh` `power_profile.xml` |

---

## Repository Layout

```text
├── README.md                  # Project overview
├── BUILD_GUIDE.md             # Full step-by-step build & flash guide (for humans & AI agents)
├── PLAN.md                    # Original porting milestones & architecture notes
├── scripts/
│   ├── fetch_deps.py          # Downloads microG, Aurora Store/Services, F-Droid, jQuarks, WebView 138, OneUI Sans
│   ├── build_shims.py         # Compiles all Cortex-A9 native C shims into shims/out/
│   ├── build_hybrid.py        # Stages hybrid /system + /vendor and packs out/oneui11-n7000-m3.zip
│   ├── repack_boot.py         # Repacks GT-N7000 LZMA boot.img with One UI ramdisk + early boot logger
│   ├── check_elf.py           # Verifies ELF32/DT_NEEDED/symbol linkage across staged system
│   ├── inspect_zip.py         # Helper to inspect ROM archives
│   └── sdat2img.py            # Converts system.new.dat + transfer.list to raw ext4 image
├── shims/
│   ├── libnetd_sec_shim.c     # Stubs Samsung-specific netd symbols
│   ├── libwpa_bcmdhd_fix.c    # Defers nl80211 PTK install past EAPOL 4/4 for bcmdhd
│   ├── lights_n7000.c         # 1:1 ISecLight brightness + cypress-touchkey LED HAL
│   ├── memtrack_n7000.c       # Lightweight passthrough memtrack HAL 1.0
│   ├── libsecril_n7000_wrap.c # RIL wrapper (SIM, 3G/HSDPA data, signal bars, UBSan guard)
│   ├── libshim_oneui_gui.c    # libgui.so symbol shim
│   └── build_shim.py          # Builds libgui.so + renamed libgu0.so
└── patches/
    ├── armv8_emu/             # ARMv8-on-ARMv7 kernel emulator source + prebuilt .ko for LOS 16.0 kernel
    ├── audio/                 # 48 kHz audio_policy_configuration.xml + Over_the_Horizon_2011.ogg
    ├── aurora/                # privapp-permissions-com.aurora.services.xml
    ├── bootlog/               # Early boot logger service
    ├── flash_drv/             # MAX8997 5-level torch brightness kernel module (n7000_flash.c / .ko)
    ├── mali_fix/              # patch_libmali.py (Mali-400 ColorFade NULL deref fix)
    ├── overlays/              # generate_pureblack_overlays.py (37 PureBlack RROs + WebView + power_profile)
    ├── sigspoof/              # Patched services.jar + PATCHES.md
    └── wallpapers/            # Galaxy A9 (2018) One UI 1.0 wallpaper-res.apk
```

---

## Quick Start

See **[BUILD_GUIDE.md](BUILD_GUIDE.md)** for exact prerequisites, extraction steps for the base/donor ROMs, build commands, and TWRP/Heimdall flashing instructions.
