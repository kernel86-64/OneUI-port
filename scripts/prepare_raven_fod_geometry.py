#!/usr/bin/env python3
"""Translate measured raven HAL sensor bounds into Samsung's helper parameters."""
import difflib
import hashlib
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    source = ROOT / 'work/s947b-services-container-audit/classes.dex-0/com/android/server/biometrics/sensors/fingerprint/SemUdfpsHelper.smali'
    expected = '20927d11da9d0ec3525339a03d2b19ad0e6fa99695e2f9ef2a9be25f52ecbf74'
    if sha(source) != expected:
        raise ValueError('SemUdfpsHelper changed; re-audit required')
    profile = json.loads((ROOT / 'config/raven.json').read_text())
    props_file = ROOT / 'reports/raven-inventory-20261212/fingerprint-sensor-props.json'
    sensor = json.loads(props_file.read_text())['sensors'][0]
    location = sensor['locations'][0]
    width, height = profile['display']['native_pixels']
    if (profile['device'], width, height, sensor['sensor_type'], location['display_id'],
            location['x'], location['y'], location['radius']) != ('raven', 1440, 3120, 3, 0, 720, 2361, 142):
        raise ValueError('Raven sensor/display evidence changed')
    display_file = ROOT / 'reports/raven-inventory-20261212/display.txt'
    match = re.search(r'deviceWidth=1440, deviceHeight=3120', display_file.read_text())
    dpi_match = re.search(r'xDpi=([\d.]+)', display_file.read_text())
    if not match or not dpi_match:
        raise ValueError('Native display DPI evidence absent')
    # DisplayMetrics and the helper store DPI as float32. Use the same value,
    # rather than silently using logical densityDpi or the panel's vertical DPI.
    xdpi = struct.unpack('<f', struct.pack('<f', float(dpi_match.group(1))))[0]
    x, y, radius = location['x'], location['y'], location['radius']
    mm_per_pixel = 25.4 / xdpi
    diameter = 2 * radius * mm_per_pixel
    values = {
        'mSemSensorAreaWidth': ('9', diameter),
        'mSemSensorAreaHeight': ('4', diameter),
        'mSemSensorMarginBottom': ('13.77', (height - y - radius) * mm_per_pixel),
        'mSemSensorMarginLeft': ('0', (x - width / 2) * mm_per_pixel),
        'mSemSensorImageSize': ('13.00', diameter),
        'mSemSensorActiveArea': ('14.80', diameter),
    }
    text = source.read_text()
    for field, (old, value) in values.items():
        replacement = format(value, '.12f').rstrip('0').rstrip('.')
        if replacement == '':
            replacement = '0'
        old_block = f'    const-string v0, "{old}"\n\n    iput-object v0, p0, Lcom/android/server/biometrics/sensors/fingerprint/SemUdfpsHelper;->{field}:Ljava/lang/String;'
        if text.count(old_block) != 1:
            raise ValueError('Constructor anchor changed: ' + field)
        text = text.replace(old_block, old_block.replace('"' + old + '"', '"' + replacement + '"'))
    old_size = '    const/high16 v1, 0x41680000    # 14.5f'
    new_size = '''    iget-object v1, p0, Lcom/android/server/biometrics/sensors/fingerprint/SemUdfpsHelper;->mSemSensorActiveArea:Ljava/lang/String;

    invoke-static {v1}, Ljava/lang/Float;->parseFloat(Ljava/lang/String;)F

    move-result v1'''
    if text.count(old_size) != 1:
        raise ValueError('Fixed FOD hitbox anchor changed')
    text = text.replace(old_size, new_size)
    # Independently compare the helper's audited placement equation to the HAL:
    # centerY = nativeHeight - marginBottomPx - areaHeightPx/2.
    reconstructed = {
        'x': width / 2 + values['mSemSensorMarginLeft'][1] / mm_per_pixel,
        'y': height - values['mSemSensorMarginBottom'][1] / mm_per_pixel
             - values['mSemSensorAreaHeight'][1] / mm_per_pixel / 2,
        'radius': values['mSemSensorActiveArea'][1] / mm_per_pixel / 2,
    }
    if any(abs(reconstructed[key] - value) > 0.00001
           for key, value in [('x', x), ('y', y), ('radius', radius)]):
        raise ValueError('Derived placement does not match HAL geometry')
    output = ROOT / 'out/patches/raven-fod-geometry-v1'
    output.mkdir(parents=True, exist_ok=False)
    patched = output / source.name
    patched.write_text(text)
    (output / (source.name + '.diff')).write_text(''.join(difflib.unified_diff(
        source.read_text().splitlines(True), text.splitlines(True), fromfile='original/SemUdfpsHelper.smali',
        tofile='raven/SemUdfpsHelper.smali')))
    record = {'descriptor': 'Lcom/android/server/biometrics/sensors/fingerprint/SemUdfpsHelper;',
              'source': str(source), 'source_sha256': expected,
              'patched': str(patched), 'patched_sha256': sha(patched),
              'changed_methods': ['<init>(Lcom/android/server/biometrics/sensors/SemBioSysFsProvider;Ljava/util/function/Supplier;)V',
                                  'getFodSensorAreaRect(Landroid/content/Context;ILandroid/graphics/Point;)Landroid/graphics/Rect;'],
              'added_fields': []}
    report = {'classes': [record], 'native_resolution': [width, height],
              'hal_geometry': location, 'native_xdpi_float32': xdpi,
              'logical_circle_parameters_mm': {k: v for k, (_, v) in values.items()},
              'reconstructed_native_geometry': reconstructed,
              'source_evidence_sha256': {str(p.relative_to(ROOT)): sha(p) for p in [props_file, display_file]},
              'limitations': ['HAL UI circle mapped into Samsung parameters; not a physical sensor-aperture measurement',
                              'HAL and display values read from installed raven; stock-HAL corroboration remains pending',
                              'Real UI placement, HBM, rotation and alternate-resolution behavior not hardware-tested',
                              'Original calculated rectangle uses inclusive right/bottom endpoints and integer truncation'],
              'installed_in_image': False, 'hardware_tested': False}
    (output / 'plan.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'output': str(patched), 'reconstructed': reconstructed}))


if __name__ == '__main__':
    main()
