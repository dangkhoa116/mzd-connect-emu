/* SPDX-License-Identifier: MIT
 * Functional PE2.0 subset of the Vivante GC320 2D core: CLEAR, BIT_BLT,
 * STRETCH_BLT and the filter blit with format conversion, YUV sources,
 * clipping, alpha blending, raster operations with a solid brush, source
 * colour keys, rotation and mirroring. Encodings: public etnaviv rnndb
 * state_2d.xml and the original libGAL's own command streams.
 *
 * Separate from the strict gpu-2d.h/gpu-filter.h subset. Channel rounding,
 * filter phase, edge samples, the per-channel key range, BT.601 video range
 * and chroma replication are assumptions, and there is no timing.
 * Unknown work stops the front end with a reason.
 */
#ifndef CMU_GPU_2D_RASTER_H
#define CMU_GPU_2D_RASTER_H
/* Include gpu-fe.h and gpu-3d.h first: state store, page cache and pixel
 * packing are shared. One Cmu3d object belongs to exactly one core. */
#include <stdlib.h>

enum { CMU_2R_MAX = 8192 };

typedef struct Cmu2rSurface {
    Cmu3dSurface at;
    unsigned format, swizzle, turn, width, height;      /* turn: quarter turns */
    Cmu3dSurface chroma[2];
} Cmu2rSurface;

/* Bit position and size of B, G, R, A for a format and swizzle
 * (0 ARGB, 1 RGBA, 2 ABGR, 3 BGRA). */
static inline bool cmu_2r_layout(unsigned format, unsigned swizzle, unsigned at[4], unsigned bits[4])
{
    static const uint8_t size[7][4] = {
        {4, 4, 4, 0}, {4, 4, 4, 4}, {5, 5, 5, 0}, {5, 5, 5, 1}, {5, 6, 5, 0}, {8, 8, 8, 0}, {8, 8, 8, 8}
    };
    static const uint8_t word[7] = { 16, 16, 16, 16, 16, 32, 32 };
    unsigned alpha = format == 0 || format == 1 ? 4 : format == 2 || format == 3 ? 1 : format == 4 ? 0 : 8;
    if (format > 6) {
        return false;
    }
    for (unsigned i = 0; i < 4; i++) {
        bits[i] = size[format][i];
    }
    /* RGBA and BGRA keep alpha (or X) in the lowest bits. */
    at[3] = swizzle & 1 ? 0 : word[format] - alpha;
    {
        unsigned low = swizzle & 1 ? alpha : 0;
        bool swap = swizzle >> 1;
        at[swap ? 2 : 0] = low;
        at[1] = low + bits[swap ? 2 : 0];
        at[swap ? 0 : 2] = at[1] + bits[1];
    }
    return true;
}
static inline unsigned cmu_2r_bytes(unsigned format)
{
    return format < 5 || format == 7 || format == 8 ? 2 : format < 7 ? 4 : format > 14 && format < 18 ? 1 : 0;
}
static inline bool cmu_2r_is_yuv(unsigned format)      /* YUY2, UYVY, YV12, NV12 */
{
    return format == 7 || format == 8 || format == 15 || format == 17;
}
static inline void cmu_2r_unpack(const Cmu2rSurface *s, uint32_t global, uint32_t value, float bgra[4])
{
    unsigned at[4], bits[4];
#ifdef __SSE2__
    if (!s->swizzle && (s->format == 5 || s->format == 6)) {
        _mm_storeu_ps(bgra, cmu_3d_bytes4(s->format == 5 ? value | 0xff000000u : value));
        return;
    }
#endif
    if (s->format == 16) {      /* A8 takes its colour from the global source. */
        for (unsigned i = 0; i < 3; i++) {
            bgra[i] = (float)(global >> (i * 8) & 255) / 255.0f;
        }
        bgra[3] = (float)value / 255.0f;
        return;
    }
    cmu_2r_layout(s->format, s->swizzle, at, bits);
    for (unsigned i = 0; i < 4; i++) {
        uint32_t top = (1u << bits[i]) - 1;
        bgra[i] = bits[i] ? (float)(value >> at[i] & top) / (float)top : 1.0f;
    }
}
static inline uint32_t cmu_2r_pack(const Cmu2rSurface *s, const float bgra[4])
{
    unsigned at[4], bits[4];
#ifdef __SSE2__
    if (!s->swizzle && (s->format == 5 || s->format == 6)) {
        return cmu_3d_pack4(_mm_loadu_ps(bgra)) & (s->format == 5 ? 0xffffffu : ~0u);
    }
#endif
    uint32_t value = 0;
    cmu_2r_layout(s->format, s->swizzle, at, bits);
    for (unsigned i = 0; i < 4; i++) {
        uint32_t top = (1u << bits[i]) - 1;
        value |= (uint32_t)(cmu_3d_clamp(bgra[i]) * (float)top + 0.5f) << at[i];
    }
    return value;
}

static inline bool cmu_2r_surface(Cmu3d *g, bool target, Cmu2rSurface *s)
{
    uint32_t config = cmu_3d_reg(g, target ? 0x1234 : 0x120c);
    uint32_t extra = target ? 0 : cmu_3d_reg(g, 0x1300);
    memset(s, 0, sizeof *s);
    if (target ? config & 0x7c300ee0u & ~0x02000000u : config & 0xc00fff30u) {
        return cmu_3d_stop(g, target ? "2D target configuration" : "2D source configuration", config);
    }
    s->format = target ? config & 31 : config >> 24 & 31;
    s->swizzle = target ? config >> 16 & 3 : config >> 20 & 3;
    s->at.bytes = cmu_2r_bytes(s->format);
    if (!s->at.bytes || (target && s->format > 8) || extra & ~9u) {
        return cmu_3d_stop(g, target ? "2D target format" : "2D source format", config);
    }
    s->at.base[0] = cmu_3d_reg(g, target ? 0x1228 : 0x1200);
    s->at.base[1] = target ? 0 : cmu_3d_reg(g, 0x1304);
    s->at.tiled = config >> (target ? 8 : 7) & 1;
    s->at.multi = extra & 1;
    s->at.super = extra >> 3 & 1;
    s->at.row = (cmu_3d_reg(g, target ? 0x122c : 0x1204) & 0x3ffff) * (s->at.tiled ? 4 : 1);
    if (cmu_3d_reg(g, target ? 0x1230 : 0x1208) >> 16) {
        return cmu_3d_stop(g, "2D rotation", cmu_3d_reg(g, target ? 0x1230 : 0x1208));
    }
    {
        unsigned angle = cmu_3d_reg(g, 0x12bc) >> (target ? 3 : 0) & 7;     /* 4, 5, 6: 90, 180, 270 */
        if (angle && (angle < 4 || angle > 6)) {
            return cmu_3d_stop(g, "2D rotation angle", cmu_3d_reg(g, 0x12bc));
        }
        s->turn = angle & 3;
        s->turn += angle != 0;
        s->width = cmu_3d_reg(g, target ? 0x1230 : 0x1208) & 0xffff;
        s->height = cmu_3d_reg(g, target ? 0x12b4 : 0x12b8) & 0xffff;
    }
    if (cmu_2r_is_yuv(s->format)) {
        if (s->at.tiled || extra || cmu_3d_reg(g, 0x12d8) & ~0x10u || (target && cmu_3d_reg(g, 0x12d8))) {
            return cmu_3d_stop(g, "2D YUV source", cmu_3d_reg(g, 0x12d8));
        }
        for (unsigned i = 0; i < 2; i++) {
            s->chroma[i].bytes = s->format == 17 ? 2 : 1;
            s->chroma[i].base[0] = cmu_3d_reg(g, i ? 0x128c : 0x1284);
            s->chroma[i].row = cmu_3d_reg(g, i ? 0x1290 : 0x1288) & 0x3ffff;
        }
    }
    return true;
}

/* Memory of one pixel. Rectangles are given in the turned picture; the turns
 * are the inverse of the original gcsRECT_Rotate. */
static inline uint8_t *cmu_2r_at(Cmu3d *g, const Cmu2rSurface *s, uint32_t x, uint32_t y, bool write)
{
    if (s->turn) {
        uint32_t w = s->turn & 1 ? s->height : s->width, h = s->turn & 1 ? s->width : s->height, old = x;
        if (x >= w || y >= h) {
            cmu_3d_stop(g, "2D turned position", y << 16 | (x & 0xffff));
            return NULL;
        }
        x = s->turn == 1 ? y : s->turn == 2 ? w - 1 - x : h - 1 - y;
        y = s->turn == 1 ? w - 1 - old : s->turn == 2 ? h - 1 - y : old;
    }
    return cmu_3d_memory(g, cmu_3d_address(&s->at, x, y), s->at.bytes, write);
}

/* With keep, a YUV pixel stays Y, U, V (scaled to 0-1) instead of BGRA. */
static inline bool cmu_2r_fetch(Cmu3d *g, const Cmu2rSurface *s, uint32_t x, uint32_t y, bool keep, float bgra[4])
{
    float l, part[2];
    bool swap = cmu_3d_reg(g, 0x12d8) >> 4 & 1;
    uint8_t *p;
    if (!cmu_2r_is_yuv(s->format)) {
        p = cmu_2r_at(g, s, x, y, false);
        if (p) {
            cmu_2r_unpack(s, cmu_3d_reg(g, 0x12c8), cmu_3d_get(p, s->at.bytes), bgra);
        }
        return p;
    }
    if (s->turn) {
        return cmu_3d_stop(g, "2D turned YUV source", cmu_3d_reg(g, 0x12bc));
    }
    p = cmu_3d_memory(g, cmu_3d_address(&s->at, x, y), s->at.bytes, false);
    if (!p) {
        return false;
    }
    l = (float)p[s->format == 8];
    for (unsigned i = 0; i < 2; i++) {
        if (s->format < 15) {
            p = cmu_3d_memory(g, cmu_3d_address(&s->at, (x & ~1u) + i, y), 2, false);
        } else {
            p = cmu_3d_memory(g, cmu_3d_address(&s->chroma[s->format == 15 ? i : 0], x / 2, y / 2),
                              s->chroma[0].bytes, false);
        }
        if (!p) {
            return false;
        }
        part[i != swap] = (float)p[s->format == 7 ? 1 : s->format == 17 ? i : 0] - 128;
    }
    if (keep) {
        bgra[0] = l / 255.0f;
        bgra[1] = (part[0] + 128) / 255.0f;
        bgra[2] = (part[1] + 128) / 255.0f;
        bgra[3] = 1;
        return true;
    }
    l = (l - 16) * 1.164384f;                       /* BT.601, video range */
    bgra[2] = cmu_3d_clamp((l + 1.596027f * part[1]) / 255.0f);
    bgra[1] = cmu_3d_clamp((l - 0.391762f * part[0] - 0.812968f * part[1]) / 255.0f);
    bgra[0] = cmu_3d_clamp((l + 2.017232f * part[0]) / 255.0f);
    bgra[3] = 1;
    return true;
}

/* Porter-Duff convention: by default the source factor comes from the
 * destination alpha and the other way round; the *_ALPHA_FACTOR bits make a
 * factor use its own side. */
static inline float cmu_2r_factor(unsigned mode, unsigned i, const float own[4],
                                  const float other[4], bool own_alpha)
{
    float alpha = own_alpha ? own[3] : other[3];
    switch (mode) {
    case 0: return 0;
    case 1: return 1;
    case 2: return alpha;
    case 3: return 1 - alpha;
    case 4: return own_alpha ? own[i] : other[i];
    case 5: return 1 - (own_alpha ? own[i] : other[i]);
    case 6: return i == 3 ? 1 : fminf(own[3], 1 - other[3]);
    default: return i == 3 ? 1 : fminf(other[3], 1 - own[3]);
    }
}
static inline void cmu_2r_blend(const Cmu3d *g, float s[4], float d[4])
{
    uint32_t modes = cmu_3d_reg(g, 0x1280), multiply = cmu_3d_reg(g, 0x12d0);
    uint32_t gs = cmu_3d_reg(g, 0x12c8), gd = cmu_3d_reg(g, 0x12cc);
    float as = (float)(gs >> 24) / 255.0f, ad = (float)(gd >> 24) / 255.0f, out[4];
    unsigned global = multiply >> 8 & 3;
    s[3] = modes & 1 ? 1 - s[3] : s[3];
    d[3] = modes & 0x10 ? 1 - d[3] : d[3];
    s[3] = (modes >> 8 & 3) == 1 ? as : (modes >> 8 & 3) == 2 ? s[3] * as : s[3];
    d[3] = (modes >> 12 & 3) == 1 ? ad : (modes >> 12 & 3) == 2 ? d[3] * ad : d[3];
    for (unsigned i = 0; i < 3; i++) {
        s[i] *= multiply & 1 ? s[3] : 1;
        s[i] *= global == 1 ? as : global == 2 ? (float)(gs >> (i * 8) & 255) / 255.0f : 1;
        d[i] *= multiply & 0x10 ? d[3] : 1;
    }
    for (unsigned i = 0; i < 4; i++) {
        out[i] = s[i] * cmu_2r_factor(modes >> 24 & 7, i, s, d, modes >> 27 & 1) +
                 d[i] * cmu_2r_factor(modes >> 28 & 7, i, d, s, modes >> 31 & 1);
        out[i] = cmu_3d_clamp(out[i]);
    }
    for (unsigned i = 0; i < 3 && multiply >> 20 & 1; i++) {
        out[i] = out[3] > 0 ? cmu_3d_clamp(out[i] / out[3]) : 0;
    }
    memcpy(d, out, sizeof out);
}

/* The filter has no turns, mirrors or keys. */
static inline bool cmu_2r_modes(Cmu3d *g, bool filter)
{
    uint32_t clear = cmu_3d_reg(g, 0x12d4), turn = cmu_3d_reg(g, 0x12bc);
    if (cmu_3d_reg(g, 0x126c) & 0x31) {
        return cmu_3d_stop(g, "2D mirror", cmu_3d_reg(g, 0x126c));
    }
    if (filter ? turn : turn & ~0x3003fu) {
        return cmu_3d_stop(g, "2D rotation angle", turn);
    }
    /* A brush whose mask is all ones is opaque. A source key needs its enable. */
    if (clear & 0x20000300 || (clear >> 4 & 3) > 1 || (clear >> 4 & 3 && ~(cmu_3d_reg(g, 0x1248) & cmu_3d_reg(g, 0x124c))) ||
        (clear & 3 && (filter || (clear & 3) != 2 || (clear >> 16 & 3) != 1))) {
        return cmu_3d_stop(g, "2D transparency", clear);
    }
    if (cmu_3d_reg(g, 0x12e8) != ~0u || cmu_3d_reg(g, 0x12ec) != ~0u) {
        return cmu_3d_stop(g, "2D dithering", cmu_3d_reg(g, 0x12e8));
    }
    if (cmu_3d_reg(g, 0x127c) & 1 && ((cmu_3d_reg(g, 0x1280) >> 8 & 3) == 3 ||
        (cmu_3d_reg(g, 0x1280) >> 12 & 3) == 3 || cmu_3d_reg(g, 0x12d0) & ~0x100311u ||
        (cmu_3d_reg(g, 0x12d0) >> 8 & 3) == 3)) {
        return cmu_3d_stop(g, "2D blend mode", cmu_3d_reg(g, 0x1280));
    }
    if (cmu_3d_reg(g, 0x130c)) {
        return cmu_3d_stop(g, "2D YUV output", cmu_3d_reg(g, 0x130c));
    }
    return true;
}

static inline bool cmu_2r_write(Cmu3d *g, const Cmu2rSurface *t, uint32_t x, uint32_t y,
                                const float source[4])
{
    uint8_t *p = cmu_2r_at(g, t, x, y, true);
    float s[4], d[4];
    if (!p) {
        return false;
    }
    memcpy(s, source, sizeof s);
    if (cmu_3d_reg(g, 0x127c) & 1) {
        cmu_2r_unpack(t, 0, cmu_3d_get(p, t->at.bytes), d);
        cmu_2r_blend(g, s, d);
        memcpy(s, d, sizeof s);
    }
    cmu_3d_put(p, t->at.bytes, cmu_2r_pack(t, s));
    g->pixels++;
    return true;
}

/* ROP3 has one table; ROP4 has a second one for transparent pixels. The bits
 * of a table's index are brush, source, destination. */
static inline bool cmu_2r_rop(Cmu3d *g, bool filter, uint8_t table[2])
{
    uint32_t rop = cmu_3d_reg(g, 0x125c);
    unsigned type = rop >> 20 & 3;
    bool key = cmu_3d_reg(g, 0x12d4) & 3, blend = cmu_3d_reg(g, 0x127c) & 1, brush = false;
    table[0] = (uint8_t)rop;
    table[1] = type == 3 ? (uint8_t)(rop >> 8) : table[0];
    if (type < 2 || (filter && table[0] != 0xcc) || (key && type != 3) ||
        (blend && (table[0] != 0xcc || (key && table[1] != 0xaa)))) {
        return cmu_3d_stop(g, "2D raster operation", rop);
    }
    for (unsigned i = 0; i < 1u + key; i++) {
        brush |= (table[i] >> 4 ^ table[i]) & 15;
    }
    if (brush && (cmu_3d_reg(g, 0x123c) != 0xc0 || ~(cmu_3d_reg(g, 0x1248) & cmu_3d_reg(g, 0x124c)))) {
        return cmu_3d_stop(g, "2D brush", cmu_3d_reg(g, 0x123c));       /* solid colour only */
    }
    return true;
}
static inline uint32_t cmu_2r_mix(uint8_t table, uint32_t brush, uint32_t source, uint32_t target)
{
    uint32_t out = 0;
    for (unsigned i = 0; i < 8; i++) {
        if (table >> i & 1) {
            out |= (i & 4 ? brush : ~brush) & (i & 2 ? source : ~source) & (i & 1 ? target : ~target);
        }
    }
    return out;
}

/* A rectangle that passed all checks. Its rows are independent. */
enum { CMU_2R_ROWS = 16 };
typedef struct Cmu2rRect {
    Cmu2rSurface s, t;
    int left, top, right, bottom, x0, y0, x1, y1, sx, sy;
    uint32_t factor[2], brush /* or the clear value */, key, mirror;
    uint8_t rop[2];
    bool raw, needs, clear;
} Cmu2rRect;

#ifdef __SSE2__
/* The compositor walks the same two rows for an entire source-over blit.
 * Keep the generic path for rotations, colour keys and other blend modes. */
static inline bool cmu_2r_over_rows(Cmu3d *g, const Cmu2rRect *r, int first, int end)
{
    uint32_t opacity = cmu_3d_reg(g, 0x12c8) >> 24;
    __m128 scale = _mm_set1_ps(g->byte[opacity]);
    uint32_t mask = r->t.format == 5 ? 0xffffffu : ~0u;
    for (int y = first; y < end; y++) {
        uint32_t sy = (uint32_t)(r->sy + y - r->top);
        for (int x = r->x0; x < r->x1; ) {
            uint32_t sx = (uint32_t)(r->sx + x - r->left);
            uint32_t a = cmu_3d_address(&r->s.at, sx, sy);
            uint32_t b = cmu_3d_address(&r->t.at, (uint32_t)x, (uint32_t)y);
            unsigned n = (unsigned)(r->x1 - x);
            /* Contiguous only up to the first page or 4x4 tile boundary. */
            if (r->s.at.tiled && n > 4 - (sx & 3)) n = 4 - (sx & 3);
            if (r->t.at.tiled && n > 4 - (x & 3u)) n = 4 - (x & 3u);
            if (n > (4096 - (a & 4095)) / 4) n = (4096 - (a & 4095)) / 4;
            if (n > (4096 - (b & 4095)) / 4) n = (4096 - (b & 4095)) / 4;
            const uint8_t *src = cmu_3d_memory(g, a, 4, false);
            uint8_t *dst = src ? cmu_3d_memory(g, b, 4, true) : NULL;
            if (!dst) return false;
            for (unsigned i = 0; i < n; i++) {
                uint32_t word = cmu_3d_get(src + 4 * i, 4);
                if (r->s.format == 5) word |= 0xff000000u;
                uint8_t *p = dst + 4 * i;
                if (opacity == 255 && (word >> 24) == 255) {
                    cmu_3d_put(p, 4, word & mask);
                } else if (!word || !opacity) {
                    if (mask != ~0u) p[3] = 0;
                } else {
                    __m128 s = _mm_mul_ps(cmu_3d_bytes4(word), scale);
                    __m128 remain = _mm_sub_ps(_mm_set1_ps(1), _mm_shuffle_ps(s, s, 255));
                    __m128 d = cmu_3d_bytes4(cmu_3d_get(p, 4));
                    cmu_3d_put(p, 4, cmu_3d_pack4(_mm_add_ps(s, _mm_mul_ps(d, remain))) & mask);
                }
            }
            x += (int)n;
            g->pixels += n;
        }
    }
    return true;
}
#endif

static inline bool cmu_2r_rows(Cmu3d *g, const void *what, unsigned block)
{
    const Cmu2rRect *r = what;
    float color[4];
#ifdef __SSE2__
    if (!r->clear && !r->key && !r->mirror && r->needs && r->rop[0] == 0xcc &&
        !r->s.turn && !r->t.turn && !r->s.swizzle && !r->t.swizzle &&
        (r->s.format == 5 || r->s.format == 6) && (r->t.format == 5 || r->t.format == 6) &&
        r->factor[0] == 65536 && r->factor[1] == 65536 &&
        (cmu_3d_reg(g, 0x127c) & 1) && cmu_3d_reg(g, 0x1280) == 0x31000200 &&
        cmu_3d_reg(g, 0x12d0) == 0x100) {
        int first = r->y0 + (int)block * CMU_2R_ROWS;
        int end = first + CMU_2R_ROWS;
        return cmu_2r_over_rows(g, r, first, end < r->y1 ? end : r->y1);
    }
#endif
    for (int y = r->y0 + (int)block * CMU_2R_ROWS; y < r->y1 && y < r->y0 + (int)(block + 1) * CMU_2R_ROWS; y++) {
        uint32_t from_y = (uint32_t)(r->sy + (int)((int64_t)(r->mirror & 2 ? r->bottom - 1 - y : y - r->top) * r->factor[1] >> 16));
        for (int x = r->x0; x < r->x1; x++) {
            uint32_t from_x = (uint32_t)(r->sx + (int)((int64_t)(r->mirror & 1 ? r->right - 1 - x : x - r->left) * r->factor[0] >> 16));
            uint32_t value;
            uint8_t *p, table = r->rop[0];
            if (r->clear) {
                p = cmu_2r_at(g, &r->t, (uint32_t)x, (uint32_t)y, true);
                if (!p) {
                    return false;
                }
                cmu_3d_put(p, r->t.at.bytes, r->brush);
                g->pixels++;
                continue;
            }
            if (r->raw) {
                p = cmu_2r_at(g, &r->s, from_x, from_y, false);
                if (!p) {
                    return false;
                }
                value = cmu_3d_get(p, r->s.at.bytes);
                p = cmu_2r_at(g, &r->t, (uint32_t)x, (uint32_t)y, true);
                if (!p) {
                    return false;
                }
                cmu_3d_put(p, r->t.at.bytes, value);
                g->pixels++;
                continue;
            }
            memset(color, 0, sizeof color);
            if (r->needs && !cmu_2r_fetch(g, &r->s, from_x, from_y, false, color)) {
                return false;
            }
            if (r->key) {
                uint32_t low = cmu_3d_reg(g, 0x1218), high = cmu_3d_reg(g, 0x12dc);
                bool inside = true;
                for (unsigned i = 0; i < 4; i++) {
                    unsigned one = (unsigned)(color[i] * 255.0f + 0.5f);
                    inside &= one >= (low >> (i * 8) & 255) && one <= (high >> (i * 8) & 255);
                }
                table = r->rop[inside];
            }
            if (table == 0xaa) {
                continue;
            }
            if (table == 0xcc) {
                if (!cmu_2r_write(g, &r->t, (uint32_t)x, (uint32_t)y, color)) {
                    return false;
                }
                continue;
            }
            p = cmu_2r_at(g, &r->t, (uint32_t)x, (uint32_t)y, true);
            if (!p) {
                return false;
            }
            value = cmu_2r_mix(table, r->brush, cmu_2r_pack(&r->t, color), cmu_3d_get(p, r->t.at.bytes));
            cmu_3d_put(p, r->t.at.bytes, value);
            g->pixels++;
        }
    }
    return true;
}

static inline bool cmu_2r_draw(Cmu3d *g, const Cmu2rRect *r)
{
    unsigned blocks = (unsigned)(r->y1 - r->y0 + CMU_2R_ROWS - 1) / CMU_2R_ROWS;
    if ((r->x1 - r->x0) * (r->y1 - r->y0) >= CMU_3D_PARALLEL) {
        return cmu_3d_share(g, cmu_2r_rows, r, blocks);
    }
    for (unsigned i = 0; i < blocks; i++) {
        if (!cmu_2r_rows(g, r, i)) {
            return false;
        }
    }
    return true;
}

static inline bool cmu_2r_rect(Cmu3d *g, unsigned command, uint32_t low, uint32_t high)
{
    uint32_t tl = cmu_3d_reg(g, 0x1260), br = cmu_3d_reg(g, 0x1264);
    uint32_t origin = cmu_3d_reg(g, 0x1210), config = cmu_3d_reg(g, 0x120c);
    int left = (int16_t)low, top = (int16_t)(low >> 16), right = (int16_t)high, bottom = (int16_t)(high >> 16);
    int x0 = left, y0 = top, x1 = right, y1 = bottom;
    int width, height, sx, sy;
    uint32_t factor[2] = { 0x10000, 0x10000 };
    Cmu2rSurface s, t;
    float color[4];
    uint32_t brush, key = cmu_3d_reg(g, 0x12d4) & 3, mirror = cmu_3d_reg(g, 0x12bc) >> 16 & 3;
    uint8_t rop[2];
    bool raw, needs;
    x0 = x0 > (int)(tl & 0x7fff) ? x0 : (int)(tl & 0x7fff);
    y0 = y0 > (int)(tl >> 16 & 0x7fff) ? y0 : (int)(tl >> 16 & 0x7fff);
    x1 = x1 < (int)(br & 0x7fff) ? x1 : (int)(br & 0x7fff);
    y1 = y1 < (int)(br >> 16 & 0x7fff) ? y1 : (int)(br >> 16 & 0x7fff);
    if (!cmu_2r_modes(g, false) || !cmu_2r_surface(g, true, &t)) {
        return false;
    }
    if (t.format > 6) {
        return cmu_3d_stop(g, "2D target format", cmu_3d_reg(g, 0x1234));
    }
    if (x0 >= x1 || y0 >= y1) {
        return true;
    }
    width = x1 - x0;
    height = y1 - y0;
    if (width > CMU_2R_MAX || height > CMU_2R_MAX) {
        return cmu_3d_stop(g, "2D rectangle", high);
    }
    if (command == 0) {
        Cmu2rSurface argb = { .format = 6 };
        cmu_2r_unpack(&argb, 0, cmu_3d_reg(g, 0x12c0), color);
        {
            Cmu2rRect r = { .t = t, .x0 = x0, .y0 = y0, .x1 = x1, .y1 = y1, .clear = true,
                            .brush = cmu_2r_pack(&t, color) };
            return cmu_2r_draw(g, &r);
        }
    }
    if (!cmu_2r_surface(g, false, &s) || !cmu_2r_rop(g, false, rop)) {
        return false;
    }
    if (key && (s.format != 5 && s.format != 6)) {      /* The key is an 8888 colour. */
        return cmu_3d_stop(g, "2D colour key format", s.format);
    }
    /* The original library points a table without a source at dummy memory. */
    needs = key || ((rop[0] >> 2 ^ rop[0]) & 0x33);
    {
        Cmu2rSurface argb = { .format = 6 };
        cmu_2r_unpack(&argb, 0, cmu_3d_reg(g, 0x1254), color);
        brush = cmu_2r_pack(&t, color);
    }
    if (command == 4) {
        if (mirror) {
            return cmu_3d_stop(g, "2D mirrored stretch", cmu_3d_reg(g, 0x12bc));
        }
        factor[0] = cmu_3d_reg(g, 0x1220);
        factor[1] = cmu_3d_reg(g, 0x1224);
    }
    sx = (int16_t)origin;
    sy = (int16_t)(origin >> 16);
    if (config >> 6 & 1) {
        if (command == 4) {
            return cmu_3d_stop(g, "2D relative stretch", config);
        }
        sx += left;
        sy += top;
    }
    raw = !(cmu_3d_reg(g, 0x127c) & 1) && s.format == t.format && s.swizzle == t.swizzle && !key && rop[0] == 0xcc;
    if (needs) {
        int64_t first_x = sx + ((int64_t)(x0 - left) * factor[0] >> 16);
        int64_t first_y = sy + ((int64_t)(y0 - top) * factor[1] >> 16);
        int64_t last_x = sx + ((int64_t)(x1 - 1 - left) * factor[0] >> 16);
        int64_t last_y = sy + ((int64_t)(y1 - 1 - top) * factor[1] >> 16);
        if (first_x < 0 || first_y < 0 || last_x >= CMU_2R_MAX || last_y >= CMU_2R_MAX) {
            return cmu_3d_stop(g, "2D source rectangle", origin);
        }
        /* The walk order of an overlapping copy is unknown. */
        if (s.at.base[0] == t.at.base[0] && (s.turn || t.turn || mirror ||
            (first_x < x1 && last_x >= x0 && first_y < y1 && last_y >= y0))) {
            return cmu_3d_stop(g, "2D overlapping copy", s.at.base[0]);
        }
    }
    {
        Cmu2rRect r = { s, t, left, top, right, bottom, x0, y0, x1, y1, sx, sy, { factor[0], factor[1] },
                        brush, key, mirror, { rop[0], rop[1] }, raw, needs, false };
        return cmu_2r_draw(g, &r);
    }
}

/* One pass of the filter blit. Phase and edge rules as in cmu_filter_approx:
 * 1/32 steps, edge samples repeat, sums are exact and saturate. */
static inline bool cmu_2r_filter(Cmu3d *g, unsigned axis)
{
    uint32_t image[2] = { cmu_3d_reg(g, 0x1298), cmu_3d_reg(g, 0x129c) };
    uint32_t window[2] = { cmu_3d_reg(g, 0x12a8), cmu_3d_reg(g, 0x12ac) };
    int64_t start[2] = { (int32_t)cmu_3d_reg(g, 0x12a0), (int32_t)cmu_3d_reg(g, 0x12a4) };
    uint32_t factor = cmu_3d_reg(g, axis ? 0x1224 : 0x1220);
    int low[2] = { (int)(image[0] & 0xffff), (int)(image[0] >> 16) };
    int high[2] = { (int)(image[1] & 0xffff) - 1, (int)(image[1] >> 16) - 1 };
    int left = (int)(window[0] & 0xffff), top = (int)(window[0] >> 16);
    int right = (int)(window[1] & 0xffff), bottom = (int)(window[1] >> 16);
    Cmu2rSurface s, t;
    uint8_t rop[2];
    bool keep;
    if (axis > 1 || cmu_3d_reg(g, 0x12e4)) {
        return cmu_3d_stop(g, "2D one-pass filter", cmu_3d_reg(g, 0x12e4));
    }
    if (!cmu_2r_modes(g, true) || !cmu_2r_surface(g, true, &t) || !cmu_2r_surface(g, false, &s) || !cmu_2r_rop(g, true, rop)) {
        return false;
    }
    /* Between two passes the original library keeps a YUV picture as YUY2. */
    keep = t.format > 6;
    if (keep && (!cmu_2r_is_yuv(s.format) || cmu_3d_reg(g, 0x127c) & 1)) {
        return cmu_3d_stop(g, "2D target format", cmu_3d_reg(g, 0x1234));
    }
    if (high[0] < low[0] || high[1] < low[1] || right < left || bottom < top || high[0] >= CMU_2R_MAX ||
        high[1] >= CMU_2R_MAX || right > CMU_2R_MAX || bottom > CMU_2R_MAX) {
        return cmu_3d_stop(g, "2D filter rectangle", window[1]);
    }
    if (s.at.base[0] == t.at.base[0]) {
        return cmu_3d_stop(g, "2D filter in place", s.at.base[0]);
    }
    for (int y = top; y < bottom; y++) {
        for (int x = left; x < right; x++) {
            int64_t position = start[axis] + (int64_t)(axis ? y - top : x - left) * factor;
            int along = (int)(position >> 16), across = (int)(start[!axis] >> 16) + (axis ? x - left : y - top);
            unsigned phase = (unsigned)(position & 0xffff) >> 11;
            bool mirror = phase > 16;
            float sum[4] = {0};
            phase = mirror ? 32 - phase : phase;
            across = across < low[!axis] ? low[!axis] : across > high[!axis] ? high[!axis] : across;
            for (unsigned tap = 0; tap < 9; tap++) {
                unsigned index = phase * 9 + (mirror ? 8 - tap : tap);
                int16_t weight = (int16_t)(cmu_3d_reg(g, 0x1800 + index / 2 * 4) >> (index % 2 * 16));
                int at = along + (int)tap - 4;
                float one[4];
                if (!weight) {
                    continue;
                }
                at = at < low[axis] ? low[axis] : at > high[axis] ? high[axis] : at;
                if (!cmu_2r_fetch(g, &s, (uint32_t)(axis ? across : at), (uint32_t)(axis ? at : across), keep, one)) {
                    return false;
                }
                for (unsigned i = 0; i < 4; i++) {
                    sum[i] += one[i] * (float)weight / 16384.0f;
                }
            }
            for (unsigned i = 0; i < 4; i++) {
                sum[i] = cmu_3d_clamp(sum[i]);
            }
            if (keep) {         /* An even pixel carries U, an odd one V. */
                uint8_t *p = cmu_2r_at(g, &t, (uint32_t)x, (uint32_t)y, true);
                if (!p) {
                    return false;
                }
                p[t.format == 8] = (uint8_t)(sum[0] * 255.0f + 0.5f);
                p[t.format == 7] = (uint8_t)(sum[1 + (x & 1)] * 255.0f + 0.5f);
                g->pixels++;
                continue;
            }
            if (!cmu_2r_write(g, &t, (uint32_t)x, (uint32_t)y, sum)) {
                return false;
            }
        }
    }
    g->draws++;
    return true;
}

static inline void cmu_2r_init(Cmu3d *g, Cmu3dPage page, Cmu3dDirty dirty, Cmu3dDevice device, void *opaque)
{
    cmu_3d_init(g, page, dirty, device, opaque);
    g->state[0x12e8 / 4] = g->state[0x12ec / 4] = ~0u;
}

static inline bool cmu_2r_state(Cmu3d *g, uint32_t reg, uint32_t value)
{
    static const struct { uint16_t reg; uint8_t bit; uint32_t field; } masks[] = {
        {0x1294, 3, 3}, {0x12b0, 3, 3}, {0x12bc, 8, 7}, {0x12bc, 9, 7 << 3}, {0x12bc, 15, 3 << 12}, {0x12bc, 19, 3 << 16},
        {0x12d4, 12, 0x333}, {0x12d4, 28, 0x3330000}, {0x12d4, 31, 1 << 29},
        {0x12d8, 3, 1}, {0x12d8, 7, 1 << 4}, {0x12d8, 11, 1 << 8},
        {0x12e4, 3, 3}, {0x12e4, 8, 0xf0}, {0x12e4, 10, 1 << 9}, {0x12e4, 12, 1 << 11},
        {0x12e4, 14, 1 << 13}, {0x12e4, 19, 0x78000},
        {0x12f0, 3, 1}, {0x12f0, 7, 1 << 4}, {0x12f0, 11, 1 << 8}, {0x12f0, 15, 1 << 12},
    };
    uint32_t fields = 0, keep = 0;
    if ((reg >= 0x400 && reg <= 0x410) || reg == 0x3804) {
        return g->device(g->opaque, reg, value) || cmu_3d_stop(g, "device state", reg);
    }
    if (reg == 4 && !value) {
        return true;                /* Dummy writes to the read-only idle state. */
    }
    if (!((reg >= 0x1200 && reg <= 0x1328) || (reg >= 0x1800 && reg < 0x1a00) ||
          (reg >= 0x3400 && reg < 0x3800) || (reg == 0x3800 && value <= 1) || reg == 0x3808 ||
          reg == 0x380c || reg == 0x3810 || reg == 0x3818 || (reg == 0x1720 && !value))) {
        return cmu_3d_stop(g, "unknown 2D core state", reg);
    }
    for (unsigned i = 0; i < sizeof masks / sizeof masks[0]; i++) {
        if (masks[i].reg == reg) {
            fields |= masks[i].field;
            keep |= value >> masks[i].bit & 1 ? masks[i].field : 0;
        }
    }
    /* A kick whose start field is masked does nothing. */
    if (reg == 0x1294 && value & 8) {
        return true;
    }
    g->state[reg / 4] = fields ? (value & fields & ~keep) | (g->state[reg / 4] & keep) : value;
    return reg == 0x1294 ? cmu_2r_filter(g, value & 3) : true;
}

/* LOAD_STATE, DRAW_2D and STALL; the rest is the shared front-end control. */
static inline CmuFeResult cmu_2r_step(Cmu3d *g, CmuFe *fe, CmuFeRead read, void *opaque)
{
    uint32_t header, count;
    uint64_t bytes;
    bool good = true;
    if (fe->result != CMU_FE_RUN && fe->result != CMU_FE_WAIT) {
        return fe->result;
    }
    if ((fe->pc & 7) || (uint64_t)fe->pc + 8 > fe->limit || !read(opaque, fe->pc, &header)) {
        return fe->result = CMU_FE_BAD_FETCH;
    }
    if (header >> 27 == 1) {
        count = header >> 16 & 0x3ff;
        count = count ? count : 1024;
        bytes = ((uint64_t)count + 2) / 2 * 8;
        if (header >> 26 & 1) {
            good = cmu_3d_stop(g, "fixed point 2D state", header);
        }
        if (fe->pc + bytes > fe->limit) {
            return fe->result = CMU_FE_BAD_FETCH;
        }
        fe->header = header;
        for (uint32_t i = 0; i < count && good; i++) {
            uint32_t value;
            if (!read(opaque, fe->pc + 4 + i * 4, &value)) {
                return fe->result = CMU_FE_BAD_FETCH;
            }
            good = cmu_2r_state(g, (header & 0xffff) * 4 + i * 4, value);
        }
    } else if (header >> 27 == 4) {
        unsigned command = cmu_3d_reg(g, 0x1234) >> 12 & 15;
        count = header >> 8 & 255;
        bytes = 8 + (uint64_t)count * 8;
        if (fe->pc + bytes > fe->limit) {
            return fe->result = CMU_FE_BAD_FETCH;
        }
        fe->header = header;
        if (!count || header & 0x07ff00ff || cmu_3d_reg(g, 0x3800) != 1 ||
            (command != 0 && command != 2 && command != 4)) {
            good = cmu_3d_stop(g, "2D draw command", header | command);
        }
        for (uint32_t i = 0; i < count && good; i++) {
            uint32_t low, high;
            if (!read(opaque, fe->pc + 8 + i * 8, &low) || !read(opaque, fe->pc + 12 + i * 8, &high)) {
                return fe->result = CMU_FE_BAD_FETCH;
            }
            good = cmu_2r_rect(g, command, low, high);
        }
        g->draws += good;
    } else if (header >> 27 == 9) {
        bytes = 8;                  /* All earlier work has already completed. */
    } else {
        return cmu_fe_step(fe, read, opaque);
    }
    cmu_3d_flush(g);
    if (!good) {
        return fe->result = CMU_FE_UNSUPPORTED;
    }
    fe->pc += (uint32_t)bytes;
    fe->instructions++;
    return fe->result = CMU_FE_RUN;
}
#endif
