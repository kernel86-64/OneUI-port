#!/usr/bin/env python3
"""Build system_ext-raven-shannon-v37.img adding lightweight EUX cscfeature.xml and mdc.system.path/ro.csc.* props."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v36.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v37.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v37/image"
    replaced = {
        "etc/build.prop": (
            ROOT / "out/patches/raven-shannon-ims-v1/system_ext_build.prop",
            "e7682ed94cd4477ccc6be2b863456d1898a8f203945ccbb863174fdb6239ce5d",
            "19a96829e6414807704099e012066c0a1af2819428be61bf147449d0cb38445a",
        ),
    }
    added = {
        "etc/cscfeature.xml": (
            ROOT / "out/patches/raven-shannon-ims-v1/cscfeature.xml",
            "78245835636290b9de80373b0a5280476f16383f695cc1a0b5fcac7f98929af3",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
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
        "82cff1fe89f6e5b5183297ce47d86b960aa8d528cd36b213419cfb7d00759d2b",
        replaced,
        added,
        free_now,
    )


if __name__ == "__main__":
    main()
