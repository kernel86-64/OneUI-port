#!/usr/bin/env python3
"""Remove permissive kernel cmdline flags from raven-recovery-adb-v3.img while keeping authenticated ADB recovery."""
import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_SRC = "e8b650b7e88934a6d3842d0623c348e64228a53dafa4aca3935caf1e7797b610"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    source = ROOT / "out/boot/raven-recovery-adb-v3.img"
    output = ROOT / "out/boot/raven-recovery-adb-enforcing-v1.img"
    report_path = ROOT / "reports/bringup/slim-v1/selinux/vendor_boot-enforcing-v1.json"

    data = source.read_bytes()
    if sha(data) != EXPECTED_SRC or len(data) != 67108864:
        raise ValueError("Expected exact raven-recovery-adb-v3.img")

    helper = ROOT / "pixel-oneui9-port-kit/scripts/patch_vendor_boot.py"
    spec = importlib.util.spec_from_file_location("raven_boot_parser", helper)
    kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit)
    original_sections = kit.split_image(data)

    old = data[28:2076].split(b"\0", 1)[0]
    suffix = b" enforcing=0 androidboot.selinux=permissive"
    if not old.endswith(suffix):
        raise ValueError(f"Unexpected cmdline tail: {old!r}")
    new = old[: -len(suffix)]
    if b"enforcing=0" in new or b"permissive" in new:
        raise ValueError(f"Permissive token still in cmdline: {new!r}")

    candidate = bytearray(data)
    candidate[28:2076] = new + bytes(2048 - len(new))

    with tempfile.TemporaryDirectory(prefix="raven-enforcing-boot-", dir="/dev/shm") as tmp:
        staged = Path(tmp) / "vendor_boot.img"
        staged.write_bytes(candidate)
        subprocess.run(["avbtool", "erase_footer", "--image", str(staged)], check=True)
        subprocess.run(
            [
                "avbtool",
                "add_hash_footer",
                "--image",
                str(staged),
                "--partition_size",
                str(len(data)),
                "--partition_name",
                "vendor_boot",
                "--algorithm",
                "NONE",
            ],
            check=True,
        )
        verify = subprocess.run(["avbtool", "verify_image", "--image", str(staged)], check=True, capture_output=True, text=True)
        final = staged.read_bytes()

    after = kit.split_image(final)
    expected_header = bytearray(original_sections[0])
    expected_header[28:2076] = candidate[28:2076]
    if len(final) != len(data) or after[0] != expected_header or after[1:] != original_sections[1:]:
        raise ValueError("Unexpected change outside command line and AVB metadata")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".enforcing-boot-", dir=output.parent) as tmp:
        staged = Path(tmp) / "vendor_boot.img"
        staged.write_bytes(final)
        os.replace(staged, output)

    report = {
        "source": str(source),
        "source_sha256": EXPECTED_SRC,
        "output": str(output),
        "output_sha256": sha(final),
        "size_bytes": len(final),
        "cmdline_before": old.decode(),
        "cmdline_after": new.decode(),
        "authenticated_recovery_preserved": True,
        "avb_verify_output": (verify.stdout + verify.stderr).strip(),
    }
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
