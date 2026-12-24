/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/gpu-2d.h"

typedef struct Memory {
    uint8_t data[4096];
    uint32_t deny_read, deny_write;
    unsigned reads, prepares, commits;
} Memory;
static bool readable(void *opaque, uint32_t address, void *data, size_t bytes)
{
    Memory *m = opaque;
    m->reads++;
    if ((uint64_t)address + bytes > sizeof m->data ||
        (m->deny_read && address <= m->deny_read && address + bytes > m->deny_read))
        return false;
    memcpy(data, m->data + address, bytes);
    return true;
}
static bool prepare(void *opaque, uint32_t address, size_t bytes)
{
    Memory *m = opaque;
    m->prepares++;
    return (uint64_t)address + bytes <= sizeof m->data &&
        !(m->deny_write && address <= m->deny_write && address + bytes > m->deny_write);
}
static void commit(void *opaque, const Cmu2dWrite *w)
{
    Memory *m = opaque;
    m->commits++;
    for (unsigned i = 0; i < w->bytes; i++) m->data[w->address+i] = w->value >> (i*8);
}
static void state(Cmu2d *s, uint32_t address, uint32_t value)
{ assert(cmu_2d_state(s, address, value)); }
static Cmu2d initial(bool blit, unsigned format)
{
    Cmu2d s;
    cmu_2d_init(&s, true);
    state(&s, 0x1228, 0x400);
    state(&s, 0x122c, 32);
    state(&s, 0x1234, (blit ? 0x2000 : 0) | format);
    state(&s, 0x125c, blit ? 0x0020cccc : 0x00200000);
    state(&s, 0x1260, 0);
    state(&s, 0x1264, 0x00080008);
    state(&s, 0x12c0, 0x7f123456);
    state(&s, 0x1200, 0x100);
    state(&s, 0x1204, 32);
    state(&s, 0x120c, format << 24);
    state(&s, 0x1210, 0x00010001);
    return s;
}
static Cmu2dResult draw(Cmu2d *s, Memory *m, const uint32_t *rects, unsigned n)
{ return cmu_2d_draw(s, 0x20000000 | n << 8, rects, n*2, readable, prepare, commit, m); }
static void expect_pixel(const Memory *m, unsigned a, const uint8_t *bytes, unsigned n)
{ assert(!memcmp(m->data+a, bytes, n)); }

static void walker_state(void)
{
    /* Literal original libGAL values, plus this implementation's endpoints.
     * Final pixels are tested directly, without assuming a traversal order.
     */
    const uint32_t blocks[] = {0x00030003, 0x00030008, 0x00040003,
                               0x00040008, 0x00000000, 0x00080008};
    const uint32_t rect[] = {0x00010001, 0x00030004};
    const uint8_t fill[] = {0x56, 0x34, 0x12, 0x7f};
    for (unsigned blit = 0; blit < 2; blit++)
        for (unsigned pe20 = 0; pe20 < 2; pe20++)
            for (unsigned format = blit ? 4 : 6; format <= 6; format++)
                for (unsigned b = 0; b < sizeof blocks / sizeof blocks[0]; b++)
                    for (unsigned bit31 = 0; bit31 < 2; bit31++) {
                        Cmu2d s = initial(blit, format);
                        Memory m = {0};
                        uint8_t expected[sizeof m.data];
                        unsigned bpp = format == 4 ? 2 : 4;
                        s.pe20 = pe20;
                        state(&s, 0x120c, format << 24 | format);
                        state(&s, 0x1268, 0xff);
                        state(&s, 0x1270, 0x7f123456);
                        state(&s, 0x1274, 0x7f123456);
                        state(&s, 0x1234, (blit ? 0x2000 : 0) | format |
                                          (bit31 ? 0x80000000u : 0));
                        state(&s, 0x1324, blocks[b]);
                        assert(cmu_2d_has(&s, 0x1324));
                        assert(cmu_2d_reg(&s, 0x1324) == blocks[b]);
                        memset(m.data, 0xa5, sizeof m.data);
                        for (unsigned i = 0x100; i < 0x200; i++)
                            m.data[i] = (uint8_t)(i * 29 + 7);
                        memcpy(expected, m.data, sizeof expected);
                        for (unsigned y = 1; y < 3; y++)
                            for (unsigned x = 1; x < 4; x++)
                                memcpy(expected + 0x400 + y*32 + x*bpp,
                                       blit ? m.data + 0x100 + y*32 + x*bpp : fill,
                                       bpp);
                        assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
                        assert(m.commits == 6 && m.prepares == 6);
                        assert(m.reads == (blit ? 6u : 0u));
                        assert(!memcmp(m.data, expected, sizeof expected));
                    }

    Cmu2d s = initial(true, 6);
    state(&s, 0x1324, 0x00030003);
    Cmu2d before = s;
    const uint32_t invalid[] = {0x00030009, 0x00090003, 0x00030020,
                                0x00200003, 0x0003ffff, 0xffff0003};
    for (unsigned i = 0; i < sizeof invalid / sizeof invalid[0]; i++) {
        assert(!cmu_2d_state(&s, 0x1324, invalid[i]));
        assert(!memcmp(s.reg, before.reg, sizeof s.reg));
        assert(!memcmp(s.written, before.written, sizeof s.written));
    }
    Memory m = {0};
    state(&s, 0x1234, 0x80001006); /* Line remains unsupported. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x1234, 0xa0002006); /* WalkerV2 is a separate unsupported bit. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x1234, 0x80002006);
    state(&s, 0x120c, 0x06001006); /* Mono source pack remains unsupported. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    assert(!m.commits && !m.prepares && !m.reads);
    state(&s, 0x120c, 0x06000006);
    m.deny_write = 0x448; /* A late fault still rolls back the whole draw. */
    memset(m.data, 0xa5, sizeof m.data);
    assert(draw(&s, &m, rect, 1) == CMU_2D_BAD_ACCESS);
    assert(!m.commits && m.data[0x424] == 0xa5);
}

int main(void)
{
    walker_state();
    Memory m;
    Cmu2d s;
    uint32_t rect[] = {0x00010001, 0x00030004};
    const uint8_t fill[] = {0x56, 0x34, 0x12, 0x7f};
    memset(&m, 0, sizeof m);
    memset(m.data, 0xa5, sizeof m.data);
    s = initial(false, 6);
    /* Both rectangle and clip use exclusive BR. */
    state(&s, 0x1260, 0x00020002);
    state(&s, 0x1264, 0x00040003);
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    assert(m.commits == 1 && m.reads == 0);
    expect_pixel(&m, 0x448, fill, 4);
    assert(m.data[0x444] == 0xa5 && m.data[0x44c] == 0xa5 && m.data[0x468] == 0xa5);

    /* Original PE10 clear uses an eight-byte pattern. Equal32-bit halves
     * make phase irrelevant even at an odd pixel/row start. PE20 color ignored.
     */
    memset(&m, 0, sizeof m);
    memset(m.data, 0xa5, sizeof m.data);
    s = initial(false, 6); s.pe20 = false;
    state(&s, 0x1268, 0xff);
    state(&s, 0x1270, 0xc0183254);
    state(&s, 0x1274, 0xc0183254);
    state(&s, 0x12c0, 0xffffffff);
    const uint8_t pe10[] = {0x54, 0x32, 0x18, 0xc0};
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    assert(m.commits == 6 && m.reads == 0);
    expect_pixel(&m, 0x424, pe10, 4);
    expect_pixel(&m, 0x42c, pe10, 4);
    expect_pixel(&m, 0x444, pe10, 4);
    assert(m.data[0x420] == 0xa5 && m.data[0x430] == 0xa5 && m.data[0x464] == 0xa5);
    m.commits = 0;
    state(&s, 0x1274, 0xc0183255);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    assert(!m.commits);
    state(&s, 0x1274, 0xc0183254);
    state(&s, 0x1268, 0x7f);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x1268, 0x1ff); /* Strict mask-only encoding. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    assert(!m.commits);

    /* Active-low per-field write masks: effective values, not raw masks.
     * Original initialization fffff6ff only disables YUVRGB.
     */
    s = initial(false, 6);
    state(&s, 0x12d8, 0xfffff6ff);
    assert(cmu_2d_reg(&s, 0x12d8) == 0);
    memset(&m, 0, sizeof m);
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    state(&s, 0x12d8, 0xfffff7ff); /* YUVRGB=1, its mask11=0. */
    assert(cmu_2d_reg(&s, 0x12d8) == 0x100);
    m.commits = 0;
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    assert(!m.commits);
    state(&s, 0x12d8, 0xfffffeff); /* YUVRGB data0, mask11=1: preserve1. */
    assert(cmu_2d_reg(&s, 0x12d8) == 0x100);
    state(&s, 0x12d8, 0xfffff6ff);
    assert(cmu_2d_reg(&s, 0x12d8) == 0);
    state(&s, 0x12d8, 0xfffffff7); /* Set YUV0 only. */
    assert(cmu_2d_reg(&s, 0x12d8) == 1);
    state(&s, 0x12d8, 0xfffff6ff); /* Preserve YUV/UV while clearing converter. */
    assert(cmu_2d_reg(&s, 0x12d8) == 1);
    state(&s, 0x12d8, 0);
    assert(cmu_2d_reg(&s, 0x12d8) == 0);

    /* ROT_ANGLE has independent source, destination and mirror masks. */
    state(&s, 0x12bc, 0xfffffefc); /* SRC=4, SRC_MASK8=0. */
    assert(cmu_2d_reg(&s, 0x12bc) == 4);
    state(&s, 0x12bc, 0xfffffff8); /* SRC data0 masked: preserve4. */
    assert(cmu_2d_reg(&s, 0x12bc) == 4);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x12bc, 0xfffffef8); /* SRC0 unmasked. */
    assert(cmu_2d_reg(&s, 0x12bc) == 0);
    state(&s, 0x12bc, 0xffffefdf); /* All masks1, data changes irrelevant. */
    assert(cmu_2d_reg(&s, 0x12bc) == 0);

    /* PE transparency shares one mask per group, plus independent DFB key. */
    state(&s, 0x12d4, 0xffffeffe); /* SourceKEY2; transparency mask12clear. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0x332);
    state(&s, 0x12d4, 0xfffffccc); /* Mask12set: preserve whole group. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0x332);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x12d4, 0xffffeccc); /* Group0, mask12clear. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0);
    state(&s, 0x12d4, 0xefffffff); /* Enable all resource overrides. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0x03330000);
    state(&s, 0x12d4, 0xfcccffff); /* Groupdata0, mask28set: preserve. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0x03330000);
    state(&s, 0x12d4, 0xecccffff); /* Groupdata0, mask28clear. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0);
    state(&s, 0x12d4, 0x7fffffff); /* DFBdata1, mask31clear. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0x20000000);
    state(&s, 0x12d4, 0xdfffffff); /* DFBdata0 masked: preserve. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0x20000000);
    state(&s, 0x12d4, 0x5fffffff); /* DFBdata0 unmasked. */
    assert(cmu_2d_reg(&s, 0x12d4) == 0);

    /* Unscaled absolute source origin, with destination clipping offset. */
    memset(&m, 0, sizeof m);
    s = initial(true, 6);
    state(&s, 0x1260, 0x00020002);
    const uint8_t src[] = {0x04, 0x03, 0x02, 0x01, 0x88, 0x77, 0x66, 0x55};
    memcpy(m.data+0x148, src, sizeof src); /* source(2,2), from origin(1,1) */
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    assert(m.commits == 2);
    expect_pixel(&m, 0x448, src, 8);

    /* Genuine libGAL repeats the matching format in PE10 and PE20 fields. */
    state(&s, 0x120c, 0x06000006);
    m.commits = 0;
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    expect_pixel(&m, 0x448, src, 8);
    s.pe20 = false;
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    expect_pixel(&m, 0x448, src, 8);
    state(&s, 0x120c, 0x05000006);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    s.pe20 = true;
    state(&s, 0x120c, 0x06000005);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);

    /* Original libGAL selects ROP4 with equal foreground/background cc.
     * Its two identical truth tables still copy the literal source pixels.
     */
    state(&s, 0x120c, 0x06000006);
    state(&s, 0x125c, 0x0030cccc);
    m.commits = 0;
    memset(m.data+0x448, 0, 8);
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    expect_pixel(&m, 0x448, src, 8);
    assert(m.commits == 2);
    m.commits = 0;
    state(&s, 0x125c, 0x0030aacc); /* Foreground copy, background differs. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x125c, 0x0030aaaa); /* Equal unsupported source truth table. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    state(&s, 0x125c, 0x0010cccc); /* ROP2 has a different input table. */
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    assert(!m.commits);
    s = initial(false, 6);
    state(&s, 0x125c, 0x00300000);
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    expect_pixel(&m, 0x448, fill, 4);
    state(&s, 0x125c, 0x0030ff00);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);

    /* Relative source coordinates: source = destination + source origin. */
    memset(&m, 0, sizeof m);
    s = initial(true, 4);
    state(&s, 0x120c, 0x04000040);
    rect[0] = 0x00010001; rect[1] = 0x00020003;
    const uint8_t rgb565[] = {0x00, 0xf8, 0xe0, 0x07}; /* literal red, green */
    memcpy(m.data+0x144, rgb565, 4); /* source(2,2) */
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    expect_pixel(&m, 0x422, rgb565, 4);
    assert(m.commits == 2 && m.data[0x420] == 0 && m.data[0x426] == 0);

    /* A late fault, including in a later rectangle, commits nothing. */
    uint32_t batch[] = {0x00000000, 0x00010002, 0x00010000, 0x00020002};
    s = initial(false, 6);
    memset(&m, 0, sizeof m);
    memset(m.data, 0x5a, sizeof m.data);
    m.deny_write = 0x424;
    assert(draw(&s, &m, batch, 2) == CMU_2D_BAD_ACCESS);
    assert(m.commits == 0 && m.data[0x400] == 0x5a);
    s = initial(true, 6);
    memset(&m, 0, sizeof m);
    m.deny_read = 0x148;
    rect[0] = 0; rect[1] = 0x00020002;
    assert(draw(&s, &m, rect, 1) == CMU_2D_BAD_ACCESS);
    assert(m.commits == 0);

    /* Overlap is rejected independently of read/write callback success. */
    memset(&m, 0, sizeof m);
    state(&s, 0x1200, 0x400);
    state(&s, 0x1210, 0);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    assert(m.commits == 0 && m.reads == 0 && m.prepares == 0);

    /* Unsupported blending, tiling, ROP, swizzle, stream data, wrong size. */
    const uint32_t addresses[] = {0x127c, 0x1300, 0x126c, 0x12d4, 0x12d0};
    for (unsigned i = 0; i < sizeof addresses / sizeof addresses[0]; i++) {
        s = initial(true, 6); state(&s, addresses[i], 1);
        assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    }
    s = initial(true, 6); state(&s, 0x125c, 0x002000f0);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    s = initial(true, 6); state(&s, 0x1234, 0x00012006);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED);
    s = initial(true, 6);
    assert(cmu_2d_draw(&s, 0x20010100, rect, 2, readable, prepare, commit, &m) == CMU_2D_UNSUPPORTED);
    assert(cmu_2d_draw(&s, 0x20000100, rect, 1, readable, prepare, commit, &m) == CMU_2D_BAD_COMMAND);
    assert(cmu_2d_draw(&s, 0x20000000, rect, 2, readable, prepare, commit, &m) == CMU_2D_UNSUPPORTED);
    assert(!cmu_2d_state(&s, 0x1238, 0)); /* Unknown pattern state must stop FE. */
    s = initial(false, 4);
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED); /* No guessed conversion. */
    s = initial(false, 6); s.pe20 = false;
    assert(draw(&s, &m, rect, 1) == CMU_2D_UNSUPPORTED); /* Missing PE10 pattern/mask. */
    s = initial(false, 6); state(&s, 0x1228, 0xfffffffc);
    assert(draw(&s, &m, rect, 1) == CMU_2D_BAD_ACCESS);
    s = initial(false, 6); state(&s, 0x122c, 0x3ffe0);
    state(&s, 0x1264, 0x7fff7fff);
    uint32_t huge[] = {0, 0x01000101};
    assert(draw(&s, &m, huge, 1) == CMU_2D_LIMIT);
    assert(m.commits == 0);

    /* Empty clipping is successful and produces no accesses. */
    s = initial(false, 6); state(&s, 0x1264, 0);
    memset(&m, 0, sizeof m);
    assert(draw(&s, &m, rect, 1) == CMU_2D_OK);
    assert(!m.commits && !m.prepares && !m.reads);
    puts("gpu-2d: strict CLEAR/BLIT, clipping, transaction faults and rejects passed");
    return 0;
}
