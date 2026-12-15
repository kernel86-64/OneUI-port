#!/usr/bin/env python3
"""Inspect an Android flashable ROM zip without extracting large partition images."""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
import zipfile
from dataclasses import dataclass

ANDROID_BOOT_MAGIC = b"ANDROID!"
SPARSE_MAGIC = 0xED26FF3A
ARM_ZIMAGE_MAGIC = 0x016F2818
EXT4_SUPER_OFFSET = 0x400
EXT4_MAGIC_OFFSET = EXT4_SUPER_OFFSET + 0x38
EXT4_MAGIC = 0xEF53


@dataclass
class PartitionPayload:
    """Detected packaging layout for a partition inside the ROM archive."""

    name: str
    kind: str
    entries: list[str]
    total_size: int
    details: str = ""


def format_size(num_bytes: int) -> str:
    """Return a human-readable byte size string."""
    size = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024.0 or unit == "GiB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{num_bytes} B"


def detect_img_format(header: bytes) -> str:
    """Identify raw/sparse filesystem or image format from leading bytes."""
    if len(header) >= 4:
        magic_le = struct.unpack_from("<I", header, 0)[0]
        if magic_le == SPARSE_MAGIC:
            if len(header) >= 28:
                blk_sz, total_blks = struct.unpack_from("<II", header, 12)
                return f"Android sparse image (block={blk_sz}, blocks={total_blks}, raw={format_size(blk_sz * total_blks)})"
            return "Android sparse image"
    if len(header) >= EXT4_MAGIC_OFFSET + 2:
        ext_magic = struct.unpack_from("<H", header, EXT4_MAGIC_OFFSET)[0]
        if ext_magic == EXT4_MAGIC:
            return "Raw ext2/ext4 filesystem image"
    return f"Unknown binary image (magic={header[:8].hex()})"


def detect_partition(zf: zipfile.ZipFile, infos: dict[str, zipfile.ZipInfo], part: str) -> PartitionPayload | None:
    """Detect how a partition (e.g. system, vendor) is packaged in the zip."""
    br_name = f"{part}.new.dat.br"
    dat_name = f"{part}.new.dat"
    tlist_name = f"{part}.transfer.list"
    patch_name = f"{part}.patch.dat"
    img_name = f"{part}.img"

    if br_name in infos:
        present = [n for n in (br_name, tlist_name, patch_name) if n in infos]
        total = sum(infos[n].file_size for n in present)
        details = "missing transfer.list!" if tlist_name not in infos else "brotli block-based OTA"
        return PartitionPayload(part, "new.dat.br", present, total, details)

    if dat_name in infos:
        present = [n for n in (dat_name, tlist_name, patch_name) if n in infos]
        total = sum(infos[n].file_size for n in present)
        details = "missing transfer.list!" if tlist_name not in infos else "raw block-based OTA"
        return PartitionPayload(part, "new.dat", present, total, details)

    if img_name in infos:
        with zf.open(infos[img_name]) as f:
            head = f.read(2048)
        details = detect_img_format(head)
        return PartitionPayload(part, "img", [img_name], infos[img_name].file_size, details)

    prefix = f"{part}/"
    tree_entries = [info for name, info in infos.items() if name.startswith(prefix) and not info.is_dir()]
    if tree_entries:
        total = sum(info.file_size for info in tree_entries)
        extra = ""
        if part == "system":
            vendor_count = sum(1 for info in tree_entries if info.filename.startswith("system/vendor/"))
            if vendor_count:
                extra = f", includes system/vendor/ ({vendor_count} files)"
        return PartitionPayload(
            part,
            "file-tree",
            [f"{prefix}* ({len(tree_entries)} files)"],
            total,
            f"{len(tree_entries)} files{extra}",
        )

    return None


def inspect_boot_blob(data: bytes) -> str:
    """Inspect boot image header magic (ANDROID! vs raw ARM zImage / compressed formats)."""
    if len(data) < 16:
        return f"Too small ({len(data)} bytes)"

    if data.startswith(ANDROID_BOOT_MAGIC):
        if len(data) >= 48:
            kernel_sz, _k_addr, ramdisk_sz, _r_addr, second_sz, _s_addr, _tags, page_sz, hdr_ver = struct.unpack_from(
                "<9I", data, 8
            )
            return (
                f"Standard ANDROID! boot.img (hdr_ver={hdr_ver}, page_size={page_sz}, "
                f"kernel={format_size(kernel_sz)}, ramdisk={format_size(ramdisk_sz)}, "
                f"second={format_size(second_sz)})"
            )
        return "Standard ANDROID! boot.img (truncated header)"

    if len(data) >= 40:
        zimage_magic = struct.unpack_from("<I", data, 0x24)[0]
        if zimage_magic == ARM_ZIMAGE_MAGIC:
            start, end = struct.unpack_from("<II", data, 0x28)
            comp_sig = detect_compression_sig(data[:4096])
            extra = f", embedded sig: {comp_sig}" if comp_sig else ""
            return f"Raw ARM zImage (no ANDROID! header; start=0x{start:x}, end=0x{end:x}{extra})"

    comp_sig = detect_compression_sig(data[:512])
    if comp_sig:
        return f"Non-standard boot blob ({comp_sig}, magic={data[:8].hex()})"

    return f"Custom/unknown boot format (first 16 bytes={data[:16].hex()})"


def detect_compression_sig(buf: bytes) -> str:
    """Scan a buffer prefix for common kernel/initramfs compression signatures."""
    sigs = [
        (b"\x1f\x8b\x08", "gzip"),
        (b"\xfd7zXZ\x00", "xz"),
        (b"\x04\x22\x4d\x18", "lz4-frame"),
        (b"\x02\x21\x4c\x18", "lz4-legacy"),
        (b"\x03\x21\x4c\x18", "lz4-legacy"),
        (b"BZh", "bzip2"),
        (b"070701", "cpio-newc"),
    ]
    found: list[str] = []
    for sig, label in sigs:
        idx = buf.find(sig)
        if idx != -1:
            found.append(f"{label}@0x{idx:x}")
    return ", ".join(found)


def summarize_updater_script(text: str) -> dict[str, list[str]]:
    """Extract asserts, block paths, extraction commands, and prints from updater-script."""
    asserts = re.findall(r"assert\((.*?)\);", text, flags=re.DOTALL)
    asserts = [re.sub(r"\s+", " ", a).strip() for a in asserts]

    devices = sorted(set(re.findall(r"/dev/block/[^\s\"',);]+", text)))
    block_updates = re.findall(r"block_image_update\(([^)]+)\)", text)
    pkg_dirs = re.findall(r"package_extract_dir\(([^)]+)\)", text)
    pkg_files = re.findall(r"package_extract_file\(([^)]+)\)", text)
    formats = re.findall(r"format\(([^)]+)\)", text)
    mounts = re.findall(r"mount\(([^)]+)\)", text)
    ui_prints = re.findall(r'ui_print\("([^"\n]*)"\)', text)
    ui_prints = [line for line in ui_prints if line.strip()]

    return {
        "asserts": asserts,
        "devices": devices,
        "block_updates": [re.sub(r"\s+", " ", x).strip() for x in block_updates],
        "pkg_dirs": [re.sub(r"\s+", " ", x).strip() for x in pkg_dirs],
        "pkg_files": [re.sub(r"\s+", " ", x).strip() for x in pkg_files],
        "formats": [re.sub(r"\s+", " ", x).strip() for x in formats],
        "mounts": [re.sub(r"\s+", " ", x).strip() for x in mounts],
        "ui_prints": ui_prints[:12],
    }


def inspect_rom(zip_path: str, raw_script: bool = False) -> int:
    """Inspect a flashable ROM zip and print a structured report."""
    if not os.path.isfile(zip_path):
        print(f"Error: file not found: {zip_path}", file=sys.stderr)
        return 1

    archive_size = os.path.getsize(zip_path)
    try:
        zf = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile as exc:
        print(f"Error: invalid zip archive '{zip_path}': {exc}", file=sys.stderr)
        return 1

    with zf:
        infos = {info.filename: info for info in zf.infolist()}
        file_count = sum(1 for info in infos.values() if not info.is_dir())
        print(f"Archive: {zip_path}")
        print(f"Size:    {format_size(archive_size)} ({file_count} files)")

        if "payload.bin" in infos:
            print(f"OTA:     A/B payload.bin ({format_size(infos['payload.bin'].file_size)})")

        print("\n[Partitions]")
        for part in ("system", "vendor", "odm", "product"):
            payload = detect_partition(zf, infos, part)
            if payload:
                print(
                    f"  - {payload.name}: {payload.kind} | "
                    f"size={format_size(payload.total_size)} | {payload.details}"
                )
        if not any(detect_partition(zf, infos, p) for p in ("system", "vendor")):
            print("  - No standard system/vendor payload detected.")

        print("\n[Boot / Images]")
        img_entries = sorted(n for n in infos if n.endswith(".img") and "/" not in n)
        if not img_entries:
            img_entries = sorted(n for n in infos if n.endswith(".img"))
        if "boot.img" not in infos:
            print("  - boot.img: MISSING")
        for name in img_entries:
            info = infos[name]
            if name == "boot.img" or "boot" in os.path.basename(name).lower():
                with zf.open(info) as f:
                    head = f.read(4096)
                desc = inspect_boot_blob(head)
            else:
                with zf.open(info) as f:
                    head = f.read(2048)
                desc = detect_img_format(head)
            print(f"  - {name}: {format_size(info.file_size)} | {desc}")

        print("\n[META-INF / Installer]")
        updater_path = "META-INF/com/google/android/updater-script"
        binary_path = "META-INF/com/google/android/update-binary"
        if binary_path in infos:
            with zf.open(infos[binary_path]) as f:
                bhead = f.read(64)
            btype = "ELF binary" if bhead.startswith(b"\x7fELF") else "shell script / other"
            print(f"  - update-binary: {format_size(infos[binary_path].file_size)} ({btype})")
        else:
            print("  - update-binary: MISSING")

        if updater_path in infos:
            text = zf.read(updater_path).decode("utf-8", errors="replace")
            summary = summarize_updater_script(text)
            print(f"  - updater-script: {format_size(infos[updater_path].file_size)} ({len(text.splitlines())} lines)")
            if summary["asserts"]:
                print("    asserts:")
                for item in summary["asserts"]:
                    print(f"      * {item}")
            if summary["devices"]:
                print(f"    block devices: {', '.join(summary['devices'])}")
            if summary["block_updates"]:
                print(f"    block_image_update: {'; '.join(summary['block_updates'])}")
            if summary["pkg_dirs"]:
                print(f"    package_extract_dir: {'; '.join(summary['pkg_dirs'])}")
            if summary["pkg_files"]:
                print(f"    package_extract_file: {'; '.join(summary['pkg_files'])}")
            if summary["formats"]:
                print(f"    format: {'; '.join(summary['formats'])}")
            if summary["mounts"]:
                print(f"    mount: {'; '.join(summary['mounts'])}")
            if summary["ui_prints"]:
                print("    ui_print (head):")
                for line in summary["ui_prints"]:
                    print(f"      | {line}")
            if raw_script:
                print("\n--- updater-script (raw) ---")
                print(text)
        else:
            print("  - updater-script: MISSING")

    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Inspect an Android flashable ROM zip (system/vendor format, boot.img header, updater-script)."
    )
    parser.add_argument("rom_zip", help="Path to the flashable ROM .zip archive")
    parser.add_argument(
        "--raw-script",
        action="store_true",
        help="Print full META-INF/com/google/android/updater-script contents",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    return inspect_rom(args.rom_zip, raw_script=args.raw_script)


if __name__ == "__main__":
    raise SystemExit(main())
