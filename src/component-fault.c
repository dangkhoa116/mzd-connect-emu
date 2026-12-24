/* Diagnostic ARM fault capture. The original signal is delivered again. */
#define _GNU_SOURCE
#include <signal.h>
#include <ucontext.h>
#include <stddef.h>

static long call3(long nr, long a, long b, long c)
{
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = nr;
    __asm__ volatile("svc 0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory", "cc");
    return r0;
}
static void text(int fd, const char *s)
{
    unsigned n = 0;
    while (s[n]) n++;
    call3(4, fd, (long)s, n);
}
static void hex(int fd, unsigned value)
{
    char s[11] = "0x00000000";
    for (int n = 0; n < 8; n++) s[2+n] = "0123456789abcdef"[(value >> (28-4*n)) & 15];
    text(fd, s);
}
static void fault(int number, siginfo_t *info, void *context)
{
    ucontext_t *u = context;
    int fd = call3(5, (long)"/dev/console", 1, 0);
    text(fd, "\nCMUEMU_COMPONENT_FAULT signal="); hex(fd, number);
    text(fd, " pc="); hex(fd, u->uc_mcontext.arm_pc);
    text(fd, " lr="); hex(fd, u->uc_mcontext.arm_lr);
    text(fd, " address="); hex(fd, (unsigned long)info->si_addr);
    text(fd, "\nCMUEMU_COMPONENT_MAPS_BEGIN\n");
    int maps = call3(5, (long)"/proc/self/maps", 0, 0);
    if (maps >= 0) {
        char buffer[512];
        for (unsigned n = 0; n < 32; n++) {
            long got = call3(3, maps, (long)buffer, sizeof(buffer));
            if (got <= 0) break;
            call3(4, fd, (long)buffer, got);
        }
        call3(6, maps, 0, 0);
    }
    text(fd, "CMUEMU_COMPONENT_MAPS_END\n");
    call3(6, fd, 0, 0);
    struct sigaction original = {0};
    original.sa_handler = SIG_DFL;
    sigemptyset(&original.sa_mask);
    sigaction(number, &original, NULL);
    raise(number);
}
__attribute__((constructor)) static void install(void)
{
    struct sigaction action = {0};
    action.sa_sigaction = fault;
    action.sa_flags = SA_SIGINFO;
    sigemptyset(&action.sa_mask);
    sigaction(SIGSEGV, &action, NULL);
    sigaction(SIGABRT, &action, NULL);
}
