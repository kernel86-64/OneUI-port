#!/usr/bin/env python3
"""Build services.jar v11: SSRM Warning suppression + software 720x1560 HD+ scaling in WindowManagerService."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from build_services_core import ROOT, sha, verify_dex
from prepare_raven_ssrm_suppress import (
    AFTER_ADD,
    AFTER_RELAYOUT,
    BEFORE_ADD,
    BEFORE_RELAYOUT,
    EXPECTED_SOURCE_JAR_SHA,
    SOURCE_JAR,
    SOURCE_WMS,
)

OUT_JAR_DIR = ROOT / "out/framework/raven-services-v12"

BEFORE_HD = """.method public final setForcedDisplaySizeDensity(IIIIZI)V
    .registers 8

    new-instance v0, Lcom/samsung/android/view/MultiResolutionChangeRequestInfo$Builder;"""

AFTER_HD = """.method public final setForcedDisplaySizeDensity(IIIIZI)V
    .registers 8

    # Raven: block unsupported HD+ (720p) density override (< 335 dpi) on display 0 so accidentally
    # tapping HD+ in SecSettings cannot break UI scaling. FHD+ (420) and QHD+ (560) pass through.
    if-nez p1, :raven_hd_passthrough
    const/4 v0, -0x1
    if-ne p2, v0, :raven_hd_passthrough
    if-ne p3, v0, :raven_hd_passthrough
    if-lez p4, :raven_hd_passthrough
    const/16 v0, 0x14f
    if-ge p4, v0, :raven_hd_passthrough
    return-void

    :raven_hd_passthrough
    new-instance v0, Lcom/samsung/android/view/MultiResolutionChangeRequestInfo$Builder;"""


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA, f"Unexpected source jar sha: {sha(SOURCE_JAR)}"
    if OUT_JAR_DIR.exists():
        shutil.rmtree(OUT_JAR_DIR)
    smali_dir = OUT_JAR_DIR / "smali"
    smali_dir.mkdir(parents=True)

    text = SOURCE_WMS.read_text()
    assert text.count(BEFORE_ADD) == 1, f"Expected 1 addWindow anchor, got {text.count(BEFORE_ADD)}"
    assert text.count(BEFORE_RELAYOUT) == 1, f"Expected 1 relayoutWindow anchor, got {text.count(BEFORE_RELAYOUT)}"
    assert text.count(BEFORE_HD) == 1, f"Expected 1 setForcedDisplaySizeDensity anchor, got {text.count(BEFORE_HD)}"
    text = (
        text.replace(BEFORE_ADD, AFTER_ADD, 1)
        .replace(BEFORE_RELAYOUT, AFTER_RELAYOUT, 1)
        .replace(BEFORE_HD, AFTER_HD, 1)
    )
    (smali_dir / "WindowManagerService.smali").write_text(text)

    audit = OUT_JAR_DIR / "audit.tsv"
    audit.write_text(
        "Lcom/android/server/wm/WindowManagerService;\t"
        "addWindow(Lcom/android/server/wm/Session;Landroid/view/IWindow;Landroid/view/WindowManager$LayoutParams;IIII)Landroid/view/AddWindowResult;|"
        "relayoutWindow(Lcom/android/server/wm/Session;Landroid/view/IWindow;Landroid/view/WindowManager$LayoutParams;IIIIIILandroid/view/WindowRelayoutResult;Landroid/view/SurfaceControl;)I|"
        "setForcedDisplaySizeDensity(IIIIZI)V\t\t\n"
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
        dst.writestr("classes.dex", src.read("classes2.dex"))

    subprocess.run([*java, "DexPatchAudit", member, replacement, audit], check=True)

    dexdir = OUT_JAR_DIR / "dex"
    subprocess.run([*java, "DexRoundTrip", member, dexdir, replacement], check=True)
    dex2 = (dexdir / "classes.dex").read_bytes()
    verify_dex(dex2)

    candidate = OUT_JAR_DIR / "services.jar"
    with zipfile.ZipFile(SOURCE_JAR) as src, zipfile.ZipFile(candidate, "x") as dst:
        for old in src.infolist():
            data = dex2 if old.filename == "classes2.dex" else src.read(old)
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

    print("services.jar", candidate, sha(candidate))


if __name__ == "__main__":
    main()
