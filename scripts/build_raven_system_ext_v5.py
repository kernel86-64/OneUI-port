"""Build system_ext-raven-shannon-v28.img with oneshot ShannonIms + Google Euicc boot setup."""
import json
from pathlib import Path

from build_raven_bringup_v3 import ROOT, er, install, run_incremental


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())
    sysext_src = ROOT / "out/repacked/system_ext-raven-shannon-v27.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-shannon-v28.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/shannon-v28/image"
    replaced = {
        "etc/selinux/system_ext_sepolicy.cil": (
            ROOT / "out/patches/raven-sepolicy-v23/system_ext_sepolicy.cil",
            "3d395b4b83ab345500abc5494399f6a9e4604bb670e0b42be1e9eba3f9b09a89",
            "9af530c4270fdf4a55de812ee9f29c1158ea482c1e92c1ac67c31a1684116812",
        ),
        "etc/init/raven-shannon-ims.rc": (
            ROOT / "out/patches/raven-shannon-ims-v1/raven-shannon-ims.rc",
            "e35c78f481f5a77d8774c6acd162c9723d47608b1728ece05e19001384a71733",
            "4e95856e0efef0df0e6e0e70d91e7ba8e466f7206ad0e00a377e9f5143c22455",
        ),
    }
    sys_cur = ROOT / "out/repacked/system-raven-slim-enforcing-v7.img"
    free_now = (
        budget["free"]
        - (sys_cur.stat().st_size - budget["sizes"]["system"])
        - (sysext_src.stat().st_size - budget["sizes"]["system_ext"])
    )
    run_incremental(
        sysext_src,
        sysext_dst,
        sysext_rep,
        "0ed97d5c0ef7db4107a91a8adb78184c138c46cb90602266416c3bb5c3ca1aa4",
        replaced,
        {},
        free_now,
    )


if __name__ == "__main__":
    main()
