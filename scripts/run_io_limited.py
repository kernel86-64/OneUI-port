#!/usr/bin/env python3
"""Run build descendants with verified cgroup I/O caps; no disk/global tuning."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', default='/dev/sda')
    parser.add_argument('--read-mbps', type=int, default=320)
    parser.add_argument('--write-mbps', type=int, default=120)
    parser.add_argument('--name', default='build')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command or min(args.read_mbps, args.write_mbps) < 1:
        parser.error('Provide a command and positive bandwidth limits')
    if args.read_mbps > 350 or args.write_mbps > 120:
        parser.error('Exceeds current project policy (aggregate read 320 MB/s, write 120 MB/s)')
    if not re.fullmatch('[a-z0-9-]+', args.name):
        parser.error('Task name must contain lowercase letters, digits and hyphens')
    read_bytes, write_bytes = args.read_mbps * 1000000, args.write_mbps * 1000000
    unit = 'raven-io-' + args.name + '-' + uuid.uuid4().hex[:8]
    # A shared parent caps the aggregate of simultaneous small jobs as well as
    # each individual build. Only our transient units join this slice.
    setup = subprocess.run(['systemd-run', '--user', '--wait', '--pipe', '--collect',
                            '--unit=' + unit + '-slice', '--slice=ravenbuild.slice', '/usr/bin/true'],
                           capture_output=True)
    if setup.returncode:
        sys.stderr.buffer.write(setup.stderr)
        return setup.returncode
    subprocess.run(['systemctl', '--user', 'set-property', '--runtime', 'ravenbuild.slice',
                    f'IOReadBandwidthMax={args.device} 320000000',
                    f'IOWriteBandwidthMax={args.device} 120000000', 'IOAccounting=yes'], check=True)
    launch = ['systemd-run', '--user', '--wait', '--pipe', '--collect', '--unit=' + unit,
              '--slice=ravenbuild.slice',
              '--working-directory=' + str(ROOT),
              '-p', f'IOReadBandwidthMax={args.device} {read_bytes}',
              '-p', f'IOWriteBandwidthMax={args.device} {write_bytes}',
              '-p', 'IOAccounting=yes', '-p', 'Nice=10', '-p', 'IOSchedulingClass=idle']
    for name in ['PATH', 'JAVA_HOME', 'ANDROID_NDK_ROOT', 'APKTOOL_JAR', 'DEX_TOOL_CLASSES', 'TMPDIR']:
        if name in os.environ:
            launch.append('--setenv=' + name + '=' + os.environ[name])
    launch += [sys.executable, str(ROOT / 'scripts/io_guard_exec.py'), '--device', args.device,
               '--read-bytes', str(read_bytes), '--write-bytes', str(write_bytes), '--'] + command
    return subprocess.run(launch).returncode


if __name__ == '__main__':
    raise SystemExit(main())
