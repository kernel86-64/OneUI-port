"""Patch WindowManagerService.addWindow in services.jar v8 to suppress SSRM Warning dialog without crashing SDHMS."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "out/framework/raven-services-v7/services.jar"
EXPECTED_SOURCE_JAR_SHA = "6868d3d5c95a2be809d5ced2192e75ac6d9092bd83a03eb647e3c8447270e600"
SOURCE_WMS = ROOT / "out/patches/raven-udfps-wiring-v1/WindowManagerService.smali"
OUT_JAR_DIR = ROOT / "out/framework/raven-services-v10"

BEFORE_ADD = """    new-array v6, v8, [I

    iget v0, v10, Landroid/view/WindowManager$LayoutParams;->privateFlags:I"""

AFTER_ADD = """    new-array v6, v8, [I

    # Raven: suppress SSRM Warning TYPE_KEYGUARD_DIALOG (0x7d9) from com.sec.android.sdhms
    iget v0, v10, Landroid/view/WindowManager$LayoutParams;->type:I
    const/16 v2, 0x7d9
    if-ne v0, v2, :raven_ssrm_ok
    iget-object v0, v10, Landroid/view/WindowManager$LayoutParams;->packageName:Ljava/lang/String;
    const-string v2, "com.sec.android.sdhms"
    invoke-virtual {v2, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v0
    if-eqz v0, :raven_ssrm_ok
    const/4 v0, 0x0
    iput v0, v10, Landroid/view/WindowManager$LayoutParams;->alpha:F
    iput v0, v10, Landroid/view/WindowManager$LayoutParams;->dimAmount:F
    iget v0, v10, Landroid/view/WindowManager$LayoutParams;->flags:I
    or-int/lit8 v0, v0, 0x18
    and-int/lit8 v0, v0, -0x3
    iput v0, v10, Landroid/view/WindowManager$LayoutParams;->flags:I

    :raven_ssrm_ok
    iget v0, v10, Landroid/view/WindowManager$LayoutParams;->privateFlags:I"""

BEFORE_RELAYOUT = """    :goto_6e
    iget v5, v13, Lcom/android/server/wm/WindowState;->mRelayoutSeq:I"""

AFTER_RELAYOUT = """    :goto_6e
    # Raven: force View.GONE (8) and clear dim/touch on SSRM Warning TYPE_KEYGUARD_DIALOG (0x7d9) from com.sec.android.sdhms
    move-object/from16 v23, v6
    iget-object v5, v13, Lcom/android/server/wm/WindowState;->mAttrs:Landroid/view/WindowManager$LayoutParams;
    iget v6, v5, Landroid/view/WindowManager$LayoutParams;->type:I
    const/16 v5, 0x7d9
    if-ne v6, v5, :raven_relayout_ok
    iget-object v5, v13, Lcom/android/server/wm/WindowState;->mAttrs:Landroid/view/WindowManager$LayoutParams;
    iget-object v5, v5, Landroid/view/WindowManager$LayoutParams;->packageName:Ljava/lang/String;
    const-string v6, "com.sec.android.sdhms"
    invoke-virtual {v6, v5}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v5
    if-eqz v5, :raven_relayout_ok
    const/16 v10, 0x8
    if-eqz v7, :raven_relayout_ok
    const/4 v5, 0x0
    iput v5, v7, Landroid/view/WindowManager$LayoutParams;->alpha:F
    iput v5, v7, Landroid/view/WindowManager$LayoutParams;->dimAmount:F
    iget v5, v7, Landroid/view/WindowManager$LayoutParams;->flags:I
    or-int/lit8 v5, v5, 0x18
    and-int/lit8 v5, v5, -0x3
    iput v5, v7, Landroid/view/WindowManager$LayoutParams;->flags:I

    :raven_relayout_ok
    move-object/from16 v6, v23
    iget v5, v13, Lcom/android/server/wm/WindowState;->mRelayoutSeq:I"""


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA, f"Unexpected source jar sha: {sha(SOURCE_JAR)}"
    if OUT_JAR_DIR.exists():
        shutil.rmtree(OUT_JAR_DIR)
    smali_dir = OUT_JAR_DIR / "smali"
    smali_dir.mkdir(parents=True)

    text = SOURCE_WMS.read_text()
    assert text.count(BEFORE_ADD) == 1, f"Expected 1 addWindow anchor, got {text.count(BEFORE_ADD)}"
    assert text.count(BEFORE_RELAYOUT) == 1, f"Expected 1 relayoutWindow anchor, got {text.count(BEFORE_RELAYOUT)}"
    text = text.replace(BEFORE_ADD, AFTER_ADD, 1).replace(BEFORE_RELAYOUT, AFTER_RELAYOUT, 1)
    (smali_dir / "WindowManagerService.smali").write_text(text)

    audit = OUT_JAR_DIR / "audit.tsv"
    audit.write_text(
        "Lcom/android/server/wm/WindowManagerService;\t"
        "addWindow(Lcom/android/server/wm/Session;Landroid/view/IWindow;Landroid/view/WindowManager$LayoutParams;IIII)Landroid/view/AddWindowResult;|"
        "relayoutWindow(Lcom/android/server/wm/Session;Landroid/view/IWindow;Landroid/view/WindowManager$LayoutParams;IIIIIILandroid/view/WindowRelayoutResult;Landroid/view/SurfaceControl;)I\t\t\n"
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
    subprocess.run([*java, "DexPatchAudit", SOURCE_JAR, replacement, audit], check=True)

    member = OUT_JAR_DIR / "source-member.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(member, "w") as dst:
        dst.writestr("classes.dex", src.read("classes2.dex"))

    dexdir = OUT_JAR_DIR / "dex"
    subprocess.run([*java, "DexRoundTrip", member, dexdir, replacement], check=True)
    dex = (dexdir / "classes.dex").read_bytes()
    verify_dex(dex)

    candidate = OUT_JAR_DIR / "services.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(candidate, "x") as dst:
        for old in src.infolist():
            data = dex if old.filename == "classes2.dex" else src.read(old)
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
        assert all(src.read(x) == dst.read(x) for x in src.namelist() if x != "classes2.dex")

    print("services.jar v8:", candidate, sha(candidate))


if __name__ == "__main__":
    main()
