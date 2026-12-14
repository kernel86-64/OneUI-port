#!/usr/bin/env python3
"""Fetch checkvintf/secilc and their host libraries from a public AOSP CI otatools ZIP."""
import argparse
from collections import OrderedDict
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request
import zipfile


class Remote(io.RawIOBase):
    def __init__(self, url):
        super().__init__()
        self.url, self.pos, self.cache = url, 0, OrderedDict()
        with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=30) as r:
            self.size = int(r.headers['Content-Length'])
        if not 22 <= self.size <= 8 * 1024**3:
            raise ValueError('Unexpected artifact size')

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        if not 0 <= pos <= self.size:
            raise ValueError('Invalid remote ZIP seek')
        self.pos = pos
        return pos

    def read(self, n=-1):
        end = self.size if n < 0 else min(self.size, self.pos + n)
        data, chunk = [], 1024 * 1024
        while self.pos < end:
            base = self.pos // chunk * chunk
            if base not in self.cache:
                stop = min(base + chunk, self.size)
                req = urllib.request.Request(self.url, headers={'Range': f'bytes={base}-{stop-1}'})
                with urllib.request.urlopen(req, timeout=30) as response:
                    if response.status != 206 or response.headers.get('Content-Range') != f'bytes {base}-{stop-1}/{self.size}':
                        raise ValueError('Remote artifact ignored range request')
                    content = response.read()
                if len(content) != stop - base:
                    raise ValueError('Truncated artifact range')
                self.cache[base] = content
                if len(self.cache) > 16:
                    self.cache.popitem(last=False)
            content = self.cache[base]
            size = min(end - self.pos, len(content) - (self.pos - base))
            data.append(content[self.pos-base:self.pos-base+size])
            self.pos += size
        return b''.join(data)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--metadata', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    meta = json.loads(args.metadata.read_text())
    if meta.get('forceLogin') or not meta['artifactUrl'].startswith('https://storage.googleapis.com/'):
        raise ValueError('Expected public Google AOSP artifact')
    args.output.mkdir(parents=True, exist_ok=False)
    report = {'build_id': meta['buildId'], 'branch': meta['branch'], 'target': meta['target'],
              'source': 'Public AOSP CI otatools.zip; selected ZIP entry CRC checks, not whole-archive verification', 'files': {}}
    with Remote(meta['artifactUrl']) as remote, zipfile.ZipFile(remote) as archive:
        names = set(archive.namelist())
        pending = ['bin/checkvintf', 'bin/secilc']
        done = set()
        while pending:
            name = pending.pop(0)
            if name in done:
                continue
            done.add(name)
            if name not in names:
                raise ValueError('AOSP artifact missing ' + name)
            info = archive.getinfo(name)
            if info.file_size > 64 * 1024**2:
                raise ValueError('Oversized host tool entry')
            content = archive.read(name)
            target = args.output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if not content.startswith(b'\x7fELF'):
                # Materialize a safe archive-relative symlink target as an independent file.
                link = content.decode().strip()
                if '/' in link or not link or link.startswith('.'):
                    raise ValueError('Unexpected non-ELF entry ' + name)
                linked = str(Path(name).parent / link)
                content = archive.read(linked)
            if not content.startswith(b'\x7fELF'):
                raise ValueError('Host tool is not ELF')
            target.write_bytes(content)
            target.chmod(0o755)
            report['files'][name] = {'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()}
            dynamic = subprocess.check_output(['readelf', '-d', str(target)], text=True)
            for needed in re.findall(r'\(NEEDED\).*?\[([^]]+)\]', dynamic):
                candidate = 'lib64/' + needed
                if candidate in names and candidate not in done:
                    pending.append(candidate)
            print('Fetched ' + name, flush=True)
    env = os.environ.copy()
    env['LD_LIBRARY_PATH'] = str((args.output / 'lib64').resolve())
    proc = subprocess.run([str((args.output / 'bin/checkvintf').resolve()), '--help'],
                          env=env, capture_output=True, timeout=30)
    report['checkvintf_help_returncode'] = proc.returncode
    (args.output / 'checkvintf-help.txt').write_bytes(proc.stdout + proc.stderr)
    (args.output / 'provenance.json').write_text(json.dumps(report, indent=2) + '\n')
    print('AOSP host tools downloaded', flush=True)


if __name__ == '__main__':
    main()
