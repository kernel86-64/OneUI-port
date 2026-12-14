"""Build and sign RavenNfcOverlay.apk to disable Samsung NFC OEM extension wait on Pixel ST21NFC."""
import hashlib
import json
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path("/home/kernel64/Projects/OneUI_raven")
AAPT2 = ROOT / "tools/aapt2"
JDK = ROOT / "tools/jdk17/bin"
OUT_DIR = ROOT / "out/patches/raven-nfc-overlay-v1"
KEYSTORE = OUT_DIR / "raven-overlay.jks"
OUT_APK = OUT_DIR / "RavenNfcOverlay.apk"
META_JSON = OUT_DIR / "meta.json"

MANIFEST_XML = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="com.raven.nfc.overlay"
    android:versionCode="1"
    android:versionName="1.0">
    <uses-sdk android:minSdkVersion="29" android:targetSdkVersion="29" />
    <application android:hasCode="false" />
    <overlay
        android:targetPackage="com.android.nfc"
        android:targetName="NfcCustomization"
        android:isStatic="true"
        android:priority="100" />
</manifest>
"""

BOOLS_XML = """<?xml version="1.0" encoding="utf-8"?>
<resources>
    <bool name="enable_oem_extension">false</bool>
</resources>
"""


def align_uncompressed_apk(src: Path, dst: Path, align: int = 4) -> None:
    """Re-pack ZIP ensuring stored entries (like resources.arsc) are 4-byte aligned without touching entry bytes."""
    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(dst, "w") as zout:
        offset = 0
        for item in zin.infolist():
            data = zin.read(item.filename)
            zi = zipfile.ZipInfo(item.filename, date_time=(2022, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED if item.filename == "resources.arsc" else zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            if zi.compress_type == zipfile.ZIP_STORED:
                header_len = 30 + len(zi.filename.encode("utf-8"))
                pad = (align - ((offset + header_len) % align)) % align
                zi.extra = b"\x00" * pad
            zout.writestr(zi, data)
            offset = zout.fp.tell()


def verify_arsc_alignment(apk: Path) -> int:
    raw = apk.read_bytes()
    with zipfile.ZipFile(apk, "r") as z:
        info = z.getinfo("resources.arsc")
        assert info.compress_type == zipfile.ZIP_STORED, "resources.arsc must be STORED"
        lh = info.header_offset
        fn_len, ex_len = struct.unpack_from("<HH", raw, lh + 26)
        data_offset = lh + 30 + fn_len + ex_len
        assert data_offset % 4 == 0, f"resources.arsc misaligned: {data_offset}"
        return data_offset


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not KEYSTORE.exists():
        subprocess.run(
            [
                str(JDK / "keytool"),
                "-genkeypair",
                "-v",
                "-keystore",
                str(KEYSTORE),
                "-storepass",
                "ravenoverlay",
                "-keypass",
                "ravenoverlay",
                "-alias",
                "raven",
                "-keyalg",
                "RSA",
                "-keysize",
                "2048",
                "-validity",
                "10000",
                "-dname",
                "CN=RavenOverlay,O=RavenPort,C=US",
            ],
            check=True,
        )

    with tempfile.TemporaryDirectory(dir=ROOT / "work") as td:
        tmp = Path(td)
        fw_res = tmp / "framework-res.apk"
        subprocess.run(
            ["adb", "-s", "1C211FDEE0028R", "pull", "/system/framework/framework-res.apk", str(fw_res)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        res_dir = tmp / "res/values"
        res_dir.mkdir(parents=True)
        (res_dir / "bools.xml").write_text(BOOLS_XML)
        manifest = tmp / "AndroidManifest.xml"
        manifest.write_text(MANIFEST_XML)

        compiled = tmp / "compiled.zip"
        subprocess.run([str(AAPT2), "compile", "--dir", str(tmp / "res"), "-o", str(compiled)], check=True)

        unsigned = tmp / "unsigned.apk"
        subprocess.run(
            [
                str(AAPT2),
                "link",
                "-I",
                str(fw_res),
                "--manifest",
                str(manifest),
                "-o",
                str(unsigned),
                str(compiled),
            ],
            check=True,
        )

        signed = tmp / "signed.apk"
        signed.write_bytes(unsigned.read_bytes())
        subprocess.run(
            [
                str(JDK / "jarsigner"),
                "-keystore",
                str(KEYSTORE),
                "-storepass",
                "ravenoverlay",
                "-keypass",
                "ravenoverlay",
                "-sigalg",
                "SHA256withRSA",
                "-digestalg",
                "SHA-256",
                str(signed),
                "raven",
            ],
            check=True,
        )

        align_uncompressed_apk(signed, OUT_APK, align=4)
        arsc_offset = verify_arsc_alignment(OUT_APK)
        subprocess.run([str(JDK / "jarsigner"), "-verify", str(OUT_APK)], check=True)

    sha = hashlib.sha256(OUT_APK.read_bytes()).hexdigest()
    meta = {
        "apk": str(OUT_APK),
        "size_bytes": OUT_APK.stat().st_size,
        "sha256": sha,
        "resources_arsc_offset": arsc_offset,
        "target_package": "com.android.nfc",
        "target_name": "NfcCustomization",
        "priority": 100,
        "override": {"bool/enable_oem_extension": False},
    }
    META_JSON.write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
