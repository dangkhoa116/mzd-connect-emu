/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdio.h>
#include "../src/mcu-can.h"

static uint8_t registers[0x300];
static CmuCan s;
static void setup(bool fifo)
{
    memset(registers, 0, sizeof(registers));
    cmu_can_init(&s, registers);
    assert(cmu_can_write(&s, 0x2c1, fifo ? 5 : 4)); /* Mixed IDs. */
    assert(cmu_can_write(&s, 0x2c0, 0x80));
}
static CmuCanFrame frame(unsigned id, unsigned byte)
{
    CmuCanFrame f = {.id = id, .length = 2, .data = {byte, 0xa5}};
    return f;
}
int main(void)
{
    setup(false);
    CmuCanFrame f = frame(0x395, 1);
    assert(!cmu_can_receive(&s, &f, 10)); /* No armed receive mailbox. */
    cmu_can_put32(registers, 0x395u << 18);
    cmu_can_put32(registers + 0x200, 0x1fffffff);
    cmu_can_put32(registers + 0x22c, 1);
    assert(cmu_can_write(&s, 0x2a0, 0x40));
    assert(cmu_can_receive(&s, &f, 0x1234));
    assert(registers[5] == 2 && registers[6] == 1 && registers[7] == 0xa5);
    assert(registers[14] == 0x34 && registers[15] == 0x12);
    assert(registers[0x2a0] == 0x41 && (s.events & CMU_CAN_RX));
    assert(registers[0x2c3] & 1);
    assert(cmu_can_read(&s, 0x2d2) == 0); /* Lowest receive mailbox. */
    assert(cmu_can_write(&s, 0x2d6, 0x54));
    assert(cmu_can_write(&s, 0x2d7, 0x0e)); /* 0x395 << 2 = 0xE54. */
    assert(registers[0x2d6] == 0x72 && registers[0x2d7] == 0x20);
    f.id++; assert(!cmu_can_receive(&s, &f, 11));
    f.id--; f.data[0] = 2; assert(cmu_can_receive(&s, &f, 12));
    assert(registers[6] == 2 && registers[0x2a0] == 0x45);
    assert(cmu_can_write(&s, 0x2a0, 0x40));
    assert(registers[0x2a0] == 0x40);
    assert(cmu_can_read(&s, 0x2d2) == 0x80);
    assert(cmu_can_write(&s, 0x2a0, 0x50));
    f.data[0] = 3; assert(cmu_can_receive(&s, &f, 13));
    f.data[0] = 4; assert(!cmu_can_receive(&s, &f, 14));
    assert(registers[6] == 3); /* One shot cannot be overwritten. */
    assert(cmu_can_write(&s, 0x2a0, 0));
    assert(cmu_can_write(&s, 0x2a0, 0x40));
    assert(cmu_can_receive(&s, &f, 15));
    assert(!cmu_can_write(&s, 0x2c2, 0)); /* Status is read-only. */
    assert(cmu_can_write(&s, 0x2c0, 0x82));
    assert(!cmu_can_receive(&s, &f, 16)); /* Halted bus. */
    assert(cmu_can_write(&s, 0x2d3, 3));
    assert(cmu_can_write(&s, 0x2d1, 0x49));
    assert(cmu_can_read(&s, 0x2d2) == 0);
    assert(cmu_can_read(&s, 0x2d2) == 3);
    assert(cmu_can_read(&s, 0x2d2) == 6);
    assert(cmu_can_read(&s, 0x2d2) == 0x80);

    setup(true);
    cmu_can_put32(registers + 0x220, 0x300u << 18);
    cmu_can_put32(registers + 0x224, 0x300u << 18);
    cmu_can_put32(registers + 0x218, 0x1c000000);
    cmu_can_put32(registers + 0x21c, 0x1c000000);
    cmu_can_put32(registers + 0x22c, 0x30000000); /* IRQ at warning count 3. */
    assert(cmu_can_write(&s, 0x2c8, 1));
    for (unsigned i = 0; i < 4; i++) {
        f = frame(0x390 + i, i);
        assert(cmu_can_receive(&s, &f, i));
        assert(registers[0x2c8] == (i == 0 ? 3 : i == 1 ? 5 : i == 2 ? 0x47 : 0x29));
        if (i < 2) assert(!(s.events & CMU_CAN_RF));
    }
    assert(s.events & CMU_CAN_RF);
    assert(cmu_can_read(&s, 0x2d2) == 28);
    f = frame(0x399, 9); assert(cmu_can_receive(&s, &f, 5));
    assert(registers[28 * 16 + 6] == 1 && (registers[0x2c8] & 0x10));
    assert(cmu_can_write(&s, 0x2c9, 255)); assert(s.rx_count == 4); /* Lost flag protects pointer. */
    assert(cmu_can_write(&s, 0x2c8, 1));
    assert(cmu_can_write(&s, 0x2c9, 255));
    assert(registers[28 * 16 + 6] == 2 && s.rx_count == 3);
    assert(cmu_can_write(&s, 0x2c8, 0));
    assert(registers[0x2c8] == 0x80 && s.rx_count == 0);
    /* No explicit external ACK peer: queue remains pending, no success IRQ. */
    assert(cmu_can_write(&s, 0x2ca, 1));
    f = frame(0x410, 0x31); cmu_can_encode(registers + 24 * 16, &f, 0);
    assert(cmu_can_write(&s, 0x2cb, 255));
    CmuCanFrame tx;
    for (unsigned i = 0; i < 100; i++) assert(!cmu_can_tick(&s, &tx));
    assert(s.tx_count == 1 && s.transmitted == 0 && !(s.events & CMU_CAN_TF));
    s.ack_peer = true; cmu_can_put32(registers + 0x22c, 0x03000000);
    for (unsigned i = 0; i < 31; i++) assert(!cmu_can_tick(&s, &tx));
    assert(cmu_can_tick(&s, &tx));
    assert(tx.id == 0x410 && tx.length == 2 && tx.data[0] == 0x31);
    assert(s.tx_count == 0 && (s.events & CMU_CAN_TF));
    /* Full TX FIFO rejects a fifth push without corrupting queued frames. */
    for (unsigned i = 0; i < 4; i++) {
        f = frame(0x420 + i, i); cmu_can_encode(registers + 24 * 16, &f, 0);
        assert(cmu_can_write(&s, 0x2cb, 255));
    }
    assert(registers[0x2ca] == 0x49);
    assert(!cmu_can_write(&s, 0x2cb, 255) && s.tx_count == 4);
    assert(cmu_can_write(&s, 0x2c1, 4)); /* FIFO disabled: cannot transmit its queue. */
    for (unsigned i = 0; i < 64; i++) assert(!cmu_can_tick(&s, &tx));
    assert(cmu_can_write(&s, 0x2c1, 5));
    for (unsigned i = 0; i < 4; i++) {
        bool sent = false;
        for (unsigned j = 0; j < 32; j++) sent |= cmu_can_tick(&s, &tx);
        assert(sent && tx.id == 0x420 + i && tx.data[0] == i);
    }
    assert(registers[0x2ca] == 0x81);

    /* Mixed FIFO compares IDE/RTR across both rules, separately from IDs. */
    setup(true);
    cmu_can_put32(registers + 0x220, 0x123u << 18);
    cmu_can_put32(registers + 0x224, 0xc0000123);
    cmu_can_put32(registers + 0x218, 0x1fffffff);
    cmu_can_put32(registers + 0x21c, 0x1fffffff);
    assert(cmu_can_write(&s, 0x2c8, 1));
    f = frame(0x123, 7); f.extended = true;
    assert(cmu_can_receive(&s, &f, 0));
    assert(cmu_can_get32(registers + 28 * 16) == 0x80000123);
    assert(cmu_can_write(&s, 0x2c9, 255));
    f.extended = false; f.remote = true;
    assert(cmu_can_receive(&s, &f, 1));
    assert(cmu_can_get32(registers + 28 * 16) == ((0x123u << 18) | 0x40000000));
    assert(registers[28 * 16 + 6] == 0); /* RTR carries DLC but no data. */
    f.id = 0x124; assert(!cmu_can_receive(&s, &f, 2));
    f.id = 0x800; assert(!cmu_can_receive(&s, &f, 2));
    f.extended = true; f.id = 0x20000000; assert(!cmu_can_receive(&s, &f, 2));

    /* Overrun mode retains the old payload, in mailbox and FIFO mode. */
    setup(false);
    assert(cmu_can_write(&s, 0x2c1, 0x0c));
    cmu_can_put32(registers, 0x395u << 18);
    cmu_can_put32(registers + 0x200, 0x1fffffff);
    assert(cmu_can_write(&s, 0x2a0, 0x40));
    f = frame(0x395, 7); assert(cmu_can_receive(&s, &f, 1));
    f.data[0] = 9; assert(cmu_can_receive(&s, &f, 2));
    assert(registers[6] == 7 && (registers[0x2a0] & 4));
    setup(true);
    assert(cmu_can_write(&s, 0x2c1, 0x0d));
    assert(cmu_can_write(&s, 0x2c8, 1)); /* Zero masks accept any ID. */
    for (unsigned i = 0; i < 4; i++) {
        f = frame(0x390 + i, i); assert(cmu_can_receive(&s, &f, i));
    }
    f = frame(0x399, 9); assert(!cmu_can_receive(&s, &f, 5));
    assert(s.rx_count == 4 && registers[28 * 16 + 6] == 0 && s.lost == 1);
    for (unsigned mailbox_priority = 0; mailbox_priority < 2; mailbox_priority++) {
        setup(false); s.ack_peer = true;
        assert(cmu_can_write(&s, 0x2c1, mailbox_priority ? 0x14 : 4));
        f = frame(0x500, 0); cmu_can_encode(registers, &f, 0);
        f = frame(0x100, 1); cmu_can_encode(registers + 16, &f, 0);
        assert(cmu_can_write(&s, 0x2a0, 0x80));
        assert(cmu_can_write(&s, 0x2a1, 0x80));
        for (unsigned i = 0; i < 31; i++) assert(!cmu_can_tick(&s, &tx));
        assert(cmu_can_tick(&s, &tx));
        assert(tx.id == (mailbox_priority ? 0x500u : 0x100u));
    }
    puts("MCU CAN: mailbox filters/one-shot/status, FIFO boundaries/overrun/IRQ, explicit ACK peer pass");
}
