/* SPDX-License-Identifier: GPL-3.0-or-later
 * Independent M16C/5M register scenarios, R01UH0099EJ0110.
 */
#include <assert.h>
#include <stdio.h>
#include "cpu.h"
#include "mem.h"
extern int cmu_probe_requested;
extern void cmu_probe_begin(void), cmu_probe_before_step(void), cmu_probe_after_step(void);
extern unsigned cmu_probe_spi_clock(unsigned input, unsigned bits);

static void ticks(unsigned count)
{
    while (count--) { cmu_probe_before_step(); cmu_probe_after_step(); }
}
static void command(unsigned value) { mem_put_hi(0x88, value); ticks(4); }
static void dma_rx(unsigned count, unsigned control)
{
    mem_put_psi(0x180, 0x356); mem_put_psi(0x184, 0x1000);
    mem_put_hi(0x188, count - 1); mem_put_qi(0x398, 0x52);
    mem_put_qi(0x18c, control);
}

int main(void)
{
    cmu_probe_requested = 1;
    init_regs(); init_mem(); m32c_set_cpu(CPU_M16C);
    mem_put_qi(0xc0100, 0x04); /* NOP, for peripheral instruction sampling. */
    mem_put_psi(0xc0000 + 1 * 4, 0xc1000);
    mem_put_psi(0xc0000 + 21 * 4, 0xc2000);
    put_reg(pc, 0xc0100); put_reg(isp, 0x3000); put_reg(flags, 0);
    cmu_probe_begin();
    /* E2 erase -> program -> read, illegal zero-to-one, sticky error and clear. */
    mem_put_qi(0x90, 5); ticks(4);
    mem_put_qi(0x92, 1); mem_put_psi(0x80, 0x14000);
    command(0x20); command(0xd0);
    assert(mem_get_qi(0xa1) == 0x80 && (mem_get_qi(0x41) & 8));
    command(0x40); mem_put_hi(0x8c, 0xff12); ticks(4);
    command(0xf3); assert(mem_get_hi(0x8c) == 0xff12);
    command(0x40); mem_put_hi(0x8c, 0xff13); ticks(4);
    assert(mem_get_qi(0xa1) == 0x90);
    command(0xf3); assert(mem_get_hi(0x8c) == 0xff12 && mem_get_qi(0xa1) == 0x90);
    command(0x50); assert(mem_get_qi(0xa1) == 0x80);
    mem_put_psi(0x80, 0x4000); command(0x20); command(0xd0);
    assert(mem_get_qi(0xa1) == 0xa0); /* Do not alias an invalid address. */
    command(0x50);

    /* Buffered SPI: TEND only after the second queued word. */
    mem_put_qi(0x35b, 0x18);
    mem_put_qi(0x354, 0x12); ticks(1);
    mem_put_qi(0x354, 0x34); ticks(1);
    assert(cmu_probe_spi_clock(0xab, 8) == 0x12);
    assert(!(mem_get_qi(0x35c) & 0x40));
    assert(mem_get_qi(0x356) == 0xab);
    ticks(1);
    assert(cmu_probe_spi_clock(0xcd, 8) == 0x34);
    assert((mem_get_qi(0x35c) & 0x60) == 0x60);
    assert(mem_get_qi(0x356) == 0xcd);
    cmu_probe_spi_clock(0xef, 8); cmu_probe_spi_clock(0x55, 8);
    assert(mem_get_qi(0x35c) & 4); /* Retain old data on overrun. */
    assert(mem_get_qi(0x356) == 0xef);
    mem_put_qi(0x35c, 0xfb);

    /* DMA single: exactly 20 bytes, increment destination, underflow IRQ/disable. */
    dma_rx(20, 0x2d);
    for (unsigned i = 0; i < 20; i++) {
        cmu_probe_spi_clock(0x80 + i, 8); ticks(1);
    }
    for (unsigned i = 0; i < 20; i++) assert(mem_get_qi(0x1000 + i) == 0x80 + i);
    assert(mem_get_hi(0x188) == 0xffff && !(mem_get_qi(0x18c) & 12));
    assert(mem_get_qi(0x4b) & 8);
    cmu_probe_spi_clock(0x77, 8); ticks(1);
    assert(mem_get_qi(0x1014) == 0); /* Disabled DMA cannot consume the next byte. */
    mem_get_qi(0x356);
    /* Repeat reloads count/address and wraps only at the programmed boundary. */
    dma_rx(2, 0x2b);
    cmu_probe_spi_clock(0x11, 8); ticks(1);
    cmu_probe_spi_clock(0x22, 8); ticks(1);
    assert(mem_get_hi(0x188) == 1 && (mem_get_qi(0x18c) & 8));
    cmu_probe_spi_clock(0x33, 8); ticks(1);
    assert(mem_get_qi(0x1000) == 0x33 && mem_get_qi(0x1001) == 0x22);
    mem_put_qi(0x18c, 0);

    /* TX DMA completion counts bytes loaded, not bytes already clocked. The
     * final two buffered bytes must still reach the master after DMA disables.
     */
    for (unsigned i = 0; i < 20; i++) mem_put_qi(0x2000 + i, 0x40 + i);
    mem_put_psi(0x190, 0x2000); mem_put_psi(0x194, 0x354);
    mem_put_hi(0x198, 19); mem_put_qi(0x39a, 0x53); mem_put_qi(0x19c, 0x19);
    ticks(2);
    for (unsigned i = 0; i < 20; i++) {
        assert(cmu_probe_spi_clock(0, 8) == 0x40 + i);
        mem_get_qi(0x356); ticks(1);
    }
    assert(!(mem_get_qi(0x19c) & 8) && (mem_get_qi(0x4c) & 8));
    assert(mem_get_qi(0x35c) & 0x40);

    /* Hardware tie priority: TA0 outranks E2; IPL masks equal-priority requests. */
    put_reg(intb, 0xc0000); put_reg(pc, 0xc0100); put_reg(flags, 0x40);
    mem_put_qi(0x41, 0x0b); mem_put_qi(0x55, 0x0b);
    ticks(1); assert(get_reg(pc) == 0xc2000 && (get_reg(flags) & 0x7000) == 0x3000);
    assert(!(mem_get_qi(0x55) & 8) && (mem_get_qi(0x41) & 8));
    put_reg(pc, 0xc0100); put_reg(flags, 0x3040); ticks(1);
    assert(get_reg(pc) == 0xc0100); /* Equal priority remains pending. */
    put_reg(flags, 0x40); ticks(1); assert(get_reg(pc) == 0xc1000);
    puts("MCU peripherals: E2 persistence/errors, buffered SPI/overrun, DMA bounds/repeat and IRQ priority pass");
}
