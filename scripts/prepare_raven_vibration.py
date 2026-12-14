"""Guard the exact installed ZZKN vibration adapters and audit the replacement DEX."""
import argparse
import subprocess
import struct
import zipfile
from pathlib import Path
from build_services_core import ROOT, sha, verify_dex

source = ROOT / 'out/framework/raven-services-udfps-v2/services.jar'
parser = argparse.ArgumentParser(description=__doc__)
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--soft-home-haptics', action='store_true')
mode.add_argument('--pixel-haptics', action='store_true')
mode.add_argument('--distinct-feedback', action='store_true')
options = parser.parse_args()
revision = 4 if options.distinct_feedback else 3 if options.pixel_haptics else 2 if options.soft_home_haptics else 1
output = ROOT / 'out/framework' / f'raven-vibration-v{revision}'
smali = output / 'smali'
smali.mkdir(parents=True, exist_ok=True)
assert sha(source) == 'c8b7e26501f3948b96c8f387fce8dc1c77add83b94da254a36c565c5e712f61d'
patches = [
    ('RampDownAdapter', 'createStepsDown(JF)Ljava/util/List;',
     '018863ec821ffa06c78cf497fe7a14be434dde7ccdec6a76cc1ce2d7e4ada273',
     '    if-gtz p0, :cond_12\n\n    new-instance p0, Ljava/util/ArrayList;',
     '''    # An unresolved DEFAULT_AMPLITUDE is legal in the original step.
    # Interpolating it would create illegal fractional negative amplitudes.
    const/high16 v1, -0x40800000    # -1.0f
    cmpl-float v1, p3, v1
    if-eqz v1, :raven_no_ramp
    if-gtz p0, :cond_12

    :raven_no_ramp
    new-instance p0, Ljava/util/ArrayList;'''),
    ('VibrationStepConductor', 'prepareToStart()Z',
     '3be17d0c483c512c64829f71e11eb7bc0b2d069dced9ffef89c8087371109cd3',
     '''    invoke-virtual {v4, v2}, Landroid/os/CombinedVibration;->adapt(Landroid/os/CombinedVibration$VibratorAdapter;)Landroid/os/CombinedVibration;

    move-result-object v2

    if-nez v2, :cond_216''',
     '''    :raven_adapt_start
    invoke-virtual {v4, v2}, Landroid/os/CombinedVibration;->adapt(Landroid/os/CombinedVibration$VibratorAdapter;)Landroid/os/CombinedVibration;
    move-result-object v2
    :raven_adapt_end
    .catch Ljava/lang/IllegalArgumentException; {:raven_adapt_start .. :raven_adapt_end} :raven_invalid_effect
    goto :raven_adapted

    :raven_invalid_effect
    move-exception v2
    const-string v4, "RavenVibration"
    const-string v5, "Ignoring invalid adapted vibration"
    invoke-static {v4, v5, v2}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I
    return v17

    :raven_adapted
    if-nez v2, :cond_216'''),
]
if options.soft_home_haptics or options.pixel_haptics or options.distinct_feedback:
    patches.append((
        'AbstractVibratorStep', 'changeAmplitude(F)V',
        'caa6815fe39c5fd7822ad1a3a9c1bf3300123b3a3fc5550dd3af7c0250465ae0',
        '''.method public final changeAmplitude(F)V
    .registers 4
''',
        '''.method public final changeAmplitude(F)V
    .registers 6

    # Resolve only the unspecified amplitude on launcher touch effects.
    const/high16 v0, -0x40800000    # -1.0f
    cmpl-float v0, p1, v0
    if-nez v0, :raven_amplitude_ready
    iget-object v0, p0, Lcom/android/server/vibrator/Step;->conductor:Lcom/android/server/vibrator/VibrationStepConductor;
    iget-object v1, v0, Lcom/android/server/vibrator/VibrationStepConductor;->mVibration:Lcom/android/server/vibrator/HalVibration;
    iget-object v1, v1, Lcom/android/server/vibrator/Vibration;->callerInfo:Lcom/android/server/vibrator/VibrationSession$CallerInfo;
    iget-object v2, v1, Lcom/android/server/vibrator/VibrationSession$CallerInfo;->attrs:Landroid/os/VibrationAttributes;
    invoke-virtual {v2}, Landroid/os/VibrationAttributes;->getUsage()I
    move-result v2
    const/16 v3, 0x12
    if-ne v2, v3, :raven_amplitude_ready
    iget-object v1, v1, Lcom/android/server/vibrator/VibrationSession$CallerInfo;->opPkg:Ljava/lang/String;
    const-string v2, "com.sec.android.app.launcher"
    invoke-virtual {v2, v1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :raven_amplitude_ready
    iget-object v0, v0, Lcom/android/server/vibrator/VibrationStepConductor;->vibrationSettings:Lcom/android/server/vibrator/VibrationSettings;
    invoke-virtual {v0, v3}, Lcom/android/server/vibrator/VibrationSettings;->getCurrentMagnitude(I)I
    move-result v0
    const/4 v1, 0x0
    invoke-static {v0, v1}, Ljava/lang/Math;->max(II)I
    move-result v0
    const/16 v1, 0x2710
    invoke-static {v0, v1}, Ljava/lang/Math;->min(II)I
    move-result v0
    int-to-float p1, v0
    const v1, 0x469c4000    # 20000.0f
    div-float/2addr p1, v1

    :raven_amplitude_ready
'''))
if options.pixel_haptics or options.distinct_feedback:
    directory = ROOT / 'patches/android/raven-haptics'
    name, signature, digest, old, new = patches[1]
    tick = (directory / 'short-touch-tick.smali.inc').read_text()
    assert new.count('    :raven_adapted\n') == 1
    patches[1] = (name, signature, digest, old, new.replace(
        '    :raven_adapted\n', '    :raven_adapted\n' + tick))
    name, signature, digest, old, new = patches[2]
    new = (directory / 'default-amplitude.smali.inc').read_text()
    patches[2] = (name, signature, digest, old, new)
if options.distinct_feedback:
    patches.append((
        'HapticFeedbackVibrationProvider', 'getVibrationForHapticFeedback(I)Landroid/os/VibrationEffect;',
        '1999ae886fdfc38b2c9151a0977b0d4afdd1c911e82775c553ea52120f227b1c',
        '.method public static getVibrationForHapticFeedback(I)Landroid/os/VibrationEffect;\n    .registers 4\n',
        (directory / 'confirm-reject.smali.inc').read_text(),
    ))
audit = output / 'audit.tsv'
rows = []
for name, signature, expected, before, after in patches:
    descriptor = 'Lcom/android/server/vibrator/' + name + ';'
    original = ROOT / 'work/vib-audit' / (descriptor[1:-1] + '.smali')
    assert sha(original) == expected
    text = original.read_text()
    assert text.count(before) == 1
    (smali / original.name).write_text(text.replace(before, after))
    rows.append(f'{descriptor}\t{signature}\t\t\n')
audit.write_text(''.join(rows))
jdk = ROOT / 'tools/jdk17/bin'
classpath = str(ROOT / 'tools/smali/*')
classes = output / 'java'
classes.mkdir(exist_ok=True)
subprocess.run([jdk/'javac','-cp',classpath,'-d',classes,*(
    ROOT/'scripts/java'/f'{name}.java' for name in ('DexAssemble','DexPatchAudit','DexRoundTrip'))], check=True)
java = [jdk/'java','-cp',f'{classes}:{classpath}']
replacement = output / 'replacement.dex'
subprocess.run([*java,'DexAssemble',smali,replacement],check=True)
subprocess.run([*java,'DexPatchAudit',source,replacement,audit],check=True)
member = output/'source-member.jar'
with zipfile.ZipFile(source) as src, zipfile.ZipFile(member,'w') as dst:
    dst.writestr('classes.dex',src.read('classes2.dex'))
dexdir = output/'dex'
subprocess.run([*java,'DexRoundTrip',member,dexdir,replacement],check=True)
dex = (dexdir/'classes.dex').read_bytes()
verify_dex(dex)
candidate = output/'services.jar'
with zipfile.ZipFile(source) as src, zipfile.ZipFile(candidate,'x') as dst:
    for old in src.infolist():
        data = dex if old.filename=='classes2.dex' else src.read(old)
        entry = zipfile.ZipInfo(old.filename, old.date_time)
        entry.compress_type = old.compress_type
        entry.external_attr = old.external_attr
        if entry.filename.endswith('.dex'):
            padding = (-(dst.fp.tell()+30+len(entry.filename))) % 4096
            if padding:
                padding = (padding-4) % 4096
                entry.extra = struct.pack('<HH',0xd935,padding)+bytes(padding)
        dst.writestr(entry,data)
with zipfile.ZipFile(source) as src, zipfile.ZipFile(candidate) as dst:
    assert dst.testzip() is None
    assert src.namelist()==dst.namelist()
    assert all(src.read(x)==dst.read(x) for x in src.namelist() if x!='classes2.dex')
print(candidate, sha(candidate))
