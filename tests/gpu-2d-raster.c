/* SPDX-License-Identifier: MIT
 * Host checks of the PE2.0 2D subset: clear, copy, conversion, clipping,
 * stretch, blending, tiled sources, filter blit, masked state and refusals.
 */
#include "../src/gpu-fe.h"
#include "../src/gpu-3d.h"
#include "../src/gpu-2d-raster.h"
#include <assert.h>
#include <stdio.h>

enum { BASE = 0x100000, SIZE = 0x200000, SRC = BASE, DST = BASE + 0x20000, CODE = BASE + 0x60000,
       BIG = BASE + 0x80000, BIG_SRC = BASE + 0x100000 };
static uint8_t ram[SIZE];
static Cmu3d gpu;
static CmuFe fe;
static unsigned events;

static uint8_t *page(void *opaque, uint32_t address, bool write)
{
    (void)opaque; (void)write;
    return address >= BASE && address < BASE + SIZE ? ram + address - BASE : NULL;
}
static void dirty(void *opaque, uint8_t *at) { (void)opaque; (void)at; }
static bool device(void *opaque, uint32_t reg, uint32_t value)
{ (void)opaque; (void)value; events += reg == 0x3804; return true; }
static bool fetch(void *opaque, uint32_t address, uint32_t *word)
{
    (void)opaque;
    if (address < BASE || address > BASE + SIZE - 4) return false;
    *word = cmu_3d_get(ram + address - BASE, 4);
    return true;
}
static void set(uint32_t reg, uint32_t value) { assert(cmu_2r_state(&gpu, reg, value)); }
static uint32_t at(unsigned x, unsigned y, unsigned bytes)
{ return cmu_3d_get(ram + DST - BASE + y * 256 + x * bytes, bytes); }
static void src(unsigned x, unsigned y, uint32_t value)
{ cmu_3d_put(ram + SRC - BASE + y * 256 + x * 4, 4, value); }

static void reset(uint32_t from, uint32_t to)
{
    memset(ram, 0, sizeof ram);
    cmu_2r_init(&gpu, page, dirty, device, NULL);
    set(0x3800, 1);
    set(0x1200, SRC); set(0x1204, 256); set(0x120c, from);
    set(0x1228, DST); set(0x122c, 256); set(0x1234, to);
    set(0x125c, 0x20cccc); set(0x1264, 64u << 16 | 64);
}
/* Runs one DRAW_2D packet and reports whether the front end accepted it. */
static bool draw(unsigned x0, unsigned y0, unsigned x1, unsigned y1)
{
    uint32_t code[4] = { 4u << 27 | 1 << 8, 0, y0 << 16 | x0, y1 << 16 | x1 };
    for (unsigned i = 0; i < 4; i++) cmu_3d_put(ram + CODE - BASE + i * 4, 4, code[i]);
    assert(cmu_fe_start(&fe, CODE, 2));
    return cmu_2r_step(&gpu, &fe, fetch, NULL) == CMU_FE_RUN && fe.pc == CODE + 16;
}
static bool refused(const char *why)
{
    bool good = !draw(0, 0, 4, 4) && fe.result == CMU_FE_UNSUPPORTED && !strcmp(gpu.why, why);
    if (!good) fprintf(stderr, "expected '%s', got '%s'\n", why, gpu.why ? gpu.why : "none");
    return good;
}

static void check_clear(void)
{
    reset(6u << 24, 6);
    set(0x12c0, 0x80402010); set(0x1260, 1u << 16 | 1);
    assert(draw(0, 0, 4, 4) && gpu.pixels == 9);
    assert(!at(0, 0, 4) && !at(3, 0, 4) && at(1, 1, 4) == 0x80402010 && !at(4, 3, 4));
    reset(6u << 24, 4);                         /* The same for RGB565. */
    set(0x12c0, 0xffff0000);
    assert(draw(0, 0, 4, 4) && at(3, 3, 2) == 0xf800 && !at(4, 3, 2));
}
static void check_copy(void)
{
    reset(6u << 24, 2 << 12 | 6);
    for (unsigned i = 0; i < 64; i++) src(i % 8, i / 8, 0x01010101 * i);
    set(0x1210, 2u << 16 | 1);
    assert(draw(4, 5, 6, 7) && at(4, 5, 4) == 0x01010101 * 17 && at(5, 6, 4) == 0x01010101 * 26 && !at(6, 6, 4));
    /* ABGR source to RGB565, then X8R8G8B8 to ARGB sets alpha. */
    reset(6u << 24 | 2 << 20, 2 << 12 | 4);
    src(0, 0, 0xff0000ff);
    assert(draw(0, 0, 1, 1) && at(0, 0, 2) == 0xf800);
    reset(5u << 24, 2 << 12 | 6);
    src(0, 0, 0x00123456);
    assert(draw(0, 0, 1, 1) && at(0, 0, 4) == 0xff123456);
    /* 2x stretch. */
    reset(6u << 24, 4 << 12 | 6);
    src(0, 0, 1); src(1, 0, 2); src(0, 1, 3); src(1, 1, 4);
    set(0x1220, 0x8000); set(0x1224, 0x8000);
    assert(draw(0, 0, 4, 4) && at(1, 1, 4) == 1 && at(2, 1, 4) == 2 && at(1, 2, 4) == 3 && at(3, 3, 4) == 4);
    /* A 4x4-tiled source: pixel 4 starts the second tile. */
    reset(6u << 24 | 1 << 7, 2 << 12 | 6);
    cmu_3d_put(ram + 64, 4, 0xabcdef01);
    assert(draw(0, 0, 8, 4) && at(4, 0, 4) == 0xabcdef01 && !at(0, 0, 4));
}
static void check_blend(void)
{
    /* The compositor's mode: premultiplied source over, global alpha 255. */
    reset(6u << 24, 2 << 12 | 6);
    set(0x127c, 0xff0001); set(0x1280, 0x31000200); set(0x12d0, 0x100); set(0x12c8, ~0u);
    src(0, 0, 0x80800000); src(1, 0, 0xff102030);
    for (unsigned i = 0; i < 3; i++) cmu_3d_put(ram + DST - BASE + i * 4, 4, 0xff0000ff);
    assert(draw(0, 0, 3, 1));
    assert(at(0, 0, 4) == 0xff80007f && at(1, 0, 4) == 0xff102030 && at(2, 0, 4) == 0xff0000ff);
    /* Global alpha 128 halves an opaque source. */
    set(0x12c8, 0x80ffffff);
    cmu_3d_put(ram + DST - BASE + 4, 4, 0xff0000ff);
    assert(draw(1, 0, 2, 1) == true);
    set(0x1210, 1);
    assert(draw(4, 0, 5, 1) && at(4, 0, 4) == 0x80081018);
}
/* Compare page and tile runs to the ordinary fetch/blend/write loop. */
static void check_over_rows(void)
{
    static const unsigned opacity[] = {0, 1, 127, 128, 254, 255};
    static uint8_t expected[0x6000];
    for (unsigned layout = 0; layout < 16; layout++) {
        reset((5 + (layout & 1)) << 24 | (layout & 4) << 5,
              2 << 12 | (5 + (layout >> 1 & 1)) | (layout & 8) << 5);
        set(0x1200, SRC + 4084); set(0x1228, DST + 4076);
        set(0x127c, 1); set(0x1280, 0x31000200); set(0x12d0, 0x100);
        Cmu2rRect r = { .x0 = 1, .x1 = 59, .y0 = 0, .y1 = 35, .sx = 2,
                         .factor = {65536, 65536}, .rop = {0xcc, 0xcc}, .needs = true };
        assert(cmu_2r_surface(&gpu, false, &r.s) && cmu_2r_surface(&gpu, true, &r.t));
        for (unsigned j = 0; j < sizeof opacity / sizeof *opacity; j++) {
            set(0x12c8, opacity[j] << 24);
            for (unsigned pass = 0; pass < 2; pass++) {
                for (unsigned i = 0; i < sizeof expected; i += 4) {
                    cmu_3d_put(ram + i, 4, i % 20 ? i * 2654435761u : 0);
                    cmu_3d_put(ram + DST - BASE + i, 4, 0xff113047u ^ (i * 1031));
                }
                gpu.pixels = 0;
                /* Key lookup with identical tables forces the generic path. */
                r.key = !pass;
                assert(cmu_2r_draw(&gpu, &r) && gpu.pixels == 58 * 35);
                if (!pass) memcpy(expected, ram + DST - BASE, sizeof expected);
                else assert(!memcmp(expected, ram + DST - BASE, sizeof expected));
            }
        }
    }
}

static void check_filter(void)
{
    /* Every phase takes the centre tap: a copy with half-pixel origin. */
    reset(6u << 24, 2 << 12 | 6);
    for (unsigned i = 0; i < 17 * 9; i++) {
        uint32_t reg = 0x1800 + i / 2 * 4, word = i % 9 == 4 ? 0x4000 : 0;
        set(reg, i % 2 ? cmu_3d_reg(&gpu, reg) | word << 16 : word);
    }
    for (unsigned i = 0; i < 16; i++) src(i % 4, i / 4, 0x11111111 * i);
    set(0x1220, 0x10000); set(0x1224, 0x10000);
    set(0x1298, 0); set(0x129c, 4u << 16 | 4);
    set(0x12a0, 0x8000); set(0x12a4, 0x8000);
    set(0x12a8, 0); set(0x12ac, 4u << 16 | 4);
    set(0x1294, 8);                             /* Masked start: no kick. */
    assert(!gpu.draws);
    set(0x1294, 0);
    assert(gpu.draws == 1 && at(3, 3, 4) == 0xffffffff && at(1, 2, 4) == 0x99999999 && !at(4, 0, 4));
    /* NV12 to YUY2 keeps Y, U and V. */
    set(0x120c, 17u << 24); set(0x1234, 2 << 12 | 7);
    set(0x1284, SRC + 0x1000); set(0x1288, 256); ram[0x1000] = 0x55; ram[0x1001] = 0x77; ram[0] = 0x10; ram[1] = 0x20;
    set(0x1294, 0);
    assert(gpu.draws == 2 && at(0, 0, 4) == 0x77205510);
    set(0x120c, 6u << 24); assert(!cmu_2r_state(&gpu, 0x1294, 0) && !strcmp(gpu.why, "2D target format"));
    gpu.why = NULL; src(0, 0, 0); set(0x1234, 2 << 12 | 6);
    set(0x1294, 1);
    assert(gpu.draws == 3 && at(2, 1, 4) == 0x66666666);
    assert(!cmu_2r_state(&gpu, 0x1294, 2) && !strcmp(gpu.why, "2D one-pass filter"));
}
static void check_turns(void)
{
    /* Source 8x4 with the position as colour; the rectangle is in turned space. */
    for (unsigned turn = 0; turn < 4; turn++) {
        unsigned x = turn & 1 ? 3 : 7, y = turn & 1 ? 7 : 3;
        reset(6u << 24, 2 << 12 | 6);
        for (unsigned i = 0; i < 32; i++) src(i % 8, i / 8, i / 8 << 8 | i % 8);
        set(0x1208, 8); set(0x12b8, 4); set(0x12bc, turn ? turn + 3 : 0);
        assert(draw(0, 0, x + 1, y + 1));
        assert(at(0, 0, 4) == (turn == 1 ? 0x300u : turn == 2 ? 0x307u : turn == 3 ? 0x007u : 0u));
        assert(at(x, y, 4) == (turn == 1 ? 0x007u : turn == 2 ? 0u : turn == 3 ? 0x300u : 0x307u));
        if (turn & 1) assert(!draw(0, 0, 8, 4) && !strcmp(gpu.why, "2D turned position"));
    }
    reset(6u << 24, 2 << 12 | 6); src(0, 0, 5); set(0x1230, 32); set(0x12b4, 16); set(0x12bc, 4 << 3);
    assert(draw(0, 0, 1, 1) && at(0, 15, 4) == 5);          /* target turned by 90 */
    for (unsigned i = 1; i < 4; i++) {
        reset(6u << 24, 2 << 12 | 6); src(0, 0, 5); set(0x12bc, i << 16);
        assert(draw(8, 8, 12, 12) && at(i & 1 ? 11 : 8, i & 2 ? 11 : 8, 4) == 5);
    }
}
static void check_operations(void)
{
    /* Brush, source and destination bits give every index of a table once. */
    static const uint8_t tables[] = { 0x00, 0x5a, 0x66, 0x88, 0xb8, 0xca, 0xf0, 0xff };
    for (unsigned n = 0; n < sizeof tables; n++) {
        reset(6u << 24, 2 << 12 | 6);
        src(0, 0, 0xcccccccc); cmu_3d_put(ram + DST - BASE, 4, 0xaaaaaaaa);
        set(0x125c, 3u << 20 | tables[n]); set(0x123c, 0xc0); set(0x1254, 0xf0f0f0f0); set(0x1248, ~0u); set(0x124c, ~0u);
        assert(draw(0, 0, 1, 1) && at(0, 0, 4) == tables[n] * 0x01010101u);
    }
    reset(6u << 24, 2 << 12 | 6); set(0x125c, 0x30f0f0); assert(refused("2D brush"));
    /* A key range picks the second table for texels inside it. */
    reset(6u << 24, 2 << 12 | 6); src(0, 0, 0xff102030); src(1, 0, 0xff102130);
    set(0x1218, 0xff102030); set(0x12dc, 0xff102030); set(0x12d4, 0x10002); set(0x125c, 0x30aacc);
    assert(draw(0, 0, 2, 1) && !at(0, 0, 4) && at(1, 0, 4) == 0xff102130);
    set(0x125c, 0x20cccc); assert(refused("2D raster operation"));
    reset(4u << 24, 2 << 12 | 6); set(0x12d4, 0x10002); set(0x125c, 0x30aacc); assert(refused("2D colour key format"));
}
static void check_yuv(void)
{
    /* White, black, and one saturated colour in every layout. */
    static const uint32_t formats[4] = { 7, 8, 15, 17 };
    for (unsigned n = 0; n < 4; n++) {
        uint8_t *y = ram, *c = ram + 0x1000;
        reset(formats[n] << 24, 2 << 12 | 6);
        set(0x1284, SRC + 0x1000); set(0x1288, 256); set(0x128c, SRC + 0x2000); set(0x1290, 256);
        if (n < 2) { y[n] = 235; y[2 + n] = 16; y[1 - n] = 128; y[3 - n] = 128; y[4 + n] = 81; y[5 - n] = 90; y[7 - n] = 240; }
        else {
            y[0] = 235; y[1] = 16; y[2] = 81;
            c[0] = 128; c[n == 2 ? 0x1000 : 1] = 128; c[n == 2 ? 1 : 2] = 90; c[n == 2 ? 0x1001 : 3] = 240;
        }
        assert(draw(0, 0, 3, 1) && at(0, 0, 4) == 0xffffffff && at(1, 0, 4) == 0xff000000);
        assert((at(2, 0, 4) >> 16 & 255) > 250 && (at(2, 0, 4) & 0xffff) < 0x300);
        set(0x12d8, 0x10);                                  /* U and V exchanged: blue */
        assert(draw(0, 0, 3, 1) && (at(2, 0, 4) & 255) > 250);
        set(0x12d8, 1); assert(refused("2D YUV source"));
    }
}
static void check_refusals(void)
{
    uint32_t code[2] = { 1u << 27 | 1 << 16 | 0xe01, 0x45 };
    reset(6u << 24, 2 << 12 | 6);
    set(0x1300, 0); set(0x126c, 1);
    assert(refused("2D mirror"));
    reset(6u << 24, 2 << 12 | 6); set(0x125c, 0x105a5a); assert(refused("2D raster operation"));
    reset(6u << 24, 1 << 12 | 6); assert(refused("2D draw command"));
    reset(9u << 24, 2 << 12 | 6); assert(refused("2D source format"));
    reset(6u << 24, 2 << 12 | 9); assert(refused("2D target format"));
    reset(6u << 24, 2 << 12 | 6); set(0x1200, DST); assert(refused("2D overlapping copy"));
    reset(6u << 24, 2 << 12 | 6); set(0x12d4, 0x80000001 & 1); assert(refused("2D transparency"));
    reset(6u << 24, 2 << 12 | 6); set(0x1228, 0x40); assert(refused("GPU address is not RAM"));
    reset(6u << 24, 2 << 12 | 6);
    assert(!cmu_2r_state(&gpu, 0x1400, 0) && !strcmp(gpu.why, "unknown 2D core state"));
    /* An event goes to the device only when the front end reaches it. */
    for (unsigned i = 0; i < 2; i++) cmu_3d_put(ram + CODE - BASE + i * 4, 4, code[i]);
    assert(cmu_fe_start(&fe, CODE, 1) && cmu_2r_step(&gpu, &fe, fetch, NULL) == CMU_FE_RUN && events == 1);
}

/* Large random rectangles give the same memory with and without threads. */
static bool scene(unsigned seed, Cmu3dPool *pool)
{
    static const uint32_t blends[4] = { 0x10000000, 0x31000000, 0x32000100, 0x39001000 };
    static const uint8_t formats[4] = { 6, 5, 4, 1 };
    uint32_t n = seed * 7919 + 1;
    bool good = true;
    reset((uint32_t)formats[seed / 4 % 4] << 24, 2 << 12 | formats[seed % 4]);
    gpu.pool = pool;
    gpu.serial = (seed + 1) << 16;              /* the reset began again at 0 */
    for (uint32_t i = 0; i < 0x100000; i += 4) {
        n = n * 1664525u + 1013904223u;
        cmu_3d_put(ram + BIG - BASE + i, 4, n ^ n >> 13);
    }
    set(0x1200, BIG_SRC); set(0x1204, 1280); set(0x1228, BIG); set(0x122c, 1280);
    set(0x1264, 250u << 16 | 319); set(0x1210, 3u << 16 | 5);
    if (seed & 1) { set(0x127c, 1); set(0x1280, blends[seed / 2 % 4]); set(0x12c8, 0x80402010); }
    if (seed % 5 == 2) { set(0x1234, 4 << 12 | formats[seed % 4]); set(0x1220, 0xc000); set(0x1224, 0xb000); }
    if (seed % 5 == 3) { set(0x12c0, 0x80402010); set(0x1234, formats[seed % 4]); }
    if (seed == 20) set(0x1228, BASE + SIZE - 1280 * 100);      /* the end is not RAM */
    for (unsigned i = 0; i < 3 && good; i++) good = draw(1 + i * 7, 2 + i * 3, 260 + i * 20, 180 + i * 30);
    return good;
}
static void check_threads(void)
{
    static uint8_t want[SIZE];
    Cmu3dPool *pool;
    reset(6u << 24, 6);
    assert(cmu_3d_threads(&gpu, 4) && gpu.pool);
    pool = gpu.pool;
    for (unsigned seed = 0; seed < 40; seed++) {
        bool good = scene(seed, NULL);
        uint64_t pixels = gpu.pixels, jobs = pool->job;
        const char *why = gpu.why;
        uint32_t value = gpu.why_value;
        assert(good == (seed != 20));
        memcpy(want, ram, SIZE);
        assert(scene(seed, pool) == good && pool->job > jobs);
        assert(good ? gpu.pixels == pixels && !memcmp(want, ram, SIZE) : !strcmp(gpu.why, why) && gpu.why_value == value);
    }
}

static void check_channels(void)
{
    for (unsigned f = 5; f <= 6; f++) {
        Cmu2rSurface s = { .format = f };
        for (unsigned i = 0; i < 256; i++) {
            float rgba[4];
            uint32_t value = 0x01010101u * i ^ 0x7f1234ab;
            cmu_2r_unpack(&s, 0, value, rgba);
            for (unsigned k = 0; k < 4; k++) {
                unsigned byte = (k == 3 && f == 5) ? 255 : (value >> (8 * k)) & 255;
                assert(rgba[k] == (float)byte / 255);
            }
            assert(cmu_2r_pack(&s, rgba) == (value & (f == 5 ? 0xffffffu : ~0u)));
        }
        float edge[4] = {NAN, -1, 0.5f, 2};
        assert(cmu_2r_pack(&s, edge) == (f == 5 ? 0x800000u : 0xff800000u));
    }
}

int main(void)
{
    check_channels();
    check_clear();
    check_copy();
    check_blend();
    check_over_rows();
    check_filter();
    check_turns();
    check_operations();
    check_yuv();
    check_refusals();
    check_threads();
    puts("GPU 2D raster checks passed");
    return 0;
}
