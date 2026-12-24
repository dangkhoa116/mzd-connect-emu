/* SPDX-License-Identifier: MIT
 * Observe the original HMI beep client's request/result; never play a sound.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

int AUDIOSETTINGS_BLM_BeepPlay_Async(uintptr_t client,unsigned type,uintptr_t callback,uintptr_t user)
{
    void *handle=dlopen("/jci/lib/libjciaudiosettings_client.so",RTLD_NOW|RTLD_NOLOAD);
    int (*original)(uintptr_t,unsigned,uintptr_t,uintptr_t)=handle?dlsym(handle,"AUDIOSETTINGS_BLM_BeepPlay_Async"):NULL;
    if(!original){if(handle)dlclose(handle);errno=ENOSYS;return 104;}
    int result=original(client,type,callback,user),saved=errno;
    if(handle)dlclose(handle);
    static unsigned records;
    if(__atomic_fetch_add(&records,1,__ATOMIC_RELAXED)<128) {
        struct timespec now;clock_gettime(CLOCK_MONOTONIC,&now);
        char line[160];int n=snprintf(line,sizeof(line),"ORIGINAL_HMI_BEEP pid=%d ms=%lld type=%u result=%d\n",
            (int)getpid(),(long long)now.tv_sec*1000+now.tv_nsec/1000000,type,result);
        int fd=open("/tmp/lab-beep-trace.log",O_WRONLY|O_CREAT|O_APPEND,0600);
        if(fd>=0){ssize_t written=write(fd,line,(size_t)n);(void)written;close(fd);}
    }
    errno=saved;return result;
}
