"""Build system_ext v23 (ShannonIms), product v2 (MTP fix), and system v6 (services.jar v9 SSRM fix) serially."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())

    sys_src = ROOT / "out/repacked/system-raven-slim-enforcing-v5.img"
    prod_src = ROOT / "out/repacked/product-raven-slim-gcam-v1.img"
    sysext_src = ROOT / "out/repacked/system_ext-raven-sepolicy-v22.img"

    free_now = (
        budget["free"]
        - (sys_src.stat().st_size - budget["sizes"]["system"])
        - (prod_src.stat().st_size - budget["sizes"]["product"])
        - (sysext_src.stat().st_size - budget["sizes"]["system_ext"])
    )

    # 1. system_ext v23: add stock raven ShannonIms.apk + permissions + sysconfig allowlist
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v23.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v23/image"
    sysext_added = {
        "priv-app/ShannonIms/ShannonIms.apk": (
            ROOT / "out/patches/raven-shannon-ims-v1/ShannonIms.apk",
            "46e91c67c27ef55a1d41192e6a4cb0731626bea13b46a2969d73079e8b7b1506",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
        "etc/permissions/com.shannon.imsservice.xml": (
            ROOT / "out/patches/raven-shannon-ims-v1/com.shannon.imsservice.xml",
            "754e1149ea0672ced4cc3556d58496b123f3bf5d279082a4b659196f7739cbff",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
        "etc/sysconfig/raven-shannon-ims.xml": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.xml",
            "391278939a7b295a049a0f003569ba58336c58f2a0faffff2eb02284cef431a9",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
    }
    res_se = run_incremental(
        sysext_src,
        sysext_dst,
        sysext_rep,
        "95ce2aed582f6d56011c8110289042841cae2d06f5a73edb3d649e947c108eec",
        {},
        sysext_added,
        free_now,
        extra_dirs={
            "priv-app/ShannonIms": {"uid": 0, "gid": 0, "mode": "0755", "selinux": "u:object_r:system_file:s0"},
        },
    )
    free_after_se = free_now - res_se["appended_bytes"]

    # 2. product v2: fix MTP by removing sys.usb.configfs=1 override from raven-usb-debug.rc
    prod_dst = ROOT / "out/repacked/product-raven-slim-mtp-v2.img"
    prod_rep = ROOT / "reports/bringup/slim-v1/mtp-v2/image"
    prod_replaced = {
        "etc/init/raven-usb-debug.rc": (
            ROOT / "out/patches/raven-mtp-v1/raven-usb-debug.rc",
            "880c32e9ac0099577db11a33cc69c5c7463ae0e1777eb6853dd3d0402f9a5917",
            "469f8cca0ba7e74269791bc5ade7fd77c4dcafb673621647ab63ab7959b5cfb0",
        ),
    }
    res_pr = run_incremental(
        prod_src,
        prod_dst,
        prod_rep,
        "3fbb95c271ce339b4d94aae8b6e6d77513b91793bffe8a1caa308dd52d208b13",
        prod_replaced,
        {},
        free_after_se,
    )
    free_after_pr = free_after_se - res_pr["appended_bytes"]

    # 3. system v6: services.jar v9 (suppress SSRM Warning via Session.mPackageName)
    sys_dst = ROOT / "out/repacked/system-raven-slim-enforcing-v6.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/enforcing-v6/image"
    sys_replaced = {
        "system/framework/services.jar": (
            ROOT / "out/framework/raven-services-v9/services.jar",
            "7ad046b6d21091cf853955cc6d589e50465f302659ac3e40648bfaf2cdfaccc7",
            "2d76d5c863b505cfc6353a7b902eff5b37af6710ea1a6ce350c630c406955f80",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "1e595e7a87948f68d87da86dd6cc675fa474d807238f2453f3cfbaf3963d7554",
        sys_replaced,
        {},
        free_after_pr,
    )


if __name__ == "__main__":
    main()
