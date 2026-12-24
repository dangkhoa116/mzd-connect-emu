/* SPDX-License-Identifier: MIT */
#define _DEFAULT_SOURCE
#include <grp.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void)
{
    struct stat ownership;
    const char *watcher = "/tmp/store-fm/data_persist/radio-toggle/radio-toggle.sh";
    if (stat("/tmp/store-fm", &ownership) || !ownership.st_uid || !ownership.st_gid) {
        fputs("The private test directory must have a non-root owner and group\n", stderr);
        return 1;
    }
    if (setgroups(0, NULL) || setgid(ownership.st_gid) || setuid(ownership.st_uid)) {
        perror("Drop watcher privileges");
        return 1;
    }
    execl("/bin/sh", "/bin/sh", watcher, "daemon", (char *)NULL);
    perror("Start Store FM watcher");
    return 1;
}
