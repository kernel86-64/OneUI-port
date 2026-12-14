#!/usr/bin/env python3
"""Run the upstream guarded incremental formatter with project-local tools."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pixel-oneui9-port-kit/scripts'))
import repack_erofs
import incremental_erofs

repack_erofs.MKFS = ROOT / 'tools/pinned/mkfs.erofs'
repack_erofs.FUSE = ROOT / 'tools/host/usr/bin/erofsfuse'
repack_erofs.UNION = ROOT / 'tools/host/usr/bin/unionfs-fuse'
incremental_erofs.FSCK = ROOT / 'tools/host/usr/bin/fsck.erofs'
incremental_erofs.DUMP = ROOT / 'tools/host/usr/bin/dump.erofs'

if __name__ == '__main__':
    if '--reflink' in sys.argv:
        sys.argv.remove('--reflink')
        from reflink_copy import install
        install(incremental_erofs)
    raise SystemExit(incremental_erofs.main())
