#!/usr/bin/env python3
"""Bound the observed getStatus wait, preserving Samsung's absent-service error."""
import hashlib
import json
from pathlib import Path
import struct

ROOT=Path(__file__).resolve().parents[1]
SOURCE_SHA='fe0b4110667ec7a1a3139fdb063110c4e920744a2be9cdcb69eb35d3e41fd544'
BINDER_SHA='e705e823173c77189645ab18465bda10fd73fba62714c2d515995bc821c87075'


def sha(b):return hashlib.sha256(b).hexdigest()


def main():
    source=ROOT/'work/native-inputs/samsung/system/lib64/lib.engmode.samsung.so'
    binder=ROOT/'work/native-inputs/samsung/system/lib64/libbinder_ndk.so'
    out=ROOT/'out/patches/raven-engmode-v1/overlay/system/lib64/lib.engmode.samsung.so'
    report=ROOT/'reports/raven-engmode-v1.json'
    if out.exists() or report.exists():raise ValueError('Refusing to overwrite patch output')
    data=source.read_bytes()
    if len(data)!=101200 or sha(data)!=SOURCE_SHA or sha(binder.read_bytes())!=BINDER_SHA:
        raise ValueError('Exact ZZKN Engmode/Binder sources required')
    if data[0x8b80:0x8b84]!=bytes.fromhex('a2270094') or data[0x8b98:0x8ba0]!=bytes.fromhex('e80740f9a80200b4'):
        raise ValueError('getStatus wait/null guard differs')
    if data[0x12a08:0x12a18]!=bytes.fromhex('100000d011c641f910220e9120021fd6'):
        raise ValueError('Expected real waitForService PLT/GOT layout')
    if data[0x12cd8:0x12ce8]!=bytes(16):raise ValueError('Expected unused executable-segment tail padding')
    # Exact donor Binder exports: wait=0x16328, check=0x16424. The prebound GOT
    # supplies the actual relocated wait address; a guarded +0xfc selects check.
    helper=bytes.fromhex('100000d011c641f931f2039120021fd6')
    candidate=bytearray(data)
    candidate[0x8b80:0x8b84]=bytes.fromhex('56280094')  # bl 0x12cd8
    candidate[0x12cd8:0x12ce8]=helper
    phoff=struct.unpack_from('<Q',data,32)[0];phsize,phnum=struct.unpack_from('<HH',data,54)
    found=False
    for i in range(phnum):
        p=phoff+i*phsize;kind,flags,off,va,pa,fs,ms,align=struct.unpack_from('<IIQQQQQQ',data,p)
        if kind==1 and flags==5:
            if (off,va,fs,ms)!=(0x8000,0x8000,0xacd8,0xacd8):raise ValueError('RX mapping differs')
            struct.pack_into('<QQ',candidate,p+32,fs+16,ms+16);found=True
    if not found:raise ValueError('Missing RX mapping')
    out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(candidate);out.chmod(0o644)
    report.write_text(json.dumps({'source_sha256':sha(data),'output_sha256':sha(candidate),
        'output':str(out),'binder_required_sha256':BINDER_SHA,'binder_wait_va':0x16328,'binder_check_va':0x16424,
        'call_offset':0x8b80,'helper_offset':0x12cd8,'helper_hex':helper.hex(),
        'rx_segment_extension_bytes':16,'function':'EngmodeManager::getStatus(int,const unsigned char*,int)',
        'all_other_call_sites_unchanged':True,'absent_backend_result':-1,
        'evidence':'Physical SetupWizard main and system_server android.fg ANRs in EngmodeManager.getStatus -> waitForService',
        'device_tested':False},indent=2)+'\n');print(report)


if __name__=='__main__':main()
