#!/usr/bin/env python3
"""Download third-party APKs, Chromium 138 ARM WebView, and One UI 6.1 Sans font.

Populates:
  patches/microg/GmsCore.apk + lib_arm/*.so
  patches/aurora/AuroraStore.apk + lib_arm/*.so + AuroraServices.apk
  patches/fdroid/FDroid.apk + lib_arm/*.so
  patches/browser/jQuarks.apk
  patches/webview/webview.apk
  patches/fonts/OneUISans-VF.ttf + static/Roboto-*.ttf
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATCHES = os.path.join(ROOT, "patches")


def download(url: str, dst: str) -> None:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isfile(dst) and os.path.getsize(dst) > 1024:
        print(f"  [SKIP] {os.path.relpath(dst, ROOT)} (already exists)")
        return
    print(f"  [DL]   {os.path.relpath(dst, ROOT)} <- {url}")
    subprocess.check_call(["curl", "-fL", "--retry", "3", url, "-o", dst + ".tmp"])
    os.replace(dst + ".tmp", dst)


def extract_arm_libs(apk_path: str, lib_dir: str) -> None:
    os.makedirs(lib_dir, exist_ok=True)
    with zipfile.ZipFile(apk_path) as zf:
        for info in zf.infolist():
            if info.filename.startswith("lib/armeabi-v7a/") and info.filename.endswith(".so"):
                out = os.path.join(lib_dir, os.path.basename(info.filename))
                with zf.open(info) as src, open(out, "wb") as dst:
                    dst.write(src.read())


def fetch_chromium_138_webview(dst: str) -> None:
    if os.path.isfile(dst) and os.path.getsize(dst) > 10_000_000:
        print(f"  [SKIP] {os.path.relpath(dst, ROOT)} (already exists)")
        return
    print("  [LFS]  Resolving LineageOS Chromium WebView 138.0.7204.63 (arm)...")
    lfs_url = "https://review.lineageos.org/LineageOS/android_external_chromium-webview_prebuilt_arm.git/info/lfs/objects/batch"
    payload = json.dumps({
        "operation": "download",
        "transfers": ["basic"],
        "objects": [{
            "oid": "b7268786318f404bdad53eaaec889619ff30100b935541a9e393e32efed3cf11",
            "size": 90257078,
        }],
    }).encode()
    req = urllib.request.Request(
        lfs_url,
        data=payload,
        headers={
            "Accept": "application/vnd.git-lfs+json",
            "Content-Type": "application/vnd.git-lfs+json",
        },
    )
    resp = json.loads(urllib.request.urlopen(req, timeout=20).read())
    dl_url = resp["objects"][0]["actions"]["download"]["href"]
    download(dl_url, dst)


def instantiate_oneui_sans(vf_path: str, static_dir: str) -> None:
    os.makedirs(static_dir, exist_ok=True)
    weights = {
        "Roboto-Thin.ttf": 100,
        "Roboto-Light.ttf": 300,
        "Roboto-Regular.ttf": 400,
        "Roboto-Medium.ttf": 500,
        "Roboto-Bold.ttf": 700,
        "Roboto-Black.ttf": 900,
    }
    if all(os.path.isfile(os.path.join(static_dir, name)) for name in weights):
        print("  [SKIP] patches/fonts/static/Roboto-*.ttf (already instantiated)")
        return
    try:
        from fontTools.ttLib import TTFont
        from fontTools.varLib import instancer
    except ImportError:
        print("  [WARN] python3-fonttools not installed; install via `pip install fonttools` to generate static Roboto-*.ttf")
        return
    print("  [FONT] Instantiating 6 static Android 9 weights from OneUISans-VF.ttf...")
    for fname, wght in weights.items():
        font = TTFont(vf_path)
        instancer.instantiateVariableFont(font, {"wght": wght}, inplace=True)
        font.save(os.path.join(static_dir, fname))


def main() -> int:
    # 1. microG GmsCore (latest GitHub release)
    gmscore = os.path.join(PATCHES, "microg/GmsCore.apk")
    if not os.path.isfile(gmscore):
        req = urllib.request.Request(
            "https://api.github.com/repos/microg/GmsCore/releases/latest",
            headers={"User-Agent": "n7000-oneui"},
        )
        rel = json.loads(urllib.request.urlopen(req, timeout=20).read())
        asset = next(
            a for a in rel["assets"]
            if a["name"].startswith("com.google.android.gms-") and a["name"].endswith(".apk") and "hw" not in a["name"]
        )
        download(asset["browser_download_url"], gmscore)
    extract_arm_libs(gmscore, os.path.join(PATCHES, "microg/lib_arm"))

    # 2. Aurora Store v4 (F-Droid)
    aurora = os.path.join(PATCHES, "aurora/AuroraStore.apk")
    download("https://f-droid.org/repo/com.aurora.store_76.apk", aurora)
    extract_arm_libs(aurora, os.path.join(PATCHES, "aurora/lib_arm"))

    # 3. Aurora Services v1.1.1 (GitLab)
    download(
        "https://gitlab.com/AuroraOSS/AuroraServices/uploads/c22e95975571e9db143567690777a56e/AuroraServices_v1.1.1.apk",
        os.path.join(PATCHES, "aurora/AuroraServices.apk"),
    )

    # 4. F-Droid
    fdroid = os.path.join(PATCHES, "fdroid/FDroid.apk")
    download("https://f-droid.org/F-Droid.apk", fdroid)
    extract_arm_libs(fdroid, os.path.join(PATCHES, "fdroid/lib_arm"))

    # 5. jQuarks browser (F-Droid)
    download("https://f-droid.org/repo/com.oF2pks.jquarks_24.apk", os.path.join(PATCHES, "browser/jQuarks.apk"))

    # 6. Chromium 138.0.7204.63 ARM WebView (last Chromium supporting Android 9 API 28)
    fetch_chromium_138_webview(os.path.join(PATCHES, "webview/webview.apk"))

    # 7. One UI 6.1 Sans VF -> 6 static Android 9 Roboto weights
    vf = os.path.join(PATCHES, "fonts/OneUISans-VF.ttf")
    download(
        "https://github.com/OneUI-Sans/OneUI-Sans/raw/main/OneUISans-VF.ttf",
        vf,
    )
    instantiate_oneui_sans(vf, os.path.join(PATCHES, "fonts/static"))

    print("All third-party dependencies fetched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
