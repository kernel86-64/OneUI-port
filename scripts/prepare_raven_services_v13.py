#!/usr/bin/env python3
"""Build services.jar v13: persist 1440x3120 userPreferredDisplayMode in DisplayManagerService (keeps v12 WMS patches)."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "out/framework/raven-services-v12/services.jar"
EXPECTED_SOURCE_JAR_SHA = "771025d8f8715f10300f5bd288eb1507d59a317396ea41d4436a62da840a1825"
SOURCE_SMALI = ROOT / "work/raven-display-audit/smali/com/android/server/display/DisplayManagerService.smali"
OUT_JAR_DIR = ROOT / "out/framework/raven-services-v13"

BEFORE = """.method public final setUserPreferredDisplayModeInternal(ILandroid/view/Display$Mode;Z)V
    .registers 9

    iget-object v0, p0, Lcom/android/server/display/DisplayManagerService;->mSyncRoot:Lcom/android/server/display/DisplayManagerService$SyncRoot;"""

AFTER = """.method public final setUserPreferredDisplayModeInternal(ILandroid/view/Display$Mode;Z)V
    .registers 9

    # SecDisplayUtils assumes 2-mode panels are FHD+WUXGA and leaves mWQHDWidth=0,
    # falling back to display.getMode() (refreshRate > 0, width == 1080) when switching
    # from FHD+ back to QHD+. Replace it with an explicit 1440x3120 Display.Mode(1440, 3120, 0.0f)
    # so DisplayManagerService persists 1440x3120 in display-manager-state.xml across reboots.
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
    new-instance p2, Landroid/view/Display$Mode;
    const/16 v0, 0x5a0
    const/16 v1, 0xc30
    const/4 v2, 0x0
    invoke-direct {p2, v0, v1, v2}, Landroid/view/Display$Mode;-><init>(IIF)V

    :raven_res_passthrough
    iget-object v0, p0, Lcom/android/server/display/DisplayManagerService;->mSyncRoot:Lcom/android/server/display/DisplayManagerService$SyncRoot;"""


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA, f"Unexpected source jar sha: {sha(SOURCE_JAR)}"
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
