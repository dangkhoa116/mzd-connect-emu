/* SPDX-License-Identifier: MIT
 * Explicit original-firmware GPIO readiness adapter for Linux 6.1 sysfs.
 * The original watcher requests EPOLLIN|EPOLLET and reads a separate fd.
 * Kernfs requires EPOLLPRI and a read on the watched descriptor to rearm.
 * No preference/global writes, synthetic notification, or watcher restart.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <unistd.h>

static pthread_mutex_t lock=PTHREAD_MUTEX_INITIALIZER;
static int watched=-1, epoll=-1;
static unsigned delivered, interrupted;
static int wait_error;
static int is_day_pin(int fd)
{
    char path[64],target[512];
    snprintf(path,sizeof(path),"/proc/self/fd/%d",fd);
    ssize_t size=readlink(path,target,sizeof(target)-1);
    if(size<0)return 0;
    target[size]=0;
    const char *suffix="/CAN_Day_Mode/value";
    size_t n=strlen(suffix);
    return (size_t)size>=n && !strcmp(target+size-n,suffix);
}
static int acknowledge(int fd)
{
    char value[16];
    return pread(fd,value,sizeof(value),0)>0 ? 0 : -1;
}
static void report(void)
{
    FILE *file=fopen("/tmp/lab-lighting-compat.log","w");
    if(file){fprintf(file,"ORIGINAL_GPIO_EPOLL_ADAPTER selected=1 delivered=%u interrupted=%u wait_errno=%d\n",delivered,interrupted,wait_error);fclose(file);}
}
int epoll_ctl(int epfd,int op,int fd,struct epoll_event *event)
{
    int (*original)(int,int,int,struct epoll_event *)=dlsym(RTLD_NEXT,"epoll_ctl");
    if(!original)return -1;
    if(event && (op==EPOLL_CTL_ADD || op==EPOLL_CTL_MOD) &&
       (event->events&EPOLLIN) && is_day_pin(fd)) {
        struct epoll_event translated=*event;
        translated.events=(translated.events&~EPOLLIN)|EPOLLPRI;
        if(acknowledge(fd))return -1;
        int result=original(epfd,op,fd,&translated);
        if(!result){pthread_mutex_lock(&lock);watched=fd;epoll=epfd;report();pthread_mutex_unlock(&lock);}
        return result;
    }
    return original(epfd,op,fd,event);
}
int epoll_wait(int epfd,struct epoll_event *events,int count,int timeout)
{
    int (*original)(int,struct epoll_event *,int,int)=dlsym(RTLD_NEXT,"epoll_wait");
    if(!original)return -1;
    int result;
    for(;;) {
        result=original(epfd,events,count,timeout);
        if(result>=0)break;
        int error=errno;
        pthread_mutex_lock(&lock);
        int target=epfd==epoll && is_day_pin(watched);
        if(target){wait_error=error;if(error==EINTR)interrupted++;report();}
        pthread_mutex_unlock(&lock);
        errno=error;
        /* This original infinite watcher must survive a kernel stop/resume
         * interruption. Keep other clients and finite timeout behavior intact. */
        if(!target || error!=EINTR || timeout!=-1)return result;
    }
    if(result>0) {
        pthread_mutex_lock(&lock);
        if(epfd==epoll && is_day_pin(watched)){
            if(acknowledge(watched)){pthread_mutex_unlock(&lock);return -1;}
            delivered++;report();
        }
        pthread_mutex_unlock(&lock);
    }
    return result;
}
