#!/system/bin/sh
# Sync Samsung ril.ICC_TYPE0 / ril.ICC_TYPE1 from gsm.sim.state so Samsung Settings
# (SecSimStatus / SecSimFeatureProviderImpl) detects active physical SIM and eSIM slots.
state="$(/system/bin/getprop gsm.sim.state)"
s0="${state%%,*}"
if [ "$state" = "$s0" ]; then
    s1=""
else
    s1="${state#*,}"
    s1="${s1%%,*}"
fi

is_present() {
    case "$1" in
        READY|LOADED|PIN_REQUIRED|PUK_REQUIRED|NETWORK_LOCKED|PERM_DISABLED|CARD_IO_ERROR|CARD_RESTRICTED)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

if is_present "$s0"; then
    /system/bin/setprop ril.ICC_TYPE0 2
else
    /system/bin/setprop ril.ICC_TYPE0 0
fi

if is_present "$s1"; then
    /system/bin/setprop ril.ICC_TYPE1 2
else
    /system/bin/setprop ril.ICC_TYPE1 0
fi
