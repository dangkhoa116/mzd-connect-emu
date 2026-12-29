/* SPDX-License-Identifier: MIT
 * Host checks of the bounded GC2000 subset: tiling, tile status, resolve,
 * masked state, shader interpreter, raster coverage and refusal paths.
 */
#include "../src/gpu-fe.h"
#include "../src/gpu-3d.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

enum { BASE = 0x100000, SIZE = 0x400000, COLOR0 = BASE, COLOR1 = BASE + 0x10000,
       LINEAR = BASE + 0x40000, STATUS = BASE + 0x80000, VERTEX = BASE + 0x90000,
       CODE = BASE + 0xa0000, BIG = BASE + 0x100000 };
static uint8_t ram[SIZE], seen[SIZE];
static Cmu3d gpu;
static unsigned dirtied, events;
static pthread_t first;

static uint8_t *page(void *opaque, uint32_t address, bool write)
{
    (void)opaque; (void)write;
    assert(pthread_equal(pthread_self(), first));       /* never from a drawing thread */
    return address >= BASE && address < BASE + SIZE ? ram + address - BASE : NULL;
}
static void dirty(void *opaque, uint8_t *at) { (void)opaque; (void)at; dirtied++; }
static bool device(void *opaque, uint32_t reg, uint32_t value)
{ (void)opaque; (void)value; events += reg == 0x3804; return true; }
static bool fetch(void *opaque, uint32_t address, uint32_t *word)
{
    (void)opaque;
    if (address < BASE || address > BASE + SIZE - 4) return false;
    *word = cmu_3d_get(ram + address - BASE, 4);
    return true;
}
static uint32_t bits(float value) { uint32_t word; memcpy(&word, &value, 4); return word; }
static void set(uint32_t reg, uint32_t value) { assert(cmu_3d_state(&gpu, reg, value, false)); }
static void reset(void)
{
    memset(ram, 0, sizeof ram);
    cmu_3d_init(&gpu, page, dirty, device, NULL);
}

static void check_tiling(void)
{
    /* Every pixel of 128x128 has its own place inside the two halves. */
    for (unsigned mode = 0; mode < 4; mode++) {
        Cmu3dSurface s = { { COLOR0, mode & 1 ? COLOR1 : COLOR0 }, 128 * 16, 4, true, mode >> 1, mode & 1 };
        memset(seen, 0, sizeof seen);
        for (unsigned y = 0; y < 128; y++) for (unsigned x = 0; x < 128; x++) {
            uint32_t at = cmu_3d_address(&s, x, y) - BASE;
            assert(at < (mode & 1 ? 0x18000u : 0x10000u) && !(at & 3) && !seen[at]);
            seen[at] = 1;
        }
    }
}
static void check_state(void)
{
    reset();
    set(0x1428, 0x00000541 | 1u << 1);          /* Enable bit masked. */
    assert(cmu_3d_reg(&gpu, 0x1428) == 0x540);
    set(0x1428, 0xffffffff);                    /* All fields masked. */
    assert((cmu_3d_reg(&gpu, 0x1428) & 0x7ff1) == 0x540);
    assert(cmu_3d_state(&gpu, 0x5000, 0xffff8000u, true) && cmu_3d_real(&gpu, 0x5000) == -0.5f);
    set(0x3804, 0x45);
    assert(events == 1);
    assert(!cmu_3d_state(&gpu, 0x1300, 0, false) && !strcmp(gpu.why, "unknown state"));
}
static void resolve_setup(uint32_t config, uint32_t from, uint32_t to)
{
    set(0x1604, config); set(0x160c, from); set(0x1614, to);
    set(0x1620, 32u << 16 | 64);
}
static void check_resolve(void)
{
    uint32_t count = 0;
    reset();
    /* Linear 64x64 picture -> split supertiled -> linear again. */
    for (unsigned i = 0; i < 4096; i++) cmu_3d_put(ram + LINEAR - BASE + i * 4, 4, 0x01020304 * i);
    resolve_setup(0x4606, 256, 0xc0000000u | 256 * 4);
    set(0x16c0, LINEAR); set(0x16c4, LINEAR + 32 * 256);
    set(0x16e0, COLOR0); set(0x16e4, COLOR1); set(0x1704, 32u << 16);
    set(0x1600, 0xbadabeeb);
    resolve_setup(0x0686, 0xc0000000u | 256 * 4, 256);
    set(0x16c0, COLOR0); set(0x16c4, COLOR1);
    set(0x16e0, LINEAR + 0x8000); set(0x16e4, LINEAR + 0x8000 + 32 * 256);
    set(0x1600, 0xbadabeeb);
    assert(!memcmp(ram + LINEAR - BASE, ram + LINEAR - BASE + 0x8000, 0x4000));
    /* Flip: both windows mirror together, and a stale second address of an
     * unsplit target is not used. */
    set(0x16e4, 0x1000); set(0x1604, 0x40000686); set(0x1600, 0xbadabeeb);
    for (unsigned y = 0; y < 64; y++)
        assert(!memcmp(ram + LINEAR - BASE + y * 256, ram + LINEAR - BASE + 0x8000 + (63 - y) * 256, 256));
    set(0x1604, 0x686);
    /* Red/blue swap. */
    cmu_3d_put(ram + COLOR0 - BASE, 4, 0x11223344);
    set(0x1604, 0x20000686); set(0x1600, 0xbadabeeb);
    assert(cmu_3d_get(ram + LINEAR - BASE + 0x8000, 4) == 0x11443322);
    /* Byte-masked fill: only the lowest byte changes. */
    set(0x1640, 0x55555555); set(0x163c, 0x10001); set(0x1600, 0xbadabeeb);
    assert(cmu_3d_get(ram + LINEAR - BASE + 0x8000, 4) == 0x11443355);
    /* A fill has no source: its stale tiled stride does not matter. */
    set(0x1604, 0x20000606); set(0x160c, 0xc0000400u); set(0x1640, 0x66666666); set(0x1600, 0xbadabeeb);
    assert(cmu_3d_get(ram + LINEAR - BASE + 0x8000, 4) == 0x11443366);
    set(0x160c, 0xc0000000u | 256 * 4);
    set(0x163c, 0);
    /* Cleared tiles read as the clear value; ordinary ones keep their data. */
    set(0x1604, 0x686); set(0x1654, 2); set(0x1658, STATUS); set(0x165c, COLOR0); set(0x1660, 0xff336699);
    ram[STATUS - BASE] = 1; set(0x1600, 0xbadabeeb);
    for (unsigned i = 0; i < 4096; i++) count += cmu_3d_get(ram + LINEAR - BASE + 0x8000 + i * 4, 4) == 0xff336699;
    assert(count == 16 && !ram[STATUS - BASE]);
    ram[STATUS - BASE] = 2;
    assert(!cmu_3d_state(&gpu, 0x1600, 0xbadabeeb, false) && !strcmp(gpu.why, "compressed tile"));
    reset(); resolve_setup(0x606, 256, 256); set(0x16c0, 0x1000);
    assert(!cmu_3d_state(&gpu, 0x1600, 0xbadabeeb, false) && !strcmp(gpu.why, "GPU address is not RAM"));
    /* A copy from the same mixed layout is still refused. */
    reset(); resolve_setup(0x606, 0xc0000400u, 256); set(0x16c0, LINEAR);
    assert(!cmu_3d_state(&gpu, 0x1600, 0xbadabeeb, false) &&
           !strcmp(gpu.why, "resolve tiling of a linear surface"));
}

/* op dst.comps, with sources given as {use, register, swizzle, group}. */
typedef struct Src { unsigned use, reg, swizzle, group; } Src;
static void code(unsigned at, unsigned op, unsigned condition, int dst, unsigned comps, Src a, Src b, Src c)
{
    uint32_t w[4];
    w[0] = (op & 63) | condition << 6 | (dst >= 0 ? 1u << 12 | (unsigned)dst << 16 | comps << 23 : 0);
    w[1] = a.use << 11 | a.reg << 12 | a.swizzle << 22;
    w[2] = a.group << 3 | b.use << 6 | b.reg << 7 | (op >> 6) << 16 | b.swizzle << 17;
    w[3] = b.group | c.use << 3 | c.reg << 4 | c.swizzle << 14 | c.group << 28;
    for (unsigned i = 0; i < 4; i++) set(0xc000 + at * 16 + i * 4, w[i]);
}
#define NONE (Src){0, 0, 0, 0}
#define T(n) (Src){1, n, 0xe4, 0}
#define U(n) (Src){1, n, 0xe4, 2}
static void uniform(unsigned n, float x, float y, float z, float w)
{
    set(0x7000 + n * 16, bits(x)); set(0x7004 + n * 16, bits(y));
    set(0x7008 + n * 16, bits(z)); set(0x700c + n * 16, bits(w));
}
static void expect(unsigned op, unsigned condition, float x, float y, float z, float w)
{
    Cmu3dShader sh = { 0, 0, 1, 4, 0x7000, true };
    Cmu3dLane lane[4];
    const float want[4] = { x, y, z, w };
    memset(lane, 0, sizeof lane);
    code(0, op, condition, 1, 15, U(0), U(1), op == 15 ? U(0) : U(2));
    if (!cmu_3d_run(&gpu, &sh, lane, 4)) { printf("op %u: %s\n", op, gpu.why); abort(); }
    for (unsigned i = 0; i < 4; i++) if (fabsf(lane[3].t[1][i] - want[i]) > 1e-5f) {
        printf("op %u lane %u: %f, expected %f\n", op, i, (double)lane[3].t[1][i], (double)want[i]); abort();
    }
}
static void check_shader(void)
{
    Cmu3dShader sh = { 0, 0, 4, 4, 0x7000, true };
    Cmu3dLane lane[4];
    reset();
    uniform(0, 1, -2, 3, 0.5f); uniform(1, 4, 5, -6, 2); uniform(2, 0.25f, 1.5f, -0.75f, 8);
    expect(1, 0, 1.25f, -0.5f, 2.25f, 8.5f);
    expect(2, 0, 4.25f, -8.5f, -18.75f, 9);
    expect(3, 0, 4, -10, -18, 1);
    expect(5, 0, -24, -24, -24, -24);
    expect(6, 0, -23, -23, -23, -23);
    expect(9, 0, 0.25f, 1.5f, -0.75f, 8);
    expect(12, 0, 4, 4, 4, 4);
    expect(13, 0, 2, 2, 2, 2);
    expect(15, 2, 4, 5, 3, 2);                  /* max(a, b) */
    expect(16, 1, 0, 0, 1, 0);
    expect(17, 0, 1.189207f, 1.189207f, 1.189207f, 1.189207f);
    expect(18, 0, -2, -2, -2, -2);
    expect(19, 0, 0.25f, 0.5f, 0.25f, 0);
    expect(0x21, 0, 0.5f, 0.5f, 0.5f, 0.5f);
    expect(0x22, 0, 0.3826834f, 0.3826834f, 0.3826834f, 0.3826834f);
    expect(0x25, 0, 0, 1, -1, 8);
    expect(0x26, 0, 1, 2, 0, 8);
    expect(0x27, 0, 1, 1, -1, 1);
    /* Lanes 0/1 skip an instruction, then the horizontal difference joins. */
    memset(lane, 0, sizeof lane);
    for (unsigned n = 0; n < 4; n++) lane[n].t[0][0] = (float)n;
    code(0, 0x16, 2, -1, 0, T(0), U(2), (Src){0, 2u << 3, 0, 0});       /* n < 0.25: goto 2 */
    code(1, 1, 0, 0, 1, T(0), NONE, U(1));                              /* t0.x += 4 */
    code(2, 7, 0, 1, 15, T(0), NONE, NONE);
    code(3, 0, 0, -1, 0, NONE, NONE, NONE);
    assert(cmu_3d_run(&gpu, &sh, lane, 4));
    assert(lane[0].t[0][0] == 0 && lane[1].t[0][0] == 5 && lane[0].t[1][0] == 5 && lane[2].t[1][0] == 1);
    memset(lane, 0, sizeof lane);
    code(0, 0x16, 0, -1, 0, NONE, NONE, NONE);
    assert(!cmu_3d_run(&gpu, &sh, lane, 4) && !strcmp(gpu.why, "shader does not end"));
    reset(); memset(lane, 0, sizeof lane); code(0, 0x3d, 0, 1, 15, U(0), NONE, NONE);
    assert(!cmu_3d_run(&gpu, &sh, lane, 4) && !strcmp(gpu.why, "shader instruction"));
    reset(); memset(lane, 0, sizeof lane); code(0, 9, 0, 1, 15, NONE, NONE, T(9));
    assert(!cmu_3d_run(&gpu, &sh, lane, 4) && !strcmp(gpu.why, "shader temporary number"));
}

static void draw_setup(void)
{
    static const float corner[8] = { -1, -1, 1, -1, -1, 1, 1, 1 };
    reset();
    for (unsigned i = 0; i < 8; i++) cmu_3d_put(ram + VERTEX - BASE + i * 4, 4, bits(corner[i]));
    set(0x600, 0x08002008); set(0x680, VERTEX); set(0x6a0, 8);
    set(0x800, 1); set(0x804, 1); set(0x808, 1); set(0x80c, 1);
    set(0x1000, 1); set(0x1004, 1); set(0x1008, 1); set(0x100c, 2); set(0x1010, 2); set(0x101c, 0x20001);
    code(1, 9, 0, 1, 15, NONE, NONE, U(0));
    uniform(0, 1, 0, 0.5f, 1);
    set(0xa00, bits(31.5f)); set(0xa04, bits(20.25f)); set(0xa08, bits(1));
    set(0xa0c, bits(32)); set(0xa10, bits(24)); set(0xa34, 0x2000);
    set(0xc08, bits(64)); set(0xc0c, bits(64));
    set(0x142c, 0x00100f06); set(0x1434, 256); set(0x1460, COLOR0); set(0x1464, COLOR1);
    set(0x14a8, ~0u); set(0x14ac, ~0u); set(0xe08, 0x31);
}
static uint32_t shown(unsigned x, unsigned y)       /* pixel of the colour target */
{
    Cmu3dSurface s = { { COLOR0, COLOR1 }, 256 * 4, 4, true, true, true };
    return cmu_3d_get(ram + cmu_3d_address(&s, x, y) - BASE, 4);
}
static void corner(unsigned n, float x, float y)    /* clip position of a window point */
{
    cmu_3d_put(ram + VERTEX - BASE + n * 8, 4, bits((x - 32) / 31.5f));
    cmu_3d_put(ram + VERTEX - BASE + n * 8 + 4, 4, bits((y - 24) / 20.25f));
}
static void check_primitives(void)
{
    /* A 6-pixel point: size from the register (half of it), centre 20, 20. */
    draw_setup(); corner(0, 20, 20); set(0xa1c, bits(3));
    assert(cmu_3d_draw(&gpu, 1, 0, 1, false, 0) && gpu.pixels == 36 && shown(17, 17) && shown(22, 22) && !shown(23, 20) && !shown(16, 20));
    /* Culling is for polygons only; a point outside the view is dropped whole. */
    set(0xa34, 0x2200); assert(cmu_3d_draw(&gpu, 1, 0, 1, false, 0) && gpu.pixels == 72);
    set(0xa34, 0x2100); assert(cmu_3d_draw(&gpu, 1, 0, 1, false, 0) && gpu.pixels == 108);
    corner(0, 64, 20); assert(cmu_3d_draw(&gpu, 1, 0, 1, false, 0) && gpu.pixels == 108);
    /* Strip of two lines, then a loop of three. The bend belongs to the first. */
    draw_setup(); set(0xa18, bits(0.5f));
    corner(0, 10.5f, 10.5f); corner(1, 20.5f, 10.5f); corner(2, 20.5f, 30.5f);
    assert(cmu_3d_draw(&gpu, 3, 0, 2, false, 0) && gpu.pixels == 30 && shown(15, 10) && shown(20, 25) && !shown(15, 11));
    assert(cmu_3d_draw(&gpu, 7, 0, 3, false, 0) && gpu.pixels == 80 && shown(15, 20));
    /* Three wide: that many pixels in every step, on both kinds of slope. */
    draw_setup(); set(0xa18, bits(1.5f)); corner(0, 10.5f, 10.5f); corner(1, 30.5f, 20.5f);
    assert(cmu_3d_draw(&gpu, 2, 0, 1, false, 0) && gpu.pixels == 60);
    corner(1, 20.5f, 30.5f); assert(cmu_3d_draw(&gpu, 2, 0, 1, false, 0) && gpu.pixels == 120);
    /* On the edge of rows 9 and 10; with and without the last pixel. */
    draw_setup(); set(0xa18, bits(0.5f)); corner(0, 10.5f, 10); corner(1, 20.5f, 10);
    assert(cmu_3d_draw(&gpu, 2, 0, 1, false, 0) && gpu.pixels == 10 && shown(10, 10) && !shown(10, 9) && !shown(20, 10));
    set(0xc18, 1); assert(cmu_3d_draw(&gpu, 2, 0, 1, false, 0) && gpu.pixels == 21 && shown(20, 10));
    /* Without a pixel shader the first varying is the colour: here the position. */
    draw_setup(); set(0x1008, 2); set(0x1010, 3); set(0x804, 2); set(0x3820, 4);
    assert(cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && gpu.pixels && shown(62, 40) >> 16 > 0xfff0);
    assert(!cmu_3d_draw(&gpu, 8, 0, 1, false, 0) && !strcmp(gpu.why, "primitive type"));
}
static void check_samples(void)
{
    static const uint32_t place[4] = { 0xeaa26e26, 0x4a6e2688, 0x888888a2, 0x888888ea };
    /* The driver's 4x pattern. Each pixel is a 2x2 block of samples. */
    draw_setup(); set(0x3818, 0xf2); set(0xe10, place[0]);
    for (unsigned i = 0; i < 4; i++) set(0xe40 + i * 4, i == 0 ? place[1] : place[2]);
    corner(0, 10, 10); corner(1, 20, 10); corner(2, 10, 14.5f); corner(3, 20, 14.5f);
    assert(cmu_3d_draw(&gpu, 5, 0, 2, false, 0));
    for (unsigned i = 0; i < 4; i++) {
        assert(shown(24 + (i & 1), 24 + (i >> 1)));             /* pixel 12, 12: all */
        /* Row 14 is covered above 14.5: samples 0 and 1 of the pattern (y 2 and 6 of 16). */
        assert(!shown(24 + (i & 1), 28 + (i >> 1)) == ((place[0] >> (i * 8 + 4) & 15) >= 8));
        assert(!shown(24 + (i & 1), 30 + (i >> 1)));
    }
    assert(gpu.pixels == 10 * 4 * 4 + 10 * 2);
    draw_setup(); set(0x3818, 3);
    assert(!cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && !strcmp(gpu.why, "multisampling"));
    draw_setup(); set(0x3818, 0x72);
    assert(!cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && !strcmp(gpu.why, "sample mask"));
}
static void check_offset(void)
{
    /* The original library never sends an offset for this chip revision. */
    for (int n = -1; n < 2; n++) {
        draw_setup(); set(0x1400, 0x1101); set(0x1414, 128); set(0x1480, STATUS); set(0x1484, STATUS + 0x8000);
        memset(ram + STATUS - BASE, 0x80, 0x10000);             /* depth 0.50196 */
        set(0xa14, bits(0.00196f)); set(0xc14, bits((float)n * 0.01f));
        assert(cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && (gpu.pixels != 0) == (n < 0));
    }
}
/* Copy through an odd tail and a page boundary, then a forward alias.
 * A bulk copy with memmove semantics would change the second result. */
static void check_resolve_runs(void)
{
    Cmu3dResolve r = { .width = 15, .height = 1, .total = 1 };
    reset();
    set(0x1604, 0x606);
    r.s[0].base[0] = LINEAR + 4088;
    r.s[1].base[0] = COLOR0 + 4092;
    r.s[0].bytes = r.s[1].bytes = 4;
    uint8_t *src = ram + r.s[0].base[0] - BASE;
    uint8_t *dst = ram + r.s[1].base[0] - BASE;
    for (unsigned i = 0; i < 64; i++) src[i] = (uint8_t)(i * 17);
    assert(cmu_3d_resolve_block(&gpu, &r, 0));
    assert(!memcmp(src, dst, 60) && dst[60] == 0);
    r.s[1].base[0] = r.s[0].base[0] + 4;
    assert(cmu_3d_resolve_block(&gpu, &r, 0));
    for (unsigned i = 1; i <= 15; i++) assert(!memcmp(src, src + i * 4, 4));
    r.s[0].base[0] = BASE + SIZE - 8;
    r.s[1].base[0] = COLOR0;
    assert(!cmu_3d_resolve_block(&gpu, &r, 0));
    assert(gpu.why_value == BASE + SIZE && !strcmp(gpu.why, "GPU address is not RAM"));
}
static void check_sampler(void)
{
    static const float ways[6][3] = { {1, 0.5f, -0.25f}, {-1, 0.5f, -0.25f}, {0.5f, 1, -0.25f},
                                      {0.5f, -1, -0.25f}, {0.5f, -0.25f, 1}, {0.5f, -0.25f, -1} };
    static const float at[6][2] = { {0.625f, 0.25f}, {0.375f, 0.25f}, {0.75f, 0.375f}, {0.75f, 0.625f}, {0.75f, 0.625f}, {0.25f, 0.625f} };
    float s, t, c[4], step[2][2] = { {4, 0}, {0, 1} };
    for (int i = 0; i < 6; i++) assert(cmu_3d_face(ways[i], -1, &s, &t) == i && s == at[i][0] && t == at[i][1]);
    reset();
    /* YUY2 pair: black then white with neutral colour; then pure red. */
    set(0x2000, 2 | 5 << 3 | 1 << 7 | 1 << 11 | 14 << 13); set(0x2040, 4 << 16 | 4); set(0x21c0, 0x321000); set(0x2400, LINEAR);
    cmu_3d_put(ram + LINEAR - BASE, 4, 0x80eb8010); cmu_3d_put(ram + LINEAR - BASE + 4, 4, 0xf0515a51);
    assert(cmu_3d_sample(&gpu, 0, 0, 0.1f, 0.1f, 0, NULL, c) && c[0] < 0.01f && c[2] < 0.01f && c[3] == 1);
    assert(cmu_3d_sample(&gpu, 0, 0, 0.3f, 0.1f, 0, NULL, c) && c[0] > 0.99f && c[1] > 0.99f && c[2] > 0.99f);
    assert(cmu_3d_sample(&gpu, 0, 0, 0.6f, 0.1f, 0, NULL, c) && c[0] > 0.99f && c[1] < 0.02f && c[2] < 0.02f);
    /* Border wrap is transparent outside. */
    set(0x2000, 2 | 15 << 3 | 1 << 7 | 1 << 11 | 14 << 13);
    assert(cmu_3d_sample(&gpu, 0, 0, -0.1f, 0.1f, 0, NULL, c) && !c[0] && !c[3]);
    /* Four texels per pixel sideways: level 2, or level 0 with a limit of 4. */
    set(0x2000, 2 | 2 << 7 | 1 << 9 | 2 << 11 | 7 << 13); set(0x2040, 64 << 16 | 64); set(0x20c0, 6 << 5 << 1);
    set(0x2440, COLOR0); set(0x2480, COLOR1); memset(ram + LINEAR - BASE, 255, 64 * 64 * 4); memset(ram + COLOR1 - BASE, 128, 16 * 16 * 4);
    assert(cmu_3d_sample(&gpu, 0, 0, 0.5f, 0.5f, 0, step, c) && fabsf(c[0] - 128 / 255.0f) < 1e-5f);
    set(0x2000, cmu_3d_reg(&gpu, 0x2000) | 0x40u << 24);
    assert(cmu_3d_sample(&gpu, 0, 0, 0.5f, 0.5f, 0, step, c) && c[0] > 0.999f && cmu_3d_reg(&gpu, 0x2000) >> 24 == 0x40);
    set(0x2000, 2 | 1 << 7 | 1 << 11 | 19 << 13);
    assert(!cmu_3d_sample(&gpu, 0, 0, 0.5f, 0.5f, 0, NULL, c) && !strcmp(gpu.why, "texture format or layout"));
}
static void check_source_over(void)
{
    Cmu3dTarget target;
    draw_setup();
    assert(cmu_3d_setup(&gpu, &target));
    assert(target.format == 6 && target.mask == 15);
    uint8_t *pixel = cmu_3d_pixel(&gpu, &target.color, 0, 0, true, false);
    assert(pixel);
    for (unsigned a = 0; a < 256; a++) {
        for (unsigned d = 0; d < 256; d++) {
            float rgba[4] = { (float)d / 256, (float)a / 511, 0.5f, (float)a / 255 };
            uint32_t old = 0x01010101u * d ^ 0x6789abcd;
            /* The general equation applies the RGB factors to alpha too. */
            set(0x1428, 0x511);
            cmu_3d_put(pixel, 4, old);
            assert(cmu_3d_output(&gpu, &target, 0, 0, 0, rgba, true));
            uint32_t want = cmu_3d_get(pixel, 4);
            set(0x1428, 0x05110511);
            cmu_3d_put(pixel, 4, old);
            assert(cmu_3d_output(&gpu, &target, 0, 0, 0, rgba, true));
            assert(cmu_3d_get(pixel, 4) == want);
        }
    }
}

static void compositor_setup(unsigned width, unsigned height, uint32_t texture)
{
    draw_setup();
    set(0x1000, 2); set(0x1008, 3); set(0x100c, 3);
    code(1, 0x18, 0, 1, 15, (Src){1, 1, 0x54, 0}, NONE, NONE);
    set(0xc014, cmu_3d_reg(&gpu, 0xc014) | 0xe4 << 3);
    code(2, 3, 0, 1, 15, T(1), T(2), NONE);
    set(0x2040, height << 16 | width); set(0x21c0, 0x321000); set(0x2400, texture);
}

/* Compare a clipped, perspective-correct triangle against the full
 * interpreter, including depth writes and the lanes outside the clip. */
static void check_composite(void)
{
    static const unsigned formats[] = {1, 7, 8, 9, 10};
    static uint8_t expected[0x90000];
    Cmu3dVertex v[3] = { { .p = {-1, -1, -0.4f, 1} },
                         { .p = {1.8f, -1.6f, 0.2f, 2} },
                         { .p = {-0.25f, 0.5f, 0.1f, 0.5f} } };
    for (unsigned n = 0; n < 3; n++) {
        v[n].v[0][0] = n == 1 ? 1.2f : -0.1f;
        v[n].v[0][1] = n == 2 ? 1.1f : 0.1f;
        for (unsigned k = 0; k < 4; k++) v[n].v[1][k] = (float)(k + n + 1) / 6;
    }
    for (unsigned i = 0; i < 20; i++) {
        if (i == 10) {
            for (unsigned n = 0; n < 3; n++)
                for (unsigned k = 0; k < 4; k++) v[n].v[1][k] = 1;
        }
        uint64_t pixels = 0;
        for (unsigned fast = 0; fast < 2; fast++) {
            Cmu3dTarget t;
            compositor_setup(8, 8, LINEAR);
            set(0x2000, 2 | (i % 3) << 3 | 1 << 7 | (1 + i % 2) << 11 | formats[i % 10 / 2] << 13);
            set(0x1428, 0x05110511);
            set(0x1400, 0x1701); set(0x1414, 128); set(0x1480, STATUS); set(0x1484, STATUS + 0x8000);
            for (unsigned k = 0; k < 256; k++) ram[LINEAR - BASE + k] = (uint8_t)(k * 37);
            assert(cmu_3d_setup(&gpu, &t) && t.modulate);
            t.x0 = 3; t.y0 = 7; t.x1 = 55; t.y1 = 39;
            if (!fast) {
                t.modulate = false;
                cmu_3d_texture(&gpu, 0, 0);
                gpu.textures[0][0].fast = false;
            }
            assert(cmu_3d_triangle(&gpu, &t, v) && gpu.pixels);
            if (!fast) {
                pixels = gpu.pixels;
                memcpy(expected, ram, sizeof expected);
            } else {
                assert(pixels == gpu.pixels && !memcmp(expected, ram, sizeof expected));
            }
        }
    }
}

static void check_modulate(void)
{
    Cmu3dTarget target;
    Cmu3dLane interpreted[4] = {0}, fast[4];
    compositor_setup(4, 4, LINEAR);
    for (unsigned i = 0; i < 64; i++) ram[LINEAR - BASE + i] = (uint8_t)(i * 37);
    for (unsigned i = 0; i < 4; i++) {
        interpreted[i].t[1][0] = (float)i * 0.35f;
        interpreted[i].t[1][1] = (float)i * 0.2f - 0.1f;
        for (unsigned k = 0; k < 4; k++) interpreted[i].t[2][k] = (float)(k + 1) * 0.25f;
    }
    for (unsigned filter = 1; filter <= 2; filter++) {
        set(0x2000, 2 | 2 << 3 | 2 << 5 | filter << 7 | filter << 11 | 7 << 13);
        assert(cmu_3d_setup(&gpu, &target) && target.modulate);
        memcpy(fast, interpreted, sizeof fast);
        Cmu3dLane reference[4];
        memcpy(reference, interpreted, sizeof reference);
        assert(cmu_3d_run(&gpu, &target.shader, reference, 4));
        assert(cmu_3d_modulate(&gpu, fast));
        for (unsigned n = 0; n < 4; n++) {
            assert(!memcmp(fast[n].t[1], reference[n].t[1], sizeof fast[n].t[1]));
        }
    }
    set(0x20c0, 64);
    assert(cmu_3d_setup(&gpu, &target) && !target.modulate);
    set(0x20c0, 0);
    /* A sample at the exact centre of the last valid texel must not
     * touch the next page. A fractional step right needs that page. */
    set(0x2040, 1 << 16 | 2);
    set(0x2400, BASE + SIZE - 4);
    cmu_3d_put(ram + SIZE - 4, 4, 0xff123456);
    float rgba[4];
    assert(cmu_3d_sample(&gpu, 0, 0, 0.25f, 0.5f, 0, NULL, rgba));
    assert(rgba[0] == gpu.byte[0x12] && rgba[1] == gpu.byte[0x34] && rgba[2] == gpu.byte[0x56] && rgba[3] == 1);
    code(2, 3, 0, 1, 7, T(1), T(2), NONE);  /* preserve alpha */
    assert(cmu_3d_setup(&gpu, &target) && !target.modulate);
    assert(!cmu_3d_sample(&gpu, 0, 0, 0.375f, 0.5f, 0, NULL, rgba));
    assert(gpu.why_value == BASE + SIZE);
}

static void check_yuv(void)
{
    /* 8x4 planar and two-plane pictures give the same tiled YUY2. */
    for (unsigned kind = 0; kind < 2; kind++) {
        Cmu3dSurface s = { { COLOR0, 0 }, 64, 2, true, false, false };
        reset();
        for (unsigned i = 0; i < 32; i++) ram[LINEAR - BASE + i] = (uint8_t)i;
        for (unsigned i = 0; i < 8; i++) {
            ram[LINEAR - BASE + 0x100 + (kind ? i * 2 : i)] = (uint8_t)(0x40 + i);
            ram[LINEAR - BASE + (kind ? 0x101 + i * 2 : 0x200 + i)] = (uint8_t)(0x80 + i);
        }
        set(0x1678, 1 | kind << 4); set(0x167c, 4 << 16 | 8); set(0x1680, LINEAR); set(0x1684, 8);
        set(0x1688, LINEAR + 0x100); set(0x168c, kind ? 8 : 4); set(0x1690, LINEAR + 0x200); set(0x1694, 4);
        set(0x1698, COLOR0); set(0x169c, 16); set(0x1600, 0xbadabeeb);
        for (unsigned y = 0; y < 4; y++) for (unsigned x = 0; x < 8; x++) {
            uint32_t want = (y * 8 + x) | ((x & 1 ? 0x80 : 0x40) + y / 2 * 4 + x / 2) << 8;
            assert(cmu_3d_get(ram + cmu_3d_address(&s, x, y) - BASE, 2) == want);
        }
    }
    set(0x1678, 3); assert(!cmu_3d_state(&gpu, 0x1600, 0xbadabeeb, false) && !strcmp(gpu.why, "resolve YUV output"));
}
/* Large random triangles with texture, blending, depth, stencil, kill, tile
 * status and samples: the same memory with and without threads. */
static uint32_t random_state;
static float chance(float low, float high)
{
    random_state = random_state * 1664525u + 1013904223u;
    return low + (high - low) * (float)(random_state >> 8) / 16777216.0f;
}
static bool scene(unsigned seed, Cmu3dPool *pool)
{
    enum { TEXTURE = BIG + 0x200000, MARKS = BIG + 0x280000, WIDE = 320, HIGH = 256 };
    static const unsigned bytes = 12;
    bool samples = seed % 4 == 3, good = true;
    draw_setup();
    gpu.pool = pool;
    gpu.serial = (seed + 1) << 16;          /* the reset began again at 0 */
    random_state = seed;
    for (unsigned i = 0; i < 0x40000; i += 4) cmu_3d_put(ram + TEXTURE - BASE + i, 4, (uint32_t)chance(0, 65536) * 65537u);
    set(0x600, 0x0c003008); set(0x6a0, bytes); set(0x804, 2); set(0x1008, 2); set(0x3820, 4);
    set(0xa00, bits(WIDE / 2)); set(0xa04, bits(HIGH / 2)); set(0xa0c, bits(WIDE / 2)); set(0xa10, bits(HIGH / 2));
    set(0xc08, bits(WIDE - 3)); set(0xc0c, bits(HIGH - 1));
    set(0x1460, BIG); set(0x1464, BIG + 0x80000); set(0x1434, WIDE * 4);
    set(0x1400, 0x4001311); set(0x1414, WIDE * 4); set(0x1480, BIG + 0x100000); set(0x1484, BIG + 0x180000);
    set(0x1418, 0x2020 | 7); set(0x141c, 0xffff0001u | seed % 256 << 8);
    set(0x1428, 1 | 4 << 4 | 5 << 8);
    set(0x1654, 3); set(0x1658, MARKS); set(0x165c, BIG); set(0x1660, 0xff102030);
    set(0x1664, MARKS + 0x4000); set(0x1668, BIG + 0x100000); set(0x166c, 0xffffff00u);
    memset(ram + MARKS - BASE, 0x55, 0x8000);
    if (samples) { set(0x3818, 0xf2); set(0xe10, 0xeaa26e26); for (unsigned i = 0; i < 4; i++) set(0xe40 + i * 4, 0x4a6e2688); set(0xc08, bits(158)); set(0xc0c, bits(127)); }
    set(0x2000, 2 | 1 << 3 | 1 << 5 | 2 << 7 | 2 << 9 | 2 << 11 | 7 << 13 | (seed & 1 ? 0x40u << 24 : 0));
    set(0x2040, 256 << 16 | 256); set(0x20c0, 2 << 5 << 1); set(0x21c0, 0x321000);
    for (unsigned i = 0; i < 3; i++) set(0x2400 + i * 64, TEXTURE + i * 0x1000);
    set(0x1000, 4); set(0x1004, 2); set(0x100c, 4);
    code(1, 0x18, 0, 2, 15, T(1), NONE, NONE); set(0xc014, cmu_3d_reg(&gpu, 0xc014) | 0xe4 << 3);
    code(2, 0x17, 2, -1, 0, T(2), U(1), NONE);          /* kill where any channel < 0.02 */
    code(3, 2, 0, 2, 15, T(2), U(0), T(1));
    code(4, 0, 0, -1, 0, NONE, NONE, NONE);
    uniform(1, 0.02f, 0.02f, -9, -9);
    if (seed == 5) ram[MARKS - BASE + 100] = 0xaa;      /* unsupported tiles in the middle */
    for (unsigned n = 0; n < 6 && good; n++) {
        for (unsigned i = 0; i < 9; i++) cmu_3d_put(ram + VERTEX - BASE + i * 4, 4, bits(i % 3 == 2 ? chance(-0.9f, 0.9f) : chance(-1.6f, 1.6f)));
        uniform(0, chance(0, 1), chance(0, 1), chance(0, 1), chance(0, 1));
        good = cmu_3d_draw(&gpu, 4, 0, 1, false, 0);
        cmu_3d_flush(&gpu);
    }
    if (good && !samples) {
        /* Copy the picture out, then again at half size as RGB565, then set
         * two bytes of every pixel in a part of the copy. */
        enum { OUT = BIG + 0x290000 };
        set(0x160c, 0xc0000000u | WIDE * 16); set(0x1614, WIDE * 4); set(0x1620, 128u << 16 | WIDE);
        set(0x16c0, BIG); set(0x16c4, BIG + 0x80000); set(0x16e0, OUT); set(0x16e4, OUT); set(0x1704, 128u << 16);
        set(0x1604, 0x4e6); set(0x1600, 0xbadabeeb);
        assert(cmu_3d_get(ram + OUT - BASE + WIDE * 4 * 100 + 64, 4));
        set(0x16e0, OUT + 0x28000); set(0x16e4, OUT + 0x28000); set(0x1620, 60u << 16 | 300); set(0x1704, 60u << 16);
        set(0x1604, 0x686); set(0x1600, 0xbadabeeb);
        set(0x16e0, OUT); set(0x16e4, OUT); set(0x163c, 0x10005); set(0x1640, seed * 0x01020304u);
        set(0x1604, 0x606); set(0x1600, 0xbadabeeb);
        assert(gpu.resolves == 3);
    }
    return good;
}
static void check_threads(void)
{
    static uint8_t want[SIZE];
    Cmu3dPool *pool;
    unsigned shared = 0;
    reset();
    assert(cmu_3d_threads(&gpu, 4) && gpu.pool);
    pool = gpu.pool;
    for (unsigned seed = 0; seed < 24; seed++) {
        bool good = scene(seed, NULL);
        uint64_t pixels = gpu.pixels, jobs = pool->job;
        const char *why = gpu.why;
        uint32_t value = gpu.why_value;
        assert(good == (seed != 5));
        memcpy(want, ram, SIZE);
        dirtied = 0;
        assert(scene(seed, pool) == good && dirtied);
        shared += pool->job != jobs;
        assert(good ? !gpu.why : !strcmp(gpu.why, why) && gpu.why_value == value);
        assert(!good || (gpu.pixels == pixels && !memcmp(want, ram, SIZE)));
    }
    assert(shared == 24);
}
static void check_draw(void)
{
    uint64_t strip;
    CmuFe fe;
    const uint32_t stream[] = { 0x28000000, 5, 0, 2, 0x48000000, 0x701, 0x08010e01, 0x43, 0x10000000, 0 };
    draw_setup();
    for (unsigned i = 0; i < 10; i++) cmu_3d_put(ram + CODE - BASE + i * 4, 4, stream[i]);
    assert(cmu_fe_start(&fe, CODE, 5));
    events = dirtied = 0;
    while (cmu_3d_step(&gpu, &fe, fetch, NULL) == CMU_FE_RUN) { }
    if (fe.result != CMU_FE_END) { printf("%s 0x%x\n", gpu.why ? gpu.why : "fe", gpu.why_value); abort(); }
    assert(events == 1 && dirtied && gpu.draws == 1);
    /* The shared diagonal belongs to exactly one triangle; 63 x 40 or 41. */
    strip = gpu.pixels;
    for (unsigned i = 0, painted = 0; i < 0x20000; i += 4) {
        painted += cmu_3d_get(ram + i, 4) == 0xffff0080;
        assert(i < 0x1fffc || painted == strip);
    }
    assert(strip == 63 * 40 || strip == 63 * 41);
    set(0xa34, 0x2200); assert(cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && gpu.pixels == 2 * strip);
    set(0xa34, 0x2100); assert(cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && gpu.pixels == 2 * strip);
    set(0xa34, 0x2000);
    draw_setup(); set(0xe08, 0x30);
    assert(!cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && !strcmp(gpu.why, "shader depth output"));
    draw_setup(); set(0x680, 0x1000);
    assert(!cmu_3d_draw(&gpu, 5, 0, 2, false, 0) && !strcmp(gpu.why, "GPU address is not RAM") && !gpu.pixels);
}
/* Optional timing run. Keep speed thresholds out of the correctness suite. */
static void benchmark(unsigned threads)
{
    enum { W = 800, H = 480, TEXTURE = BASE + 0x280000 };
    Cmu3dVertex v[4] = {0};
    Cmu3dTarget t;
    unsigned frames = threads ? 32 : 16;
    struct timespec begin, end;
    compositor_setup(W, H, TEXTURE);
    set(0x2000, 0x8f152); set(0x1428, 0x5110511);
    set(0x1460, BIG); set(0x1464, BIG + 0xc0000); set(0x1434, 832 * 4);
    set(0xc08, bits(W)); set(0xc0c, bits(H));
    set(0xa00, bits(W / 2)); set(0xa04, bits(H / 2));
    set(0xa0c, bits(W / 2)); set(0xa10, bits(H / 2));
    for (int i = 0; i < 4; i++) {
        v[i].p[0] = 2 * (i & 1) - 1; v[i].p[1] = 2 * (i >> 1) - 1; v[i].p[3] = 1;
        v[i].v[0][0] = (i & 1) * 0.96f; v[i].v[0][1] = (i >> 1) * 0.93f;
        for (int k = 0; k < 4; k++) v[i].v[1][k] = 0.2f * (k + 1);
    }
    for (unsigned i = TEXTURE - BASE; i < SIZE; i++) ram[i] = (uint8_t)(i * 47);
    assert(cmu_3d_setup(&gpu, &t) && t.modulate);
    if (threads) assert(cmu_3d_threads(&gpu, threads));
    clock_gettime(CLOCK_MONOTONIC, &begin);
    clock_t start = clock();
    for (unsigned i = 0; i < frames; i++) {
        assert(cmu_3d_triangle(&gpu, &t, v));
        assert(cmu_3d_triangle(&gpu, &t, v + 1));
    }
    double cpu = (double)(clock() - start) / CLOCKS_PER_SEC;
    clock_gettime(CLOCK_MONOTONIC, &end);
    double elapsed = end.tv_sec - begin.tv_sec + (end.tv_nsec - begin.tv_nsec) * 1e-9;
    assert(gpu.pixels == (uint64_t)W * H * frames);
    printf("%u frames, %u workers, %.2f ms elapsed and %.2f ms CPU per frame\n",
           frames, threads, elapsed * 1000 / frames, cpu * 1000 / frames);
}

int main(int argc, char **argv)
{
    first = pthread_self();
    if (argc == 2 && !strcmp(argv[1], "--bench")) {
        benchmark(0);
        benchmark(6);
        return 0;
    }
    check_tiling(); check_state(); check_resolve(); check_shader(); check_draw();
    check_primitives(); check_samples(); check_offset(); check_sampler(); check_source_over();
    check_modulate(); check_composite(); check_resolve_runs(); check_yuv(); check_threads();
    puts("gpu-3d: tiling, tile status, resolve, state masks, shader, primitives, samples, textures, YUV, threads and refusals passed");
    return 0;
}
