#!/usr/bin/env python3
"""Build system_ext-raven-shannon-v35.img with sepolicy v29, EUR OMC metadata, and /efs/FactoryApp battery cycle/date sync."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v34.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v35.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v35/image"
    replaced = {
        "etc/selinux/system_ext_sepolicy.cil": (
            ROOT / "out/patches/raven-sepolicy-v29/system_ext_sepolicy.cil",
            "13294762d03fa447fb6f5282858aea569c151554288307ab7930635425258555",
            "24aeabc6b572c348bf5cff7b8c1a74ab2778bcbee380833d8e560fad58554a48",
        ),
        "etc/init/raven-shannon-ims.rc": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.rc",
            "a71e2d7dddeff8f8f8b1be5d597ec98c8009248a310dd6b582e324ed206dda8a",
            "5b1dd0eb9742e42509dbb40902cb42d6397473b566c261bfaf4ce364fc9a2b9a",
        ),
        "etc/build.prop": (
            ROOT / "out/patches/raven-shannon-ims-v1/system_ext_build.prop",
            "18bbcea6a12bc87e8fee100045a42dbd958872b867a1676e9c50bb2a22fc4caa",
            "e7682ed94cd4477ccc6be2b863456d1898a8f203945ccbb863174fdb6239ce5d",
        ),
    }
    added = {
        "etc/customer.xml": (
            ROOT / "out/patches/raven-shannon-ims-v1/customer.xml",
            "048cbccf56403002379239ee179b65bb2196cf9ccb6063c3649ceabd7ff05ad8",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
        "bin/raven-sync-batt-info.sh": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-sync-batt-info.sh",
            "8053ce077fc1292edb53cb7011a5aa996a4d3c2e134d72cdc52e8094a9d4682e",
            {"uid": 0, "gid": 2000, "mode": "0755", "selinux": "u:object_r:system_file:s0"},
        ),
    }
    sys_cur = ROOT / "out/repacked/system-raven-slim-enforcing-v13.img"
    prod_cur = ROOT / "out/repacked/product-raven-slim-v7.img"
    free_now = (
        budget["free"]
        - (sys_cur.stat().st_size - budget["sizes"]["system"])
        - (prod_cur.stat().st_size - budget["sizes"]["product"])
        - (sysext_src.stat().st_size - budget["sizes"]["system_ext"])
    )
    run_incremental(
        sysext_src,
        sysext_dst,
        sysext_rep,
        "5ea1ee263c8d58cc2d20f18fca3c89881921fa5ccb5239d11cf323cdaf744e18",
        replaced,
        added,
        free_now,
    )


if __name__ == "__main__":
    main()
