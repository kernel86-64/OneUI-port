#!/usr/bin/env python3
"""Build an isolated cs40l25 candidate; never write a device or vendor image."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    'work/native-inputs/raven/vendor/bin/hw/android.hardware.vibrator-service.cs40l25':
        '82ab5b8604c5a97155fb274ea49e1d65bee73bbd6e2735da0689cd6a134ec6dc',
    'work/native-inputs/raven/system/system/lib64/libbinder_ndk.so':
        'e48f27d7e774a5faae6632c56a293cac22c66c79b005c8c6df12d16aba05efa8',
    'work/native-inputs/samsung/system/lib64/vendor.samsung.hardware.vibrator-V5-ndk.so':
        'e09ce77008d7fbdd7287aeca9859933e50095fedef2fc9fc2ea9f62e83ed67a2',
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    for relative, expected in INPUTS.items():
        if sha(ROOT / relative) != expected:
            raise ValueError('Input hash mismatch: ' + relative)
    binding = ROOT / list(INPUTS)[2]
    interface_hash = b'41c6b1795252a8a498c41ea9d7baed6192bd5eaa'
    if interface_hash not in binding.read_bytes():
        raise ValueError('Samsung V5 frozen interface hash absent')
    here = ROOT / 'pixel-oneui9-port-kit/compat/samsung-vibrator'
    if interface_hash not in (here / 'samsung_vibrator_ext.cpp').read_bytes():
        raise ValueError('Upstream shim interface changed; re-audit required')
    output = ROOT / 'out/compat/raven-vibrator'
    output.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location('raven_vibrator_upstream', here / 'build.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.NDK = ROOT / 'tools/ndk/android-ndk-r23b/toolchains/llvm/prebuilt/linux-x86_64'
    module.PIXEL_VIB_BIN = ROOT / list(INPUTS)[0]
    os.environ['PATH'] = str(ROOT / 'tools/host/usr/bin') + os.pathsep + os.environ['PATH']
    report = module.build(libbinder_ndk=ROOT / list(INPUTS)[1], out_dir=output)
    # The upstream builder hardcodes cs40l26 even when its input is overridden.
    original_output = Path(report['bin_path'])
    raven_output = output / module.PIXEL_VIB_BIN.name
    if original_output != raven_output:
        original_output.rename(raven_output)
    report['bin_path'] = str(raven_output)
    for artifact in [Path(report['so_path']), Path(report['bin_path'])]:
        header = subprocess.check_output(['readelf', '-h', str(artifact)], text=True)
        if 'AArch64' not in header:
            raise ValueError('Wrong output ABI')
    for relative, expected in INPUTS.items():
        if sha(ROOT / relative) != expected:
            raise ValueError('Source changed during build')
    report.update({
        'device': 'raven', 'stock_build': 'CP3A.261005.002.A1',
        'stock_hal': 'cs40l25', 'donor_build': 'S947BXXU6ZZKN',
        'inputs_sha256': INPUTS,
        'upstream_sources_sha256': {str(p.relative_to(ROOT)): sha(p)
                                   for p in [here / 'build.py', here / 'samsung_vibrator_ext.cpp',
                                             here / 'samsung_vibrator_ext.map']},
        'samsung_interface_version': 5,
        'samsung_interface_hash': interface_hash.decode(),
        'runtime_tested': False, 'installed_in_image': False,
        'limitations': ['Compile and ELF checks only; no real Binder extension or haptic test',
                        'Amplitude tables are inherited Samsung compatibility values, not raven calibration',
                        'Stock service body retained; only ELF DT_NEEDED changed',
                        'Upstream shim acknowledges setAmplitude even if base forwarding fails'],
    })
    (output / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
