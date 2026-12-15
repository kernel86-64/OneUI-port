#!/usr/bin/env python3
"""Build hybrid vendor_boot v4: Raven stock CP3A.261005.002.A1 normal-boot/DLKM/DTB/cmdline + LineageOS 24.0 Recovery."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUR_BOOT = ROOT / "out/boot/raven-recovery-adb-enforcing-v1.img"
LOS_BOOT = ROOT / "inputs/raven-installed-20261212/vendor_boot_a.img"
OTA_CERT = ROOT / "work/raven-ota-keys/raven-ota.x509.pem"
OUT_BOOT = ROOT / "out/boot/raven-vendor_boot-lineage-recovery-v2.img"
REPORT = ROOT / "reports/bringup/slim-v1/lineage-recovery-boot-v2.json"

EXPECTED_OUR_SHA = "ebe01b7d4d1a44dd8f9fc2472dd491efc5f7c14ab42140b26bd0433afe17ff42"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def align(size: int, boundary: int) -> int:
    return (size + boundary - 1) // boundary * boundary


def parse_cpio(data: bytes) -> list[tuple[bytes, str, bytes]]:
    entries: list[tuple[bytes, str, bytes]] = []
    off = 0
    while off + 110 <= len(data):
        hdr = data[off : off + 110]
        if hdr[:6] not in (b"070701", b"070702"):
            raise ValueError(f"Bad CPIO magic at {off}: {hdr[:6]!r}")
        fields = [int(hdr[6 + i * 8 : 14 + i * 8], 16) for i in range(13)]
        sz, nsz = fields[6], fields[11]
        ns = off + 110
        ne = ns + nsz
        cs = align(ne, 4)
        ce = cs + sz
        name = data[ns : ne - 1].decode()
        content = data[cs:ce]
        if name == "TRAILER!!!":
            break
        entries.append((hdr, name, content))
        off = align(ce, 4)
    return entries


def build_cpio(entries: list[tuple[bytes, str, bytes]]) -> bytes:
    out = bytearray()
    for hdr, name, content in entries:
        h = bytearray(hdr)
        name_b = name.encode() + b"\0"
        h[54:62] = f"{len(content):08x}".encode()
        h[94:102] = f"{len(name_b):08x}".encode()
        if h[:6] == b"070702":
            h[102:110] = f"{sum(content) & 0xffffffff:08x}".encode()
        out += h + name_b
        out += bytes((-len(out)) % 4)
        out += content
        out += bytes((-len(out)) % 4)
    trailer_name = b"TRAILER!!!\0"
    trailer_hdr = b"070701" + b"00000000" * 10 + f"{len(trailer_name):08x}".encode() + b"00000000" + b"00000000"
    # Standard 110-byte newc trailer (13 x 8 hex fields = 104 bytes)
    trailer_fields = [0] * 13
    trailer_fields[3] = 1  # nlink
    trailer_fields[11] = len(trailer_name)
    trailer_hdr = b"070701" + "".join(f"{v:08x}" for v in trailer_fields).encode()
    out += trailer_hdr + trailer_name
    out += bytes((-len(out)) % 4)
    out += bytes((-len(out)) % 512)
    return bytes(out)


def main() -> None:
    spec = importlib.util.spec_from_file_location("pvb", ROOT / "pixel-oneui9-port-kit/scripts/patch_vendor_boot.py")
    pvb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pvb)

    our_raw = OUR_BOOT.read_bytes()
    assert sha(our_raw) == EXPECTED_OUR_SHA and len(our_raw) == 67108864
    los_raw = LOS_BOOT.read_bytes()
    los_sha = sha(los_raw)

    our_hdr, page, our_ram, our_dtb, our_table, our_cfg, our_entries, our_esize = pvb.split_image(our_raw)
    _, _, los_ram, _, los_table, _, los_entries, los_esize = pvb.split_image(los_raw)
    assert our_entries == 2 and los_entries == 2

    # Extract kind=1 from both
    our_sz0, our_off0, our_k0 = struct.unpack_from("<III", our_table, 0)
    our_sz1, our_off1, our_k1 = struct.unpack_from("<III", our_table, our_esize)
    los_sz0, los_off0, los_k0 = struct.unpack_from("<III", los_table, 0)
    assert our_k0 == 1 and our_k1 == 3 and los_k0 == 1

    our_dlkm = our_ram[our_off1 : our_off1 + our_sz1]
    our_cpio_raw = subprocess.run(["lz4", "-dc"], input=our_ram[our_off0 : our_off0 + our_sz0], capture_output=True, check=True).stdout
    los_cpio_raw = subprocess.run(["lz4", "-dc"], input=los_ram[los_off0 : los_off0 + los_sz0], capture_output=True, check=True).stdout

    our_entries_list = parse_cpio(our_cpio_raw)
    los_entries_list = parse_cpio(los_cpio_raw)

    # Keep all LineageOS recovery files EXCEPT first_stage_ramdisk/*, and patch recovery.fstab to erofs
    merged: list[tuple[bytes, str, bytes]] = []
    recovery_fstab_patched = 0
    for hdr, name, content in los_entries_list:
        if name == "first_stage_ramdisk" or name.startswith("first_stage_ramdisk/"):
            continue
        if name == "system/etc/recovery.fstab":
            content, recovery_fstab_patched = pvb.patch_fstab(content, embedded_system_ext=False)
            assert recovery_fstab_patched == 3, f"Expected 3 rows patched in recovery.fstab, got {recovery_fstab_patched}"
        elif name == "system/etc/security/otacerts.zip" and OTA_CERT.is_file():
            buf = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(content), "r") as zin, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zout:
                for info in zin.infolist():
                    zout.writestr(info, zin.read(info.filename))
                zout.writestr("raven/raven-ota.x509.pem", OTA_CERT.read_bytes())
            content = buf.getvalue()
        merged.append((hdr, name, content))

    # Append our exact CP3A.261005.002.A1 first_stage_ramdisk/ (with EROFS fstab.gs101 + fstab.gs101-fips)
    first_stage_kept = 0
    for hdr, name, content in our_entries_list:
        if name == "first_stage_ramdisk" or name.startswith("first_stage_ramdisk/"):
            merged.append((hdr, name, content))
            first_stage_kept += 1
    assert first_stage_kept > 0

    merged_cpio = build_cpio(merged)
    merged_lz4 = subprocess.run(["lz4", "-l", "-9", "-c"], input=merged_cpio, capture_output=True, check=True).stdout

    # Rebuild vendor_boot v4 preserving our header (enforcing cmdline), DTB, DLKM, bootconfig
    new_ram = merged_lz4 + our_dlkm
    new_hdr = bytearray(our_hdr)
    struct.pack_into("<I", new_hdr, 24, len(new_ram))
    new_table = bytearray(our_table)
    struct.pack_into("<II", new_table, 0, len(merged_lz4), 0)
    struct.pack_into("<II", new_table, our_esize, len(our_dlkm), len(merged_lz4))

    def pad(blob: bytes) -> bytes:
        return blob + bytes((-len(blob)) % page)

    body = pad(bytes(new_hdr)) + pad(new_ram) + pad(our_dtb) + pad(bytes(new_table)) + pad(our_cfg)
    assert len(body) < len(our_raw) - 65536, f"Hybrid vendor_boot too large: {len(body)}"

    with tempfile.TemporaryDirectory(prefix="raven-los-boot-", dir="/dev/shm") as tmp:
        staged = Path(tmp) / "vendor_boot.img"
        staged.write_bytes(body)
        subprocess.run(
            [
                "avbtool",
                "add_hash_footer",
                "--image",
                str(staged),
                "--partition_size",
                str(len(our_raw)),
                "--partition_name",
                "vendor_boot",
                "--algorithm",
                "NONE",
            ],
            check=True,
        )
        verify = subprocess.run(["avbtool", "verify_image", "--image", str(staged)], check=True, capture_output=True, text=True)
        final = staged.read_bytes()

    assert len(final) == 67108864
    # Re-parse final image to verify DLKM, DTB, bootconfig and cmdline are byte-identical to OUR_BOOT
    f_hdr, _, f_ram, f_dtb, f_table, f_cfg, f_entries, f_esize = pvb.split_image(final)
    assert f_entries == 2 and f_dtb == our_dtb and f_cfg == our_cfg
    assert f_hdr[28:2076] == our_hdr[28:2076], "Cmdline changed!"
    f_sz1, f_off1, f_k1 = struct.unpack_from("<III", f_table, f_esize)
    assert f_k1 == 3 and f_ram[f_off1 : f_off1 + f_sz1] == our_dlkm, "DLKM fragment changed!"

    with tempfile.TemporaryDirectory(prefix=".los-boot-", dir=OUT_BOOT.parent) as tmp:
        staged = Path(tmp) / "vendor_boot.img"
        staged.write_bytes(final)
        os.replace(staged, OUT_BOOT)

    rep = {
        "our_base": str(OUR_BOOT),
        "our_base_sha256": EXPECTED_OUR_SHA,
        "lineage_recovery_source": str(LOS_BOOT),
        "lineage_recovery_source_sha256": los_sha,
        "output": str(OUT_BOOT),
        "output_sha256": sha(final),
        "size_bytes": len(final),
        "kind1_merged_lz4_bytes": len(merged_lz4),
        "kind3_dlkm_preserved_bytes": len(our_dlkm),
        "dtb_preserved_bytes": len(our_dtb),
        "first_stage_entries_preserved": first_stage_kept,
        "recovery_fstab_erofs_rows_patched": recovery_fstab_patched,
        "cmdline": f_hdr[28:2076].split(b"\0", 1)[0].decode(),
        "avb_verify": (verify.stdout + verify.stderr).strip(),
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
