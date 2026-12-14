#!/usr/bin/env python3
"""Temporarily inhibit only raven's defective sec_touchscreen; keep mouse/ADB input."""
import argparse
import json
import subprocess

SERIAL='1C211FDEE0028R'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['status','disable','enable'])
    a=p.parse_args()
    script='''[ "$(id -u)" = 0 ] || exit 10
[ "$(getprop ro.product.vendor.device)" = raven ] || exit 11
target=
for d in /sys/class/input/input*; do
    [ "$(cat "$d/name")" = sec_touchscreen ] || continue
    [ -z "$target" ] || exit 12
    target=$d
done
[ -n "$target" ] && [ -f "$target/inhibited" ] || exit 13
parent=$(readlink -f "$target/device")
case "$parent" in */10d40000.spi/spi_master/spi11/spi11.0) ;; *) exit 14 ;; esac
'''
    if a.action!='status':
        value='1' if a.action=='disable' else '0'
        script+='echo '+value+' > "$target/inhibited" || exit 15\n'
    script+='''echo "$target|$(cat "$target/name")|$(cat "$target/inhibited")"
'''
    r=subprocess.run(['adb','-s',SERIAL,'shell',script],capture_output=True,text=True,timeout=15)
    if r.returncode:
        raise SystemExit('Touch control refused/failed: '+str(r.returncode)+' '+r.stderr.strip())
    path,name,state=r.stdout.strip().split('|')
    if state not in ['0','1']:raise ValueError('Invalid inhibited readback')
    if a.action!='status' and state!=value:raise ValueError('Requested state not applied')
    print(json.dumps({'serial':SERIAL,'action':a.action,'path':path,'name':name,
                      'inhibited':state=='1','resets_on_reboot':True,'other_inputs_changed':False},indent=2))


if __name__=='__main__':main()
