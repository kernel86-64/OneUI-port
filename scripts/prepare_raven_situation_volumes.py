#!/usr/bin/env python3
"""Prepare raven-calibrated Samsung situation_audio_policy_volumes_sec.xml and sec_audio_volume_curve.xml."""
import hashlib
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DONOR_VENDOR = ROOT / "inputs/samsung/S947BXXU6ZZKN/vendor.img"
DUMP_EROFS = ROOT / "tools/host/usr/bin/dump.erofs"
SRC_STAGE = ROOT / "out/stage/raven-bootstrap-live-v3"
DST_STAGE = ROOT / "out/stage/raven-bootstrap-live-v5"

# Pixel 6 Pro (raven) speaker has lower hardware gain than Galaxy S26's amp;
# S26's speaker tables (-56..-32 dB) are barely audible on raven.
# Calibrate AUDIO_STREAM_SYSTEM speaker curves to a smooth 36 dB log ramp
# from step 1 (quiet) to step 15 (loud/clear), with step 0 = 0 (mute).
RAVEN_SPEAKER_MAX15 = {
    "stv_low_battery": 1150,         # ~ -11.0 dB at 15, -47.0 dB at 1
    "stv_unlock_screen": 1150,       # ~ -11.0 dB at 15, -47.0 dB at 1
    "stv_lock_screen": 1280,         # ~ -10.1 dB at 15, -46.1 dB at 1
    "stv_keyboard": 1400,            # ~  -9.3 dB at 15, -45.3 dB at 1
    "stv_charger_connection": 1400,  # ~  -9.3 dB at 15, -45.3 dB at 1
    "stv_touch_tone": 1600,          # ~  -8.2 dB at 15, -44.2 dB at 1
    "stv_key_tone": 1600,            # ~  -8.2 dB at 15, -44.2 dB at 1
}
DYNAMIC_RANGE_DB = 36.0


def build_curve(max15: int) -> list[int]:
    vals = [0]
    for step in range(1, 16):
        frac = (step - 1) / 14.0
        db_below_max = -DYNAMIC_RANGE_DB * (1.0 - frac)
        v = round(max15 * (10.0 ** (db_below_max / 20.0)))
        vals.append(max(1, min(4096, v)))
    return vals


def calibrate_situation_xml(raw_xml: str) -> str:
    updated = 0

    def replace_sit(match: re.Match) -> str:
        nonlocal updated
        sit_type = match.group(1)
        body = match.group(2)
        if sit_type not in RAVEN_SPEAKER_MAX15:
            return match.group(0)
        curve = build_curve(RAVEN_SPEAKER_MAX15[sit_type])
        curve_str = ", ".join(f"{v:4d}" for v in curve)

        def replace_spk(vol_match: re.Match) -> str:
            nonlocal updated
            updated += 1
            return (
                '<volume device="AUDIO_DEVICE_OUT_SPEAKER">\n'
                f"                {curve_str}\n"
                "            </volume>"
            )

        new_body = re.sub(
            r'<volume\s+device="AUDIO_DEVICE_OUT_SPEAKER">.*?</volume>',
            replace_spk,
            body,
            count=1,
            flags=re.S,
        )
        return f'<situation type="{sit_type}" stream="AUDIO_STREAM_SYSTEM">{new_body}</situation>'

    out = re.sub(
        r'<situation\s+type="([^"]+)"\s+stream="AUDIO_STREAM_SYSTEM">(.*?)</situation>',
        replace_sit,
        raw_xml,
        flags=re.S,
    )
    if updated != len(RAVEN_SPEAKER_MAX15):
        raise RuntimeError(f"Expected {len(RAVEN_SPEAKER_MAX15)} speaker curves updated, got {updated}")
    return out


def main() -> None:
    if DST_STAGE.exists():
        shutil.rmtree(DST_STAGE)
    shutil.copytree(SRC_STAGE, DST_STAGE)
    manifest = json.loads((DST_STAGE / "manifest.json").read_text())

    sit_raw = subprocess.check_output(
        [str(DUMP_EROFS), "--cat", "--path=/etc/situation_audio_policy_volumes_sec.xml", str(DONOR_VENDOR)]
    ).decode("utf-8")
    sit_cal = calibrate_situation_xml(sit_raw).encode("utf-8")

    curve_raw = subprocess.check_output(
        [str(DUMP_EROFS), "--cat", "--path=/etc/sec_audio_volume_curve.xml", str(DONOR_VENDOR)]
    )

    for name, data in (
        ("situation_audio_policy_volumes_sec.xml", sit_cal),
        ("sec_audio_volume_curve.xml", curve_raw),
    ):
        out_path = DST_STAGE / "vendor/etc" / name
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(data)
        manifest["files"].append(
            {
                "path": f"vendor/etc/{name}",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "mode": "0644",
                "uid": 0,
                "gid": 0,
                "selinux": "u:object_r:vendor_configs_file:s0",
            }
        )

    manifest["total_bytes"] = sum(f["bytes"] for f in manifest["files"])
    manifest["samsung_situation_volume_xmls"] = "raven-calibrated-36db"
    (DST_STAGE / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"stage": str(DST_STAGE), "files": len(manifest["files"]), "calibrated": list(RAVEN_SPEAKER_MAX15)}))


if __name__ == "__main__":
    main()
