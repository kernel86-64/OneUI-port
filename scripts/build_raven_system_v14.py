#!/usr/bin/env python3
"""Build system-raven-slim-enforcing-v14.img with services.jar v15 (Battery Information health % + IC auth)."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sys_src = ROOT / "out/repacked/system-raven-slim-enforcing-v13.img"
    sys_dst = ROOT / "out/repacked/system-raven-slim-enforcing-v14.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/enforcing-v14/image"
    sysext_cur = ROOT / "out/repacked/system_ext-raven-shannon-v35.img"
    prod_cur = ROOT / "out/repacked/product-raven-slim-v7.img"

    free_now = (
        budget["free"]
        - (sys_src.stat().st_size - budget["sizes"]["system"])
        - (prod_cur.stat().st_size - budget["sizes"]["product"])
        - (sysext_cur.stat().st_size - budget["sizes"]["system_ext"])
    )
    replaced = {
        "system/framework/services.jar": (
            ROOT / "out/framework/raven-services-v15/services.jar",
            "c618ad268ff00d78b6604369cf867e6d3ee53cccfbb35ced8acfbe7578d7ac52",
            "9da103c0297de845245f33f1d1f31316e033d7531e01a46963dace18fce96b9d",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "62b8c394186ae7605752fec9f6fbc5e8ee3067e74f06ad8f012400ff8ac699ec",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
