#include <stdint.h>

/* Samsung One UI netd DNS stats extensions absent in AOSP/LOS libc.so */
int android_net_res_get_cache_info(unsigned netid, void *info, int *count) {
    if (count) *count = 0;
    return 0;
}

int android_net_res_get_dns_fail_info(unsigned netid, void *info, int *count) {
    if (count) *count = 0;
    return 0;
}
