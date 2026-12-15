/*
 * emu_core.h - Pure-integer IEEE-754 + ARMv7VE / ARMv8-A32 instruction emulator core.
 * Zero VFP/NEON instructions, zero libgcc/libc dependencies; usable both in
 * ARM Linux 3.0.101 kernel module (-msoft-float) and x86_64 host unit tests.
 */
#ifndef ARMV8_EMU_CORE_H
#define ARMV8_EMU_CORE_H

#ifndef ARMV8_EMU_HOST_TEST
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef int s32;
typedef unsigned long long u64;
typedef long long s64;
#else
#include <stdint.h>
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t u64;
typedef int64_t s64;
#endif

/* Rounding modes matching ARM VRINT/VCVT and FPSCR.RMode */
enum emu_rmode {
    RM_RN = 0, /* Round to nearest, ties to even */
    RM_RP = 1, /* Round toward +Infinity */
    RM_RM = 2, /* Round toward -Infinity */
    RM_RZ = 3, /* Round toward Zero */
    RM_RA = 4, /* Round to nearest, ties away from zero */
};

struct emu_stats {
    u32 sdiv_cnt;
    u32 udiv_cnt;
    u32 vfma_cnt;
    u32 vsel_cnt;
    u32 vmaxnm_cnt;
    u32 vrint_cnt;
    u32 vcvt_cnt;
    u32 neon_cnt;
    u32 skipped_cond_cnt;
};

/* ---------------- Condition code & Thumb IT-state helpers ---------------- */

static inline int arm_cond_passes(u32 cond, u32 cpsr) {
    int n = (cpsr >> 31) & 1;
    int z = (cpsr >> 30) & 1;
    int c = (cpsr >> 29) & 1;
    int v = (cpsr >> 28) & 1;
    int res;
    switch (cond >> 1) {
    case 0: res = z; break;                /* EQ / NE */
    case 1: res = c; break;                /* CS / CC */
    case 2: res = n; break;                /* MI / PL */
    case 3: res = v; break;                /* VS / VC */
    case 4: res = c && !z; break;          /* HI / LS */
    case 5: res = (n == v); break;         /* GE / LT */
    case 6: res = !z && (n == v); break;   /* GT / LE */
    default: res = 1; break;               /* AL / NV */
    }
    if ((cond & 1) && cond != 0xf)
        res = !res;
    return res;
}

static inline u32 thumb_it_get(u32 cpsr) {
    return (((cpsr >> 10) & 0x3fU) << 2) | ((cpsr >> 25) & 0x3U);
}

static inline int thumb_it_passes(u32 cpsr) {
    u32 it = thumb_it_get(cpsr);
    if (it == 0)
        return 1;
    return arm_cond_passes(it >> 4, cpsr);
}

static inline void thumb_it_advance(u32 *cpsr) {
    u32 it = thumb_it_get(*cpsr);
    if (it == 0)
        return;
    if ((it & 0x7U) == 0)
        it = 0;
    else
        it = (it & 0xe0U) | ((it << 1) & 0x1fU);
    *cpsr = (*cpsr & ~0x0600fc00U) | (((it >> 2) & 0x3fU) << 10) | ((it & 0x3U) << 25);
}

/* ---------------- Pure-integer 32-bit division (ARMv7VE semantics) ---------------- */

static inline u32 emu_udiv32(u32 n, u32 d) {
    u32 q = 0, r = 0;
    int i;
    if (d == 0)
        return 0;
    for (i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1U);
        if (r >= d) {
            r -= d;
            q |= (1U << i);
        }
    }
    return q;
}

static inline s32 emu_sdiv32(s32 n, s32 d) {
    u32 un, ud, q;
    int neg;
    if (d == 0)
        return 0;
    if (n == (s32)0x80000000U && d == -1)
        return (s32)0x80000000U;
    neg = (n < 0) ^ (d < 0);
    un = (n < 0) ? (0U - (u32)n) : (u32)n;
    ud = (d < 0) ? (0U - (u32)d) : (u32)d;
    q = emu_udiv32(un, ud);
    return neg ? (s32)(0U - q) : (s32)q;
}

/* ---------------- Pure-integer IEEE-754 helpers ---------------- */

static inline int f32_is_nan(u32 x) {
    return ((x & 0x7f800000U) == 0x7f800000U) && ((x & 0x007fffffU) != 0);
}

static inline int f64_is_nan(u64 x) {
    return ((x & 0x7ff0000000000000ULL) == 0x7ff0000000000000ULL) &&
           ((x & 0x000fffffffffffffULL) != 0);
}

static inline u32 f32_qnan(u32 x) { return x | 0x00400000U; }
static inline u64 f64_qnan(u64 x) { return x | 0x0008000000000000ULL; }

static inline int f32_cmp_nonnan(u32 a, u32 b) {
    /* Ordered comparison for non-NaN IEEE-754 floats; +0 > -0 for maxNum/minNum */
    s32 sa = (a & 0x80000000U) ? (s32)(~(a & 0x7fffffffU)) : (s32)(a & 0x7fffffffU);
    s32 sb = (b & 0x80000000U) ? (s32)(~(b & 0x7fffffffU)) : (s32)(b & 0x7fffffffU);
    if (sa < sb) return -1;
    if (sa > sb) return 1;
    return 0;
}

static inline int f64_cmp_nonnan(u64 a, u64 b) {
    s64 sa = (a & 0x8000000000000000ULL) ? (s64)(~(a & 0x7fffffffffffffffULL)) : (s64)(a & 0x7fffffffffffffffULL);
    s64 sb = (b & 0x8000000000000000ULL) ? (s64)(~(b & 0x7fffffffffffffffULL)) : (s64)(b & 0x7fffffffffffffffULL);
    if (sa < sb) return -1;
    if (sa > sb) return 1;
    return 0;
}

static inline u32 emu_maxminnm_f32(u32 a, u32 b, int is_min) {
    int an = f32_is_nan(a), bn = f32_is_nan(b);
    if (an && bn) return 0x7fc00000U;
    if (an) return b;
    if (bn) return a;
    if (f32_cmp_nonnan(a, b) >= 0)
        return is_min ? b : a;
    return is_min ? a : b;
}

static inline u64 emu_maxminnm_f64(u64 a, u64 b, int is_min) {
    int an = f64_is_nan(a), bn = f64_is_nan(b);
    if (an && bn) return 0x7ff8000000000000ULL;
    if (an) return b;
    if (bn) return a;
    if (f64_cmp_nonnan(a, b) >= 0)
        return is_min ? b : a;
    return is_min ? a : b;
}

/* Rounding helper: decides whether to increment integer magnitude given sign, LSB, guard, sticky */
static inline int should_round_up(int sign, int lsb, int guard, int sticky, int rm) {
    switch (rm) {
    case RM_RN: return guard && (sticky || lsb);
    case RM_RA: return guard;
    case RM_RP: return !sign && (guard || sticky);
    case RM_RM: return sign && (guard || sticky);
    case RM_RZ: default: return 0;
    }
}

static inline u32 emu_vrint_f32(u32 x, int rm) {
    u32 sign = x & 0x80000000U;
    int exp = (int)((x >> 23) & 0xffU) - 127;
    u32 frac = x & 0x007fffffU;

    if ((x & 0x7f800000U) == 0x7f800000U)
        return frac ? f32_qnan(x) : x; /* NaN or Inf */
    if ((x & 0x7fffffffU) == 0)
        return x; /* +/-0 */
    if (exp >= 23)
        return x; /* already integral */

    if (exp < 0) {
        int guard = (exp == -1);
        int sticky = (exp < -1) || (frac != 0);
        if (should_round_up(sign != 0, 0, guard, sticky, rm))
            return sign | 0x3f800000U; /* +/- 1.0f */
        return sign; /* +/- 0.0f */
    }

    {
        int frac_bits = 23 - exp;
        u32 mask = (1U << frac_bits) - 1U;
        u32 rem = frac & mask;
        u32 half = 1U << (frac_bits - 1);
        int lsb = (int)((x >> frac_bits) & 1U);
        int guard = (rem >= half);
        int sticky = (rem & (half - 1U)) != 0;
        u32 res = x & ~mask;
        if (should_round_up(sign != 0, lsb, guard, sticky, rm))
            res += (1U << frac_bits);
        return res;
    }
}

static inline u64 emu_vrint_f64(u64 x, int rm) {
    u64 sign = x & 0x8000000000000000ULL;
    int exp = (int)((x >> 52) & 0x7ffU) - 1023;
    u64 frac = x & 0x000fffffffffffffULL;

    if ((x & 0x7ff0000000000000ULL) == 0x7ff0000000000000ULL)
        return frac ? f64_qnan(x) : x;
    if ((x & 0x7fffffffffffffffULL) == 0)
        return x;
    if (exp >= 52)
        return x;

    if (exp < 0) {
        int guard = (exp == -1);
        int sticky = (exp < -1) || (frac != 0);
        if (should_round_up(sign != 0, 0, guard, sticky, rm))
            return sign | 0x3ff0000000000000ULL; /* +/- 1.0 */
        return sign;
    }

    {
        int frac_bits = 52 - exp;
        u64 mask = (1ULL << frac_bits) - 1ULL;
        u64 rem = frac & mask;
        u64 half = 1ULL << (frac_bits - 1);
        int lsb = (int)((x >> frac_bits) & 1ULL);
        int guard = (rem >= half);
        int sticky = (rem & (half - 1ULL)) != 0;
        u64 res = x & ~mask;
        if (should_round_up(sign != 0, lsb, guard, sticky, rm))
            res += (1ULL << frac_bits);
        return res;
    }
}

static inline u32 emu_vcvt_f32_to_i32(u32 x, int rm, int is_signed) {
    u32 r = emu_vrint_f32(x, rm);
    int sign = (r >> 31) & 1;
    int exp = (int)((r >> 23) & 0xffU) - 127;
    u32 sig = (r & 0x007fffffU) | 0x00800000U;
    u64 mag;

    if (f32_is_nan(x))
        return 0;
    if ((r & 0x7fffffffU) == 0)
        return 0;
    if (!is_signed && sign)
        return 0;
    if (exp >= 32) {
        if (is_signed)
            return sign ? 0x80000000U : 0x7fffffffU;
        return 0xffffffffU;
    }
    if (exp < 0)
        return 0;
    mag = (exp >= 23) ? ((u64)sig << (exp - 23)) : ((u64)sig >> (23 - exp));
    if (is_signed) {
        if (sign) {
            if (mag >= 0x80000000ULL) return 0x80000000U;
            return (u32)(0U - (u32)mag);
        }
        if (mag >= 0x7fffffffULL) return 0x7fffffffU;
        return (u32)mag;
    } else {
        if (mag >= 0xffffffffULL) return 0xffffffffU;
        return (u32)mag;
    }
}

static inline u32 emu_vcvt_f64_to_i32(u64 x, int rm, int is_signed) {
    u64 r = emu_vrint_f64(x, rm);
    int sign = (int)((r >> 63) & 1ULL);
    int exp = (int)((r >> 52) & 0x7ffU) - 1023;
    u64 sig = (r & 0x000fffffffffffffULL) | 0x0010000000000000ULL;
    u64 mag;

    if (f64_is_nan(x))
        return 0;
    if ((r & 0x7fffffffffffffffULL) == 0)
        return 0;
    if (!is_signed && sign)
        return 0;
    if (exp >= 32) {
        if (is_signed)
            return sign ? 0x80000000U : 0x7fffffffU;
        return 0xffffffffU;
    }
    if (exp < 0)
        return 0;
    mag = sig >> (52 - exp);
    if (is_signed) {
        if (sign) {
            if (mag >= 0x80000000ULL) return 0x80000000U;
            return (u32)(0U - (u32)mag);
        }
        if (mag >= 0x7fffffffULL) return 0x7fffffffU;
        return (u32)mag;
    } else {
        if (mag >= 0xffffffffULL) return 0xffffffffU;
        return (u32)mag;
    }
}

/* ---------------- Pure-integer 128-bit arithmetic for exact FMA ---------------- */

struct u128 {
    u64 hi;
    u64 lo;
};

static inline struct u128 u128_mul64(u64 a, u64 b) {
    u64 a0 = (u32)a, a1 = a >> 32;
    u64 b0 = (u32)b, b1 = b >> 32;
    u64 p00 = a0 * b0;
    u64 p01 = a0 * b1;
    u64 p10 = a1 * b0;
    u64 p11 = a1 * b1;
    u64 mid = (p00 >> 32) + (u32)p01 + (u32)p10;
    struct u128 r;
    r.lo = (p00 & 0xffffffffULL) | (mid << 32);
    r.hi = p11 + (p01 >> 32) + (p10 >> 32) + (mid >> 32);
    return r;
}

static inline struct u128 u128_add(struct u128 a, struct u128 b) {
    struct u128 r;
    r.lo = a.lo + b.lo;
    r.hi = a.hi + b.hi + (r.lo < a.lo ? 1ULL : 0ULL);
    return r;
}

static inline struct u128 u128_sub(struct u128 a, struct u128 b) {
    struct u128 r;
    r.lo = a.lo - b.lo;
    r.hi = a.hi - b.hi - (a.lo < b.lo ? 1ULL : 0ULL);
    return r;
}

static inline int u128_cmp(struct u128 a, struct u128 b) {
    if (a.hi != b.hi) return (a.hi > b.hi) ? 1 : -1;
    if (a.lo != b.lo) return (a.lo > b.lo) ? 1 : -1;
    return 0;
}

static inline struct u128 u128_shl(struct u128 a, int s) {
    struct u128 r;
    if (s <= 0) return a;
    if (s >= 128) { r.hi = 0; r.lo = 0; return r; }
    if (s >= 64) { r.hi = a.lo << (s - 64); r.lo = 0; return r; }
    r.hi = (a.hi << s) | (a.lo >> (64 - s));
    r.lo = a.lo << s;
    return r;
}

static inline struct u128 u128_shr_sticky(struct u128 a, int s) {
    struct u128 r;
    u64 lost = 0;
    if (s <= 0) return a;
    if (s >= 128) {
        r.hi = 0;
        r.lo = (a.hi | a.lo) ? 1ULL : 0ULL;
        return r;
    }
    if (s >= 64) {
        int s2 = s - 64;
        lost = a.lo | (s2 ? (a.hi & ((1ULL << s2) - 1ULL)) : 0ULL);
        r.hi = 0;
        r.lo = (a.hi >> s2) | (lost ? 1ULL : 0ULL);
        return r;
    }
    lost = a.lo & ((1ULL << s) - 1ULL);
    r.hi = a.hi >> s;
    r.lo = (a.lo >> s) | (a.hi << (64 - s)) | (lost ? 1ULL : 0ULL);
    return r;
}

static inline int clz64(u64 x) {
    int n = 0;
    if (x == 0) return 64;
    if ((x >> 32) == 0) { n += 32; x <<= 32; }
    if ((x >> 48) == 0) { n += 16; x <<= 16; }
    if ((x >> 56) == 0) { n += 8;  x <<= 8;  }
    if ((x >> 60) == 0) { n += 4;  x <<= 4;  }
    if ((x >> 62) == 0) { n += 2;  x <<= 2;  }
    if ((x >> 63) == 0) { n += 1; }
    return n;
}

/* Exact fused multiply-add for IEEE-754 binary32 (round-to-nearest-even) */
static inline u32 emu_fma_f32(u32 a, u32 b, u32 c) {
    int sa = (a >> 31) & 1, sb = (b >> 31) & 1, sc = (c >> 31) & 1;
    int sp = sa ^ sb;
    int ea = (int)((a >> 23) & 0xffU);
    int eb = (int)((b >> 23) & 0xffU);
    int ec = (int)((c >> 23) & 0xffU);
    u32 fa = a & 0x007fffffU, fb = b & 0x007fffffU, fc = c & 0x007fffffU;
    u64 ma, mb, mp, mc;
    int ep, e_c, shift;
    int sr;
    u64 mr;
    int er;

    /* NaN handling */
    if (f32_is_nan(a)) return f32_qnan(a);
    if (f32_is_nan(b)) return f32_qnan(b);
    if (f32_is_nan(c)) return f32_qnan(c);

    /* Infinity & Zero special cases */
    {
        int a_inf = (ea == 255), b_inf = (eb == 255), c_inf = (ec == 255);
        int a_z = (ea == 0 && fa == 0), b_z = (eb == 0 && fb == 0), c_z = (ec == 0 && fc == 0);
        if ((a_inf && b_z) || (b_inf && a_z)) return 0x7fc00000U;
        if (a_inf || b_inf) {
            if (c_inf && sp != sc) return 0x7fc00000U;
            return ((u32)sp << 31) | 0x7f800000U;
        }
        if (c_inf) return c;
        if (a_z || b_z) {
            if (c_z) return ((sp == sc) ? ((u32)sp << 31) : 0U);
            return c;
        }
    }

    /* Normalize a and b */
    if (ea == 0) {
        int lz = clz64((u64)fa) - 40; /* fa in [0..22] */
        ma = (u64)fa << lz;
        ep = 1 - 127 - lz;
    } else {
        ma = (u64)(fa | 0x00800000U);
        ep = ea - 127;
    }
    if (eb == 0) {
        int lz = clz64((u64)fb) - 40;
        mb = (u64)fb << lz;
        ep += 1 - 127 - lz;
    } else {
        mb = (u64)(fb | 0x00800000U);
        ep += eb - 127;
    }

    /* Product mp = ma * mb has binary point at bit 46 (range [2^46, 2^48)) */
    mp = ma * mb;
    if (mp & (1ULL << 47)) {
        ep += 1;
        /* binary point now at bit 47; shift left by 15 -> bit 62 */
        mp <<= 15;
    } else {
        /* binary point at bit 46; shift left by 16 -> bit 62 */
        mp <<= 16;
    }

    if (ec == 0 && fc == 0) {
        /* c == +/-0 */
        sr = sp;
        mr = mp;
        er = ep;
    } else {
        if (ec == 0) {
            int lz = clz64((u64)fc) - 40;
            mc = (u64)fc << lz;
            e_c = 1 - 127 - lz;
        } else {
            mc = (u64)(fc | 0x00800000U);
            e_c = ec - 127;
        }
        /* Align mc binary point to bit 62 (currently at bit 23 -> shl 39) */
        mc <<= 39;

        /* Align exponents in 128-bit so no bits are lost on subtraction */
        {
            struct u128 p128, c128, r128;
            int e_hi;
            p128.hi = mp; p128.lo = 0;
            c128.hi = mc; c128.lo = 0;
            if (ep >= e_c) {
                e_hi = ep;
                c128 = u128_shr_sticky(c128, ep - e_c);
            } else {
                e_hi = e_c;
                p128 = u128_shr_sticky(p128, e_c - ep);
            }
            if (sp == sc) {
                sr = sp;
                r128 = u128_add(p128, c128);
            } else {
                int cmp = u128_cmp(p128, c128);
                if (cmp == 0)
                    return 0U; /* exact cancellation -> +0 in RN */
                if (cmp > 0) {
                    sr = sp;
                    r128 = u128_sub(p128, c128);
                } else {
                    sr = sc;
                    r128 = u128_sub(c128, p128);
                }
            }
            /* Normalize r128 so MSB is at bit 62 of hi (bit 126 overall) */
            if (r128.hi & (1ULL << 63)) {
                r128 = u128_shr_sticky(r128, 1);
                e_hi += 1;
            } else if (r128.hi != 0) {
                int lz = clz64(r128.hi) - 1;
                if (lz > 0) {
                    r128 = u128_shl(r128, lz);
                    e_hi -= lz;
                }
            } else {
                int lz = clz64(r128.lo) + 63;
                r128 = u128_shl(r128, lz);
                e_hi -= lz;
            }
            mr = r128.hi | (r128.lo ? 1ULL : 0ULL);
            er = e_hi;
        }
    }

    /* Now mr has MSB at bit 62, exponent is er. Round to 24 bits (bits 62..39) */
    {
        int exp_field = er + 127;
        if (exp_field <= 0) {
            shift = 1 - exp_field;
            if (shift >= 63) {
                mr = mr ? 1ULL : 0ULL;
            } else {
                u64 lost = mr & ((1ULL << shift) - 1ULL);
                mr = (mr >> shift) | (lost ? 1ULL : 0ULL);
            }
            exp_field = 0;
        }
        {
            u32 sig = (u32)(mr >> 39);
            u64 rem = mr & ((1ULL << 39) - 1ULL);
            u64 half = 1ULL << 38;
            if (rem > half || (rem == half && (sig & 1U))) {
                sig += 1U;
                if (exp_field == 0) {
                    if (sig >= 0x00800000U) exp_field = 1;
                } else if (sig >= 0x01000000U) {
                    sig >>= 1;
                    exp_field += 1;
                }
            }
            if (exp_field >= 255)
                return ((u32)sr << 31) | 0x7f800000U;
            return ((u32)sr << 31) | ((u32)exp_field << 23) | (sig & 0x007fffffU);
        }
    }
}

/* Exact fused multiply-add for IEEE-754 binary64 (round-to-nearest-even) */
static inline u64 emu_fma_f64(u64 a, u64 b, u64 c) {
    int sa = (int)((a >> 63) & 1ULL), sb = (int)((b >> 63) & 1ULL), sc = (int)((c >> 63) & 1ULL);
    int sp = sa ^ sb;
    int ea = (int)((a >> 52) & 0x7ffU);
    int eb = (int)((b >> 52) & 0x7ffU);
    int ec = (int)((c >> 52) & 0x7ffU);
    u64 fa = a & 0x000fffffffffffffULL;
    u64 fb = b & 0x000fffffffffffffULL;
    u64 fc = c & 0x000fffffffffffffULL;
    u64 ma, mb, mc;
    int ep, e_c, er, sr;
    struct u128 p128, c128, r128;

    if (f64_is_nan(a)) return f64_qnan(a);
    if (f64_is_nan(b)) return f64_qnan(b);
    if (f64_is_nan(c)) return f64_qnan(c);

    {
        int a_inf = (ea == 2047), b_inf = (eb == 2047), c_inf = (ec == 2047);
        int a_z = (ea == 0 && fa == 0), b_z = (eb == 0 && fb == 0), c_z = (ec == 0 && fc == 0);
        if ((a_inf && b_z) || (b_inf && a_z)) return 0x7ff8000000000000ULL;
        if (a_inf || b_inf) {
            if (c_inf && sp != sc) return 0x7ff8000000000000ULL;
            return ((u64)sp << 63) | 0x7ff0000000000000ULL;
        }
        if (c_inf) return c;
        if (a_z || b_z) {
            if (c_z) return ((sp == sc) ? ((u64)sp << 63) : 0ULL);
            return c;
        }
    }

    if (ea == 0) {
        int lz = clz64(fa) - 11;
        ma = fa << lz;
        ep = 1 - 1023 - lz;
    } else {
        ma = fa | 0x0010000000000000ULL;
        ep = ea - 1023;
    }
    if (eb == 0) {
        int lz = clz64(fb) - 11;
        mb = fb << lz;
        ep += 1 - 1023 - lz;
    } else {
        mb = fb | 0x0010000000000000ULL;
        ep += eb - 1023;
    }

    /* ma * mb has binary point at bit 104 (hi bit 40, range [40..41]). Shift so MSB is at bit 62 of hi */
    p128 = u128_mul64(ma, mb);
    if (p128.hi & (1ULL << 41)) {
        ep += 1;
        p128 = u128_shl(p128, 21);
    } else {
        p128 = u128_shl(p128, 22);
    }

    if (ec == 0 && fc == 0) {
        sr = sp;
        r128 = p128;
        er = ep;
    } else {
        if (ec == 0) {
            int lz = clz64(fc) - 11;
            mc = fc << lz;
            e_c = 1 - 1023 - lz;
        } else {
            mc = fc | 0x0010000000000000ULL;
            e_c = ec - 1023;
        }
        /* mc has MSB at bit 52 -> shift left by 10 to bit 62 of hi */
        c128.hi = mc << 10;
        c128.lo = 0;

        if (ep >= e_c) {
            er = ep;
            c128 = u128_shr_sticky(c128, ep - e_c);
        } else {
            er = e_c;
            p128 = u128_shr_sticky(p128, e_c - ep);
        }

        if (sp == sc) {
            sr = sp;
            r128 = u128_add(p128, c128);
        } else {
            int cmp = u128_cmp(p128, c128);
            if (cmp == 0) return 0ULL;
            if (cmp > 0) {
                sr = sp;
                r128 = u128_sub(p128, c128);
            } else {
                sr = sc;
                r128 = u128_sub(c128, p128);
            }
        }

        if (r128.hi & (1ULL << 63)) {
            r128 = u128_shr_sticky(r128, 1);
            er += 1;
        } else if (r128.hi != 0) {
            int lz = clz64(r128.hi) - 1;
            if (lz > 0) {
                r128 = u128_shl(r128, lz);
                er -= lz;
            }
        } else {
            int lz = clz64(r128.lo) + 63;
            r128 = u128_shl(r128, lz);
            er -= lz;
        }
    }

    /* Collapse sticky from lo into bit 0 of hi (hi has MSB at bit 62, 53 sig bits are 62..10, rem is 9..0) */
    {
        int exp_field = er + 1023;
        u64 mr;
        if (exp_field <= 0) {
            r128 = u128_shr_sticky(r128, 1 - exp_field);
            exp_field = 0;
        }
        mr = r128.hi | (r128.lo ? 1ULL : 0ULL);
        {
            u64 sig = mr >> 10;
            u64 rem = mr & 0x3ffULL;
            u64 half = 0x200ULL;
            if (rem > half || (rem == half && (sig & 1ULL))) {
                sig += 1ULL;
                if (exp_field == 0) {
                    if (sig >= 0x0010000000000000ULL) exp_field = 1;
                } else if (sig >= 0x0020000000000000ULL) {
                    sig >>= 1;
                    exp_field += 1;
                }
            }
            if (exp_field >= 2047)
                return ((u64)sr << 63) | 0x7ff0000000000000ULL;
            return ((u64)sr << 63) | ((u64)exp_field << 52) | (sig & 0x000fffffffffffffULL);
        }
    }
}

/* ---------------- VFP Register Accessors (on fpregs[32]) ---------------- */

static inline u32 vfp_get_s(const u64 *fpregs, int s) {
    u64 d = fpregs[s >> 1];
    return (s & 1) ? (u32)(d >> 32) : (u32)d;
}

static inline void vfp_set_s(u64 *fpregs, int s, u32 val) {
    u64 d = fpregs[s >> 1];
    if (s & 1)
        fpregs[s >> 1] = (d & 0xffffffffULL) | ((u64)val << 32);
    else
        fpregs[s >> 1] = (d & 0xffffffff00000000ULL) | (u64)val;
}

/* ---------------- Unified Instruction Emulators ---------------- */

static inline int armv8_rm_decode(u32 rm_bits) {
    /* ARMv8 rm field: 00=A, 01=N, 10=P, 11=M */
    switch (rm_bits & 3U) {
    case 0: return RM_RA;
    case 1: return RM_RN;
    case 2: return RM_RP;
    default: return RM_RM;
    }
}

/*
 * Emulate a 32-bit VFPv4 / ARMv8-A32 scalar VFP instruction (ARM or Thumb-2).
 * For Thumb-2, pass t32 = (hw1 << 16) | hw2 with is_thumb=1.
 * Returns 0 if handled, -1 if unrecognized.
 */
static inline int emu_scalar_vfp(u32 instr, int is_thumb, u32 *cpsr_p,
                                 u64 *fpregs, u32 fpscr, struct emu_stats *st) {
    int sz = (instr >> 8) & 1;
    int D = (instr >> 22) & 1;
    int Vn = (instr >> 16) & 0xf;
    int Vd = (instr >> 12) & 0xf;
    int N = (instr >> 7) & 1;
    int op = (instr >> 6) & 1;
    int M = (instr >> 5) & 1;
    int Vm = instr & 0xf;
    int d = sz ? ((D << 4) | Vd) : ((Vd << 1) | D);
    int n = sz ? ((N << 4) | Vn) : ((Vn << 1) | N);
    int m = sz ? ((M << 4) | Vm) : ((Vm << 1) | M);
    u32 cond = instr >> 28;
    int is_uncond_v8 = (cond == 0xf);

    /* Check conditional execution for conditional VFP instructions */
    if (!is_uncond_v8) {
        int pass = is_thumb ? thumb_it_passes(*cpsr_p) : arm_cond_passes(cond, *cpsr_p);
        if (!pass) {
            /* Still validate that this really IS one of our emulated opcodes before skipping */
            if (((instr & 0x0fb00e10U) == 0x0ea00a00U) ||
                ((instr & 0x0fb00e10U) == 0x0e900a00U) ||
                ((instr & 0x0fbe0e50U) == 0x0eb60a40U)) {
                st->skipped_cond_cnt++;
                return 0;
            }
            return -1;
        }
    }

    /* 1. VFPv4 Scalar VFMA / VFMS (0x.ea00a00) and VFNMA / VFNMS (0x.e900a00) */
    if (!is_uncond_v8 && (((instr & 0x0fb00e10U) == 0x0ea00a00U) ||
                          ((instr & 0x0fb00e10U) == 0x0e900a00U))) {
        int is_neg_acc = ((instr & 0x00300000U) == 0x00100000U); /* VFNM* */
        int neg_prod = op ^ 0; /* VFMS (op=1) and VFNMA (op=1) negate product */
        if (!sz) {
            u32 va = vfp_get_s(fpregs, n);
            u32 vb = vfp_get_s(fpregs, m);
            u32 vc = vfp_get_s(fpregs, d);
            if (neg_prod) va ^= 0x80000000U;
            if (is_neg_acc) vc ^= 0x80000000U;
            vfp_set_s(fpregs, d, emu_fma_f32(va, vb, vc));
        } else {
            u64 va = fpregs[n];
            u64 vb = fpregs[m];
            u64 vc = fpregs[d];
            if (neg_prod) va ^= 0x8000000000000000ULL;
            if (is_neg_acc) vc ^= 0x8000000000000000ULL;
            fpregs[d] = emu_fma_f64(va, vb, vc);
        }
        st->vfma_cnt++;
        return 0;
    }

    /* 2. ARMv8 VRINT{Z,R,X} (conditional, 0x.eb60a40 / 0x.eb70a40) */
    if (!is_uncond_v8 && ((instr & 0x0fbe0e50U) == 0x0eb60a40U)) {
        int bit16 = (instr >> 16) & 1;
        int bit7 = (instr >> 7) & 1;
        int rm;
        if (bit16 && bit7)
            return -1; /* undefined encoding */
        if (!bit16 && bit7)
            rm = RM_RZ; /* VRINTZ */
        else
            rm = (int)((fpscr >> 22) & 3U); /* VRINTR / VRINTX use FPSCR.RMode */
        if (!sz)
            vfp_set_s(fpregs, d, emu_vrint_f32(vfp_get_s(fpregs, m), rm));
        else
            fpregs[d] = emu_vrint_f64(fpregs[m], rm);
        st->vrint_cnt++;
        return 0;
    }

    /* 3. ARMv8 Unconditional VSEL{EQ,VS,GE,GT} (0xfe000a00) */
    if (is_uncond_v8 && ((instr & 0xff800e50U) == 0xfe000a00U)) {
        u32 cc = (instr >> 20) & 3U;
        u32 arm_cc = (cc == 0) ? 0U : (cc == 1) ? 6U : (cc == 2) ? 10U : 12U;
        int take_n = arm_cond_passes(arm_cc, *cpsr_p);
        if (!sz)
            vfp_set_s(fpregs, d, take_n ? vfp_get_s(fpregs, n) : vfp_get_s(fpregs, m));
        else
            fpregs[d] = take_n ? fpregs[n] : fpregs[m];
        st->vsel_cnt++;
        return 0;
    }

    /* 4. ARMv8 Unconditional VMAXNM / VMINNM (0xfe800a00) */
    if (is_uncond_v8 && ((instr & 0xffb00e10U) == 0xfe800a00U)) {
        if (!sz)
            vfp_set_s(fpregs, d, emu_maxminnm_f32(vfp_get_s(fpregs, n), vfp_get_s(fpregs, m), op));
        else
            fpregs[d] = emu_maxminnm_f64(fpregs[n], fpregs[m], op);
        st->vmaxnm_cnt++;
        return 0;
    }

    /* 5. ARMv8 Unconditional VRINT{A,N,P,M} (0xfeb80a40) */
    if (is_uncond_v8 && ((instr & 0xffbc0ed0U) == 0xfeb80a40U)) {
        int rm = armv8_rm_decode((instr >> 16) & 3U);
        if (!sz)
            vfp_set_s(fpregs, d, emu_vrint_f32(vfp_get_s(fpregs, m), rm));
        else
            fpregs[d] = emu_vrint_f64(fpregs[m], rm);
        st->vrint_cnt++;
        return 0;
    }

    /* 6. ARMv8 Unconditional VCVT{A,N,P,M}.{s32,u32}.{f32,f64} (0xfebc0a40) */
    if (is_uncond_v8 && ((instr & 0xffbc0e50U) == 0xfebc0a40U)) {
        int rm = armv8_rm_decode((instr >> 16) & 3U);
        int is_signed = (instr >> 7) & 1;
        int sd = (Vd << 1) | D; /* Destination is always 32-bit S reg */
        u32 res;
        if (!sz)
            res = emu_vcvt_f32_to_i32(vfp_get_s(fpregs, m), rm, is_signed);
        else
            res = emu_vcvt_f64_to_i32(fpregs[m], rm, is_signed);
        vfp_set_s(fpregs, sd, res);
        st->vcvt_cnt++;
        return 0;
    }

    return -1;
}

/*
 * Emulate a 32-bit NEON AdvSIMD VFPv4/ARMv8 instruction.
 * For Thumb-2, normalize hw1 0xef.. -> 0xf2.. and 0xff.. -> 0xf3.. before passing.
 */
static inline int emu_neon_vfp(u32 w, u64 *fpregs, struct emu_stats *st) {
    /* 1. NEON VFMA.f32 / VFMS.f32: (w & 0xff900f10) == 0xf2000c10 */
    if ((w & 0xff900f10U) == 0xf2000c10U) {
        int is_sub = (w >> 21) & 1;
        int Q = (w >> 6) & 1;
        int d = ((w >> 18) & 0x10) | ((w >> 12) & 0xf);
        int n = ((w >> 3) & 0x10) | ((w >> 16) & 0xf);
        int m = ((w >> 1) & 0x10) | (w & 0xf);
        int lanes = Q ? 4 : 2;
        int i;
        if (Q && ((d & 1) || (n & 1) || (m & 1)))
            return -1;
        for (i = 0; i < lanes; i++) {
            int sd = (d << 1) + i;
            int sn = (n << 1) + i;
            int sm = (m << 1) + i;
            u32 va = vfp_get_s(fpregs, sn);
            u32 vb = vfp_get_s(fpregs, sm);
            u32 vc = vfp_get_s(fpregs, sd);
            if (is_sub) va ^= 0x80000000U;
            vfp_set_s(fpregs, sd, emu_fma_f32(va, vb, vc));
        }
        st->neon_cnt++;
        return 0;
    }

    /* 2. NEON VMAXNM.f32 / VMINNM.f32: (w & 0xff900f10) == 0xf3000f10 */
    if ((w & 0xff900f10U) == 0xf3000f10U) {
        int is_min = (w >> 21) & 1;
        int Q = (w >> 6) & 1;
        int d = ((w >> 18) & 0x10) | ((w >> 12) & 0xf);
        int n = ((w >> 3) & 0x10) | ((w >> 16) & 0xf);
        int m = ((w >> 1) & 0x10) | (w & 0xf);
        int lanes = Q ? 4 : 2;
        int i;
        if (Q && ((d & 1) || (n & 1) || (m & 1)))
            return -1;
        for (i = 0; i < lanes; i++) {
            int sd = (d << 1) + i;
            int sn = (n << 1) + i;
            int sm = (m << 1) + i;
            vfp_set_s(fpregs, sd, emu_maxminnm_f32(vfp_get_s(fpregs, sn), vfp_get_s(fpregs, sm), is_min));
        }
        st->neon_cnt++;
        return 0;
    }

    /* 3. NEON VRINT{N,X,A,Z,M,P}.f32: (w & 0xffbf0810) == 0xf3ba0000, bit10=1 */
    if ((w & 0xffbf0c10U) == 0xf3ba0400U) {
        u32 op2 = (w >> 7) & 0xfU;
        int rm;
        int Q = (w >> 6) & 1;
        int d = ((w >> 18) & 0x10) | ((w >> 12) & 0xf);
        int m = ((w >> 1) & 0x10) | (w & 0xf);
        int lanes = Q ? 4 : 2;
        int i;
        switch (op2) {
        case 0x8: rm = RM_RN; break; /* VRINTN */
        case 0x9: rm = RM_RN; break; /* VRINTX (NEON always uses RN) */
        case 0xa: rm = RM_RA; break; /* VRINTA */
        case 0xb: rm = RM_RZ; break; /* VRINTZ */
        case 0xd: rm = RM_RM; break; /* VRINTM */
        case 0xf: rm = RM_RP; break; /* VRINTP */
        default: return -1;
        }
        if (Q && ((d & 1) || (m & 1)))
            return -1;
        for (i = 0; i < lanes; i++) {
            int sd = (d << 1) + i;
            int sm = (m << 1) + i;
            vfp_set_s(fpregs, sd, emu_vrint_f32(vfp_get_s(fpregs, sm), rm));
        }
        st->neon_cnt++;
        return 0;
    }

    /* 4. NEON VCVT{A,N,P,M}.{s32,u32}.f32: (w & 0xffbf0c10) == 0xf3bb0000 */
    if ((w & 0xffbf0c10U) == 0xf3bb0000U) {
        u32 op2 = (w >> 7) & 0x7U; /* bits[9:7]: 0=A.s, 1=A.u, 2=N.s, 3=N.u, 4=P.s, 5=P.u, 6=M.s, 7=M.u */
        int rm = armv8_rm_decode(op2 >> 1);
        int is_signed = !(op2 & 1);
        int Q = (w >> 6) & 1;
        int d = ((w >> 18) & 0x10) | ((w >> 12) & 0xf);
        int m = ((w >> 1) & 0x10) | (w & 0xf);
        int lanes = Q ? 4 : 2;
        int i;
        if (Q && ((d & 1) || (m & 1)))
            return -1;
        for (i = 0; i < lanes; i++) {
            int sd = (d << 1) + i;
            int sm = (m << 1) + i;
            vfp_set_s(fpregs, sd, emu_vcvt_f32_to_i32(vfp_get_s(fpregs, sm), rm, is_signed));
        }
        st->neon_cnt++;
        return 0;
    }

    return -1;
}

#endif /* ARMV8_EMU_CORE_H */
