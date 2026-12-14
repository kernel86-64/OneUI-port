#!/usr/bin/env python3
"""Build a guarded, isolated raven services.jar prerequisite, not a complete port."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
DONOR_HASH = '01d9cc704236ffd8b9b9389f9e136e0f9d705be317ffa34a6ecc9f94caa7e50a'
UPSTREAM_HASH = 'd14f77ff07095402ae6a96341d526640a6015988cdb010c97c376a54b300797a'
CLASSES = [
    ('p_proc_rec', 'ProcessRecordInternal.smali', 'e0cc37fb177b1a8d0a708ec0ebb2221cf85700d2b6200cebbbbf73c28b5f75bf'),
    ('p_bio_feat', 'SemBiometricFeature.smali', '1e603a69733a156d337ca0291c7391b3a8df15dd0c0d1565cbe38f426de68d33'),
]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_dex(data):
    if data[:8] != b'dex\n039\0' or struct.unpack_from('<II', data, 32) != (len(data), 112):
        raise ValueError('Invalid standalone DEX 039 header')
    if data[12:32] != hashlib.sha1(data[32:]).digest():
        raise ValueError('DEX SHA1 signature mismatch')
    if struct.unpack_from('<I', data, 8)[0] != zlib.adler32(data[12:]) & 0xffffffff:
        raise ValueError('DEX Adler32 mismatch')


def build(output, extra_plans=()):
    donor = ROOT / 'work/donor-framework-inputs/system/system/framework/services.jar'
    upstream = ROOT / 'pixel-oneui9-port-kit/patches/android/build_services_patch.py'
    if sha(donor) != DONOR_HASH or sha(upstream) != UPSTREAM_HASH:
        raise ValueError('Donor/upstream changed; re-audit required')
    output.mkdir(parents=True, exist_ok=False)
    functions = [node for node in ast.parse(upstream.read_text()).body
                 if isinstance(node, ast.FunctionDef) and node.name in {row[0] for row in CLASSES}]
    namespace = {}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(upstream), 'exec'), namespace)
    # Do not execute the upstream module: its top level patches bluejay paths.
    sources = [ROOT / 'scripts/java' / (name + '.java')
               for name in ['DexAssemble', 'DexRoundTrip', 'DexPatchAudit']]
    records = []
    audit_rows = [
        ('Lcom/android/server/am/psc/ProcessRecordInternal;', 'setCurrentSchedulingGroup(I)V', '', ''),
        ('Lcom/android/server/biometrics/SemBiometricFeature;', '<clinit>()V', '', ''),
    ]
    extra_records = []
    new_classes = []
    for plan_path in extra_plans:
        plan = json.loads(plan_path.read_text())
        for entry in plan['classes']:
            original, patched = Path(entry['source']), Path(entry['patched'])
            if sha(original) != entry['source_sha256'] or sha(patched) != entry['patched_sha256']:
                raise ValueError('Extra class input changed: ' + entry['descriptor'])
            if any(row[0] == entry['descriptor'] for row in audit_rows):
                raise ValueError('Overlapping class patch; compose before building')
            if len(entry.get('added_fields', [])) > 1:
                raise ValueError('This audit supports at most one explicit added field per class')
            new_hash = entry['canonical_sha256'] if entry.get('new_class', False) else ''
            if new_hash:
                compiled = Path(entry['compiled_dex'])
                if sha(compiled) != entry['compiled_dex_sha256']:
                    raise ValueError('Compiled new helper changed')
                new_classes.append(entry['descriptor'])
            audit_rows.append((entry['descriptor'], '|'.join(entry['changed_methods']),
                               next(iter(entry.get('added_fields', [])), ''), new_hash))
            extra_records.append(entry)
    with tempfile.TemporaryDirectory(prefix='raven-services-core-', dir=output) as tmp:
        work = Path(tmp)
        smali, classes = work / 'smali', work / 'java'
        smali.mkdir()
        classes.mkdir()
        for function, filename, expected in CLASSES:
            matches = list((ROOT / 'work/s947b-services-container-audit').rglob(filename))
            if len(matches) != 1 or sha(matches[0]) != expected:
                raise ValueError('Class audit hash mismatch: ' + filename)
            source = matches[0].read_text()
            if function == 'p_bio_feat' and (source.count('    const/4 v2, 0x1') != 1
                                            or source.count('    const/4 v3, 0x0') != 1):
                raise ValueError('Boolean register audit changed')
            patched = namespace[function](source)
            if source == patched:
                raise ValueError('Patch made no change')
            target = smali / filename
            target.write_text(patched)
            records.append({'patch': function, 'source_sha256': expected,
                            'patched_smali_sha256': sha(target)})
        for entry in extra_records:
            target = smali / Path(entry['patched']).name
            if target.exists():
                raise ValueError('Colliding replacement filename')
            target.write_bytes(Path(entry['patched']).read_bytes())
            records.append(entry)
        audit_plan = work / 'audit-plan.tsv'
        audit_plan.write_text(''.join('\t'.join(row) + '\n' for row in audit_rows))
        java_home = ROOT / 'tools/jdk17/bin'
        dependencies = str(ROOT / 'tools/smali/*')
        subprocess.run([str(java_home / 'javac'), '-cp', dependencies, '-d', str(classes)]
                       + [str(p) for p in sources], check=True)
        command = [str(java_home / 'java'), '-Xmx4g', '-cp', str(classes) + os.pathsep + dependencies]
        def run(name, arguments):
            with (output / (name + '.log')).open('wb') as log:
                subprocess.run(command + arguments, stdout=log, stderr=subprocess.STDOUT, check=True)
        replacement = work / 'replacement.dex'
        run('assembly', ['DexAssemble', str(smali), str(replacement)])
        run('method-audit', ['DexPatchAudit', str(donor), str(replacement), str(audit_plan)])
        rebuilt = work / 'dex'
        round_trip = ['DexRoundTrip', str(donor), str(rebuilt), str(replacement)]
        if new_classes:
            additions = work / 'new-classes.txt'
            additions.write_text(''.join(name + '\n' for name in new_classes))
            round_trip.append(str(additions))
        run('container-verification', round_trip)
        verification = json.loads((rebuilt / 'verified.json').read_text())
        if not verification['passed'] or (verification['members'], verification['classes'],
                                          verification['replacement_classes']) != (3, 21106 + len(new_classes), len(audit_rows)):
            raise ValueError('Incomplete class verification')
        candidate = work / 'services.jar'
        with zipfile.ZipFile(donor) as original, zipfile.ZipFile(candidate, 'w') as archive:
            for entry in original.infolist():
                if not re.fullmatch(r'classes\d*\.dex', entry.filename):
                    archive.writestr(entry, original.read(entry.filename))
            for dex in sorted(rebuilt.glob('classes*.dex')):
                entry = zipfile.ZipInfo(dex.name, (2009, 1, 1, 0, 0, 0))
                entry.compress_type = zipfile.ZIP_STORED
                base = archive.fp.tell() + 30 + len(entry.filename.encode())
                padding = (-base) % 4096
                if padding:
                    padding = (padding - 4) % 4096
                    entry.extra = struct.pack('<HH', 0xD935, padding) + bytes(padding)
                archive.writestr(entry, dex.read_bytes())
        with zipfile.ZipFile(donor) as original, zipfile.ZipFile(candidate) as archive:
            if archive.testzip() is not None:
                raise ValueError('Final ZIP CRC failure')
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError('Duplicate ZIP entry')
            for entry in original.infolist():
                if not re.fullmatch(r'classes\d*\.dex', entry.filename):
                    if original.read(entry.filename) != archive.read(entry.filename):
                        raise ValueError('Non-DEX resource changed')
            for dex in rebuilt.glob('classes*.dex'):
                entry = archive.getinfo(dex.name)
                verify_dex(archive.read(dex.name))
                if archive.read(dex.name) != dex.read_bytes() or (entry.header_offset + 30
                        + len(entry.filename.encode()) + len(entry.extra)) % 4096:
                    raise ValueError('Final DEX bytes/alignment mismatch')
        if sha(donor) != DONOR_HASH:
            raise ValueError('Donor changed during build')
        report = {'source_sha256': DONOR_HASH, 'upstream_script_sha256': UPSTREAM_HASH,
                  'java_sources_sha256': {str(p.relative_to(ROOT)): sha(p) for p in sources},
                  'dependency_jars_sha256': {p.name: sha(p) for p in sorted((ROOT / 'tools/smali').glob('*.jar'))},
                  'output_sha256': sha(candidate), 'size_bytes': candidate.stat().st_size,
                  'patches': records, 'class_verification': verification,
                  'extra_plan_sha256': {str(p): sha(p) for p in extra_plans},
                  'changed_methods_audited': True, 'non_dex_resources_preserved': True,
                  'stored_dex_alignment': 4096, 'android_runtime_tested': False,
                  'dex_header_integrity_verified': True,
                  'installed_in_image': False, 'complete_fingerprint_integration': False,
                  'limitations': ['Requires optical floating feature, raven geometry and remaining fingerprint patches',
                                  'No ART/JNI or physical boot validation',
                                  'JAR native integrity xattrs must be reviewed before image replacement']}
        (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
        candidate.rename(output / 'services.jar')
    print(json.dumps({'output': str(output / 'services.jar'), 'sha256': report['output_sha256'],
                      'classes': verification['classes'], 'runtime_tested': False}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--extra-plan', type=Path, action='append', default=[])
    arguments = parser.parse_args()
    build(arguments.output.resolve(), [p.resolve() for p in arguments.extra_plan])
