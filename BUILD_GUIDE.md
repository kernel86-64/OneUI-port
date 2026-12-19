# Build & Flash Guide — One UI 1.1 for Samsung Galaxy Note 1 (`GT-N7000`)

This guide is written so either a human developer or an AI coding agent can reproduce the entire build (`out/oneui11-n7000-m3.zip` + `work/boot.img`) from scratch.

---

## 1. Prerequisites

### Host OS & Tools (Linux x86_64)
- `python3` (3.10+) with `fonttools` (`pip install fonttools`) for instantiating static weights from `OneUISans-VF.ttf`
- `curl`, `unzip`, `zip`, `openssl`, `brotli`, `simg2img`, `debugfs` (from `e2fsprogs`)
- **Android NDK** (tested with `r23b`+, providing `armv7a-linux-androideabi29-clang`)
- **Android SDK Build-Tools** (`aapt2` and `apksigner`) + Java (`java`)

Optional environment variables (auto-detected from `PATH` / `$ANDROID_HOME` / `$ANDROID_NDK_HOME` if omitted):
```bash
export NDK_CLANG=/path/to/armv7a-linux-androideabi29-clang
export AAPT2=/path/to/aapt2
export APKSIGNER=/path/to/apksigner        # or APKSIGNER_JAR=/path/to/apksigner.jar
export JAVA=/usr/bin/java
```

### Required Input ROM Archives (Not Committed to Git)
Place both ZIPs into `input/`:
1. **Base ROM:** `input/lineage-16.0-20210211-UNOFFICIAL-n7000.zip` (LineageOS 16.0 for `GT-N7000`, kernel `3.0.101-hikuii597`)
2. **Donor ROM:** `input/oneui11_ja3gxx_v4.0.zip` (`SM-J730FM` `J730FMXXU5CSEE` One UI 1.1 port for `ja3gxx`)

---

## 2. Extract Base & Donor ROMs

### 2.1 Extract Base (`lineage-16.0-20210211-UNOFFICIAL-n7000.zip`)
`build_hybrid.py` expects the extracted LineageOS 16.0 `/system` rootfs at `base/rootfs/` and the original `boot.img` at `base/zip/boot.img`:

```bash
mkdir -p base/zip base/rootfs
unzip -o input/lineage-16.0-20210211-UNOFFICIAL-n7000.zip -d base/zip/

# Decompress system.new.dat.br -> raw ext4 image -> extract to base/rootfs/
brotli -d base/zip/system.new.dat.br -o base/zip/system.new.dat
python3 scripts/sdat2img.py base/zip/system.transfer.list base/zip/system.new.dat base/system.img

# Mount read-only and copy preserving symlinks/permissions (or extract via debugfs/7z)
mkdir -p /tmp/n7000_base_mnt
sudo mount -o ro,loop base/system.img /tmp/n7000_base_mnt
sudo cp -a /tmp/n7000_base_mnt/system/. base/rootfs/
sudo chown -R "$(id -u):$(id -g)" base/rootfs/
sudo umount /tmp/n7000_base_mnt
```

### 2.2 Extract Donor (`oneui11_ja3gxx_v4.0.zip`)
`build_hybrid.py` expects the donor `/system` tree at `donor/extracted/system/` (and `donor/boot_unpacked/ramdisk/init.environ.rc` if repacking `boot.img`):

```bash
mkdir -p donor/extracted
unzip -o input/oneui11_ja3gxx_v4.0.zip -d donor/extracted/
```

---

## 3. Fetch Third-Party Dependencies

Downloads microG `GmsCore`, `Aurora Store`, `Aurora Services`, `F-Droid`, `jQuarks`, `Chromium 138.0.7204.63 ARM WebView` (via LineageOS Git LFS), and `OneUISans-VF.ttf` (instantiating 6 static Android 9 `Roboto-*.ttf` weights):

```bash
python3 scripts/fetch_deps.py
```

---

## 4. Compile Shims, Patch `libMali.so`, and Generate PureBlack Overlays

```bash
# 1. Compile all Cortex-A9 native shims into shims/out/
python3 scripts/build_shims.py

# 2. Patch Mali-400 libMali.so NULL deref guard (ColorFade sleep/wake stability)
python3 patches/mali_fix/patch_libmali.py

# 3. Generate all 37 PureBlack AMOLED RRO overlays + config_webview_packages.xml + GT-N7000 power_profile.xml
python3 patches/overlays/generate_pureblack_overlays.py
```

---

## 5. Build the Flashable ROM ZIP

```bash
python3 scripts/build_hybrid.py
```

Output: **`out/oneui11-n7000-m3.zip`** (~880 MiB).

Optional ELF linkage audit of the staged tree:
```bash
python3 scripts/check_elf.py
```

---

## 6. Repacking `boot.img` (Only Needed If Rebuilding Kernel/Ramdisk)

`build_hybrid.py` automatically packs `work/boot.img` into the flashable ZIP if present (or uses the base `boot.img` if not repacked). To repack the GT-N7000 LZMA `zImage` `boot.img` with the One UI `init.environ.rc` and early boot logger:

1. Unpack `base/zip/boot.img` (LZMA payload at `0x2344..0x7A2003`, embedded `boot.cpio` at `0x47C2C..0xCD2544`) into `base/boot_probe/`.
2. Unpack donor `boot.img` ramdisk into `donor/boot_unpacked/ramdisk/` so `donor/boot_unpacked/ramdisk/init.environ.rc` exists.
3. Run:
   ```bash
   python3 scripts/repack_boot.py
   ```
   This produces `work/boot.img` (<= 8 MiB, safe for the GT-N7000 `KERNEL` partition).

### Rebuilding `armv8_emu.ko` (Optional)
A prebuilt `patches/armv8_emu/armv8_emu.ko` (ARMv8-on-ARMv7 instruction emulator) and `patches/flash_drv/n7000_flash.ko` (MAX8997 5-level One UI torch brightness driver exposing `/sys/class/camera/flash/rear_flash`) matching the `lineage-16.0-20210211-UNOFFICIAL-n7000` kernel (`3.0.101-hikuii597-ge604934cd02`) are already included. Full source is in `patches/armv8_emu/` and `patches/flash_drv/` (`./patches/flash_drv/build.sh` rebuilds `n7000_flash.ko` with Clang).

---

## 7. Flashing on GT-N7000

> **Partition Requirement:** GT-N7000 stock `/system` is only 832 MiB — you **must** have a repartitioned PIT with at least **1.5–2.0 GiB `/system`** (standard for LineageOS 16.0 on `n7000`).

1. Flash `work/boot.img` to `KERNEL` and `work/clear_isorec.bin` to `RECOVERY` via Heimdall (`heimdall flash --KERNEL work/boot.img --RECOVERY work/clear_isorec.bin --no-reboot`), then boot into the **built-in Android 9 LineageOS 16.0 Recovery** (`Vol+ + Home + Power`).
2. If not already on a 2 GiB `/system` layout, sideload `release/Lanchon-REPIT-2GB-System-GT-N7000.zip` (`Apply update → Apply from ADB`), then run **Factory reset → Format data / factory reset**.
3. Flash **`out/oneui11-n7000-m3.zip`** (or `release/OneUI-1.1-Android9-GT-N7000-v1.0.zip`) via **Apply update → Apply from ADB** (`adb sideload out/oneui11-n7000-m3.zip`).
4. Reboot.
   - First boot after `Format Data` runs synchronous pre-UI Cortex-A9 AOT `speed` compilation for all 32 core UI, SetupWizard, resident background, telephony, messaging, store, browser, weather, and microG packages during the `"Starting Android / Optimizing app X of Y"` screen (~12–15 minutes), so the system is 100% compiled and lag-free before SetupWizard/Home appears. Subsequent cold boots take ~54 seconds.
   - Colors are native `RGBA_8888` from frame #1 of the 25 FPS boot animation via Exynos 4210 FIMD hardware `S3CFB_WIN_CONFIG` (`WIN_RGB_ORDER_REVERSE`).
   - On first boot completion, `n7000_postboot.sh` automatically applies 0.5x animations, haptic feedback, 1.5 s touchkey LED timeout, and disables `Device Care` (`com.samsung.android.lool`) and `EasyModeContactsWidget` by default (can be re-enabled via `pm enable`), while `init.samsung_n7000.rc` switches `mmcblk0` to the `row` scheduler and stops early `oneui_bootlog` disk writes.

---

## 8. Technical Notes for Maintainers / AI Agents

- **32-bit Android Bionic `RTLD_NEXT` is `((void *)-2)`**, not `-1` (`RTLD_DEFAULT`). Never change `RTLD_NEXT` in `shims/libwpa_bcmdhd_fix.c`.
- **Never delete `/system/framework/arm/boot*.oat` or `*.vdex`** — the donor boot classpath depends on them.
- **Never write `/sys/class/lcd/panel/lcd_power` from `lights.smdk4210.so`** — `gralloc.exynos4.so` manages `s6e8aa0` power via `FBIOBLANK`; racing `lcd_power` against `s3cfb`/MIPI-DSI suspend causes random screen-off hangs (SoD).
- **Never exceed 8 MiB** on `boot.img` / `KERNEL` or `RECOVERY` partitions on GT-N7000.
- **Audio pitch:** Donor Samsung `AudioFlinger` mixes at `48000 Hz` via `AudioEffectStage`; `patches/audio/audio_policy_configuration.xml` forces `48000 Hz` on `audio.primary.exynos4.so` to match 1:1.
- **`services.jar` patches:** See [`patches/sigspoof/PATCHES.md`](patches/sigspoof/PATCHES.md) for the exact 6 smali edits inside `patches/sigspoof/services.jar`.
