#!/usr/bin/env python3
"""Build services.jar v14: redirect BatteryService Wireless PowerShare toggle node to Pixel p9221/p9412 rtx sysfs."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "out/framework/raven-services-v13/services.jar"
EXPECTED_SOURCE_JAR_SHA = "1e812a295e9a09bf378186f9a3d5d52329282e854d9e3cc65c56267db091717a"
SOURCE_SMALI = ROOT / "work/raven-powershare-audit/smali/com/android/server/BatteryService$6$1.smali"
OUT_JAR_DIR = ROOT / "out/framework/raven-services-v14"

BEFORE = '    const-string v2, "/sys/class/power_supply/battery/wc_tx_en"'
AFTER = '    const-string v2, "/sys/class/power_supply/wireless/device/rtx"'


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA, f"Unexpected source jar sha: {sha(SOURCE_JAR)}"
    if OUT_JAR_DIR.exists():
        shutil.rmtree(OUT_JAR_DIR)
    smali_dir = OUT_JAR_DIR / "smali"
    smali_dir.mkdir(parents=True)

    text = SOURCE_SMALI.read_text()
    assert text.count(BEFORE) == 1, f"Expected 1 occurrence of wc_tx_en, found {text.count(BEFORE)}"
    (smali_dir / "BatteryService$6$1.smali").write_text(text.replace(BEFORE, AFTER, 1))

    audit = OUT_JAR_DIR / "audit.tsv"
    audit.write_text("Lcom/android/server/BatteryService$6$1;\trun()V\t\t\n")

    jdk = ROOT / "tools/jdk17/bin"
    classpath = str(ROOT / "tools/smali/*")
    classes = OUT_JAR_DIR / "java"
    classes.mkdir(exist_ok=True)
    subprocess.run(
        [
            jdk / "javac",
            "-cp",
            classpath,
            "-d",
            classes,
            *(ROOT / "scripts/java" / f"{n}.java" for n in ("DexAssemble", "DexPatchAudit", "DexRoundTrip")),
        ],
        check=True,
    )
    java = [jdk / "java", "-cp", f"{classes}:{classpath}"]
    replacement = OUT_JAR_DIR / "replacement.dex"
    subprocess.run([*java, "DexAssemble", smali_dir, replacement], check=True)

    member = OUT_JAR_DIR / "source-member.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(member, "w") as dst:
        dst.writestr("classes.dex", src.read("classes.dex"))

    subprocess.run([*java, "DexPatchAudit", member, replacement, audit], check=True)

    dexdir = OUT_JAR_DIR / "dex"
    subprocess.run([*java, "DexRoundTrip", member, dexdir, replacement], check=True)
    dex1 = (dexdir / "classes.dex").read_bytes()
    verify_dex(dex1)

    candidate = OUT_JAR_DIR / "services.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(candidate, "x") as dst:
        for old in src.infolist():
            data = dex1 if old.filename == "classes.dex" else src.read(old)
            entry = zipfile.ZipInfo(old.filename, old.date_time)
            entry.compress_type = old.compress_type
            entry.external_attr = old.external_attr
            if entry.filename.endswith(".dex"):
                padding = (-(dst.fp.tell() + 30 + len(entry.filename))) % 4096
                if padding:
                    padding = (padding - 4) % 4096
                    entry.extra = struct.pack("<HH", 0xD935, padding) + bytes(padding)
            dst.writestr(entry, data)

    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(candidate) as dst:
        assert dst.testzip() is None
        assert src.namelist() == dst.namelist()
        assert all(src.read(x) == dst.read(x) for x in src.namelist() if x != "classes.dex")

    print("services.jar", candidate, sha(candidate))


if __name__ == "__main__":
    main()
