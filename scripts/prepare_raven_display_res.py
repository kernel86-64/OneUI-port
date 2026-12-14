"""Patch DisplayManagerService in services.jar and floating_feature.xml for 1440p<->1080p switching."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path
from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "out/framework/raven-vibration-v4/services.jar"
EXPECTED_SOURCE_JAR_SHA = "d12bff021c663361e6f36a0626d120c25b3f993df9f9d77ca227903b5468aeb9"
SOURCE_SMALI = ROOT / "work/raven-display-audit/smali/com/android/server/display/DisplayManagerService.smali"
EXPECTED_SMALI_SHA = "e83a2cf243b5aef143c7fcc8c7b99caebf11d1818813f0d8996eb385a81196a5"

SOURCE_FF = ROOT / "work/raven-display-audit/floating_feature.xml"
EXPECTED_FF_SHA = "1d35d73b1887ffcd61553873d74db3a2b06d408c781d2c2f1bdeca20501d6409"

OUT_JAR_DIR = ROOT / "out/framework/raven-services-v7"
OUT_FF_DIR = ROOT / "out/patches/raven-display-res-v1"

BEFORE = """.method public final setUserPreferredDisplayModeInternal(ILandroid/view/Display$Mode;Z)V
    .registers 9

    iget-object v0, p0, Lcom/android/server/display/DisplayManagerService;->mSyncRoot:Lcom/android/server/display/DisplayManagerService$SyncRoot;"""

AFTER = """.method public final setUserPreferredDisplayModeInternal(ILandroid/view/Display$Mode;Z)V
    .registers 9

    # SecDisplayUtils assumes 2-mode panels are FHD+WUXGA and leaves mWQHDWidth=0,
    # falling back to display.getMode() (refreshRate > 0, width == 1080) when switching
    # from FHD+ back to QHD+. (Display.setUserPreferredDisplayMode strips modeId to -1,
    # while preserving refreshRate=0.0f for explicit FHD+ vs >0.0f for display.getMode()).
    if-nez p1, :raven_res_passthrough
    if-eqz p2, :raven_res_passthrough
    invoke-virtual {p2}, Landroid/view/Display$Mode;->getRefreshRate()F
    move-result v0
    const/4 v1, 0x0
    cmpl-float v0, v0, v1
    if-lez v0, :raven_res_passthrough
    invoke-virtual {p2}, Landroid/view/Display$Mode;->getPhysicalWidth()I
    move-result v0
    const/16 v1, 0x438
    if-ne v0, v1, :raven_res_passthrough
    const/4 p2, 0x0

    :raven_res_passthrough
    iget-object v0, p0, Lcom/android/server/display/DisplayManagerService;->mSyncRoot:Lcom/android/server/display/DisplayManagerService$SyncRoot;"""


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA
    assert sha(SOURCE_SMALI) == EXPECTED_SMALI_SHA
    assert sha(SOURCE_FF) == EXPECTED_FF_SHA

    if OUT_JAR_DIR.exists():
        shutil.rmtree(OUT_JAR_DIR)
    smali_dir = OUT_JAR_DIR / "smali"
    smali_dir.mkdir(parents=True)

    text = SOURCE_SMALI.read_text()
    assert text.count(BEFORE) == 1
    (smali_dir / "DisplayManagerService.smali").write_text(text.replace(BEFORE, AFTER, 1))

    audit = OUT_JAR_DIR / "audit.tsv"
    audit.write_text(
        "Lcom/android/server/display/DisplayManagerService;\t"
        "setUserPreferredDisplayModeInternal(ILandroid/view/Display$Mode;Z)V\t\t\n"
    )

    jdk = ROOT / "tools/jdk17/bin"
    classpath = str(ROOT / "tools/smali/*")
    classes = OUT_JAR_DIR / "java"
    classes.mkdir(exist_ok=True)
    subprocess.run(
        [jdk / "javac", "-cp", classpath, "-d", classes,
         *(ROOT / "scripts/java" / f"{n}.java" for n in ("DexAssemble", "DexPatchAudit", "DexRoundTrip"))],
        check=True,
    )
    java = [jdk / "java", "-cp", f"{classes}:{classpath}"]
    replacement = OUT_JAR_DIR / "replacement.dex"
    subprocess.run([*java, "DexAssemble", smali_dir, replacement], check=True)
    subprocess.run([*java, "DexPatchAudit", SOURCE_JAR, replacement, audit], check=True)

    member = OUT_JAR_DIR / "source-member.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(member, "w") as dst:
        dst.writestr("classes.dex", src.read("classes.dex"))

    dexdir = OUT_JAR_DIR / "dex"
    subprocess.run([*java, "DexRoundTrip", member, dexdir, replacement], check=True)
    dex = (dexdir / "classes.dex").read_bytes()
    verify_dex(dex)

    candidate = OUT_JAR_DIR / "services.jar"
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

    OUT_FF_DIR.mkdir(parents=True, exist_ok=True)
    ff_text = SOURCE_FF.read_text()
    old_ff = "<SEC_FLOATING_FEATURE_COMMON_CONFIG_DYN_RESOLUTION_CONTROL>WQHD,FHD,HD</SEC_FLOATING_FEATURE_COMMON_CONFIG_DYN_RESOLUTION_CONTROL>"
    new_ff = "<SEC_FLOATING_FEATURE_COMMON_CONFIG_DYN_RESOLUTION_CONTROL>WQHD,FHD</SEC_FLOATING_FEATURE_COMMON_CONFIG_DYN_RESOLUTION_CONTROL>"
    assert ff_text.count(old_ff) == 1
    out_ff = OUT_FF_DIR / "floating_feature.xml"
    out_ff.write_text(ff_text.replace(old_ff, new_ff, 1))

    print("services.jar", candidate, sha(candidate))
    print("floating_feature.xml", out_ff, sha(out_ff))


if __name__ == "__main__":
    main()
