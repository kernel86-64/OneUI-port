"""Build system_ext v27 (ShannonIms boot auto-bind) and system v7 (services.jar v10 relayoutWindow SSRM fix) serially."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())

    sys_src = ROOT / "out/repacked/system-raven-slim-enforcing-v6.img"
    prod_cur = ROOT / "out/repacked/product-raven-slim-mtp-v2.img"
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v26.img"

    free_now = (
        budget["free"]
        - (sys_src.stat().st_size - budget["sizes"]["system"])
        - (prod_cur.stat().st_size - budget["sizes"]["product"])
        - (sysext_src.stat().st_size - budget["sizes"]["system_ext"])
    )

    # 1. system_ext v27: sepolicy v22 + raven-shannon-ims.rc (auto-bind ShannonIms on boot_completed)
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v27.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v27/image"
    sysext_replaced = {
        "etc/selinux/system_ext_sepolicy.cil": (
            ROOT / "out/patches/raven-sepolicy-v22/system_ext_sepolicy.cil",
            "585b69ffe31b7bd002f1e495f170f862e158660caf9dd0dcd1e41672757d2613",
            "3d395b4b83ab345500abc5494399f6a9e4604bb670e0b42be1e9eba3f9b09a89",
        ),
    }
    sysext_added = {
        "etc/init/raven-shannon-ims.rc": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.rc",
            "e35c78f481f5a77d8774c6acd162c9723d47608b1728ece05e19001384a71733",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
    }
    res_se = run_incremental(
        sysext_src,
        sysext_dst,
        sysext_rep,
        "faee65fe6e5dad1f6104534a8bd192d26fbc2164a8fa47c93bbb3c76d3b482db",
        sysext_replaced,
        sysext_added,
        free_now,
    )
    free_after_se = free_now - res_se["appended_bytes"]

    # 2. system v7: services.jar v10 (relayoutWindow View.GONE + addWindow SSRM Warning suppression)
    sys_dst = ROOT / "out/repacked/system-raven-slim-enforcing-v7.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/enforcing-v7/image"
    sys_replaced = {
        "system/framework/services.jar": (
            ROOT / "out/framework/raven-services-v10/services.jar",
            "2d76d5c863b505cfc6353a7b902eff5b37af6710ea1a6ce350c630c406955f80",
            "d2a3dbf8b1f3f31def84989cbdf16517a082bd11f36a57985d396d386cd09fe2",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "0ac6af3d7b74844756035aef129e338a1f72fd54c11edfd4d321c0547c7debe7",
        sys_replaced,
        {},
        free_after_se,
    )


if __name__ == "__main__":
    main()
