#!/usr/bin/env python3
"""Generate PureBlack (#000000) static RRO overlays for all Samsung One UI 1.1 apps & SystemUI.

Replaces Samsung's #080808 Night Mode background color with true #000000 AMOLED black
(preserving alpha channel and resource qualifiers like values-night / values-night-v8)
while leaving cards (#171717/#252525) and third-party Material Design apps untouched.
"""

import glob
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DONOR_SYS = os.path.join(ROOT, "donor/extracted/system")
FW_RES = os.path.join(DONOR_SYS, "framework/framework-res.apk")
OVR_ROOT = os.path.join(ROOT, "patches/overlays")
BUILD_DIR = os.path.join(OVR_ROOT, "build")
OUT_DIR = os.path.join(OVR_ROOT, "out")


def _find_tool(env_key, candidates):
    v = os.environ.get(env_key)
    if v and os.path.exists(v):
        return v
    for c in candidates:
        if not c:
            continue
        if "*" in c:
            hits = sorted(glob.glob(c, recursive=True))
            if hits:
                return hits[-1]
        elif os.path.exists(c):
            return c
        else:
            w = shutil.which(c)
            if w:
                return w
    return candidates[-1]


SDK = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or ""
AAPT2 = _find_tool("AAPT2", [
    "aapt2",
    os.path.join(SDK, "build-tools/*/aapt2") if SDK else "",
    os.path.expanduser("~/Android/Sdk/build-tools/*/aapt2"),
])
JAVA = _find_tool("JAVA", ["java"])
APKSIGNER = _find_tool("APKSIGNER", [
    "apksigner",
    os.path.join(SDK, "build-tools/*/apksigner") if SDK else "",
    os.path.expanduser("~/Android/Sdk/build-tools/*/apksigner"),
])
APKSIGNER_JAR = os.environ.get("APKSIGNER_JAR")
TEST_PK8 = os.environ.get("TEST_PK8", os.path.join(OVR_ROOT, "build/testkey.pk8"))
TEST_X509 = os.environ.get("TEST_X509", os.path.join(OVR_ROOT, "build/testkey.x509.pem"))


def ensure_signing_keys():
    if os.path.isfile(TEST_PK8) and os.path.isfile(TEST_X509):
        return
    os.makedirs(os.path.dirname(TEST_PK8), exist_ok=True)
    tmp_key = TEST_PK8 + ".pem"
    subprocess.check_call([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", tmp_key, "-out", TEST_X509, "-days", "10000",
        "-subj", "/CN=n7000-oneui",
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.check_call([
        "openssl", "pkcs8", "-topk8", "-outform", "DER", "-nocrypt",
        "-in", tmp_key, "-out", TEST_PK8,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.remove(tmp_key)

ALLOWED_PREFIXES = (
    "com.samsung.",
    "com.sec.",
    "com.android.systemui",
    "com.android.settings",
)


def get_package_name(apk_path):
    try:
        out = subprocess.check_output(
            [AAPT2, "dump", "packagename", apk_path],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return out
    except Exception:
        return None


def dump_080808_colors(apk_path, framework_only=False):
    """Return dict: qualifier_str -> list of (name, '#aa000000')."""
    out = subprocess.check_output(
        [AAPT2, "dump", "resources", apk_path],
        text=True,
        errors="replace",
        stderr=subprocess.DEVNULL,
    )
    cur_name = None
    by_cfg = {}
    for line in out.splitlines():
        m = re.match(r"\s*resource 0x[0-9a-f]+ color/(\S+)", line)
        if m:
            cur_name = m.group(1)
            continue
        if cur_name and "#" in line:
            m2 = re.search(r"\(([^)]*)\)\s*#([0-9a-fA-F]{6,8})", line)
            if m2:
                cfg, val = m2.group(1).strip(), m2.group(2).lower()
                if len(val) == 6:
                    val = "ff" + val
                if framework_only:
                    # Only touch Samsung sem_/tw_ dark backgrounds, never AOSP Material colors
                    if cur_name in (
                        "sem_app_bar_bg_color_dark",
                        "sem_round_and_bgcolor_dark",
                        "sem_subtab_background_color_dark",
                        "tw_tab_background_color_dark",
                        "tw_global_action_bgcolor_dark",
                        "tw_global_action_bgcolor_dark_confirm",
                    ):
                        by_cfg.setdefault(cfg, {})[cur_name] = "#" + val[:2] + "000000"
                else:
                    if val[2:] == "080808":
                        by_cfg.setdefault(cfg, {})[cur_name] = "#" + val[:2] + "000000"
        elif re.match(r"\s*resource 0x", line):
            cur_name = None
    return by_cfg


def short_id(pkg):
    if pkg == "android":
        return "framework"
    if pkg == "com.android.settings":
        return "settings"
    if pkg == "com.android.systemui":
        return "systemui"
    # Sanitize package name into valid Android package suffix
    s = pkg
    for pref in ("com.samsung.android.app.", "com.samsung.android.", "com.samsung.",
                 "com.sec.android.app.", "com.sec.android.", "com.sec.", "com.android."):
        if s.startswith(pref):
            s = s[len(pref):]
            break
    s = re.sub(r"[^a-zA-Z0-9]+", "_", s).strip("_").lower()
    return s


def out_apk_name(pkg):
    if pkg == "android":
        return "N7000PureBlackFramework.apk"
    if pkg == "com.android.settings":
        return "N7000PureBlackSettings.apk"
    sid = short_id(pkg)
    camel = "".join(p.capitalize() for p in sid.split("_") if p)
    return f"N7000PureBlack{camel}.apk"


def build_overlay(target_pkg, by_cfg):
    sid = short_id(target_pkg)
    ovr_pkg = f"com.n7000.overlay.pureblack.{sid}"
    work = os.path.join(BUILD_DIR, sid)
    res_dir = os.path.join(work, "res")
    os.makedirs(res_dir, exist_ok=True)

    manifest_path = os.path.join(work, "AndroidManifest.xml")
    with open(manifest_path, "w") as f:
        f.write(
            f'<manifest xmlns:android="http://schemas.android.com/apk/res/android"\n'
            f'    package="{ovr_pkg}">\n'
            f'    <overlay android:targetPackage="{target_pkg}" '
            f'android:isStatic="true" android:priority="100" />\n'
            f'</manifest>\n'
        )

    for cfg, colors in sorted(by_cfg.items()):
        # Normalize qualifier directory name (e.g., "" -> "values", "night" -> "values-night")
        vdir = "values" if not cfg else f"values-{cfg}"
        dpath = os.path.join(res_dir, vdir)
        os.makedirs(dpath, exist_ok=True)
        with open(os.path.join(dpath, "colors.xml"), "w") as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>\n<resources>\n')
            for cname, cval in sorted(colors.items()):
                f.write(f'    <color name="{cname}">{cval}</color>\n')
            f.write('</resources>\n')

    if target_pkg == "android":
        xml_dir = os.path.join(res_dir, "xml")
        os.makedirs(xml_dir, exist_ok=True)
        with open(os.path.join(xml_dir, "config_webview_packages.xml"), "w") as f:
            f.write(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<webviewproviders>\n'
                '    <webviewprovider description="Android System WebView" '
                'packageName="com.android.webview" availableByDefault="true" />\n'
                '    <webviewprovider description="Google WebView" '
                'packageName="com.google.android.webview" availableByDefault="true" isFallback="true" />\n'
                '</webviewproviders>\n'
            )
        with open(os.path.join(xml_dir, "power_profile.xml"), "w") as f:
            f.write(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<device name="Android">\n'
                '    <item name="none">0</item>\n'
                '    <item name="screen.on">112</item>\n'
                '    <item name="screen.full">301</item>\n'
                '    <item name="bluetooth.active">32</item>\n'
                '    <item name="bluetooth.on">0.3</item>\n'
                '    <item name="wifi.on">0.3</item>\n'
                '    <item name="wifi.active">83</item>\n'
                '    <item name="wifi.scan">52</item>\n'
                '    <item name="dsp.audio">34</item>\n'
                '    <item name="dsp.video">265</item>\n'
                '    <item name="radio.active">242</item>\n'
                '    <item name="radio.scanning">82</item>\n'
                '    <item name="gps.on">50</item>\n'
                '    <array name="radio.on">\n'
                '        <value>2.7</value>\n'
                '        <value>3</value>\n'
                '    </array>\n'
                '    <array name="cpu.speeds">\n'
                '        <value>1400000</value>\n'
                '        <value>1200000</value>\n'
                '        <value>1000000</value>\n'
                '        <value>800000</value>\n'
                '        <value>500000</value>\n'
                '    </array>\n'
                '    <item name="cpu.idle">2</item>\n'
                '    <item name="cpu.awake">15</item>\n'
                '    <array name="cpu.active">\n'
                '        <value>758</value>\n'
                '        <value>577</value>\n'
                '        <value>408</value>\n'
                '        <value>249</value>\n'
                '        <value>148</value>\n'
                '    </array>\n'
                '    <item name="battery.capacity">2500</item>\n'
                '</device>\n'
            )

    res_zip = os.path.join(work, "res.zip")
    unsigned_apk = os.path.join(work, "unsigned.apk")
    signed_apk = os.path.join(OUT_DIR, out_apk_name(target_pkg))

    subprocess.check_call([AAPT2, "compile", "--dir", res_dir, "-o", res_zip])
    subprocess.check_call([
        AAPT2, "link",
        "-I", FW_RES,
        "--manifest", manifest_path,
        "-o", unsigned_apk,
        res_zip,
    ])
    ensure_signing_keys()
    sign_cmd = ([JAVA, "-jar", APKSIGNER_JAR] if APKSIGNER_JAR else [APKSIGNER]) + [
        "sign",
        "--v1-signing-enabled", "true",
        "--v2-signing-enabled", "true",
        "--key", TEST_PK8,
        "--cert", TEST_X509,
        "--out", signed_apk,
        unsigned_apk,
    ]
    subprocess.check_call(sign_cmd)
    # Remove .idsig (not used on Android 9)
    idsig = signed_apk + ".idsig"
    if os.path.exists(idsig):
        os.remove(idsig)
    return signed_apk


def main():
    if os.path.isdir(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)
    if os.path.isdir(OUT_DIR):
        shutil.rmtree(OUT_DIR)
    os.makedirs(BUILD_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)

    targets = [("android", FW_RES, True)]
    seen_pkgs = {"android"}

    for sub in ("priv-app", "app"):
        for apk in sorted(glob.glob(os.path.join(DONOR_SYS, sub, "*", "*.apk"))):
            pkg = get_package_name(apk)
            if not pkg or pkg in seen_pkgs:
                continue
            if not pkg.startswith(ALLOWED_PREFIXES):
                continue
            seen_pkgs.add(pkg)
            targets.append((pkg, apk, False))

    built = []
    for pkg, apk, is_fw in targets:
        try:
            by_cfg = dump_080808_colors(apk, framework_only=is_fw)
        except Exception:
            continue
        if not by_cfg:
            continue
        total_colors = sum(len(v) for v in by_cfg.values())
        out_apk = build_overlay(pkg, by_cfg)
        built.append((pkg, os.path.basename(out_apk), total_colors))
        print(f"  [OK] {os.path.basename(out_apk):42s} -> {pkg:40s} ({total_colors} colors)")

    print(f"\nBuilt {len(built)} PureBlack RRO overlays in {OUT_DIR}")


if __name__ == "__main__":
    main()
