"""ZZKN BluetoothManagerService: allow missing Samsung-only Bluetooth AIDL."""
import hashlib, io, json, shutil, struct, zipfile, zlib
from pathlib import Path

def sha(data):
    return hashlib.sha256(data).hexdigest()

def patch(raw):
    assert sha(raw)=='aec63f81ba80f9058873b2a54903d4332d451e606607ce83b5ac3dc11634ffef'
    z=zipfile.ZipFile(io.BytesIO(raw))
    info=z.getinfo('classes.dex')
    assert info.compress_type==0 and info.flag_bits==0
    dex=bytearray(z.read(info))
    assert dex[:8]==b'dex\n041\0' and len(dex)==541580
    # getSecBTAIDLServiceMockable: invoke-static {v2}, ServiceManager.
    # Both method ids use proto 149 (String -> IBinder).
    assert dex[142148:142156]==bytes.fromhex('71102b0102000c02')
    dex[142150]=0x2a  # 299 waitForService -> 298 getService
    dex[12:32]=hashlib.sha1(dex[32:]).digest()
    struct.pack_into('<I',dex,8,zlib.adler32(dex[12:]))
    out=bytearray(raw)
    start=info.header_offset+30+sum(struct.unpack_from('<HH',raw,info.header_offset+26))
    assert raw[start:start+len(dex)]==z.read(info)
    out[start:start+len(dex)]=dex
    central=z.start_dir
    for entry in z.infolist():
        if entry==info:
            break
        central+=46+sum(struct.unpack_from('<HHH',raw,central+28))
    for pos in (info.header_offset+14,central+16):
        assert struct.unpack_from('<I',raw,pos)[0]==info.CRC
        struct.pack_into('<I',out,pos,zlib.crc32(dex))
    check=zipfile.ZipFile(io.BytesIO(out))
    assert check.testzip() is None and check.read('classes.dex')==dex
    return out

if __name__=='__main__':
    jar=patch(Path('work/raven-bluetooth-input/service-bluetooth.jar').read_bytes())
    stage=Path('out/stage/raven-bootstrap-live-v3')
    shutil.copytree(stage.with_name('raven-bootstrap-live-v2'),stage)
    manifest=stage/'manifest.json'
    data=json.loads(manifest.read_text())
    path='vendor/lib64/raven_port/service-bluetooth.jar'
    (stage/path).write_bytes(jar)
    with (stage/'vendor/etc/init/raven-bootstrap.rc').open('a') as rc:
        rc.write('\non post-fs-data\n    mount none /'+path+' /apex/com.android.bt/javalib/service-bluetooth.jar bind\n')
    data['files'].append(dict(path=path,mode='0644',uid=0,gid=0,selinux='u:object_r:system_file:s0'))
    for item in data['files']:
        content=(stage/item['path']).read_bytes()
        item.update(bytes=len(content),sha256=sha(content))
    data['total_bytes']=sum(item['bytes'] for item in data['files'])
    manifest.write_text(json.dumps(data,indent=2)+'\n')
    print(sha(jar))
