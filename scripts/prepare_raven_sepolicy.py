#!/usr/bin/env python3
"""Apply Raven SELinux Enforcing policy additions and offline-verify the full CIL set with secilc."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify_with_secilc(secilc: Path, audit_dir: Path, cil_path: Path) -> int:
    cil_files = [
        audit_dir / "system__etc__selinux__plat_sepolicy.cil",
        audit_dir / "system__etc__selinux__mapping__202604.cil",
        cil_path,
        audit_dir / "system_ext__etc__selinux__mapping__202604.cil",
        audit_dir / "product__etc__selinux__product_sepolicy.cil",
        audit_dir / "product__etc__selinux__mapping__202604.cil",
        audit_dir / "vendor__etc__selinux__plat_pub_versioned.cil",
        audit_dir / "vendor__etc__selinux__vendor_sepolicy.cil",
    ]
    with tempfile.TemporaryDirectory() as td:
        out_bin = Path(td) / "sepolicy"
        cmd = [
            str(secilc),
            "-m", "-M", "true", "-G", "-N", "-c", "30",
            *(str(f) for f in cil_files),
            "-o", str(out_bin),
            "-f", "/dev/null",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"secilc failed ({res.returncode}):\n{res.stderr}\n{res.stdout}")
        return out_bin.stat().st_size


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--audit-dir", type=Path, default=ROOT / "work/raven-selinux-audit")
    p.add_argument("--secilc", type=Path, default=ROOT / "tools/aosp/secilc")
    p.add_argument("--out-dir", type=Path, default=ROOT / "out/patches/raven-sepolicy-enforcing")
    args = p.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    patches = ROOT / "patches/selinux"

    base_cil = (args.audit_dir / "system_ext__etc__selinux__system_ext_sepolicy.cil").read_bytes()
    add_cil = (patches / "raven-enforcing-additions.cil").read_bytes()
    out_cil = args.out_dir / "system_ext_sepolicy.cil"
    out_cil.write_bytes(base_cil + add_cil)
    compiled_size = verify_with_secilc(args.secilc, args.audit_dir, out_cil)

    base_seapp = (args.audit_dir / "system_ext_seapp_contexts").read_bytes()
    add_seapp = (patches / "raven-seapp-additions.txt").read_bytes()
    out_seapp = args.out_dir / "system_ext_seapp_contexts"
    out_seapp.write_bytes(base_seapp + add_seapp)

    base_svc = (args.audit_dir / "system_ext_service_contexts").read_bytes()
    add_svc = (patches / "raven-service-contexts-additions.txt").read_bytes()
    out_svc = args.out_dir / "system_ext_service_contexts"
    out_svc.write_bytes(base_svc + add_svc)

    meta = {
        "output_cil": str(out_cil),
        "output_cil_sha256": hashlib.sha256(out_cil.read_bytes()).hexdigest(),
        "output_seapp": str(out_seapp),
        "output_seapp_sha256": hashlib.sha256(out_seapp.read_bytes()).hexdigest(),
        "output_svc": str(out_svc),
        "output_svc_sha256": hashlib.sha256(out_svc.read_bytes()).hexdigest(),
        "secilc_compiled_bytes": compiled_size,
    }
    (args.out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
