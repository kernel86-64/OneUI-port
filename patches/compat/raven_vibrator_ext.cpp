// Samsung ISehVibrator (V5) -> Pixel 6 Pro (cs40l25) IVibrator AIDL translator.
// - UI haptic ticks/clicks: crisp cs40l25 hardware primitives (CLICK / TICK / LOW_TICK).
// - Ringtone & notification patterns (Basic, Short, Medium, Heartbeat, Ticktock,
//   Waltz, Zig-zig-zig, etc.): clean linear IVibrator::on(ms) pulses matching real
//   Samsung linear patterns (no frequency-sweep SPIN/RISE "blaster" artifacts).
#include <android/binder_ibinder.h>
#include <android/binder_parcel.h>
#include <android/binder_status.h>
#include <android/log.h>
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <string.h>
#include <time.h>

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

// Base android.hardware.vibrator.IVibrator transaction codes (verified against V5-ndk)
constexpr transaction_code_t kBaseTxOff = FIRST_CALL_TRANSACTION + 1;           // tx 2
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

// Crisp UI-only cs40l25 primitives (no sweep/blaster effects)
constexpr int32_t kPrimClick = 1;       // 11ms crisp click
constexpr int32_t kPrimLightTick = 7;   // 5ms ultra-light tick
constexpr int32_t kPrimLowTick = 8;     // 12ms soft low tick

constexpr int32_t kRingAmplitudes[] = {0, 2000, 4000, 6000, 8000, 10000};
constexpr int32_t kTouchAmplitudes[] = {0, 3400, 4900, 6500, 8200, 10000};

constexpr transaction_code_t kTxGetInterfaceVersion = 16777215;
constexpr transaction_code_t kTxGetInterfaceHash = 16777214;

pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
AIBinder* g_base_vibrator = nullptr;
AIBinder_Class* g_seh_vib_class = nullptr;
AIBinder* g_seh_vib = nullptr;

// Worker thread state for clean linear on/off ringtone & notification patterns
constexpr int32_t kMaxPulseSteps = 12;
struct LinearPatternJob {
    int32_t on_ms[kMaxPulseSteps];
    int32_t off_ms[kMaxPulseSteps];
    int32_t count;
    int32_t inter_cycle_ms;
    int32_t intensity;
    bool repeat;
    uint64_t gen;
};

pthread_mutex_t g_pat_lock = PTHREAD_MUTEX_INITIALIZER;
pthread_cond_t g_pat_cond = PTHREAD_COND_INITIALIZER;
bool g_pat_thread_started = false;
bool g_pat_has_job = false;
uint64_t g_pat_gen = 0;
LinearPatternJob g_pat_job = {};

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

bool forward_base_off() {
    AIBinder* base = acquire_base_vibrator();
    if (base == nullptr) return false;
    AParcel* fwd_in = nullptr;
    AParcel* fwd_out = nullptr;
    bool ok = false;
    if (AIBinder_prepareTransaction(base, &fwd_in) == STATUS_OK && fwd_in != nullptr) {
        if (AIBinder_transact(base, kBaseTxOff, &fwd_in, &fwd_out, 0) == STATUS_OK &&
            fwd_out != nullptr) {
            AStatus* fwd_st = nullptr;
            if (AParcel_readStatusHeader(fwd_out, &fwd_st) == STATUS_OK && fwd_st != nullptr) {
                ok = AStatus_isOk(fwd_st);
                AStatus_delete(fwd_st);
            }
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

    AParcel* fwd_in = nullptr;
    AParcel* fwd_out = nullptr;
    bool ok = false;
    if (AIBinder_prepareTransaction(base, &fwd_in) == STATUS_OK && fwd_in != nullptr) {
        binder_status_t st = AParcel_writeInt32(fwd_in, count);
        for (int32_t i = 0; i < count && st == STATUS_OK; ++i) {
            st = AParcel_writeInt32(fwd_in, 1);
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

bool wait_ms_or_preempted(int32_t ms, uint64_t expected_gen) {
    if (ms <= 0) return g_pat_gen != expected_gen;
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_sec += ms / 1000;
    ts.tv_nsec += static_cast<long>(ms % 1000) * 1000000L;
    if (ts.tv_nsec >= 1000000000L) {
        ts.tv_sec += 1;
        ts.tv_nsec -= 1000000000L;
    }
    while (g_pat_gen == expected_gen) {
        int rc = pthread_cond_timedwait(&g_pat_cond, &g_pat_lock, &ts);
        if (rc == ETIMEDOUT) break;
    }
    return g_pat_gen != expected_gen;
}

void* pattern_worker_main(void*) {
    pthread_mutex_lock(&g_pat_lock);
    for (;;) {
        while (!g_pat_has_job) {
            pthread_cond_wait(&g_pat_cond, &g_pat_lock);
        }
        LinearPatternJob job = g_pat_job;
        g_pat_has_job = false;
        int32_t max_loops = job.repeat ? 3 : 1;

        for (int32_t loop = 0; loop < max_loops && g_pat_gen == job.gen; ++loop) {
            for (int32_t i = 0; i < job.count && g_pat_gen == job.gen; ++i) {
                int32_t on_ms = job.on_ms[i];
                int32_t off_ms = job.off_ms[i];
                pthread_mutex_unlock(&g_pat_lock);
                forward_base_on(on_ms, job.intensity);
                pthread_mutex_lock(&g_pat_lock);
                if (wait_ms_or_preempted(on_ms, job.gen)) break;
                if (off_ms > 0) {
                    if (wait_ms_or_preempted(off_ms, job.gen)) break;
                }
            }
            if (g_pat_gen == job.gen && loop + 1 < max_loops && job.inter_cycle_ms > 0) {
                wait_ms_or_preempted(job.inter_cycle_ms, job.gen);
            }
        }
    }
    return nullptr;
}

void cancel_linear_pattern() {
    pthread_mutex_lock(&g_pat_lock);
    g_pat_gen++;
    g_pat_has_job = false;
    pthread_cond_broadcast(&g_pat_cond);
    pthread_mutex_unlock(&g_pat_lock);
}

void start_linear_pattern(const int32_t* on_ms, const int32_t* off_ms, int32_t count,
                          int32_t inter_cycle_ms, int32_t intensity, bool repeat) {
    pthread_mutex_lock(&g_pat_lock);
    if (!g_pat_thread_started) {
        pthread_t tid;
        pthread_attr_t attr;
        pthread_attr_init(&attr);
        pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
        if (pthread_create(&tid, &attr, pattern_worker_main, nullptr) == 0) {
            g_pat_thread_started = true;
        }
        pthread_attr_destroy(&attr);
    }
    g_pat_gen++;
    g_pat_job.count = count > kMaxPulseSteps ? kMaxPulseSteps : count;
    for (int32_t i = 0; i < g_pat_job.count; ++i) {
        g_pat_job.on_ms[i] = on_ms[i];
        g_pat_job.off_ms[i] = off_ms[i];
    }
    g_pat_job.inter_cycle_ms = inter_cycle_ms;
    g_pat_job.intensity = intensity > 0 ? intensity : 8000;
    g_pat_job.repeat = repeat;
    g_pat_job.gen = g_pat_gen;
    g_pat_has_job = true;
    pthread_cond_broadcast(&g_pat_cond);
    pthread_mutex_unlock(&g_pat_lock);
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

    // Ringtone & notification patterns: clean linear pulses matching real Samsung motors
    switch (idx) {
        case 9: {  // 50033: Zig-zig-zig (3 crisp linear bursts)
            const int32_t on[] = {170, 170, 170};
            const int32_t off[] = {90, 90, 0};
            start_linear_pattern(on, off, 3, 600, intensity, repeat);
            return;
        }
        case 10: {  // 50034: Waltz (long - short - short)
            const int32_t on[] = {280, 110, 110};
            const int32_t off[] = {130, 130, 0};
            start_linear_pattern(on, off, 3, 550, intensity, repeat);
            return;
        }
        case 11: {  // 50035: Basic call (steady 800ms linear buzz)
            const int32_t on[] = {800};
            const int32_t off[] = {0};
            start_linear_pattern(on, off, 1, 800, intensity, repeat);
            return;
        }
        case 12: {  // 50036: Heartbeat (double pulse)
            const int32_t on[] = {150, 150};
            const int32_t off[] = {130, 0};
            start_linear_pattern(on, off, 2, 650, intensity, repeat);
            return;
        }
        case 13: {  // 50037: Ticktock (steady alternating pulses)
            const int32_t on[] = {110, 110, 110};
            const int32_t off[] = {260, 260, 0};
            start_linear_pattern(on, off, 3, 500, intensity, repeat);
            return;
        }
        case 56: {  // 50080: Short (single clean linear pulse)
            const int32_t on[] = {160};
            const int32_t off[] = {0};
            start_linear_pattern(on, off, 1, 500, intensity, repeat);
            return;
        }
        case 57: {  // 50081: Medium (single clean 400ms linear pulse)
            const int32_t on[] = {400};
            const int32_t off[] = {0};
            start_linear_pattern(on, off, 1, 600, intensity, repeat);
            return;
        }
        case 58: {  // 50082: Basic notification (two clean pulses)
            const int32_t on[] = {200, 200};
            const int32_t off[] = {140, 0};
            start_linear_pattern(on, off, 2, 600, intensity, repeat);
            return;
        }
        case 59: {  // 50083: Long / Siren (clean 650ms linear pulse)
            const int32_t on[] = {650};
            const int32_t off[] = {0};
            start_linear_pattern(on, off, 1, 650, intensity, repeat);
            return;
        }
        default:
            break;
    }

    // Any short UI haptic immediately cancels any lingering pattern job
    cancel_linear_pattern();

    switch (idx) {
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
            forward_base_compose(steps, 2, scale);
            return;
        }
        // Heavy / long press / error (short clean 35ms linear buzz)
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
            forward_base_on(35, intensity);
            return;
        }
        // Default crisp UI click
        default: {
            const PrimStep steps[] = {{0, kPrimClick, 1.00f}};
            forward_base_compose(steps, 1, scale);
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
        if (amp <= 0) {
            cancel_linear_pattern();
            forward_base_off();
        } else {
            forward_base_amplitude(amp);
        }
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
        cancel_linear_pattern();
        int8_t aosp_strength = 1;
        if (seh_strength <= 2) {
            aosp_strength = static_cast<int8_t>(seh_strength < 0 ? 0 : seh_strength);
        } else if (seh_strength < 4000) {
            aosp_strength = 0;
        } else if (seh_strength >= 7500) {
            aosp_strength = 2;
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
                        "Attached raven ISehVibrator linear+UI v3 translator to %s: status=%d",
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
