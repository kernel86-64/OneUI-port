"""Repack the boot-tested raven system and product, leaving vendor and system_ext intact.

Run under scripts/run_io_limited.py, in order: list, build system, build product, verify.
"""
from repack_framework import ROOT, repack_erofs as er
from pathlib import Path
import argparse, tempfile, os, json, stat, hashlib
sources={'system':'system-raven-keystore-v1','product':'product-raven-boot-v1','system_ext':'system_ext-raven-vintf'}
directory=ROOT/'out/repacked'
report=ROOT/'reports/raven-slim-v1'
report.mkdir(exist_ok=True)
def inventory(image):
    files={}
    with tempfile.TemporaryDirectory(dir=ROOT/'work') as tmp, er.mounted_source(image,Path(tmp)) as (base,_):
        for parent,dirs,names in os.walk(base,onerror=lambda e: (_ for _ in ()).throw(e)):
            for name in names:
                path=Path(parent)/name
                if stat.S_ISREG(path.lstat().st_mode):
                    files[str(path.relative_to(base))]=path.stat().st_size
    return files
def list_images():
    for part,name in sources.items():
        files=inventory(directory/(name+'.img'))
        (report/(part+'.json')).write_text(json.dumps(files,indent=2))

def selections(part):
    files=json.loads((report/(part+'.json')).read_text())
    prefix='system/' if part=='system' else ''
    names=(ROOT/f'config/raven-slim-{part}.txt').read_text().split()
    paths=[]
    for name in names:
        matches=[prefix+t+'/'+name for t in ('app','priv-app','preload','hidden')
                 if any(f.startswith(prefix+t+'/'+name+'/') for f in files)]
        assert len(matches)==1,(name,matches)
        paths+=matches
    assert len(set(paths))==len(names)
    assert not set(names).intersection({'Messages','GmsCore','Phonesky','WebViewGoogle'})
    assert all('wallpaper' not in name.lower() for name in names)
    removed={p:sum(v for f,v in files.items() if f.startswith(p+'/')) for p in paths}
    print(part,len(paths),sum(removed.values()),flush=True)
    (report/(part+'-removed.json')).write_text(json.dumps(removed,indent=2))
    return paths

def build(part,plan):
    if (report/part/'repack.json').exists():
        raise FileExistsError('Refusing to overwrite an existing build report')
    paths=selections(part)
    if not plan:
        er.repack(directory/(sources[part]+'.img'),directory/(part+'-raven-slim-v1.img'),
                  compressor='lz4hc',cluster=16384,excludes=paths,report_dir=report/part,workers=6)

def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def inspect_targets(image, target, excluded=()):
    result={}
    with tempfile.TemporaryDirectory(dir=ROOT/'work') as tmp, er.mounted_source(image, Path(tmp)) as (base,_):
        for name in excluded:
            assert not os.path.lexists(base/name),name
        for name in target:
            path=base/name
            info=path.stat()
            result[name]=[info.st_size,info.st_uid,info.st_gid,info.st_mode,
                          os.getxattr(path,'security.selinux').hex(),digest(path)]
    return result

def verify():
    keep={
        'system':['system/bin/init','system/bin/keystore2','system/framework/services.jar',
                  'system/etc/floating_feature.xml','system/build.prop',
                  'system/priv-app/TouchWizHome_2017/TouchWizHome_2017.apk',
                  'system/priv-app/SecSetupWizard_Global/SecSetupWizard_Global.apk'],
        'product':['priv-app/Messages/Messages.apk','priv-app/Phonesky/Phonesky.apk',
                   'apex/com.google.android.gmssystem.prodvic.apex','app/WebViewGoogle/WebViewGoogle.apk',
                   'etc/security/adb_keys','etc/build.prop']}
    images={'system_ext':directory/(sources['system_ext']+'.img'),
            'vendor':ROOT/'out/vendor/raven-bootstrap-v4.img',
            'vendor_dlkm':ROOT/'inputs/google/raven-CP3A.261005.002.A1/vendor_dlkm.img'}
    summary={'physical_tested':False,'compression':'lz4hc','cluster':16384,'changes':{}}
    for part,targets in keep.items():
        src=directory/(sources[part]+'.img')
        dst=directory/(part+'-raven-slim-v1.img')
        images[part]=dst
        proof=json.loads((report/part/'repack.json').read_text())
        excluded=json.loads((report/(part+'-removed.json')).read_text())
        assert list(excluded)==proof['excluded_paths'] and proof['size_bytes']==dst.stat().st_size
        assert proof['compressor']=='lz4hc' and proof['physical_cluster_bytes']==16384
        files=json.loads((report/(part+'.json')).read_text())
        media=[f for f in files if '/media/' in '/'+f or 'wallpaper' in f.lower()]
        targets+=media+[f for f in files if f.startswith('priv-app/GmsCore/') and f.endswith('.apk')]
        before=inspect_targets(src,targets)
        after=inspect_targets(dst,targets,excluded)
        assert before==after, [f for f in targets if before[f]!=after[f]]
        (report/(part+'-preserved.json')).write_text(json.dumps(after,indent=2))
        summary['changes'][part]=dict(removed=len(excluded),removed_uncompressed=sum(excluded.values()),
            media_and_wallpaper_files=len(media),ringtones=sum('/ringtones/' in f for f in media),
            old_bytes=src.stat().st_size,sha256=digest(dst))
        print(part,'checked',flush=True)
    limit=json.loads((ROOT/'config/raven.json').read_text())['partitions']['dynamic_group_max_bytes']
    block=1048576
    sizes={p:path.stat().st_size for p,path in images.items()}
    assert all(n>0 and n%4096==0 for n in sizes.values())
    used=sum((n+block-1)//block*block for n in sizes.values())
    summary.update(images={p:str(path.relative_to(ROOT)) for p,path in images.items()},
                   sizes=sizes,group_limit=limit,aligned_total=used,free=limit-used)
    assert used<=limit
    (report/'result.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    for action in ('build','plan'):
        commands.add_parser(action).add_argument('part',choices=['system','product'])
    commands.add_parser('list')
    commands.add_parser('verify')
    args=parser.parse_args()
    if args.command=='list':
        list_images()
    elif args.command=='verify':
        verify()
    else:
        build(args.part,args.command=='plan')
