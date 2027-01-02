#!/usr/bin/env python3
"""Build system-raven-slim-enforcing-v16.img with telephony-common.jar v2 (AOSP sendSMS instead of missing Samsung SEH_MESSAGING)."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sys_src = ROOT / "out/repacked/system-raven-slim-enforcing-v15.img"
    sys_dst = ROOT / "out/repacked/system-raven-slim-enforcing-v16.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/enforcing-v16/image"
    sysext_cur = ROOT / "out/repacked/system_ext-raven-shannon-v38.img"
    prod_cur = ROOT / "out/repacked/product-raven-slim-v7.img"

    free_now = (
        budget["free"]
        - (sys_src.stat().st_size - budget["sizes"]["system"])
        - (prod_cur.stat().st_size - budget["sizes"]["product"])
        - (sysext_cur.stat().st_size - budget["sizes"]["system_ext"])
    )
    replaced = {
        "system/framework/telephony-common.jar": (
            ROOT / "out/framework/raven-telephony-v2/telephony-common.jar",
            "ed5014489cee650ae1d3d7e3aaf3378ed928f1a03ef881a3dca148145c4b16d9",
            "2fbfae0d1f13b17f5b24549cfe3b2cb122b92c41c95330609ac48ad275bb1cc7",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "df44310f6235845d3eb82afdf1c8e8e4e4273517e99a825e9af037ea865de3f5",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
