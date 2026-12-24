/* SPDX-License-Identifier: MIT
 * Guest-only evdev injection into OEM keyboard/xkb and a compositor pointer.
 * These are real Linux input events, not JavaScript or mock-MMUI messages.
 */
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int number(const char *s, int low, int high)
{
    char *end;
    errno = 0;
    long n = strtol(s, &end, 10);
    if (errno || !*s || *end || n < low || n > high) {
        fprintf(stderr, "Invalid numeric argument\n"); exit(2);
    }
    return (int)n;
}
static void event(int fd, unsigned short type, unsigned short code, int value)
{
    struct input_event e;
    memset(&e, 0, sizeof(e));
    e.type = type; e.code = code; e.value = value;
    if (write(fd, &e, sizeof(e)) != sizeof(e)) { perror("evdev write"); exit(1); }
}
static void sync_events(int fd) { event(fd, EV_SYN, SYN_REPORT, 0); }
int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "key")) {
        int code = number(argv[2], 1, KEY_MAX);
        int fd = open("/dev/input/keyboard0", O_WRONLY);
        if (fd < 0) { perror("keyboard open"); return 1; }
        event(fd, EV_KEY, code, 1); sync_events(fd);
        usleep(40000);
        event(fd, EV_KEY, code, 0); sync_events(fd);
        close(fd);
    } else if (argc == 5 && !strcmp(argv[1], "pointer")) {
        int dx = number(argv[2], -32767, 32767);
        int dy = number(argv[3], -32767, 32767);
        int click = number(argv[4], 0, 1);
        int fd = open("/dev/input/emu-pointer", O_WRONLY);
        if (fd < 0) { perror("mouse open"); return 1; }
        event(fd, EV_REL, REL_X, dx); event(fd, EV_REL, REL_Y, dy); sync_events(fd);
        if (click) {
            event(fd, EV_KEY, BTN_LEFT, 1); sync_events(fd);
            usleep(40000);
            event(fd, EV_KEY, BTN_LEFT, 0); sync_events(fd);
        }
        close(fd);
    } else {
        fprintf(stderr, "Usage: agent-input key CODE | pointer DX DY CLICK\n"); return 2;
    }
    puts("Input events written; verify the UI response separately.");
    return 0;
}
