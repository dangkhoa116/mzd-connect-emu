/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "../src/ipu-overlay.h"

/* Literal parameter words. NV12 and UYVY are the words the original driver wrote
 * for a 320x240 picture shown at 400x240 [pc], cut to 4x2 -> 7x3 and small bases. */
static const uint32_t nv12[16] = {
    0, (0x40 >> 3) << 14, 0, 3u << 29, 1u << 10, 0, 0, 0,
    0x100 >> 3, 0, 4u << 21, 7u << 6, 7, 0, 0, 0 };
static const uint32_t i420[16] = {
    0, (0x40 >> 3) << 14, (0x60 >> 3) << 4, 3u << 29, 1u << 10, 0, 0, 0,
    0x100 >> 3, 0, 2u << 21, 7u << 6, 3, 0, 0, 0 };
static const uint32_t uyvy[16] = {
    0, 0, 0, (3u << 11) | 7u << 29, 2u << 10, 0, 0, 0,
    0x400 >> 3, 0, 10u << 21, 31u << 6, 0, 0, 0, 0 };
static const uint32_t rgb565[16] = {
    0, 0, 0, (3u << 11) | 1u << 29, 0, 0, 0, 0,
    0x200 >> 3, 0, 7u << 21, 0xf2c00000 | 7u << 6, 0x82ca0, 0, 0, 0 };
static uint8_t memory[0x1000];
static uint32_t denied;

static bool load(void *opaque, uint32_t at, void *data, size_t size)
{
    (void)opaque;
    if (at + size > sizeof memory || (denied && at <= denied && at + size > denied)) {
        return false;
    }
    memcpy(data, memory + at, size);
    return true;
}

static bool store(void *opaque, uint32_t at, const void *data, size_t size)
{
    (void)opaque;
    if (at + size > sizeof memory) {
        return false;
    }
    memcpy(memory + at, data, size);
    return true;
}

static void refused(const uint32_t *words, unsigned index, uint32_t bits)
{
    uint32_t copy[16];
    CmuIpuImage image = { .width = 77 };
    memcpy(copy, words, sizeof copy);
    copy[index] |= bits;
    assert(cmu_ipu_image(copy, 0, &image) != CMU_IPU_OK && image.width == 77);
}

int main(void)
{
    CmuIpuImage in, out, fg;
    size_t size = (CMU_IPU_MAX_SIDE + 8) * 4;
    uint8_t *work = malloc(size);
    uint32_t dp[32] = { [CMU_DP_COM_CONF] = 0x305, [CMU_DP_GRAPH_WIND] = 0, [CMU_DP_FG_POS] = 1u << 16 | 1,
                        /* Full range BT.601, the words found in the guest */
                        [CMU_DP_CSC] = 0x80, 0x8000b3, 0x3a403d3, 0xe20080, 0x7e990000, 0x7e3a410e };
    uint32_t screen[5 * 3];
    static const uint8_t luma[8] = { 0, 80, 160, 240, 16, 96, 176, 255 };

    assert(work && cmu_ipu_image(nv12, 0, &in) == CMU_IPU_OK);
    assert(in.width == 4 && in.height == 2 && in.stride == 8 && in.base == 0x100 && in.u == 0x140);
    assert(cmu_ipu_image(uyvy, 0, &out) == CMU_IPU_OK);
    assert(out.width == 8 && out.height == 3 && out.stride == 32 && out.base == 0x400 && out.bytes_per_pixel == 2);
    memcpy(memory + 0x100, luma, 4), memcpy(memory + 0x108, luma + 4, 4);
    memcpy(memory + 0x140, "\x20\x30\x60\x70", 4);

    /* 4 -> 8 columns: 8192 * 3 / 7 = 3510; 2 -> 3 lines: 4096. */
    assert(cmu_ipu_convert(&in, &out, 4096u << 16 | 3510, work, size, load, store, NULL) == CMU_IPU_OK);
    assert(memory[0x401] == 0 && memory[0x400] == 0x20 && memory[0x402] == 0x30);
    assert(memory[0x403] == 34);                        /* 80 * 3510 / 8192 */
    assert(memory[0x40f] == 240 && memory[0x44f] == 255);
    assert(memory[0x42f] == 247 || memory[0x42f] == 248);       /* middle line */
    assert(memory[0x410] == 0);                         /* nothing right of the line */

    /* The planar layout with the same content gives the same picture. */
    {
        uint8_t first[0x60];
        memcpy(first, memory + 0x400, sizeof first);
        memset(memory + 0x400, 0, sizeof first);
        memcpy(memory + 0x140, "\x20\x60", 2), memcpy(memory + 0x160, "\x30\x70", 2);
        assert(cmu_ipu_image(i420, 0, &in) == CMU_IPU_OK && in.v == 0x160);
        assert(cmu_ipu_convert(&in, &out, 4096u << 16 | 3510, work, size, load, store, NULL) == CMU_IPU_OK);
        assert(!memcmp(first, memory + 0x400, sizeof first));
    }
    /* A source that cannot be read leaves the destination alone. */
    memset(memory + 0x400, 0x55, 0x60);
    denied = 0x108;
    assert(cmu_ipu_convert(&in, &out, 4096u << 16 | 3510, work, size, load, store, NULL) == CMU_IPU_READ_FAULT);
    denied = 0;
    for (unsigned i = 0; i < 0x60; i++) {
        assert(memory[0x400 + i] == 0x55);
    }
    /* RGB to YUV, zero ratios and a small work area are refused. */
    assert(cmu_ipu_image(rgb565, 0, &fg) == CMU_IPU_OK && fg.width == 2 && fg.height == 1 && fg.stride == 8);
    assert(cmu_ipu_convert(&fg, &out, 8192u << 16 | 8192, work, size, load, store, NULL) == CMU_IPU_UNSUPPORTED);
    assert(cmu_ipu_convert(&in, &out, 0, work, size, load, store, NULL) == CMU_IPU_BAD_ARGUMENT);
    assert(cmu_ipu_convert(&in, &out, 4096u << 16 | 3510, work, 64, load, store, NULL) == CMU_IPU_BAD_ARGUMENT);
    refused(uyvy, 0, 1), refused(uyvy, 3, 1u << 17), refused(uyvy, 3, 1u << 23), refused(nv12, 1, 1);
    refused(nv12, 9, 1u << 26), refused(uyvy, 11, 1u << 5);

    /* Overlay: red, then white, at (1, 1) on a blue 5x3 screen. */
    out.width = 2, out.height = 1;
    memcpy(memory + 0x400, "\x55\x4c\xff\x4c", 4);
    for (unsigned i = 0; i < 15; i++) {
        screen[i] = 0xff0000ff;
    }
    assert(cmu_dp_combine(screen, 5, 3, NULL, &out, dp, load, NULL) == CMU_IPU_OK);
    assert(screen[5] == 0xff0000ff && screen[8] == 0xff0000ff && screen[1] == 0xff0000ff);
    assert(screen[6] == screen[7] && (screen[6] >> 16 & 255) >= 253 && (screen[6] & 0xffff) <= 0x0101);
    /* Opaque user interface: nothing changes, except where it shows the key. */
    dp[CMU_DP_GRAPH_WIND] = 0xff0000ff;
    screen[6] = screen[7] = 0xff00ff00;
    assert(cmu_dp_combine(screen, 5, 3, NULL, &out, dp, load, NULL) == CMU_IPU_OK && screen[6] == 0xff00ff00);
    dp[CMU_DP_COM_CONF] |= CMU_DP_COLOR_KEY;
    screen[7] = 0xff0000ff;
    assert(cmu_dp_combine(screen, 5, 3, NULL, &out, dp, load, NULL) == CMU_IPU_OK);
    assert(screen[6] == 0xff00ff00 && (screen[7] >> 16 & 255) >= 253);
    /* RGB foreground without conversion, cut at the right edge; half alpha. */
    memcpy(memory + 0x200, "\x00\xf8\xe0\x07", 4);
    dp[CMU_DP_COM_CONF] = 0x007, dp[CMU_DP_GRAPH_WIND] = 0x80000000, dp[CMU_DP_FG_POS] = 4u << 16;
    screen[4] = 0xff000000, screen[5] = 0xff123456;
    assert(cmu_dp_combine(screen, 5, 3, NULL, &fg, dp, load, NULL) == CMU_IPU_OK);
    assert(screen[4] == 0xff800000 + 0x10000 * ((screen[4] >> 16 & 255) - 0x80) && screen[5] == 0xff123456);
    assert((screen[4] >> 16 & 255) >= 0x7f && (screen[4] >> 16 & 255) <= 0x81);
    /* Local alpha: the background picture's own fourth byte opens the hole. */
    {
        uint8_t argb[15 * 4];
        memset(argb, 0xff, sizeof argb);
        argb[6 * 4 + 3] = 0, argb[7 * 4 + 3] = 0x80;
        dp[CMU_DP_COM_CONF] = 0x301, dp[CMU_DP_FG_POS] = 1u << 16 | 1;
        out.width = 4;
        memcpy(memory + 0x404, memory + 0x400, 4);
        screen[6] = screen[7] = screen[8] = 0xff000000;
        assert(cmu_dp_combine(screen, 5, 3, argb, &out, dp, load, NULL) == CMU_IPU_OK);
        assert((screen[6] >> 16 & 255) >= 253 && screen[8] == 0xff000000);
        assert((screen[7] >> 16 & 255) >= 0x7d && (screen[7] >> 16 & 255) <= 0x80);
        dp[CMU_DP_FG_POS] = 4u << 16;
    }
    /* Local alpha without a source, gamma and a wrong conversion mode are refused; off is a no-op. */
    for (unsigned i = 0; i < 3; i++) {
        static const uint32_t bad[3] = { 0x003, 0x1007, 0x207 };
        dp[CMU_DP_COM_CONF] = bad[i];
        assert(cmu_dp_combine(screen, 5, 3, NULL, &fg, dp, load, NULL) == CMU_IPU_UNSUPPORTED);
    }
    dp[CMU_DP_COM_CONF] = 0x204;
    assert(cmu_dp_combine(screen, 5, 3, NULL, &fg, dp, load, NULL) == CMU_IPU_OK);
    free(work);
    puts("ipu-overlay: layouts, scaling, key, alpha and refusals passed");
    return 0;
}
