#!/usr/bin/env python3
"""Return KeyMint UNIMPLEMENTED from the observed absent Samsung extension arm."""
import json
from prepare_raven_keystore_rot import ROOT, sha

SOURCE_SHA = '092c02ea4c3e923d69ac8d444291c6d3acaba1d08a13fc73941b70a5951f484e'
FUNCTION = (0x264b4c, 0x264cb8)
FUNCTION_SHA = '90673f6202eec2e379bb8ef14afbbcfed2cc898ca0eadc165e89edff47dbfeca'
START = 0x264c8c
EPILOGUE = bytes.fromhex('f44f46a9f91b40f9f65745a9f85f44a9fd7b42a9ffc30191bf2303d5c0035fd6')
BEFORE = bytes.fromhex('e80b40f9e0eeffd0000c1f911f2003d5639945101f2003d5249a4510a263009161048052a80f00f9bd6bfa97')
AFTER = bytes.fromhex('e00b40f9080040f9080140f900013fd60900f0d24800805288f3dff2e8fffff2892200a99f0a00f9eeffff17')

def patch(original):
    if sha(original) != SOURCE_SHA or sha(original[slice(*FUNCTION)]) != FUNCTION_SHA:
        raise ValueError('Expected exact ZZKN keystore2 with the raven RoT fix')
    if original[START-len(EPILOGUE):START+len(BEFORE)] != EPILOGUE+BEFORE:
        raise ValueError('Unexpected missing-extension arm or epilogue')
    assert len(BEFORE) == len(AFTER)
    return original[:START] + AFTER + original[START+len(BEFORE):]

if __name__ == '__main__':
    source = ROOT/'out/patches/raven-keystore-rot-v1/overlay/system/bin/keystore2'
    output = ROOT/'out/patches/raven-keystore-attest-v1/overlay/system/bin/keystore2'
    candidate = patch(source.read_bytes())
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('xb') as stream:
        stream.write(candidate)
    output.chmod(0o755)
    report = ROOT/'reports/raven-keystore-attest-v1.json'
    report.write_text(json.dumps({
        'source_sha256': SOURCE_SHA, 'output_sha256': sha(candidate),
        'function': list(FUNCTION), 'changed_start': START,
        'before': BEFORE.hex(), 'after': AFTER.hex(),
        'status': 'KeyMint UNIMPLEMENTED (-100) after dropping owned anyhow error',
        'original_extension_present_path_preserved': True,
    }, indent=2)+'\n')
    print(sha(candidate))
