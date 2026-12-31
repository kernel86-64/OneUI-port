#!/usr/bin/env python3
"""Build system_ext-raven-shannon-v38.img:
- Keep com.samsung.euicc package enabled (fixes SimCardMgrActivity crash on missing
  com.samsung.euicc.lpa.provider.configuration) while disabling only EuiccServiceImpl
  so Google eUICC remains active.
- Bind com.shannon.imsservice and persist.dbg.volte_avail_ovr on both slot 0 and slot 1.
"""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v37.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v38.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v38/image"
    replaced = {
        "etc/init/raven-shannon-ims.rc": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.rc",
            "80aa18ecdf66b0938685b1e09f9a218811a058c62b9d2068a0f70291f7c84d40",
            "751002e053c540a28e430b801d6f2b3be3e6fa08f5ab27b09e83550ec3db50c4",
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
        "4da7748adbe7126e4e6672932f4d18c6fd9069f6d6a63e014b2d86c6f800e903",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
