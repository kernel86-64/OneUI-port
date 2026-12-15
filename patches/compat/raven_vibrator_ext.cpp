// Samsung ISehVibrator (V5) -> Pixel 6 Pro (cs40l25) IVibrator AIDL translator.
// Attaches to android.hardware.vibrator.IVibrator/default as a VINTF-stable
// vendor.samsung.hardware.vibrator.ISehVibrator extension and translates
// Samsung prebaked SEP haptic patterns (both crisp UI ticks and multi-pulse
// ringtone/notification patterns with repeat) into native cs40l25
// IVibrator::compose() primitives (up to 127 steps, instantly cancellable by
// base IVibrator::off()) and IVibrator::on()/perform().
#include <android/binder_ibinder.h>
#include <android/binder_parcel.h>
#include <android/binder_status.h>
#include <android/log.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>

extern "C" {
void AIBinder_markVintfStability(AIBinder* binder);
AStatus* AStatus_fromExceptionCode(binder_exception_t exception);
binder_status_t AServiceManager_addService(AIBinder* binder, const char* instance);
binder_status_t AServiceManager_addServiceWithFlags(
    AIBinder* binder, const char* instance, uint32_t flags);
}

namespace {

constexpr const char* kLogTag = "raven_vibrator_ext";
constexpr const char* kVibratorInstance = "android.hardware.vibrator.IVibrator/default";
constexpr const char* kSehVibratorDesc = "vendor.samsung.hardware.vibrator.ISehVibrator";
constexpr const char* kSehVibratorHash = "41c6b1795252a8a498c41ea9d7baed6192bd5eaa";
constexpr int32_t kSehVibratorVersion = 5;
constexpr int32_t kNumPrebakedPatterns = 120;
constexpr int32_t kMaxComposeSteps = 120;  // cs40l25 compositionSizeMax = 127

// Base android.hardware.vibrator.IVibrator transaction codes (verified against V5-ndk)
constexpr transaction_code_t kBaseTxOn = FIRST_CALL_TRANSACTION + 2;            // tx 3
constexpr transaction_code_t kBaseTxPerform = FIRST_CALL_TRANSACTION + 3;       // tx 4
constexpr transaction_code_t kBaseTxSetAmplitude = FIRST_CALL_TRANSACTION + 5;  // tx 6
constexpr transaction_code_t kBaseTxCompose = FIRST_CALL_TRANSACTION + 11;      // tx 12

// Samsung ISehVibrator V5 transaction codes (verified against V5-ndk)
constexpr transaction_code_t kSehTxSupportsAmplitudeControl = FIRST_CALL_TRANSACTION + 0;  // tx 1
constexpr transaction_code_t kSehTxSupportsPrebakedPattern = FIRST_CALL_TRANSACTION + 4;   // tx 5
constexpr transaction_code_t kSehTxSetAmplitude = FIRST_CALL_TRANSACTION + 7;              // tx 8
constexpr transaction_code_t kSehTxGetNumberOfPrebaked = FIRST_CALL_TRANSACTION + 11;      // tx 12
constexpr transaction_code_t kSehTxPerformPrebakedPattern = FIRST_CALL_TRANSACTION + 13;   // tx 14
constexpr transaction_code_t kSehTxGetAmplitudeList = FIRST_CALL_TRANSACTION + 14;         // tx 15
constexpr transaction_code_t kSehTxPerform = FIRST_CALL_TRANSACTION + 15;                  // tx 16

// Pixel cs40l25 CompositePrimitive IDs & actual durations:
// CLICK(11ms), THUD(300ms), SPIN(132ms), QUICK_RISE(150ms), SLOW_RISE(500ms),
// QUICK_FALL(101ms), LIGHT_TICK(5ms), LOW_TICK(12ms)
constexpr int32_t kPrimClick = 1;
constexpr int32_t kPrimThud = 2;
constexpr int32_t kPrimSpin = 3;
constexpr int32_t kPrimQuickRise = 4;
constexpr int32_t kPrimSlowRise = 5;
constexpr int32_t kPrimQuickFall = 6;
constexpr int32_t kPrimLightTick = 7;
constexpr int32_t kPrimLowTick = 8;

constexpr int32_t kRingAmplitudes[] = {0, 2000, 4000, 6000, 8000, 10000};
constexpr int32_t kTouchAmplitudes[] = {0, 3400, 4900, 6500, 8200, 10000};

constexpr transaction_code_t kTxGetInterfaceVersion = 16777215;
constexpr transaction_code_t kTxGetInterfaceHash = 16777214;

pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
AIBinder* g_base_vibrator = nullptr;
AIBinder_Class* g_seh_vib_class = nullptr;
AIBinder* g_seh_vib = nullptr;

struct PrimStep {
    int32_t delay_ms;
    int32_t primitive;
    float scale_mult;
};

void* noop_on_create(void* args) { return args; }
void noop_on_destroy(void*) {}

binder_status_t write_ok_status(AParcel* out) {
    AStatus* ok = AStatus_newOk();
    binder_status_t st = AParcel_writeStatusHeader(out, ok);
    AStatus_delete(ok);
    return st;
}

binder_status_t write_unsupported_status(AParcel* out) {
    AStatus* err = AStatus_fromExceptionCode(EX_UNSUPPORTED_OPERATION);
    binder_status_t st = AParcel_writeStatusHeader(out, err);
    AStatus_delete(err);
    return st;
}

AIBinder* acquire_base_vibrator() {
    pthread_mutex_lock(&g_lock);
    AIBinder* base = g_base_vibrator;
    if (base != nullptr) {
        AIBinder_incStrong(base);
    }
    pthread_mutex_unlock(&g_lock);
    return base;
}

bool is_bool_feature_query(transaction_code_t code) {
    const uint32_t offset = code - FIRST_CALL_TRANSACTION;
    switch (offset) {
        case 0:   // supportsAmplitudeControl (tx 1)
        case 1:   // supportsForceTouchAmplitudeControl (tx 2)
        case 2:   // supportsFrequencyControl (tx 3)
        case 3:   // supportsHapticEngine (tx 4)
        case 4:   // supportsPrebakedHapticPattern (tx 5)
        case 5:   // supportsFolderStatusSetting (tx 6)
        case 6:   // supportsEnhancedSamsungHapticPattern (tx 7)
        case 17:  // supportsFifoHapticEngine (tx 18)
        case 18:  // supportsHybridHapticEngine (tx 19)
        case 19:  // supportsEnhancedHybridHapticPattern (tx 20)
        case 22:  // supportsFolderTentModeStatusSetting (tx 23)
        case 24:  // supportsHasFeature (tx 25)
        case 25:  // hasFeature (tx 26)
            return true;
        default:
            return false;
    }
}

float clamp_scale(float v) {
    if (v < 0.08f) return 0.08f;
    if (v > 1.0f) return 1.0f;
    return v;
}

bool forward_base_amplitude(int32_t seh_amplitude) {
    AIBinder* base = acquire_base_vibrator();
    if (base == nullptr) return false;

    float scaled = 0.01f;
    if (seh_amplitude > 0) {
        scaled = static_cast<float>(seh_amplitude) / 10000.0f;
        if (scaled < 0.01f) scaled = 0.01f;
        if (scaled > 1.0f) scaled = 1.0f;
    }

    AParcel* fwd_in = nullptr;
    AParcel* fwd_out = nullptr;
    bool ok = false;
    if (AIBinder_prepareTransaction(base, &fwd_in) == STATUS_OK && fwd_in != nullptr) {
        if (AParcel_writeFloat(fwd_in, scaled) == STATUS_OK) {
            if (AIBinder_transact(base, kBaseTxSetAmplitude, &fwd_in, &fwd_out, 0) == STATUS_OK &&
                fwd_out != nullptr) {
                AStatus* fwd_st = nullptr;
                if (AParcel_readStatusHeader(fwd_out, &fwd_st) == STATUS_OK && fwd_st != nullptr) {
                    ok = AStatus_isOk(fwd_st);
                    AStatus_delete(fwd_st);
                }
            }
        } else {
            AParcel_delete(fwd_in);
        }
    }
    if (fwd_out != nullptr) AParcel_delete(fwd_out);
    AIBinder_decStrong(base);
    return ok;
}

bool forward_base_on(int32_t timeout_ms, int32_t intensity) {
    forward_base_amplitude(intensity > 0 ? intensity : 8000);
    AIBinder* base = acquire_base_vibrator();
    if (base == nullptr) return false;

    AParcel* fwd_in = nullptr;
    AParcel* fwd_out = nullptr;
    bool ok = false;
    if (AIBinder_prepareTransaction(base, &fwd_in) == STATUS_OK && fwd_in != nullptr) {
        binder_status_t st = AParcel_writeInt32(fwd_in, timeout_ms);
        if (st == STATUS_OK) st = AParcel_writeStrongBinder(fwd_in, nullptr);
        if (st == STATUS_OK) {
            if (AIBinder_transact(base, kBaseTxOn, &fwd_in, &fwd_out, 0) == STATUS_OK &&
                fwd_out != nullptr) {
                AStatus* fwd_st = nullptr;
                if (AParcel_readStatusHeader(fwd_out, &fwd_st) == STATUS_OK && fwd_st != nullptr) {
                    ok = AStatus_isOk(fwd_st);
                    AStatus_delete(fwd_st);
                }
            }
        } else {
            AParcel_delete(fwd_in);
        }
    }
    if (fwd_out != nullptr) AParcel_delete(fwd_out);
    AIBinder_decStrong(base);
    return ok;
}

bool forward_base_compose(const PrimStep* steps, int32_t count, float base_scale) {
    AIBinder* base = acquire_base_vibrator();
    if (base == nullptr || count <= 0) return false;
    if (count > kMaxComposeSteps) count = kMaxComposeSteps;

    AParcel* fwd_in = nullptr;
    AParcel* fwd_out = nullptr;
    bool ok = false;
    if (AIBinder_prepareTransaction(base, &fwd_in) == STATUS_OK && fwd_in != nullptr) {
        binder_status_t st = AParcel_writeInt32(fwd_in, count);
        for (int32_t i = 0; i < count && st == STATUS_OK; ++i) {
            st = AParcel_writeInt32(fwd_in, 1);  // non-null CompositeEffect
            int32_t start_pos = AParcel_getDataPosition(fwd_in);
            if (st == STATUS_OK) st = AParcel_writeInt32(fwd_in, 0);
            if (st == STATUS_OK) st = AParcel_writeInt32(fwd_in, steps[i].delay_ms);
            if (st == STATUS_OK) st = AParcel_writeInt32(fwd_in, steps[i].primitive);
            if (st == STATUS_OK) st = AParcel_writeFloat(fwd_in, clamp_scale(base_scale * steps[i].scale_mult));
            if (st == STATUS_OK) {
                int32_t end_pos = AParcel_getDataPosition(fwd_in);
                AParcel_setDataPosition(fwd_in, start_pos);
                AParcel_writeInt32(fwd_in, end_pos - start_pos);
                AParcel_setDataPosition(fwd_in, end_pos);
            }
        }
        if (st == STATUS_OK) {
            st = AParcel_writeStrongBinder(fwd_in, nullptr);
        }
        if (st == STATUS_OK) {
            if (AIBinder_transact(base, kBaseTxCompose, &fwd_in, &fwd_out, 0) == STATUS_OK &&
                fwd_out != nullptr) {
                AStatus* fwd_st = nullptr;
                if (AParcel_readStatusHeader(fwd_out, &fwd_st) == STATUS_OK && fwd_st != nullptr) {
                    ok = AStatus_isOk(fwd_st);
                    AStatus_delete(fwd_st);
                }
            }
        } else {
            AParcel_delete(fwd_in);
        }
    }
    if (fwd_out != nullptr) AParcel_delete(fwd_out);
    AIBinder_decStrong(base);
    return ok;
}

// Repeat a multi-step cycle inside one hardware compose() call (up to kMaxComposeSteps)
// so ringtone/alarm patterns loop cleanly and stop immediately on base IVibrator::off().
void compose_looped(const PrimStep* cycle, int32_t cycle_len, int32_t inter_cycle_ms,
                    float base_scale, bool repeat) {
    int32_t loops = repeat ? (kMaxComposeSteps / cycle_len) : 1;
    if (loops > 10) loops = 10;
    if (loops < 1) loops = 1;
    PrimStep buf[kMaxComposeSteps];
    int32_t out = 0;
    for (int32_t l = 0; l < loops && out + cycle_len <= kMaxComposeSteps; ++l) {
        for (int32_t i = 0; i < cycle_len; ++i) {
            buf[out] = cycle[i];
            if (l > 0 && i == 0) {
                buf[out].delay_ms = inter_cycle_ms;
            }
            ++out;
        }
    }
    forward_base_compose(buf, out, base_scale);
}

bool forward_base_perform(int32_t effect, int8_t strength, AIBinder* cb, int32_t* out_ms) {
    AIBinder* base = acquire_base_vibrator();
    if (base == nullptr) return false;

    AParcel* fwd_in = nullptr;
    AParcel* fwd_out = nullptr;
    bool ok = false;
    *out_ms = 20;
    if (AIBinder_prepareTransaction(base, &fwd_in) == STATUS_OK && fwd_in != nullptr) {
        binder_status_t st = AParcel_writeInt32(fwd_in, effect);
        if (st == STATUS_OK) st = AParcel_writeByte(fwd_in, strength);
        if (st == STATUS_OK) st = AParcel_writeStrongBinder(fwd_in, cb);
        if (st == STATUS_OK) {
            if (AIBinder_transact(base, kBaseTxPerform, &fwd_in, &fwd_out, 0) == STATUS_OK &&
                fwd_out != nullptr) {
                AStatus* fwd_st = nullptr;
                if (AParcel_readStatusHeader(fwd_out, &fwd_st) == STATUS_OK && fwd_st != nullptr) {
                    ok = AStatus_isOk(fwd_st);
                    AStatus_delete(fwd_st);
                }
                if (ok) {
                    AParcel_readInt32(fwd_out, out_ms);
                }
            }
        } else {
            AParcel_delete(fwd_in);
        }
    }
    if (fwd_out != nullptr) AParcel_delete(fwd_out);
    AIBinder_decStrong(base);
    return ok;
}

void translate_sep_pattern(int32_t raw_index, int32_t intensity, bool repeat) {
    int32_t idx = raw_index;
    if (idx >= 50024) {
        idx -= 50024;
    }
    float scale = 0.70f;
    if (intensity > 0) {
        scale = static_cast<float>(intensity) / 10000.0f;
        scale = clamp_scale(scale);
    }

    // Ringtone / notification / alarm multi-pulse patterns (50033..50040, 50080..50085)
    // Note: idx = sepType - 50024 -> 50033=9, 50034=10, 50035=11, 50036=12, 50037=13, 50080=56, 50081=57
    switch (idx) {
        case 9: {  // 50033: Zig-zig-zig (3 crisp strong bursts)
            const PrimStep cycle[] = {
                {0, kPrimSpin, 1.00f},
                {90, kPrimSpin, 1.00f},
                {90, kPrimSpin, 1.00f},
            };
            compose_looped(cycle, 3, 650, scale, repeat);
            return;
        }
        case 10: {  // 50034: Waltz (strong-light-light)
            const PrimStep cycle[] = {
                {0, kPrimThud, 1.00f},
                {140, kPrimSpin, 0.70f},
                {140, kPrimSpin, 0.70f},
            };
            compose_looped(cycle, 3, 550, scale, repeat);
            return;
        }
        case 11: {  // 50035: Basic call (long sustained buzz ~1000ms)
            if (repeat) {
                const PrimStep cycle[] = {
                    {0, kPrimSlowRise, 1.00f},
                    {0, kPrimThud, 1.00f},
                    {0, kPrimQuickFall, 0.90f},
                };
                compose_looped(cycle, 3, 900, scale, true);
            } else {
                forward_base_on(850, intensity);
            }
            return;
        }
        case 12: {  // 50036: Heartbeat (lub-dub ... lub-dub)
            const PrimStep cycle[] = {
                {0, kPrimQuickRise, 0.85f},
                {100, kPrimThud, 1.00f},
                {450, kPrimQuickRise, 0.85f},
                {100, kPrimThud, 1.00f},
            };
            compose_looped(cycle, 4, 700, scale, repeat);
            return;
        }
        case 13: {  // 50037: Ticktock (tick-tock-tick-tock)
            const PrimStep cycle[] = {
                {0, kPrimClick, 0.95f},
                {220, kPrimThud, 1.00f},
                {220, kPrimClick, 0.95f},
                {220, kPrimThud, 1.00f},
            };
            compose_looped(cycle, 4, 600, scale, repeat);
            return;
        }
        case 56: {  // 50080: Off-beat / Short syncopated
            const PrimStep cycle[] = {
                {0, kPrimSpin, 0.90f},
                {110, kPrimSpin, 0.90f},
                {240, kPrimThud, 1.00f},
                {110, kPrimClick, 0.90f},
            };
            compose_looped(cycle, 4, 600, scale, repeat);
            return;
        }
        case 57: {  // 50081: Siren / Long rising wave
            const PrimStep cycle[] = {
                {0, kPrimSlowRise, 0.95f},
                {40, kPrimQuickFall, 0.90f},
                {260, kPrimSlowRise, 0.95f},
                {40, kPrimQuickFall, 0.90f},
            };
            compose_looped(cycle, 4, 700, scale, repeat);
            return;
        }
        case 58:    // 50082: Telephone / rapid ring
        case 59: {  // 50083: Ripple / Cricket
            const PrimStep cycle[] = {
                {0, kPrimSpin, 0.90f},
                {60, kPrimSpin, 0.90f},
                {60, kPrimSpin, 0.90f},
                {60, kPrimSpin, 0.90f},
            };
            compose_looped(cycle, 4, 650, scale, repeat);
            return;
        }
        // Ultra-light picker / wheel / slider ticks
        case 27:
        case 41:
        case 49:
        case 50:
        case 51:
        case 60:
        case 82:
        case 83:
        case 84: {
            const PrimStep steps[] = {{0, kPrimLightTick, 0.85f}};
            forward_base_compose(steps, 1, scale);
            return;
        }
        // Soft low ticks (keyboard / gestures)
        case 25:
        case 45: {
            const PrimStep steps[] = {{0, kPrimLowTick, 0.90f}};
            forward_base_compose(steps, 1, scale);
            return;
        }
        // Double-click / confirm / fingerprint / unlock
        case 14:
        case 15:
        case 29:
        case 34:
        case 42:
        case 47:
        case 52:
        case 65: {
            const PrimStep steps[] = {
                {0, kPrimClick, 0.90f},
                {45, kPrimClick, 1.00f},
            };
            compose_looped(steps, 2, 500, scale, repeat);
            return;
        }
        // Rising / charging / success
        case 17:
        case 18:
        case 22:
        case 35:
        case 38:
        case 46:
        case 53:
        case 55: {
            const PrimStep steps[] = {
                {0, kPrimQuickRise, 0.85f},
                {25, kPrimClick, 1.00f},
            };
            compose_looped(steps, 2, 550, scale, repeat);
            return;
        }
        // Falling / dismiss / lock
        case 19:
        case 20:
        case 39:
        case 43: {
            const PrimStep steps[] = {{0, kPrimQuickFall, 0.90f}};
            compose_looped(steps, 1, 500, scale, repeat);
            return;
        }
        // Error / heavy / long press
        case 3:
        case 4:
        case 5:
        case 6:
        case 7:
        case 8:
        case 16:
        case 21:
        case 23:
        case 24:
        case 30:
        case 31:
        case 36:
        case 40:
        case 48:
        case 54: {
            const PrimStep steps[] = {{0, kPrimThud, 1.00f}};
            compose_looped(steps, 1, 550, scale, repeat);
            return;
        }
        // Default crisp UI click (if repeat=true, pulse cleanly)
        default: {
            const PrimStep steps[] = {{0, kPrimClick, 1.00f}};
            compose_looped(steps, 1, 450, scale, repeat);
            return;
        }
    }
}

binder_status_t seh_vibrator_on_transact(
    AIBinder*, transaction_code_t code, const AParcel* in, AParcel* out) {
    if (code == kTxGetInterfaceVersion) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) st = AParcel_writeInt32(out, kSehVibratorVersion);
        return st;
    }
    if (code == kTxGetInterfaceHash) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) {
            st = AParcel_writeString(
                out, kSehVibratorHash, static_cast<int32_t>(strlen(kSehVibratorHash)));
        }
        return st;
    }
    if (code < FIRST_CALL_TRANSACTION) {
        return STATUS_UNKNOWN_TRANSACTION;
    }
    if (code == kSehTxSupportsAmplitudeControl || code == kSehTxSupportsPrebakedPattern) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) st = AParcel_writeBool(out, true);
        return st;
    }
    if (code == kSehTxSetAmplitude) {
        int32_t amp = 0;
        if (in == nullptr || AParcel_readInt32(in, &amp) != STATUS_OK) {
            return STATUS_BAD_VALUE;
        }
        forward_base_amplitude(amp);
        return write_ok_status(out);
    }
    if (code == kSehTxGetNumberOfPrebaked) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) st = AParcel_writeInt32(out, kNumPrebakedPatterns);
        return st;
    }
    if (code == kSehTxPerformPrebakedPattern) {
        int32_t index = 0;
        int32_t intensity = 6000;
        bool repeat = false;
        if (in == nullptr ||
            AParcel_readInt32(in, &index) != STATUS_OK ||
            AParcel_readInt32(in, &intensity) != STATUS_OK ||
            AParcel_readBool(in, &repeat) != STATUS_OK) {
            return STATUS_BAD_VALUE;
        }
        translate_sep_pattern(index, intensity, repeat);
        return write_ok_status(out);
    }
    if (code == kSehTxGetAmplitudeList) {
        int32_t amp_type = 0;
        if (in != nullptr) {
            AParcel_readInt32(in, &amp_type);
        }
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) {
            const int32_t* arr = (amp_type == 1) ? kTouchAmplitudes : kRingAmplitudes;
            st = AParcel_writeInt32Array(out, arr, 6);
        }
        return st;
    }
    if (code == kSehTxPerform) {
        int32_t effect = 0;
        int32_t seh_strength = 6000;
        AIBinder* cb = nullptr;
        if (in == nullptr ||
            AParcel_readInt32(in, &effect) != STATUS_OK ||
            AParcel_readInt32(in, &seh_strength) != STATUS_OK ||
            AParcel_readStrongBinder(in, &cb) != STATUS_OK) {
            return STATUS_BAD_VALUE;
        }
        int8_t aosp_strength = 1;  // MEDIUM
        if (seh_strength <= 2) {
            aosp_strength = static_cast<int8_t>(seh_strength < 0 ? 0 : seh_strength);
        } else if (seh_strength < 4000) {
            aosp_strength = 0;  // LIGHT
        } else if (seh_strength >= 7500) {
            aosp_strength = 2;  // STRONG
        }
        int32_t duration_ms = 20;
        bool ok = forward_base_perform(effect, aosp_strength, cb, &duration_ms);
        if (cb != nullptr) AIBinder_decStrong(cb);
        if (!ok) {
            translate_sep_pattern(effect, seh_strength > 2 ? seh_strength : 6000, false);
            duration_ms = 20;
        }
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) st = AParcel_writeInt32(out, duration_ms);
        return st;
    }
    if (is_bool_feature_query(code)) {
        binder_status_t st = write_ok_status(out);
        if (st == STATUS_OK) st = AParcel_writeBool(out, false);
        return st;
    }
    const uint32_t offset = code - FIRST_CALL_TRANSACTION;
    if (offset <= 26) {
        return write_unsupported_status(out);
    }
    return STATUS_UNKNOWN_TRANSACTION;
}

void attach_extension_if_vibrator(AIBinder* binder, const char* instance) {
    if (binder == nullptr || instance == nullptr || strcmp(instance, kVibratorInstance) != 0) {
        return;
    }
    pthread_mutex_lock(&g_lock);
    if (g_base_vibrator != nullptr) {
        AIBinder_decStrong(g_base_vibrator);
    }
    g_base_vibrator = binder;
    AIBinder_incStrong(g_base_vibrator);
    if (g_seh_vib_class == nullptr) {
        g_seh_vib_class = AIBinder_Class_define(
            kSehVibratorDesc, noop_on_create, noop_on_destroy, seh_vibrator_on_transact);
    }
    if (g_seh_vib != nullptr) {
        AIBinder_decStrong(g_seh_vib);
    }
    g_seh_vib = AIBinder_new(g_seh_vib_class, nullptr);
    AIBinder_markVintfStability(g_seh_vib);
    AIBinder* seh_ref = g_seh_vib;
    AIBinder_incStrong(seh_ref);
    pthread_mutex_unlock(&g_lock);

    binder_status_t st = AIBinder_setExtension(binder, seh_ref);
    __android_log_print(ANDROID_LOG_INFO, kLogTag,
                        "Attached raven ISehVibrator SEP->cs40l25 v2 translator to %s: status=%d",
                        instance, st);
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
    attach_extension_if_vibrator(binder, instance);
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
    attach_extension_if_vibrator(binder, instance);
    return real_fn(binder, instance, flags);
}
