#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
typedef struct AIBinder AIBinder;
extern AIBinder *AServiceManager_checkService(const char *);
extern void AIBinder_decStrong(AIBinder *);
int main(int argc,char **argv) {
    if(argc!=2)return 2;
    AIBinder *real=AServiceManager_checkService("vendor.samsung.hardware.security.engmode.ISehEngmode/default");
    if(real){AIBinder_decStrong(real);return 3;}
    void *wait=dlsym(RTLD_DEFAULT,"AServiceManager_waitForService");
    void *check=dlsym(RTLD_DEFAULT,"AServiceManager_checkService");
    if(!wait || (uintptr_t)check-(uintptr_t)wait!=0xfc)return 4;
    void *lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
    if(!lib){fprintf(stderr,"%s\n",dlerror());return 5;}
    int (*status)(void*,int,const unsigned char*,int)=dlsym(lib,"_ZN14EngmodeManager9getStatusEiPKhi");
    if(!status)return 6;
    struct timespec begin,end;clock_gettime(CLOCK_MONOTONIC,&begin);
    int result=status(NULL,0,NULL,0);clock_gettime(CLOCK_MONOTONIC,&end);
    double seconds=end.tv_sec-begin.tv_sec+(end.tv_nsec-begin.tv_nsec)/1e9;
    printf("real_backend_absent=1 binder_delta=252 getStatus_result=%d seconds=%.6f\n",result,seconds);
    return result==-1 && seconds<1 ? 0 : 7;
}
