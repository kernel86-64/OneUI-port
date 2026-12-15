#!/bin/sh
# Early boot diagnostic logger for GT-N7000 One UI bring-up.
# Runs via /sbin/busybox_dbg on post-fs before logd/surfaceflinger/zygote,
# with zero runtime dependency on /system until logcat socket becomes ready.

PATH="/sbin:/system/bin:/vendor/bin:/system/xbin:${PATH:-/bin:/usr/bin}"
export PATH

LOG_ROOT="${ONEUI_LOG_ROOT:-/cache/oneui_logs}"
SNAP_DELAYS="${ONEUI_SNAP_DELAYS:-3 5 7 15 30 60}"
SKIP_LOGCAT="${ONEUI_SKIP_LOGCAT:-0}"
BUSYBOX_BIN="/sbin/busybox_dbg"
MIN_CACHE_FREE_KB=15360
MAX_CRASH_FILES=10

bb() {
    if [ -x "$BUSYBOX_BIN" ]; then
        "$BUSYBOX_BIN" "$@"
    else
        "$@"
    fi
}

find_getprop() {
    if [ -x /system/bin/getprop ]; then
        echo "/system/bin/getprop"
    elif [ -x /vendor/bin/getprop ]; then
        echo "/vendor/bin/getprop"
    else
        command -v getprop 2>/dev/null || true
    fi
}

run_getprop() {
    gp="$(find_getprop)"
    if [ -n "$gp" ]; then
        "$gp" "$@" 2>/dev/null || true
    fi
}

free_kb_of() {
    bb df -k "$1" 2>/dev/null | bb awk '
        {
            for (i = 1; i <= NF; i++) {
                if ($i ~ /%$/ && i > 1) {
                    val = $(i - 1)
                }
            }
        }
        END {
            if (val ~ /^[0-9]+$/) print val; else print 0
        }'
}

is_dir_writable() {
    target="$1"
    bb mkdir -p "$target" 2>/dev/null || return 1
    probe="$target/.write_probe.$$"
    if ( : > "$probe" ) 2>/dev/null; then
        bb rm -f "$probe" 2>/dev/null || true
        return 0
    fi
    return 1
}

# Select writable log root (/cache/oneui_logs preferred; fallback to /data/local/tmp/oneui_logs).
if ! is_dir_writable "$LOG_ROOT"; then
    if [ "$LOG_ROOT" != "/data/local/tmp/oneui_logs" ] && is_dir_writable "/data/local/tmp/oneui_logs"; then
        LOG_ROOT="/data/local/tmp/oneui_logs"
    else
        exit 1
    fi
fi

# Rotate last 3 boot sessions: boot_prev2 <- boot_prev <- boot_curr.
bb rm -rf "$LOG_ROOT/boot_prev2" 2>/dev/null || true
if [ -d "$LOG_ROOT/boot_prev" ]; then
    bb mv "$LOG_ROOT/boot_prev" "$LOG_ROOT/boot_prev2" 2>/dev/null || true
fi
if [ -d "$LOG_ROOT/boot_curr" ]; then
    bb mv "$LOG_ROOT/boot_curr" "$LOG_ROOT/boot_prev" 2>/dev/null || true
fi

LOGDIR="$LOG_ROOT/boot_curr"
bb mkdir -p "$LOGDIR" 2>/dev/null || exit 1
bb chmod 0755 "$LOGDIR" 2>/dev/null || true

exec >>"$LOGDIR/script.log" 2>&1
echo "=== oneui_bootlog started at $(bb date 2>/dev/null || echo unknown) ==="
echo "LOGDIR=$LOGDIR SNAP_DELAYS='$SNAP_DELAYS' SKIP_LOGCAT=$SKIP_LOGCAT"

# 1. Immediate early captures (before zygote / surfaceflinger).
if [ -f /boot.txt ]; then
    bb cp /boot.txt "$LOGDIR/stage1_boot.txt" 2>/dev/null || true
fi

if [ -r /proc/last_kmsg ]; then
    bb cp /proc/last_kmsg "$LOGDIR/last_kmsg.log" 2>/dev/null || bb cat /proc/last_kmsg > "$LOGDIR/last_kmsg.log" 2>/dev/null || true
fi

# Non-destructive dmesg only (never read /proc/kmsg so logd does not lose kernel logs).
bb dmesg > "$LOGDIR/dmesg_early.log" 2>&1 || true

{
    echo "=== DATE ==="
    bb date 2>&1 || true
    echo "=== UNAME ==="
    bb uname -a 2>&1 || true
    echo "=== /proc/cmdline ==="
    bb cat /proc/cmdline 2>&1 || true
    echo "=== MOUNT ==="
    bb mount 2>&1 || true
    echo "=== DF -K ==="
    bb df -k 2>&1 || true
    echo "=== FREE ==="
    bb free 2>&1 || true
    echo "=== /proc/swaps ==="
    bb cat /proc/swaps 2>&1 || true
    echo "=== LS / /system /system/vendor /system/lib/egl ==="
    bb ls -la / /system /system/vendor /system/lib/egl 2>&1 || true
    echo "=== CLASSPATH / ENV ==="
    echo "BOOTCLASSPATH=${BOOTCLASSPATH:-unset}"
    echo "SYSTEMSERVERCLASSPATH=${SYSTEMSERVERCLASSPATH:-unset}"
    bb env 2>&1 || true
    echo "=== GETPROP ==="
    run_getprop
} > "$LOGDIR/env_snapshot.txt" 2>&1

bb sync 2>/dev/null || true

# 2. Background logcat watcher (capped at 4 x 2 MiB = 8 MiB).
LOGCAT_PID=""
if [ "$SKIP_LOGCAT" != "1" ]; then
    (
        waited=0
        while [ "$waited" -lt 90 ]; do
            if [ -x /system/bin/logcat ] && [ -S /dev/socket/logdr ]; then
                echo "[$(bb date 2>/dev/null)] starting logcat after ${waited}s" >> "$LOGDIR/script.log"
                exec /system/bin/logcat -b all -v threadtime -f "$LOGDIR/logcat.log" -r 2048 -n 4
            fi
            bb sleep 2
            waited=$((waited + 2))
        done
        echo "[$(bb date 2>/dev/null)] logcat timeout after ${waited}s (logcat=$([ -x /system/bin/logcat ] && echo ok || echo missing), logdr=$([ -S /dev/socket/logdr ] && echo ok || echo missing))" >> "$LOGDIR/watch.log"
    ) &
    LOGCAT_PID="$!"
fi

copy_crash_dir() {
    src_dir="$1"
    dst_dir="$2"
    [ -d "$src_dir" ] || return 0
    free_kb="$(free_kb_of "$LOGDIR")"
    if [ "${free_kb:-0}" -lt "$MIN_CACHE_FREE_KB" ]; then
        echo "  skip copy $src_dir: free_kb=${free_kb:-0} < ${MIN_CACHE_FREE_KB}" >> "$LOGDIR/watch.log"
        return 0
    fi
    bb mkdir -p "$dst_dir" 2>/dev/null || return 0
    count=0
    for f in "$src_dir"/*; do
        [ -f "$f" ] || continue
        base="${f##*/}"
        if [ ! -f "$dst_dir/$base" ]; then
            free_kb="$(free_kb_of "$LOGDIR")"
            [ "${free_kb:-0}" -lt "$MIN_CACHE_FREE_KB" ] && break
            bb cp "$f" "$dst_dir/$base" 2>/dev/null || true
        fi
        count=$((count + 1))
        [ "$count" -ge "$MAX_CRASH_FILES" ] && break
    done
}

# 3. Timed snapshots across boot bring-up.
elapsed=0
for delay in $SNAP_DELAYS; do
    if [ "$delay" -gt 0 ] 2>/dev/null; then
        bb sleep "$delay"
        elapsed=$((elapsed + delay))
    fi

    bb dmesg > "$LOGDIR/dmesg_latest.log" 2>&1 || true

    {
        echo ""
        echo "=================================================="
        echo "SNAPSHOT +${elapsed}s ($(bb date 2>/dev/null || echo unknown))"
        echo "uptime: $(bb cat /proc/uptime 2>/dev/null || echo unknown)"
        echo "sys.boot_completed=$(run_getprop sys.boot_completed)"
        echo "sys.usb.state=$(run_getprop sys.usb.state) sys.usb.config=$(run_getprop sys.usb.config)"
        echo "--- init.svc (core/graphics/media/ril) ---"
        run_getprop | bb grep -E '^\[init\.svc\.(surfaceflinger|zygote|adbd|servicemanager|hwservicemanager|vndservicemanager|logd|media|mediaserver|audioserver|cameraserver|ril-daemon|cpboot-daemon|wpa_supplicant|bootanim|healthd|vold|netd|installd|scs|sem_daemon)\]:' || true
        echo "--- all stopped/restarting services ---"
        run_getprop | bb grep '^\[init\.svc\.' | bb grep -v '\[running\]' || true
        echo "--- free ---"
        bb free 2>&1 || true
        echo "--- ps ---"
        if [ -x /system/bin/ps ]; then
            /system/bin/ps -A 2>&1 || bb ps 2>&1 || true
        else
            bb ps 2>&1 || true
        fi
        echo "--- tombstones & anr ---"
        bb ls -la /data/tombstones /data/anr 2>&1 || true
    } >> "$LOGDIR/watch.log" 2>&1

    copy_crash_dir "/data/tombstones" "$LOGDIR/tombstones"
    copy_crash_dir "/data/anr" "$LOGDIR/anr"

    bb sync 2>/dev/null || true
done

echo "=== oneui_bootlog snapshots complete at $(bb date 2>/dev/null || echo unknown) ==="
bb sync 2>/dev/null || true

# Keep parent alive while logcat watcher runs so Android init does not kill the process group.
if [ -n "$LOGCAT_PID" ]; then
    wait "$LOGCAT_PID" 2>/dev/null || true
fi
exit 0
