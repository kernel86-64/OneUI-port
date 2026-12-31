#!/usr/bin/env python3
"""Build out/vendor/raven-bootstrap-v18.img removing /etc/vintf/manifest/android.hardware.dumpstate-service.xml.

haru86hm hides /vendor/etc/init/android.hardware.dumpstate-service.rc at the VFS layer, while
leaving the VINTF declaration visible. This caused Developer Options'
EnableVerboseVendorLoggingPreferenceController to block in
ServiceManager.waitForDeclaredService(IDumpstateDevice/default) for >10s (ANR).
Removing the unused dumpstate VINTF manifest entry makes waitForDeclaredService return null
immediately (<1ms) with zero ANR.
"""
import fcntl
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from vendor_tools import ROOT, load_reserve_helpers, load_vendor_helpers


def run(args) -> str:
    r = subprocess.run(list(map(str, args)), capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    return r.stdout + r.stderr


def main() -> None:
    source = ROOT / "out/vendor/raven-bootstrap-v17.img"
    output = ROOT / "out/vendor/raven-bootstrap-v18.img"
    report = ROOT / "reports/raven-bootstrap-vendor-v18.json"
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")

    helper = load_vendor_helpers()
    reserve = load_reserve_helpers(helper)
    target_path = "/etc/vintf/manifest/android.hardware.dumpstate-service.xml"

    with helper.FS(str(source)) as fs:
        assert fs.stat(target_path) is not None, f"Missing {target_path} in source"

    with tempfile.TemporaryDirectory(prefix=".raven-vendor-v18-", dir=output.parent) as tmp:
        work = Path(tmp)
        image = work / "vendor.img"
        with source.open("rb") as src, image.open("xb") as dst:
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())
        run(["avbtool", "erase_footer", "--image", image])
        run(["debugfs", "-w", "-R", f"rm {target_path}", image])
        run(["e2fsck", "-fy", image])

        with helper.FS(str(image)) as fs:
            try:
                fs.stat(target_path)
                raise AssertionError(f"{target_path} still exists!")
            except FileNotFoundError:
                pass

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
        "removed": target_path,
        "filesystem": geometry,
        "avb_info": final_info,
    }, indent=2) + "\n")
    print(json.dumps({"output": str(output), "removed": target_path, "available_bytes": geometry["available_bytes"]}))


if __name__ == "__main__":
    main()
