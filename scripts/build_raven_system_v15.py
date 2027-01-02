#!/usr/bin/env python3
"""Build system-raven-slim-enforcing-v15.img with services.jar v16 (perceptual gamma 2.2 brightness curve)."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sys_src = ROOT / "out/repacked/system-raven-slim-enforcing-v14.img"
    sys_dst = ROOT / "out/repacked/system-raven-slim-enforcing-v15.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/enforcing-v15/image"
    sysext_cur = ROOT / "out/repacked/system_ext-raven-shannon-v38.img"
    prod_cur = ROOT / "out/repacked/product-raven-slim-v7.img"

    free_now = (
        budget["free"]
        - (sys_src.stat().st_size - budget["sizes"]["system"])
        - (prod_cur.stat().st_size - budget["sizes"]["product"])
        - (sysext_cur.stat().st_size - budget["sizes"]["system_ext"])
    )
    replaced = {
        "system/framework/services.jar": (
            ROOT / "out/framework/raven-services-v16/services.jar",
            "9da103c0297de845245f33f1d1f31316e033d7531e01a46963dace18fce96b9d",
            "b7f743bca78925945e4fbff14c7cbf59ce08475429ef1c889e2384aa1327e43e",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "8659b652a1aa8fdb17270d24a384615c88c48bbe4a97b6a17e85981fa8f8572d",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
