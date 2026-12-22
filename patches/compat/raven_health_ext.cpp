// Samsung ISehHealth AIDL extension shim for Pixel 6 Pro (raven) vendor.health-gs101.
// Intercepts AServiceManager_addService("android.hardware.health.IHealth/default")
// and attaches a VINTF-stable vendor.samsung.hardware.health.ISehHealth extension
// (One UI 9.5 / S947B V1 interface hash) backed by Pixel IHealth::getHealthInfo()
// plus live Wireless PowerShare status from Pixel p9221/p9412 rtx sysfs nodes.
#include <android/binder_ibinder.h>
#include <android/binder_parcel.h>
#include <android/binder_status.h>
#include <android/log.h>
#include <dlfcn.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern "C" {
void AIBinder_markVintfStability(AIBinder* binder);
binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance);
binder_status_t AServiceManager_addServiceWithFlags(
    AIBinder* binder, const char* instance, uint32_t flags);
}

namespace {

constexpr const char* kLogTag = "samsung_health_ext";
constexpr const char* kHealthInstance = "android.hardware.health.IHealth/default";
constexpr const char* kSehHealthDesc = "vendor.samsung.hardware.health.ISehHealth";
constexpr const char* kSehCallbackDesc = "vendor.samsung.hardware.health.ISehHealthInfoCallback";

// Verified S947BXXU6ZZKN vendor.samsung.hardware.health-V1-ndk.so interface hash
constexpr const char* kSehHealthHash = "c8d014c7bb950af538396f3e5a409c69b7b9335c";
constexpr int32_t kSehHealthVersion = 1;

constexpr const char* kRtxPath = "/sys/class/power_supply/wireless/device/rtx";
constexpr const char* kRtxConnectedPath = "/sys/class/power_supply/wireless/device/is_rtx_connected";
constexpr const char* kContaminantStatusPath =
    "/sys/devices/platform/10d50000.hsi2c/i2c-12/12-0025/contaminant_detection_status";

constexpr int32_t kTxEventEnabled = 0x1;
constexpr int32_t kTxEventRxConnected = 0x2;
constexpr int32_t kBattEventWaterInConnector = 0x1;

constexpr transaction_code_t kTxGetInterfaceVersion = 16777215;
constexpr transaction_code_t kTxGetInterfaceHash = 16777214;

constexpr transaction_code_t kSehTxRegisterCallback = FIRST_CALL_TRANSACTION + 0;
constexpr transaction_code_t kSehTxUnregisterCallback = FIRST_CALL_TRANSACTION + 1;
constexpr transaction_code_t kSehTxUpdate = FIRST_CALL_TRANSACTION + 2;
constexpr transaction_code_t kSehTxWriteEnableToParam = FIRST_CALL_TRANSACTION + 3;

constexpr transaction_code_t kSehCbTxUpdate = FIRST_CALL_TRANSACTION + 0;

// android.hardware.health.IHealth transactions (V5 AIDL)
constexpr transaction_code_t kAospTxUpdate = FIRST_CALL_TRANSACTION + 2;         // 3
constexpr transaction_code_t kAospTxGetHealthInfo = FIRST_CALL_TRANSACTION + 11; // 12

pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
AIBinder* g_pixel_health = nullptr;
AIBinder* g_seh_health = nullptr;
AIBinder* g_seh_cb = nullptr;
bool g_poll_started = false;

AIBinder_Class* g_seh_health_class = nullptr;
AIBinder_Class* g_seh_cb_class = nullptr;

struct SehInlineFields {
    int32_t current_now;
    int32_t battery_online;
    int32_t status;
    int32_t health;
    int32_t level;
    int32_t mv;
    int32_t temp;
    int32_t battery_event;
    int32_t tx_event;
    int32_t present;
    int32_t power_sharing_online;
};

SehInlineFields g_last_fields;
bool g_has_last_fields = false;

bool read_sysfs_trimmed(const char* path, char* buf, size_t len) {
    if (buf == nullptr || len < 2) {
        return false;
    }
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        buf[0] = '\0';
        return false;
    }
    ssize_t n = read(fd, buf, len - 1);
    close(fd);
    if (n <= 0) {
        buf[0] = '\0';
        return false;
    }
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r' ||
                     buf[n - 1] == ' ' || buf[n - 1] == '\t')) {
        buf[--n] = '\0';
    }
    return n > 0;
}

void read_powershare_state(int32_t* power_sharing_online, int32_t* tx_event) {
    char buf[64];
    bool tx_enabled = false;
    bool rx_connected = false;

    if (read_sysfs_trimmed(kRtxPath, buf, sizeof(buf))) {
        tx_enabled = (buf[0] == '1');
    }
    if (tx_enabled && read_sysfs_trimmed(kRtxConnectedPath, buf, sizeof(buf))) {
        if (strncmp(buf, "disconnect", 10) != 0 && strcmp(buf, "0") != 0 &&
            strcmp(buf, "false") != 0 && strcmp(buf, "none") != 0) {
            rx_connected = true;
        }
    }

    *power_sharing_online = tx_enabled ? 1 : 0;
    *tx_event = (tx_enabled ? kTxEventEnabled : 0) | (rx_connected ? kTxEventRxConnected : 0);
}

int32_t read_battery_event() {
    char buf[32];
    if (read_sysfs_trimmed(kContaminantStatusPath, buf, sizeof(buf))) {
        if (buf[0] == '1') {
            return kBattEventWaterInConnector;
        }
    }
    return 0;
}

SehInlineFields peek_health_fields(const AParcel* in, int32_t pos0, int32_t size) {
    SehInlineFields fields;
    memset(&fields, 0, sizeof(fields));
    fields.battery_online = 1;
    fields.level = -1;

    if (size >= 8) {
        AParcel* mutable_in = const_cast<AParcel*>(in);
        AParcel_setDataPosition(mutable_in, pos0);
        int32_t non_null = 0;
        int32_t psize = 0;
        if (AParcel_readInt32(in, &non_null) == STATUS_OK && non_null != 0 &&
            AParcel_readInt32(in, &psize) == STATUS_OK && psize >= 52) {
            bool ac = false, usb = false, wireless = false, dock = false, present = false;
            int32_t max_i = 0, max_v = 0, status = 0, health = 0;
            int32_t level = 0, mv = 0, temp = 0, cur_ua = 0;
            if (AParcel_readBool(in, &ac) == STATUS_OK &&
                AParcel_readBool(in, &usb) == STATUS_OK &&
                AParcel_readBool(in, &wireless) == STATUS_OK &&
                AParcel_readBool(in, &dock) == STATUS_OK &&
                AParcel_readInt32(in, &max_i) == STATUS_OK &&
                AParcel_readInt32(in, &max_v) == STATUS_OK &&
                AParcel_readInt32(in, &status) == STATUS_OK &&
                AParcel_readInt32(in, &health) == STATUS_OK &&
                AParcel_readBool(in, &present) == STATUS_OK &&
                AParcel_readInt32(in, &level) == STATUS_OK &&
                AParcel_readInt32(in, &mv) == STATUS_OK &&
                AParcel_readInt32(in, &temp) == STATUS_OK &&
                AParcel_readInt32(in, &cur_ua) == STATUS_OK) {
                // Pixel IHealth reports current in uA; Samsung SehHealthInfo expects mA.
                fields.current_now = cur_ua / 1000;
                fields.status = status;
                fields.health = health;
                fields.present = present ? 1 : 0;
                fields.level = level;
                fields.mv = mv;
                fields.temp = temp;
                if (ac) {
                    fields.battery_online = 3;
                } else if (usb) {
                    fields.battery_online = 4;
                } else if (wireless) {
                    fields.battery_online = 10;
                } else {
                    fields.battery_online = 1;
                }
            }
        }
        AParcel_setDataPosition(mutable_in, pos0);
    }

    read_powershare_state(&fields.power_sharing_online, &fields.tx_event);
    fields.battery_event = read_battery_event();
    return fields;
}

binder_status_t query_and_push_health(bool only_if_changed) {
    AIBinder* health_ref = nullptr;
    AIBinder* cb_ref = nullptr;
    pthread_mutex_lock(&g_lock);
    if (g_pixel_health != nullptr && g_seh_cb != nullptr) {
        health_ref = g_pixel_health;
        AIBinder_incStrong(health_ref);
        cb_ref = g_seh_cb;
        AIBinder_incStrong(cb_ref);
    }
    pthread_mutex_unlock(&g_lock);

    if (health_ref == nullptr || cb_ref == nullptr) {
        if (health_ref) AIBinder_decStrong(health_ref);
        if (cb_ref) AIBinder_decStrong(cb_ref);
        return STATUS_OK;
    }

    AParcel* in = nullptr;
    AParcel* hi_out = nullptr;
    binder_status_t st = AIBinder_prepareTransaction(health_ref, &in);
    if (st == STATUS_OK) {
        st = AIBinder_transact(health_ref, kAospTxGetHealthInfo, &in, &hi_out, 0);
    }
    AIBinder_decStrong(health_ref);

    if (st != STATUS_OK || hi_out == nullptr) {
        __android_log_print(ANDROID_LOG_WARN, kLogTag, "getHealthInfo() transact failed: %d", st);
        if (hi_out) AParcel_delete(hi_out);
        AIBinder_decStrong(cb_ref);
        return st == STATUS_OK ? STATUS_FAILED_TRANSACTION : st;
    }

    AStatus* reply_status = nullptr;
    st = AParcel_readStatusHeader(hi_out, &reply_status);
    bool reply_ok = (st == STATUS_OK && reply_status != nullptr && AStatus_isOk(reply_status));
    if (reply_status) AStatus_delete(reply_status);
    if (!reply_ok) {
        __android_log_print(ANDROID_LOG_WARN, kLogTag, "getHealthInfo() returned non-OK status");
        AParcel_delete(hi_out);
        AIBinder_decStrong(cb_ref);
        return STATUS_FAILED_TRANSACTION;
    }

    int32_t pos0 = AParcel_getDataPosition(hi_out);
    int32_t hi_bytes = AParcel_getDataSize(hi_out) - pos0;
    if (hi_bytes <= 0) {
        AParcel_delete(hi_out);
        AIBinder_decStrong(cb_ref);
        return STATUS_BAD_VALUE;
    }

    SehInlineFields inline_fields = peek_health_fields(hi_out, pos0, hi_bytes);
    bool tx_changed = false;
    bool water_changed = false;
    if (only_if_changed) {
        bool same = false;
        pthread_mutex_lock(&g_lock);
        if (g_has_last_fields && memcmp(&g_last_fields, &inline_fields, sizeof(inline_fields)) == 0) {
            same = true;
        } else {
            tx_changed = (!g_has_last_fields || g_last_fields.tx_event != inline_fields.tx_event);
            water_changed = (!g_has_last_fields || g_last_fields.battery_event != inline_fields.battery_event);
            g_last_fields = inline_fields;
            g_has_last_fields = true;
        }
        pthread_mutex_unlock(&g_lock);
        if (same) {
            AParcel_delete(hi_out);
            AIBinder_decStrong(cb_ref);
            return STATUS_OK;
        }
    } else {
        pthread_mutex_lock(&g_lock);
        tx_changed = (!g_has_last_fields || g_last_fields.tx_event != inline_fields.tx_event);
        water_changed = (!g_has_last_fields || g_last_fields.battery_event != inline_fields.battery_event);
        g_last_fields = inline_fields;
        g_has_last_fields = true;
        pthread_mutex_unlock(&g_lock);
    }

    if (tx_changed) {
        __android_log_print(ANDROID_LOG_INFO, kLogTag,
                            "PowerShare state: tx_event=0x%x online=%d",
                            inline_fields.tx_event, inline_fields.power_sharing_online);
    }
    if (water_changed) {
        __android_log_print(ANDROID_LOG_INFO, kLogTag,
                            "USB-C water state: battery_event=0x%x",
                            inline_fields.battery_event);
    }

    AParcel* out_cb = nullptr;
    st = AIBinder_prepareTransaction(cb_ref, &out_cb);
    if (st != STATUS_OK || out_cb == nullptr) {
        __android_log_print(ANDROID_LOG_ERROR, kLogTag,
                            "AIBinder_prepareTransaction(seh_cb) failed: %d", st);
        AParcel_delete(hi_out);
        AIBinder_decStrong(cb_ref);
        return st;
    }

    st = AParcel_writeInt32(out_cb, 1);
    int32_t seh_size_pos = AParcel_getDataPosition(out_cb);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, 0);
    if (st == STATUS_OK) st = AParcel_appendFrom(hi_out, out_cb, pos0, hi_bytes);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, inline_fields.current_now);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, inline_fields.battery_online);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, 0);
    if (st == STATUS_OK) st = AParcel_writeBool(out_cb, inline_fields.power_sharing_online != 0);
    if (st == STATUS_OK) st = AParcel_writeBool(out_cb, false);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, 0);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, inline_fields.battery_event);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, 0);
    if (st == STATUS_OK) st = AParcel_writeBool(out_cb, false);
    if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, inline_fields.tx_event);
    if (st == STATUS_OK) {
        int32_t end_pos = AParcel_getDataPosition(out_cb);
        st = AParcel_setDataPosition(out_cb, seh_size_pos);
        if (st == STATUS_OK) st = AParcel_writeInt32(out_cb, end_pos - seh_size_pos);
        if (st == STATUS_OK) st = AParcel_setDataPosition(out_cb, end_pos);
    }

    AParcel_delete(hi_out);

    if (st == STATUS_OK) {
        AParcel* reply = nullptr;
        st = AIBinder_transact(cb_ref, kSehCbTxUpdate, &out_cb, &reply, FLAG_ONEWAY);
        if (reply != nullptr) {
            AParcel_delete(reply);
        }
    } else {
        AParcel_delete(out_cb);
    }

    AIBinder_decStrong(cb_ref);
    return st;
}

void* health_poll_thread(void*) {
    while (true) {
        usleep(500000);
        query_and_push_health(true);
    }
    return nullptr;
}

void* noop_on_create(void* args) { return args; }
void noop_on_destroy(void*) {}

binder_status_t seh_cb_on_transact(AIBinder*, transaction_code_t, const AParcel*, AParcel*) {
    return STATUS_UNKNOWN_TRANSACTION;
}

binder_status_t call_pixel_health_update() {
    AIBinder* ref = nullptr;
    pthread_mutex_lock(&g_lock);
    if (g_pixel_health != nullptr) {
        ref = g_pixel_health;
        AIBinder_incStrong(ref);
    }
    pthread_mutex_unlock(&g_lock);
    if (ref == nullptr) return STATUS_UNEXPECTED_NULL;

    AParcel* in = nullptr;
    AParcel* out = nullptr;
    binder_status_t st = AIBinder_prepareTransaction(ref, &in);
    if (st == STATUS_OK) {
        st = AIBinder_transact(ref, kAospTxUpdate, &in, &out, 0);
    }
    AIBinder_decStrong(ref);
    if (out != nullptr) AParcel_delete(out);
    return st;
}

binder_status_t write_ok_status(AParcel* out) {
    AStatus* ok = AStatus_newOk();
    binder_status_t st = AParcel_writeStatusHeader(out, ok);
    AStatus_delete(ok);
    return st;
}

binder_status_t seh_health_on_transact(
    AIBinder*, transaction_code_t code, const AParcel* in, AParcel* out) {
    if (code == kTxGetInterfaceVersion) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) st = AParcel_writeInt32(out, kSehHealthVersion);
        return st;
    }
    if (code == kTxGetInterfaceHash) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) {
            st = AParcel_writeString(
                out, kSehHealthHash, static_cast<int32_t>(strlen(kSehHealthHash)));
        }
        return st;
    }

    if (code == kSehTxRegisterCallback) {
        AIBinder* cb = nullptr;
        binder_status_t st = AParcel_readStrongBinder(in, &cb);
        if (st != STATUS_OK) return st;
        if (cb != nullptr && !AIBinder_associateClass(cb, g_seh_cb_class)) {
            __android_log_print(ANDROID_LOG_WARN, kLogTag,
                                "AIBinder_associateClass(seh_cb) failed");
            AIBinder_decStrong(cb);
            return STATUS_BAD_TYPE;
        }
        bool start_poller = false;
        pthread_mutex_lock(&g_lock);
        if (g_seh_cb != nullptr) {
            AIBinder_decStrong(g_seh_cb);
        }
        g_seh_cb = cb;
        g_has_last_fields = false;
        if (!g_poll_started) {
            g_poll_started = true;
            start_poller = true;
        }
        pthread_mutex_unlock(&g_lock);

        if (start_poller) {
            pthread_t tid;
            if (pthread_create(&tid, nullptr, health_poll_thread, nullptr) == 0) {
                pthread_detach(tid);
            }
        }
        binder_status_t push_st = query_and_push_health(false);
        __android_log_print(ANDROID_LOG_INFO, kLogTag,
                            "Registered ISehHealthInfoCallback, initial push status=%d", push_st);
        return write_ok_status(out);
    }

    if (code == kSehTxUnregisterCallback) {
        AIBinder* cb = nullptr;
        binder_status_t st = AParcel_readStrongBinder(in, &cb);
        if (st != STATUS_OK) return st;
        pthread_mutex_lock(&g_lock);
        if (g_seh_cb == cb && g_seh_cb != nullptr) {
            AIBinder_decStrong(g_seh_cb);
            g_seh_cb = nullptr;
        }
        pthread_mutex_unlock(&g_lock);
        if (cb != nullptr) AIBinder_decStrong(cb);
        return write_ok_status(out);
    }

    if (code == kSehTxUpdate) {
        call_pixel_health_update();
        binder_status_t push_st = query_and_push_health(false);
        __android_log_print(ANDROID_LOG_DEBUG, kLogTag,
                            "Forwarded ISehHealth::update() -> push status=%d", push_st);
        return write_ok_status(out);
    }

    if (code == kSehTxWriteEnableToParam) {
        int32_t offset = 0;
        bool enable = false;
        AParcel_readInt32(in, &offset);
        AParcel_readBool(in, &enable);
        return write_ok_status(out);
    }

    return STATUS_UNKNOWN_TRANSACTION;
}

void attach_extension_if_health(AIBinder* binder, const char* instance) {
    if (binder == nullptr || instance == nullptr || strcmp(instance, kHealthInstance) != 0) {
        return;
    }
    pthread_mutex_lock(&g_lock);
    if (g_seh_health_class == nullptr) {
        g_seh_health_class = AIBinder_Class_define(
            kSehHealthDesc, noop_on_create, noop_on_destroy, seh_health_on_transact);
        g_seh_cb_class = AIBinder_Class_define(
            kSehCallbackDesc, noop_on_create, noop_on_destroy, seh_cb_on_transact);
    }
    if (g_pixel_health != nullptr) {
        AIBinder_decStrong(g_pixel_health);
    }
    g_pixel_health = binder;
    AIBinder_incStrong(g_pixel_health);

    if (g_seh_health != nullptr) {
        AIBinder_decStrong(g_seh_health);
    }
    g_seh_health = AIBinder_new(g_seh_health_class, nullptr);
    AIBinder_markVintfStability(g_seh_health);
    AIBinder* seh_ref = g_seh_health;
    AIBinder_incStrong(seh_ref);
    pthread_mutex_unlock(&g_lock);

    binder_status_t st = AIBinder_setExtension(binder, seh_ref);
    __android_log_print(ANDROID_LOG_INFO, kLogTag,
                        "Attached ISehHealth extension to %s: status=%d", instance, st);
    AIBinder_decStrong(seh_ref);
}

void* resolve_real_symbol(const char* name) {
    void* handle = dlopen("libbinder_ndk.so", RTLD_NOLOAD | RTLD_LOCAL);
    if (handle != nullptr) {
        if (void* sym = dlsym(handle, name)) {
            return sym;
        }
    }
    return dlsym(RTLD_NEXT, name);
}

}  // namespace

extern "C" binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance) {
    using AddServiceFn = binder_status_t (*)(AIBinder*, const char*);
    static AddServiceFn real_fn = nullptr;
    if (real_fn == nullptr) {
        real_fn = reinterpret_cast<AddServiceFn>(resolve_real_symbol("AServiceManager_addService"));
    }
    if (real_fn == nullptr) {
        __android_log_print(ANDROID_LOG_ERROR, kLogTag, "Failed to resolve real AServiceManager_addService");
        return STATUS_UNKNOWN_ERROR;
    }
    attach_extension_if_health(binder, instance);
    return real_fn(binder, instance);
}

extern "C" binder_status_t AServiceManager_addServiceWithFlags(
    AIBinder* binder, const char* instance, uint32_t flags) {
    using AddServiceFlagsFn = binder_status_t (*)(AIBinder*, const char*, uint32_t);
    static AddServiceFlagsFn real_fn = nullptr;
    if (real_fn == nullptr) {
        real_fn = reinterpret_cast<AddServiceFlagsFn>(
            resolve_real_symbol("AServiceManager_addServiceWithFlags"));
    }
    if (real_fn == nullptr) {
        __android_log_print(ANDROID_LOG_ERROR, kLogTag,
                            "Failed to resolve real AServiceManager_addServiceWithFlags");
        return STATUS_UNKNOWN_ERROR;
    }
    attach_extension_if_health(binder, instance);
    return real_fn(binder, instance, flags);
}
