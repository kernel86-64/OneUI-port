#!/usr/bin/env python3
"""Build haru86hm rel6 (Linux 6.1.177) boot, vendor_boot (preserving erofs fstab + LineageOS Recovery), and dtbo images for Pixel 6 Pro (raven)."""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL_ZIP = ROOT / "work/haru86hm-rel6/haru86hm-rel6-gs101-20261025.zip"
EXPECTED_ZIP_SHA = "4202b1ee13a8d670b90d6f3ef6a8d74ebad8c9bb5c7a8536a2565792e11b7822"

STOCK_BOOT = ROOT / "inputs/google/raven-CP3A.261005.002.A1/boot.img"
OUR_VENDOR_BOOT = ROOT / "out/boot/raven-vendor_boot-lineage-recovery-v2.img"
STOCK_DTBO = ROOT / "inputs/google/raven-CP3A.261005.002.A1/dtbo.img"

OUT_BOOT = ROOT / "out/boot/raven-boot-haru86hm-rel6.img"
OUT_VENDOR_BOOT = ROOT / "out/boot/raven-vendor_boot-haru86hm-rel6.img"
OUT_DTBO = ROOT / "out/boot/raven-dtbo-haru86hm-rel6.img"
REPORT = ROOT / "reports/raven-haru86hm-rel6-boot.json"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args: list[str]) -> str:
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"Command failed ({r.returncode}): {args}\n{r.stdout}\n{r.stderr}")
    return r.stdout + r.stderr


def add_unsigned_hash_footer(img: Path, part_name: str, ref_img: Path) -> str:
    info = run(["avbtool", "info_image", "--image", str(ref_img)])
    part_size = ref_img.stat().st_size
    salt = re.search(r"^\s*Salt:\s*([0-9a-f]+)\s*$", info, re.M)
    cmd = [
        "avbtool", "add_hash_footer",
        "--image", str(img),
        "--partition_name", part_name,
        "--partition_size", str(part_size),
        "--algorithm", "NONE",
        "--hash_algorithm", "sha256",
    ]
    if salt:
        cmd += ["--salt", salt.group(1)]
    for k, v in re.findall(r"^\s*Prop:\s+(\S+)\s+->\s+'(.*)'$", info, re.M):
        cmd += ["--prop", f"{k}:{v}"]
    run(cmd)
    assert img.stat().st_size == part_size, f"{img} size {img.stat().st_size} != {part_size}"
    return run(["avbtool", "info_image", "--image", str(img)])


def repack_boot_replacing(ref_img: Path, out_img: Path, part_name: str, replace_file: str, new_payload: Path, tmp: Path) -> str:
    unpack_dir = tmp / f"unpack_{part_name}"
    unpack_dir.mkdir()
    mkargs_str = run([
        "unpack_bootimg",
        "--boot_img", str(ref_img),
        "--out", str(unpack_dir),
        "--format=mkbootimg",
    ]).strip()
    args = shlex.split(mkargs_str)
    target = unpack_dir / replace_file
    assert target.is_file(), f"Expected unpacked file {target} missing"
    target.write_bytes(new_payload.read_bytes())

    out_flag = "--vendor_boot" if part_name == "vendor_boot" else "--output"
    staged = tmp / f"{part_name}.raw.img"
    run(["mkbootimg", *args, out_flag, str(staged)])
    avb_info = add_unsigned_hash_footer(staged, part_name, ref_img)
    out_img.write_bytes(staged.read_bytes())
    return avb_info


def main() -> None:
    assert KERNEL_ZIP.is_file(), f"Missing {KERNEL_ZIP}"
    assert sha256_file(KERNEL_ZIP) == EXPECTED_ZIP_SHA, f"Unexpected ZIP sha256: {sha256_file(KERNEL_ZIP)}"

    with tempfile.TemporaryDirectory(prefix=".haru86hm-", dir=ROOT / "work") as td:
        tmp = Path(td)
        with zipfile.ZipFile(KERNEL_ZIP) as zf:
            kernel_lz4 = tmp / "Image.lz4"
            dtb = tmp / "dtb"
            dtbo = tmp / "dtbo.img"
            kernel_lz4.write_bytes(zf.read("Image.lz4"))
            dtb.write_bytes(zf.read("dtb"))
            dtbo.write_bytes(zf.read("dtbo.img"))

        boot_avb = repack_boot_replacing(STOCK_BOOT, OUT_BOOT, "boot", "kernel", kernel_lz4, tmp)
        vboot_avb = repack_boot_replacing(OUR_VENDOR_BOOT, OUT_VENDOR_BOOT, "vendor_boot", "dtb", dtb, tmp)

        dtbo_staged = tmp / "dtbo.raw.img"
        dtbo_staged.write_bytes(dtbo.read_bytes())
        dtbo_avb = add_unsigned_hash_footer(dtbo_staged, "dtbo", STOCK_DTBO)
        OUT_DTBO.write_bytes(dtbo_staged.read_bytes())

    rep = {
        "kernel_zip": str(KERNEL_ZIP),
        "kernel_zip_sha256": EXPECTED_ZIP_SHA,
        "outputs": {
            "boot": {"path": str(OUT_BOOT), "bytes": OUT_BOOT.stat().st_size, "sha256": sha256_file(OUT_BOOT)},
            "vendor_boot": {"path": str(OUT_VENDOR_BOOT), "bytes": OUT_VENDOR_BOOT.stat().st_size, "sha256": sha256_file(OUT_VENDOR_BOOT)},
            "dtbo": {"path": str(OUT_DTBO), "bytes": OUT_DTBO.stat().st_size, "sha256": sha256_file(OUT_DTBO)},
        },
        "avb": {"boot": boot_avb, "vendor_boot": vboot_avb, "dtbo": dtbo_avb},
    }
    REPORT.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps(rep["outputs"], indent=2))


if __name__ == "__main__":
    main()
