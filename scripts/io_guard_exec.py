#!/usr/bin/env python3
"""Refuse to start a build unless its own kernel cgroup has the requested limits."""
import argparse
import json
import os
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True)
    parser.add_argument('--read-bytes', required=True, type=int)
    parser.add_argument('--write-bytes', required=True, type=int)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('A command is required')
    device = os.stat(args.device).st_rdev
    major_minor = str(os.major(device)) + ':' + str(os.minor(device))
    cgroup = next(line.split(':', 2)[2] for line in Path('/proc/self/cgroup').read_text().splitlines()
                  if line.startswith('0::'))
    limits = (Path('/sys/fs/cgroup') / cgroup.lstrip('/') / 'io.max').read_text()
    fields = None
    for line in limits.splitlines():
        tokens = line.split()
        if tokens and tokens[0] == major_minor:
            fields = dict(token.split('=', 1) for token in tokens[1:])
    if fields is None or fields.get('rbps') != str(args.read_bytes) or fields.get('wbps') != str(args.write_bytes):
        raise RuntimeError('Kernel I/O limits missing or different; refusing unlimited execution')
    group = Path('/sys/fs/cgroup') / cgroup.lstrip('/')
    parent = group.parent
    if parent.name != 'ravenbuild.slice':
        raise RuntimeError('Build is not inside the aggregate-limited project slice')
    aggregate = (parent / 'io.max').read_text()
    aggregate_fields = next((dict(token.split('=', 1) for token in line.split()[1:])
                            for line in aggregate.splitlines() if line.split()[0] == major_minor), {})
    if aggregate_fields.get('rbps') != '320000000' or aggregate_fields.get('wbps') != '120000000':
        raise RuntimeError('Aggregate project I/O limits missing; refusing unlimited execution')
    print('RAVEN_IO_GUARD=' + json.dumps({'device': args.device, 'cgroup': cgroup,
          'read_bytes_per_second': args.read_bytes, 'write_bytes_per_second': args.write_bytes,
          'aggregate_read_bytes_per_second': 320000000, 'aggregate_write_bytes_per_second': 120000000}), flush=True)
    os.execvpe(command[0], command, os.environ)


if __name__ == '__main__':
    main()
