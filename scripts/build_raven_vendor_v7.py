#!/usr/bin/env python3
"""Build out/vendor/raven-bootstrap-v7.img by replacing /lib64/libsamsung_vibrator_ext.so with raven SEP->cs40l25 translator."""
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


def main() -> None:
    source = ROOT / "out/vendor/raven-bootstrap-v6.img"
    output = ROOT / "out/vendor/raven-bootstrap-v11.img"
    so_src = ROOT / "out/compat/raven-vibrator-v2/libsamsung_vibrator_ext.so"
    report = ROOT / "reports/raven-bootstrap-vendor-v11.json"
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")
    so_bytes = so_src.read_bytes()
    expected_sha = sha(so_bytes)

    helper = load_vendor_helpers()
    reserve = load_reserve_helpers(helper)
    spec = importlib.util.spec_from_file_location("raven_vendor_writer", KIT / "scripts/patch_vendor_hardware_debug.py")
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)

    with tempfile.TemporaryDirectory(prefix=".raven-vendor-v7-", dir=output.parent) as tmp:
        work = Path(tmp)
        image = work / "vendor.img"
        with source.open("rb") as src, image.open("xb") as dst:
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())
        run(["avbtool", "erase_footer", "--image", image])
        writer.write_ext4_file(
            image,
            "/lib64/libsamsung_vibrator_ext.so",
            so_src,
            "0100644",
            0,
            0,
            "u:object_r:vendor_file:s0",
            work,
        )
        with helper.FS(str(image)) as fs:
            inode = fs.stat("/lib64/libsamsung_vibrator_ext.so")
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
            "replaced": "/lib64/libsamsung_vibrator_ext.so",
            "so_sha256": expected_sha,
            "filesystem": geometry,
            "avb_info": final_info,
        }, indent=2) + "\n")
    print(json.dumps({"output": str(output), "so_sha256": expected_sha, "available_bytes": geometry["available_bytes"]}))


if __name__ == "__main__":
    main()
