#!/usr/bin/env python3
"""Build system_ext-raven-shannon-v34.img with sepolicy v28 (Developer Options + PowerShare) and DSDS eSIM defaults."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v33.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v34.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v34/image"
    replaced = {
        "etc/selinux/system_ext_sepolicy.cil": (
            ROOT / "out/patches/raven-sepolicy-v28/system_ext_sepolicy.cil",
            "a261b8675ed103ab01b82d9e97722c412551265bb40a6e351a9e45a9a18af986",
            "13294762d03fa447fb6f5282858aea569c151554288307ab7930635425258555",
        ),
        "etc/init/raven-shannon-ims.rc": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.rc",
            "9bcff59fc64fd8e4d288af1a7c63de09e277ad732ed20accc52920f54dbfdb7a",
            "a71e2d7dddeff8f8f8b1be5d597ec98c8009248a310dd6b582e324ed206dda8a",
        ),
        "etc/build.prop": (
            ROOT / "out/patches/raven-shannon-ims-v1/system_ext_build.prop",
            "1c3866f06dcf10d63af117360eda3ad7b8381c4fcd7c10cb29d55148d96f1812",
            "18bbcea6a12bc87e8fee100045a42dbd958872b867a1676e9c50bb2a22fc4caa",
        ),
    }
    sys_cur = ROOT / "out/repacked/system-raven-slim-enforcing-v12.img"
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
        "1d1f1ccfe7469bd6f846d0af164c04cf2b9714a954953c5469a763a7bdc9137c",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
