#!/usr/bin/env python3
"""Add audited boot fixes to a reflinked vendor; targeted validation only."""
import fcntl
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from vendor_tools import ROOT,KIT,load_vendor_helpers,load_reserve_helpers


def sha(b):return hashlib.sha256(b).hexdigest()


def run(args):
    r=subprocess.run(list(map(str,args)),capture_output=True,text=True,timeout=120)
    if r.returncode:raise RuntimeError(r.stdout+r.stderr)
    return r.stdout+r.stderr


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--revision',type=int,choices=[2,3,4,5,6],default=2);a=p.parse_args()
    source=ROOT/'out/vendor/raven-boot-v1.img';output=ROOT/f'out/vendor/raven-bootstrap-v{a.revision}.img'
    report=ROOT/f'reports/raven-bootstrap-vendor-v{a.revision}.json';stage=ROOT/f'out/stage/raven-bootstrap-live-v{a.revision-1}'
    if output.exists() or report.exists():raise ValueError('Refusing to overwrite vendor artifact')
    if source.stat().st_size!=767557632:raise ValueError('Known source geometry differs')
    manifest=json.loads((stage/'manifest.json').read_text());helper=load_vendor_helpers();reserve=load_reserve_helpers(helper)
    spec=importlib.util.spec_from_file_location('raven_vendor_writer',KIT/'scripts/patch_vendor_hardware_debug.py')
    writer=importlib.util.module_from_spec(spec);spec.loader.exec_module(writer)
    paths={item['path'] for item in manifest['files']}
    expected={'vendor/bin/raven_bootanim_ns','vendor/etc/init/raven-bootstrap.rc',
              'vendor/lib64/raven_port/libvkmanager.so','vendor/lib64/raven_port/lib.engmode.samsung.so'}
    if a.revision>=4:expected.add('vendor/lib64/raven_port/service-bluetooth.jar')
    if a.revision>=5:expected|={'vendor/etc/situation_audio_policy_volumes_sec.xml','vendor/etc/sec_audio_volume_curve.xml'}
    assert paths==expected
    with helper.FS(str(source)) as fs:
        for item in manifest['files']:
            assert sha((stage/item['path']).read_bytes())==item['sha256']
            try:fs.stat('/'+item['path'].removeprefix('vendor/'))
            except FileNotFoundError:pass
            else:raise ValueError('Expected absent destination')
        assert b'erofs' in helper.file_bytes(fs,fs.stat('/etc/fstab.gs101'))
    with tempfile.TemporaryDirectory(prefix='.raven-bootstrap-',dir=output.parent) as tmp:
        work=Path(tmp);image=work/'vendor.img'
        with source.open('rb') as src,image.open('xb') as dst:fcntl.ioctl(dst.fileno(),0x40049409,src.fileno())
        run(['avbtool','erase_footer','--image',image])
        writer.ensure_ext4_dir(image,'/lib64/raven_port','u:object_r:vendor_file:s0',work)
        for item in manifest['files']:
            dest='/'+item['path'].removeprefix('vendor/')
            writer.write_ext4_file(image,dest,stage/item['path'],'010'+item['mode'],0,0,item['selinux'],work)
        with helper.FS(str(image)) as fs:
            for item in manifest['files']:
                inode=fs.stat('/'+item['path'].removeprefix('vendor/'))
                assert sha(helper.file_bytes(fs,inode))==item['sha256']
                assert (inode.uid,inode.gid,stat.S_IMODE(inode.mode))==(0,0,int(item['mode'],8))
                assert fs.selinux_label(inode).decode().rstrip('\0')==item['selinux']
        geometry=reserve.geometry(image)
        assert geometry['available_bytes']>=100*1024**2 and not geometry['shared_blocks']
        info=run(['avbtool','info_image','--image',source]);salt=re.search(r'^\s*Salt:\s*([0-9a-f]+)\s*$',info,re.M)
        args=['avbtool','add_hashtree_footer','--image',image,'--partition_name','vendor',
              '--partition_size',source.stat().st_size,'--algorithm','NONE','--hash_algorithm','sha256','--do_not_generate_fec']
        if salt:args+=['--salt',salt[1]]
        for key,value in re.findall(r"^\s*Prop: (\S+) -> '(.*)'$",info,re.M):args+=['--prop',key+':'+value]
        run(args);final_info=run(['avbtool','info_image','--image',image]);assert image.stat().st_size==source.stat().st_size
        with image.open('rb') as f:os.fsync(f.fileno())
        os.link(image,output)
        report.write_text(json.dumps({'source':str(source),'output':str(output),'size_bytes':output.stat().st_size,
            'files':manifest['files'],'filesystem':geometry,'targeted_content_metadata_checks_passed':True,
            'avb_info':final_info,'full_image_checks_skipped_per_user':True,'vm_run':False,
            'copy':'XFS reflink; original image untouched'},indent=2)+'\n')
    print(json.dumps({'output':str(output),'available_bytes':geometry['available_bytes'],'files':len(manifest['files'])}))


if __name__=='__main__':main()
