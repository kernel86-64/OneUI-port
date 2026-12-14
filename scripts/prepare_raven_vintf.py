#!/usr/bin/env python3
"""Stage byte-identical raven framework matrices alongside Samsung metadata."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stock', type=Path, required=True)
    p.add_argument('--framework', type=Path, required=True)
    p.add_argument('--metadata-output', type=Path, required=True)
    p.add_argument('--overlay-output', type=Path, required=True)
    args = p.parse_args()
    if args.metadata_output.exists() or args.overlay_output.exists():
        raise SystemExit('Refusing to overwrite staged metadata or overlays')
    args.metadata_output.mkdir(parents=True)
    args.overlay_output.mkdir(parents=True)
    for part in ['system', 'system_ext', 'product']:
        shutil.copytree(args.framework / part, args.metadata_output / part)
    report = {'scope': 'Only stock raven framework matrices added; vendor unchanged', 'additions': []}
    for part in ['system_ext', 'product']:
        additions = {}
        for source in sorted((args.stock / part / 'etc/vintf').iterdir()):
            if not source.is_file():
                continue
            root = ET.parse(source).getroot()
            if root.tag != 'compatibility-matrix' or root.get('type') != 'framework':
                continue
            relative = Path('etc/vintf') / ('raven_' + source.name)
            stage = args.metadata_output / part / relative
            overlay = args.overlay_output / part / relative
            if stage.exists() or overlay.exists():
                raise ValueError('Matrix destination already exists')
            overlay.parent.mkdir(parents=True, exist_ok=True)
            content = source.read_bytes()
            stage.write_bytes(content)
            overlay.write_bytes(content)
            digest = hashlib.sha256(content).hexdigest()
            if hashlib.sha256(stage.read_bytes()).hexdigest() != digest:
                raise ValueError('Staged matrix differs from stock')
            additions[str(relative)] = {'uid': 0, 'gid': 0, 'mode': '0644',
                                        'selinux': 'u:object_r:system_file:s0'}
            report['additions'].append({'partition': part, 'path': str(relative),
                                       'stock_source': str(source), 'sha256': digest})
        (args.overlay_output / ('new-files-' + part + '.json')).write_text(
            json.dumps(additions, indent=2) + '\n')
    if not report['additions']:
        raise ValueError('No stock framework matrices found')
    (args.overlay_output / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
