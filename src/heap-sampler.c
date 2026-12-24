/* Optional ARM/glibc allocator diagnostics. Adds one sampling thread and FILE.
 * Uses the exported mallinfo ABI, not fixed browser SDK addresses. Not a timing baseline.
 * No executable or firmware files are modified.
 */
#if !defined(__arm__) || __SIZEOF_LONG__ != 4
#error This sampler requires the documented 32-bit ARM allocator ABI
#endif
typedef unsigned long pthread_t;
typedef struct _IO_FILE FILE;
struct timespec { long tv_sec, tv_nsec; };
extern char *getenv(const char *);
extern int pthread_create(pthread_t *, const void *, void *(*)(void *), void *);
extern int pthread_detach(pthread_t);
extern FILE *fopen(const char *, const char *);
extern int fprintf(FILE *, const char *, ...);
extern int fflush(FILE *);
struct allocator_info { int arena,ordblks,smblks,hblks,hblkhd,usmblks,fsmblks,uordblks,fordblks,keepcost; };
extern struct allocator_info mallinfo(void);
struct image_info { const char *name; void *base; const char *symbol; void *address; };
extern int dladdr(const void *,struct image_info *);
extern int nanosleep(const struct timespec *, struct timespec *);
extern int clock_gettime(int, struct timespec *);
static void *sample(void *path)
{
    FILE *out = fopen(path, "a");
    if (!out) return 0;
    struct timespec first, now, delay = { 5, 0 };
    clock_gettime(1, &first);
    for (;;) {
        clock_gettime(1, &now);
        fprintf(out, "<sample seconds=\"%ld\">\n", now.tv_sec-first.tv_sec);
        struct allocator_info info=mallinfo();
        fprintf(out, "<opera arena=\"%u\" allocated=\"%u\" free=\"%u\" mmap=\"%u\"/>\n",
                (unsigned)info.arena,(unsigned)info.uordblks,
                (unsigned)info.fordblks,(unsigned)info.hblkhd);
        fprintf(out, "</sample>\n");
        fflush(out);
        nanosleep(&delay, 0);
    }
    return 0;
}
__attribute__((constructor)) static void start(void)
{
    struct image_info image;
    if (!dladdr((const void *)mallinfo,&image) || !image.name) return;
    const char *name=image.name;
    for(const char *p=name;*p;p++) if(*p=='/') name=p+1;
    const char expected[]="opera";unsigned i=0;
    while(expected[i] && name[i]==expected[i]) i++;
    if(expected[i] || name[i]) return;
    char *path = getenv("CMU_MALLOC_LOG");
    pthread_t thread;
    if (path && *path && !pthread_create(&thread, 0, sample, path))
        pthread_detach(thread);
}
