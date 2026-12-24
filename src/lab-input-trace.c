/* SPDX-License-Identifier: MIT
 * Read-only instrumentation of the hash-bound original TUI keyboard reader.
 * No injected events, changed mappings, callbacks, or syscall return values.
 */
#undef _FORTIFY_SOURCE
#define _FORTIFY_SOURCE 0
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/select.h>
#include <unistd.h>

static struct { void *handle; int fd_plus_one; int source; } keyboards[8];
static unsigned opened;
static unsigned records;

static void record(const char *kind,int a,int b,int c)
{
    int saved=errno;
    if(__atomic_fetch_add(&records,1,__ATOMIC_RELAXED)<256) {
        char line[160];
        int n=snprintf(line,sizeof(line),"ORIGINAL_TUI_%s pid=%d a=%d b=%d c=%d\n",kind,(int)getpid(),a,b,c);
        int fd=open("/tmp/lab-input-trace.log",O_WRONLY|O_CREAT|O_APPEND,0600);
        if(fd>=0){ssize_t done=write(fd,line,(size_t)n);if(done!=n)__atomic_store_n(&records,256,__ATOMIC_RELAXED);close(fd);}
    }
    errno=saved;
}

static int source_for_fd(int fd)
{
    for(unsigned i=0;i<8;i++)
        if(__atomic_load_n(&keyboards[i].fd_plus_one,__ATOMIC_ACQUIRE)==fd+1 && fd>=0)
            return keyboards[i].source;
    return 0;
}

static void *original_reader(const char *name)
{
    /* SM loads service dependencies locally, outside RTLD_NEXT's global
     * search scope. Resolve from the already-loaded exact original library. */
    void *handle=dlopen("/jci/lib/libjcituireader.so",RTLD_NOW|RTLD_NOLOAD);
    if(!handle)return NULL;
    void *symbol=dlsym(handle,name);
    dlclose(handle);
    return symbol;
}

/* ARM EABI, six 32-bit arguments, verified against this firmware's export. */
int TUI_OpenReader2(const char *path,uintptr_t a,uintptr_t b,uintptr_t c,
                    uintptr_t d,void **out)
{
    int (*original)(const char *,uintptr_t,uintptr_t,uintptr_t,uintptr_t,void **)=
        original_reader("TUI_OpenReader2");
    if(!original){errno=ENOSYS;return 104;}
    int result=original(path,a,b,c,d,out);
    int source=path && !strcmp(path,"/dev/input/cmu-vip-keyboard") ? 1 :
        path && (!strcmp(path,"/dev/input/keyboard0") || !strcmp(path,"/dev/input/filtered-keyboard0")) ? 2 : 0;
    if(source) {
        int fd=-1;
        if(result==100 && out && *out) {
            memcpy(&fd,(char *)*out+0x1004,4);
            unsigned i=__atomic_fetch_add(&opened,1,__ATOMIC_RELAXED);
            if(i<8){keyboards[i].handle=*out;keyboards[i].source=source;
                __atomic_store_n(&keyboards[i].fd_plus_one,fd+1,__ATOMIC_RELEASE);}
        }
        record("OPEN",result,fd,source);
    }
    return result;
}

int TUI_StartReader(void *handle)
{
    int (*original)(void *)=original_reader("TUI_StartReader");
    if(!original){errno=ENOSYS;return 104;}
    int result=original(handle);
    for(unsigned i=0;i<8;i++) {
        int fd=__atomic_load_n(&keyboards[i].fd_plus_one,__ATOMIC_ACQUIRE)-1;
        if(fd>=0 && handle==keyboards[i].handle)record("START",result,fd,keyboards[i].source);
    }
    return result;
}

ssize_t read(int fd,void *buffer,size_t size)
{
    ssize_t (*original)(int,void *,size_t)=dlsym(RTLD_NEXT,"read");
    if(!original){errno=ENOSYS;return -1;}
    ssize_t result=original(fd,buffer,size);
    int source=source_for_fd(fd);
    if(source) {
        if(result<0)record("READ_ERROR",errno,0,0);
        /* ARM32 input_event: timeval32, type, code, signed value. Log only
         * fixed navigation keys, never arbitrary typed characters. */
        for(ssize_t offset=0;offset+16<=result;offset+=16) {
            const unsigned char *p=(unsigned char *)buffer+offset;
            unsigned type=p[8]|p[9]<<8,code=p[10]|p[11]<<8;int value;
            memcpy(&value,p+12,4);
            if(type==1 && (code==102 || code==14 || code==28))record("KEY",(int)code,value,source);
        }
    }
    return result;
}

int select(int nfds,fd_set *reads,fd_set *writes,fd_set *excepts,struct timeval *timeout)
{
    int (*original)(int,fd_set *,fd_set *,fd_set *,struct timeval *)=dlsym(RTLD_NEXT,"select");
    if(!original){errno=ENOSYS;return -1;}
    int fd=-1;
    for(unsigned i=0;i<8;i++) {
        int candidate=__atomic_load_n(&keyboards[i].fd_plus_one,__ATOMIC_ACQUIRE)-1;
        if(candidate>=0 && candidate<FD_SETSIZE && candidate<nfds && reads && FD_ISSET(candidate,reads)) {fd=candidate;break;}
    }
    int result=original(nfds,reads,writes,excepts,timeout);
    if(fd>=0 && result<0)record("SELECT_ERROR",errno,fd,source_for_fd(fd));
    return result;
}
