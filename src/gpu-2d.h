/* SPDX-License-Identifier: GPL-2.0-or-later
 * Strict CPU subset of the generic Vivante DRAW_2D engine (not VG FE2.0).
 * Reference: etnaviv rnndb/{cmdstream,state_2d}.xml. No IRQ/completion here.
 * CLEAR: ARGB8888 (PE20 color or PE10 repeated32/fullmask pattern).
 * BLIT: opaque, unscaled, same-format raw copy.
 * DEBlockSize and DEST_CONFIG bit31: Vivante MIT-style nano2D definitions,
 * https://github.com/linux4sam/nano2d/blob/1aee6694e574adccd625e87ebb37314da7f170b9/drv/inc/shared/nano2D_engine.h
 */
#ifndef CMU_GPU_2D_H
#define CMU_GPU_2D_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>

#define CMU_2D_MAX_PIXELS 65536u /* Implementation bound, not hardware limit. */
#define CMU_2D_MAX_BLOCK_BITS 8u /* Implementation bound, not hardware limit. */
typedef enum Cmu2dResult {
    CMU_2D_OK, CMU_2D_UNSUPPORTED, CMU_2D_BAD_COMMAND,
    CMU_2D_BAD_ACCESS, CMU_2D_LIMIT
} Cmu2dResult;

typedef struct Cmu2dWrite { uint32_t address, value; unsigned bytes; } Cmu2dWrite;
typedef bool (*Cmu2dRead)(void *, uint32_t, void *, size_t);
typedef bool (*Cmu2dPrepare)(void *, uint32_t, size_t);
typedef void (*Cmu2dCommit)(void *, const Cmu2dWrite *);
/* Prepare must validate writable RAM and retain a stable mapping until ALL
 * commits finish. Commit cannot fail or cause MMIO side effects. Read must
 * likewise access RAM only. An adapter using translated/aliased addresses must
 * reject physical source/destination aliases before calling this helper.
 * Every read and prepare runs before any commit: faults are transactional.
 */
typedef struct Cmu2d {
    uint32_t reg[74]; /* 0x1200..0x1324, byte offsets divided by four. */
    uint64_t written[2];
    bool pe20;
} Cmu2d;

static inline void cmu_2d_init(Cmu2d *s, bool pe20)
{
    *s = (Cmu2d){.pe20 = pe20};
    s->reg[(0x12e8 - 0x1200) / 4] = UINT32_MAX;
    s->reg[(0x12ec - 0x1200) / 4] = UINT32_MAX;
}

/* Vivante masked fields use 0=update and 1=preserve. Only data bits are
 * retained, never the write masks/reserved filler bits. The caller can then
 * reject an enabled unsupported mode at DRAW time instead of rejecting a
 * masked write that simply preserves/disables that mode.
 */
static inline uint32_t cmu_2d_masked_field(uint32_t old, uint32_t value,
                                         uint32_t field, uint32_t mask)
{
    return (value & mask) ? old : (old & ~field) | (value & field);
}

/* Unknown writes must stop the caller's command processor. Do not ignore a
 * false return and subsequently report successful END/event completion.
 */
static inline bool cmu_2d_state(Cmu2d *s, uint32_t address, uint32_t value)
{
    switch (address) {
    case 0x1200: case 0x1204: case 0x1208: case 0x120c:
    case 0x1210: case 0x1214: case 0x1228: case 0x122c:
    case 0x1230: case 0x1234: case 0x125c: case 0x1260:
    case 0x1264: case 0x1268: case 0x126c: case 0x1270:
    case 0x1274: case 0x127c: case 0x1280: case 0x12b4:
    case 0x12b8: case 0x12bc: case 0x12c0: case 0x12d0:
    case 0x12d4: case 0x12d8: case 0x12e8: case 0x12ec:
    case 0x1300: case 0x1324:
        break;
    default:
        return false;
    }
    unsigned i = (address - 0x1200) / 4;
    /* DEBlockSize holds log2(width), log2(height), each a 16-bit field.
     * Bound each exponent before retaining state. No unchecked shifts and
     * no claim that the full field range is supported by real hardware.
     */
    if (address == 0x1324 &&
        ((value & 0xffffu) > CMU_2D_MAX_BLOCK_BITS ||
         (value >> 16) > CMU_2D_MAX_BLOCK_BITS)) return false;
    if (address == 0x12bc) { /* ROT_ANGLE, independent angle/mirror masks. */
        uint32_t effective = s->reg[i] & 0x0003303fu;
        effective = cmu_2d_masked_field(effective, value, 0x00000007u, 0x00000100u);
        effective = cmu_2d_masked_field(effective, value, 0x00000038u, 0x00000200u);
        effective = cmu_2d_masked_field(effective, value, 0x00003000u, 0x00008000u);
        value = cmu_2d_masked_field(effective, value, 0x00030000u, 0x00080000u);
    } else if (address == 0x12d4) { /* PE_TRANSPARENCY grouped masks. */
        uint32_t effective = s->reg[i] & 0x23330333u;
        effective = cmu_2d_masked_field(effective, value, 0x00000333u, 0x00001000u);
        effective = cmu_2d_masked_field(effective, value, 0x03330000u, 0x10000000u);
        value = cmu_2d_masked_field(effective, value, 0x20000000u, 0x80000000u);
    } else if (address == 0x12d8) { /* PE_CONTROL YUV/UV/YUVRGB masks. */
        uint32_t effective = s->reg[i] & 0x00000111u;
        effective = cmu_2d_masked_field(effective, value, 0x00000001u, 0x00000008u);
        effective = cmu_2d_masked_field(effective, value, 0x00000010u, 0x00000080u);
        value = cmu_2d_masked_field(effective, value, 0x00000100u, 0x00000800u);
    }
    s->reg[i] = value;
    s->written[i / 64] |= UINT64_C(1) << (i % 64);
    return true;
}

static inline uint32_t cmu_2d_reg(const Cmu2d *s, unsigned address)
{ return s->reg[(address - 0x1200) / 4]; }
static inline bool cmu_2d_has(const Cmu2d *s, unsigned address)
{
    unsigned i = (address - 0x1200) / 4;
    return (s->written[i / 64] & (UINT64_C(1) << (i % 64))) != 0;
}

typedef struct Cmu2dRect {
    uint32_t left, top, right, bottom, sx, sy;
    uint64_t dlo, dhi, slo, shi;
} Cmu2dRect;

static inline bool cmu_2d_span(uint32_t base, uint32_t stride, unsigned bpp,
                              uint32_t x, uint32_t y, uint32_t w, uint32_t h,
                              uint64_t *lo, uint64_t *hi)
{
    if (!stride || (stride & ~0x3ffffu) || (stride % (8 * bpp)) ||
        (base & 3) || (uint64_t)(x + w) * bpp > stride) return false;
    *lo = (uint64_t)base + (uint64_t)y * stride + (uint64_t)x * bpp;
    *hi = (uint64_t)base + (uint64_t)(y + h - 1) * stride +
          (uint64_t)(x + w) * bpp;
    return *hi <= UINT64_C(0x100000000);
}

/* Caller must have selected PIPE_2D and fetched the whole command, including
 * its padding word, within its command-buffer bounds. `rect_words` begins
 * after that padding. COUNT=0 interpretation is deliberately unsupported;
 * observed original libGAL emitter uses literal COUNT=1 (0x20000100).
 */
static inline Cmu2dResult cmu_2d_draw(const Cmu2d *s, uint32_t header,
                                     const uint32_t *rect_words, size_t words,
                                     Cmu2dRead read, Cmu2dPrepare prepare,
                                     Cmu2dCommit commit, void *opaque)
{
    Cmu2dRect rect[255];
    unsigned count = (header >> 8) & 255, nrect = 0;
    uint64_t pixels = 0;
    uint32_t dc = cmu_2d_reg(s, 0x1234), rop = cmu_2d_reg(s, 0x125c);
    unsigned command = (dc >> 12) & 15, format = dc & 31;
    unsigned rop_type = (rop >> 20) & 3;
    unsigned bpp = format == 4 ? 2 : 4;
    bool blit = command == 2;
    uint32_t db = cmu_2d_reg(s, 0x1228), ds = cmu_2d_reg(s, 0x122c);
    uint32_t sb = cmu_2d_reg(s, 0x1200), ss = cmu_2d_reg(s, 0x1204);
    uint32_t sc = cmu_2d_reg(s, 0x120c), origin = cmu_2d_reg(s, 0x1210);
    uint32_t tl = cmu_2d_reg(s, 0x1260), br = cmu_2d_reg(s, 0x1264);
    uint32_t clear = cmu_2d_reg(s, 0x12c0);
    const unsigned required[] = {0x1228, 0x122c, 0x1234, 0x125c, 0x1260, 0x1264};
    const unsigned disabled[] = {0x126c, 0x127c, 0x1280, 0x12bc,
                                 0x12d0, 0x12d4, 0x12d8, 0x1300};
    if ((header & ~0x0000ff00u) != 0x20000000u || !count)
        return CMU_2D_UNSUPPORTED;
    if (!rect_words || words != (size_t)count * 2) return CMU_2D_BAD_COMMAND;
    if (!prepare || !commit) return CMU_2D_BAD_ACCESS;
    for (unsigned i = 0; i < sizeof required / sizeof required[0]; i++)
        if (!cmu_2d_has(s, required[i])) return CMU_2D_BAD_COMMAND;
    for (unsigned i = 0; i < sizeof disabled / sizeof disabled[0]; i++)
        if (cmu_2d_reg(s, disabled[i])) return CMU_2D_UNSUPPORTED;
    if (cmu_2d_reg(s, 0x1208) & ~0xffffu ||
        cmu_2d_reg(s, 0x1230) & ~0xffffu ||
        cmu_2d_reg(s, 0x12e8) != UINT32_MAX ||
        cmu_2d_reg(s, 0x12ec) != UINT32_MAX || (tl | br) & 0x80008000u ||
        (dc & ~0x8200f01fu) || (command != 0 && !blit) ||
        (format != 4 && format != 5 && format != 6) ||
        (rop & ~0x0030ffffu) ||
        (rop_type != 2 && !(rop_type == 3 && (rop & 255) == ((rop >> 8) & 255))))
        return CMU_2D_UNSUPPORTED;
    /* Bit31 selects MONO_LINE_V2_DISABLED, not a pixel format or tiling mode.
     * Line and mono sources remain rejected. DEBlockSize controls walker
     * blocks; this subset promises only final pixels for opaque CLEAR and
     * BIT_BLT. Source/destination overlap is rejected below, so their final
     * pixels do not depend on hardware traversal order.
     */
    /* Opaque ROP4 selects between foreground/background ROP3 truth tables.
     * Identical tables are equivalent independent of the selector. Do not
     * generalize this to unequal tables or enable transparency/masking.
     */
    if ((tl & 0x7fff) > (br & 0x7fff) || (tl >> 16) > (br >> 16))
        return CMU_2D_BAD_COMMAND;
    if (!blit) {
        /* No unverified color quantization or X-channel fill policy.
         * ROP3 constant 0/1 requests no source/pattern resource.
         */
        if (format != 6 || ((rop & 255) != 0 && (rop & 255) != 255))
            return CMU_2D_UNSUPPORTED;
        if (s->pe20) {
            if (!cmu_2d_has(s, 0x12c0)) return CMU_2D_UNSUPPORTED;
        } else {
            /* A repeated32 pattern has no ambiguous eight-byte phase for a
             * four-byte pixel. Partial masks/unlike halves stay unsupported.
             */
            if (!cmu_2d_has(s, 0x1268) || !cmu_2d_has(s, 0x1270) ||
                !cmu_2d_has(s, 0x1274) || cmu_2d_reg(s, 0x1268) != 0xff ||
                cmu_2d_reg(s, 0x1270) != cmu_2d_reg(s, 0x1274))
                return CMU_2D_UNSUPPORTED;
            clear = cmu_2d_reg(s, 0x1270);
        }
    } else {
        unsigned sf = s->pe20 ? (sc >> 24) & 31 : sc & 15;
        unsigned alternate = s->pe20 ? sc & 15 : (sc >> 24) & 31;
        /* Original libGAL programs both legacy and PE20 format fields (e.g.
         * 0x06000006 for ARGB8888). Accept a matching duplicate or zero in
         * the inactive field; conflicting encodings remain unsupported.
         */
        uint32_t allowed = 0x1f00004fu;
        const unsigned source_required[] = {0x1200, 0x1204, 0x120c, 0x1210};
        if (!read || sf != format || (alternate && alternate != format) ||
            (sc & ~allowed) || (rop & 255) != 0xcc)
            return CMU_2D_UNSUPPORTED;
        for (unsigned i = 0; i < sizeof source_required / sizeof source_required[0]; i++)
            if (!cmu_2d_has(s, source_required[i])) return CMU_2D_BAD_COMMAND;
        /* Negative relative origins need a verified signed-coordinate model. */
        if ((sc & 0x40) && (origin & 0x80008000u)) return CMU_2D_UNSUPPORTED;
    }
    for (unsigned i = 0; i < count; i++) {
        uint32_t a = rect_words[i * 2], z = rect_words[i * 2 + 1];
        uint32_t l = a & 65535, t = a >> 16, r = z & 65535, b = z >> 16;
        uint32_t ol = l, ot = t;
        if (r < l || b < t) return CMU_2D_BAD_COMMAND;
        if (l < (tl & 32767)) l = tl & 32767;
        if (t < (tl >> 16)) t = tl >> 16;
        if (r > (br & 32767)) r = br & 32767;
        if (b > (br >> 16)) b = br >> 16;
        if (l >= r || t >= b) continue;
        Cmu2dRect *q = &rect[nrect++];
        *q = (Cmu2dRect){.left = l, .top = t, .right = r, .bottom = b};
        pixels += (uint64_t)(r - l) * (b - t);
        if (pixels > CMU_2D_MAX_PIXELS) return CMU_2D_LIMIT;
        if (!cmu_2d_span(db, ds, bpp, l, t, r-l, b-t, &q->dlo, &q->dhi))
            return CMU_2D_BAD_ACCESS;
        if (blit) {
            q->sx = (origin & 65535) + ((sc & 0x40) ? l : l - ol);
            q->sy = (origin >> 16) + ((sc & 0x40) ? t : t - ot);
            if (!cmu_2d_span(sb, ss, bpp, q->sx, q->sy, r-l, b-t,
                             &q->slo, &q->shi)) return CMU_2D_BAD_ACCESS;
        }
    }
    if (blit) for (unsigned i = 0; i < nrect; i++)
        for (unsigned j = 0; j < nrect; j++)
            if (rect[i].slo < rect[j].dhi && rect[j].dlo < rect[i].shi)
                return CMU_2D_UNSUPPORTED; /* Walk order/overlap not established. */
    if (!pixels) return CMU_2D_OK;
    Cmu2dWrite *writes = malloc((size_t)pixels * sizeof *writes);
    if (!writes) return CMU_2D_LIMIT;
    size_t n = 0;
    Cmu2dResult result = CMU_2D_OK;
    for (unsigned i = 0; i < nrect && result == CMU_2D_OK; i++) {
        const Cmu2dRect *q = &rect[i];
        for (uint32_t y = q->top; y < q->bottom && result == CMU_2D_OK; y++) {
            for (uint32_t x = q->left; x < q->right; x++) {
                Cmu2dWrite *w = &writes[n++];
                w->address = (uint32_t)((uint64_t)db + (uint64_t)y*ds + (uint64_t)x*bpp);
                w->bytes = bpp;
                w->value = clear;
                if (!prepare(opaque, w->address, bpp)) {
                    result = CMU_2D_BAD_ACCESS; break;
                }
                if (blit) {
                    uint8_t bytes[4];
                    uint32_t source = (uint32_t)((uint64_t)sb +
                        (uint64_t)(q->sy+y-q->top)*ss + (uint64_t)(q->sx+x-q->left)*bpp);
                    if (!read(opaque, source, bytes, bpp)) {
                        result = CMU_2D_BAD_ACCESS; break;
                    }
                    w->value = 0;
                    for (unsigned k = 0; k < bpp; k++) w->value |= (uint32_t)bytes[k] << (k*8);
                }
            }
        }
    }
    if (result == CMU_2D_OK) for (size_t i = 0; i < n; i++) commit(opaque, &writes[i]);
    free(writes);
    return result;
}
#endif
