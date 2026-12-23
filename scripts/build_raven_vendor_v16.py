#!/usr/bin/env python3
"""Build out/vendor/raven-bootstrap-v16.img:
1. Rebuild RavenSystemUIPinOverlay.apk with targetSdkVersion="29" (matches v1 jarsigner acceptance).
2. Add com.raven.overlay.systemui.pin and com.raven.overlay.display to
   /vendor/etc/sysconfig/allowed-raven-overlays.xml so Samsung PackageManager allows both RROs.
"""
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import stat
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

from vendor_tools import KIT, ROOT, load_reserve_helpers, load_vendor_helpers

AAPT2 = ROOT / "tools/aapt2"
DUMP_EROFS = ROOT / "tools/host/usr/bin/dump.erofs"
JARSIGNER = ROOT / "tools/jdk17-package/jdk-17.0.21.1+2/bin/jarsigner"
SYSTEM_IMG = ROOT / "out/repacked/system-raven-slim-enforcing-v14.img"
OTA_CERT = ROOT / "work/raven-ota-keys/raven-ota.x509.pem"
OTA_KEY = ROOT / "work/raven-ota-keys/raven-ota.key"

MANIFEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="com.raven.overlay.systemui.pin"
    android:versionCode="1"
    android:versionName="1.0">
    <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="29" />
    <application android:hasCode="false" />
    <overlay
        android:targetPackage="com.android.systemui"
        android:isStatic="true"
        android:priority="100" />
</manifest>
"""

VALUES_PORTRAIT_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <dimen name="kg_pin_container_margin_bottom">167dp</dimen>
    <dimen name="kg_pattern_lock_pattern_view_margin_bottom">151dp</dimen>
</resources>
"""

VALUES_LAND_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <dimen name="kg_pin_container_margin_bottom">12dp</dimen>
    <dimen name="kg_pattern_lock_pattern_view_margin_bottom">10dp</dimen>
</resources>
"""

ALLOWED_XML = """<?xml version='1.0' encoding='utf-8'?>
<config>
  <allowed-system-preload package="android.auto_generated_rro_vendor__" />
  <allowed-system-preload package="com.android.nfc.overlay" />
  <allowed-system-preload package="com.android.phone.auto_generated_rro_vendor__" />
  <allowed-system-preload package="com.android.settings.auto_generated_rro_vendor__" />
  <allowed-system-preload package="com.android.systemui.auto_generated_rro_vendor__" />
  <allowed-system-preload package="com.raven.overlay.display" />
  <allowed-system-preload package="com.raven.overlay.systemui.pin" />
</config>
"""


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def run(args) -> str:
    r = subprocess.run(list(map(str, args)), capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stdout + r.stderr)
    return r.stdout + r.stderr


def align_uncompressed_apk(src_apk: Path, dst_apk: Path) -> None:
    with zipfile.ZipFile(src_apk, "r") as zin, zipfile.ZipFile(dst_apk, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=(2024, 1, 1, 0, 0, 0))
            if info.filename == "resources.arsc":
                zi.compress_type = zipfile.ZIP_STORED
                cur_offset = zout.fp.tell()
                header_len = 30 + len(info.filename.encode("utf-8"))
                pad = (4 - ((cur_offset + header_len) % 4)) % 4
                if pad:
                    zi.extra = b"\x00" * pad
            else:
                zi.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(zi, data)


def verify_arsc_alignment(apk_path: Path) -> None:
    with zipfile.ZipFile(apk_path, "r") as zf:
        info = zf.getinfo("resources.arsc")
        assert info.compress_type == zipfile.ZIP_STORED, "resources.arsc must be STORED"
        with apk_path.open("rb") as f:
            f.seek(info.header_offset)
            hdr = f.read(30)
            sig, _, _, _, _, _, _, _, _, fname_len, extra_len = struct.unpack("<IHHHHHIIIHH", hdr)
            assert sig == 0x04034B50
            data_offset = info.header_offset + 30 + fname_len + extra_len
            assert data_offset % 4 == 0, f"resources.arsc not 4-byte aligned: offset={data_offset}"


def build_rro_apk(out_apk: Path) -> Path:
    out_apk.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="raven-sysui-pin-rro-") as tmp:
        work = Path(tmp)
        fw_res = work / "framework-res.apk"
        fw_res.write_bytes(
            subprocess.check_output([str(DUMP_EROFS), "--cat", "--path=/system/framework/framework-res.apk", str(SYSTEM_IMG)])
        )
        (work / "res/values").mkdir(parents=True)
        (work / "res/values-land").mkdir(parents=True)
        (work / "AndroidManifest.xml").write_text(MANIFEST_XML, encoding="utf-8")
        (work / "res/values/dimens.xml").write_text(VALUES_PORTRAIT_XML, encoding="utf-8")
        (work / "res/values-land/dimens.xml").write_text(VALUES_LAND_XML, encoding="utf-8")

        flat_zip = work / "compiled.zip"
        unsigned_apk = work / "unsigned.apk"
        signed_apk = work / "signed.apk"

        run([AAPT2, "compile", "--dir", work / "res", "-o", flat_zip])
        run([
            AAPT2, "link",
            "-I", fw_res,
            "--manifest", work / "AndroidManifest.xml",
            "-o", unsigned_apk,
            flat_zip,
        ])

        p12 = work / "sign.p12"
        run([
            "openssl", "pkcs12", "-export",
            "-in", OTA_CERT,
            "-inkey", OTA_KEY,
            "-out", p12,
            "-name", "raven",
            "-passout", "pass:raven123",
        ])
        run([
            JARSIGNER,
            "-keystore", p12,
            "-storetype", "PKCS12",
            "-storepass", "raven123",
            "-sigalg", "SHA256withRSA",
            "-digestalg", "SHA-256",
            "-signedjar", signed_apk,
            unsigned_apk,
            "raven",
        ])
        align_uncompressed_apk(signed_apk, out_apk)
        verify_arsc_alignment(out_apk)
        run([JARSIGNER, "-verify", out_apk])
        dump = run([AAPT2, "dump", "resources", out_apk])
        assert "167.000000dp" in dump and "151.000000dp" in dump, dump
    return out_apk


def main() -> None:
    source = ROOT / "out/vendor/raven-bootstrap-v15.img"
    output = ROOT / "out/vendor/raven-bootstrap-v16.img"
    report = ROOT / "reports/raven-bootstrap-vendor-v16.json"
    if output.exists():
        raise ValueError(f"Refusing to overwrite {output}")

    rro_apk = build_rro_apk(ROOT / "out/overlays/RavenSystemUIPinOverlay.apk")
    rro_sha = sha(rro_apk.read_bytes())
    allowed_bytes = ALLOWED_XML.encode("utf-8")
    allowed_sha = sha(allowed_bytes)

    helper = load_vendor_helpers()
    reserve = load_reserve_helpers(helper)
    spec = importlib.util.spec_from_file_location("raven_vendor_writer", KIT / "scripts/patch_vendor_hardware_debug.py")
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)

    with tempfile.TemporaryDirectory(prefix=".raven-vendor-v16-", dir=output.parent) as tmp:
        work = Path(tmp)
        allowed_src = work / "allowed-raven-overlays.xml"
        allowed_src.write_bytes(allowed_bytes)

        image = work / "vendor.img"
        with source.open("rb") as src, image.open("xb") as dst:
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())
        run(["avbtool", "erase_footer", "--image", image])
        writer.write_ext4_file(
            image,
            "/overlay/RavenSystemUIPinOverlay.apk",
            rro_apk,
            "0100644",
            0,
            0,
            "u:object_r:vendor_overlay_file:s0",
            work,
        )
        writer.write_ext4_file(
            image,
            "/etc/sysconfig/allowed-raven-overlays.xml",
            allowed_src,
            "0100644",
            0,
            0,
            "u:object_r:vendor_configs_file:s0",
            work,
        )
        with helper.FS(str(image)) as fs:
            i1 = fs.stat("/overlay/RavenSystemUIPinOverlay.apk")
            assert sha(helper.file_bytes(fs, i1)) == rro_sha
            assert fs.selinux_label(i1).decode().rstrip("\0") == "u:object_r:vendor_overlay_file:s0"
            i2 = fs.stat("/etc/sysconfig/allowed-raven-overlays.xml")
            assert sha(helper.file_bytes(fs, i2)) == allowed_sha
            assert fs.selinux_label(i2).decode().rstrip("\0") == "u:object_r:vendor_configs_file:s0"

        geometry = reserve.geometry(image)
        assert geometry["available_bytes"] >= 100 * 1024**2 and not geometry["shared_blocks"]
        info = run(["avbtool", "info_image", "--image", source])
        salt = re.search(r"^\s*Salt:\s*([0-9a-f]+)\s*$", info, re.M)
        args = [
            "avbtool", "add_hashtree_footer", "--image", image,
            "--partition_name", "vendor",
            "--partition_size", source.stat().st_size,
            "--algorithm", "NONE",
            "--hash_algorithm", "sha256",
            "--do_not_generate_fec",
        ]
        if salt:
            args += ["--salt", salt[1]]
        for key, value in re.findall(r"^\s*Prop: (\S+) -> '(.*)'$", info, re.M):
            args += ["--prop", key + ":" + value]
        run(args)
        final_info = run(["avbtool", "info_image", "--image", image])
        assert image.stat().st_size == source.stat().st_size
        with image.open("rb") as f:
            os.fsync(f.fileno())
        os.link(image, output)

    report.write_text(json.dumps({
        "source": str(source),
        "output": str(output),
        "size_bytes": output.stat().st_size,
        "rro_sha256": rro_sha,
        "allowed_xml_sha256": allowed_sha,
        "filesystem": geometry,
        "avb_info": final_info,
    }, indent=2) + "\n")
    print(json.dumps({"output": str(output), "rro_sha256": rro_sha, "allowed_xml_sha256": allowed_sha}))


if __name__ == "__main__":
    main()
