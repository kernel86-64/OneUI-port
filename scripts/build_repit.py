#!/usr/bin/env python3
"""Build LineageOS-16.0-Recovery-compatible 2 GiB /system Lanchon RePIT ZIP for GT-N7000.

Adapts lanchon-repit-20170115 for the built-in Android 9 LineageOS 16.0 Recovery
embedded inside boot.img (POSIX /sbin/sh + adb sideload support):
  1. Embeds /tmp/flashize/repit-settings ('system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000')
     so direct 'adb sideload Lanchon-REPIT-2GB-System-GT-N7000.zip' works without relying on filename parsing.
  2. Replaces bash-only '${log::1}' and 'local rest=${@:2}' with POSIX sh equivalents.
  3. Bundles static ARMv7 busybox (sed, swapoff) via env/post-setup.
"""

from __future__ import annotations

import os
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_ZIP = os.path.join(
    ROOT,
    "out/lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000.zip",
)
BUSYBOX_BIN = os.path.join(ROOT, "base/boot_probe/busybox")
OUT_ZIP = os.path.join(ROOT, "release/Lanchon-REPIT-2GB-System-GT-N7000.zip")
REPIT_SETTINGS = b"lanchon-repit-20170115-system=2G+wipe-data=max+wipe-sdcard=min+wipe+ext4-preload=min+wipe-n7000\n"


def main() -> int:
    os.makedirs(os.path.dirname(OUT_ZIP), exist_ok=True)
    busybox = open(BUSYBOX_BIN, "rb").read()

    with zipfile.ZipFile(SRC_ZIP, "r") as zin, zipfile.ZipFile(OUT_ZIP, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.filename.startswith("META-INF/CERT.") or info.filename == "META-INF/MANIFEST.MF":
                continue
            data = zin.read(info.filename)
            if info.filename == "META-INF/com/google/android/update-binary":
                txt = data.decode("utf-8")
                txt = txt.replace('if [ "${log::1}" != "/" ]; then', 'if [ "${log#/}" = "$log" ]; then', 1)
                txt = txt.replace("set -o pipefail", "set -o pipefail 2>/dev/null || true", 1)
                old_pipe = (
                    '    /sbin/sh "$0" "lanchon-magic" "$zip" 2>&1 | (\n'
                    '        IFS=""\n'
                    '        while read -r line; do print "$line"; done\n'
                    "    )\n"
                    "    code=$?"
                )
                new_pipe = (
                    "    rm -f /tmp/flashize-rc\n"
                    '    ( /sbin/sh "$0" "lanchon-magic" "$zip"; echo $? >/tmp/flashize-rc ) 2>&1 | (\n'
                    '        IFS=""\n'
                    '        while read -r line; do print "$line"; done\n'
                    "    )\n"
                    "    code=$(cat /tmp/flashize-rc 2>/dev/null || echo 1)"
                )
                assert old_pipe in txt, "Expected Flashize pipe block not found"
                txt = txt.replace(old_pipe, new_pipe, 1)
                data = txt.encode("utf-8")
            elif info.filename == "env/script":
                txt = data.decode("utf-8")
                assert "local rest=${@:2}" in txt, "Expected bash slice not found"
                txt = txt.replace("local rest=${@:2}", 'local rest=$(shift; echo "$*")', 1)
                data = txt.encode("utf-8")

            ni = zipfile.ZipInfo(info.filename, date_time=(2026, 12, 19, 0, 0, 0))
            ni.compress_type = zipfile.ZIP_DEFLATED
            is_exec = info.filename.startswith("bin/") or info.filename.endswith("update-binary")
            ni.external_attr = (0o755 if is_exec else 0o644) << 16
            zout.writestr(ni, data)

        bb_info = zipfile.ZipInfo("bin/busybox", date_time=(2026, 12, 19, 0, 0, 0))
        bb_info.compress_type = zipfile.ZIP_DEFLATED
        bb_info.external_attr = 0o755 << 16
        zout.writestr(bb_info, busybox)

        ps_info = zipfile.ZipInfo("env/post-setup", date_time=(2026, 12, 19, 0, 0, 0))
        ps_info.compress_type = zipfile.ZIP_DEFLATED
        ps_info.external_attr = 0o755 << 16
        zout.writestr(
            ps_info,
            b"chmod 0755 /tmp/flashize/bin/*\n"
            b"ln -sf busybox /tmp/flashize/bin/sed\n"
            b"ln -sf busybox /tmp/flashize/bin/swapoff\n",
        )

        rs_info = zipfile.ZipInfo("repit-settings", date_time=(2026, 12, 19, 0, 0, 0))
        rs_info.compress_type = zipfile.ZIP_DEFLATED
        rs_info.external_attr = 0o644 << 16
        zout.writestr(rs_info, REPIT_SETTINGS)

    print(f"Built {OUT_ZIP} ({os.path.getsize(OUT_ZIP)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
