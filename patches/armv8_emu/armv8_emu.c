/*
 * armv8_emu.c - Linux 3.0.101 ARMv7VE / ARMv8-A32 instruction emulator LKM
 * Target kernel: 3.0.101-hikuii597-ge604934cd02 SMP preempt mod_unload ARMv7 p2v8 (GT-N7000 Cortex-A9)
 *
 * Emulates user-mode instructions absent on Cortex-A9:
 *  - ARM & Thumb-2 SDIV / UDIV (with ARM cond & Thumb IT-state)
 *  - ARM & Thumb-2 VFPv4 scalar VFMA / VFMS / VFNMA / VFNMS (.f32 / .f64)
 *  - ARM & Thumb-2 ARMv8-A32 scalar VSEL, VMAXNM, VMINNM, VRINT{A,N,P,M,Z,R,X}, VCVT{A,N,P,M}
 *  - ARM & Thumb-2 NEON VFMA / VFMS, VMAXNM / VMINNM, VRINT*, VCVT* (.f32, D & Q regs)
 */

#include "emu_core.h"

/* ---------------- Kernel 3.0.101-hikuii597-ge604934cd02 ABI ---------------- */

#define KADDR_REGISTER_UNDEF_HOOK   0xc0ced778UL
#define KADDR_UNREGISTER_UNDEF_HOOK 0xc0ced7e4UL
#define KADDR_VFP_SYNC_HWSTATE      0xc0ce28c8UL
#define KADDR_VFP_FLUSH_HWSTATE     0xc0ce2b60UL

#define THREAD_VFPSTATE_OFFSET      0x1a8U
#define USER_TASK_SIZE              0xbf000000UL

#define PSR_MODE_MASK               0x0000001fU
#define PSR_USR_MODE                0x00000010U
#define PSR_T_BIT                   0x00000020U
#define CPSR_USR_MASK               (PSR_T_BIT | PSR_MODE_MASK)
#define CPSR_USR_ARM                (PSR_USR_MODE)
#define CPSR_USR_THUMB              (PSR_T_BIT | PSR_USR_MODE)

/* Exported kernel symbols (present in __ksymtab) */
extern int printk(const char *fmt, ...);
extern unsigned long __copy_from_user(void *to, const void *from, unsigned long n);

struct list_head {
    struct list_head *next;
    struct list_head *prev;
};

struct pt_regs {
    u32 uregs[18]; /* 0..12=r0..r12, 13=sp, 14=lr, 15=pc, 16=cpsr, 17=ORIG_r0 */
};

struct undef_hook {
    struct list_head node;
    u32 instr_mask;
    u32 instr_val;
    u32 cpsr_mask;
    u32 cpsr_val;
    int (*fn)(struct pt_regs *regs, u32 instr);
};

struct vfp_hard_struct {
    u64 fpregs[32];
    u32 fpexc;
    u32 fpscr;
    u32 fpinst;
    u32 fpinst2;
    u32 cpu;
};

typedef void (*register_undef_hook_fn)(struct undef_hook *hook);
typedef void (*unregister_undef_hook_fn)(struct undef_hook *hook);
typedef void (*vfp_hwstate_fn)(void *thread_info);

static inline void *get_current_thread_info(void) {
    u32 sp;
    __asm__ __volatile__("mov %0, sp" : "=r"(sp));
    return (void *)(sp & ~0x1fffU);
}

static inline struct vfp_hard_struct *vfp_acquire_state(void) {
    void *ti = get_current_thread_info();
    ((vfp_hwstate_fn)KADDR_VFP_SYNC_HWSTATE)(ti);
    ((vfp_hwstate_fn)KADDR_VFP_FLUSH_HWSTATE)(ti);
    return (struct vfp_hard_struct *)((char *)ti + THREAD_VFPSTATE_OFFSET);
}

static inline int read_user_u16(u32 addr, u16 *val) {
    if (addr >= USER_TASK_SIZE || (addr & 1U))
        return -1;
    if (__copy_from_user(val, (const void *)addr, 2) != 0)
        return -1;
    return 0;
}

static struct emu_stats g_stats;
static u32 g_unhandled_logs;

static void log_unhandled(const char *tag, u32 instr, struct pt_regs *regs) {
    if (g_unhandled_logs < 32) {
        g_unhandled_logs++;
        printk("armv8_emu: unhandled %s instr=0x%08x pc=0x%08x cpsr=0x%08x\n",
               tag, instr, regs->uregs[15], regs->uregs[16]);
    }
}

/* ---------------- Hook 1: ARM SDIV / UDIV ---------------- */
static int hook_arm_div_fn(struct pt_regs *regs, u32 instr) {
    u32 cond = instr >> 28;
    if (cond == 0xf)
        return 1;
    if (arm_cond_passes(cond, regs->uregs[16])) {
        int is_u = (instr >> 21) & 1;
        int rd = (instr >> 16) & 0xf;
        int rm = (instr >> 8) & 0xf;
        int rn = instr & 0xf;
        if (rd == 15 || rm == 15 || rn == 15)
            return 1;
        if (is_u) {
            regs->uregs[rd] = emu_udiv32(regs->uregs[rn], regs->uregs[rm]);
            g_stats.udiv_cnt++;
        } else {
            regs->uregs[rd] = (u32)emu_sdiv32((s32)regs->uregs[rn], (s32)regs->uregs[rm]);
            g_stats.sdiv_cnt++;
        }
    } else {
        g_stats.skipped_cond_cnt++;
    }
    regs->uregs[15] += 4;
    return 0;
}

/* ---------------- Unified Thumb-2 Hook (SDIV/UDIV + VFP/NEON post-vfp_entry) ---------------- */
/*
 * Linux 3.0.101 entry-armv.S / vfphw.S quirk:
 *  - Non-VFP Thumb-2 (SDIV/UDIV) bypasses vfp_entry -> regs->pc == PC, instr == hw1, advance += 4.
 *  - VFP/NEON Thumb-2 passes through vfp_entry (which stores r2 = PC+4 into regs->pc) and then
 *    do_undefinstr subtracts 2 -> regs->pc == PC+2, instr == hw2, hw1 is at PC-2, advance += 2!
 */
static int hook_thumb_all_fn(struct pt_regs *regs, u32 instr) {
    u16 other = 0;

    /* Case A: Thumb-2 SDIV / UDIV (hw1 == 0xfb9x / 0xfbbx, regs->pc == PC) */
    if ((instr & 0xffd0U) == 0xfb90U) {
        if (read_user_u16(regs->uregs[15] + 2, &other) != 0)
            return 1;
        if ((other & 0xf0f0U) != 0xf0f0U)
            return 1;
        if (thumb_it_passes(regs->uregs[16])) {
            int is_u = (instr >> 5) & 1;
            int rn = instr & 0xf;
            int rd = (other >> 8) & 0xf;
            int rm = other & 0xf;
            if (rd == 15 || rm == 15 || rn == 15)
                return 1;
            if (is_u) {
                regs->uregs[rd] = emu_udiv32(regs->uregs[rn], regs->uregs[rm]);
                g_stats.udiv_cnt++;
            } else {
                regs->uregs[rd] = (u32)emu_sdiv32((s32)regs->uregs[rn], (s32)regs->uregs[rm]);
                g_stats.sdiv_cnt++;
            }
        } else {
            g_stats.skipped_cond_cnt++;
        }
        regs->uregs[15] += 4;
        thumb_it_advance(&regs->uregs[16]);
        return 0;
    }

    /* Case B: Thumb-2 VFP / NEON after vfp_entry (regs->pc == PC+2, instr == hw2, hw1 at PC-2) */
    if (regs->uregs[15] >= 2 && read_user_u16(regs->uregs[15] - 2, &other) == 0) {
        if ((other & 0xef00U) == 0xee00U && (instr & 0x0e10U) == 0x0a00U) {
            u32 t32 = ((u32)other << 16) | (instr & 0xffffU);
            struct vfp_hard_struct *vfp = vfp_acquire_state();
            if (emu_scalar_vfp(t32, 1, &regs->uregs[16], vfp->fpregs, vfp->fpscr, &g_stats) == 0) {
                regs->uregs[15] += 2;
                thumb_it_advance(&regs->uregs[16]);
                return 0;
            }
            log_unhandled("t2_vfp", t32, regs);
            return 1;
        }
        if ((other & 0xef00U) == 0xef00U) {
            u32 norm = (((other & 0x1000U) ? 0xf3000000U : 0xf2000000U) |
                        ((u32)(other & 0x00ffU) << 16) | (instr & 0xffffU));
            struct vfp_hard_struct *vfp = vfp_acquire_state();
            if (emu_neon_vfp(norm, vfp->fpregs, &g_stats) == 0) {
                regs->uregs[15] += 2;
                thumb_it_advance(&regs->uregs[16]);
                return 0;
            }
            /* Only log if it looks like an actual 32-bit NEON op rather than a Thumb-16 UDF */
            if ((instr & 0xff00U) != 0xde00U && (instr & 0xff00U) != 0xbe00U)
                log_unhandled("t2_neon", ((u32)other << 16) | (instr & 0xffffU), regs);
            return 1;
        }
    }

    return 1;
}

/* ---------------- Hook 3: ARM Scalar VFPv4 / ARMv8 VFP ---------------- */
static int hook_arm_vfp_fn(struct pt_regs *regs, u32 instr) {
    struct vfp_hard_struct *vfp = vfp_acquire_state();
    if (emu_scalar_vfp(instr, 0, &regs->uregs[16], vfp->fpregs, vfp->fpscr, &g_stats) == 0) {
        regs->uregs[15] += 4;
        return 0;
    }
    log_unhandled("arm_vfp", instr, regs);
    return 1;
}

/* ---------------- Hook 4: ARM NEON VFPv4 / ARMv8 AdvSIMD ---------------- */
static int hook_arm_neon_fn(struct pt_regs *regs, u32 instr) {
    struct vfp_hard_struct *vfp = vfp_acquire_state();
    if (emu_neon_vfp(instr, vfp->fpregs, &g_stats) == 0) {
        regs->uregs[15] += 4;
        return 0;
    }
    log_unhandled("arm_neon", instr, regs);
    return 1;
}

/* ---------------- Hook table ---------------- */

static struct undef_hook g_hooks[] = {
    { {0, 0}, 0x0fd0f0f0U, 0x0710f010U, CPSR_USR_MASK, CPSR_USR_ARM,   hook_arm_div_fn   },
    { {0, 0}, 0x0f000e10U, 0x0e000a00U, CPSR_USR_MASK, CPSR_USR_ARM,   hook_arm_vfp_fn   },
    { {0, 0}, 0xfe000000U, 0xf2000000U, CPSR_USR_MASK, CPSR_USR_ARM,   hook_arm_neon_fn  },
    { {0, 0}, 0x00000000U, 0x00000000U, CPSR_USR_MASK, CPSR_USR_THUMB, hook_thumb_all_fn },
};

int init_module(void) {
    unsigned int i;
    register_undef_hook_fn reg_fn = (register_undef_hook_fn)KADDR_REGISTER_UNDEF_HOOK;
    for (i = 0; i < sizeof(g_hooks) / sizeof(g_hooks[0]); i++)
        reg_fn(&g_hooks[i]);
    printk("armv8_emu: loaded (%u hooks active for Cortex-A9 ARMv7VE/ARMv8-A32 emulation)\n",
           (unsigned int)(sizeof(g_hooks) / sizeof(g_hooks[0])));
    return 0;
}

void cleanup_module(void) {
    unsigned int i;
    unregister_undef_hook_fn unreg_fn = (unregister_undef_hook_fn)KADDR_UNREGISTER_UNDEF_HOOK;
    for (i = 0; i < sizeof(g_hooks) / sizeof(g_hooks[0]); i++)
        unreg_fn(&g_hooks[i]);
    printk("armv8_emu: unloaded (sdiv=%u udiv=%u vfma=%u vsel=%u vmaxnm=%u vrint=%u vcvt=%u neon=%u skip=%u)\n",
           g_stats.sdiv_cnt, g_stats.udiv_cnt, g_stats.vfma_cnt, g_stats.vsel_cnt,
           g_stats.vmaxnm_cnt, g_stats.vrint_cnt, g_stats.vcvt_cnt, g_stats.neon_cnt,
           g_stats.skipped_cond_cnt);
}

/* ---------------- Linux 3.0.101 exact module metadata ---------------- */

struct linux30_module {
    u32 state;                  /* +0x000 */
    struct list_head list;      /* +0x004 */
    char name[60];              /* +0x00c */
    u8 pad1[0xbc - 0x48];       /* +0x048 .. +0x0bb */
    int (*init)(void);          /* +0x0bc */
    u8 pad2[0x124 - 0xc0];      /* +0x0c0 .. +0x123 */
    void (*exit)(void);         /* +0x124 */
    u8 pad3[0x12c - 0x128];     /* +0x128 .. +0x12b */
};

_Static_assert(sizeof(struct linux30_module) == 0x12c, "struct module size must be 300 bytes");
_Static_assert(__builtin_offsetof(struct linux30_module, name) == 0x0c, "name offset mismatch");
_Static_assert(__builtin_offsetof(struct linux30_module, init) == 0xbc, "init offset mismatch");
_Static_assert(__builtin_offsetof(struct linux30_module, exit) == 0x124, "exit offset mismatch");

__attribute__((section(".gnu.linkonce.this_module"), used))
struct linux30_module __this_module = {
    .name = "armv8_emu",
    .init = init_module,
    .exit = cleanup_module,
};

#define MODINFO_STR(id, s) \
    static const char __modinfo_##id[] __attribute__((section(".modinfo"), used, aligned(1))) = s

MODINFO_STR(license, "license=GPL");
MODINFO_STR(desc,    "description=ARMv7VE/ARMv8-A32 instruction emulator for Cortex-A9");
MODINFO_STR(depends, "depends=");
MODINFO_STR(vermagic,"vermagic=3.0.101-hikuii597-ge604934cd02 SMP preempt mod_unload ARMv7 p2v8 ");
