#!/usr/bin/env python3
"""Repack GT-N7000 LOS 16.0 LZMA zImage boot.img with One UI ramdisk + early boot logger."""

from __future__ import annotations

import hashlib
import lzma
import os
import struct
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORIG_BOOT_IMG = os.path.join(ROOT, "base/zip/boot.img")
ORIG_KIMG = os.path.join(ROOT, "base/boot_probe/kernel_lzma_0x2344.bin")
ORIG_BOOT_CPIO = os.path.join(ROOT, "base/boot_probe/boot.cpio")
DONOR_ENVIRON_RC = os.path.join(ROOT, "donor/boot_unpacked/ramdisk/init.environ.rc")
BOOTLOG_RC = os.path.join(ROOT, "patches/bootlog/oneui_bootlog.rc")
BOOTLOG_SH = os.path.join(ROOT, "patches/bootlog/oneui_bootlog.sh")
OUT_BOOT_IMG = os.path.join(ROOT, "work/boot.img")

LZMA_START = 0x2344
LZMA_END = 0x7A2003
OUTER_CPIO_START = 0x47C2C
OUTER_CPIO_END = 0xCD2544

NEW_STAGE1_INIT = """#!/stage1/busybox sh
_PATH="$PATH"
export PATH=/stage1

busybox cd /
busybox date >>boot.txt
exec >>boot.txt 2>&1
busybox rm init
busybox mount -t proc proc /proc
busybox mount -t sysfs sysfs /sys

load_image=/stage1/boot.cpio

if busybox grep -q bootmode=2 /proc/cmdline ; then
    load_image=/stage1/recovery.cpio
    if busybox lzop -dc /dev/block/mmcblk0p6 > /stage1/isorec.cpio ; then
        if busybox cpio -t < /stage1/isorec.cpio ; then
            load_image=/stage1/isorec.cpio
        fi
    fi
    busybox cpio -i < ${load_image}
else
    busybox cpio -i < ${load_image}
    busybox cp /stage1/busybox /sbin/busybox_dbg
    busybox chmod 0755 /sbin/busybox_dbg
fi

busybox umount /sys
busybox umount /proc
busybox date >>boot.txt
busybox rm -fr /stage1 /dev/*
export PATH="${_PATH}"
exec /init
"""

# Strip comments/blank lines ONLY on modified/added files so shared files stay byte-identical
# with stage1/recovery.cpio for cross-cpio LZMA deduplication.
STRIP_MODIFIED_ENTRIES = (
    "init.rc",
    "default.prop",
    "fstab.smdk4210",
    "oneui_bootlog.rc",
)


class CpioEntry:
    """Single SVR4 newc cpio record."""

    def __init__(self, header_fields: dict[str, int], name: str, data: bytes) -> None:
        self.fields = header_fields
        self.name = name
        self.data = data


def align4(n: int) -> int:
    return (n + 3) & ~3


def parse_cpio(blob: bytes, start: int = 0) -> tuple[list[CpioEntry], int]:
    """Parse SVR4 newc (070701) cpio entries starting at offset."""
    entries: list[CpioEntry] = []
    off = start
    field_names = (
        "ino",
        "mode",
        "uid",
        "gid",
        "nlink",
        "mtime",
        "filesize",
        "devmajor",
        "devminor",
        "rdevmajor",
        "rdevminor",
        "namesize",
        "check",
    )
    while off + 110 <= len(blob):
        hdr = blob[off : off + 110]
        if hdr[:6] != b"070701":
            raise ValueError(f"Invalid cpio magic at 0x{off:x}: {hdr[:6]!r}")
        vals = [int(hdr[6 + i * 8 : 14 + i * 8], 16) for i in range(13)]
        fields = dict(zip(field_names, vals))
        name_start = off + 110
        namesize = fields["namesize"]
        name = blob[name_start : name_start + namesize - 1].decode("utf-8", errors="surrogateescape")
        data_start = align4(name_start + namesize)
        filesize = fields["filesize"]
        data = blob[data_start : data_start + filesize]
        off = align4(data_start + filesize)
        if name == "TRAILER!!!":
            return entries, off
        entries.append(CpioEntry(fields, name, data))
    raise EOFError("Reached end of buffer without cpio TRAILER!!!")


def build_cpio(entries: list[CpioEntry], pad_to_512: bool = False) -> bytes:
    """Serialize CpioEntry list into SVR4 newc cpio format."""
    out = bytearray()
    max_ino = max((e.fields["ino"] for e in entries), default=100)

    def emit_entry(fields: dict[str, int], name: str, data: bytes) -> None:
        name_bytes = name.encode("utf-8", errors="surrogateescape") + b"\x00"
        hdr = (
            f"070701"
            f"{fields['ino']:08x}"
            f"{fields['mode']:08x}"
            f"{fields['uid']:08x}"
            f"{fields['gid']:08x}"
            f"{fields['nlink']:08x}"
            f"{fields['mtime']:08x}"
            f"{len(data):08x}"
            f"{fields['devmajor']:08x}"
            f"{fields['devminor']:08x}"
            f"{fields['rdevmajor']:08x}"
            f"{fields['rdevminor']:08x}"
            f"{len(name_bytes):08x}"
            f"{0:08x}"
        ).encode("ascii")
        out.extend(hdr)
        out.extend(name_bytes)
        while len(out) % 4 != 0:
            out.append(0)
        out.extend(data)
        while len(out) % 4 != 0:
            out.append(0)

    for entry in entries:
        if entry.fields["ino"] == 0:
            max_ino += 1
            entry.fields["ino"] = max_ino
        emit_entry(entry.fields, entry.name, entry.data)

    emit_entry(
        {
            "ino": 0,
            "mode": 0,
            "uid": 0,
            "gid": 0,
            "nlink": 1,
            "mtime": 0,
            "devmajor": 0,
            "devminor": 0,
            "rdevmajor": 0,
            "rdevminor": 0,
        },
        "TRAILER!!!",
        b"",
    )
    if pad_to_512:
        rem = len(out) % 512
        if rem != 0:
            out.extend(b"\x00" * (512 - rem))
    return bytes(out)


def make_reg_entry(name: str, data: bytes, mode_perm: int, gid: int = 0) -> CpioEntry:
    return CpioEntry(
        {
            "ino": 0,
            "mode": 0o100000 | mode_perm,
            "uid": 0,
            "gid": gid,
            "nlink": 1,
            "mtime": 0,
            "filesize": len(data),
            "devmajor": 0,
            "devminor": 0,
            "rdevmajor": 0,
            "rdevminor": 0,
            "namesize": 0,
            "check": 0,
        },
        name,
        data,
    )


def strip_comments(text: str, keep_shebang: bool = False) -> str:
    """Strip comment-only and blank lines in-memory."""
    kept: list[str] = []
    for idx, line in enumerate(text.splitlines()):
        stripped = line.lstrip()
        if not stripped:
            continue
        if idx == 0 and keep_shebang and stripped.startswith("#!"):
            kept.append(line)
            continue
        if stripped.startswith("#"):
            continue
        kept.append(line)
    return "\n".join(kept) + "\n"


def patch_default_prop(text: str) -> str:
    overrides = {
        "ro.secure": "0",
        "ro.adb.secure": "0",
        "ro.debuggable": "1",
        "ro.control_privapp_permissions": "log",
        "persist.sys.usb.config": "adb",
        "persist.service.adb.enable": "1",
        "persist.service.debuggable": "1",
        "ro.config.tima": "0",
        "ro.security.vaultkeeper.feature": "0",
        "ro.securestorage.support": "false",
    }
    lines = text.splitlines()
    seen: set[str] = set()
    out: list[str] = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in overrides:
                out.append(f"{key}={overrides[key]}")
                seen.add(key)
                continue
        out.append(line)
    for key, val in overrides.items():
        if key not in seen:
            out.append(f"{key}={val}")
    return "\n".join(out) + "\n"


def patch_fstab(text: str) -> str:
    if "zramsize=402653184" not in text:
        raise RuntimeError("Expected zramsize=402653184 in base fstab.smdk4210")
    return text.replace("zramsize=402653184", "zramsize=536870912")


def patch_init_rc(text: str) -> str:
    anchor_import = "import /init.${ro.zygote}.rc"
    if anchor_import not in text:
        raise RuntimeError("Missing import /init.${ro.zygote}.rc in base init.rc")
    text = text.replace(anchor_import, anchor_import + "\nimport /oneui_bootlog.rc", 1)

    anchor_init = "on init\n"
    if anchor_init not in text:
        raise RuntimeError("Missing 'on init' in base init.rc")
    text = text.replace(
        anchor_init,
        anchor_init
        + "    export VIBE_PIPE_PATH /dev/pipes\n"
        + "    mkdir /dev/pipes 0771 vibe vibe\n"
        + "    restorecon /dev/pipes\n",
        1,
    )

    anchor_postfs_hdr = "on post-fs\n"
    if anchor_postfs_hdr not in text:
        raise RuntimeError("Missing 'on post-fs' in base init.rc")
    text = text.replace(
        anchor_postfs_hdr,
        anchor_postfs_hdr
        + "    exec - root root -- /sbin/busybox_dbg insmod /system/vendor/lib/modules/armv8_emu.ko\n",
        1,
    )

    anchor_postfs = "    start vndservicemanager"
    if anchor_postfs not in text:
        raise RuntimeError("Missing start vndservicemanager in base init.rc")
    text = text.replace(
        anchor_postfs,
        anchor_postfs + "\n    setprop sys.usb.configfs 0\n    setprop sys.usb.config adb",
        1,
    )

    oneui_tail = """

on post-fs-data
    mkdir /data/sec 0771 root system
    mkdir /data/sec/log 2770 root log
    setprop security.semdaemonfinish 0
    start scs
    start sem_daemon

service sem_daemon /system/bin/sem_daemon
    class core
    user system
    group system nfc
    seclabel u:r:init:s0
    disabled

on property:security.semdaemonfinish=1
    stop sem_daemon

service scs /system/bin/scs
    class main
    user system
    group system
    seclabel u:r:init:s0
    oneshot
    disabled
"""
    return text.rstrip() + oneui_tail


def patch_recovery_cpio(orig_rec_cpio: bytes) -> bytes:
    """Enable unauthenticated root ADB on boot inside built-in LOS 16.0 recovery.cpio."""
    rec_entries, _ = parse_cpio(orig_rec_cpio)
    rec_map = {e.name: e for e in rec_entries}

    prop_text = rec_map["prop.default"].data.decode("utf-8")
    assert "ro.secure=1" in prop_text and "ro.adb.secure=1" in prop_text
    prop_text = prop_text.replace("ro.secure=1", "ro.secure=0", 1)
    prop_text = prop_text.replace("ro.adb.secure=1", "ro.adb.secure=0", 1)
    rec_map["prop.default"].data = prop_text.encode("utf-8")

    rc_text = rec_map["init.recovery.smdk4210.rc"].data.decode("utf-8")
    anchor = "    setprop sys.usb.ffs.aio_compat 1"
    assert anchor in rc_text, "Missing sys.usb.ffs.aio_compat anchor in init.recovery.smdk4210.rc"
    rc_text = rc_text.replace(
        anchor,
        anchor + "\n    setprop sys.usb.config adb\n    setprop lineage.service.adb.root 1",
        1,
    )
    rec_map["init.recovery.smdk4210.rc"].data = rc_text.encode("utf-8")

    new_rec = build_cpio(rec_entries, pad_to_512=False)
    print(f"Inner recovery.cpio (patched ADB): {len(orig_rec_cpio)} -> {len(new_rec)} B")
    return new_rec


def upsert_entry(entries: list[CpioEntry], new_entry: CpioEntry) -> None:
    for idx, entry in enumerate(entries):
        if entry.name == new_entry.name:
            new_entry.fields["ino"] = entry.fields["ino"]
            new_entry.fields["uid"] = entry.fields["uid"]
            new_entry.fields["gid"] = entry.fields["gid"]
            new_entry.fields["mtime"] = entry.fields["mtime"]
            entries[idx] = new_entry
            return
    entries.append(new_entry)


def main() -> int:
    orig_boot = open(ORIG_BOOT_IMG, "rb").read()
    orig_kimg = open(ORIG_KIMG, "rb").read()
    orig_boot_cpio = open(ORIG_BOOT_CPIO, "rb").read()

    # 1. Patch inner boot.cpio (kept uncompressed; shared context/rc files untouched).
    boot_entries, _ = parse_cpio(orig_boot_cpio)
    by_name = {e.name: e for e in boot_entries}

    by_name["init.environ.rc"].data = open(DONOR_ENVIRON_RC, "rb").read()
    by_name["default.prop"].data = patch_default_prop(by_name["default.prop"].data.decode("utf-8")).encode("utf-8")
    by_name["fstab.smdk4210"].data = patch_fstab(by_name["fstab.smdk4210"].data.decode("utf-8")).encode("utf-8")
    by_name["init.rc"].data = patch_init_rc(by_name["init.rc"].data.decode("utf-8")).encode("utf-8")

    upsert_entry(boot_entries, make_reg_entry("oneui_bootlog.rc", open(BOOTLOG_RC, "rb").read(), 0o644))
    upsert_entry(boot_entries, make_reg_entry("sbin/oneui_bootlog.sh", open(BOOTLOG_SH, "rb").read(), 0o755))

    by_name = {e.name: e for e in boot_entries}
    for name in STRIP_MODIFIED_ENTRIES:
        if name in by_name:
            by_name[name].data = strip_comments(by_name[name].data.decode("utf-8")).encode("utf-8")
    if "sbin/oneui_bootlog.sh" in by_name:
        by_name["sbin/oneui_bootlog.sh"].data = strip_comments(
            by_name["sbin/oneui_bootlog.sh"].data.decode("utf-8"), keep_shebang=True
        ).encode("utf-8")

    new_boot_cpio = build_cpio(boot_entries, pad_to_512=False)
    print(f"Inner boot.cpio (uncompressed): {len(orig_boot_cpio)} -> {len(new_boot_cpio)} B")
    if len(new_boot_cpio) > len(orig_boot_cpio):
        raise RuntimeError(
            f"Inner boot.cpio ({len(new_boot_cpio)}) exceeds original ({len(orig_boot_cpio)})"
        )

    # 2. Patch outer initramfs inside kernel Image.
    outer_entries, outer_end = parse_cpio(orig_kimg, OUTER_CPIO_START)
    if outer_end != OUTER_CPIO_END:
        raise RuntimeError(f"Unexpected outer cpio end: 0x{outer_end:x} != 0x{OUTER_CPIO_END:x}")

    patched_rec_sha = None
    orig_mmc_count = sum(1 for e in outer_entries if e.name.startswith("dev/block/mmcblk"))
    new_outer_entries: list[CpioEntry] = []
    for entry in outer_entries:
        if entry.name == "stage1/recovery.cpio":
            entry.data = patch_recovery_cpio(entry.data)
            patched_rec_sha = hashlib.sha256(entry.data).hexdigest()
            new_outer_entries.append(entry)
        elif entry.name == "stage1/init":
            entry.data = NEW_STAGE1_INIT.encode("utf-8")
            new_outer_entries.append(entry)
        elif entry.name == "stage1/boot.cpio":
            entry.data = new_boot_cpio
            new_outer_entries.append(entry)
        else:
            new_outer_entries.append(entry)

    new_outer_cpio = build_cpio(new_outer_entries, pad_to_512=False)
    slot_size = OUTER_CPIO_END - OUTER_CPIO_START
    if len(new_outer_cpio) > slot_size:
        raise RuntimeError(f"Outer cpio ({len(new_outer_cpio)}) exceeds slot ({slot_size})")

    new_kimg = bytearray(orig_kimg)
    new_kimg[OUTER_CPIO_START:OUTER_CPIO_END] = b"\x00" * slot_size
    new_kimg[OUTER_CPIO_START : OUTER_CPIO_START + len(new_outer_cpio)] = new_outer_cpio
    print(
        f"Outer initramfs slot: used {len(new_outer_cpio)} / {slot_size} B "
        f"(headroom={slot_size - len(new_outer_cpio)} B)"
    )

    # 3. Recompress kernel Image with LZMA1 (dict=64M, preset=9 non-extreme).
    lzma_span = LZMA_END - LZMA_START
    filters = [{"id": lzma.FILTER_LZMA1, "lc": 3, "lp": 0, "pb": 2, "dict_size": 64 * 1024 * 1024, "preset": 9}]
    comp = lzma.compress(bytes(new_kimg), format=lzma.FORMAT_ALONE, filters=filters)
    print(f"LZMA dict=64M preset=9: {len(comp)} B vs span {lzma_span} B (headroom={lzma_span - len(comp)} B)")
    if len(comp) > lzma_span:
        raise RuntimeError(f"Recompressed LZMA kernel ({len(comp)}) exceeded span ({lzma_span})")

    new_boot = bytearray(orig_boot)
    new_boot[LZMA_START:LZMA_END] = b"\x00" * lzma_span
    new_boot[LZMA_START : LZMA_START + len(comp)] = comp

    os.makedirs(os.path.dirname(OUT_BOOT_IMG), exist_ok=True)
    with open(OUT_BOOT_IMG, "wb") as f:
        f.write(new_boot)

    # 4. Strict self-verification.
    out_bytes = open(OUT_BOOT_IMG, "rb").read()
    assert len(out_bytes) == len(orig_boot) == 8003684
    assert out_bytes[:LZMA_START] == orig_boot[:LZMA_START]
    assert out_bytes[LZMA_END:] == orig_boot[LZMA_END:]

    dec = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE)
    decompressed = dec.decompress(out_bytes[LZMA_START:])
    assert dec.eof, "LZMA stream did not reach EOF"
    assert decompressed == bytes(new_kimg), "Decompressed kernel mismatch"

    v_outer, _ = parse_cpio(decompressed, OUTER_CPIO_START)
    v_map = {e.name: e for e in v_outer}
    mmc_nodes = [e for e in v_outer if e.name.startswith("dev/block/mmcblk")]
    assert len(mmc_nodes) == orig_mmc_count == 15, f"Expected {orig_mmc_count} mmcblk nodes, got {len(mmc_nodes)}"
    for node in mmc_nodes:
        assert node.fields["rdevmajor"] == 179, f"Bad rmajor on {node.name}"
    assert hashlib.sha256(v_map["stage1/recovery.cpio"].data).hexdigest() == patched_rec_sha
    rec_list = subprocess.run(
        ["cpio", "-it"], input=v_map["stage1/recovery.cpio"].data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True
    ).stdout.decode("utf-8")
    assert "sbin/adbd" in set(rec_list.splitlines()) and "prop.default" in set(rec_list.splitlines())

    v_boot_cpio = v_map["stage1/boot.cpio"].data
    cpio_list = subprocess.run(
        ["cpio", "-it"], input=v_boot_cpio, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True
    ).stdout.decode("utf-8")
    listed = set(cpio_list.splitlines())
    for required in (
        "oneui_bootlog.rc",
        "sbin/oneui_bootlog.sh",
        "init.environ.rc",
        "default.prop",
        "init",
        "fstab.smdk4210",
    ):
        assert required in listed, f"Missing {required} in repacked stage1/boot.cpio"

    print(
        f"Verified {OUT_BOOT_IMG}: {len(out_bytes)} B, LZMA={len(comp)}/{lzma_span} B, "
        f"{len(mmc_nodes)} mmcblk nodes OK, recovery.cpio SHA256 OK, boot.cpio entries={len(listed)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
