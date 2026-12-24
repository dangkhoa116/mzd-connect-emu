/* SPDX-License-Identifier: MIT */
#include "mcu-can-live.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

/* With a descriptor as argument: one controller on a live bridge. It takes one frame
 * with the ID 0x321, answers it with 0x322 and its bytes reversed, then stops. */
static int peer(int fd)
{
    static uint8_t registers[0x300];
    CmuCan s;
    CmuCanFrame f = {0};
    unsigned bus = 9;

    cmu_can_init(&s, registers);
    s.ack_peer = true;
    assert(cmu_can_write(&s, 0x2c0, 0x80));             /* operation, standard IDs */
    cmu_can_put32(registers, 0x321u << 18);
    cmu_can_put32(registers + 0x200, 0x1fffffff);
    assert(cmu_can_write(&s, 0x2a0, 0x40));
    for (unsigned n = 0; n < 5000; n++) {
        int got = cmu_can_live_receive(fd, &bus, &f);
        assert(got >= 0);
        if (got && cmu_can_receive(&s, &f, 0)) break;
        usleep(1000);
    }
    assert(registers[0x2a0] & 1 && bus == 0);
    cmu_can_put32(registers + 16, 0x322u << 18);
    registers[16 + 5] = registers[5];
    for (unsigned i = 0; i < registers[5]; i++) registers[16 + 6 + i] = registers[6 + registers[5] - 1 - i];
    assert(cmu_can_write(&s, 0x2a1, 0x80));
    for (unsigned n = 0; n < 64; n++)
        if (cmu_can_tick(&s, &f)) return !cmu_can_live_send(fd, 0, &f);
    return 2;
}

int main(int argc, char **argv)
{
    if (argc > 1 && atoi(argv[1]) > 2) return peer(atoi(argv[1]));
    int pair[2];
    unsigned bus;
    CmuCanFrame f, sent = {.id = 0x18da10f1, .length = 3, .data = {1, 2, 3}, .extended = true};
    unsigned char bad[17] = {2};

    assert(!socketpair(AF_UNIX, SOCK_SEQPACKET, 0, pair));
    assert(cmu_can_live_receive(pair[0], &bus, &f) == 0);
    assert(cmu_can_live_send(pair[1], 1, &sent));
    assert(cmu_can_live_receive(pair[0], &bus, &f) == 1);
    assert(bus == 1 && f.id == sent.id && f.extended && !f.remote && f.length == 3 && !memcmp(f.data, sent.data, 3));
    assert(send(pair[1], bad, 17, 0) == 17 && cmu_can_live_receive(pair[0], &bus, &f) == -1);  /* no such bus */
    bad[0] = 0, bad[5] = 9;
    assert(send(pair[1], bad, 17, 0) == 17 && cmu_can_live_receive(pair[0], &bus, &f) == -1);  /* length */
    assert(send(pair[1], bad, 4, 0) == 4 && cmu_can_live_receive(pair[0], &bus, &f) == -1);
    assert(!close(pair[1]) && cmu_can_live_receive(pair[0], &bus, &f) == -1);
    puts("mcu-can-live: ok");
    return 0;
}
