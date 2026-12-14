"""Load upstream native ext4 checks with explicit project-local dependency paths."""
import hashlib
from pathlib import Path
import types

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'pixel-oneui9-port-kit'
READER = ROOT / 'tools/mysticgsi/tools/fs/ext4/filesystem.py'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_vendor_helpers():
    path = KIT / 'scripts/patch_vendor_image.py'
    original = path.read_text()
    anchor = "ROOT / 'external/mysticgsi/tools/fs/ext4/filesystem.py'"
    if original.count(anchor) != 1:
        raise ValueError('Upstream ext4 reader path changed; re-audit required')
    adapted = original.replace(anchor, 'Path(' + repr(str(READER)) + ')')
    module = types.ModuleType('raven_vendor_helpers')
    module.__file__ = str(path)
    exec(compile(adapted, str(path), 'exec'), module.__dict__)
    module.AVBTOOL = Path('/usr/bin/avbtool')
    module.raven_tool_adapter = {
        'upstream_script': str(path), 'upstream_sha256': sha(path),
        'adapted_source_sha256': hashlib.sha256(adapted.encode()).hexdigest(),
        'ext4_reader': str(READER), 'ext4_reader_sha256': sha(READER),
        'avbtool': str(module.AVBTOOL), 'avbtool_sha256': sha(module.AVBTOOL),
        'changes': ['Only ext4 reader/avbtool paths; upstream validation checks retained'],
    }
    return module


def load_reserve_helpers(vendor):
    path = KIT / 'scripts/reserve_vendor_space.py'
    original = path.read_text()
    anchor = 'VENDOR = load_vendor_tools()'
    if original.count(anchor) != 1:
        raise ValueError('Upstream vendor helper initialization changed')
    adapted = original.replace(anchor, 'VENDOR = RAVEN_VENDOR_HELPERS')
    module = types.ModuleType('raven_reserve_helpers')
    module.__file__ = str(path)
    module.RAVEN_VENDOR_HELPERS = vendor
    exec(compile(adapted, str(path), 'exec'), module.__dict__)
    return module
