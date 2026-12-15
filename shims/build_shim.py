#!/usr/bin/env python3
"""Build libgui.so wrapper shim around base libgui.so (renamed to libgu0.so)."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_LIBGUI = os.path.join(ROOT, "base/rootfs/lib/libgui.so")
SHIM_SRC = os.path.join(ROOT, "shims/libshim_oneui_gui.c")
OUT_DIR = os.path.join(ROOT, "shims/out")
LIBGU0 = os.path.join(OUT_DIR, "libgu0.so")
LIBGUI = os.path.join(OUT_DIR, "libgui.so")
CLANG = os.environ.get("CLANG") or shutil.which("armv7a-linux-androideabi29-clang") or shutil.which("clang") or "clang"

SHT_DYNAMIC = 6
DT_NULL = 0
DT_SONAME = 14


def patch_elf32_soname(src_path: str, dst_path: str, old_name: bytes, new_name: bytes) -> None:
    """Copy an ELF32 shared library and patch its DT_SONAME string in-place."""
    if len(old_name) != len(new_name):
        raise ValueError("old_name and new_name must have identical byte length")

    shutil.copyfile(src_path, dst_path)
    data = bytearray(open(dst_path, "rb").read())

    if data[:4] != b"\x7fELF" or data[4] != 1:
        raise RuntimeError(f"Expected ELF32 file: {src_path}")

    e_shoff = struct.unpack_from("<I", data, 32)[0]
    e_shentsize, e_shnum, _e_shstrndx = struct.unpack_from("<HHH", data, 46)

    dyn_off = dyn_size = dyn_link = None
    shdrs: list[tuple[int, int, int, int]] = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        _sh_name, sh_type, _flags, _addr, sh_offset, sh_size, sh_link = struct.unpack_from(
            "<7I", data, off
        )
        shdrs.append((sh_type, sh_offset, sh_size, sh_link))
        if sh_type == SHT_DYNAMIC:
            dyn_off, dyn_size, dyn_link = sh_offset, sh_size, sh_link

    if dyn_off is None or dyn_link is None or dyn_link >= len(shdrs):
        raise RuntimeError(f"Missing .dynamic / .dynstr section in {src_path}")

    _str_type, dynstr_off, dynstr_size, _str_link = shdrs[dyn_link]

    soname_str_idx = None
    for pos in range(dyn_off, dyn_off + dyn_size, 8):
        d_tag, d_val = struct.unpack_from("<iI", data, pos)
        if d_tag == DT_NULL:
            break
        if d_tag == DT_SONAME:
            soname_str_idx = d_val
            break

    if soname_str_idx is None or soname_str_idx >= dynstr_size:
        raise RuntimeError(f"DT_SONAME not found in {src_path}")

    abs_off = dynstr_off + soname_str_idx
    expected = old_name + b"\x00"
    actual = bytes(data[abs_off : abs_off + len(expected)])
    if actual != expected:
        raise RuntimeError(f"Unexpected DT_SONAME bytes at 0x{abs_off:x}: {actual!r} != {expected!r}")

    data[abs_off : abs_off + len(new_name)] = new_name
    with open(dst_path, "wb") as f:
        f.write(data)
    os.chmod(dst_path, 0o644)
    print(f"Patched SONAME at 0x{abs_off:x}: {old_name.decode()} -> {new_name.decode()} ({dst_path})")


def build() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    patch_elf32_soname(BASE_LIBGUI, LIBGU0, b"libgui.so", b"libgu0.so")

    cmd = [
        CLANG,
        "--target=armv7a-linux-androideabi28",
        "-fuse-ld=lld",
        "-shared",
        "-nostdlib",
        "-fPIC",
        "-Wl,--no-as-needed",
        "-Wl,--hash-style=gnu",
        "-Wl,-soname,libgui.so",
        "-L",
        OUT_DIR,
        "-lgu0",
        "-o",
        LIBGUI,
        SHIM_SRC,
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    os.chmod(LIBGUI, 0o644)
    print(f"Built wrapper shim: {LIBGUI} ({os.path.getsize(LIBGUI)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
