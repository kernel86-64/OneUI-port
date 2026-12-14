#!/usr/bin/env python3
"""Inject audited raven HAL adapters and EROFS fstabs into a private stock copy."""
import hashlib
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile
from vendor_tools import ROOT, KIT, load_vendor_helpers, load_reserve_helpers


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def command(arguments):
    process = subprocess.run(list(map(str, arguments)), capture_output=True, timeout=180)
    if process.returncode:
        raise ValueError(process.stderr.decode(errors='replace') + process.stdout.decode(errors='replace'))
    return process.stdout.decode(errors='replace')


def ea_values(image, path, temporary):
    output = command(['debugfs', '-R', 'ea_list ' + path, image])
    names = re.findall(r'^\s+([A-Za-z0-9_.-]+) \(\d+\)', output, re.M)
    result = {}
    for index, name in enumerate(names):
        file = temporary / ('ea-' + str(index))
        command(['debugfs', '-R', f'ea_get -f {file} {path} {name}', image])
        if not file.is_file():
            raise ValueError('Xattr export failed: ' + path + ':' + name)
        result[name] = file.read_bytes()
        file.unlink()
    return result


def external_ea_hash(fs, inode):
    if not inode.file_acl:
        return None
    block = bytearray(fs._read_block(inode.file_acl))
    if struct.unpack_from('<I', block)[0] != 0xea020000:
        raise ValueError('Invalid native xattr block')
    # Sharing refcount and checksum can change when a new inode reuses the
    # same attribute values. Everything describing names/values stays pinned.
    block[4:8] = bytes(4)
    block[16:20] = bytes(4)
    return hashlib.sha256(block).hexdigest()


def snapshot(helper, image):
    result = helper.snapshot(image)
    with helper.FS(str(image)) as fs:
        for path, entry in result.items():
            entry['normalized_external_ea_sha256'] = external_ea_hash(fs, fs.stat(path))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot-profile', type=Path)
    args = parser.parse_args()
    helper = load_vendor_helpers()
    reserve = load_reserve_helpers(helper)
    source = ROOT / 'out/vendor/raven-stock-reserved.img'
    source_report = json.loads((ROOT / 'reports/raven-vendor-reserved.json').read_text())
    if not source_report['validated'] or sha(source) != source_report['output_sha256']:
        raise ValueError('Reserved stock vendor changed')
    version = 'boot-v1' if args.boot_profile else 'compat-v1'
    output = ROOT / ('out/vendor/raven-' + version + '.img')
    report_path = ROOT / ('reports/raven-vendor-' + version + '.json')
    if output.exists() or report_path.exists():
        raise ValueError('Refusing to overwrite vendor output/report')
    spec = importlib.util.spec_from_file_location('raven_vendor_writer', KIT / 'scripts/patch_vendor_hardware_debug.py')
    writer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(writer)
    writer.DEBUGFS = shutil.which('debugfs')
    before = snapshot(helper, source)
    replacements = {}
    config_references = {}
    profile = None
    if args.boot_profile:
        profile_path = args.boot_profile.resolve()
        profile = json.loads((profile_path / 'manifest.json').read_text())
        expected = {'/etc/init/android.hardware.usb.gadget-service.rc', '/etc/init/hw/init.gs101.usb.rc',
                    '/etc/init/android.hardware.cas@1.2-service.rc', '/etc/init/android.hardware.media.omx@1.0-service.rc',
                    '/etc/vintf/manifest.xml'}
        if profile.get('vendor_audio_and_overlays'):
            expected |= {'/etc/audio_effects_sec.xml', '/etc/audio_policy_configuration_sec.xml',
                         '/etc/audio_policy_volumes_sec.xml', '/etc/sysconfig/allowed-raven-overlays.xml'}
        if profile['device'] != 'raven' or {item['destination'] for item in profile['vendor_replacements']} != expected:
            raise ValueError('Unexpected boot profile replacement set')
        with helper.FS(str(source)) as fs:
            for item in profile['vendor_replacements']:
                path = (profile_path / item['path']).resolve()
                if not path.is_relative_to(profile_path) or sha(path) != item['sha256']:
                    raise ValueError('Boot profile content changed')
                if item.get('new_file'):
                    try:
                        fs.stat(item['destination'])
                    except FileNotFoundError:
                        pass
                    else:
                        raise ValueError('Expected absent configuration destination')
                    reference = item['metadata_reference']
                    if not reference.startswith('/etc/') or not fs.stat(reference).is_file:
                        raise ValueError('Invalid native XML metadata reference')
                    config_references[item['destination']] = reference
                elif hashlib.sha256(helper.file_bytes(fs, fs.stat(item['destination']))).hexdigest() != item['source_sha256']:
                    raise ValueError('Boot profile source precondition differs')
                replacements[item['destination']] = path
    for directory in ['raven-health-v1', 'raven-fingerprint-v1', 'raven-vibrator']:
        folder = ROOT / 'out/compat' / directory
        build = json.loads((folder / 'build.json').read_text())
        for key in ['so', 'bin']:
            path = Path(build[key + '_path'])
            if sha(path) != build[key + '_sha256']:
                raise ValueError('HAL adapter build changed')
            destination = ('/lib64/' if key == 'so' else '/bin/hw/') + path.name
            replacements[destination] = path
    if '/bin/hw/android.hardware.vibrator-service.cs40l25' not in replacements:
        raise ValueError('Expected raven cs40l25 service')
    new_paths = {path for path in replacements if path not in before}
    if new_paths != {'/lib64/libsamsung_health_ext.so', '/lib64/libsamsung_fingerprint_ext.so',
                     '/lib64/libsamsung_vibrator_ext.so'} | set(config_references):
        raise ValueError('Unexpected new vendor paths')
    inherited = {}
    records = []
    with tempfile.TemporaryDirectory(prefix='.raven-vendor-', dir=output.parent) as tmp:
        work = Path(tmp)
        image = work / 'vendor.img'
        with helper.FS(str(source)) as fs:
            sibling = fs.stat('/lib64/android.hardware.health-V5-ndk.so')
            library_label = fs.selinux_label(sibling).decode().rstrip('\0')
            if library_label != 'u:object_r:vendor_file:s0':
                raise ValueError('Unexpected native vendor library label')
            for name in ['etc/fstab.gs101', 'etc/fstab.gs101-fips']:
                inode = fs.stat('/' + name)
                original = helper.file_bytes(fs, inode)
                patched, count = helper.patch_fstab(original, embedded_system_ext=False)
                if count != 3 or b'system_ext' not in patched:
                    raise ValueError('Unexpected raven framework fstab')
                path = work / Path(name).name
                path.write_bytes(patched)
                replacements['/' + name] = path
            for destination in replacements:
                if destination in config_references:
                    reference = config_references[destination]
                    inode = fs.stat(reference)
                    attributes = ea_values(source, reference, work)
                    if set(attributes) != {'security.selinux'}:
                        raise ValueError('Unexpected configuration reference xattrs')
                    inherited[destination] = {'uid': inode.uid, 'gid': inode.gid,
                                              'mode': stat.S_IMODE(inode.mode),
                                              'label': fs.selinux_label(inode).decode().rstrip('\0'),
                                              'xattrs': attributes}
                elif destination in new_paths:
                    inherited[destination] = {'uid': sibling.uid, 'gid': sibling.gid,
                                              'mode': stat.S_IMODE(sibling.mode),
                                              'label': library_label, 'xattrs': {'security.selinux': library_label.encode() + b'\0'}}
                else:
                    inode = fs.stat(destination)
                    if not inode.is_file or struct.unpack_from('<H', inode.raw, 26)[0] != 1:
                        raise ValueError('Non-regular or hardlinked replacement refused')
                    attributes = ea_values(source, destination, work)
                    if 'security.selinux' not in attributes:
                        raise ValueError('Existing file has no native SELinux xattr')
                    inherited[destination] = {'uid': inode.uid, 'gid': inode.gid,
                                              'mode': stat.S_IMODE(inode.mode),
                                              'label': fs.selinux_label(inode).decode().rstrip('\0'),
                                              'xattrs': attributes}
        from reflink_copy import clone_or_copy
        copy_digest = hashlib.sha256()
        with source.open('rb') as original, image.open('xb') as destination:
            copy_strategy = clone_or_copy(original, destination, copy_digest)
        if copy_digest.hexdigest() != source_report['output_sha256']:
            raise ValueError('Source changed during private copy')
        command(['avbtool', 'erase_footer', '--image', image])
        for destination, path in replacements.items():
            metadata = inherited[destination]
            writer.write_ext4_file(image, destination, path, '010' + format(metadata['mode'], '04o'),
                                   metadata['uid'], metadata['gid'], metadata['label'], work)
            # Retain exact original xattr bytes, including capabilities and any
            # nonstandard attrs. The generic writer itself only restores SELinux.
            for index, (name, value) in enumerate(metadata['xattrs'].items()):
                attribute = work / ('attribute-' + str(index))
                attribute.write_bytes(value)
                command(['debugfs', '-w', '-R', f'ea_set -f {attribute} {destination} {name}', image])
                attribute.unlink()
            if ea_values(image, destination, work) != metadata['xattrs']:
                raise ValueError('Replacement xattrs changed: ' + destination)
        command(['e2fsck', '-fn', image])
        after = snapshot(helper, image)
        if set(after) - set(before) != new_paths or set(before) - set(after):
            raise ValueError('Unexpected vendor path-set change')
        parent_paths = {str(Path(path).parent) for path in replacements}
        for name, old in before.items():
            new = after[name]
            if name in replacements:
                if new['sha256'] != sha(replacements[name]):
                    raise ValueError('Injected file content mismatch')
                continue
            if old['normalized_external_ea_sha256'] != new['normalized_external_ea_sha256']:
                raise ValueError('Untouched external xattrs changed: ' + name)
            for key in ['sha256', 'link_hex', 'inode']:
                if old.get(key) != new.get(key):
                    raise ValueError('Untouched file content/identity changed: ' + name)
            a, b = bytearray.fromhex(old['raw_inode']), bytearray.fromhex(new['raw_inode'])
            if name in parent_paths:
                a, b = bytearray(reserve.normalized_inode(a.hex())), bytearray(reserve.normalized_inode(b.hex()))
                for offset, size in [(4, 4), (0x6c, 4), (0x0c, 8), (0x84, 8)]:
                    a[offset:offset + size] = bytes(size)
                    b[offset:offset + size] = bytes(size)
            if a != b:
                raise ValueError('Untouched native metadata changed: ' + name)
        for destination, path in replacements.items():
            metadata = inherited[destination]
            with helper.FS(str(image)) as fs:
                inode = fs.stat(destination)
                if (inode.uid, inode.gid, stat.S_IMODE(inode.mode)) != (metadata['uid'], metadata['gid'], metadata['mode']):
                    raise ValueError('Injected ownership/mode mismatch')
                if helper.file_hash(fs, inode) != sha(path):
                    raise ValueError('Injected SHA256 mismatch')
            records.append({'path': destination, 'sha256': sha(path), 'uid': metadata['uid'],
                            'gid': metadata['gid'], 'mode': format(metadata['mode'], '04o'),
                            'xattrs_hex': {k: v.hex() for k, v in metadata['xattrs'].items()}})
        geometry = reserve.geometry(image)
        if geometry['available_bytes'] < 100 * 1024**2 or geometry['shared_blocks']:
            raise ValueError('Vendor free-space/unshared requirement failed')
        avb = command(['avbtool', 'info_image', '--image', source])
        salt = re.search(r'^\s*Salt:\s*([0-9a-f]+)\s*$', avb, re.M)
        add = ['avbtool', 'add_hashtree_footer', '--image', image, '--partition_name', 'vendor',
               '--partition_size', source.stat().st_size, '--algorithm', 'NONE',
               '--hash_algorithm', 'sha256', '--do_not_generate_fec']
        if salt:
            add += ['--salt', salt[1]]
        for key, value in re.findall(r"^\s*Prop: (\S+) -> '(.*)'$", avb, re.M):
            add += ['--prop', key + ':' + value]
        command(add)
        command(['avbtool', 'verify_image', '--image', image])
        command(['e2fsck', '-fn', image])
        if sha(source) != source_report['output_sha256']:
            raise ValueError('Reserved source changed during build')
        result = {'device': 'raven', 'source': str(source), 'source_sha256': source_report['output_sha256'],
                  'output': str(output), 'output_sha256': sha(image), 'size_bytes': image.stat().st_size,
                  'injections': records, 'paths_before': len(before), 'paths_after': len(after),
                  'unchanged_files_native_metadata_verified': True, 'new_paths': sorted(new_paths),
                  'parent_directory_changes': sorted(parent_paths), 'filesystem': geometry,
                  'avb': 'Fresh unsigned NONE hashtree; stock vbmeta descriptor no longer matches',
                  'writer_sha256': sha(KIT / 'scripts/patch_vendor_hardware_debug.py'),
                  'tool_adapter': helper.raven_tool_adapter, 'source_unchanged': True,
                  'copy_strategy': copy_strategy, 'boot_profile': str(args.boot_profile) if args.boot_profile else None,
                  'flash_ready': False, 'boot_tested': False,
                  'scope': 'Stock HAL adapters and EROFS fstabs' + ('; USB group and 32-bit boot service fixes' if profile else '')}
        report_path.write_text(json.dumps(result, indent=2) + '\n')
        os.link(image, output)
    print(json.dumps({'output': str(output), 'size_bytes': result['size_bytes'],
                      'available_bytes': geometry['available_bytes'], 'verified_paths': len(after)}))


if __name__ == '__main__':
    main()
