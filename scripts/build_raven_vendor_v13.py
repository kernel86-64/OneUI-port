#!/usr/bin/env python3
"""Compile raven ISehHealth extension (PowerShare + USB-C water detection) and build out/vendor/raven-bootstrap-v13.img."""
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import tempfile
from pathlib import Path

from vendor_tools import KIT, ROOT, load_reserve_helpers, load_vendor_helpers


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def run(args) -> str:
    r = subprocess.run(list(map(str, args)), capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    return r.stdout + r.stderr


def symbols(path: Path, undefined: bool) -> set[str]:
    result: set[str] = set()
    text = subprocess.check_output(["readelf", "--dyn-syms", "-W", str(path)], text=True)
    for line in text.splitlines():
        fields = line.split()
        if len(fields) > 7 and fields[0].endswith(":") and (fields[6] == "UND") == undefined:
            if fields[4] in ("GLOBAL", "WEAK"):
                result.add(fields[7].split("@")[0])
    return result


def build_health_so() -> Path:
    cpp = ROOT / "patches/compat/raven_health_ext.cpp"
    mapfile = KIT / "compat/samsung-health/samsung_health_ext.map"
    binder = ROOT / "work/native-inputs/raven/system/system/lib64/libbinder_ndk.so"
    donor_binder = ROOT / "work/native-inputs/samsung/system/lib64/libbinder_ndk.so"
    out_dir = ROOT / "out/compat/raven-health-v3"
    out_dir.mkdir(parents=True, exist_ok=True)
    so_out = out_dir / "libsamsung_health_ext.so"

    clang = ROOT / "tools/ndk/android-ndk-r23b/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android31-clang++"
    run([
        clang,
        "-std=c++17",
        "-O2",
        "-fPIC",
        "-shared",
        "-fno-exceptions",
        "-fno-rtti",
        "-nostdlib++",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Wl,-soname,libsamsung_health_ext.so",
        f"-Wl,--version-script={mapfile}",
        "-Wl,--no-undefined",
        "-Wl,-z,relro,-z,now",
        str(cpp),
        str(binder),
        "-llog",
        "-ldl",
        "-o",
        str(so_out),
    ])

    needed_out = run(["readelf", "-d", str(so_out)])
    needed = {line.split("[", 1)[1].split("]", 1)[0] for line in needed_out.splitlines() if "(NEEDED)" in line}
    allowed_needed = {"libbinder_ndk.so", "liblog.so", "libdl.so", "libm.so", "libc.so"}
    assert needed <= allowed_needed, f"Unexpected DT_NEEDED in {so_out}: {sorted(needed - allowed_needed)}"

    exports = symbols(donor_binder, False)
    imports = {s for s in symbols(so_out, True) if s.startswith(("AIBinder", "AParcel", "AStatus", "AServiceManager"))}
    missing = sorted(imports - exports)
    assert not missing, f"Missing donor binder exports: {missing}"
    assert "AArch64" in run(["readelf", "-h", str(so_out)])
    return so_out


def main() -> None:
    so_src = build_health_so()
    so_bytes = so_src.read_bytes()
    expected_sha = sha(so_bytes)

    source = ROOT / "out/vendor/raven-bootstrap-v12.img"
    output = ROOT / "out/vendor/raven-bootstrap-v13.img"
    report = ROOT / "reports/raven-bootstrap-vendor-v13.json"
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")

    helper = load_vendor_helpers()
    reserve = load_reserve_helpers(helper)
    spec = importlib.util.spec_from_file_location("raven_vendor_writer", KIT / "scripts/patch_vendor_hardware_debug.py")
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)

    with tempfile.TemporaryDirectory(prefix=".raven-vendor-v13-", dir=output.parent) as tmp:
        work = Path(tmp)
        image = work / "vendor.img"
        with source.open("rb") as src, image.open("xb") as dst:
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())
        run(["avbtool", "erase_footer", "--image", image])
        writer.write_ext4_file(
            image,
            "/lib64/libsamsung_health_ext.so",
            so_src,
            "0100644",
            0,
            0,
            "u:object_r:vendor_file:s0",
            work,
        )
        with helper.FS(str(image)) as fs:
            inode = fs.stat("/lib64/libsamsung_health_ext.so")
            assert sha(helper.file_bytes(fs, inode)) == expected_sha
            assert (inode.uid, inode.gid, stat.S_IMODE(inode.mode)) == (0, 0, 0o644)
            assert fs.selinux_label(inode).decode().rstrip("\0") == "u:object_r:vendor_file:s0"
        geometry = reserve.geometry(image)
        assert geometry["available_bytes"] >= 100 * 1024**2 and not geometry["shared_blocks"]
        info = run(["avbtool", "info_image", "--image", source])
        salt = re.search(r"^\s*Salt:\s*([0-9a-f]+)\s*$", info, re.M)
        args = [
            "avbtool", "add_hashtree_footer", "--image", image,
            "--partition_name", "vendor",
            "--partition_size", source.stat().st_size,
            "--algorithm", "NONE",
            "--hash_algorithm", "sha256",
            "--do_not_generate_fec",
        ]
        if salt:
            args += ["--salt", salt[1]]
        for key, value in re.findall(r"^\s*Prop: (\S+) -> '(.*)'$", info, re.M):
            args += ["--prop", key + ":" + value]
        run(args)
        final_info = run(["avbtool", "info_image", "--image", image])
        assert image.stat().st_size == source.stat().st_size
        with image.open("rb") as f:
            os.fsync(f.fileno())
        os.link(image, output)
        report.write_text(json.dumps({
            "source": str(source),
            "output": str(output),
            "size_bytes": output.stat().st_size,
            "replaced": "/lib64/libsamsung_health_ext.so",
            "so_sha256": expected_sha,
            "filesystem": geometry,
            "avb_info": final_info,
        }, indent=2) + "\n")
    print(json.dumps({"output": str(output), "so_sha256": expected_sha, "available_bytes": geometry["available_bytes"]}))


if __name__ == "__main__":
    main()
