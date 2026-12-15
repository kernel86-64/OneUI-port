#!/usr/bin/env python3
"""Build RavenDisplayOverlay.apk (centered @dp camera cutout + status bar height for Pixel 6 Pro)."""
import json
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AAPT2 = ROOT / "tools/aapt2"
DUMP_EROFS = ROOT / "tools/host/usr/bin/dump.erofs"
JARSIGNER = ROOT / "tools/jdk17-package/jdk-17.0.21.1+2/bin/jarsigner"
SYSTEM_IMG = ROOT / "out/repacked/system-raven-slim-enforcing-v7.img"
OTA_CERT = ROOT / "work/raven-ota-keys/raven-ota.x509.pem"
OTA_KEY = ROOT / "work/raven-ota-keys/raven-ota.key"
SRC_STAGE = ROOT / "out/patches/raven-product-v3"
DST_STAGE = ROOT / "out/patches/raven-product-v5"
NEW_META = ROOT / "out/patches/raven-product-v5-metadata.json"

MANIFEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="com.raven.overlay.display"
    android:versionCode="1"
    android:versionName="1.0">
    <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="29" />
    <application android:hasCode="false" />
    <overlay
        android:targetPackage="android"
        android:isStatic="true"
        android:priority="10" />
</manifest>
"""

# Centered @dp cutout for Pixel 6 Pro (1440x3120 @ 560dpi = 3.5 px/dp):
# Stock raven cutout is circle radius 42px (12dp) centered at x=719px (center), y=72px (20.57dp).
# Using @dp without @left keeps the cutout centered in both 1080p and 1440p modes.
VALUES_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <string name="config_mainBuiltInDisplayCutout" translatable="false">M -12,20.57 a 12,12 0 1 0 24,0 a 12,12 0 1 0 -24,0 Z @dp</string>
    <string name="config_mainBuiltInDisplayCutoutRectApproximation" translatable="false">M -18.5,0 h 37 v 40.5 h -37 Z @dp</string>
</resources>
"""


def align_uncompressed_apk(src_apk: Path, dst_apk: Path) -> None:
    """Rewrite APK with resources.arsc STORED and 4-byte aligned."""
    with zipfile.ZipFile(src_apk, "r") as zin, zipfile.ZipFile(dst_apk, "w") as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=(2024, 1, 1, 0, 0, 0))
            if info.filename == "resources.arsc":
                zi.compress_type = zipfile.ZIP_STORED
                # Compute local header size: 30 + len(filename) + len(extra)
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


def main() -> None:
    if DST_STAGE.exists():
        shutil.rmtree(DST_STAGE)
    shutil.copytree(SRC_STAGE, DST_STAGE)
    (DST_STAGE / "overlay").mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="raven-display-rro-") as tmp:
        work = Path(tmp)
        fw_res = work / "framework-res.apk"
        fw_res.write_bytes(
            subprocess.check_output([str(DUMP_EROFS), "--cat", "--path=/system/framework/framework-res.apk", str(SYSTEM_IMG)])
        )
        res_dir = work / "res/values"
        res_dir.mkdir(parents=True)
        (work / "AndroidManifest.xml").write_text(MANIFEST_XML, encoding="utf-8")
        (res_dir / "config.xml").write_text(VALUES_XML, encoding="utf-8")

        flat_zip = work / "compiled.zip"
        unsigned_apk = work / "unsigned.apk"
        signed_apk = work / "signed.apk"
        final_apk = DST_STAGE / "overlay/RavenDisplayOverlay.apk"

        subprocess.check_call([str(AAPT2), "compile", "--dir", str(work / "res"), "-o", str(flat_zip)])
        subprocess.check_call([
            str(AAPT2), "link",
            "-I", str(fw_res),
            "--manifest", str(work / "AndroidManifest.xml"),
            "-o", str(unsigned_apk),
            str(flat_zip),
        ])

        p12 = work / "sign.p12"
        subprocess.check_call([
            "openssl", "pkcs12", "-export",
            "-in", str(OTA_CERT),
            "-inkey", str(OTA_KEY),
            "-out", str(p12),
            "-name", "raven",
            "-passout", "pass:raven123",
        ])
        subprocess.check_call([
            str(JARSIGNER),
            "-keystore", str(p12),
            "-storetype", "PKCS12",
            "-storepass", "raven123",
            "-sigalg", "SHA256withRSA",
            "-digestalg", "SHA-256",
            "-signedjar", str(signed_apk),
            str(unsigned_apk),
            "raven",
        ])
        align_uncompressed_apk(signed_apk, final_apk)
        # Re-sign after alignment? Wait: rewriting zip breaks v1 META-INF? No, META-INF signs file contents, not zip headers!
        verify_arsc_alignment(final_apk)
        subprocess.check_call([str(JARSIGNER), "-verify", str(final_apk)])

    meta = {
        "overlay/RavenDisplayOverlay.apk": {
            "uid": 0,
            "gid": 0,
            "mode": "0644",
            "selinux": "u:object_r:system_file:s0",
        }
    }
    NEW_META.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"apk": str(final_apk), "bytes": final_apk.stat().st_size, "metadata": str(NEW_META)}))


if __name__ == "__main__":
    main()
