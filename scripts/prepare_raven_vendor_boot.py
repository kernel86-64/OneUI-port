#!/usr/bin/env python3
"""Prepare stock raven first-stage EROFS mounts, preserving separate system_ext."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = '8d7b2587b3c3aa51001a636808bec66183a3f9cf902894c030e4e4be6a1d5f49'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def entries(data):
    result = []
    position = 0
    while position + 110 <= len(data):
        header = data[position:position + 110]
        if header[:6] not in (b'070701', b'070702'):
            raise ValueError('Invalid cpio header')
        fields = [int(header[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        size, namesize = fields[6], fields[11]
        endname = position + 110 + namesize
        start = (endname + 3) & ~3
        end = start + size
        if namesize < 1 or end > len(data) or data[endname - 1] != 0:
            raise ValueError('Invalid cpio bounds')
        name = data[position + 110:endname - 1].decode()
        result.append((name, fields, data[start:end]))
        if name == 'TRAILER!!!':
            return result
        position = (end + 3) & ~3
    raise ValueError('Missing cpio trailer')


def main():
    source = ROOT / 'inputs/google/raven-CP3A.261005.002.A1/vendor_boot.img'
    output = ROOT / 'out/boot/raven-vendor_boot-erofs.img'
    reports = ROOT / 'reports/raven-vendor_boot-erofs'
    if output.exists() or reports.exists():
        raise ValueError('Refusing to overwrite previous output/report')
    original = source.read_bytes()
    if sha(original) != EXPECTED:
        raise ValueError('Stock raven vendor_boot hash mismatch')
    script = ROOT / 'pixel-oneui9-port-kit/scripts/patch_vendor_boot.py'
    spec = importlib.util.spec_from_file_location('upstream_vendor_boot', script)
    kit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kit)
    candidate, changes = kit.rebuild(original, embedded_system_ext=False)
    before, after = kit.split_image(original), kit.split_image(candidate)
    if before[1] != after[1] or before[3] != after[3] or before[5:] != after[5:]:
        raise ValueError('DTB, bootconfig or geometry changed')
    old_header, new_header = bytearray(before[0]), bytearray(after[0])
    old_header[24:28] = new_header[24:28]
    if old_header != new_header:
        raise ValueError('Unexpected boot header edit')
    count = before[6]
    entry_size = before[7]
    files_checked = 0
    fstabs = []
    for i in range(count):
        position = i * entry_size
        a = before[4][position:position + entry_size]
        b = after[4][position:position + entry_size]
        if a[8:] != b[8:]:
            raise ValueError('Ramdisk fragment metadata changed')
        old_size, old_offset, kind = struct.unpack_from('<III', a)
        new_size, new_offset = struct.unpack_from('<II', b)
        old = before[2][old_offset:old_offset + old_size]
        new = after[2][new_offset:new_offset + new_size]
        if kind != 1:
            if old != new:
                raise ValueError('Non-platform fragment changed')
            continue
        def unpack(fragment):
            return subprocess.run(['lz4', '-dc'], input=fragment, capture_output=True, check=True).stdout
        old_entries, new_entries = entries(unpack(old)), entries(unpack(new))
        if len(old_entries) != len(new_entries):
            raise ValueError('Cpio entry set changed')
        for (old_name, old_fields, old_data), (new_name, new_fields, new_data) in zip(old_entries, new_entries):
            if old_name != new_name or [v for j, v in enumerate(old_fields) if j not in (6, 12)] != [v for j, v in enumerate(new_fields) if j not in (6, 12)]:
                raise ValueError('Cpio names/native metadata changed')
            expected, edits = kit.patch_fstab(old_data) if old_name.endswith(('fstab.gs101', 'fstab.gs101-fips')) else (old_data, 0)
            if new_data != expected:
                raise ValueError('Unexpected ramdisk content edit: ' + old_name)
            if edits:
                if edits != 3 or 'system_ext /system_ext erofs' not in ' '.join(new_data.decode().split()):
                    raise ValueError('Separate system_ext mount was not preserved')
                fstabs.append({'path': old_name, 'before': old_data.decode(), 'after': new_data.decode()})
            files_checked += 1
    if not fstabs:
        raise ValueError('No framework fstab adapted')
    reports.mkdir(parents=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='raven-vendorboot-') as tmp:
        image = Path(tmp) / 'vendor_boot.img'
        image.write_bytes(candidate)
        command = ['avbtool', 'add_hash_footer', '--image', str(image), '--partition_size', str(len(original)),
                   '--partition_name', 'vendor_boot', '--algorithm', 'NONE']
        subprocess.run(command, check=True)
        verify = subprocess.run(['avbtool', 'verify_image', '--image', str(image)], capture_output=True, check=True)
        (reports / 'avb-verify.log').write_bytes(verify.stdout + verify.stderr)
        final = image.read_bytes()
        if kit.split_image(final) != after or len(final) != len(original):
            raise ValueError('Footer operation altered boot sections/partition size')
        image.rename(output)
    if sha(source.read_bytes()) != EXPECTED:
        raise ValueError('Source changed during build')
    report = {'device': 'raven', 'source': str(source), 'source_sha256': EXPECTED,
              'output': str(output), 'output_sha256': sha(final), 'size_bytes': len(final),
              'upstream_script_sha256': sha(script.read_bytes()), 'changes': changes,
              'platform_cpio_entries_checked': files_checked, 'fstabs': fstabs,
              'dtb_bootconfig_nonplatform_fragments_preserved': True,
              'cpio_metadata_and_unmodified_file_contents_preserved': True,
              'system_ext_mount_preserved': True, 'flash_ready': False, 'boot_tested': False,
              'avb': 'Fresh unsigned NONE hash footer; stock vbmeta descriptor no longer matches',
              'scope': 'Host-only first-stage mount preparation; no device writes or debug settings changes'}
    (reports / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({key: report[key] for key in ['output', 'output_sha256', 'platform_cpio_entries_checked', 'flash_ready']}))


if __name__ == '__main__':
    main()
