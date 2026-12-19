#!/usr/bin/env python3
"""Compile all GT-N7000 Cortex-A9 native shims into shims/out/."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIMS_DIR = os.path.join(ROOT, "shims")
OUT_DIR = os.path.join(SHIMS_DIR, "out")


def find_ndk_clang() -> str:
    env = os.environ.get("NDK_CLANG") or os.environ.get("CLANG")
    if env and os.path.exists(env):
        return env
    for name in ("armv7a-linux-androideabi29-clang", "armv7a-linux-androideabi28-clang"):
        p = shutil.which(name)
        if p:
            return p
    ndk = os.environ.get("ANDROID_NDK_HOME") or os.environ.get("ANDROID_NDK_ROOT") or ""
    patterns = [
        os.path.join(ndk, "toolchains/llvm/prebuilt/*/bin/armv7a-linux-androideabi29-clang") if ndk else "",
        os.path.expanduser("~/Android/Sdk/ndk/*/toolchains/llvm/prebuilt/*/bin/armv7a-linux-androideabi29-clang"),
        os.path.expanduser("~/Projects/**/armv7a-linux-androideabi29-clang"),
    ]
    for pat in patterns:
        if not pat:
            continue
        hits = sorted(glob.glob(pat, recursive=True))
        if hits:
            return hits[-1]
    raise RuntimeError(
        "Android NDK armv7a-linux-androideabi29-clang not found. "
        "Set NDK_CLANG=/path/to/armv7a-linux-androideabi29-clang or ANDROID_NDK_HOME."
    )


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    clang = find_ndk_clang()
    print(f"Using NDK Clang: {clang}")

    common = ["-shared", "-fPIC", "-O2", "-mcpu=cortex-a9", "-mfpu=neon", "-mfloat-abi=softfp"]
    targets = [
        ("libnetd_sec_shim.c", "libnetd_sec_shim.so", []),
        ("libwpa_bcmdhd_fix.c", "libwpa_bcmdhd_fix.so", ["-ldl", "-llog"]),
        ("lights_n7000.c", "lights.smdk4210.so", ["-llog"]),
        ("memtrack_n7000.c", "memtrack.smdk4210.so", []),
        ("libsecril_n7000_wrap.c", "libsecril-n7000.so", ["-ldl", "-llog"]),
    ]

    for src_name, out_name, libs in targets:
        src = os.path.join(SHIMS_DIR, src_name)
        dst = os.path.join(OUT_DIR, out_name)
        cmd = [clang, *common, f"-Wl,-soname,{out_name}", "-o", dst, src, *libs]
        print(f"  [CC] {src_name} -> {out_name}")
        subprocess.check_call(cmd)

    # Also build libgui.so / libgu0.so wrapper if base/rootfs/lib/libgui.so is staged
    base_libgui = os.path.join(ROOT, "base/rootfs/lib/libgui.so")
    if os.path.isfile(base_libgui):
        env = os.environ.copy()
        env["CLANG"] = clang
        print("  [CC] libshim_oneui_gui.c -> libgui.so + libgu0.so")
        subprocess.check_call([sys.executable, os.path.join(SHIMS_DIR, "build_shim.py")], env=env)
    else:
        print("  [SKIP] libgui.so shim (extract base ROM first so base/rootfs/lib/libgui.so exists)")

    print(f"Done. Shims written to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
