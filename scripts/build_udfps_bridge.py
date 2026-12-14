#!/usr/bin/env python3
"""Compile the raven pointer bridge against bounded stubs, auditing target APIs."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import zipfile
from validate_bridge_api import validate

ROOT = Path(__file__).resolve().parents[1]
STUBS = {
    'android/graphics/Point.java': 'package android.graphics; public class Point { public int x,y; }',
    'android/content/Context.java': '''package android.content;
public class Context {
 private final android.view.Display display;
 public Context(android.view.Display d) { display=d; }
 public Object getSystemService(String name) { return (android.view.WindowManager)()->display; }
}''',
    'android/view/WindowManager.java': 'package android.view; public interface WindowManager { Display getDefaultDisplay(); }',
    'android/view/Display.java': '''package android.view; public class Display {
 public int width=1440,height=3120,rotation=0,state=2;
 public void getRealSize(android.graphics.Point p) {p.x=width;p.y=height;}
 public int getRotation(){return rotation;} public int getState(){return state;}
}''',
    'android/view/WindowManagerPolicyConstants.java': '''package android.view; public class WindowManagerPolicyConstants {
 public interface PointerEventListener { void onPointerEvent(MotionEvent event); }
}''',
    'android/view/MotionEvent.java': '''package android.view; public class MotionEvent {
 public int action,pointerId; public float x,y,minor,major; public long time,downTime;
 public int getActionMasked(){return action;} public int getActionIndex(){return 0;}
 public int getPointerCount(){return 1;} public int getPointerId(int index){return pointerId;}
 public float getRawX(int index){return x;} public float getRawY(int index){return y;}
 public float getTouchMinor(int index){return minor;} public float getTouchMajor(int index){return major;}
 public float getOrientation(int index){return 0f;}
 public long getEventTime(){return time;} public long getDownTime(){return downTime;}
}''',
    'android/util/Slog.java': 'package android.util; public class Slog { public static int w(String t,String m,Throwable e){throw new AssertionError(e);} }',
    'android/hardware/biometrics/fingerprint/PointerContext.java': '''package android.hardware.biometrics.fingerprint;
public class PointerContext { public int pointerId; public float x,y,minor,major,orientation; public long time,gestureStart; public boolean isAod; }''',
    'com/android/server/biometrics/sensors/BaseClientMonitor.java': 'package com.android.server.biometrics.sensors; public class BaseClientMonitor { public long mRequestId; public int mSensorId; }',
    'com/android/server/biometrics/sensors/fingerprint/Udfps.java': 'package com.android.server.biometrics.sensors.fingerprint; public interface Udfps {}',
    'com/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider.java': '''package com.android.server.biometrics.sensors.fingerprint.aidl;
import com.android.server.biometrics.sensors.BaseClientMonitor;
import android.hardware.biometrics.fingerprint.PointerContext;
public class FingerprintProvider {
 public static volatile FingerprintProvider sInstance;
 public BaseClientMonitor client; public int down,up,ready; public PointerContext lastDown,lastUp;
 public long lastUpRequest;
 public BaseClientMonitor semGetCurrentClient(){return client;}
 public void onPointerDown(long request,int sensor,PointerContext p){down++;lastDown=p;}
 public void onPointerUp(long request,int sensor,PointerContext p){up++;lastUp=p;lastUpRequest=request;}
 public void onUdfpsUiEvent(int event,long request,int sensor){if(event!=2)throw new AssertionError();ready++;}
}''',
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    source = ROOT / 'patches/android/RavenUdfpsPointerBridge.java'
    profile = json.loads((ROOT / 'config/raven.json').read_text())
    geometry = profile['display']['udfps_geometry']
    if profile['display']['native_pixels'] != [1440, 3120] or (geometry['native_x'], geometry['native_y'], geometry['native_radius']) != (720, 2361, 142):
        raise ValueError('Measured target geometry changed; regenerate bridge')
    public_api = validate()
    # Validate the hidden API prototypes used by the compile stubs against the
    # actual selected donor. Public Android API descriptors are audited separately.
    provider = ROOT / 'work/s947b-services-container-audit/classes.dex-0/com/android/server/biometrics/sensors/fingerprint/aidl/FingerprintProvider.smali'
    methods = ['semGetCurrentClient()Lcom/android/server/biometrics/sensors/BaseClientMonitor;',
               'onPointerDown(JILandroid/hardware/biometrics/fingerprint/PointerContext;)V',
               'onPointerUp(JILandroid/hardware/biometrics/fingerprint/PointerContext;)V', 'onUdfpsUiEvent(IJI)V']
    text = provider.read_text()
    if any(not re.search(r'^\.method public final ' + re.escape(method) + '$', text, re.M) for method in methods):
        raise ValueError('Fingerprint provider API changed')
    client = ROOT / 'work/s947b-fingerprint-protocol-audit/classes.dex-0/com/android/server/biometrics/sensors/BaseClientMonitor.smali'
    if '.field public mRequestId:J' not in client.read_text() or '.field public final mSensorId:I' not in client.read_text():
        raise ValueError('Fingerprint client fields changed')
    output = ROOT / 'out/compat/raven-udfps-bridge-v1'
    output.mkdir(parents=True, exist_ok=False)
    stub_root = output / 'compile-stubs'
    for relative, content in STUBS.items():
        target = stub_root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content + '\n')
    classes = output / 'classes'
    classes.mkdir()
    java = ROOT / 'tools/jdk17/bin/java'
    javac = ROOT / 'tools/jdk17/bin/javac'
    fixture = ROOT / 'tests/udfps_fixture/BridgeFixture.java'
    def run(name, command):
        process = subprocess.run(command, capture_output=True, timeout=90)
        (output / (name + '.log')).write_bytes(process.stdout + process.stderr)
        if process.returncode:
            raise RuntimeError(name + ' failed; inspect ' + str(output / (name + '.log')))
        return process.stdout.decode(errors='replace')
    run('javac', [str(javac), '--release', '8', '-d', str(classes), str(source), str(fixture)]
        + [str(p) for p in sorted(stub_root.rglob('*.java'))])
    result = run('fixture', [str(java), '-cp', str(classes), 'raven.fixture.BridgeFixture'])
    if 'BRIDGE_FIXTURE_PASS checks=69' not in result:
        raise ValueError('Incomplete bridge fixture checks')
    stubs_jar = output / 'compile-only-stubs.jar'
    with zipfile.ZipFile(stubs_jar, 'w') as archive:
        for p in sorted(classes.rglob('*.class')):
            relative = p.relative_to(classes).as_posix()
            if not relative.startswith(('raven/fixture/', 'com/android/server/wm/')):
                archive.write(p, relative)
    dex = output / 'dex'
    dex.mkdir()
    bridge_class = classes / 'com/android/server/wm/RavenUdfpsPointerBridge.class'
    run('d8', [str(java), '-cp', str(ROOT / 'tools/r8.jar'), 'com.android.tools.r8.D8', '--min-api', '28',
               '--lib', str(stubs_jar), '--output', str(dex), str(bridge_class)])
    data = (dex / 'classes.dex').read_bytes()
    if data[:8] != b'dex\n039\0':
        raise ValueError('Bridge DEX must be 039')
    report = {'source': str(source), 'source_sha256': sha(source), 'output_dex': str(dex / 'classes.dex'),
              'output_dex_sha256': sha(dex / 'classes.dex'), 'jvm_contract_checks': 69,
              'fixture_source_sha256': sha(fixture), 'provider_source_sha256': sha(provider),
              'client_source_sha256': sha(client), 'compile_stubs_packaged_in_output_dex': False,
              'public_framework_api_audit': public_api,
              'scope': 'Isolated helper; not yet registered in WMS or merged into services.jar',
              'limitations': ['Compile stubs; public and selected private target prototypes audited',
                              'JVM fixture verifies coordinates/request/pointer behavior, not Android or hardware',
                              'Optical illumination, AOD, touch orientation and real authentication untested'],
              'installed_in_image': False, 'hardware_tested': False}
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'output': str(dex / 'classes.dex'), 'contract_checks': 69, 'hardware_tested': False}))


if __name__ == '__main__':
    main()
