"""Build system_ext-raven-edgetpu-v1.img and system-raven-slim-bringup-v3.img serially."""
import inspect
import json
import shutil
import tempfile
from pathlib import Path

from incremental_framework import ROOT, incremental_erofs as er, repack_erofs as repack
from reflink_copy import install


BASE_CODE = inspect.getsource(er.incremental)


def run_incremental(source, target, report, expected_source, replaced, added, budget_free, extra_dirs=None):
    assert all(er.sha256(f) == exp_new for f, _, exp_new in replaced.values())
    assert all(er.sha256(f) == exp_new for f, exp_new, _ in added.values())

    def inspect_paths(image: Path, names):
        with tempfile.TemporaryDirectory(dir=ROOT / "work") as tmp:
            with repack.mounted_source(image, Path(tmp)) as (base, _):
                result = {}
                for name in names:
                    entry = base / name
                    info = entry.stat()
                    result[name] = (er.sha256(entry), (info.st_uid, info.st_gid, info.st_mode, repack.xattrs(entry)))
                return result

    original_files = inspect_paths(source, replaced.keys()) if replaced else {}
    assert all(original_files[name][0] == exp_old for name, (_, exp_old, _) in replaced.items())

    code = BASE_CODE
    start = code.index("        verification = repack.verify_images(")
    end = code.index('        with candidate.open("rb") as stream:', start)
    code = (
        code[:start]
        + '''        verify_single_file(candidate)
        if sha256(image) != result["source_sha256"]:
            raise ValueError("Source image changed")
        result.update({"after": after, "size_bytes": after["size_bytes"],
                       "appended_bytes": after["size_bytes"] - before["size_bytes"],
                       "candidate_sha256": sha256(candidate),
                       "targeted_file_verified": True,
                       "targeted_jar_verified": True,
                       "verified_path": verify_target,
                       "source_hash_unchanged": True,
                       "full_fsck_run": False, "elapsed_seconds": time.monotonic() - started})
        result["qemu_mount_required"] = False
        result["limitations"] = ["Targeted verification of changed/added files and geometry. Physical boot pending."]
'''
        + code[end:]
    )
    code = code.replace(
        "    check_tools()",
        '''    if sha256(image) != expected_source_hash:
        raise ValueError("Wrong base image")
    check_tools()''',
    )
    before_copy = '            while data := source.read(1024 * 1024):\n                destination.write(data)\n                digest.update(data)\n'
    assert code.count(before_copy) == 1
    code = code.replace(
        before_copy,
        '            result["copy_strategy"] = raven_clone_or_copy(source, destination, digest)\n',
    )

    def verify_single_file(candidate: Path):
        if replaced:
            cand_rep = inspect_paths(candidate, replaced.keys())
            desired_rep = {name: (exp_new, original_files[name][1]) for name, (_, _, exp_new) in replaced.items()}
            assert cand_rep == desired_rep, f"Replaced mismatch: {cand_rep} vs {desired_rep}"
            for name in replaced:
                assert er.native_inode(candidate, name)[1] == er.native_inode(source, name)[1] == 1
        if added:
            cand_add = inspect_paths(candidate, added.keys())
            for name, (_, exp_new, meta) in added.items():
                sha_val, (uid, gid, mode, xattrs) = cand_add[name]
                assert sha_val == exp_new, f"Added sha mismatch for {name}"
                assert (uid, gid, mode & 0o7777) == (meta["uid"], meta["gid"], int(meta["mode"], 8))
                assert xattrs.get("security.selinux", b"").rstrip(b"\0").decode() == meta["selinux"]

    er.verify_single_file = verify_single_file
    er.expected_source_hash = expected_source
    er.verify_target = sorted(list(replaced) + list(added))
    exec(compile(code, __file__ + ":incremental", "exec"), er.__dict__)

    with tempfile.TemporaryDirectory(dir=ROOT / "work") as tmp:
        overlay = Path(tmp)
        for name, (file, _, _) in replaced.items():
            (overlay / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, overlay / name)
            (overlay / name).chmod(original_files[name][1][2] & 0o7777)
        for name, (file, _, meta) in added.items():
            (overlay / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, overlay / name)
            (overlay / name).chmod(int(meta["mode"], 8))
        additions = {name: meta for name, (_, _, meta) in added.items()}
        if extra_dirs:
            additions.update(extra_dirs)
        overlay_bytes = sum(f.stat().st_size for f, _, _ in replaced.values()) + sum(
            f.stat().st_size for f, _, _ in added.values()
        )
        allowed_growth = max(64 * 1024**2, overlay_bytes + 16 * 1024**2)
        assert allowed_growth < budget_free
        result = er.incremental(
            source,
            target,
            overlay,
            additions=additions,
            report_dir=report,
            max_bytes=source.stat().st_size + allowed_growth,
            max_overlay_bytes=max(er.MAX_OVERLAY_BYTES, overlay_bytes),
            workers=4,
        )
    print(target.name, result["size_bytes"], result["candidate_sha256"])
    return result


def main() -> None:
    install(er)
    budget = json.loads((ROOT / "reports/raven-slim-v1/result.json").read_text())

    # 1. system_ext with stock raven EdgeTPU App Service
    sysext_src = ROOT / "out/repacked/system_ext-raven-vintf.img"
    sysext_dst = ROOT / "out/repacked/system_ext-raven-edgetpu-v1.img"
    sysext_rep = ROOT / "reports/bringup/slim-v1/edgetpu/image"
    sysext_added = {
        "bin/hw/vendor.google.edgetpu_app_service@1.0-service": (
            ROOT / "out/stage/raven-edgetpu-stock/system_ext/bin/hw/vendor.google.edgetpu_app_service@1.0-service",
            "930b94f1a16f1d68038aa8794c163f09a3febbed6bf8c25329fc922241d0f64c",
            {"uid": 0, "gid": 2000, "mode": "0755", "selinux": "u:object_r:system_file:s0"},
        ),
        "etc/init/vendor.google.edgetpu_app_service@1.0-service.rc": (
            ROOT / "out/stage/raven-edgetpu-stock/system_ext/etc/init/vendor.google.edgetpu_app_service@1.0-service.rc",
            "8963b8d7da2cca37074f0cd93b4c370e3f75ec0d9df2dcf6cf29fb9448978fc2",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
        "etc/vintf/manifest/vendor.google.edgetpu_app_service@1.0-service.xml": (
            ROOT / "work/raven-stock-metadata/system_ext/etc/vintf/manifest/vendor.google.edgetpu_app_service@1.0-service.xml",
            "f42bb423e29af427f745222aa726b2c5a717844204cf018e2e947d73a8a0a478",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_file:s0"},
        ),
        "lib64/com.google.edgetpu_app_service-V3-ndk.so": (
            ROOT / "out/stage/raven-edgetpu-stock/system_ext/lib64/com.google.edgetpu_app_service-V3-ndk.so",
            "40513a60b76290c7ccca05d2b79dbae15764616357f60dfbfe80f1d7e768acf4",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_lib_file:s0"},
        ),
        "lib64/com.google.edgetpu_vendor_service-V2-ndk.so": (
            ROOT / "out/stage/raven-edgetpu-stock/system_ext/lib64/com.google.edgetpu_vendor_service-V2-ndk.so",
            "7e9237baa1c809bf3026b979d7b53797f7462d8e7f8b7e10ab7299223883d76f",
            {"uid": 0, "gid": 0, "mode": "0644", "selinux": "u:object_r:system_lib_file:s0"},
        ),
    }
    sys_src = ROOT / "out/repacked/system-raven-slim-bringup-v2.img"
    free_now = budget["free"] - (sys_src.stat().st_size - budget["sizes"]["system"])
    res_se = run_incremental(
        sysext_src,
        sysext_dst,
        sysext_rep,
        "0a9c9157c22623c046810200fda0cf281a32db5bca921dde133b30dab3aa584d",
        {},
        sysext_added,
        free_now,
    )
    free_after_se = free_now - res_se["appended_bytes"]

    # 2. system with services.jar v7 (if-lez 1440p<->1080p) + pixel_tap_to_wake.rc (uhid group)
    sys_dst = ROOT / "out/repacked/system-raven-slim-bringup-v3.img"
    sys_rep = ROOT / "reports/bringup/slim-v1/bringup-v3/image"
    sys_replaced = {
        "system/framework/services.jar": (
            ROOT / "out/framework/raven-services-v7/services.jar",
            "1dbddcc4c3bb0c543be436b6940735d241edb42702438e392ce003c6368775ea",
            "6868d3d5c95a2be809d5ced2192e75ac6d9092bd83a03eb647e3c8447270e600",
        ),
        "system/etc/init/pixel_tap_to_wake.rc": (
            ROOT / "out/patches/raven-tap-to-wake-v1/pixel_tap_to_wake.rc",
            "1bac25464901c4c88b3c4dcb72c8a0dbcc302b5034271bc63f5c91d0359d86ab",
            "4117f9c4a8067c6de772a5a6f057544d19bce7fd76faee677dc3231b648846bd",
        ),
    }
    run_incremental(
        sys_src,
        sys_dst,
        sys_rep,
        "ed9a7a0810aaf8be3b62488bf43bfd72bbfe27344a10d516d5c827fe1193b9f1",
        sys_replaced,
        {},
        free_after_se,
    )


if __name__ == "__main__":
    main()
