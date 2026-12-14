#!/usr/bin/env python3
"""Stage narrowly measured raven floating features; no image/device writes."""
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def main():
    source = ROOT / 'work/donor-framework-inputs/system/system/etc/floating_feature.xml'
    data = source.read_bytes()
    expected = '602b9492990c62e8c63a60ad45bfa57c2d94cf1d017cce24725829ea15176f3f'
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Donor floating features changed; re-audit required')
    profile = json.loads((ROOT / 'config/raven.json').read_text())
    if profile['device'] != 'raven' or profile['display']['udfps_geometry']['sensor_type'] != 'under_display_optical':
        raise ValueError('Wrong hardware profile')
    modes = sorted(set(profile['display']['reported_physical_mode_hz']))
    if modes != [60, 120]:
        raise ValueError('Display mode evidence changed')
    edits = {
        'SEC_FLOATING_FEATURE_BIOAUTH_CONFIG_FINGERPRINT_FEATURES': ('ultrasonic_display_phone', 'optical_display_phone'),
        'SEC_FLOATING_FEATURE_LCD_CONFIG_AOD_FULLSCREEN': ('1', '0'),
        'SEC_FLOATING_FEATURE_LCD_CONFIG_HFR_SUPPORTED_REFRESH_RATE': ('1,60,120', '60,120'),
    }
    text = data.decode()
    for key, (old, new) in edits.items():
        pattern = '<' + re.escape(key) + '>' + re.escape(old) + '</' + re.escape(key) + '>'
        text, count = re.subn(pattern, '<' + key + '>' + new + '</' + key + '>', text)
        if count != 1:
            raise ValueError('Feature anchor changed: ' + key)
    before, after = ET.fromstring(data), ET.fromstring(text)
    if [node.tag for node in before] != [node.tag for node in after]:
        raise ValueError('XML structure changed')
    for a, b in zip(before, after):
        if a.tag not in edits and ET.tostring(a) != ET.tostring(b):
            raise ValueError('Unrequested feature changed')
    output = ROOT / 'overlays/raven/framework-features-v1/system/system/etc/floating_feature.xml'
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as stream:
        stream.write(text)
    report = {'source_sha256': expected, 'output': str(output),
              'output_sha256': hashlib.sha256(output.read_bytes()).hexdigest(),
              'edits': {k: {'from': a, 'to': b} for k, (a, b) in edits.items()},
              'physical_modes_evidence': 'reports/raven-inventory-20261212/display.txt',
              'fingerprint_type_evidence': 'config/raven.json: display.udfps_geometry',
              'installed_in_image': False, 'runtime_tested': False,
              'limitations': ['AOD policy is a conservative kit bring-up setting, not panel calibration',
                              'Refresh list describes interactive hardware modes, not AOD/idle timings',
                              'FOD geometry, local-HBM control and pointer bridge still require adaptation']}
    (ROOT / 'reports/raven-floating-features.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
