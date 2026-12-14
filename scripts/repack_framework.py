#!/usr/bin/env python3
"""Use the upstream EROFS repacker with pinned local tool paths."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pixel-oneui9-port-kit/scripts'))
import repack_erofs

repack_erofs.MKFS = ROOT / 'tools/pinned/mkfs.erofs'
repack_erofs.FUSE = ROOT / 'tools/host/usr/bin/erofsfuse'
repack_erofs.UNION = ROOT / 'tools/host/usr/bin/unionfs-fuse'

if __name__ == '__main__':
    raise SystemExit(repack_erofs.main())
