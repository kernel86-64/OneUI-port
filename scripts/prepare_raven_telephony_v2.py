#!/usr/bin/env python3
"""Build telephony-common.jar v2: route GsmSMSDispatcher.sendSms to standard AOSP mCi.sendSMS / sendSMSExpectMore instead of missing Samsung SEH_MESSAGING."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "out/framework/raven-telephony-v1/telephony-common.jar"
EXPECTED_SOURCE_JAR_SHA = "ed5014489cee650ae1d3d7e3aaf3378ed928f1a03ef881a3dca148145c4b16d9"
SOURCE_SMALI = ROOT / "work/raven-sms-audit/smali/com/android/internal/telephony/gsm/GsmSMSDispatcher.smali"
OUT_JAR_DIR = ROOT / "out/framework/raven-telephony-v2"

BEFORE = """    .line 407
    iget-object v4, v0, Lcom/android/internal/telephony/SMSDispatcher;->mPhone:Lcom/android/internal/telephony/Phone;

    invoke-virtual {v4}, Lcom/android/internal/telephony/Phone;->getUnitTestMode()Z

    move-result v4

    if-nez v4, :cond_293

    const-string v4, "android.telephony.cts"

    invoke-virtual {v4, v11}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z

    move-result v4

    if-nez v4, :cond_293

    if-nez v3, :cond_27f

    goto :goto_293"""

AFTER = """    .line 407
    # Raven: Pixel has no Samsung ISehRadioMessaging (SEH_MESSAGING); always use standard AOSP mCi.sendSMS / sendSMSExpectMore
    # Also pass null smscPDU (v13=0) so Pixel modem uses the real SIM EF_SMSP SMSC instead of Samsung's corrupted 0281FD
    const/4 v13, 0x0

    goto :goto_293"""


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA, f"Unexpected source jar sha: {sha(SOURCE_JAR)}"
    if OUT_JAR_DIR.exists():
        shutil.rmtree(OUT_JAR_DIR)
    smali_dir = OUT_JAR_DIR / "smali"
    smali_dir.mkdir(parents=True)

    text = SOURCE_SMALI.read_text()
    assert text.count(BEFORE) == 1, "BEFORE not matched uniquely"
    patched = text.replace(BEFORE, AFTER, 1)
    (smali_dir / "GsmSMSDispatcher.smali").write_text(patched)

    audit = OUT_JAR_DIR / "audit.tsv"
    audit.write_text(
        "Lcom/android/internal/telephony/gsm/GsmSMSDispatcher;\t"
        "sendSms(Lcom/android/internal/telephony/SMSDispatcher$SmsTracker;)V\t\t\n"
    )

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
    subprocess.run(
        [
            jdk / "java",
            "-cp",
            classpath,
            "com.android.tools.smali.smali.Main",
            "assemble",
            "-a",
            "34",
            "-o",
            replacement,
            smali_dir,
        ],
        check=True,
    )

    subprocess.run([*java, "DexPatchAudit", SOURCE_JAR, replacement, audit], check=True)

    dexdir = OUT_JAR_DIR / "dex"
    subprocess.run([*java, "DexRoundTrip", SOURCE_JAR, dexdir, replacement], check=True)
    dex1 = (dexdir / "classes.dex").read_bytes()
    verify_dex(dex1)

    candidate = OUT_JAR_DIR / "telephony-common.jar"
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

    print("telephony-common.jar", candidate, sha(candidate))


if __name__ == "__main__":
    main()
