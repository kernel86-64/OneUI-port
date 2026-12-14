#!/usr/bin/env python3
"""Extract raven factory images from a stored nested ZIP without a second ZIP copy."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pixel-oneui9-port-kit/scripts'))
from extract_donor import decoded_segments


class Slice(io.RawIOBase):
    def __init__(self, path, start, size):
        super().__init__()
        self.file = path.open('rb')
        self.start, self.size, self.pos = start, size, 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        if not 0 <= pos <= self.size:
            raise ValueError('Seek outside nested ZIP')
        self.pos = pos
        return pos

    def read(self, size=-1):
        size = self.size - self.pos if size < 0 else min(size, self.size - self.pos)
        self.file.seek(self.start + self.pos)
        data = self.file.read(size)
        self.pos += len(data)
        return data

    def close(self):
        self.file.close()
        super().close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, required=True)
    p.add_argument('--sha256', required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    if args.output.exists():
        raise SystemExit('Refusing to overwrite images')
    h = hashlib.sha256()
    with args.archive.open('rb') as f:
        for data in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(data)
    if h.hexdigest() != args.sha256:
        raise ValueError('Factory archive SHA256 mismatch')
    with zipfile.ZipFile(args.archive) as z:
        candidates = [i for i in z.infolist() if Path(i.filename).name.startswith('image-raven-')
                      and i.filename.endswith('.zip')]
        if len(candidates) != 1 or candidates[0].compress_type != zipfile.ZIP_STORED:
            raise ValueError('Expected one stored raven image ZIP')
        item = candidates[0]
    with args.archive.open('rb') as f:
        f.seek(item.header_offset)
        local = f.read(30)
    if local[:4] != b'PK\x03\x04':
        raise ValueError('Invalid nested ZIP local header')
    filename_size, extra_size = struct.unpack_from('<HH', local, 26)
    offset = item.header_offset + 30 + filename_size + extra_size
    if offset + item.file_size > args.archive.stat().st_size:
        raise ValueError('Nested ZIP exceeds archive bounds')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    names = ['boot', 'vendor_boot', 'dtbo', 'vbmeta', 'vbmeta_system', 'vbmeta_vendor',
             'vendor', 'vendor_dlkm', 'system', 'system_ext', 'product', 'super_empty']
    report = {'source_archive': str(args.archive.resolve()), 'archive_sha256': args.sha256,
              'nested_zip': item.filename, 'images': {}}
    with Slice(args.archive, offset, item.file_size) as view, zipfile.ZipFile(view) as z:
        info = z.read('android-info.txt')
        if b'raven' not in info:
            raise ValueError('Factory android-info does not identify raven')
        with tempfile.TemporaryDirectory(prefix='.factory-', dir=args.output.parent) as tmp:
            stage = Path(tmp) / 'images'
            stage.mkdir()
            (stage / 'android-info.txt').write_bytes(info)
            zero = bytes(1024 * 1024)
            for name in names:
                entry = name + '.img'
                if entry not in z.namelist():
                    if name in ['super_empty', 'vbmeta_system', 'vbmeta_vendor']:
                        continue
                    raise ValueError('Missing factory image ' + entry)
                print('Extracting ' + entry, flush=True)
                digest, end = hashlib.sha256(), 0
                with z.open(entry) as src, (stage / entry).open('xb') as dst:
                    for start, data, size in decoded_segments(src):
                        if start != end:
                            raise ValueError('Nonsequential decoded image')
                        if data is not None:
                            dst.seek(start)
                            dst.write(data)
                            digest.update(data)
                        else:
                            remaining = size
                            while remaining:
                                n = min(remaining, len(zero))
                                digest.update(zero[:n])
                                remaining -= n
                        end = start + size
                    dst.truncate(end)
                report['images'][name] = {'bytes': end, 'sha256': digest.hexdigest()}
            (stage / 'extraction.json').write_text(json.dumps(report, indent=2) + '\n')
            args.output.mkdir()
            for path in stage.iterdir():
                os.rename(path, args.output / path.name)
    print('Factory extraction complete', flush=True)


if __name__ == '__main__':
    main()
