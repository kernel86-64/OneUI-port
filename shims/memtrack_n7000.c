/*
 * memtrack_n7000.c - Lightweight memtrack HAL 1.0 module for GT-N7000 (smdk4210 / exynos4).
 *
 * Loaded in-process via android.hardware.memtrack@1.0-impl.so (passthrough),
 * eliminating repeated failed hwservicemanager/dlopen lookups and
 * "E memtrack: Couldn't load memtrack module" bursts in system_server.
 */

#include <stddef.h>
#include <stdint.h>

#define HARDWARE_MODULE_TAG 0x48574d54U /* 'HWMT' */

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

struct memtrack_record {
    size_t size_in_bytes;
    unsigned int flags;
};

struct memtrack_module {
    struct hw_module_t common;
    int (*init)(const struct memtrack_module *module);
    int (*getMemory)(const struct memtrack_module *module, int pid, int type,
                     struct memtrack_record *records, size_t *num_records);
};

_Static_assert(sizeof(struct memtrack_module) == 0x88, "memtrack_module ABI size mismatch");

static int n7000_memtrack_init(const struct memtrack_module *module) {
    (void)module;
    return 0;
}

static int n7000_memtrack_get_memory(const struct memtrack_module *module,
                                     int pid, int type,
                                     struct memtrack_record *records,
                                     size_t *num_records) {
    (void)module;
    (void)pid;
    (void)type;
    (void)records;
    if (!num_records)
        return -22; /* -EINVAL */
    *num_records = 0;
    return 0;
}

static struct hw_module_methods_t n7000_memtrack_methods = {
    .open = NULL,
};

__attribute__((visibility("default")))
struct memtrack_module HMI = {
    .common = {
        .tag = HARDWARE_MODULE_TAG,
        .module_api_version = 0x0001, /* MEMTRACK_MODULE_API_VERSION_0_1 */
        .hal_api_version = 0x0100,    /* HARDWARE_HAL_API_VERSION */
        .id = "memtrack",
        .name = "GT-N7000 Memtrack HAL",
        .author = "OneUI-port",
        .methods = &n7000_memtrack_methods,
    },
    .init = n7000_memtrack_init,
    .getMemory = n7000_memtrack_get_memory,
};
