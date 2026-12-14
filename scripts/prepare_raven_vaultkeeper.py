#!/usr/bin/env python3
"""Use the donor's existing unavailable-HAL branches instead of unbounded waits."""
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA = '0c10e01a989baf6fff73421789105fb85c10e3dd80f337f2b677d248b39d9928'
CALLS = [0x4874,0x4c64,0x50fc,0x53ac,0x5910,0x5cdc,0x5ee8,0x61ec,0x6418,0x6624,0x6844]
NULL_GUARDS = {0x4890:0x48c8,0x4c80:0x4ce4,0x5118:0x515c,0x53c8:0x5400,
               0x5980:0x5a38,0x5cf8:0x5d9c,0x5f04:0x5f3c,0x621c:0x62e4,
               0x6440:0x6470,0x6654:0x66ac,0x6860:0x6898}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def patch(data):
    if len(data)!=51704 or sha(data)!=SOURCE_SHA:
        raise ValueError('Expected exact ZZKN libvkmanager.so')
    old=b'AServiceManager_waitForService\0';new=b'AServiceManager_checkService\0'
    if data[0x102a:0x102a+len(old)]!=old or data.count(old)!=1:
        raise ValueError('Expected single undefined lookup symbol at dynstr offset 0x102a')
    name,info,other,section,addr,size=struct.unpack_from('<IBBHQQ',data,0x350+7*24)
    if name+0xa84!=0x102a or section!=0 or info!=0x12:
        raise ValueError('Expected undefined global function symbol #7')
    if struct.unpack_from('<IIII',data,0x990)!=(8,24,8,26):
        raise ValueError('GNU hash layout differs; undefined symbol must be outside hashed export range')
    if struct.unpack_from('<H',data,0x8b6)[0]!=4:
        raise ValueError('Expected original LIBBINDER_NDK31 import version')
    for pc in CALLS:
        word=struct.unpack_from('<I',data,pc)[0]
        imm=word&0x3ffffff
        if imm&0x2000000:imm-=0x4000000
        if word>>26!=0x25 or pc+imm*4!=0x6b60:
            raise ValueError('Expected audited waitForService PLT call')
    for pc,target in NULL_GUARDS.items():
        word=struct.unpack_from('<I',data,pc)[0]
        if word&0xff00001f!=0xb4000008:
            raise ValueError('Expected existing cbz x8 null-backend guard')
        imm=(word>>5)&0x7ffff
        if imm&0x40000:imm-=0x80000
        if pc+imm*4!=target:raise ValueError('Null-backend error branch differs')
    output=bytearray(data)
    output[0x102a:0x102a+len(old)]=new+bytes(len(old)-len(new))
    struct.pack_into('<H',output,0x8b6,5)  # Existing LIBBINDER_NDK version, actual export verified.
    assert output[0x4000:0x6cf8]==data[0x4000:0x6cf8]
    return bytes(output)


def main():
    source=ROOT/'work/native-inputs/samsung/system/lib64/libvkmanager.so'
    output=ROOT/'out/patches/raven-vaultkeeper-v1/overlay/system/lib64/libvkmanager.so'
    report=ROOT/'reports/raven-vaultkeeper-v1.json'
    if output.exists() or report.exists():raise ValueError('Refusing to overwrite patch output')
    data=source.read_bytes();candidate=patch(data)
    output.parent.mkdir(parents=True,exist_ok=True);output.write_bytes(candidate);output.chmod(0o644)
    report.write_text(json.dumps({'source_sha256':sha(data),'output_sha256':sha(candidate),
        'output':str(output),'symbol_string_offset':0x102a,'version_entry_offset':0x8b6,
        'old_import':'AServiceManager_waitForService@LIBBINDER_NDK31',
        'new_import':'AServiceManager_checkService@LIBBINDER_NDK',
        'audited_calls':CALLS,'existing_null_guards':NULL_GUARDS,
        'machine_code_unchanged':True,'absent_backend_behavior':'Existing donor error return; no fake HAL or crypto results',
        'evidence':'Physical system_server ANR: DmcService.onBootPhase -> VaultKeeperManager.destroy -> waitForService',
        'device_tested':False},indent=2)+'\n')
    print(report)


if __name__=='__main__':main()
