# Release Artifacts Directory (`release/`)

This directory holds all local release deliverables published on [GitHub Releases](https://github.com/kernel86-64/OneUI-port/releases/tag/n7000-oneui1.1-v1.0):

- `OneUI-1.1-Android9-GT-N7000-v1.0.zip` — Main flashable One UI 1.1 ROM ZIP (`python3 scripts/build_hybrid.py`).
- `Lanchon-REPIT-2GB-System-GT-N7000.zip` — 2 GiB `/system` + 12.4 GiB `/data` emulated-storage Lanchon RePIT package adapted for direct `adb sideload` in the built-in LineageOS 16.0 Recovery (`python3 scripts/build_repit.py`).
- `boot.img` — Patched One UI 1.1 kernel (`3.0.101`) + ramdisk + **built-in Android 9 LineageOS 16.0 Recovery** with root ADB and `sys.usb.ffs.aio_compat=1` (`python3 scripts/repack_boot.py`).
- `clear_isorec.bin` — 4 KiB zero image for `RECOVERY` (`mmcblk0p6`) so the device boots into the built-in Android 9 LineageOS 16.0 Recovery inside `boot.img`.
- `OneUI-1.1-GT-N7000-Kernel-Odin.tar` — Odin-flashable `.tar` (`zImage`) for bootstrapping from stock TouchWiz on Windows.
- `SHA256SUMS.txt` — SHA-256 checksums for all release artifacts.
- `RELEASE_NOTES.md` — Full XDA-style release notes and installation guide.
