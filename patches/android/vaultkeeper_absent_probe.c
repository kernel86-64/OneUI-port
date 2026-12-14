#include <dlfcn.h>
#include <stdio.h>
#include <time.h>
typedef struct AIBinder AIBinder;
extern AIBinder *AServiceManager_checkService(const char *name);
extern void AIBinder_decStrong(AIBinder *binder);

int main(int argc,char **argv) {
    if(argc!=2)return 2;
    AIBinder *backend=AServiceManager_checkService("vendor.samsung.hardware.security.vaultkeeper.ISehVaultKeeper/default");
    if(backend) {AIBinder_decStrong(backend);fprintf(stderr,"Real backend present; refusing any destroy probe\n");return 3;}
    void *lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
    if(!lib) {fprintf(stderr,"dlopen: %s\n",dlerror());return 4;}
    void *(*instance)(char*,char*)=dlsym(lib,"_ZN18VaultKeeperManager11getInstanceEPcS0_");
    int (*destroy)(void*)=dlsym(lib,"_ZN18VaultKeeperManager7destroyEv");
    if(!instance || !destroy)return 5;
    char client[]="RavenPortProbe",vault[]="UnavailableProbe";
    void *object=instance(client,vault);if(!object)return 6;
    struct timespec begin,end;clock_gettime(CLOCK_MONOTONIC,&begin);
    int result=destroy(object);clock_gettime(CLOCK_MONOTONIC,&end);
    double seconds=end.tv_sec-begin.tv_sec+(end.tv_nsec-begin.tv_nsec)/1e9;
    printf("real_backend_absent=1 destroy_result=%d seconds=%.6f\n",result,seconds);
    return result==-1 && seconds<1 ? 0 : 7;
}
