#!/usr/bin/env python3
"""Build services.jar v15: expose Pixel battery health (charge_full / charge_full_design) via SEM_BATTERY_PROPERTY_BSOH (0x6b) and return true for IC auth (0x6a)."""
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path

from build_services_core import ROOT, sha, verify_dex

SOURCE_JAR = ROOT / "out/framework/raven-services-v14/services.jar"
EXPECTED_SOURCE_JAR_SHA = "c618ad268ff00d78b6604369cf867e6d3ee53cccfbb35ced8acfbe7578d7ac52"
SOURCE_SMALI = ROOT / "work/raven-battinfo-audit/services-smali/com/android/server/BatteryService$BatteryPropertiesRegistrar.smali"
OUT_JAR_DIR = ROOT / "out/framework/raven-services-v15"

BEFORE_BOOL = """    :cond_10
    iget-object p0, p0, Lcom/android/server/BatteryService$BatteryPropertiesRegistrar;->this$0:Lcom/android/server/BatteryService;

    iget-object p0, p0, Lcom/android/server/BatteryService;->mBattInfoManager:Lcom/android/server/battery/batteryInfo/BattInfoManager;

    invoke-virtual {p0}, Lcom/android/server/battery/batteryInfo/BattInfoManager;->getIcAuthenticationResults()[Z

    move-result-object p0

    if-eqz p0, :cond_2d

    array-length v0, p0

    invoke-static {v2, v0}, Ljava/util/stream/IntStream;->range(II)Ljava/util/stream/IntStream;

    move-result-object v0

    new-instance v2, Lcom/android/server/BatteryService$BatteryPropertiesRegistrar$$ExternalSyntheticLambda1;

    invoke-direct {v2}, Ljava/lang/Object;-><init>()V

    iput-object p0, v2, Lcom/android/server/BatteryService$BatteryPropertiesRegistrar$$ExternalSyntheticLambda1;->f$0:[Z

    invoke-static {}, Ljava/lang/invoke/VarHandle;->storeStoreFence()V

    invoke-interface {v0, v2}, Ljava/util/stream/IntStream;->allMatch(Ljava/util/function/IntPredicate;)Z

    move-result v2"""

AFTER_BOOL = """    :cond_10
    # Raven: Pixel has no Samsung battery auth IC; return true so Battery Information displays health & cycle count
    const/4 v2, 0x1"""

BEFORE_BSOH = """    :pswitch_a1
    iget-object p0, p0, Lcom/android/server/BatteryService$BatteryPropertiesRegistrar;->this$0:Lcom/android/server/BatteryService;

    iget-object p0, p0, Lcom/android/server/BatteryService;->mBattInfoManager:Lcom/android/server/battery/batteryInfo/BattInfoManager;

    iget-boolean v5, p0, Lcom/android/server/battery/batteryInfo/BattInfoManager;->mInitFinished:Z

    if-nez v5, :cond_b1

    const-string/jumbo p0, "[getBsohValues]InitFinished False"

    invoke-static {v4, p0}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;)I

    goto/16 :goto_122"""

AFTER_BSOH = """    :pswitch_a1
    # Raven: compute real battery health (%) from Pixel charge_full / charge_full_design (fallback: health_index)
    const-string v0, "/sys/class/power_supply/battery/charge_full"

    invoke-static {v0}, Lcom/android/server/battery/BattUtils;->readNodeAsLong(Ljava/lang/String;)J

    move-result-wide v0

    const-string v2, "/sys/class/power_supply/battery/charge_full_design"

    invoke-static {v2}, Lcom/android/server/battery/BattUtils;->readNodeAsLong(Ljava/lang/String;)J

    move-result-wide v2

    const-wide/16 v8, 0x0

    cmp-long v4, v0, v8

    if-lez v4, :raven_bsoh_fallback

    cmp-long v4, v2, v8

    if-lez v4, :raven_bsoh_fallback

    const-wide/16 v8, 0x64

    mul-long/2addr v0, v8

    const-wide/16 v8, 0x2

    div-long v8, v2, v8

    add-long/2addr v0, v8

    div-long/2addr v0, v2

    goto :raven_bsoh_clamp

    :raven_bsoh_fallback
    const-string v0, "/sys/class/power_supply/battery/health_index"

    invoke-static {v0}, Lcom/android/server/battery/BattUtils;->readNodeAsLong(Ljava/lang/String;)J

    move-result-wide v0

    :raven_bsoh_clamp
    const-wide/16 v2, 0x64

    cmp-long v4, v0, v2

    if-lez v4, :raven_bsoh_min

    move-wide v0, v2

    :raven_bsoh_min
    const-wide/16 v2, 0x1

    cmp-long v4, v0, v2

    if-gez v4, :raven_bsoh_ret

    const-wide/16 v0, -0x1

    :raven_bsoh_ret
    new-array v7, v5, [J

    aput-wide v0, v7, v6

    goto/16 :goto_122

    # Unreachable original block retained for label compatibility
    iget-object p0, p0, Lcom/android/server/BatteryService$BatteryPropertiesRegistrar;->this$0:Lcom/android/server/BatteryService;

    iget-object p0, p0, Lcom/android/server/BatteryService;->mBattInfoManager:Lcom/android/server/battery/batteryInfo/BattInfoManager;

    iget-boolean v5, p0, Lcom/android/server/battery/batteryInfo/BattInfoManager;->mInitFinished:Z

    if-nez v5, :cond_b1

    goto/16 :goto_122"""


def main() -> None:
    assert sha(SOURCE_JAR) == EXPECTED_SOURCE_JAR_SHA, f"Unexpected source jar sha: {sha(SOURCE_JAR)}"
    if OUT_JAR_DIR.exists():
        shutil.rmtree(OUT_JAR_DIR)
    smali_dir = OUT_JAR_DIR / "smali"
    smali_dir.mkdir(parents=True)

    text = SOURCE_SMALI.read_text()
    assert text.count(BEFORE_BOOL) == 1, "BEFORE_BOOL not matched uniquely"
    assert text.count(BEFORE_BSOH) == 1, "BEFORE_BSOH not matched uniquely"
    patched = text.replace(BEFORE_BOOL, AFTER_BOOL, 1).replace(BEFORE_BSOH, AFTER_BSOH, 1)
    (smali_dir / "BatteryService$BatteryPropertiesRegistrar.smali").write_text(patched)

    audit = OUT_JAR_DIR / "audit.tsv"
    audit.write_text(
        "Lcom/android/server/BatteryService$BatteryPropertiesRegistrar;\t"
        "semGetValueAsBoolean(I)Z|semGetValuesAsLong(I)[J\t\t\n"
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
