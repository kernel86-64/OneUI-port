#!/usr/bin/env python3
"""Build isolated raven health/fingerprint adapters for the audited S26 interfaces."""
import difflib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CONFIG = {
    'health': {
        'hal': 'android.hardware.health-service.gs101',
        'hal_sha256': 'd0ea17e49921b0dea02bf2785afc13c69a2ee6faf744fef8fff4de29d2687809',
        'binding': 'vendor.samsung.hardware.health-V1-ndk.so',
        'binding_sha256': 'ebc75aa35d0b7362f35ed5fac3e5d8243b59eeca87df1dfebb42aef3be24c441',
        'cpp_sha256': '39602a1b1e2fd0ba332e8401cc73b1512df563a9ef0db4598045083bb3364f03',
        'old': 'constexpr const char* kSehHealthHash = "d92c40b74b56341959d2ad70271145fdbd70b5c7";',
        'new_hash': 'c8d014c7bb950af538396f3e5a409c69b7b9335c',
        'constant': 'kSehHealthHash', 'hal_variable': 'PIXEL_HEALTH_BIN',
    },
    'fingerprint': {
        'hal': 'android.hardware.biometrics.fingerprint-service.goodix',
        'hal_sha256': '24fc173197bd679a1ef93cb2d9716843c57bae6d73a286c58a4ed4df01d8362b',
        'binding': 'vendor.samsung.hardware.biometrics.fingerprint-V1-ndk.so',
        'binding_sha256': 'cb2e065195830c9c3e9ffdcc82853b2b8505a39833e03309967e18626f3f079b',
        'cpp_sha256': '2aae77f94e55a072c3c7cc812a224e07e92b9d1646405e54295e6a93a54a36f8',
        'old': 'constexpr const char* kSehFpHash = "";',
        'new_hash': 'd1ee0e678dcdec96506558215f7a8b0b2acd74a9',
        'constant': 'kSehFpHash', 'hal_variable': 'PIXEL_FP_BIN',
    },
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def symbols(path, undefined):
    result = set()
    text = subprocess.check_output(['readelf', '--dyn-syms', '-W', str(path)], text=True)
    for line in text.splitlines():
        fields = line.split()
        if len(fields) > 7 and fields[0].endswith(':') and (fields[6] == 'UND') == undefined:
            if fields[4] in ['GLOBAL', 'WEAK']:
                result.add(fields[7].split('@')[0])
    return result


def main():
    binder = ROOT / 'work/native-inputs/raven/system/system/lib64/libbinder_ndk.so'
    donor_binder = ROOT / 'work/native-inputs/samsung/system/lib64/libbinder_ndk.so'
    if sha(binder) != 'e48f27d7e774a5faae6632c56a293cac22c66c79b005c8c6df12d16aba05efa8':
        raise ValueError('Stock Binder NDK changed')
    if sha(donor_binder) != 'e705e823173c77189645ab18465bda10fd73fba62714c2d515995bc821c87075':
        raise ValueError('Donor Binder NDK changed')
    exports = symbols(donor_binder, False)
    os.environ['PATH'] = str(ROOT / 'tools/host/usr/bin') + os.pathsep + os.environ['PATH']
    for component, config in CONFIG.items():
        upstream = ROOT / 'pixel-oneui9-port-kit/compat' / ('samsung-' + component)
        cpp = upstream / ('samsung_' + component + '_ext.cpp')
        binding = ROOT / 'work/native-inputs/samsung/vendor/lib64' / config['binding']
        hal = ROOT / 'work/native-inputs/raven/vendor/bin/hw' / config['hal']
        if sha(cpp) != config['cpp_sha256'] or sha(binding) != config['binding_sha256'] or sha(hal) != config['hal_sha256']:
            raise ValueError('Audited component input changed: ' + component)
        if config['new_hash'].encode() not in binding.read_bytes():
            raise ValueError('Expected frozen interface hash absent')
        if component == 'health':
            callback = ROOT / 'work/s947b-services-container-audit/classes.dex-0/com/android/server/health/HealthRegCallbackAidl$HalInfoCallback.smali'
            if '632113d2738773fc3ee67a40cf37aa99a91f8bac' not in callback.read_text():
                raise ValueError('Donor health callback hash changed')
        original = cpp.read_text()
        if original.count(config['old']) != 1:
            raise ValueError('Interface hash source anchor changed')
        modified = original.replace(config['old'], f'constexpr const char* {config["constant"]} = "{config["new_hash"]}";')
        out = ROOT / 'out/compat' / ('raven-' + component + '-v1')
        out.mkdir(parents=True, exist_ok=False)
        sources = out / 'sources'
        sources.mkdir()
        patched = sources / cpp.name
        patched.write_text(modified)
        mapfile = upstream / ('samsung_' + component + '_ext.map')
        (sources / mapfile.name).write_bytes(mapfile.read_bytes())
        (out / 'source.diff').write_text(''.join(difflib.unified_diff(
            original.splitlines(True), modified.splitlines(True), fromfile='upstream/' + cpp.name,
            tofile='raven/' + cpp.name)))
        spec = importlib.util.spec_from_file_location('raven_' + component, upstream / 'build.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.HERE = sources
        module.NDK = ROOT / 'tools/ndk/android-ndk-r23b/toolchains/llvm/prebuilt/linux-x86_64'
        setattr(module, config['hal_variable'], hal)
        report = module.build(libbinder_ndk=binder, out_dir=out)
        shared = Path(report['so_path'])
        imports = {s for s in symbols(shared, True) if s.startswith(('AIBinder', 'AParcel', 'AStatus', 'AServiceManager'))}
        missing = sorted(imports - exports)
        if missing:
            raise ValueError('Missing donor Binder NDK imports: ' + str(missing))
        for path in [shared, Path(report['bin_path'])]:
            if 'AArch64' not in subprocess.check_output(['readelf', '-h', str(path)], text=True):
                raise ValueError('Wrong output architecture')
        report.update({'device': 'raven', 'stock_build': 'CP3A.261005.002.A1',
                       'donor_build': 'S947BXXU6ZZKN', 'samsung_interface_version': 1,
                       'samsung_interface_hash': config['new_hash'],
                       'source_hal_sha256': config['hal_sha256'],
                       'binding_sha256': config['binding_sha256'],
                       'upstream_cpp_sha256': config['cpp_sha256'], 'modified_cpp_sha256': sha(patched),
                       'upstream_builder_sha256': sha(upstream / 'build.py'),
                       'version_map_sha256': sha(mapfile), 'missing_donor_binder_exports': missing,
                       'runtime_tested': False, 'installed_in_vendor_image': False,
                       'limitations': ['Compile/ELF/protocol audit only; real Binder and hardware test pending',
                                       'Health Samsung-only parameter writes retain upstream no-op behavior',
                                       'Fingerprint Samsung sehRequest retains upstream empty compatibility responses',
                                       'These adapters do not replace Pixel hardware driver implementations']})
        (out / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps({'component': component, 'output': str(out), 'interface_hash': config['new_hash']}), flush=True)


if __name__ == '__main__':
    main()
