#!/usr/bin/env python3
"""Build system-raven-slim-enforcing-v13.img with services.jar v14 (Wireless PowerShare rtx sysfs node)."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sys_src = ROOT / "out/repacked/system-raven-slim-enforcing-v12.img"
    sys_dst = ROOT / "out/repacked/system-raven-slim-enforcing-v13.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/enforcing-v13/image"
    sysext_cur = ROOT / "out/repacked/system_ext-raven-shannon-v34.img"
    prod_cur = ROOT / "out/repacked/product-raven-slim-v7.img"

    free_now = (
        budget["free"]
        - (sys_src.stat().st_size - budget["sizes"]["system"])
        - (prod_cur.stat().st_size - budget["sizes"]["product"])
        - (sysext_cur.stat().st_size - budget["sizes"]["system_ext"])
    )
    replaced = {
        "system/framework/services.jar": (
            ROOT / "out/framework/raven-services-v14/services.jar",
            "1e812a295e9a09bf378186f9a3d5d52329282e854d9e3cc65c56267db091717a",
            "c618ad268ff00d78b6604369cf867e6d3ee53cccfbb35ced8acfbe7578d7ac52",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "98ae185669fb01bfb20f83ee81e5ed76242cb8c69747dfc6fa7727f9ac44ad36",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
