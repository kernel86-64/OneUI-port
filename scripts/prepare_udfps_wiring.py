#!/usr/bin/env python3
"""Stage guarded raven pointer bridge publication, listener and duplicate suppression."""
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess
from validate_bridge_api import validate

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    'FingerprintProvider.smali': ('classes.dex-0/com/android/server/biometrics/sensors/fingerprint/aidl',
                                '96d2f6a54e9a228305e05a751c85237de3b3bdd2a961f051ac8590bcce356429'),
    'WindowManagerService.smali': ('classes.dex-1/com/android/server/wm',
                                 '9fe1b3211a35edb93df0ba79e0464ef8823d6034a4cabf572225e30fad0c1a0d'),
    'SemFingerprintServiceExtImpl$$ExternalSyntheticLambda12.smali':
        ('classes.dex-0/com/android/server/biometrics/sensors/fingerprint',
         '1e3bef3fb2b034f028ec48179c8bd1a2b4a286ad0722e3774958b82f26a97b6a'),
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    api = validate()
    bridge_report = ROOT / 'out/compat/raven-udfps-bridge-v1/build.json'
    build = json.loads(bridge_report.read_text())
    compiled = Path(build['output_dex'])
    source_java = Path(build['source'])
    if sha(compiled) != build['output_dex_sha256'] or sha(source_java) != build['source_sha256']:
        raise ValueError('Compiled bridge changed since JVM checks')
    output = ROOT / 'out/patches/raven-udfps-wiring-v1'
    output.mkdir(parents=True, exist_ok=False)
    original = {}
    for name, (directory, expected) in INPUTS.items():
        path = ROOT / 'work/s947b-services-container-audit' / directory / name
        if sha(path) != expected:
            raise ValueError('Donor wiring input changed: ' + name)
        original[name] = (path, path.read_text())
    changed = {}
    provider = original['FingerprintProvider.smali'][1]
    field = '.field public static volatile sInstance:Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider;'
    if '->sInstance:' in provider or provider.count('# instance fields') != 1:
        raise ValueError('Provider field already exists or layout changed')
    provider = provider.replace('# instance fields', '# static fields\n' + field + '\n\n# instance fields', 1)
    anchor = '    :cond_338\n    return-void'
    publish = '''    :cond_338
    iget-object v0, v1, Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider;->mHalInstanceName:Ljava/lang/String;
    const-string v2, "default"
    invoke-virtual {v2, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v0
    if-eqz v0, :raven_provider_done
    sput-object v1, Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider;->sInstance:Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider;
    :raven_provider_done
    return-void'''
    if provider.count(anchor) != 1:
        raise ValueError('Provider successful-constructor exit changed')
    ctor = re.search(r'^\.method public constructor (<init>\([^\n]+)', provider, re.M).group(1)
    changed['FingerprintProvider.smali'] = (provider.replace(anchor, publish), [ctor], [field])
    wms = original['WindowManagerService.smali'][1]
    anchor = '''    :cond_283
    :goto_283
    iget-object p0, p0, Lcom/android/server/wm/WindowManagerService;->mNotifier:Lcom/android/server/wm/BackgroundActivityStartNotifier;'''
    inject = '''    :cond_283
    :goto_283
    new-instance v0, Lcom/android/server/wm/RavenUdfpsPointerBridge;
    iget-object v1, p0, Lcom/android/server/wm/WindowManagerService;->mContext:Landroid/content/Context;
    invoke-direct {v0, v1}, Lcom/android/server/wm/RavenUdfpsPointerBridge;-><init>(Landroid/content/Context;)V
    const/4 v1, 0x0
    invoke-virtual {p0, v0, v1}, Lcom/android/server/wm/WindowManagerService;->registerPointerEventListener(Landroid/view/WindowManagerPolicyConstants$PointerEventListener;I)V

    iget-object p0, p0, Lcom/android/server/wm/WindowManagerService;->mNotifier:Lcom/android/server/wm/BackgroundActivityStartNotifier;'''
    if wms.count(anchor) != 1 or '.field public final mContext:Landroid/content/Context;' not in wms:
        raise ValueError('WMS registration context changed')
    if not re.search(r'^\.method public registerPointerEventListener\(Landroid/view/WindowManagerPolicyConstants\$PointerEventListener;I\)V$', wms, re.M):
        raise ValueError('WMS listener API changed')
    changed['WindowManagerService.smali'] = (wms.replace(anchor, inject), ['systemReady()V'], [])
    name = 'SemFingerprintServiceExtImpl$$ExternalSyntheticLambda12.smali'
    dummy = original[name][1]
    anchor = '.method public final run()V\n    .registers 8\n'
    guard = '''.method public final run()V
    .registers 8

    sget-boolean v0, Lcom/android/server/biometrics/SemBiometricFeature;->FP_FEATURE_USE_AOSP_HAL:Z
    if-eqz v0, :raven_samsung_touch
    return-void
    :raven_samsung_touch
'''
    if dummy.count(anchor) != 1 or dummy.count('->onPointerDown(') != 1 or dummy.count('->onPointerUp(') != 1:
        raise ValueError('Samsung duplicate touch path changed')
    changed[name] = (dummy.replace(anchor, guard), ['run()V'], [])
    records = []
    for name, (text, methods, fields) in changed.items():
        source, before = original[name]
        target = output / name
        target.write_text(text)
        (output / (name + '.diff')).write_text(''.join(difflib.unified_diff(before.splitlines(True),
            text.splitlines(True), fromfile='original/' + name, tofile='raven/' + name)))
        descriptor = re.search(r'^\.class .* (L[^ ]+;)$', text, re.M).group(1)
        records.append({'descriptor': descriptor, 'source': str(source), 'source_sha256': sha(source),
                        'patched': str(target), 'patched_sha256': sha(target),
                        'changed_methods': methods, 'added_fields': fields})
    java = ROOT / 'tools/jdk17/bin/java'
    javac = ROOT / 'tools/jdk17/bin/javac'
    classes = ROOT / 'out/dex-container-tools'
    dependencies = str(ROOT / 'tools/smali/*')
    subprocess.run([str(javac), '-cp', dependencies + ':' + str(classes), '-d', str(classes),
                    str(ROOT / 'scripts/java/DexRoundTrip.java'), str(ROOT / 'scripts/java/DexExportSingle.java')], check=True)
    descriptor = 'Lcom/android/server/wm/RavenUdfpsPointerBridge;'
    helper_smali = output / 'RavenUdfpsPointerBridge.smali'
    canonical = subprocess.check_output([str(java), '-cp', str(classes) + ':' + dependencies,
                        'DexExportSingle', str(compiled), descriptor, str(helper_smali)], text=True).strip()
    if canonical != sha(helper_smali):
        raise ValueError('Canonical helper export mismatch')
    records.append({'descriptor': descriptor, 'source': str(source_java), 'source_sha256': sha(source_java),
                    'patched': str(helper_smali), 'patched_sha256': sha(helper_smali), 'new_class': True,
                    'canonical_sha256': canonical, 'compiled_dex': str(compiled),
                    'compiled_dex_sha256': sha(compiled), 'changed_methods': ['*'], 'added_fields': []})
    result = {'classes': records, 'public_api_audit': api,
              'bridge_build_sha256': sha(bridge_report),
              'scope': 'Isolated services.jar wiring stage; no phone/image writes',
              'hardware_tested': False, 'installed_in_image': False,
              'limitations': ['Default AIDL provider only; virtual/test fingerprint providers excluded',
                              'Actual enroll/authentication, optical HBM and AOD remain hardware checks']}
    (output / 'plan.json').write_text(json.dumps(result, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    main()
