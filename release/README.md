# Release Artifacts Directory (`release/`)

This directory holds all local release deliverables published on [GitHub Releases](https://github.com/kernel86-64/OneUI-port/releases):

- `OneUI-1.1-Android9-GT-N7000-v1.0.zip` — Main flashable One UI 1.1 ROM ZIP (reproducible via `python3 scripts/build_hybrid.py`).
- `UNZIP-ME_Lanchon-REPIT-2GB-System-GT-N7000.zip` — Outer archive preserving the exact `lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip` filename across web downloads.
- `lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip` — 2 GiB `/system` + 12.4 GiB `/data` emulated-storage Lanchon RePIT package for `GT-N7000`.
- `boot.img` — Patched One UI 1.1 kernel (`3.0.101`) + ramdisk + embedded Android 9 LineageOS 16.0 Recovery (`python3 scripts/repack_boot.py`).
- `twrp-3.3.1-1-isorec-n7000.img` — IsoRec TWRP 3.3.1-1 recovery image (`RECOVERY` / `mmcblk0p6`).
- `OneUI-1.1-GT-N7000-Kernel-Odin.tar` — Odin-flashable `.tar` (`zImage`) for bootstrapping from stock TouchWiz on Windows.
- `boot_n7000-twrp-3.3.1-1-isorec.zip` — Flashable IsoRec TWRP 3.3.1-1 + kernel bundle.
- `clear_isorec.bin` — 4 KiB zero image for `RECOVERY` (`mmcblk0p6`) to boot into the embedded Android 9 LineageOS Recovery inside `boot.img`.
- `SHA256SUMS.txt` — SHA-256 checksums for all release artifacts.
- `RELEASE_NOTES.md` — Full XDA-style release notes and installation guide.
