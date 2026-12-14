"""Independent CoW image copies on XFS, retaining the original source hash pass."""
import errno
import fcntl
import hashlib
import inspect
from pathlib import Path

FICLONE = 0x40049409  # Linux fs.h: _IOW(0x94, 9, int)
UPSTREAM_SHA256 = 'dd156bd312b2e61ea9b0c0fa372fd37632c1bf931028c5a4a1ef3da7f0d0958f'


def clone_or_copy(source, destination, digest):
    try:
        fcntl.ioctl(destination.fileno(), FICLONE, source.fileno())
        cloned = True
    except OSError as error:
        if error.errno not in (errno.EOPNOTSUPP, errno.ENOTTY, errno.EXDEV, errno.EINVAL):
            raise
        cloned = False
    # Keep the upstream full source digest, even when no data copying is needed.
    while data := source.read(256 * 1024):
        if not cloned:
            destination.write(data)
        digest.update(data)
    return 'independent XFS CoW reflink' if cloned else 'independent streamed copy'


def install(module):
    path = Path(module.__file__)
    if hashlib.sha256(path.read_bytes()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError('Incremental formatter source changed; re-audit reflink adapter')
    source = inspect.getsource(module.incremental)
    old = '''            while data := source.read(1024 * 1024):
                destination.write(data)
                digest.update(data)
'''
    new = '''            result["copy_strategy"] = raven_clone_or_copy(source, destination, digest)
            result["copy_adapter"] = "project-local reflink adapter; full source hash and all upstream validation retained"
'''
    if source.count(old) != 1:
        raise ValueError('Source-copy loop changed; refusing adapter')
    adapted = source.replace(old, new)
    module.raven_clone_or_copy = clone_or_copy
    exec(compile(adapted, str(path) + ':raven-reflink-adapter', 'exec'), module.__dict__)
