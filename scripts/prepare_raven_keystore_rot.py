#!/usr/bin/env python3
"""Relocate the kit's non-panicking RoT error return to exact S947B ZZKN."""
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA = '047acf32157e41172f45197722354998f5843da434789fa9f2bfc7500f945563'
FUNCTION = (0x16371c, 0x163a00)
FUNCTION_SHA = 'a03b510a7102455be9253587fcdd416c8d0b58bd182a86dbb430536e3f57a49f'
PANIC = bytes.fromhex('e80740f940f6ff9000141a91030c00b063003991040c00d084001f91a2c300d1c1068052a8031df87170fe97')
EPILOGUE = bytes.fromhex('f44f4da9f95340f9f6574ca9f85f4ba9fd7b49a9ff830391bf2303d5c0035fd6')
REPLACEMENT = bytes.fromhex('0800f0d2e90740f9682600a9f5ffff17')


def sha(b):
    return hashlib.sha256(b).hexdigest()


def patch(data):
    if len(data) != 3255072 or sha(data) != SOURCE_SHA:
        raise ValueError('Expected exact original S947BXXU6ZZKN keystore2')
    if data[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', data, 18)[0] != 183:
        raise ValueError('Expected AArch64 ELF64')
    if sha(data[slice(*FUNCTION)]) != FUNCTION_SHA:
        raise ValueError('Audited get_rot_value FDE range differs')
    if data[0x1639bc:0x1639e8] != PANIC or data[0x16399c:0x1639bc] != EPILOGUE:
        raise ValueError('Original panic/clean epilogue differs')
    if data[0x1637f4:0x1637fc] != bytes.fromhex('f40340f9340e00b4'):
        raise ValueError('Expected null trait-pointer branch to missing-extension panic')
    if data[0x163934:0x163940] != bytes.fromhex('0900f0d2e80240f9690200a9'):
        raise ValueError('Existing Result::Err discriminant/sret representation differs')
    out = bytearray(data)
    out[0x1639bc:0x1639cc] = REPLACEMENT
    assert out[:0x1639bc] == data[:0x1639bc] and out[0x1639cc:] == data[0x1639cc:]
    return bytes(out)


def main():
    source = ROOT / 'work/native-inputs/samsung/system/bin/keystore2'
    output = ROOT / 'out/patches/raven-keystore-rot-v1/overlay/system/bin/keystore2'
    report = ROOT / 'reports/raven-keystore-rot-v1.json'
    if output.exists() or report.exists():
        raise ValueError('Refusing to overwrite patch output/report')
    original = source.read_bytes()
    candidate = patch(original)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as f:
        f.write(candidate)
    output.chmod(0o755)
    report.write_text(json.dumps({'source':str(source), 'source_sha256':sha(original),
        'output':str(output), 'output_sha256':sha(candidate), 'donor':'S947BXXU6ZZKN',
        'function_bounds':FUNCTION, 'function_sha256':FUNCTION_SHA,
        'changed_range':[0x1639bc,0x1639cc], 'before':PANIC[:16].hex(), 'after':REPLACEMENT.hex(),
        'instructions':['mov x8, #0x8000000000000000','ldr x9, [sp, #8]',
                        'stp x8, x9, [x19]','b 0x16399c'],
        'behavior':'Return original anyhow::Error to Maintenance::getRotValue instead of aborting on absent Samsung extension',
        'success_path_unchanged':True, 'pixel_keymint_unchanged':True,
        'evidence':'Physical ramdump watchdog-v5: keystore2 abort in get_rot_value, absent ISehKeyMintExtension',
        'upstream_reference':'pixel-oneui9-port-kit/scripts/patch_exynos_keystore2_rot.py',
        'device_tested':False},indent=2)+'\n')
    print(report)


if __name__ == '__main__':
    main()
