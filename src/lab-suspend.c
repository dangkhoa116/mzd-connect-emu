/* SPDX-License-Identifier: MIT
 * Real generic guest-kernel suspend with a bounded PL031 RTC alarm.
 * No QMP pause and no claim about i.MX6 power domains or physical wake pins.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/rtc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

static void fail(const char *what) { perror(what); exit(1); }
static void put(const char *path,const char *value) {
    int fd=open(path,O_WRONLY);
    if(fd<0)fail(path);
    size_t n=strlen(value);ssize_t done=write(fd,value,n);int saved=errno;
    close(fd);errno=saved;if(done!=(ssize_t)n)fail(path);
}
static double seconds(clockid_t which) {
    struct timespec t;if(clock_gettime(which,&t))fail("clock_gettime");
    return (double)t.tv_sec+(double)t.tv_nsec/1000000000;
}
static void read_text(const char *path,char *buf,size_t n) {
    int fd=open(path,O_RDONLY);if(fd<0)fail(path);
    ssize_t size=read(fd,buf,n-1);close(fd);if(size<0)fail(path);buf[size]=0;
}
int main(int argc,char **argv) {
    if(argc!=3 || (strcmp(argv[1],"freeze") && strcmp(argv[1],"mem")))return 64;
    char *end;long delay=strtol(argv[2],&end,10);
    if(!*argv[2] || *end || delay<3 || delay>10)return 64;
    char states[256];read_text("/sys/power/state",states,sizeof(states));
    /* Space-delimited kernel tokens, not substring acceptance. */
    int supported=0;for(char *p=strtok(states," \n");p;p=strtok(NULL," \n"))if(!strcmp(p,argv[1]))supported=1;
    if(!supported){fprintf(stderr,"Unsupported guest suspend state\n");return 1;}
    if(!strcmp(argv[1],"mem")) {
        read_text("/sys/power/mem_sleep",states,sizeof(states));
        if(!strstr(states,"[deep]")){fprintf(stderr,"Guest has no selected deep suspend mode; refusing s2idle substitution\n");return 1;}
    }
    int fd=open("/dev/rtc0",O_RDWR);if(fd<0)fail("rtc0");
    struct rtc_wkalrm previous,alarm;memset(&previous,0,sizeof(previous));
    if(ioctl(fd,RTC_WKALM_RD,&previous))fail("RTC_WKALM_RD");
    if(previous.enabled){fprintf(stderr,"Existing RTC alarm; refusing to replace it\n");close(fd);return 1;}
    struct rtc_time now;if(ioctl(fd,RTC_RD_TIME,&now))fail("RTC_RD_TIME");
    struct tm tm={.tm_sec=now.tm_sec,.tm_min=now.tm_min,.tm_hour=now.tm_hour,
        .tm_mday=now.tm_mday,.tm_mon=now.tm_mon,.tm_year=now.tm_year};
    time_t epoch=timegm(&tm)+delay;struct tm target;if(!gmtime_r(&epoch,&target))fail("gmtime_r");
    memset(&alarm,0,sizeof(alarm));alarm.enabled=1;
    alarm.time=(struct rtc_time){.tm_sec=target.tm_sec,.tm_min=target.tm_min,.tm_hour=target.tm_hour,
        .tm_mday=target.tm_mday,.tm_mon=target.tm_mon,.tm_year=target.tm_year};
    put("/sys/class/rtc/rtc0/device/power/wakeup","enabled");
    if(ioctl(fd,RTC_WKALM_SET,&alarm))fail("RTC_WKALM_SET");
    double before_boot=seconds(CLOCK_BOOTTIME),before_mono=seconds(CLOCK_MONOTONIC);
    int power=open("/sys/power/state",O_WRONLY);
    if(power<0){int error=errno;alarm.enabled=0;ioctl(fd,RTC_WKALM_SET,&alarm);close(fd);errno=error;fail("power/state");}
    ssize_t done=write(power,argv[1],strlen(argv[1]));int saved=errno;close(power);
    double elapsed_boot=seconds(CLOCK_BOOTTIME)-before_boot,elapsed_mono=seconds(CLOCK_MONOTONIC)-before_mono;
    alarm.enabled=0;int cleared=ioctl(fd,RTC_WKALM_SET,&alarm)==0;close(fd);
    errno=saved;if(done!=(ssize_t)strlen(argv[1]))fail("suspend");
    if(!cleared){fprintf(stderr,"Failed clearing RTC alarm after resume\n");return 1;}
    printf("KERNEL_SUSPEND_RETURNED mode=%s boot_elapsed=%.6f monotonic_elapsed=%.6f suspended_seconds=%.6f\n",
        argv[1],elapsed_boot,elapsed_mono,elapsed_boot-elapsed_mono);
    return 0;
}
