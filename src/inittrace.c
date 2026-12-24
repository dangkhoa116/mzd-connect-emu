/* Diagnostic syscall tracing; retain console. Explicit SD option accepts EEXIST for preloaded modules. */
typedef unsigned long size_t;
extern int *__errno_location(void);
extern char *getenv(const char *name);
static long sc3(long n,long a,long b,long c){register long r0 __asm__("r0")=a;register long r1 __asm__("r1")=b;register long r2 __asm__("r2")=c;register long r7 __asm__("r7")=n;__asm__ volatile("svc 0":"+r"(r0):"r"(r1),"r"(r2),"r"(r7):"memory","cc");return r0;}
static unsigned len(const char*s){unsigned n=0;while(s&&s[n])n++;return n;}
static void msg(const char*s){long fd=sc3(5,(long)"/dev/console",1,0);if(fd>=0){sc3(4,fd,(long)s,len(s));sc3(6,fd,0,0);}}
static void num(long x){msg("0x");for(int shift=28;shift>=0;shift-=4){char a[2]={"0123456789abcdef"[((unsigned long)x>>shift)&15],0};msg(a);}}
static long result(long x){if((unsigned long)x>=(unsigned long)-4095){*__errno_location()=-x;return -1;}return x;}
int init_module(void*p,unsigned long size,const char*param){msg("\nCMUEMU module begin bytes=");num(size);msg("\n");long x=sc3(128,(long)p,size,(long)param);msg("CMUEMU module end result=");num(x);msg("\n");if(x==-17){char *allow=getenv("CMUEMU_ALLOW_PRELOADED_MODULES");if(allow&&allow[0]=='1'&&allow[1]==0){msg("CMUEMU storage adaptation: accept explicitly preloaded module (EEXIST)\n");return 0;}}return result(x);}
int execve(const char*p,char*const*a,char*const*e){msg("\nCMUEMU exec ");msg(p);msg("\n");return result(sc3(11,(long)p,(long)a,(long)e));}
int open(const char *path,int flags,unsigned mode){int trace=sc3(20,0,0,0)==1;if(trace){msg("\nCMUEMU open ");msg(path);msg("\n");}long x=sc3(5,(long)path,flags,mode);if(trace){msg("CMUEMU open result=");num(x);msg("\n");}return result(x);}
long write(int fd,const void *data,unsigned long size){int trace=sc3(20,0,0,0)==1;if(trace){msg("\nCMUEMU write begin fd=");num(fd);msg("\n");}long x=sc3(4,fd,(long)data,size);if(trace){msg("CMUEMU write end result=");num(x);msg("\n");}return result(x);}
/* Keep kernel console visible in this diagnostic run; do not skip any initcall. */
int klogctl(int type,char *buffer,int size){if(type==6){msg("\nCMUEMU diagnostic: retain kernel console\n");return result(sc3(103,8,0,8));}return result(sc3(103,type,(long)buffer,size));}
int ioctl(int fd,unsigned long request,unsigned long argument){int trace=sc3(20,0,0,0)==1;if(trace){msg("\nCMUEMU ioctl begin fd=");num(fd);msg(" request=");num(request);msg("\n");}long x=sc3(54,fd,request,argument);if(trace){msg("CMUEMU ioctl end result=");num(x);msg("\n");}return result(x);}
/* Bounded diagnosis of the native-init socket receive loop; no retries or delays. */
long recvmsg(int fd,void *message,int flags)
{
    static unsigned count;
    long x=sc3(297,fd,(long)message,flags);
    if(sc3(20,0,0,0)==1){
        unsigned current=++count;
        if(current<=8 || (!(current&4095) && current<=32768)){
            char line[128];unsigned n=0;
            const char *prefix="\nCMUEMU recvmsg sample ";
            while(*prefix)line[n++]=*prefix++;
            unsigned values[4]={current,fd,flags,x};
            for(unsigned i=0;i<4;i++){
                for(int shift=28;shift>=0;shift-=4)
                    line[n++]="0123456789abcdef"[(values[i]>>shift)&15];
                line[n++]=' ';
            }
            line[n++]='\n';line[n]=0;msg(line);
        }
    }
    return result(x);
}
extern char **environ;
int execv(const char *path,char *const *arguments)
{
    msg("\nCMUEMU execv ");msg(path);msg("\n");
    long x=sc3(11,(long)path,(long)arguments,(long)environ);
    msg("CMUEMU execv failed raw_result=");num(x);msg("\n");
    return result(x);
}
