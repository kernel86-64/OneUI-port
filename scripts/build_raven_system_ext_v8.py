#!/usr/bin/env python3
"""Build system_ext-raven-shannon-v36.img adding dynamic ril.ICC_TYPE0/1 sync from gsm.sim.state."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v35.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v36.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v36/image"
    replaced = {
        "etc/init/raven-shannon-ims.rc": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.rc",
            "5b1dd0eb9742e42509dbb40902cb42d6397473b566c261bfaf4ce364fc9a2b9a",
            "80aa18ecdf66b0938685b1e09f9a218811a058c62b9d2068a0f70291f7c84d40",
        ),
    }
    added = {
        "bin/raven-sync-sim-props.sh": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-sync-sim-props.sh",
            "ac26699b20f3627f9846c4408f5b05fdc0f9ccb3c66f4606e10a9b284bd014c3",
            {"uid": 0, "gid": 2000, "mode": "0755", "selinux": "u:object_r:system_file:s0"},
        ),
    }
    sys_cur = ROOT / "out/repacked/system-raven-slim-enforcing-v14.img"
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
        "bfef67e7d404b3425ac474a098ef16ac1e7aade984ba42f68bac18b468fbff49",
        replaced,
        added,
        free_now,
    )


if __name__ == "__main__":
    main()
