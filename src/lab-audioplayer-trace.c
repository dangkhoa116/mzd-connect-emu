/* SPDX-License-Identifier: MIT
 * Opt-in observation of original ALSA opens. Arguments/results are unchanged.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

int snd_pcm_open(void **pcm,const char *name,int stream,int mode)
{
    void *handle=dlopen("libasound.so.2",RTLD_NOW|RTLD_NOLOAD);
    int (*original)(void **,const char *,int,int)=handle?dlsym(handle,"snd_pcm_open"):NULL;
    if(!original){if(handle)dlclose(handle);return -ENOSYS;}
    int result=original(pcm,name,stream,mode),saved=errno;
    const char *(*error_string)(int)=dlsym(handle,"snd_strerror");
    static unsigned records;
    if(__atomic_fetch_add(&records,1,__ATOMIC_RELAXED)<256) {
        struct timespec now;clock_gettime(CLOCK_MONOTONIC,&now);
        char line[384];int n=snprintf(line,sizeof(line),
            "ORIGINAL_PCM_OPEN pid=%d ms=%lld name=%.128s stream=%d mode=%d result=%d error=%.100s\n",
            (int)getpid(),(long long)now.tv_sec*1000+now.tv_nsec/1000000,
            name?name:"(null)",stream,mode,result,error_string?error_string(result):"unavailable");
        int fd=open("/tmp/lab-audioplayer-trace.log",O_WRONLY|O_CREAT|O_APPEND,0600);
        if(fd>=0){ssize_t written=write(fd,line,(size_t)n);(void)written;close(fd);}
    }
    dlclose(handle);errno=saved;return result;
}
