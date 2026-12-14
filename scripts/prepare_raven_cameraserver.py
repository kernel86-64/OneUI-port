"""Patch Samsung cameraserver to use standard android.request.availableSessionKeys.

Samsung's cameraserver defaults to querying the vendor tag
"samsung.android.request.availableSessionKeys" when tag 0x150005 is absent/zero.
On Pixel 6 Pro (raven), Google's Lyric HAL only exposes the standard
"android.request.availableSessionKeys" tag, causing filterSessionParams() to
strip all session parameters (including AE_TARGET_FPS_RANGE for 60fps video and
IsCameraApp1P).

This guarded 1-byte patch adjusts the immediate in `add x9, x9, #0x3ca` at
0x355250 to `#0x3d2`, pointing 8 bytes later to "android.request.availableSessionKeys".
"""
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "work/raven-camera-audit/cameraserver"
OUT_DIR = ROOT / "out/patches/raven-cameraserver-v1"
TARGET = OUT_DIR / "cameraserver"
REPORT = ROOT / "reports/bringup/slim-v1/camera/cameraserver-session-keys-v1.json"

EXPECTED_SOURCE_SHA256 = "0c4cf427a5bbbf9fc5faa83806438678b773e95c0f1d00f0676e2d891993dc58"
STR_OFFSET = 0x323CA
ADRP_OFFSET = 0x35524C
ADD_OFFSET = 0x355250
EXPECTED_ADRP = 0xB0FFE6E9  # adrp x9, 0x32000
EXPECTED_ADD = 0x910F2929   # add x9, x9, #0x3ca
PATCHED_ADD = 0x910F4929    # add x9, x9, #0x3d2


def main() -> None:
    data = bytearray(SOURCE.read_bytes())
    src_sha = hashlib.sha256(data).hexdigest()
    assert src_sha == EXPECTED_SOURCE_SHA256, f"Unexpected cameraserver SHA256: {src_sha}"

    expected_str = b"samsung.android.request.availableSessionKeys\x00"
    actual_str = bytes(data[STR_OFFSET : STR_OFFSET + len(expected_str)])
    assert actual_str == expected_str, f"Unexpected string at {hex(STR_OFFSET)}: {actual_str!r}"
    assert bytes(data[STR_OFFSET + 8 : STR_OFFSET + len(expected_str)]) == b"android.request.availableSessionKeys\x00"

    adrp_insn, add_insn = struct.unpack_from("<II", data, ADRP_OFFSET)
    assert adrp_insn == EXPECTED_ADRP, f"Unexpected adrp at {hex(ADRP_OFFSET)}: {hex(adrp_insn)}"
    assert add_insn == EXPECTED_ADD, f"Unexpected add at {hex(ADD_OFFSET)}: {hex(add_insn)}"

    struct.pack_into("<I", data, ADD_OFFSET, PATCHED_ADD)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TARGET.write_bytes(data)
    TARGET.chmod(0o755)
    dst_sha = hashlib.sha256(data).hexdigest()

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    report_obj = {
        "source": str(SOURCE),
        "output": str(TARGET),
        "source_sha256": src_sha,
        "output_sha256": dst_sha,
        "size_bytes": len(data),
        "patch_offset": hex(ADD_OFFSET),
        "before_insn": hex(EXPECTED_ADD),
        "after_insn": hex(PATCHED_ADD),
        "string_before": "samsung.android.request.availableSessionKeys",
        "string_after": "android.request.availableSessionKeys",
    }
    REPORT.write_text(json.dumps(report_obj, indent=2) + "\n")
    print(json.dumps(report_obj, indent=2))


if __name__ == "__main__":
    main()
