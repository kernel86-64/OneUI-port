#!/usr/bin/env python3
"""Stage stock Pixel 6 Pro GoogleCamera + PixelCameraServices + framework libs for product and system_ext."""
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STOCK_PRODUCT = ROOT / "inputs/google/raven-CP3A.261005.002.A1/product.img"
STOCK_SYSEXT = ROOT / "inputs/google/raven-CP3A.261005.002.A1/system_ext.img"

SRC_PRODUCT_STAGE = ROOT / "out/patches/raven-product-v5"
SRC_PRODUCT_META = ROOT / "out/patches/raven-product-v5-metadata.json"
DST_PRODUCT_STAGE = ROOT / "out/patches/raven-product-v6"
DST_PRODUCT_META = ROOT / "out/patches/raven-product-v6-metadata.json"

DST_SYSEXT_STAGE = ROOT / "out/patches/raven-system-ext-v33"
DST_SYSEXT_META = ROOT / "out/patches/raven-system-ext-v33-metadata.json"


def debugfs_dump(img: Path, src_path: str, dst_path: Path) -> None:
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["debugfs", "-R", f"dump {src_path} {dst_path}", str(img)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert dst_path.is_file() and dst_path.stat().st_size > 0, f"Failed to dump {src_path}"


def debugfs_cat(img: Path, src_path: str) -> bytes:
    r = subprocess.run(
        ["debugfs", "-R", f"cat {src_path}", str(img)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return r.stdout


def main() -> None:
    # 1. Product stage (v5 + GoogleCamera + PixelCameraServices + permissions + sysconfig)
    if DST_PRODUCT_STAGE.exists():
        shutil.rmtree(DST_PRODUCT_STAGE)
    shutil.copytree(SRC_PRODUCT_STAGE, DST_PRODUCT_STAGE)
    prod_meta = json.loads(SRC_PRODUCT_META.read_text())

    product_files = [
        ("priv-app/GoogleCamera/GoogleCamera.apk", "0644"),
        ("priv-app/GoogleCamera/GoogleCamera.apk.prof", "0644"),
        ("priv-app/PixelCameraServices/PixelCameraServices.apk", "0644"),
        ("etc/permissions/androidx.camera.extensions.impl.xml", "0644"),
        ("etc/permissions/com.google.pixel.camera.connectivity.impl.xml", "0644"),
        ("etc/permissions/com.google.pixel.camera.services.cameraidremapper.impl.xml", "0644"),
        ("etc/permissions/com.google.pixel.camera.services.lyricconfigprovider.impl.xml", "0644"),
        ("etc/sysconfig/GoogleCamera_6gb_or_more_ram.xml", "0644"),
    ]
    product_dirs = [
        "priv-app/GoogleCamera",
        "priv-app/PixelCameraServices",
    ]
    for d in product_dirs:
        (DST_PRODUCT_STAGE / d).mkdir(parents=True, exist_ok=True)
        prod_meta[d] = {"uid": 0, "gid": 0, "mode": "0755", "selinux": "u:object_r:system_file:s0"}

    for rel, mode in product_files:
        debugfs_dump(STOCK_PRODUCT, "/" + rel, DST_PRODUCT_STAGE / rel)
        prod_meta[rel] = {"uid": 0, "gid": 0, "mode": mode, "selinux": "u:object_r:system_file:s0"}

    # Extract exact privapp-permissions for GoogleCamera & PixelCameraServices
    priv_xml = debugfs_cat(STOCK_PRODUCT, "/etc/permissions/privapp-permissions-google-p.xml").decode("utf-8")
    root_el = ET.fromstring(priv_xml)
    blocks = []
    for el in root_el.findall("privapp-permissions"):
        if el.attrib.get("package") in (
            "com.google.android.GoogleCamera",
            "com.google.android.apps.camera.services",
        ):
            blocks.append(ET.tostring(el, encoding="unicode").strip())
    assert len(blocks) == 2, f"Expected 2 camera privapp-permissions blocks, got {len(blocks)}"
    priv_rel = "etc/permissions/privapp-permissions-raven-camera.xml"
    (DST_PRODUCT_STAGE / priv_rel).write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<permissions>\n'
        + "\n".join(blocks)
        + "\n</permissions>\n",
        encoding="utf-8",
    )
    prod_meta[priv_rel] = {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"}
    DST_PRODUCT_META.write_text(json.dumps(prod_meta, indent=2) + "\n", encoding="utf-8")

    # 2. system_ext stage (6 Pixel camera shared JARs + 6 permission XMLs)
    if DST_SYSEXT_STAGE.exists():
        shutil.rmtree(DST_SYSEXT_STAGE)
    DST_SYSEXT_STAGE.mkdir(parents=True)
    se_meta = {}

    se_files = [
        "framework/com.google.android.camera.experimental2022_system.jar",
        "framework/com.google.android.camera.extensions.jar",
        "framework/com.google.android.camerax.extensions.jar",
        "framework/com.google.pixel.camera.connectivity.jar",
        "framework/com.google.pixel.camera.services.cameraidremapper.jar",
        "framework/com.google.pixel.camera.services.lyricconfigprovider.jar",
        "etc/permissions/com.google.android.camera.experimental2022_system.xml",
        "etc/permissions/com.google.android.camera.extensions.xml",
        "etc/permissions/com.google.android.camerax.extensions.xml",
        "etc/permissions/com.google.pixel.camera.connectivity.xml",
        "etc/permissions/com.google.pixel.camera.services.cameraidremapper.xml",
        "etc/permissions/com.google.pixel.camera.services.lyricconfigprovider.xml",
    ]
    for rel in se_files:
        debugfs_dump(STOCK_SYSEXT, "/" + rel, DST_SYSEXT_STAGE / rel)
        se_meta[rel] = {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"}
    DST_SYSEXT_META.write_text(json.dumps(se_meta, indent=2) + "\n", encoding="utf-8")

    print(json.dumps({
        "product_stage": str(DST_PRODUCT_STAGE),
        "product_new_entries": len(prod_meta),
        "system_ext_stage": str(DST_SYSEXT_STAGE),
        "system_ext_new_entries": len(se_meta),
    }))


if __name__ == "__main__":
    main()
