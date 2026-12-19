/*
 * n7000_flash.c - Samsung One UI 5-level flashlight sysfs driver for GT-N7000
 * Target kernel: 3.0.101-hikuii597-ge604934cd02 SMP preempt mod_unload ARMv7 p2v8
 *
 * Exposes /sys/class/camera/flash/rear_flash expected by Samsung One UI
 * CustomFrequencyManagerService (TorchHelper) and SamsungPhoneWindowManager,
 * driving the MAX8997 PMIC 4-bit constant-current Movie/Torch LED DAC
 * (16 hardware steps: 15.625 mA .. 250.0 mA in 15.625 mA increments).
 */

typedef unsigned char      u8;
typedef unsigned short     u16;
typedef unsigned int       u32;
typedef int                s32;

/* Exact kernel 3.0.101-hikuii597-ge604934cd02 global camera_class address */
#define KADDR_CAMERA_CLASS          0xc1d0e368UL

/* MAX8997 PMIC Flash/Movie LED boost converter registers */
#define MAX8997_REG_ID              0x00U
#define MAX8997_REG_GSMB_CUR        0x65U /* [7:4] 4-bit FLED/pin-triggered torch current (0..15) */
#define MAX8997_REG_MOVIE_CUR       0x66U /* [5:2] 4-bit I2C software movie current (0..15) */
#define MAX8997_REG_BOOST_CNTL      0x67U /* [6]   LED boost converter enable (0x40) */
#define MAX8997_REG_LEN_CNTL        0x68U /* [5:3] 0x18 = ext pin torch, 0x38 = SW I2C torch */

struct list_head {
    struct list_head *next;
    struct list_head *prev;
};

/* Verified against dev_attr_fled_state (0xc1ccbe98): no owner/key fields in 3.0.101 */
struct attribute {
    const char *name;
    u32 mode;
};

struct device_attribute {
    struct attribute attr;
    s32 (*show)(void *dev, struct device_attribute *attr, char *buf);
    s32 (*store)(void *dev, struct device_attribute *attr, const char *buf, u32 count);
};

/* Exported kernel symbols (__ksymtab) */
extern int printk(const char *fmt, ...);
extern int snprintf(char *buf, u32 size, const char *fmt, ...);
extern void *regulator_get(void *dev, const char *id);
extern void regulator_put(void *regulator);
extern void *rdev_get_drvdata(void *rdev);
extern int max8997_read_reg(void *i2c, u8 reg, u8 *dest);
extern int max8997_update_reg(void *i2c, u8 reg, u8 val, u8 mask);
extern void *device_create(void *cls, void *parent, u32 devt, void *drvdata, const char *fmt, ...);
extern void device_unregister(void *dev);
extern int device_create_file(void *dev, const struct device_attribute *attr);
extern void device_remove_file(void *dev, const struct device_attribute *attr);

static void *g_max8997_i2c;
static void *g_flash_dev;
static u32   g_cur_raw;
static u8    g_cur_dac;
static u8    g_standalone_on;

static int is_valid_kptr(const void *p) {
    u32 addr = (u32)p;
    return addr >= 0xc0000000U && addr < 0xfffff000U;
}

/*
 * Map userspace torch value to MAX8997 4-bit DAC step (0..15 -> 15.625..250 mA):
 *  - TorchHelper.mapLevel() writes 1, 3, 6, 10, 15 for One UI levels 1..5 (and 0 for off)
 *  - Direct Samsung codes 1001..1009 (or factory 100/200) are also supported.
 */
static int parse_and_map_dac(const char *buf, u32 count, u32 *out_raw, u8 *out_dac) {
    u32 i = 0;
    u32 val = 0;
    int has_digit = 0;

    while (i < count && (buf[i] == ' ' || buf[i] == '\t' || buf[i] == '\r' || buf[i] == '\n'))
        i++;

    while (i < count && buf[i] >= '0' && buf[i] <= '9') {
        val = val * 10U + (u32)(buf[i] - '0');
        has_digit = 1;
        i++;
    }

    if (!has_digit)
        return -22; /* -EINVAL */

    *out_raw = val;
    if (val == 0) {
        *out_dac = 0;
        return 0;
    }

    if (val == 1 || val == 1001) {
        *out_dac = 0;  /* Step 0:  15.625 mA (Level 1) */
    } else if (val <= 3 || val == 1002) {
        *out_dac = 3;  /* Step 3:  62.500 mA (Level 2) */
    } else if (val <= 6 || val == 1003 || val == 1004) {
        *out_dac = 6;  /* Step 6: 109.375 mA (Level 3) */
    } else if (val <= 11 || val == 1005 || val == 1006) {
        *out_dac = 10; /* Step 10: 171.875 mA (Level 4) */
    } else if (val <= 15 || (val >= 1007 && val <= 1010)) {
        *out_dac = 15; /* Step 15: 250.000 mA (Level 5) */
    } else {
        /* Factory *#0*# / assistive light codes (e.g. 100, 200) */
        *out_dac = 10;
    }
    return 0;
}

static s32 rear_flash_show(void *dev, struct device_attribute *attr, char *buf) {
    u32 ma_x10 = ((u32)g_cur_dac + 1U) * 156U;
    (void)dev;
    (void)attr;
    if (g_cur_raw == 0)
        return snprintf(buf, 64, "0\n");
    return snprintf(buf, 64, "%u (dac=%u, ~%u.%u mA)\n",
                    g_cur_raw, (u32)g_cur_dac, ma_x10 / 10U, ma_x10 % 10U);
}

static s32 rear_flash_store(void *dev, struct device_attribute *attr, const char *buf, u32 count) {
    u32 raw = 0;
    u8 dac = 0;
    u8 len_cntl = 0;
    (void)dev;
    (void)attr;

    if (!g_max8997_i2c)
        return -19; /* -ENODEV */

    if (parse_and_map_dac(buf, count, &raw, &dac) != 0)
        return -22; /* -EINVAL */

    if (raw == 0) {
        g_cur_raw = 0;
        if (g_standalone_on) {
            max8997_update_reg(g_max8997_i2c, MAX8997_REG_LEN_CNTL, 0x00U, 0x38U);
            g_standalone_on = 0;
        }
        return (s32)count;
    }

    g_cur_raw = raw;
    g_cur_dac = dac;

    /* Program both pin-triggered (M5MO torch) and SW-triggered Movie current DAC registers */
    max8997_update_reg(g_max8997_i2c, MAX8997_REG_GSMB_CUR,  (u8)(dac << 4), 0xf0U);
    max8997_update_reg(g_max8997_i2c, MAX8997_REG_MOVIE_CUR, (u8)(dac << 2), 0x3cU);

    /* If M5MO camera torch is not already driving LEN_CNTL, enable standalone SW torch mode */
    if (max8997_read_reg(g_max8997_i2c, MAX8997_REG_LEN_CNTL, &len_cntl) == 0) {
        if ((len_cntl & 0x38U) == 0) {
            max8997_update_reg(g_max8997_i2c, MAX8997_REG_BOOST_CNTL, 0x40U, 0x40U);
            max8997_update_reg(g_max8997_i2c, MAX8997_REG_LEN_CNTL,   0x38U, 0x38U);
            g_standalone_on = 1;
        }
    }

    return (s32)count;
}

static struct device_attribute dev_attr_rear_flash = {
    .attr = {
        .name = "rear_flash",
        .mode = 0664U,
    },
    .show  = rear_flash_show,
    .store = rear_flash_store,
};

int init_module(void) {
    void *cls;
    void *reg;
    void *rdev;
    void *reg_data;
    void *iodev;
    void *i2c;
    u8 chip_id = 0;
    int rc;

    cls = *(void **)KADDR_CAMERA_CLASS;
    if (!is_valid_kptr(cls)) {
        printk("<3>n7000_flash: camera_class not initialized (%p)\n", cls);
        return -19;
    }

    reg = regulator_get((void *)0, "led_movie");
    if (!is_valid_kptr(reg)) {
        printk("<3>n7000_flash: regulator_get(led_movie) failed (%p)\n", reg);
        return -19;
    }

    /* Verified offsets in 3.0.101-hikuii597: reg->rdev (+0x2c), reg_data->iodev (+0x04), iodev->i2c (+0x04) */
    rdev = *(void **)((u8 *)reg + 0x2cU);
    reg_data = is_valid_kptr(rdev) ? rdev_get_drvdata(rdev) : (void *)0;
    iodev = is_valid_kptr(reg_data) ? *(void **)((u8 *)reg_data + 0x04U) : (void *)0;
    i2c = is_valid_kptr(iodev) ? *(void **)((u8 *)iodev + 0x04U) : (void *)0;
    regulator_put(reg);

    if (!is_valid_kptr(i2c)) {
        printk("<3>n7000_flash: failed to resolve MAX8997 i2c_client (%p)\n", i2c);
        return -19;
    }

    rc = max8997_read_reg(i2c, MAX8997_REG_ID, &chip_id);
    if (rc < 0) {
        printk("<3>n7000_flash: max8997_read_reg failed (%d)\n", rc);
        return rc;
    }

    g_max8997_i2c = i2c;

    g_flash_dev = device_create(cls, (void *)0, 0U, (void *)0, "flash");
    if (!is_valid_kptr(g_flash_dev)) {
        printk("<3>n7000_flash: device_create(camera/flash) failed (%p)\n", g_flash_dev);
        g_flash_dev = (void *)0;
        return -12;
    }

    rc = device_create_file(g_flash_dev, &dev_attr_rear_flash);
    if (rc < 0) {
        printk("<3>n7000_flash: device_create_file(rear_flash) failed (%d)\n", rc);
        device_unregister(g_flash_dev);
        g_flash_dev = (void *)0;
        return rc;
    }

    printk("<6>n7000_flash: /sys/class/camera/flash/rear_flash ready (MAX8997 id=0x%02x, 16-step 15.6..250mA DAC)\n",
           (u32)chip_id);
    return 0;
}

void cleanup_module(void) {
    if (g_standalone_on && g_max8997_i2c) {
        max8997_update_reg(g_max8997_i2c, MAX8997_REG_LEN_CNTL, 0x00U, 0x38U);
        g_standalone_on = 0;
    }
    if (g_flash_dev) {
        device_remove_file(g_flash_dev, &dev_attr_rear_flash);
        device_unregister(g_flash_dev);
        g_flash_dev = (void *)0;
    }
    printk("<6>n7000_flash: unloaded\n");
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
    .name = "n7000_flash",
    .init = init_module,
    .exit = cleanup_module,
};

#define MODINFO_STR(id, s) \
    static const char __modinfo_##id[] __attribute__((section(".modinfo"), used, aligned(1))) = s

MODINFO_STR(license, "license=GPL");
MODINFO_STR(desc,    "description=Samsung One UI 5-level MAX8997 torch driver for GT-N7000");
MODINFO_STR(depends, "depends=");
MODINFO_STR(vermagic,"vermagic=3.0.101-hikuii597-ge604934cd02 SMP preempt mod_unload ARMv7 p2v8 ");
