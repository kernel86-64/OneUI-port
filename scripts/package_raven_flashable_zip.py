#!/usr/bin/env python3
"""Package final verified Raven One UI 9.5 beta Enforcing images into a LineageOS Recovery flashable ZIP."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "out/release-raven-oneui95-beta-v1"
ZIP_PATH = OUT_DIR / "OneUI-9.5-beta-raven-flashable.zip"

SUPER_SIZE = 8531214336
GROUP_SIZE = 8527020032
CHUNK_BYTES = 512 * 1024 * 1024  # 512 MiB raw per chunk -> well below 4 GiB ZIP32 limit

DYNAMIC_PARTITIONS = {
    "system": ROOT / "out/repacked/system-raven-slim-enforcing-v7.img",
    "system_ext": ROOT / "out/repacked/system_ext-raven-shannon-v30.img",
    "product": ROOT / "out/repacked/product-raven-slim-mtp-v2.img",
    "vendor": ROOT / "out/vendor/raven-bootstrap-v4.img",
    "vendor_dlkm": ROOT / "inputs/google/raven-CP3A.261005.002.A1/vendor_dlkm.img",
}

BOOT_IMAGES = {
    "vendor_boot": ROOT / "out/boot/raven-vendor_boot-lineage-recovery-v1.img",
    "boot": ROOT / "inputs/google/raven-CP3A.261005.002.A1/boot.img",
    "dtbo": ROOT / "inputs/google/raven-CP3A.261005.002.A1/dtbo.img",
    "vbmeta": ROOT / "out/boot/raven-vbmeta-debug-v1.img",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


UPDATE_BINARY = r"""#!/sbin/sh
# One UI 9.5 beta (S947BXXU6ZZKN) + Pixel 6 Pro (raven) Enforcing flashable installer
# Compatible with LineageOS 24.0 Recovery (A/B dynamic partitions)

OUTFD="$2"
ZIPFILE="$3"

ui_print() {
    echo "ui_print $1" > "/proc/self/fd/$OUTFD"
    echo "ui_print" > "/proc/self/fd/$OUTFD"
}

abort() {
    ui_print "ERROR: $1"
    exit 1
}

ui_print "================================================"
ui_print " One UI 9.5 beta (ZZKN) for Pixel 6 Pro (raven) "
ui_print " SELinux Enforcing + LineageOS Recovery         "
ui_print "================================================"

DEV="$(getprop ro.product.device)"
if [ -z "$DEV" ]; then
    DEV="$(getprop ro.build.product)"
fi
if [ "$DEV" != "raven" ]; then
    abort "Device mismatch: expected 'raven', got '$DEV'"
fi

SLOT="$(getprop ro.boot.slot_suffix)"
if [ -z "$SLOT" ]; then
    SLOT="_a"
fi
ui_print "Device: $DEV | Active slot: $SLOT"
if [ "$SLOT" != "_a" ]; then
    abort "Super payload targets slot _a; switch active slot to 'a' in bootloader first."
fi

BYNAME="/dev/block/by-name"
[ -e "$BYNAME/super" ] || abort "Missing $BYNAME/super"

ui_print "Flashing super partition (streaming gzip chunks)..."
CHUNKS="__CHUNK_LIST__"
(
    for c in $CHUNKS; do
        unzip -p "$ZIPFILE" "images/$c" | gunzip -c || exit 1
    done
) | dd of="$BYNAME/super" bs=4194304 || abort "Failed writing super"

for part in vendor_boot boot dtbo vbmeta; do
    TARGET="$BYNAME/${part}${SLOT}"
    [ -e "$TARGET" ] || abort "Missing $TARGET"
    ui_print "Flashing ${part}${SLOT}..."
    unzip -p "$ZIPFILE" "images/${part}.img" | dd of="$TARGET" bs=1048576 || abort "Failed writing ${part}${SLOT}"
done

sync
ui_print "Done! If installing cleanly over another ROM, Format Data before rebooting."
exit 0
"""


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, path in {**DYNAMIC_PARTITIONS, **BOOT_IMAGES}.items():
        if not path.is_file():
            raise FileNotFoundError(f"Missing required image {name}: {path}")

    total_dyn = sum(p.stat().st_size for p in DYNAMIC_PARTITIONS.values())
    assert total_dyn <= GROUP_SIZE, f"Dynamic partitions ({total_dyn}) exceed group size ({GROUP_SIZE})"

    manifest: dict = {
        "target_device": "raven",
        "slot": "a",
        "super_size": SUPER_SIZE,
        "group_size": GROUP_SIZE,
        "dynamic_total_bytes": total_dyn,
        "group_free_bytes": GROUP_SIZE - total_dyn,
        "dynamic_partitions": {},
        "boot_images": {},
        "super_chunks": [],
    }

    with tempfile.TemporaryDirectory(prefix=".raven-zip-", dir=ROOT / "work") as td:
        tmp = Path(td)
        super_raw = tmp / "super.img"

        cmd = [
            "/usr/bin/lpmake",
            "--metadata-size", "65536",
            "--super-name", "super",
            "--metadata-slots", "2",
            "--device", f"super:{SUPER_SIZE}",
            "--group", f"google_dynamic_partitions_a:{GROUP_SIZE}",
            "--group", f"google_dynamic_partitions_b:{GROUP_SIZE}",
        ]
        for name, path in DYNAMIC_PARTITIONS.items():
            sz = path.stat().st_size
            cmd += [
                "--partition", f"{name}_a:readonly:{sz}:google_dynamic_partitions_a",
                "--image", f"{name}_a={path}",
                "--partition", f"{name}_b:readonly:0:google_dynamic_partitions_b",
            ]
            manifest["dynamic_partitions"][name] = {
                "source": str(path),
                "bytes": sz,
                "sha256": sha256_file(path),
            }
        cmd += ["--output", str(super_raw)]
        print("Running lpmake...", flush=True)
        subprocess.run(cmd, check=True)

        super_size_actual = super_raw.stat().st_size
        print(f"super.img built: {super_size_actual} bytes; splitting & gzip-1 compressing...", flush=True)

        chunks_dir = tmp / "chunks"
        chunks_dir.mkdir()
        chunk_names: list[str] = []
        super_hash = hashlib.sha256()
        idx = 0
        with super_raw.open("rb") as sf:
            while True:
                remaining = CHUNK_BYTES
                cname = f"super.part{idx:02d}.gz"
                cpath = chunks_dir / cname
                raw_written = 0
                with gzip.open(cpath, "wb", compresslevel=1) as gf:
                    while remaining > 0:
                        buf = sf.read(min(4 * 1024 * 1024, remaining))
                        if not buf:
                            break
                        super_hash.update(buf)
                        gf.write(buf)
                        raw_written += len(buf)
                        remaining -= len(buf)
                if raw_written == 0:
                    cpath.unlink(missing_ok=True)
                    break
                chunk_names.append(cname)
                manifest["super_chunks"].append({
                    "name": cname,
                    "raw_bytes": raw_written,
                    "gz_bytes": cpath.stat().st_size,
                    "gz_sha256": sha256_file(cpath),
                })
                print(f"  {cname}: raw={raw_written} -> gz={cpath.stat().st_size}", flush=True)
                idx += 1

        manifest["super_raw_bytes"] = super_size_actual
        manifest["super_raw_sha256"] = super_hash.hexdigest()
        super_raw.unlink()  # free ~7.8 GiB immediately

        for name, path in BOOT_IMAGES.items():
            manifest["boot_images"][name] = {
                "source": str(path),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }

        updater_bin = UPDATE_BINARY.replace("__CHUNK_LIST__", " ".join(chunk_names)).encode("utf-8")

        staged_zip = tmp / "release.zip"
        print(f"Writing {ZIP_PATH.name}...", flush=True)
        with zipfile.ZipFile(staged_zip, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
            zi = zipfile.ZipInfo("META-INF/com/google/android/update-binary")
            zi.external_attr = 0o100755 << 16
            zf.writestr(zi, updater_bin)
            zf.writestr("META-INF/com/google/android/updater-script", "# One UI 9.5 beta raven\n")
            zf.writestr("images/MANIFEST.json", json.dumps(manifest, indent=2) + "\n")
            for cname in chunk_names:
                zf.write(chunks_dir / cname, f"images/{cname}", compress_type=zipfile.ZIP_STORED)
            for name, path in BOOT_IMAGES.items():
                zf.write(path, f"images/{name}.img", compress_type=zipfile.ZIP_STORED)

        os.replace(staged_zip, ZIP_PATH)

    zip_sha = sha256_file(ZIP_PATH)
    zip_sz = ZIP_PATH.stat().st_size
    manifest["zip_path"] = str(ZIP_PATH)
    manifest["zip_bytes"] = zip_sz
    manifest["zip_sha256"] = zip_sha
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (OUT_DIR / "SHA256SUMS.txt").write_text(f"{zip_sha}  {ZIP_PATH.name}\n")
    print(f"DONE: {ZIP_PATH} ({zip_sz} bytes) sha256={zip_sha}", flush=True)


if __name__ == "__main__":
    main()
