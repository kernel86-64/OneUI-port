#!/usr/bin/env python3
"""Build out/vendor/raven-bootstrap-v14.img adding vendor.memtrack-default to raven-bootstrap.rc.

Some custom gs101 kernels (e.g. haru86hm) hide /vendor/etc/init/memtrack.rc at the VFS
layer while /vendor/etc/vintf/manifest/memtrack.xml remains visible, causing system_server's
MemtrackProxyService to block indefinitely waiting for IMemtrack/default. Defining the same
service name in raven-bootstrap.rc starts the real Pixel memtrack HAL on such kernels and
is cleanly ignored as a duplicate on stock kernels where memtrack.rc is already parsed.
"""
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


MEMTRACK_BLOCK = """
# Ensure Pixel memtrack HAL starts even on custom kernels (e.g. haru86hm) that hide
# /vendor/etc/init/memtrack.rc. On stock kernels init ignores this duplicate service name.
service vendor.memtrack-default /vendor/bin/hw/android.hardware.memtrack-service.pixel
    class hal
    user graphics
    group system
    task_profiles ServiceCapacityLow
"""


def main() -> None:
    source = ROOT / "out/vendor/raven-bootstrap-v13.img"
    output = ROOT / "out/vendor/raven-bootstrap-v14.img"
    report = ROOT / "reports/raven-bootstrap-vendor-v14.json"
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")

    helper = load_vendor_helpers()
    reserve = load_reserve_helpers(helper)
    spec = importlib.util.spec_from_file_location("raven_vendor_writer", KIT / "scripts/patch_vendor_hardware_debug.py")
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)

    with helper.FS(str(source)) as fs:
        old_inode = fs.stat("/etc/init/raven-bootstrap.rc")
        old_rc = helper.file_bytes(fs, old_inode).decode("utf-8")
    assert "vendor.memtrack-default" not in old_rc, "vendor.memtrack-default already in raven-bootstrap.rc"
    new_rc_bytes = (old_rc.rstrip("\n") + "\n" + MEMTRACK_BLOCK).encode("utf-8")
    expected_sha = sha(new_rc_bytes)

    with tempfile.TemporaryDirectory(prefix=".raven-vendor-v14-", dir=output.parent) as tmp:
        work = Path(tmp)
        rc_src = work / "raven-bootstrap.rc"
        rc_src.write_bytes(new_rc_bytes)

        image = work / "vendor.img"
        with source.open("rb") as src, image.open("xb") as dst:
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())
        run(["avbtool", "erase_footer", "--image", image])
        writer.write_ext4_file(
            image,
            "/etc/init/raven-bootstrap.rc",
            rc_src,
            "0100644",
            0,
            0,
            "u:object_r:vendor_configs_file:s0",
            work,
        )
        with helper.FS(str(image)) as fs:
            inode = fs.stat("/etc/init/raven-bootstrap.rc")
            assert sha(helper.file_bytes(fs, inode)) == expected_sha
            assert (inode.uid, inode.gid, stat.S_IMODE(inode.mode)) == (0, 0, 0o644)
            assert fs.selinux_label(inode).decode().rstrip("\0") == "u:object_r:vendor_configs_file:s0"
            assert fs.stat("/bin/hw/android.hardware.memtrack-service.pixel") is not None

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
        "replaced": "/etc/init/raven-bootstrap.rc",
        "rc_sha256": expected_sha,
        "filesystem": geometry,
        "avb_info": final_info,
    }, indent=2) + "\n")
    print(json.dumps({"output": str(output), "rc_sha256": expected_sha, "available_bytes": geometry["available_bytes"]}))


if __name__ == "__main__":
    main()
