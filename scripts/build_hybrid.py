#!/usr/bin/env python3
"""Stage GT-N7000 One UI 1.1 hybrid /system tree and package TWRP flashable zip."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE_ROOTFS = os.path.join(ROOT, "base/rootfs")
BASE_ZIP_DIR = os.path.join(ROOT, "base/zip")
DONOR_SYS = os.path.join(ROOT, "donor/extracted/system")
DONOR_UPDATER = os.path.join(ROOT, "donor/extracted/META-INF/com/google/android/updater-script")
SHIM_OUT = os.path.join(ROOT, "shims/out")
ARMV8_EMU_KO = os.path.join(ROOT, "patches/armv8_emu/armv8_emu.ko")
N7000_FLASH_KO = os.path.join(ROOT, "patches/flash_drv/n7000_flash.ko")
PATCHED_LIBMALI = os.path.join(ROOT, "patches/mali_fix/libMali.so")
PATCHED_SERVICES_JAR = os.path.join(ROOT, "patches/sigspoof/services.jar")
MICROG_DIR = os.path.join(ROOT, "patches/microg")
AURORA_DIR = os.path.join(ROOT, "patches/aurora")
FONTS_DIR = os.path.join(ROOT, "patches/fonts/static")
HYBRID_SYS = os.path.join(ROOT, "work/hybrid_system")
REPACKED_BOOT = os.path.join(ROOT, "work/boot.img")
OUT_ZIP = os.path.join(ROOT, "out/oneui11-n7000-m3.zip")

DONOR_FINGERPRINT = "samsung/j7y17ltexxm/j7y17lte:9/PPR1.180610.011/J730FMXXU5CSEE:user/release-keys"

PRUNE_PATHS = [
    # Incompatible / ja3gxx-specific
    "vendor",
    "xbin/busybox",
    "etc/init/cpu_tuning.rc",
    "bin/tune_cpu.sh",
    "etc/init/firstboot_aot.rc",
    "bin/firstboot_aot.sh",
    "priv-app/Ja3gMtpService",
    "app/AudioWorkaround",
    "app/FFFFFFFF000000000000000000000001.drbin",
    "app/mcRegistry",
    # Non-essential bloat (keep minimal GMS: GmsCore, Phonesky, GSF, SyncAdapters; keep ThemeStore, Wallpapers, Weather, VoiceNote, Finder, VideoTrimmer)
    "saiv",
    "app/SBrowser_9.0_Removable",
    "app/Music2",
    "app/SPrintSpooler",
    "app/STalkback",
    "app/TuiService",
    "app/sveservice",
    "app/ChromeCustomizations",
    "app/BasicDreams",
    "app/PhotoTable",
    "app/EasterEgg",
    "app/GooglePrintRecommendationService",
    "priv-app/GoogleBackupTransport",
    "priv-app/GoogleFeedback",
    "priv-app/GoogleOneTimeInitializer",
    "priv-app/GooglePartnerSetup",
    "priv-app/GoogleRestore",
    "priv-app/GoogleServicesFramework",
    "priv-app/GmsCore",
    "priv-app/Phonesky",
    "priv-app/SetupWizard",
    "priv-app/AndroidPlatformServices",
    "priv-app/SamsungCloudClient",
    "priv-app/GalaxyApps_OPEN",
    "priv-app/SamsungAccount_Star",
    "priv-app/AuthFramework",
    "priv-app/SmartManager_v6_DeviceSecurity",
    "priv-app/StoryService",
    "priv-app/MediaLearningPlatform",
    "priv-app/CMHProvider",
    "priv-app/ANTRadioService",
    # Heavy background daemons / NFC (not on GT-N7000)
    "priv-app/SamsungExperienceService",
    "priv-app/SamsungDeviceHealthManagerService",
    "priv-app/PreloadInstaller",
    "priv-app/SVCAgent",
    "priv-app/ContextProvider",
    "priv-app/IpsGeofence",
    "priv-app/NSFusedLocation_v3.5",
    "priv-app/NSDSWebApp",
    "priv-app/NetworkDiagnostic",
    "priv-app/OmaCP",
    "priv-app/Turbo",
    "priv-app/ConfigUpdater",
    "priv-app/StatementService",
    "priv-app/SmartCallProvider",
    "app/NfcNci",
    "app/SecureElement",
    "app/SLocation",
    "app/SCPMClient_N",
    "app/Personalization",
    "app/WifiGuider",
    "app/TetheringAutomation",
    "app/EmergencyModeService",
    "app/EmergencyLauncher",
    "app/EmergencyProvider",
    "app/DAAgent",
    "app/DRParser",
    "app/BCService",
    "app/bootagent",
    "app/BuiltInPrintService",
    "app/Traceur",
    "app/Omc",
    # Unused donor Exynos 5410 legacy HALs in /system/lib/hw/
    "lib/hw/hwcomposer.exynos5.so",
    "lib/hw/audio.primary.universal5410.so",
    "lib/hw/keystore.exynos5.so",
    "lib/hw/memtrack.exynos5.so",
    "lib/hw/power.universal5410.so",
]

KEEP_T9DB = {"en_gb", "en_us", "ru"}

BASE_COPY_FILES = [
    # Core Bionic / dynamic linker (Cortex-A9 native)
    "bin/linker",
    "bin/linker_asan",
    "lib/libc.so",
    "lib/libm.so",
    "lib/libdl.so",
    # Core logging & C++ runtime (keep consistent donor logd + netd + libsysutils.so with libnetd_sec_shim.so)
    "lib/liblog.so",
    "lib/libc++.so",
    "lib/libbase.so",
    # Mali-400 EGL/GLES & SurfaceFlinger (Cortex-A9 native)
    "bin/surfaceflinger",
    "lib/libsurfaceflinger.so",
    "lib/liblayers_proto.so",
    "lib/libtimestats_proto.so",
    "lib/libui.so",
    "lib/libEGL.so",
    "lib/libGLESv1_CM.so",
    "lib/libGLESv2.so",
    "lib/libGLESv3.so",
    "lib/libvulkan.so",
    "lib/libMali.so",
    "lib/libUMP.so",
    # Core daemons (0-lost-symbol Cortex-A9 native)
    "bin/servicemanager",
    "bin/hwservicemanager",
    "bin/crash_dump32",
    "bin/debuggerd",
    "bin/tombstoned",
    "bin/healthd",
    "bin/bootstat",
    "bin/sh",
    "bin/toybox",
    # CPU-heavy pure AOSP libraries (0-lost-symbol Cortex-A9 native, avoids trap overhead)
    "lib/libz.so",
    "lib/libpng.so",
    "lib/libjpeg.so",
    "lib/libexpat.so",
    "lib/libpcre2.so",
    "lib/liblzma.so",
    "lib/liblz4.so",
    "lib/libharfbuzz_ng.so",
    "lib/libft2.so",
    "lib/libminikin.so",
    "lib/libicuuc.so",
    "lib/libicui18n.so",
    "lib/libprotobuf-cpp-lite.so",
    "lib/libprotobuf-cpp-full.so",
    "lib/libhidlbase.so",
    "lib/libhidltransport.so",
    "lib/libhwbinder.so",
    # Exynos 4210 / n7000 hardware libraries & configs
    "lib/libSEC_OMX_Core.so",
    "lib/libSEC_OMX_Resourcemanager.so",
    "lib/libfimc.so",
    "lib/libfimg.so",
    "lib/hw/hwcomposer.exynos4.so",
    "lib/libhwconverter.so",
    "lib/libs5pjpeg.so",
    "lib/libsecion.so",
    "lib/libdmitry.so",
    "lib/libstlport.so",
    "lib/libfactoryutil.so",
    "lib/libomission_avoidance.so",
    "lib/vendor.lineage.trust@1.0.so",
    "bin/gpsd",
    "etc/gps.xml",
    "compatibility_matrix.xml",
    "etc/init/lineage-adb.rc",
    "etc/init/lineage-livedisplay.rc",
]

# Donor Samsung HIDL services wrapping legacy libhardware HALs (health, sec-light, power, gnss, keymaster, wifi supplicant, RIL)
DONOR_VENDOR_HAL_FILES = [
    "vendor/bin/hw/android.hardware.health@2.0-service.samsung",
    "vendor/etc/init/android.hardware.health@2.0-service.samsung.rc",
    "vendor/bin/hw/vendor.samsung.hardware.light@2.0-service",
    "vendor/lib/hw/vendor.samsung.hardware.light@2.0-impl.so",
    "vendor/etc/init/vendor.samsung.hardware.light@2.0-service.rc",
    "vendor/bin/hw/android.hardware.power@1.0-service",
    "vendor/lib/hw/android.hardware.power@1.0-impl.so",
    "vendor/etc/init/android.hardware.power@1.0-service.rc",
    # Stage 4A: Samsung Wi-Fi supplicant (ISupplicantExt), GNSS hwbinder wrapper, Keymaster 3.0
    "vendor/bin/hw/wpa_supplicant",
    "vendor/lib/libsecpkcs11_engine.so",
    "vendor/lib/libucsengine.so",
    "vendor/lib/vendor.samsung.frameworks.ucm.wifi@1.0.so",
    "vendor/bin/hw/android.hardware.gnss@1.0-service.exynos5410",
    "vendor/etc/init/android.hardware.gnss@1.0-service.exynos5410.rc",
    "vendor/bin/hw/android.hardware.keymaster@3.0-service",
    "vendor/etc/init/android.hardware.keymaster@3.0-service.rc",
    "vendor/bin/hw/android.hardware.vibrator@1.0-service",
    "vendor/etc/init/android.hardware.vibrator@1.0-service.rc",
    # Stage 4B: Samsung Radio 1.2 / secbridge / sechook RIL wrapper (loads base libsecril-shim.so -> XMM6260)
    "vendor/lib/libril.so",
    "vendor/lib/vendor.samsung.hardware.radio@1.2_vendor.so",
    "vendor/lib/vendor.samsung.hardware.radio.secbridge@1.0_vendor.so",
    "vendor/lib/vendor.samsung.hardware.radio.sechook@1.0_vendor.so",
    # Audio policy XML includes required by Android 9 Samsung audioserver
    "vendor/etc/a2dp_audio_policy_configuration.xml",
    "vendor/etc/r_submix_audio_policy_configuration.xml",
    "vendor/etc/usb_audio_policy_configuration.xml",
    "vendor/etc/default_volume_tables.xml",
    "vendor/lib/hw/android.hardware.memtrack@1.0-impl.so",
]

VENDOR_MANIFEST_EXTRA_HALS = """    <hal format="hidl">
        <name>android.hardware.audio</name>
        <transport arch="32">passthrough</transport>
        <version>2.0</version>
        <interface>
            <name>IDevicesFactory</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.audio.effect</name>
        <transport arch="32">passthrough</transport>
        <version>2.0</version>
        <interface>
            <name>IEffectsFactory</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.configstore</name>
        <transport>hwbinder</transport>
        <version>1.1</version>
        <interface>
            <name>ISurfaceFlingerConfigs</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.gnss</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>IGnss</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.keymaster</name>
        <transport>hwbinder</transport>
        <version>3.0</version>
        <interface>
            <name>IKeymasterDevice</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.media.omx</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>IOmx</name>
            <instance>default</instance>
        </interface>
        <interface>
            <name>IOmxStore</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.health</name>
        <transport>hwbinder</transport>
        <version>2.0</version>
        <interface>
            <name>IHealth</name>
            <instance>backup</instance>
            <instance>default</instance>
            <instance>exthealth</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>vendor.samsung.hardware.exthealth</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>IExtHealth</name>
            <instance>exthealth</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.light</name>
        <transport>hwbinder</transport>
        <version>2.0</version>
        <interface>
            <name>ILight</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>vendor.samsung.hardware.light</name>
        <transport>hwbinder</transport>
        <version>2.0</version>
        <interface>
            <name>ISecLight</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.power</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>IPower</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>vendor.samsung.hardware.wifi.supplicant</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>ISupplicantExt</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.radio</name>
        <transport>hwbinder</transport>
        <version>1.2</version>
        <interface>
            <name>IRadio</name>
            <instance>slot1</instance>
        </interface>
        <interface>
            <name>ISap</name>
            <instance>slot1</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>vendor.samsung.hardware.radio</name>
        <transport>hwbinder</transport>
        <version>1.2</version>
        <interface>
            <name>IRadio</name>
            <instance>slot1</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>vendor.samsung.hardware.radio.secbridge</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>ISecBridge</name>
            <instance>slot1</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>vendor.samsung.hardware.radio.sechook</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>IOemHook</name>
            <instance>slot1</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.vibrator</name>
        <transport>hwbinder</transport>
        <version>1.0</version>
        <interface>
            <name>IVibrator</name>
            <instance>default</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.camera.provider</name>
        <transport arch="32">passthrough</transport>
        <version>2.4</version>
        <interface>
            <name>ICameraProvider</name>
            <instance>legacy/0</instance>
        </interface>
    </hal>
    <hal format="hidl">
        <name>android.hardware.memtrack</name>
        <transport arch="32">passthrough</transport>
        <version>1.0</version>
        <interface>
            <name>IMemtrack</name>
            <instance>default</instance>
        </interface>
    </hal>
"""

N7000_POSTBOOT_SH = """#!/system/bin/sh
# One-time first-boot defaults (animations 0.5x, haptic/touchkey LED, Device Care & EasyMode widget disabled by default)
# Core AOT 'speed' compilation now runs synchronously before UI startup via PackageManagerService.performDexOptUpgrade().
if [ "$(getprop sys.boot_completed)" = "1" ] && [ ! -f /data/system/.n7000_tuned ]; then
    settings put global window_animation_scale 0.5 >/dev/null 2>&1
    settings put global transition_animation_scale 0.5 >/dev/null 2>&1
    settings put global animator_duration_scale 0.5 >/dev/null 2>&1
    settings put system haptic_feedback_enabled 1 >/dev/null 2>&1
    settings put system button_key_light 1500 >/dev/null 2>&1
    pm disable-user --user 0 com.samsung.android.lool >/dev/null 2>&1
    pm disable-user --user 0 com.sec.android.widgetapp.easymodecontactswidget >/dev/null 2>&1
    touch /data/system/.n7000_tuned 2>/dev/null
fi
"""

INIT_SAMSUNG_N7000_RC = """# One UI 1.1 data directory, 1 GB RAM LMK/zRAM, eMMC ROW scheduler, and first-boot tuning for GT-N7000

service n7000_postboot /system/bin/n7000_postboot.sh
    class late_start
    user root
    group root
    seclabel u:r:init:s0
    oneshot
    disabled

on boot
    exec - root root -- /sbin/busybox_dbg insmod /system/vendor/lib/modules/n7000_flash.ko
    chown system camera /sys/class/camera/flash/rear_flash
    chmod 0664 /sys/class/camera/flash/rear_flash
    write /proc/sys/vm/swappiness 100
    write /proc/sys/vm/page-cluster 0
    write /sys/module/lowmemorykiller/parameters/minfree 2048,4096,6144,8192,12288,16384
    write /sys/power/pm_async 0
    write /sys/block/mmcblk0/queue/scheduler row

on property:sys.boot_completed=1
    stop oneui_bootlog
    write /proc/sys/vm/swappiness 100
    write /proc/sys/vm/page-cluster 0
    write /sys/module/lowmemorykiller/parameters/minfree 2048,4096,6144,8192,12288,16384
    write /sys/power/pm_async 0
    write /sys/block/mmcblk0/queue/scheduler row
    write /sys/block/mmcblk0/queue/read_ahead_kb 128
    write /sys/devices/system/cpu/cpufreq/pegasusq/up_threshold 70
    write /sys/devices/system/cpu/cpufreq/pegasusq/freq_step 30
    write /sys/devices/system/cpu/cpufreq/pegasusq/io_is_busy 1
    write /sys/devices/system/cpu/cpufreq/pegasusq/cpu_up_rate 5
    start n7000_postboot

on post-fs-data
    mkdir /data/log 0775 system log
    chown system log /data/log
    chmod 0775 /data/log
    mkdir /data/anr 0775 system system
    chown system system /data/anr
    chmod 0775 /data/anr
    restorecon /data/log
    restorecon /data/anr

    mkdir /data/system/databases 0775 system system
    chown system system /data/system/databases
    chmod 0775 /data/system/databases

    mkdir /data/data/.drm 0775 drm system
    chown drm system /data/data/.drm
    chmod 0775 /data/data/.drm
    mkdir /data/data/.drm/.playready 0775 drm system
    chown drm system /data/data/.drm/.playready
    chmod 0775 /data/data/.drm/.playready

    mkdir /data/security 0700 system system

    mkdir /data/DownFilters 0775 system system
    mkdir /data/DownFilters/Lib 0775 system system
    mkdir /data/DownFilters/Lib64 0775 system system

    mkdir /efs/bluetooth 0775 radio system
    chown radio system /efs/bluetooth
    chmod 0775 /efs/bluetooth
"""

N7000_BUILD_PROP_OVERRIDES = [
    ("ro.build.display.id", "OneUI-1.1-n7000-m2"),
    ("ro.product.model", "GT-N7000"),
    ("ro.product.brand", "samsung"),
    ("ro.product.name", "GT-N7000"),
    ("ro.product.device", "GT-N7000"),
    ("ro.build.product", "GT-N7000"),
    ("ro.lineage.device", "n7000"),
    ("ro.display.series", "Galaxy Note"),
    ("ro.hardware.chipname", "exynos4210"),
    ("ro.arch", "exynos4210"),
    ("ro.sf.lcd_density", "320"),
    ("ro.opengles.version", "131072"),
    ("ro.egl.destroy_after_detach", "true"),
    ("ro.bq.gpu_to_cpu_unsupported", "1"),
    ("debug.hwui.render_dirty_regions", "false"),
    ("debug.hwui.use_buffer_age", "false"),
    ("debug.hwui.renderer", "opengl"),
    ("ro.zygote.disable_gl_preload", "true"),
    ("config.disable_atlas", "true"),
    ("ro.config.low_ram", "false"),
    ("ro.treble.enabled", "false"),
    ("persist.media.treble_omx", "false"),
    ("debug.stagefright.ccodec", "0"),
    ("media.stagefright.legacyencoder", "true"),
    ("media.stagefright.less-secure", "true"),
    ("camera2.portability.force_api", "1"),
    ("dalvik.vm.isa.arm.variant", "cortex-a9"),
    ("dalvik.vm.isa.arm.features", "default"),
    ("dalvik.vm.heapgrowthlimit", "96m"),
    ("dalvik.vm.heapsize", "256m"),
    ("dalvik.vm.boot-dex2oat-threads", "2"),
    ("dalvik.vm.dex2oat-threads", "2"),
    ("dalvik.vm.dex2oat-Xmx", "256m"),
    ("dalvik.vm.dex2oat-minidebuginfo", "false"),
    ("pm.dexopt.first-boot", "quicken"),
    ("pm.dexopt.boot", "quicken"),
    ("ro.config.dha_lmk_scale", "0.35"),
    ("ro.config.dha_cached_max", "6"),
    ("ro.config.dha_empty_max", "8"),
    ("ro.config.dha_empty_init", "8"),
    ("ro.sys.fw.bg_apps_limit", "16"),
    ("ro.lmk.critical_upgrade", "true"),
    ("ro.lmk.upgrade_pressure", "40"),
    ("ro.lmk.downgrade_pressure", "60"),
    ("ro.lmk.kill_heaviest_task", "false"),
    ("ro.lmk.medium", "700"),
    ("rild.libpath", "/vendor/lib/libsecril-n7000.so"),
    ("rild.libargs", "-d /dev/ttyS0"),
    ("ro.telephony.ril_class", "SamsungExynosRIL"),
    ("ro.ril.samsung_nextgen_modem", "false"),
    ("ro.ril.needs_videocall_field", "false"),
    ("ro.ril.telephony.mqanelements", "6"),
    ("ro.ril.telephony.nstrings", "4"),
    ("mobiledata.interfaces", "pdp0,gprs,ppp0,rmnet0,rmnet1"),
    ("wifi.interface", "wlan0"),
    ("storage.support.sdcard", "1"),
    ("ro.storage.support.sdcard", "1"),
    ("ro.secure", "0"),
    ("ro.adb.secure", "0"),
    ("ro.debuggable", "1"),
    ("ro.control_privapp_permissions", "log"),
    ("persist.sys.usb.config", "mtp,adb"),
    ("persist.service.adb.enable", "1"),
    ("persist.service.debuggable", "1"),
    ("ro.config.knox", "0"),
    ("ro.config.tima", "0"),
    ("ro.security.vaultkeeper.feature", "0"),
    ("ro.securestorage.support", "false"),
    ("ro.config.dmverity", "false"),
    ("ro.config.kap", "false"),
    ("boot.fps", "25"),
    ("shutdown.fps", "25"),
]

FLOATING_FEATURE_PATCHES = {
    "SEC_FLOATING_FEATURE_SETTINGS_CONFIG_BRAND_NAME": "Galaxy Note",
    "SEC_FLOATING_FEATURE_SETTINGS_CONFIG_BATTERY_CAPACITY": "2500 mAh",
    "SEC_FLOATING_FEATURE_SETTINGS_CONFIG_FCC_ID": "A3LGTN7000",
    "SEC_FLOATING_FEATURE_LAUNCHER_CONFIG_ANIMATION_TYPE": "LowEnd",
    "SEC_FLOATING_FEATURE_COMMON_SUPPORT_AOD_LOCK_SHARE_INFO": "FALSE",
    "SEC_FLOATING_FEATURE_KNOX_SUPPORT_LEGACY_CCM": "FALSE",
    "SEC_FLOATING_FEATURE_COMMON_SUPPORT_BIXBYVISION": "FALSE",
    "SEC_FLOATING_FEATURE_COMMON_SUPPORT_SVOICE": "FALSE",
    "SEC_FLOATING_FEATURE_CONTEXTSERVICE_ENABLE_SURVEY_MODE": "FALSE",
}


def remove_path(path: str) -> None:
    if os.path.islink(path) or os.path.isfile(path):
        os.unlink(path)
    elif os.path.isdir(path):
        shutil.rmtree(path)


def copy_entry(src: str, dst: str) -> None:
    """Copy a file or symlink preserving symlink targets."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.islink(dst) or os.path.exists(dst):
        remove_path(dst)
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)
    else:
        shutil.copy2(src, dst)


def copy_tree_replace(src_dir: str, dst_dir: str) -> None:
    remove_path(dst_dir)
    shutil.copytree(src_dir, dst_dir, symlinks=True)


def copy_tree_overlay(src_dir: str, dst_dir: str) -> None:
    os.makedirs(dst_dir, exist_ok=True)
    for root, dirs, files in os.walk(src_dir, followlinks=False):
        rel = os.path.relpath(root, src_dir)
        out_root = dst_dir if rel == "." else os.path.join(dst_dir, rel)
        os.makedirs(out_root, exist_ok=True)
        for d in dirs:
            os.makedirs(os.path.join(out_root, d), exist_ok=True)
        for f in files:
            copy_entry(os.path.join(root, f), os.path.join(out_root, f))


def build_prop_content(donor_prop_path: str) -> str:
    raw = open(donor_prop_path, "r", encoding="utf-8", errors="replace").read()
    marker = "# === GT-I9500 (ja3gxx) Hybrid One UI 1.1 v1 ==="
    if marker in raw:
        raw = raw.split(marker, 1)[0]

    override_map = dict(N7000_BUILD_PROP_OVERRIDES)
    out_lines: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            key = s.split("=", 1)[0].strip()
            if key in override_map:
                continue
        out_lines.append(line)

    out_lines.append("")
    out_lines.append("# === GT-N7000 (n7000) Hybrid One UI 1.1 Milestone 1 ===")
    for k, v in N7000_BUILD_PROP_OVERRIDES:
        out_lines.append(f"{k}={v}")
    return "\n".join(out_lines) + "\n"


def patch_floating_feature(xml_path: str) -> None:
    text = open(xml_path, "r", encoding="utf-8", errors="replace").read()
    for tag, val in FLOATING_FEATURE_PATCHES.items():
        pattern = re.compile(rf"(<{tag}>)([^<]*)(</{tag}>)")
        if not pattern.search(text):
            raise RuntimeError(f"Missing floating_feature tag: {tag}")
        text = pattern.sub(rf"\g<1>{val}\g<3>", text, count=1)
    with open(xml_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def shorten_symlink_target(target: str, link_abs: str) -> str:
    """Keep all ext4 symlink targets < 59 bytes (fast inline symlinks) for Linux 3.0.101 compatibility."""
    if len(target) >= 59 and target.startswith("/system/") and link_abs.startswith("/system/"):
        rel_target = os.path.relpath(target, os.path.dirname(link_abs)).replace("\\", "/")
        if len(rel_target) < len(target):
            target = rel_target
    if len(target) >= 59:
        raise RuntimeError(f"Symlink target >= 59 bytes risks ext4 slow-symlink corruption: {link_abs} -> {target}")
    return target


def materialize_donor_symlinks(hybrid_sys: str) -> int:
    """Create donor symlinks from donor updater-script inside hybrid_sys (filtering pruned paths)."""
    script_text = open(DONOR_UPDATER, "r", encoding="utf-8", errors="replace").read()
    symlink_re = re.compile(r'symlink\("([^"]+)",\s*"([^"]+)"\);')
    created = 0

    for target, link_abs in symlink_re.findall(script_text):
        if not link_abs.startswith("/system/"):
            continue
        rel = link_abs[len("/system/") :]
        if rel.startswith("vendor/"):
            continue

        # Skip app/priv-app symlinks whose app directory was pruned.
        parts = rel.split("/")
        if len(parts) >= 2 and parts[0] in ("app", "priv-app"):
            if not os.path.isdir(os.path.join(hybrid_sys, parts[0], parts[1])):
                continue

        # Ensure target exists for relative/absolute targets inside /system.
        if target.startswith("/system/"):
            target_check = os.path.join(hybrid_sys, target[len("/system/") :])
        else:
            target_check = os.path.join(hybrid_sys, os.path.dirname(rel), target)
        if not os.path.exists(target_check) and not os.path.islink(target_check):
            continue

        target = shorten_symlink_target(target, link_abs)

        dst = os.path.join(hybrid_sys, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.islink(dst) or os.path.exists(dst):
            # Do not overwrite base files we explicitly copied (e.g. linker_asan symlink already matches).
            if os.path.islink(dst):
                continue
            remove_path(dst)
        os.symlink(target, dst)
        created += 1
    return created


def patch_vendor_manifest(manifest_path: str) -> None:
    text = open(manifest_path, "r", encoding="utf-8", errors="replace").read()
    if "</manifest>" not in text:
        raise RuntimeError(f"Missing </manifest> in {manifest_path}")
    if "vendor.samsung.hardware.exthealth" not in text:
        text = text.replace("</manifest>", VENDOR_MANIFEST_EXTRA_HALS + "</manifest>", 1)
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def patch_vendor_build_prop(vendor_prop_path: str) -> None:
    text = open(vendor_prop_path, "r", encoding="utf-8", errors="replace").read()
    out_lines: list[str] = []
    replaced = False
    for line in text.splitlines():
        if line.startswith("ro.vendor.build.fingerprint="):
            out_lines.append(f"ro.vendor.build.fingerprint={DONOR_FINGERPRINT}")
            replaced = True
        else:
            out_lines.append(line)
    if not replaced:
        out_lines.append(f"ro.vendor.build.fingerprint={DONOR_FINGERPRINT}")
    with open(vendor_prop_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines) + "\n")


def patch_vendor_hal_rcs(hybrid_sys: str) -> None:
    # Ensure health & power HAL rc files declare HIDL interfaces for hwservicemanager lazy/restart lookups.
    health_rc = os.path.join(hybrid_sys, "vendor/etc/init/android.hardware.health@2.0-service.samsung.rc")
    htext = open(health_rc, "r", encoding="utf-8", errors="replace").read()
    if "interface android.hardware.health@2.0::IHealth" not in htext:
        htext = htext.replace(
            "    class hal\n",
            "    interface android.hardware.health@2.0::IHealth default\n"
            "    interface android.hardware.health@2.0::IHealth exthealth\n"
            "    interface vendor.samsung.hardware.exthealth@1.0::IExtHealth exthealth\n"
            "    class hal\n",
            1,
        )
        with open(health_rc, "w", encoding="utf-8", newline="\n") as f:
            f.write(htext)

    power_rc = os.path.join(hybrid_sys, "vendor/etc/init/android.hardware.power@1.0-service.rc")
    ptext = open(power_rc, "r", encoding="utf-8", errors="replace").read()
    if "interface android.hardware.power@1.0::IPower" not in ptext:
        ptext = ptext.replace(
            "    class hal\n",
            "    interface android.hardware.power@1.0::IPower default\n"
            "    class hal\n",
            1,
        )
        with open(power_rc, "w", encoding="utf-8", newline="\n") as f:
            f.write(ptext)


    gnss_rc = os.path.join(hybrid_sys, "vendor/etc/init/android.hardware.gnss@1.0-service.exynos5410.rc")
    gtext = open(gnss_rc, "r", encoding="utf-8", errors="replace").read()
    if "interface android.hardware.gnss@1.0::IGnss" not in gtext:
        gtext = gtext.replace(
            "    class hal\n",
            "    interface android.hardware.gnss@1.0::IGnss default\n"
            "    class hal\n",
            1,
        )
        with open(gnss_rc, "w", encoding="utf-8", newline="\n") as f:
            f.write(gtext)

    km_rc = os.path.join(hybrid_sys, "vendor/etc/init/android.hardware.keymaster@3.0-service.rc")
    ktext = open(km_rc, "r", encoding="utf-8", errors="replace").read()
    if "interface android.hardware.keymaster@3.0::IKeymasterDevice" not in ktext:
        ktext = ktext.replace(
            "    class early_hal\n",
            "    interface android.hardware.keymaster@3.0::IKeymasterDevice default\n"
            "    class early_hal\n",
            1,
        )
        with open(km_rc, "w", encoding="utf-8", newline="\n") as f:
            f.write(ktext)

    vib_rc = os.path.join(hybrid_sys, "vendor/etc/init/android.hardware.vibrator@1.0-service.rc")
    vtext = open(vib_rc, "r", encoding="utf-8", errors="replace").read()
    if "interface android.hardware.vibrator@1.0::IVibrator" not in vtext:
        vtext = vtext.replace(
            "    class hal\n",
            "    interface android.hardware.vibrator@1.0::IVibrator default\n"
            "    class hal\n",
            1,
        )
        with open(vib_rc, "w", encoding="utf-8", newline="\n") as f:
            f.write(vtext)


def stage_hybrid() -> int:
    print(f"Staging hybrid_system from {DONOR_SYS} -> {HYBRID_SYS}...")
    remove_path(HYBRID_SYS)
    shutil.copytree(DONOR_SYS, HYBRID_SYS, symlinks=True)

    # 1. Prune incompatible & Milestone 1 bloat paths.
    for rel in PRUNE_PATHS:
        remove_path(os.path.join(HYBRID_SYS, rel))

    t9_dir = os.path.join(HYBRID_SYS, "T9DB")
    if os.path.isdir(t9_dir):
        for entry in os.listdir(t9_dir):
            if entry not in KEEP_T9DB:
                remove_path(os.path.join(t9_dir, entry))

    # 2. Overlay base hardware, vendor, Bionic, graphics, and verified Cortex-A9 libraries.
    copy_tree_replace(os.path.join(BASE_ROOTFS, "vendor"), os.path.join(HYBRID_SYS, "vendor"))
    copy_tree_replace(os.path.join(BASE_ROOTFS, "lib/egl"), os.path.join(HYBRID_SYS, "lib/egl"))
    copy_tree_replace(os.path.join(BASE_ROOTFS, "cameradata"), os.path.join(HYBRID_SYS, "cameradata"))
    copy_tree_replace(os.path.join(BASE_ROOTFS, "etc/vintf"), os.path.join(HYBRID_SYS, "etc/vintf"))
    copy_tree_overlay(os.path.join(BASE_ROOTFS, "usr/keylayout"), os.path.join(HYBRID_SYS, "usr/keylayout"))
    copy_tree_overlay(os.path.join(BASE_ROOTFS, "usr/idc"), os.path.join(HYBRID_SYS, "usr/idc"))

    for rel in BASE_COPY_FILES:
        src = os.path.join(BASE_ROOTFS, rel)
        dst = os.path.join(HYBRID_SYS, rel)
        if not os.path.exists(src) and not os.path.islink(src):
            raise FileNotFoundError(f"Missing required base file: {src}")
        copy_entry(src, dst)

    # Overlay donor Samsung HIDL wrapper services (health@2.0, sec-light@2.0, power@1.0, gnss, keymaster, wpa_supplicant, RIL).
    for rel in DONOR_VENDOR_HAL_FILES:
        src = os.path.join(DONOR_SYS, rel)
        dst = os.path.join(HYBRID_SYS, rel)
        if not os.path.exists(src):
            raise FileNotFoundError(f"Missing required donor vendor HAL file: {src}")
        copy_entry(src, dst)
    patch_vendor_hal_rcs(HYBRID_SYS)

    # Wrap donor wpa_supplicant with libwpa_bcmdhd_fix.so (defers PTK install until after EAPOL 4/4 for BCM4330 bcmdhd).
    copy_entry(os.path.join(SHIM_OUT, "libwpa_bcmdhd_fix.so"), os.path.join(HYBRID_SYS, "vendor/lib/libwpa_bcmdhd_fix.so"))
    # Install custom GT-N7000 lights HAL (fixes Samsung ISecLight 0..255 backlight scale + cypress-touchkey LED).
    copy_entry(os.path.join(SHIM_OUT, "lights.smdk4210.so"), os.path.join(HYBRID_SYS, "vendor/lib/hw/lights.smdk4210.so"))
    # Install lightweight GT-N7000 memtrack HAL (eliminates system_server memtrack load error bursts).
    copy_entry(os.path.join(SHIM_OUT, "memtrack.smdk4210.so"), os.path.join(HYBRID_SYS, "vendor/lib/hw/memtrack.smdk4210.so"))
    # Install RIL OEM request filter wrapper (prevents 2012 libsec-ril.so SIGSEGV on Pie OEM SIM phonebook 10007..10011).
    copy_entry(os.path.join(SHIM_OUT, "libsecril-n7000.so"), os.path.join(HYBRID_SYS, "vendor/lib/libsecril-n7000.so"))
    # Install GT-N7000 audio_policy_configuration.xml (44100 Hz primary + Earpiece + Speaker + Headset + BT SCO).
    audio_xml = os.path.join(ROOT, "patches/audio/audio_policy_configuration.xml")
    copy_entry(audio_xml, os.path.join(HYBRID_SYS, "vendor/etc/audio_policy_configuration.xml"))
    copy_entry(audio_xml, os.path.join(HYBRID_SYS, "vendor/etc/audio_policy_configuration_sec.xml"))
    # Install base Exynos 4210 media_codecs*.xml into /vendor/etc/ (fixes OGG Vorbis ringtones/notifications + HW video codecs).
    for mc_file in (
        "media_codecs.xml",
        "media_codecs_google_audio.xml",
        "media_codecs_google_telephony.xml",
        "media_codecs_google_video.xml",
    ):
        copy_entry(os.path.join(BASE_ROOTFS, "etc", mc_file), os.path.join(HYBRID_SYS, "vendor/etc", mc_file))
    # Add classic GT-N7000 / GT-I9100 Over the Horizon 2011 ringtone
    oth_2011 = os.path.join(ROOT, "patches/audio/Over_the_Horizon_2011.ogg")
    if os.path.isfile(oth_2011):
        copy_entry(oth_2011, os.path.join(HYBRID_SYS, "media/audio/ringtones/Over_the_Horizon_2011.ogg"))
    wpa_bin = os.path.join(HYBRID_SYS, "vendor/bin/hw/wpa_supplicant")
    wpa_real = os.path.join(HYBRID_SYS, "vendor/bin/hw/wpa_supplicant.real")
    os.replace(wpa_bin, wpa_real)
    with open(wpa_bin, "w", encoding="utf-8", newline="\n") as f:
        f.write("#!/system/bin/sh\nexport LD_PRELOAD=/vendor/lib/libwpa_bcmdhd_fix.so\nexec /vendor/bin/hw/wpa_supplicant.real \"$@\"\n")
    os.chmod(wpa_bin, 0o755)

    # Install ARMv7VE/ARMv8-A32 kernel instruction emulator LKM (auto-loaded on post-fs by boot.img)
    # and MAX8997 5-level torch brightness LKM (auto-loaded on boot by init.samsung_n7000.rc).
    if not os.path.isfile(ARMV8_EMU_KO):
        raise FileNotFoundError(f"Missing compiled kernel module: {ARMV8_EMU_KO}")
    if not os.path.isfile(N7000_FLASH_KO):
        raise FileNotFoundError(f"Missing compiled kernel module: {N7000_FLASH_KO}")
    copy_entry(ARMV8_EMU_KO, os.path.join(HYBRID_SYS, "vendor/lib/modules/armv8_emu.ko"))
    copy_entry(N7000_FLASH_KO, os.path.join(HYBRID_SYS, "vendor/lib/modules/n7000_flash.ko"))

    # Patch vendor manifest & vendor fingerprint.
    patch_vendor_manifest(os.path.join(HYBRID_SYS, "vendor/manifest.xml"))
    patch_vendor_build_prop(os.path.join(HYBRID_SYS, "vendor/build.prop"))

    # Hardware feature XMLs from base/etc/permissions/ (excluding org.lineageos.*).
    base_perm_dir = os.path.join(BASE_ROOTFS, "etc/permissions")
    dst_perm_dir = os.path.join(HYBRID_SYS, "etc/permissions")
    for fn in sorted(os.listdir(base_perm_dir)):
        if fn.startswith("android.hardware.") and fn.endswith(".xml"):
            copy_entry(os.path.join(base_perm_dir, fn), os.path.join(dst_perm_dir, fn))

    # 3. Install libgui wrapper shim (libgu0.so + libgui.so), libnetd_sec_shim.so, and patched libMali.so (ColorFade NULL guard).
    copy_entry(os.path.join(SHIM_OUT, "libgu0.so"), os.path.join(HYBRID_SYS, "lib/libgu0.so"))
    copy_entry(os.path.join(SHIM_OUT, "libgui.so"), os.path.join(HYBRID_SYS, "lib/libgui.so"))
    copy_entry(os.path.join(SHIM_OUT, "libnetd_sec_shim.so"), os.path.join(HYBRID_SYS, "lib/libnetd_sec_shim.so"))
    netd_rc = os.path.join(HYBRID_SYS, "etc/init/netd.rc")
    ntext = open(netd_rc, "r", encoding="utf-8", errors="replace").read()
    if "LD_PRELOAD" not in ntext:
        ntext = ntext.replace(
            "service netd /system/bin/netd\n",
            "service netd /system/bin/netd\n    setenv LD_PRELOAD /system/lib/libnetd_sec_shim.so\n",
            1,
        )
        with open(netd_rc, "w", encoding="utf-8", newline="\n") as f:
            f.write(ntext)
    if not os.path.isfile(PATCHED_LIBMALI):
        raise FileNotFoundError(f"Missing patched libMali.so: {PATCHED_LIBMALI}")
    copy_entry(PATCHED_LIBMALI, os.path.join(HYBRID_SYS, "lib/libMali.so"))

    # 3b. Install signature-spoofing services.jar + microG GmsCore (hybrid with stock Phonesky).
    if not os.path.isfile(PATCHED_SERVICES_JAR):
        raise FileNotFoundError(f"Missing patched services.jar: {PATCHED_SERVICES_JAR}")
    copy_entry(PATCHED_SERVICES_JAR, os.path.join(HYBRID_SYS, "framework/services.jar"))
    for oat_ext in ("odex", "vdex", "art"):
        remove_path(os.path.join(HYBRID_SYS, f"framework/oat/arm/services.{oat_ext}"))

    microg_apk = os.path.join(MICROG_DIR, "GmsCore.apk")
    microg_libs = os.path.join(MICROG_DIR, "lib_arm")
    if not os.path.isfile(microg_apk):
        raise FileNotFoundError(f"Missing microG GmsCore.apk: {microg_apk}")
    copy_entry(microg_apk, os.path.join(HYBRID_SYS, "priv-app/GmsCore/GmsCore.apk"))
    if os.path.isdir(microg_libs):
        copy_tree_replace(microg_libs, os.path.join(HYBRID_SYS, "priv-app/GmsCore/lib/arm"))

    aurora_apk = os.path.join(AURORA_DIR, "AuroraStore.apk")
    aurora_libs = os.path.join(AURORA_DIR, "lib_arm")
    if not os.path.isfile(aurora_apk):
        raise FileNotFoundError(f"Missing AuroraStore.apk: {aurora_apk}")
    copy_entry(aurora_apk, os.path.join(HYBRID_SYS, "app/AuroraStore/AuroraStore.apk"))
    if os.path.isdir(aurora_libs):
        copy_tree_replace(aurora_libs, os.path.join(HYBRID_SYS, "app/AuroraStore/lib/arm"))

    # Install Aurora Services in priv-app for silent installs from Aurora Store
    aurora_svc_apk = os.path.join(AURORA_DIR, "AuroraServices.apk")
    aurora_svc_perm = os.path.join(AURORA_DIR, "privapp-permissions-com.aurora.services.xml")
    if os.path.isfile(aurora_svc_apk):
        copy_entry(aurora_svc_apk, os.path.join(HYBRID_SYS, "priv-app/AuroraServices/AuroraServices.apk"))
    if os.path.isfile(aurora_svc_perm):
        copy_entry(aurora_svc_perm, os.path.join(HYBRID_SYS, "etc/permissions/privapp-permissions-com.aurora.services.xml"))

    # Replace WebViewStub with Chromium 138.0.7204.63 ARM WebView (latest for Android 9 API 28)
    wv_stub = os.path.join(HYBRID_SYS, "app/WebViewStub")
    if os.path.isdir(wv_stub):
        shutil.rmtree(wv_stub)
    wv_apk = os.path.join(ROOT, "patches/webview/webview.apk")
    if os.path.isfile(wv_apk):
        copy_entry(wv_apk, os.path.join(HYBRID_SYS, "app/webview/webview.apk"))

    # Install jQuarks lightweight WebView browser
    jquarks_apk = os.path.join(ROOT, "patches/browser/jQuarks.apk")
    if os.path.isfile(jquarks_apk):
        copy_entry(jquarks_apk, os.path.join(HYBRID_SYS, "app/jQuarks/jQuarks.apk"))

    # Install F-Droid as system app
    fdroid_apk = os.path.join(ROOT, "patches/fdroid/FDroid.apk")
    fdroid_libs = os.path.join(ROOT, "patches/fdroid/lib_arm")
    if os.path.isfile(fdroid_apk):
        copy_entry(fdroid_apk, os.path.join(HYBRID_SYS, "app/FDroid/FDroid.apk"))
        if os.path.isdir(fdroid_libs):
            copy_tree_replace(fdroid_libs, os.path.join(HYBRID_SYS, "app/FDroid/lib/arm"))

    # Replace Galaxy J wallpaper-res.apk with Galaxy A9 (2018) One UI 1.0 wallpaper-res.apk
    wp_apk = os.path.join(ROOT, "patches/wallpapers/wallpaper-res.apk")
    if os.path.isfile(wp_apk):
        copy_entry(wp_apk, os.path.join(HYBRID_SYS, "priv-app/wallpaper-res/wallpaper-res.apk"))

    # Install One UI 6.1 Sans (static weights instantiated from OneUISans-VF.ttf) as default Roboto font family.
    if os.path.isdir(FONTS_DIR):
        copy_tree_overlay(FONTS_DIR, os.path.join(HYBRID_SYS, "fonts"))
    # Install PureBlack AMOLED RRO overlays (#080808 -> #000000 for all Samsung One UI apps & SystemUI).
    ovr_out = os.path.join(ROOT, "patches/overlays/out")
    if os.path.isdir(ovr_out):
        for ovr_apk in sorted(os.listdir(ovr_out)):
            if ovr_apk.startswith("N7000PureBlack") and ovr_apk.endswith(".apk"):
                copy_entry(os.path.join(ovr_out, ovr_apk), os.path.join(HYBRID_SYS, "vendor/overlay", ovr_apk))

    # 4. Write init.samsung_n7000.rc, n7000_postboot.sh, build.prop, and patch floating_feature.xml.
    with open(os.path.join(HYBRID_SYS, "etc/init/init.samsung_n7000.rc"), "w", encoding="utf-8", newline="\n") as f:
        f.write(INIT_SAMSUNG_N7000_RC)

    postboot_path = os.path.join(HYBRID_SYS, "bin/n7000_postboot.sh")
    with open(postboot_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(N7000_POSTBOOT_SH)
    os.chmod(postboot_path, 0o755)

    prop_text = build_prop_content(os.path.join(DONOR_SYS, "build.prop"))
    with open(os.path.join(HYBRID_SYS, "build.prop"), "w", encoding="utf-8", newline="\n") as f:
        f.write(prop_text)

    patch_floating_feature(os.path.join(HYBRID_SYS, "etc/floating_feature.xml"))

    # 5. Materialize donor symlinks (for check_elf.py and uniform zip packing).
    sym_count = materialize_donor_symlinks(HYBRID_SYS)

    # Verify required manifests and key files exist.
    for req in (
        "etc/vintf/manifest.xml",
        "vendor/manifest.xml",
        "vendor/lib/modules/armv8_emu.ko",
        "vendor/lib/modules/n7000_flash.ko",
        "vendor/bin/hw/android.hardware.health@2.0-service.samsung",
        "vendor/bin/hw/vendor.samsung.hardware.light@2.0-service",
        "vendor/lib/hw/vendor.samsung.hardware.light@2.0-impl.so",
        "vendor/bin/hw/android.hardware.power@1.0-service",
        "vendor/lib/hw/android.hardware.power@1.0-impl.so",
        "vendor/bin/hw/wpa_supplicant",
        "vendor/bin/hw/android.hardware.gnss@1.0-service.exynos5410",
        "vendor/lib/hw/android.hardware.gnss@1.0-impl.so",
        "vendor/bin/hw/android.hardware.keymaster@3.0-service",
        "vendor/lib/hw/android.hardware.memtrack@1.0-impl.so",
        "vendor/lib/hw/memtrack.smdk4210.so",
        "vendor/lib/libril.so",
        "vendor/lib/libsecril-shim.so",
        "bin/n7000_postboot.sh",
        "etc/init/samsung_overlays.rc",
        "etc/init/ril_serial.rc",
        "etc/init/init.samsung_n7000.rc",
        "usr/idc/sec_e-pen.idc",
        "lib/egl/libEGL_mali.so",
        "lib/hw/hwcomposer.exynos4.so",
        "lib/libgu0.so",
        "lib/libgui.so",
        "lib/libnetd_sec_shim.so",
        "priv-app/GmsCore/GmsCore.apk",
        "app/AuroraStore/AuroraStore.apk",
        "priv-app/ThemeStore/ThemeStore.apk",
    ):
        p = os.path.join(HYBRID_SYS, req)
        if not os.path.exists(p):
            raise FileNotFoundError(f"Post-stage verification missing: {p}")

    print(f"Staged {HYBRID_SYS} (materialized {sym_count} donor symlinks).")
    return 0


def generate_updater_script(symlinks: list[tuple[str, str]]) -> str:
    lines = [
        'ui_print("================================================");',
        'ui_print("  One UI 1.1 (Android 9) for GT-N7000 [M3]      ");',
        'ui_print("  Base: LOS 16.0 n7000 | Donor: ja3gxx v4.0     ");',
        'ui_print("  PureBlack AMOLED + microG/Aurora + All Fixes  ");',
        'ui_print("================================================");',
        'show_progress(0.10, 0);',
        'ui_print("Checking GT-N7000 partitions and /system size (>= 1500 MiB)...");',
        'run_program("/sbin/sh", "-c", "DEV=$(readlink -f /dev/block/platform/dw_mmc/by-name/FACTORYFS 2>/dev/null); [ -b \\"$DEV\\" ] && [ -b /dev/block/platform/dw_mmc/by-name/KERNEL ] || exit 2; SEC=$(blockdev --getsz \\"$DEV\\" 2>/dev/null || cat \\"/sys/class/block/${DEV##*/}/size\\" 2>/dev/null || echo 0); [ \\"$SEC\\" -ge 3072000 ] || exit 3") == "0" || abort("Error: FACTORYFS < 1500 MiB or device mismatch. Flash the 2G REPIT zip first!");',
        'ui_print("Formatting and mounting /system...");',
        'ifelse(is_mounted("/system"), unmount("/system"));',
        'format("ext4", "EMMC", "/dev/block/platform/dw_mmc/by-name/FACTORYFS", "0", "/system") || abort("Failed to format FACTORYFS");',
        'mount("ext4", "EMMC", "/dev/block/platform/dw_mmc/by-name/FACTORYFS", "/system", "") || abort("Failed to mount /system");',
        'show_progress(0.50, 0);',
        'ui_print("Extracting /system files...");',
        'package_extract_dir("system", "/system") || abort("Failed to extract /system");',
        'show_progress(0.20, 0);',
        'ui_print("Setting permissions and SELinux labels...");',
        'set_metadata_recursive("/system", "uid", 0, "gid", 0, "dmode", 0755, "fmode", 0644, "capabilities", 0x0, "selabel", "u:object_r:system_file:s0");',
        'set_metadata_recursive("/system/bin", "uid", 0, "gid", 2000, "dmode", 0755, "fmode", 0755, "capabilities", 0x0, "selabel", "u:object_r:system_file:s0");',
        'set_metadata_recursive("/system/xbin", "uid", 0, "gid", 2000, "dmode", 0755, "fmode", 0755, "capabilities", 0x0, "selabel", "u:object_r:system_file:s0");',
        'set_metadata_recursive("/system/vendor", "uid", 0, "gid", 0, "dmode", 0755, "fmode", 0644, "capabilities", 0x0, "selabel", "u:object_r:vendor_file:s0");',
        'set_metadata_recursive("/system/vendor/bin", "uid", 0, "gid", 2000, "dmode", 0755, "fmode", 0755, "capabilities", 0x0, "selabel", "u:object_r:vendor_file:s0");',
        'ui_print("Creating symlinks...");',
    ]

    for target, link_abs in sorted(symlinks, key=lambda x: x[1]):
        target = shorten_symlink_target(target, link_abs)
        lines.append(f'symlink("{target}", "{link_abs}");')

    lines.extend(
        [
            'ui_print("Applying capabilities...");',
            'run_program("/sbin/sh", "-c", "LD_LIBRARY_PATH=/system/lib /system/bin/setcap cap_setgid,cap_audit_control,cap_syslog+ep /system/bin/logd");',
            'run_program("/sbin/sh", "-c", "LD_LIBRARY_PATH=/system/lib /system/bin/setcap cap_syslog+ep /system/bin/bootstat");',
            'run_program("/sbin/sh", "-c", "LD_LIBRARY_PATH=/system/lib /system/bin/setcap cap_setgid,cap_setuid+ep /system/bin/run-as");',
            'run_program("/sbin/sh", "-c", "LD_LIBRARY_PATH=/system/lib /system/bin/setcap cap_sys_nice+ep /system/bin/surfaceflinger");',
            'show_progress(0.10, 0);',
            'ui_print("Flashing boot.img...");',
            'package_extract_file("boot.img", "/dev/block/platform/dw_mmc/by-name/KERNEL") || abort("Failed to flash boot.img");',
            'unmount("/system");',
            'set_progress(1.000000);',
            'ui_print("One UI 1.1 M1-v2 installation complete!");',
        ]
    )
    return "\n".join(lines) + "\n"


def pack_zip() -> int:
    if not os.path.isdir(HYBRID_SYS):
        raise FileNotFoundError(f"Missing staged tree: {HYBRID_SYS}")
    if not os.path.isfile(REPACKED_BOOT):
        raise FileNotFoundError(f"Missing repacked boot.img: {REPACKED_BOOT}")

    update_bin = os.path.join(BASE_ZIP_DIR, "META-INF/com/google/android/update-binary")
    if not os.path.isfile(update_bin):
        raise FileNotFoundError(f"Missing update-binary: {update_bin}")

    symlinks: list[tuple[str, str]] = []
    files_to_pack: list[tuple[str, str]] = []

    for root, dirs, files in os.walk(HYBRID_SYS, followlinks=False):
        dirs.sort()
        files.sort()
        # Handle symlinked directories if any
        real_dirs: list[str] = []
        for d in dirs:
            full_d = os.path.join(root, d)
            if os.path.islink(full_d):
                rel_d = os.path.relpath(full_d, HYBRID_SYS).replace("\\", "/")
                link_abs = f"/system/{rel_d}"
                symlinks.append((shorten_symlink_target(os.readlink(full_d), link_abs), link_abs))
            else:
                real_dirs.append(d)
        dirs[:] = real_dirs

        for fn in files:
            full_f = os.path.join(root, fn)
            rel_f = os.path.relpath(full_f, HYBRID_SYS).replace("\\", "/")
            if os.path.islink(full_f):
                link_abs = f"/system/{rel_f}"
                symlinks.append((shorten_symlink_target(os.readlink(full_f), link_abs), link_abs))
            else:
                files_to_pack.append((full_f, f"system/{rel_f}"))

    updater_script = generate_updater_script(symlinks)

    os.makedirs(os.path.dirname(OUT_ZIP), exist_ok=True)
    tmp_zip = OUT_ZIP + ".tmp"
    remove_path(tmp_zip)

    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as zf:
        zf.write(update_bin, "META-INF/com/google/android/update-binary")
        zf.writestr("META-INF/com/google/android/updater-script", updater_script.encode("utf-8"))
        zf.write(REPACKED_BOOT, "boot.img")
        for full_f, arc_name in files_to_pack:
            zf.write(full_f, arc_name)

    os.replace(tmp_zip, OUT_ZIP)
    print(
        f"Packed {OUT_ZIP}: {len(files_to_pack)} files, {len(symlinks)} symlinks, "
        f"size={os.path.getsize(OUT_ZIP) / (1024 * 1024):.2f} MiB"
    )
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Stage hybrid One UI 1.1 system and build TWRP zip.")
    parser.add_argument("--stage-only", action="store_true", help="Only stage work/hybrid_system")
    parser.add_argument("--pack-only", action="store_true", help="Only package out zip from work/hybrid_system")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.stage_only and args.pack_only:
        raise ValueError("Cannot combine --stage-only and --pack-only")
    if not args.pack_only:
        stage_hybrid()
    if not args.stage_only:
        pack_zip()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
