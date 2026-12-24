/* SPDX-License-Identifier: MIT
 * Intercept host I/O to verify emitted evdev records without host devices.
 */
#include <assert.h>
#include <fcntl.h>
#include <linux/input.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

static struct input_event recorded[16];
static int count;
static char device[100];
static int fake_open(const char *name, int flags, ...)
{
    assert(flags == O_WRONLY);
    snprintf(device, sizeof(device), "%s", name);
    return 7;
}
static ssize_t fake_write(int fd, const void *data, size_t size)
{
    assert(fd == 7 && size == sizeof(struct input_event) && count < 16);
    memcpy(&recorded[count++], data, size);
    return (ssize_t)size;
}
static int fake_close(int fd) { assert(fd == 7); return 0; }
static int fake_usleep(useconds_t t) { assert(t == 40000); return 0; }
#define open fake_open
#define write fake_write
#define close fake_close
#define usleep fake_usleep
#define main agent_input_main
#include "../src/agent-input.c"
#undef main
#undef open
#undef write
#undef close
#undef usleep

static void expect(int i, unsigned type, unsigned code, int value)
{
    assert(recorded[i].type == type && recorded[i].code == code && recorded[i].value == value);
}
int main(void)
{
    char *key[] = {"agent-input", "key", "50", NULL};
    assert(agent_input_main(3, key) == 0);
    assert(!strcmp(device, "/dev/input/keyboard0") && count == 4);
    expect(0, EV_KEY, KEY_M, 1); expect(1, EV_SYN, SYN_REPORT, 0);
    expect(2, EV_KEY, KEY_M, 0); expect(3, EV_SYN, SYN_REPORT, 0);
    count = 0;
    char *pointer[] = {"agent-input", "pointer", "-5", "9", "1", NULL};
    assert(agent_input_main(5, pointer) == 0);
    assert(!strcmp(device, "/dev/input/emu-pointer") && count == 7);
    expect(0, EV_REL, REL_X, -5); expect(1, EV_REL, REL_Y, 9);
    expect(2, EV_SYN, SYN_REPORT, 0); expect(3, EV_KEY, BTN_LEFT, 1);
    expect(4, EV_SYN, SYN_REPORT, 0); expect(5, EV_KEY, BTN_LEFT, 0);
    expect(6, EV_SYN, SYN_REPORT, 0);
    puts("PASS guest helper Linux event sequence (I/O intercepted; no native firmware)");
    return 0;
}
