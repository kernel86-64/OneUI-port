#include <stddef.h>
#include <stdint.h>

#define O_WRONLY 1
#define HARDWARE_MODULE_TAG 0x48574d54 /* 'HWMT' */
#define HARDWARE_DEVICE_TAG 0x48574454 /* 'HWDT' */

extern int open(const char *path, int flags);
extern long write(int fd, const void *buf, size_t count);
extern int close(int fd);
extern void *malloc(size_t size);
extern void free(void *ptr);
extern int strcmp(const char *a, const char *b);
extern int __android_log_print(int prio, const char *tag, const char *fmt, ...);

struct hw_module_t;
struct hw_device_t;

struct hw_module_methods_t {
    int (*open)(const struct hw_module_t *module, const char *id,
                struct hw_device_t **device);
};

struct hw_module_t {
    uint32_t tag;
    uint16_t module_api_version;
    uint16_t hal_api_version;
    const char *id;
    const char *name;
    const char *author;
    struct hw_module_methods_t *methods;
    void *dso;
    uint32_t reserved[32 - 7];
};

struct hw_device_t {
    uint32_t tag;
    uint32_t version;
    struct hw_module_t *module;
    uint32_t reserved[12];
    int (*close)(struct hw_device_t *device);
};

struct light_state_t {
    unsigned int color;
    int flashMode;
    int flashOnMS;
    int flashOffMS;
    int brightnessMode;
};

struct light_device_t {
    struct hw_device_t common;
    int (*set_light)(struct light_device_t *dev, const struct light_state_t *state);
};

static int write_int(const char *path, int val) {
    int fd = open(path, O_WRONLY);
    if (fd < 0) return -1;
    char buf[16];
    int len = 0;
    if (val <= 0) {
        buf[len++] = '0';
    } else {
        char tmp[16];
        int t = 0;
        unsigned int u = (unsigned int)val;
        while (u > 0 && t < 12) {
            tmp[t++] = (char)('0' + (u % 10));
            u /= 10;
        }
        while (t > 0) buf[len++] = tmp[--t];
    }
    buf[len++] = '\n';
    long r = write(fd, buf, (size_t)len);
    close(fd);
    return (r > 0) ? 0 : -1;
}

static int color_to_brightness(unsigned int color) {
    unsigned int rgb = color & 0x00ffffffu;
    /* Samsung ISecLight passes raw 0..255 in the low byte (R=0, G=0, B=val) */
    if ((rgb & 0x00ffff00u) == 0) {
        return (int)(rgb & 0xffu);
    }
    /* Standard AOSP 0xAARRGGBB luminance */
    unsigned int r = (rgb >> 16) & 0xffu;
    unsigned int g = (rgb >> 8) & 0xffu;
    unsigned int b = rgb & 0xffu;
    return (int)((77u * r + 150u * g + 29u * b) >> 8);
}

static int set_light_backlight(struct light_device_t *dev, const struct light_state_t *state) {
    (void)dev;
    if (!state) return -1;
    int b = color_to_brightness(state->color);
    if (b < 0) b = 0;
    if (b > 255) b = 255;
    /* Do NOT toggle /sys/class/lcd/panel/lcd_power here: gralloc.exynos4.so
     * manages panel power cleanly via FBIOBLANK; racing s6e8aa0 lcd_power
     * against s3cfb/MIPI-DSI suspend causes random screen-off hangs (SoD). */
    return write_int("/sys/class/backlight/panel/brightness", b);
}

static int set_light_buttons(struct light_device_t *dev, const struct light_state_t *state) {
    (void)dev;
    if (!state) return -1;
    int on = ((state->color & 0x00ffffffu) != 0) ? 1 : 0;
    __android_log_print(4, "lights.n7000", "set_light_buttons color=0x%08x -> %d", state->color, on);
    /* cypress-touchkey on GT-N7000: 1 = ON, 0 = OFF */
    return write_int("/sys/class/sec/sec_touchkey/brightness", on ? 1 : 0);
}

static int set_light_noop(struct light_device_t *dev, const struct light_state_t *state) {
    (void)dev;
    (void)state;
    return 0;
}

static int close_lights(struct hw_device_t *dev) {
    if (dev) free(dev);
    return 0;
}

static int open_lights(const struct hw_module_t *module, const char *name,
                       struct hw_device_t **device) {
    int (*set_light)(struct light_device_t *, const struct light_state_t *) = 0;

    if (strcmp(name, "backlight") == 0) {
        set_light = set_light_backlight;
    } else if (strcmp(name, "buttons") == 0) {
        set_light = set_light_buttons;
    } else if (strcmp(name, "notifications") == 0 ||
               strcmp(name, "attention") == 0 ||
               strcmp(name, "battery") == 0) {
        set_light = set_light_noop;
    } else {
        return -22; /* -EINVAL */
    }

    struct light_device_t *dev = (struct light_device_t *)malloc(sizeof(struct light_device_t));
    if (!dev) return -12;
    uint8_t *z = (uint8_t *)dev;
    for (size_t i = 0; i < sizeof(struct light_device_t); i++) z[i] = 0;

    dev->common.tag = HARDWARE_DEVICE_TAG;
    dev->common.version = 0;
    dev->common.module = (struct hw_module_t *)module;
    dev->common.close = close_lights;
    dev->set_light = set_light;

    *device = &dev->common;
    return 0;
}

static struct hw_module_methods_t lights_module_methods = {
    .open = open_lights,
};

struct hw_module_t HMI = {
    .tag = HARDWARE_MODULE_TAG,
    .module_api_version = 1,
    .hal_api_version = 0,
    .id = "lights",
    .name = "GT-N7000 One UI Lights HAL",
    .author = "n7000-oneui",
    .methods = &lights_module_methods,
};
