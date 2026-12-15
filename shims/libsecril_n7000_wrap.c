#include <stddef.h>
#include <stdint.h>

#define RTLD_NOW 2
#define RIL_E_REQUEST_NOT_SUPPORTED 6
#define RIL_REQUEST_SIGNAL_STRENGTH 19
#define RIL_REQUEST_DATA_REGISTRATION_STATE 21
#define RIL_UNSOL_SIGNAL_STRENGTH 1009
#define SEC_SIGNAL_STRENGTH_SIZE 0x50

typedef void *RIL_Token;
typedef int RIL_Errno;

typedef void (*RIL_RequestFunc)(int request, void *data, size_t datalen, RIL_Token t);
typedef int  (*RIL_RadioStateRequest)(void);
typedef int  (*RIL_Supports)(int requestCode);
typedef void (*RIL_Cancel)(RIL_Token t);
typedef const char *(*RIL_GetVersion)(void);

struct RIL_RadioFunctions {
    int version;
    RIL_RequestFunc onRequest;
    RIL_RadioStateRequest onStateRequest;
    RIL_Supports supports;
    RIL_Cancel onCancel;
    RIL_GetVersion getVersion;
};

struct RIL_Env {
    void (*OnRequestComplete)(RIL_Token t, RIL_Errno e, void *response, size_t responselen);
    void (*OnUnsolicitedResponse)(int unsolResponse, const void *data, size_t datalen);
    void (*RequestTimedCallback)(void (*callback)(void *param), void *param, const void *relativeTime);
    void (*OnRequestAck)(RIL_Token t);
};

typedef const struct RIL_RadioFunctions *(*RIL_Init_fn)(const struct RIL_Env *, int, char **);

extern void *dlopen(const char *filename, int flags);
extern void *dlsym(void *handle, const char *symbol);
extern int __android_log_print(int prio, const char *tag, const char *fmt, ...);

static const struct RIL_Env *g_env = 0;
static struct RIL_Env g_wrapped_env;
static const struct RIL_RadioFunctions *g_orig_funcs = 0;
static struct RIL_RadioFunctions g_wrapped_funcs;
static volatile RIL_Token g_last_sig_token = 0;
static volatile RIL_Token g_last_data_reg_token = 0;

static uint32_t asu_to_bars(uint32_t asu) {
    if (asu == 99u || asu == 0u || asu > 31u) return 0u;
    if (asu >= 12u) return 4u;
    if (asu >= 8u) return 3u;
    if (asu >= 5u) return 2u;
    return 1u;
}

static void pad_signal_strength(uint8_t out[SEC_SIGNAL_STRENGTH_SIZE], const void *src, size_t srclen) {
    /*
     * Donor Samsung Pie libril.so expects 0x50 (80) bytes with 12-byte GW_SignalStrength
     * (signalStrength, bitErrorRate, timingAdvance) and UBSan-checked LTE/WCDMA fields.
     * GT-N7000 is GSM/UMTS 3G-only: preserve GW signalStrength + bitErrorRate, set WCDMA invalid
     * without INT_MAX overflow, and populate Samsung signalBar at offset 0x4c (w[19]).
     */
    uint32_t *w = (uint32_t *)out;
    for (int i = 0; i < (SEC_SIGNAL_STRENGTH_SIZE / 4); i++) {
        w[i] = 0x7fffffffu;
    }
    const uint32_t *s = (const uint32_t *)src;
    uint32_t asu = 99u;
    if (srclen >= 4) {
        asu = (s[0] == 0x80000000u) ? 99u : s[0];
        w[0] = asu; /* gw.signalStrength (0..31 ASU or 99) */
    }
    if (srclen >= 8) {
        w[1] = (s[1] == 0x80000000u) ? 99u : s[1]; /* gw.bitErrorRate */
    }
    /* WCDMA fields (0x3c..0x48): avoid INT_MAX + 120 signed overflow in UBSan */
    w[15] = asu;   /* 0x3c: wcdma.signalStrength */
    w[16] = 99u;   /* 0x40: wcdma.bitErrorRate */
    w[17] = (asu <= 31u) ? (uint32_t)(113 - 2 * (int)asu) : 255u; /* 0x44: wcdma.rscp positive dBm */
    w[18] = 255u;  /* 0x48: wcdma.ecno */
    /* Samsung signalBar at 0x4c: 0..4 bars */
    w[19] = asu_to_bars(asu);
}

static void n7000_OnRequestComplete(RIL_Token t, RIL_Errno e, void *response, size_t responselen) {
    if (t != 0 && t == g_last_sig_token) {
        g_last_sig_token = 0;
        if (e == 0 && response && responselen > 0 && responselen < SEC_SIGNAL_STRENGTH_SIZE) {
            uint8_t buf[SEC_SIGNAL_STRENGTH_SIZE];
            pad_signal_strength(buf, response, responselen);
            g_env->OnRequestComplete(t, e, buf, SEC_SIGNAL_STRENGTH_SIZE);
            return;
        }
    }
    if (t != 0 && t == g_last_data_reg_token) {
        g_last_data_reg_token = 0;
        if (e == 0 && response && responselen > 0) {
            size_t n = responselen / sizeof(char *);
            /* Donor libril.so strictly requires numStrings == 6 (24B) or 11 (44B) */
            if (n != 6 && n != 11) {
                char *fixed[11];
                char **orig = (char **)response;
                size_t target = (n > 6) ? 11 : 6;
                for (size_t i = 0; i < target; i++) {
                    fixed[i] = (i < n) ? orig[i] : 0;
                }
                g_env->OnRequestComplete(t, e, fixed, target * sizeof(char *));
                return;
            }
        }
    }
    g_env->OnRequestComplete(t, e, response, responselen);
}

static void n7000_OnUnsolicitedResponse(int unsolResponse, const void *data, size_t datalen) {
    if (unsolResponse == RIL_UNSOL_SIGNAL_STRENGTH && data &&
        datalen > 0 && datalen < SEC_SIGNAL_STRENGTH_SIZE) {
        uint8_t buf[SEC_SIGNAL_STRENGTH_SIZE];
        pad_signal_strength(buf, data, datalen);
        g_env->OnUnsolicitedResponse(unsolResponse, buf, SEC_SIGNAL_STRENGTH_SIZE);
        return;
    }
    g_env->OnUnsolicitedResponse(unsolResponse, data, datalen);
}

static void n7000_onRequest(int request, void *data, size_t datalen, RIL_Token t) {
    /*
     * Donor Samsung Pie libril.so sends OEM SIM phonebook requests (10007..10011)
     * with a newer struct layout that crashes 2012 XMM6260 libsec-ril.so (SIGSEGV on '3F00').
     */
    if (request >= 10007 && request <= 10011) {
        if (g_env && g_env->OnRequestComplete) {
            g_env->OnRequestComplete(t, RIL_E_REQUEST_NOT_SUPPORTED, 0, 0);
        }
        return;
    }
    if (request == RIL_REQUEST_SIGNAL_STRENGTH) {
        g_last_sig_token = t;
    } else if (request == RIL_REQUEST_DATA_REGISTRATION_STATE) {
        g_last_data_reg_token = t;
    }
    if (g_orig_funcs && g_orig_funcs->onRequest) {
        g_orig_funcs->onRequest(request, data, datalen, t);
    }
}

const struct RIL_RadioFunctions *RIL_Init(const struct RIL_Env *env, int argc, char **argv) {
    g_env = env;
    g_wrapped_env = *env;
    g_wrapped_env.OnRequestComplete = n7000_OnRequestComplete;
    g_wrapped_env.OnUnsolicitedResponse = n7000_OnUnsolicitedResponse;

    void *h = dlopen("/vendor/lib/libsecril-shim.so", RTLD_NOW);
    if (!h) {
        __android_log_print(6, "secril-n7000", "Failed to dlopen /vendor/lib/libsecril-shim.so");
        return 0;
    }
    RIL_Init_fn orig_init = (RIL_Init_fn)dlsym(h, "RIL_Init");
    if (!orig_init) {
        __android_log_print(6, "secril-n7000", "Failed to dlsym RIL_Init");
        return 0;
    }
    g_orig_funcs = orig_init(&g_wrapped_env, argc, argv);
    if (!g_orig_funcs) return 0;

    g_wrapped_funcs = *g_orig_funcs;
    g_wrapped_funcs.onRequest = n7000_onRequest;
    __android_log_print(4, "secril-n7000", "Wrapped libsecril-shim.so (ver=%d, sig80+bars+datareg+oemfix)", g_orig_funcs->version);
    return &g_wrapped_funcs;
}
