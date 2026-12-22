#!/system/bin/sh
# Sync Pixel battery cycle count, manufacture date, and first-use date to /efs/FactoryApp for One UI Battery Information
if ! grep -q " /efs " /proc/mounts 2>/dev/null; then
    mount -t tmpfs -o mode=0755,uid=0,gid=0 tmpfs /efs
fi
mkdir -p /efs/FactoryApp
chmod 0755 /efs/FactoryApp

CC="$(cat /sys/class/power_supply/battery/cycle_count 2>/dev/null)"
if [ -n "$CC" ] && [ "$CC" -ge 0 ] 2>/dev/null; then
    echo $((CC * 100)) > /efs/FactoryApp/batt_discharge_level
    chmod 0644 /efs/FactoryApp/batt_discharge_level
fi

MD="$(cat /sys/class/power_supply/battery/manufacturing_date 2>/dev/null)"
if [ -n "$MD" ] && [ "$MD" -gt 1000000000 ] 2>/dev/null; then
    Y="$(date -u -d "@$MD" +%Y 2>/dev/null)"
    M="$(date -u -d "@$MD" +%m 2>/dev/null)"
    D="$(date -u -d "@$MD" +%d 2>/dev/null)"
    case "$Y" in
        2021) YC=R ;; 2022) YC=T ;; 2023) YC=W ;; 2024) YC=X ;; 2025) YC=Y ;;
        2026) YC=L ;; 2027) YC=P ;; 2028) YC=Q ;; 2029) YC=S ;; 2030) YC=Z ;;
        *) YC="" ;;
    esac
    case "$M" in
        01) MC=1 ;; 02) MC=2 ;; 03) MC=3 ;; 04) MC=4 ;; 05) MC=5 ;; 06) MC=6 ;;
        07) MC=7 ;; 08) MC=8 ;; 09) MC=9 ;; 10) MC=A ;; 11) MC=B ;; 12) MC=C ;;
        *) MC="" ;;
    esac
    if [ -n "$YC" ] && [ -n "$MC" ] && [ -n "$D" ]; then
        printf 'RAVENBATTERY000%s%s%s\n' "$YC" "$MC" "$D" > /efs/FactoryApp/HwParamBattQR
        chmod 0644 /efs/FactoryApp/HwParamBattQR
    fi
fi

FD="$(cat /sys/class/power_supply/battery/first_usage_date 2>/dev/null)"
if [ -n "$FD" ] && [ "$FD" -gt 1000000000 ] 2>/dev/null; then
    date -u -d "@$FD" +%Y%m%d > /efs/FactoryApp/batt_beginning_date 2>/dev/null
    chmod 0644 /efs/FactoryApp/batt_beginning_date 2>/dev/null
fi

chcon -R u:object_r:efs_file:s0 /efs 2>/dev/null || true
