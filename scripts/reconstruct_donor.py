#!/usr/bin/env python3
"""Reconstruct selected delta-OTA images with exact source and target hash checks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pixel-oneui9-port-kit/scripts'))
from inspect_base import protobuf_fields


def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def verify(path, info):
    expected_size = info[1][0]
    expected_hash = info[2][0].hex()
    if path.stat().st_size != expected_size:
        raise ValueError(f'Wrong image size: {path}')
    digest = sha256(path)
    if digest != expected_hash:
        raise ValueError(f'Wrong image SHA256: {path}: {digest} != {expected_hash}')
    return {'bytes': expected_size, 'sha256': digest}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ota', type=Path, required=True)
    p.add_argument('--ota-sha256', required=True)
    p.add_argument('--base', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--tool', type=Path, default=ROOT / 'tools/payload_dumper')
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit('Refusing to overwrite output directory')
    names = ['system', 'system_ext', 'product', 'vendor']
    if sha256(args.ota) != args.ota_sha256:
        raise SystemExit('OTA checksum mismatch')
    with zipfile.ZipFile(args.ota) as z:
        with z.open('payload.bin') as f:
            header = f.read(24)
            if header[:4] != b'CrAU' or struct.unpack('>Q', header[4:12])[0] != 2:
                raise ValueError('Expected v2 OTA payload')
            size = struct.unpack('>Q', header[12:20])[0]
            if size > 64 * 1024 * 1024:
                raise ValueError('Oversized payload manifest')
            raw = f.read(size)
            if len(raw) != size:
                raise ValueError('Truncated payload manifest')
            fields = protobuf_fields(raw)
        metadata = z.read('META-INF/com/android/metadata').decode()
    partitions = {pf[1][0].decode(): pf for pf in
                  (protobuf_fields(raw) for raw in fields[13])}
    required = sum(protobuf_fields(partitions[n][7][0])[1][0] for n in names)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(args.output.parent).free < required + 2 * 1024**3:
        raise ValueError('Insufficient disk space for reconstructed images')
    report = {'ota': str(args.ota.resolve()), 'ota_sha256': args.ota_sha256,
              'ota_metadata': metadata, 'source': {}, 'target': {},
              'extractor_sha256': sha256(args.tool)}
    for name in names:
        print('Checking source ' + name, flush=True)
        report['source'][name] = verify(args.base / (name + '.img'),
                                        protobuf_fields(partitions[name][6][0]))
    with tempfile.TemporaryDirectory(prefix='.reconstruct-', dir=args.output.parent) as tmp:
        stage = Path(tmp) / 'images'
        cmd = [str(args.tool.resolve()), str(args.ota.resolve()),
               '--source-dir', str(args.base.resolve()), '--out', str(stage),
               '--images', ','.join(names), '--threads', '2']
        report['command'] = cmd
        subprocess.run(cmd, check=True)
        for name in names:
            print('Checking target ' + name, flush=True)
            report['target'][name] = verify(stage / (name + '.img'),
                                            protobuf_fields(partitions[name][7][0]))
        # Publish only verified images; mkdir refuses a concurrently created destination.
        args.output.mkdir()
        for name in names:
            os.rename(stage / (name + '.img'), args.output / (name + '.img'))
        (args.output / 'reconstruction.json').write_text(json.dumps(report, indent=2) + '\n')
    print('All reconstructed image hashes match the OTA manifest', flush=True)


if __name__ == '__main__':
    main()
