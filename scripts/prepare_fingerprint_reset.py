#!/usr/bin/env python3
"""Stage guarded Samsung -> AOSP resetLockout flow; never contact the live HAL."""
import difflib
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'work/s947b-services-container-audit/classes.dex-0/com/android/server/biometrics/sensors/fingerprint/aidl'
INPUTS = {
    'FingerprintResetLockoutClient.smali': '681185ca5e88ea93331441e02b679429c1d8d0bb45bdafd736ef731601bbb5ff',
    'FingerprintProvider$$ExternalSyntheticLambda0.smali': '732d1e7aaea5b26bcc1957070be0e99b8c3d69d11efb970a0fcf18bb19cf7d3a',
}
START_HAL = '''.method public final startHalOperation()V
    .registers 4

    :try_start_hal
    iget-object v0, p0, Lcom/android/server/biometrics/sensors/HalClientMonitor;->mLazyDaemon:Ljava/util/function/Supplier;
    invoke-interface {v0}, Ljava/util/function/Supplier;->get()Ljava/lang/Object;
    move-result-object v0
    check-cast v0, Lcom/android/server/biometrics/sensors/fingerprint/aidl/AidlSession;
    if-eqz v0, :reset_failed
    iget-object v1, v0, Lcom/android/server/biometrics/sensors/fingerprint/aidl/AidlSession;->mSession:Landroid/hardware/biometrics/fingerprint/ISession;
    if-eqz v1, :reset_failed
    iget-object v2, p0, Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintResetLockoutClient;->mHardwareAuthToken:Landroid/hardware/keymaster/HardwareAuthToken;
    if-eqz v2, :reset_failed
    invoke-interface {v1, v2}, Landroid/hardware/biometrics/fingerprint/ISession;->resetLockout(Landroid/hardware/keymaster/HardwareAuthToken;)V
    :try_end_hal
    .catch Landroid/os/RemoteException; {:try_start_hal .. :try_end_hal} :reset_exception
    .catch Ljava/lang/RuntimeException; {:try_start_hal .. :try_end_hal} :reset_exception

    # Completion remains pending until the existing response handler receives
    # the HAL's actual onLockoutCleared callback. No synthetic notification.
    return-void

    :reset_exception
    move-exception v0
    const-string v1, "FingerprintResetLockoutClient"
    const-string v2, "Pixel HAL resetLockout failed"
    invoke-static {v1, v2, v0}, Landroid/util/Slog;->w(Ljava/lang/String;Ljava/lang/String;Ljava/lang/Throwable;)I

    :reset_failed
    const/4 v0, 0x1
    const/4 v1, 0x0
    invoke-virtual {p0, v0, v1}, Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintResetLockoutClient;->onError(II)V
    return-void
.end method'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    output = ROOT / 'out/patches/raven-fingerprint-reset-v1'
    output.mkdir(parents=True, exist_ok=False)
    original = {}
    for name, expected in INPUTS.items():
        data = (SOURCE / name).read_bytes()
        if sha(data) != expected:
            raise ValueError('Donor class hash mismatch: ' + name)
        original[name] = data.decode()
    name = 'FingerprintResetLockoutClient.smali'
    client = original[name]
    field = '.field public mHardwareAuthToken:Landroid/hardware/keymaster/HardwareAuthToken;'
    anchor = '.field public mBiometricStrength:I'
    if client.count(anchor) != 1 or field in client:
        raise ValueError('Unexpected reset-client fields')
    client = client.replace(anchor, anchor + '\n\n' + field)
    pattern = r'(?ms)^\.method public final startHalOperation\(\)V\n.*?^\.end method'
    client, count = re.subn(pattern, lambda _: START_HAL, client)
    if count != 1 or '->onLockoutCleared()V' in client:
        raise ValueError('Unexpected reset method or synthetic completion')

    name2 = 'FingerprintProvider$$ExternalSyntheticLambda0.smali'
    provider = original[name2]
    call = '    invoke-static/range {p0 .. p0}, Lcom/android/server/biometrics/HardwareAuthTokenUtils;->toHardwareAuthToken([B)Landroid/hardware/keymaster/HardwareAuthToken;'
    if provider.count(call) != 1:
        raise ValueError('HAT conversion anchor changed')
    provider = provider.replace(call, call + '\n\n    move-result-object v5\n\n'
                                '    iput-object v5, v4, Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintResetLockoutClient;->mHardwareAuthToken:Landroid/hardware/keymaster/HardwareAuthToken;')
    # Keep the genuine callback object, but remove the Samsung shortcut that
    # clears lockout immediately while authentication is active. The standard
    # scheduler must own this client when the asynchronous HAL callback arrives.
    start = '    invoke-virtual {v1}, Lcom/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider;->semGetCurrentClient()Lcom/android/server/biometrics/sensors/BaseClientMonitor;'
    end = '    :cond_11d\n'
    left = provider.index(start)
    right = provider.index(end, left) + len(end)
    shortcut = provider[left:right]
    if shortcut.count('->resetLockoutFor(IIJ)V') != 1 or shortcut.count('->onClientFinished(') != 1:
        raise ValueError('Samsung reset shortcut changed')
    if provider[:left].count(start) or end in provider[right:]:
        raise ValueError('Ambiguous shortcut anchors')
    provider = provider[:left] + provider[right:]
    # This removed block has no external branch target: audit all label uses.
    if ':cond_11d' in provider:
        raise ValueError('Dangling reset branch')
    records = []
    for filename, text, method, added_fields in [
        (name, client, 'startHalOperation()V', [field]),
        (name2, provider, 'run()V', []),
    ]:
        path = output / filename
        path.write_text(text)
        (output / (filename + '.diff')).write_text(''.join(difflib.unified_diff(
            original[filename].splitlines(True), text.splitlines(True), fromfile='original/' + filename,
            tofile='raven/' + filename)))
        descriptor = re.search(r'^\.class .* (L[^ ]+;)$', text, re.M).group(1)
        records.append({'descriptor': descriptor, 'source': str(SOURCE / filename),
                        'source_sha256': INPUTS[filename], 'patched': str(path),
                        'patched_sha256': sha(path.read_bytes()), 'changed_methods': [method],
                        'added_fields': added_fields})
    report = {'device': 'raven', 'donor': 'S947BXXU6ZZKN', 'classes': records,
              'changes': ['Retain the real converted HAT in the reset client',
                          'Send ISession.resetLockout(HAT) to the genuine HAL',
                          'Missing session/token and transport/runtime exceptions finish with error',
                          'Schedule reset instead of immediately clearing framework lockout',
                          'Keep successful completion in the unmodified HAL callback handler'],
              'scope': 'Isolated smali candidates, no JAR/image/device writes',
              'hardware_tested': False, 'art_fixture_tested': False}
    (output / 'plan.json').write_text(json.dumps(report, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    main()
