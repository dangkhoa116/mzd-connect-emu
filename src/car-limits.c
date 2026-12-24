/* SPDX-License-Identifier: MIT
 * Run a program with the resource limits the car's own init (init_cmu) sets for
 * everything it starts. The guest does not run that init. BusyBox cannot set the
 * message queue size, and without it the hands-free audio program does not start.
 */
#include <stdio.h>
#include <sys/resource.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    static const struct { int resource; struct rlimit limit; } car[] = {
        { RLIMIT_CORE, { RLIM_INFINITY, RLIM_INFINITY } },
        { RLIMIT_NOFILE, { 4096, 4096 } },
        { RLIMIT_STACK, { 131072, RLIM_INFINITY } },
        { RLIMIT_MSGQUEUE, { 104857600, 104857600 } },
    };
    if (argc < 2) return 2;
    for (unsigned i = 0; i < sizeof(car) / sizeof(car[0]); i++)
        if (setrlimit(car[i].resource, &car[i].limit)) { perror("setrlimit"); return 1; }
    execvp(argv[1], argv + 1);
    perror(argv[1]);
    return 1;
}
