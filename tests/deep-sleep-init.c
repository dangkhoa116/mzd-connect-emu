/* SPDX-License-Identifier: MIT
 * PID 1 of check-deep-sleep.py: two suspend-to-RAM cycles through /suspend
 * (src/lab-suspend.c), the same boot and the same memory afterwards.
 */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/wait.h>
#include <unistd.h>

#define WORDS (32u * 1024 * 1024 / 4)

static void show(const char *label, const char *path, char *text) {
    int fd = open(path, O_RDONLY);
    ssize_t n = fd < 0 ? -1 : read(fd, text, 127);
    text[n < 0 ? 0 : n] = 0;
    text[strcspn(text, "\n")] = 0;
    if (fd >= 0) close(fd);
    printf("%s=%s\n", label, text);
}

static int cycle(const char *seconds) {
    int status;
    pid_t pid = fork();
    if (!pid) {
        execl("/suspend", "suspend", "mem", seconds, (char *)NULL);
        _exit(127);
    }
    waitpid(pid, &status, 0);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 255;
}

int main(void) {
    char boot[128], after[128], text[128];
    setvbuf(stdout, NULL, _IOLBF, 0);
    mount("proc", "/proc", "proc", 0, NULL);
    mount("sysfs", "/sys", "sysfs", 0, NULL);
    mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
    show("BOOT_ID", "/proc/sys/kernel/random/boot_id", boot);
    show("MEM_SLEEP", "/sys/power/mem_sleep", text);
    uint32_t *memory = malloc(WORDS * 4);
    for (uint32_t i = 0; i < WORDS; i++) memory[i] = i * 2654435761u;
    for (int i = 1; i <= 2; i++) {
        printf("CYCLE=%d START\n", i);
        printf("CYCLE=%d EXIT=%d\n", i, cycle(i == 1 ? "3" : "10"));
        uint32_t bad = 0;
        for (uint32_t w = 0; w < WORDS; w++) bad += memory[w] != w * 2654435761u;
        printf("CYCLE=%d BAD_WORDS=%u\n", i, bad);
    }
    show("AFTER_ID", "/proc/sys/kernel/random/boot_id", after);
    show("SUCCESS", "/sys/power/suspend_stats/success", text);
    show("CPUS", "/sys/devices/system/cpu/online", text);
    printf("SAME_BOOT=%d\nDONE\n", boot[0] && !strcmp(boot, after));
    sync();
    reboot(RB_POWER_OFF);
    for (;;) pause();
}
