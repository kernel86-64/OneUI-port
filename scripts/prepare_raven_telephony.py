"""Relocate Pixel RIL/SIM/SignalBar/PhoneSwitcher patches to exact ZZKN telephony-common.jar."""
import re
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path
from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "work/raven-telephony-audit/telephony-common.jar"
EXPECTED_SOURCE_SHA = "7f3df1c94be0b4bd11d2fa17f4ccd49248d52a7263f46806b7d5223549158d59"

SMALI_ROOT = ROOT / "work/raven-telephony-audit/smali/com/android/internal/telephony"
UICC_SMALI = SMALI_ROOT / "uicc/UiccController.smali"
SIGNAL_SMALI = SMALI_ROOT / "SignalStrengthController.smali"
SWITCHER_SMALI = SMALI_ROOT / "data/PhoneSwitcherForMultiSim.smali"

EXPECTED_UICC_SHA = "0983a43d935d38d036e5b161bee3bd29190ddaffd1e477c07d03c231546e8ed3"
EXPECTED_SIGNAL_SHA = "b11577d6cf6e3e63f707aa02f9046bac447832b585d069d9c7f426fadaae880d"
EXPECTED_SWITCHER_SHA = "b6c5970cb22eeb909917a0ab6e4e1de0886ff18466f3901adcd89f992c8350e8"

OUT_DIR = ROOT / "out/framework/raven-telephony-v1"

DATA_COMMANDS = """.method protected blacklist handleRilCommands(Landroid/os/Message;I)V
    .registers 6

    invoke-virtual {p0, p2}, Lcom/android/internal/telephony/data/PhoneSwitcher;->findPhoneById(I)Lcom/android/internal/telephony/Phone;
    move-result-object v0
    if-eqz v0, :pixel_done

    iget v1, p0, Lcom/android/internal/telephony/data/PhoneSwitcher;->mHalCommandToUse:I
    const/4 v2, 0x1
    if-ne v1, v2, :pixel_preferred

    iget-object v0, v0, Lcom/android/internal/telephony/Phone;->mCi:Lcom/android/internal/telephony/CommandsInterface;
    invoke-virtual {p0, p2}, Lcom/android/internal/telephony/data/PhoneSwitcher;->isPhoneActive(I)Z
    move-result v1
    invoke-interface {v0, v1, p1}, Lcom/android/internal/telephony/CommandsInterface;->setDataAllowed(ZLandroid/os/Message;)V
    return-void

    :pixel_preferred
    const/4 v2, 0x2
    if-ne v1, v2, :pixel_done
    iget v1, p0, Lcom/android/internal/telephony/data/PhoneSwitcher;->mPreferredDataPhoneId:I
    if-ne p2, v1, :pixel_done

    const/4 v2, 0x1
    invoke-virtual {p0, v2}, Lcom/android/internal/telephony/data/PhoneSwitcher;->setIsDdsSwitching(Z)V
    iget-object v0, p0, Lcom/android/internal/telephony/data/PhoneSwitcher;->mRadioConfig:Lcom/android/internal/telephony/RadioConfig;
    invoke-virtual {v0, v1, p1}, Lcom/android/internal/telephony/RadioConfig;->setPreferredDataModem(ILandroid/os/Message;)V

    :pixel_done
    return-void
.end method"""

SIGNAL_BAR_INLINE = """    :goto_23
    # Populate Samsung SignalBarInfo from standard Android SignalStrength levels.
    iget-object v0, p0, Lcom/android/internal/telephony/SignalStrengthController;->mSignalStrength:Landroid/telephony/SignalStrength;
    if-eqz v0, :pixel_signal_done
    new-instance v1, Landroid/telephony/SignalBarInfo;
    invoke-direct {v1}, Landroid/telephony/SignalBarInfo;-><init>()V

    invoke-virtual {v0}, Landroid/telephony/SignalStrength;->getCdmaLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setCdmaLevel(I)V

    invoke-virtual {v0}, Landroid/telephony/SignalStrength;->getEvdoLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setEvdoLevel(I)V

    invoke-virtual {v0}, Landroid/telephony/SignalStrength;->getGsmLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setGsmLevel(I)V

    invoke-virtual {v0}, Landroid/telephony/SignalStrength;->getLteLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setLteLevel(I)V

    invoke-virtual {v0}, Landroid/telephony/SignalStrength;->getTdScdmaLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setTdscdmaLevel(I)V

    invoke-virtual {v0}, Landroid/telephony/SignalStrength;->getWcdmaLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setWcdmaLevel(I)V

    const-class v2, Landroid/telephony/CellSignalStrengthNr;
    invoke-virtual {v0, v2}, Landroid/telephony/SignalStrength;->getCellSignalStrengths(Ljava/lang/Class;)Ljava/util/List;
    move-result-object v2
    invoke-interface {v2}, Ljava/util/List;->isEmpty()Z
    move-result v3
    if-nez v3, :pixel_signal_ready
    const/4 v3, 0x0
    invoke-interface {v2, v3}, Ljava/util/List;->get(I)Ljava/lang/Object;
    move-result-object v2
    check-cast v2, Landroid/telephony/CellSignalStrengthNr;
    invoke-virtual {v2}, Landroid/telephony/CellSignalStrengthNr;->getLevel()I
    move-result v2
    invoke-virtual {v1, v2}, Landroid/telephony/SignalBarInfo;->setNrLevel(I)V

    :pixel_signal_ready
    invoke-virtual {v0, v1}, Landroid/telephony/SignalStrength;->setSignalBar(Landroid/telephony/SignalBarInfo;)V
    iput-object v1, p0, Lcom/android/internal/telephony/SignalStrengthController;->mSignalBarInfo:Landroid/telephony/SignalBarInfo;

    :pixel_signal_done
"""


def patch_uicc(text: str) -> str:
    for label in ("cond_10b", "cond_1d0", "cond_21b"):
        anchor = f"    if-eqz p1, :{label}\n"
        assert text.count(anchor) == 1, f"Unexpected UiccController branch count for {label}"
        text = text.replace(anchor, f"    goto :{label}\n", 1)
    return text


def patch_signal(text: str) -> str:
    sig = ".method private blacklist updateSignalStrength(Landroid/telephony/SignalStrength;)V\n    .registers 5\n"
    start = text.index(sig)
    end = text.index(".end method", start)
    method = text[start:end]
    assert method.count("    :goto_23\n") == 1
    method = method.replace("    .registers 5\n", "    .registers 6\n", 1)
    method = method.replace("    :goto_23\n", SIGNAL_BAR_INLINE, 1)
    return text[:start] + method + text[end:]


def patch_switcher(text: str) -> str:
    pattern = r"\.method protected blacklist handleRilCommands\(Landroid/os/Message;I\)V\n.*?\.end method"
    patched, count = re.subn(pattern, lambda _: DATA_COMMANDS, text, flags=re.S)
    assert count == 1, f"Expected 1 handleRilCommands, found {count}"
    return patched


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_SHA
    assert sha(UICC_SMALI) == EXPECTED_UICC_SHA
    assert sha(SIGNAL_SMALI) == EXPECTED_SIGNAL_SHA
    assert sha(SWITCHER_SMALI) == EXPECTED_SWITCHER_SHA

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    smali_dir = OUT_DIR / "smali"
    smali_dir.mkdir(parents=True)

    (smali_dir / "UiccController.smali").write_text(patch_uicc(UICC_SMALI.read_text()))
    (smali_dir / "SignalStrengthController.smali").write_text(patch_signal(SIGNAL_SMALI.read_text()))
    (smali_dir / "PhoneSwitcherForMultiSim.smali").write_text(patch_switcher(SWITCHER_SMALI.read_text()))

    audit = OUT_DIR / "audit.tsv"
    audit.write_text(
        "Lcom/android/internal/telephony/uicc/UiccController;\t"
        "onSimRefresh(Landroid/os/AsyncResult;Ljava/lang/Integer;)V|handleMessage(Landroid/os/Message;)V\t\t\n"
        "Lcom/android/internal/telephony/SignalStrengthController;\t"
        "updateSignalStrength(Landroid/telephony/SignalStrength;)V\t\t\n"
        "Lcom/android/internal/telephony/data/PhoneSwitcherForMultiSim;\t"
        "handleRilCommands(Landroid/os/Message;I)V\t\t\n"
    )

    jdk = ROOT / "tools/jdk17/bin"
    classpath = str(ROOT / "tools/smali/*")
    classes = OUT_DIR / "java"
    classes.mkdir(exist_ok=True)
    subprocess.run(
        [jdk / "javac", "-cp", classpath, "-d", classes,
         *(ROOT / "scripts/java" / f"{n}.java" for n in ("DexAssemble", "DexPatchAudit", "DexRoundTrip"))],
        check=True,
    )
    java = [jdk / "java", "-cp", f"{classes}:{classpath}"]
    replacement = OUT_DIR / "replacement.dex"
    subprocess.run(
        [*java, "com.android.tools.smali.smali.Main", "a", "-a", "34", "-o", replacement, smali_dir],
        check=True,
    )
    subprocess.run([*java, "DexPatchAudit", SOURCE_JAR, replacement, audit], check=True)

    dexdir = OUT_DIR / "dex"
    subprocess.run([*java, "DexRoundTrip", SOURCE_JAR, dexdir, replacement], check=True)
    dex = (dexdir / "classes.dex").read_bytes()
    verify_dex(dex)

    candidate = OUT_DIR / "telephony-common.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(candidate, "x") as dst:
        for old in src.infolist():
            data = dex if old.filename == "classes.dex" else src.read(old)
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
