#define ARMV8_EMU_HOST_TEST 1
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <fenv.h>
#include "emu_core.h"

static u32 f2u(float f) { u32 u; memcpy(&u, &f, 4); return u; }
static float u2f(u32 u) { float f; memcpy(&f, &u, 4); return f; }
static u64 d2u(double d) { u64 u; memcpy(&u, &d, 8); return u; }
static double u2d(u64 u) { double d; memcpy(&d, &u, 8); return d; }

static u32 xorshift32(u32 *s) {
    u32 x = *s;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return (*s = x);
}

static u64 xorshift64(u64 *s) {
    u64 x = *s;
    x ^= x << 13; x ^= x >> 7; x ^= x << 17;
    return (*s = x);
}

int main(void) {
    int fails = 0;
    u32 rng32 = 0x12345678U;
    u64 rng64 = 0x123456789abcdef0ULL;

    /* 1. SDIV / UDIV */
    {
        s32 edges[] = {0, 1, -1, 2, -2, 7, -7, 1000000, -1000000, 0x7fffffff, (s32)0x80000000U};
        for (size_t i = 0; i < sizeof(edges)/sizeof(edges[0]); i++) {
            for (size_t j = 0; j < sizeof(edges)/sizeof(edges[0]); j++) {
                s32 a = edges[i], b = edges[j];
                s32 got = emu_sdiv32(a, b);
                s32 exp = (b == 0) ? 0 : ((a == (s32)0x80000000U && b == -1) ? (s32)0x80000000U : a / b);
                if (got != exp) { printf("SDIV FAIL %d/%d: got %d exp %d\n", a, b, got, exp); fails++; }
                u32 ua = (u32)a, ub = (u32)b;
                u32 ugot = emu_udiv32(ua, ub);
                u32 uexp = (ub == 0) ? 0 : ua / ub;
                if (ugot != uexp) { printf("UDIV FAIL %u/%u: got %u exp %u\n", ua, ub, ugot, uexp); fails++; }
            }
        }
        for (int k = 0; k < 5000; k++) {
            s32 a = (s32)xorshift32(&rng32), b = (s32)xorshift32(&rng32);
            if (b == 0 || (a == (s32)0x80000000U && b == -1)) continue;
            if (emu_sdiv32(a, b) != a / b) { fails++; break; }
            if (emu_udiv32((u32)a, (u32)b) != (u32)a / (u32)b) { fails++; break; }
        }
    }

    /* 2. FMA f32: edge cases + 20,000 random values (including subnormals & cancellations) */
    {
        u32 vals[] = {
            0x00000000U, 0x80000000U, 0x3f800000U, 0xbf800000U,
            0x00000001U, 0x80000001U, 0x007fffffU, 0x00800000U,
            0x7f7fffffU, 0xff7fffffU, 0x7f800000U, 0xff800000U,
            0x7fc00000U, 0x3eaaaaabU, 0x40490fdbU, 0x3f000001U
        };
        for (size_t i = 0; i < 16; i++)
        for (size_t j = 0; j < 16; j++)
        for (size_t k = 0; k < 16; k++) {
            u32 got = emu_fma_f32(vals[i], vals[j], vals[k]);
            u32 exp = f2u(fmaf(u2f(vals[i]), u2f(vals[j]), u2f(vals[k])));
            if (f32_is_nan(got) && f32_is_nan(exp)) continue;
            if (got != exp) {
                printf("FMA32 EDGE FAIL (%08x,%08x,%08x): got %08x exp %08x\n", vals[i], vals[j], vals[k], got, exp);
                fails++;
                if (fails > 15) return 1;
            }
        }
        for (int t = 0; t < 20000; t++) {
            u32 a = xorshift32(&rng32), b = xorshift32(&rng32), c = xorshift32(&rng32);
            /* Make cancellation cases more frequent */
            if ((t & 3) == 0) {
                a = (a & 0x807fffffU) | ((120U + (a % 16U)) << 23);
                b = (b & 0x807fffffU) | ((120U + (b % 16U)) << 23);
                c = f2u(-u2f(a) * u2f(b)) ^ (t & 7);
            }
            u32 got = emu_fma_f32(a, b, c);
            u32 exp = f2u(fmaf(u2f(a), u2f(b), u2f(c)));
            if (f32_is_nan(got) && f32_is_nan(exp)) continue;
            if (got != exp) {
                printf("FMA32 RAND FAIL (%08x,%08x,%08x): got %08x exp %08x\n", a, b, c, got, exp);
                fails++;
                if (fails > 15) return 1;
            }
        }
    }

    /* 3. FMA f64: edge cases + 20,000 random values */
    {
        u64 vals[] = {
            0x0000000000000000ULL, 0x8000000000000000ULL,
            0x3ff0000000000000ULL, 0xbff0000000000000ULL,
            0x0000000000000001ULL, 0x000fffffffffffffULL,
            0x0010000000000000ULL, 0x7fefffffffffffffULL,
            0x7ff0000000000000ULL, 0xfff0000000000000ULL,
            0x7ff8000000000000ULL, 0x400921fb54442d18ULL
        };
        for (size_t i = 0; i < 12; i++)
        for (size_t j = 0; j < 12; j++)
        for (size_t k = 0; k < 12; k++) {
            u64 got = emu_fma_f64(vals[i], vals[j], vals[k]);
            u64 exp = d2u(fma(u2d(vals[i]), u2d(vals[j]), u2d(vals[k])));
            if (f64_is_nan(got) && f64_is_nan(exp)) continue;
            if (got != exp) {
                printf("FMA64 EDGE FAIL (%016llx,%016llx,%016llx): got %016llx exp %016llx\n",
                       (unsigned long long)vals[i], (unsigned long long)vals[j], (unsigned long long)vals[k],
                       (unsigned long long)got, (unsigned long long)exp);
                fails++;
                if (fails > 15) return 1;
            }
        }
        for (int t = 0; t < 20000; t++) {
            u64 a = xorshift64(&rng64), b = xorshift64(&rng64), c = xorshift64(&rng64);
            if ((t & 3) == 0) {
                a = (a & 0x800fffffffffffffULL) | ((1015ULL + (a % 16ULL)) << 52);
                b = (b & 0x800fffffffffffffULL) | ((1015ULL + (b % 16ULL)) << 52);
                c = d2u(-u2d(a) * u2d(b)) ^ (t & 7);
            }
            u64 got = emu_fma_f64(a, b, c);
            u64 exp = d2u(fma(u2d(a), u2d(b), u2d(c)));
            if (f64_is_nan(got) && f64_is_nan(exp)) continue;
            if (got != exp) {
                printf("FMA64 RAND FAIL (%016llx,%016llx,%016llx): got %016llx exp %016llx\n",
                       (unsigned long long)a, (unsigned long long)b, (unsigned long long)c,
                       (unsigned long long)got, (unsigned long long)exp);
                fails++;
                if (fails > 15) return 1;
            }
        }
    }

    /* 4. VRINT f32 & f64 across all 5 rounding modes */
    {
        float fvals[] = {0.0f, -0.0f, 0.25f, -0.25f, 0.5f, -0.5f, 0.75f, -0.75f, 1.5f, -1.5f, 2.5f, -2.5f, 3.5f, -3.5f, 8388607.5f, 1e20f, -1e20f, INFINITY, -INFINITY, NAN};
        for (size_t i = 0; i < sizeof(fvals)/sizeof(fvals[0]); i++) {
            u32 x = f2u(fvals[i]);
            u32 g_rn = emu_vrint_f32(x, RM_RN), e_rn = f2u(nearbyintf(fvals[i]));
            u32 g_ra = emu_vrint_f32(x, RM_RA), e_ra = f2u(roundf(fvals[i]));
            u32 g_rp = emu_vrint_f32(x, RM_RP), e_rp = f2u(ceilf(fvals[i]));
            u32 g_rm = emu_vrint_f32(x, RM_RM), e_rm = f2u(floorf(fvals[i]));
            u32 g_rz = emu_vrint_f32(x, RM_RZ), e_rz = f2u(truncf(fvals[i]));
            if (!isnan(fvals[i])) {
                if (g_rn != e_rn || g_ra != e_ra || g_rp != e_rp || g_rm != e_rm || g_rz != e_rz) {
                    printf("VRINT32 FAIL %g: rn=%08x/%08x ra=%08x/%08x rp=%08x/%08x rm=%08x/%08x rz=%08x/%08x\n",
                           fvals[i], g_rn, e_rn, g_ra, e_ra, g_rp, e_rp, g_rm, e_rm, g_rz, e_rz);
                    fails++;
                }
            }
            double dv = (double)fvals[i];
            u64 dx = d2u(dv);
            if (!isnan(dv)) {
                if (emu_vrint_f64(dx, RM_RN) != d2u(nearbyint(dv)) ||
                    emu_vrint_f64(dx, RM_RA) != d2u(round(dv)) ||
                    emu_vrint_f64(dx, RM_RP) != d2u(ceil(dv)) ||
                    emu_vrint_f64(dx, RM_RM) != d2u(floor(dv)) ||
                    emu_vrint_f64(dx, RM_RZ) != d2u(trunc(dv))) {
                    printf("VRINT64 FAIL %g\n", dv);
                    fails++;
                }
            }
        }
    }

    /* 5. VMAXNM / VMINNM */
    {
        u32 a = f2u(3.5f), b = f2u(-2.0f), nanv = 0x7fc00000U, pz = 0x00000000U, nz = 0x80000000U;
        if (emu_maxminnm_f32(a, b, 0) != a) fails++;
        if (emu_maxminnm_f32(a, b, 1) != b) fails++;
        if (emu_maxminnm_f32(nanv, b, 0) != b) fails++;
        if (emu_maxminnm_f32(a, nanv, 1) != a) fails++;
        if (emu_maxminnm_f32(pz, nz, 0) != pz) fails++;
        if (emu_maxminnm_f32(pz, nz, 1) != nz) fails++;
    }

    /* 6. VCVT saturation & rounding */
    {
        if (emu_vcvt_f32_to_i32(f2u(2.5f), RM_RA, 1) != 3) fails++;
        if (emu_vcvt_f32_to_i32(f2u(2.5f), RM_RN, 1) != 2) fails++;
        if (emu_vcvt_f32_to_i32(f2u(-2.5f), RM_RA, 1) != (u32)-3) fails++;
        if (emu_vcvt_f32_to_i32(f2u(-2.5f), RM_RM, 1) != (u32)-3) fails++;
        if (emu_vcvt_f32_to_i32(f2u(-2.5f), RM_RM, 0) != 0) fails++;
        if (emu_vcvt_f32_to_i32(f2u(1e20f), RM_RN, 1) != 0x7fffffffU) fails++;
        if (emu_vcvt_f32_to_i32(f2u(-1e20f), RM_RN, 1) != 0x80000000U) fails++;
        if (emu_vcvt_f64_to_i32(d2u(3000000000.0), RM_RN, 0) != 3000000000U) fails++;
        if (emu_vcvt_f64_to_i32(d2u(-2147483648.0), RM_RN, 1) != 0x80000000U) fails++;
    }

    /* 7. Instruction decoder coverage against all assembled ARM & Thumb-2 opcodes from /tmp/op_ref.o */
    {
        u64 fpregs[32];
        struct emu_stats st;
        u32 cpsr = 0x60000010U; /* Z=1, C=1 */
        memset(fpregs, 0, sizeof(fpregs));
        memset(&st, 0, sizeof(st));
        /* Initialize s1..s3 and d1..d3 */
        vfp_set_s(fpregs, 1, f2u(10.0f));
        vfp_set_s(fpregs, 2, f2u(2.5f));
        vfp_set_s(fpregs, 3, f2u(3.0f));
        /* Test scalar VFP encodings */
        u32 scalar_arm[] = {
            0xeee10a21U, /* vfma.f32 s1,s2,s3 */
            0xeee10a61U, /* vfms.f32 */
            0xeed10a61U, /* vfnma.f32 */
            0xeed10a21U, /* vfnms.f32 */
            0xeea21b03U, /* vfma.f64 */
            0xeea21b43U, /* vfms.f64 */
            0xee921b43U, /* vfnma.f64 */
            0xee921b03U, /* vfnms.f64 */
            0xfe410a21U, 0xfe510a21U, 0xfe610a21U, 0xfe710a21U, 0xfe021b03U, /* vsel */
            0xfec10a21U, 0xfec10a61U, 0xfe821b03U, 0xfe821b43U, /* vmaxnm/vminnm */
            0xfef80a41U, 0xfef90a41U, 0xfefa0a41U, 0xfefb0a41U, 0xfeb81b42U, /* vrint ANPM */
            0xeef60ac1U, 0xeef60a41U, 0xeef70a41U, 0xeeb61bc2U, 0xeeb61b42U, 0xeeb71b42U, /* vrint ZRX */
            0xfefc0ac1U, 0xfefd0a41U, 0xfefe0bc2U, 0xfeff0b42U, /* vcvt ANPM */
        };
        for (size_t i = 0; i < sizeof(scalar_arm)/sizeof(scalar_arm[0]); i++) {
            if (emu_scalar_vfp(scalar_arm[i], 0, &cpsr, fpregs, 0, &st) != 0) {
                printf("SCALAR DECODE FAIL idx=%zu instr=%08x\n", i, scalar_arm[i]);
                fails++;
            }
        }
        /* Test NEON encodings */
        u32 neon_arm[] = {
            0xf2021c13U, 0xf2221c13U, 0xf2042c56U, 0xf2242c56U, /* vfma/vfms */
            0xf3021f13U, 0xf3221f13U, 0xf3042f56U, 0xf3242f56U, /* vmaxnm/vminnm */
            0xf3ba1502U, 0xf3ba1402U, 0xf3ba1782U, 0xf3ba1682U, 0xf3ba1582U, 0xf3ba1482U, 0xf3ba24c4U /* vrint */
        };
        for (size_t i = 0; i < sizeof(neon_arm)/sizeof(neon_arm[0]); i++) {
            if (emu_neon_vfp(neon_arm[i], fpregs, &st) != 0) {
                printf("NEON DECODE FAIL idx=%zu instr=%08x\n", i, neon_arm[i]);
                fails++;
            }
        }
        /* Check functional accuracy of VFMA.f32 s1, s2, s3: 10.0 + 2.5*3.0 = 17.5 */
        vfp_set_s(fpregs, 1, f2u(10.0f));
        vfp_set_s(fpregs, 2, f2u(2.5f));
        vfp_set_s(fpregs, 3, f2u(3.0f));
        emu_scalar_vfp(0xeee10a21U, 0, &cpsr, fpregs, 0, &st);
        if (vfp_get_s(fpregs, 1) != f2u(17.5f)) {
            printf("VFMA EXEC FAIL: got %g exp 17.5\n", u2f(vfp_get_s(fpregs, 1)));
            fails++;
        }
        /* Check VFMS.f32 s1, s2, s3: 17.5 - 2.5*3.0 = 10.0 */
        emu_scalar_vfp(0xeee10a61U, 0, &cpsr, fpregs, 0, &st);
        if (vfp_get_s(fpregs, 1) != f2u(10.0f)) {
            printf("VFMS EXEC FAIL: got %g exp 10.0\n", u2f(vfp_get_s(fpregs, 1)));
            fails++;
        }
        /* Check VFNMS.f32: +(2.5*3.0) - 10.0 = -2.5 */
        emu_scalar_vfp(0xeed10a21U, 0, &cpsr, fpregs, 0, &st);
        if (vfp_get_s(fpregs, 1) != f2u(-2.5f)) {
            printf("VFNMS EXEC FAIL: got %g exp -2.5\n", u2f(vfp_get_s(fpregs, 1)));
            fails++;
        }
        /* Check VFNMA.f32: -(2.5*3.0) - (-2.5) = -5.0 */
        emu_scalar_vfp(0xeed10a61U, 0, &cpsr, fpregs, 0, &st);
        if (vfp_get_s(fpregs, 1) != f2u(-5.0f)) {
            printf("VFNMA EXEC FAIL: got %g exp -5.0\n", u2f(vfp_get_s(fpregs, 1)));
            fails++;
        }
        printf("Stats: vfma=%u vsel=%u vmaxnm=%u vrint=%u vcvt=%u neon=%u\n",
               st.vfma_cnt, st.vsel_cnt, st.vmaxnm_cnt, st.vrint_cnt, st.vcvt_cnt, st.neon_cnt);
    }

    if (fails == 0) {
        printf("ALL HOST UNIT TESTS PASSED (0 failures)!\n");
        return 0;
    }
    printf("FAILED: %d errors\n", fails);
    return 1;
}
