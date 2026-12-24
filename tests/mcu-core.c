/* SPDX-License-Identifier: GPL-3.0-or-later
 * CPU conformance checks against REJ09B0137-0400Z, not vendor firmware.
 */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "cpu.h"
#include "mem.h"
extern int cmu_probe_requested;
extern void cmu_probe_begin(void);
extern void cmu_probe_context(int load, unsigned task_address, unsigned table_address);

int main(void)
{
    cmu_probe_requested = 1;
    init_regs(); init_mem(); m32c_set_cpu(CPU_M16C);
    /* Actual M16C INT #33, INT #2, REIT, JMPI.W disp20[A1]. */
    const unsigned char software_int[] = {0xeb, 0xe1};
    const unsigned char switching_int[] = {0xeb, 0xc2};
    const unsigned char jump[] = {0x7d, 0x2d, 0x00, 0x30, 0x0c};
    const unsigned char store_context[] = {0x7d, 0xf0, 0x00, 0x08, 0x00, 0x40, 0x0c};
    const unsigned char load_context[] = {0x7c, 0xf0, 0x00, 0x08, 0x00, 0x40, 0x0c};
    const unsigned char sub_byte_a1[] = {0xa8, 0x05};
    const unsigned char add_byte_a1[] = {0xa0, 0x05};
    const unsigned char ldipl[] = {0x7d, 0xa3};
    mem_put_blk(0xc0100, software_int, 2);
    mem_put_blk(0xc0110, switching_int, 2);
    mem_put_qi(0xc0200, 0xfb);
    mem_put_psi(0xc0000 + 33 * 4, 0xc0200);
    mem_put_psi(0xc0000 + 2 * 4, 0xc0200);
    mem_put_blk(0xc0400, jump, 5);
    mem_put_blk(0xc0500, store_context, 7);
    mem_put_blk(0xc0510, load_context, 7);
    mem_put_blk(0xc0600, sub_byte_a1, 2);
    mem_put_blk(0xc0610, add_byte_a1, 2);
    mem_put_blk(0xc0620, ldipl, 2);
    mem_put_hi(0xc3008, 0x20);
    mem_put_hi(0x3008, 0); /* Low 16-bit alias deliberately differs. */
    mem_put_qi(0x800, 3);
    mem_put_qi(0xc4006, 0xc8); /* R0,R1,A0, with gaps for R2,R3. */
    mem_put_qi(0xc4007, 10); /* SP correction. */
    put_reg(pc, 0xc0100);
    cmu_probe_begin();
    put_reg(intb, 0xc0000);
    for (unsigned i = 0; i < 2; i++) {
        unsigned origin = i ? 0xc0110 : 0xc0100;
        put_reg(isp, 0x2000); put_reg(usp, 0x2800);
        put_reg(flags, 0x50c1); put_reg(pc, origin);
        assert(decode_opcode() == M32C_MAKE_STEPPED());
        assert(get_reg(pc) == 0xc0200);
        assert(get_reg(sp) == (i ? 0x1ffc : 0x27fc));
        assert(mem_get_qi(get_reg(sp) + 3) == 0x5c);
        assert(decode_opcode() == M32C_MAKE_STEPPED());
        assert(get_reg(pc) == origin + 2);
        assert(get_reg(flags) == 0x50c1);
        assert(get_reg(isp) == 0x2000 && get_reg(usp) == 0x2800);
    }
    /* Independently constructed hardware frame: PC=B1234, FLG=60C1.
     * This checks decoding independently of our interrupt-frame encoder.
     */
    put_reg(flags, 0); put_reg(isp, 0x2100); put_reg(usp, 0x2800);
    mem_put_qi(0x2100, 0x34); mem_put_qi(0x2101, 0x12);
    mem_put_qi(0x2102, 0xc1); mem_put_qi(0x2103, 0x6b);
    put_reg(pc, 0xc0200);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(pc) == 0xb1234 && get_reg(flags) == 0x60c1);
    assert(get_reg(isp) == 0x2104 && get_reg(usp) == 0x2800);
    /* Byte source is zero-extended for the 16-bit address-register result. */
    put_reg(flags, 0); put_reg(a1, 0x379b); put_reg(r0, 0x10);
    put_reg(pc, 0xc0600);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(a1) == 0x378b && !(get_reg(flags) & FLAGBIT_Z));
    put_reg(a1, 0xff80); put_reg(r0, 0xff); put_reg(pc, 0xc0610);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(a1) == 0x007f && (get_reg(flags) & FLAGBIT_C));
    put_reg(flags, 0x40); put_reg(pc, 0xc0620);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(flags) == 0x3040);
    put_reg(a1, 8); put_reg(pc, 0xc0400);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(pc) == 0xc0420);
    put_reg(flags, 0); put_reg(isp, 0x2000);
    put_reg(r0, 0x1111); put_reg(r1, 0x2222); put_reg(a0, 0x3333);
    mem_put_hi(0x1ffa, 0xabcd); /* Slot for unselected R2 must be preserved. */
    put_reg(pc, 0xc0500);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(pc) == 0xc0507);
    assert(get_reg(sp) == 0x1ff6);
    assert(mem_get_hi(0x1ff6) == 0x1111);
    assert(mem_get_hi(0x1ff8) == 0x2222);
    assert(mem_get_hi(0x1ffa) == 0xabcd);
    assert(mem_get_hi(0x1ffe) == 0x3333);
    put_reg(r0, 0); put_reg(r1, 0); put_reg(a0, 0);
    put_reg(pc, 0xc0510);
    assert(decode_opcode() == M32C_MAKE_STEPPED());
    assert(get_reg(pc) == 0xc0517);
    assert(get_reg(sp) == 0x2000);
    assert(get_reg(r0) == 0x1111 && get_reg(r1) == 0x2222 && get_reg(a0) == 0x3333);
    assert(get_reg(flags) == 0);
    /* This address is ordinary CMU RAM: do not invoke host newlib syscalls. */
    mem_put_hi(0x400, 0x5678);
    assert(mem_get_hi(0x400) == 0x5678);
    puts("MCU core: independent REIT frame, INT stacks, byte arithmetic/LDIPL, 20-bit jump, context slots and RAM pass");
}
