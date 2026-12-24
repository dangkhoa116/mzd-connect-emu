/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded H.264 (ITU-T H.264) picture decoder for the VPU model: progressive
 * 4:2:0 8 bit, I and P slices, CAVLC and CABAC, 4x4 and 8x8 transform, scaling
 * matrices, weighted prediction, several reference frames, deblocking.
 * B, SP and SI slices, interlace, slice groups, data partitions, lossless mode
 * and other sample formats are refused. Damaged data ends the picture with an
 * error; nothing is concealed.
 */
#ifndef CMU_H264_DECODER_H
#define CMU_H264_DECODER_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifndef CMU_H264_TABLES_H
#include "h264-tables.h"
#endif

enum { CMU_H264_MAX_WIDTH = 1920, CMU_H264_MAX_HEIGHT = 1088, CMU_H264_FRAMES = 18 };

typedef enum CmuH264Result {
    CMU_H264_OK = 0,
    CMU_H264_NO_PICTURE,
    CMU_H264_UNSUPPORTED,
    CMU_H264_DAMAGED,
    CMU_H264_MISSING_REFERENCE,
    CMU_H264_NO_MEMORY,
} CmuH264Result;

typedef struct CmuH264Sps {
    bool valid, gaps, cropped;
    CmuH264Result result;           /* UNSUPPORTED: named by a slice, it is refused */
    uint8_t profile, constraints, level;
    uint8_t frame_num_bits, poc_type, poc_lsb_bits, refs;
    bool delta_pic_order_always_zero;
    uint16_t width_mbs, height_mbs;
    uint16_t crop[4];               /* left, right, top, bottom in luma samples */
    uint8_t aspect_idc;
    uint16_t aspect[2];
    uint32_t units_in_tick, time_scale;
    bool fixed_rate;
    int reorder;                    /* max_num_reorder_frames, -1 if not sent */
    bool matrix;
    uint8_t scale4[6][16], scale8[2][64];   /* raster order */
} CmuH264Sps;

typedef struct CmuH264Pps {
    bool valid;
    CmuH264Result result;
    uint8_t sps;
    bool cabac, pic_order_present, weighted, deblocking_control, constrained_intra;
    bool redundant, transform8;
    uint8_t refs;
    int8_t qp, chroma_offset[2];
    uint8_t scale4[6][16], scale8[2][64];
} CmuH264Pps;

typedef struct CmuH264Frame {
    uint8_t *plane[3];              /* Strides: whole macroblocks. */
    uint8_t reference;              /* 0 no, 1 short term, 2 long term */
    bool missing;                   /* From a gap in frame_num: never predicted from. */
    int frame_num, long_index;
} CmuH264Frame;

enum { CMU_MB_NONE, CMU_MB_I4, CMU_MB_I8, CMU_MB_I16, CMU_MB_PCM, CMU_MB_P, CMU_MB_SKIP };

typedef struct CmuH264Mb {
    uint8_t kind, cbp;              /* cbp: luma bits 0-3, chroma value in bits 4-5 */
    int32_t slice;
    int8_t qp;
    int8_t chroma_offset[2], alpha, beta;
    uint8_t deblock;                /* disable_deblocking_filter_idc */
    bool transform8;
    uint8_t dc;                     /* coded DC blocks: luma, Cb, Cr */
    uint8_t chroma_mode;
    uint8_t coeffs[24];             /* coefficient count: 16 luma raster, 4 Cb, 4 Cr */
    int8_t mode[16];
    int8_t ref[4], picture[4];      /* per 8x8: index; frame, -1 for intra */
    int16_t mv[16][2];
    uint8_t mvd[16][2];
} CmuH264Mb;

typedef struct CmuH264Bits {
    const uint8_t *data;
    size_t size, bit;               /* size in bits */
    bool over;
} CmuH264Bits;

typedef struct CmuH264 {
    CmuH264Sps sps[32];
    CmuH264Pps pps[256];
    int active;                     /* sps in use, -1 none */
    int last_sps;                   /* read last, -1 none */
    unsigned width_mbs, height_mbs;
    CmuH264Frame frame[CMU_H264_FRAMES];
    uint8_t *memory;
    CmuH264Mb *mb;
    int current;                    /* frame being decoded or decoded last */
    unsigned decoded;               /* macroblocks in this picture */
    unsigned intra, skipped;
    int prev_ref_frame_num;
    bool started, idr, reference;   /* of the current picture */
    bool cut;                       /* the data ended with this picture */
    unsigned slices, slice_types;   /* bit 0 P, bit 1 I */
    CmuH264Result result;
    const char *reason;             /* first refusal in this picture */
    /* slice */
    const CmuH264Pps *p;
    bool slice_p;
    int32_t slice;
    int frame_num, qp;
    int8_t alpha, beta;
    uint8_t deblock, cabac_init;
    unsigned list_size;
    int8_t list[32];
    uint8_t log_wd[2];
    int16_t weight[32][3], offset[32][3];
    uint8_t marking_size;
    bool long_term_idr, adaptive;
    struct { uint8_t op; uint32_t a, b; } marking[34];
    int32_t level4[6][6][16], level8[2][6][64];
    /* entropy decoding */
    CmuH264Bits bits;
    uint8_t *rbsp;
    size_t rbsp_size;
    unsigned range, code;
    uint8_t state[CMU_H264_CONTEXTS];
    bool last_delta;
    int32_t block[24][16], block8[4][64], dc[3][16];
} CmuH264;

/* Raster index of each 4x4 block in decoding order, and the inverse. */
static const uint8_t cmu_h264_raster[16] = { 0, 1, 4, 5, 2, 3, 6, 7, 8, 9, 12, 13, 10, 11, 14, 15 };
static const uint8_t cmu_h264_order[16] = { 0, 1, 4, 5, 2, 3, 6, 7, 8, 9, 12, 13, 10, 11, 14, 15 };
static const uint8_t cmu_h264_zigzag4[16] = { 0, 1, 4, 8, 5, 2, 3, 6, 9, 12, 13, 10, 7, 11, 14, 15 };
static const uint8_t cmu_h264_zigzag8[64] = {
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20,
    13, 6, 7, 14, 21, 28, 35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52,
    45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63
};

static inline int cmu_h264_clip(int v, int low, int high) { return v < low ? low : v > high ? high : v; }
static inline uint8_t cmu_h264_pixel(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }

static inline void cmu_h264_fail(CmuH264 *d, CmuH264Result result, const char *reason)
{
    if (d->result == CMU_H264_OK) {
        d->result = result;
        d->reason = reason;
    }
}

/* Bits. Reading past the end gives zeros and sets over. */
static inline unsigned cmu_h264_bit(CmuH264Bits *b)
{
    unsigned v;
    if (b->bit >= b->size) {
        b->over = true;
        return 0;
    }
    v = b->data[b->bit >> 3] >> (7 - (b->bit & 7)) & 1;
    b->bit++;
    return v;
}

static inline uint32_t cmu_h264_u(CmuH264Bits *b, unsigned n)
{
    uint32_t v = 0;
    while (n--) {
        v = v << 1 | cmu_h264_bit(b);
    }
    return v;
}

static inline uint32_t cmu_h264_ue(CmuH264Bits *b)
{
    unsigned n = 0;
    while (!cmu_h264_bit(b)) {
        if (++n > 31 || b->over) {
            b->over = true;
            return 0;
        }
    }
    return (1u << n) - 1 + cmu_h264_u(b, n);
}

static inline int32_t cmu_h264_se(CmuH264Bits *b)
{
    uint32_t v = cmu_h264_ue(b);
    return v & 1 ? (int32_t)(v / 2 + 1) : -(int32_t)(v / 2);
}

/* Drops the emulation prevention bytes and the trailing bits. */
static inline CmuH264Bits cmu_h264_unescape(uint8_t *out, const uint8_t *in, size_t size)
{
    CmuH264Bits b = { out, 0, 0, false };
    size_t n = 0, zeros = 0;

    for (size_t i = 0; i < size; i++) {
        if (zeros >= 2 && in[i] == 3) {
            zeros = 0;
            continue;
        }
        zeros = in[i] ? 0 : zeros + 1;
        out[n++] = in[i];
    }
    while (n && !out[n - 1]) {
        n--;
    }
    if (n) {
        unsigned trailing = 0;
        while (!(out[n - 1] >> trailing & 1)) {
            trailing++;
        }
        b.size = n * 8 - trailing - 1;
    }
    return b;
}

/* Parameter sets */
static const uint8_t cmu_h264_default4[2][16] = {     /* zigzag order */
    { 6, 13, 13, 20, 20, 20, 28, 28, 28, 28, 32, 32, 32, 37, 37, 42 },
    { 10, 14, 14, 20, 20, 20, 24, 24, 24, 24, 27, 27, 27, 30, 30, 34 },
};
static const uint8_t cmu_h264_default8[2][64] = {
    { 6, 10, 10, 13, 11, 13, 16, 16, 16, 16, 18, 18, 18, 18, 18, 23, 23, 23, 23, 23, 23, 25, 25, 25, 25,
      25, 25, 25, 27, 27, 27, 27, 27, 27, 27, 27, 29, 29, 29, 29, 29, 29, 29, 31, 31, 31, 31, 31, 31, 33,
      33, 33, 33, 33, 36, 36, 36, 36, 38, 38, 38, 40, 40, 42 },
    { 9, 13, 13, 15, 13, 15, 17, 17, 17, 17, 19, 19, 19, 19, 19, 21, 21, 21, 21, 21, 21, 22, 22, 22, 22,
      22, 22, 22, 24, 24, 24, 24, 24, 24, 24, 24, 25, 25, 25, 25, 25, 25, 25, 27, 27, 27, 27, 27, 27, 28,
      28, 28, 28, 28, 30, 30, 30, 30, 32, 32, 32, 33, 33, 35 },
};

/* One list; false if it was not sent. */
static inline bool cmu_h264_scaling_list(CmuH264Bits *b, uint8_t *list, unsigned size, const uint8_t *standard)
{
    const uint8_t *scan = size == 16 ? cmu_h264_zigzag4 : cmu_h264_zigzag8;
    int last = 8, next = 8;

    if (!cmu_h264_bit(b)) {
        return false;
    }
    for (unsigned i = 0; i < size; i++) {
        if (next) {
            next = (last + cmu_h264_se(b)) & 255;
            if (!i && !next) {
                for (i = 0; i < size; i++) {
                    list[scan[i]] = standard[i];
                }
                return true;
            }
        }
        last = next ? next : last;
        list[scan[i]] = last;
    }
    return true;
}

/* fallback: what the first list of each kind takes when absent; NULL: standard. */
static inline void cmu_h264_scaling(CmuH264Bits *b, uint8_t s4[6][16], uint8_t s8[2][64], unsigned lists8,
                                    const CmuH264Sps *fallback)
{
    for (unsigned i = 0; i < 6; i++) {
        if (cmu_h264_scaling_list(b, s4[i], 16, cmu_h264_default4[i / 3])) {
            continue;
        }
        if (i % 3) {
            memcpy(s4[i], s4[i - 1], 16);
        } else if (fallback) {
            memcpy(s4[i], fallback->scale4[i], 16);
        } else {
            for (unsigned k = 0; k < 16; k++) {
                s4[i][cmu_h264_zigzag4[k]] = cmu_h264_default4[i / 3][k];
            }
        }
    }
    for (unsigned i = 0; i < 2; i++) {
        if (i < lists8 && cmu_h264_scaling_list(b, s8[i], 64, cmu_h264_default8[i])) {
            continue;
        }
        if (fallback) {
            memcpy(s8[i], fallback->scale8[i], 64);
        } else {
            for (unsigned k = 0; k < 64; k++) {
                s8[i][cmu_h264_zigzag8[k]] = cmu_h264_default8[i][k];
            }
        }
    }
}

static inline void cmu_h264_skip_hrd(CmuH264Bits *b)
{
    unsigned count = cmu_h264_ue(b) + 1;
    cmu_h264_u(b, 8);
    for (unsigned i = 0; i < count && i < 32; i++) {
        cmu_h264_ue(b);
        cmu_h264_ue(b);
        cmu_h264_bit(b);
    }
    cmu_h264_u(b, 20);
}

static inline void cmu_h264_vui(CmuH264Bits *b, CmuH264Sps *s)
{
    bool nal, vcl;
    if (cmu_h264_bit(b)) {
        s->aspect_idc = cmu_h264_u(b, 8);
        if (s->aspect_idc == 255) {
            s->aspect[0] = cmu_h264_u(b, 16);
            s->aspect[1] = cmu_h264_u(b, 16);
        }
    }
    if (cmu_h264_bit(b)) {
        cmu_h264_bit(b);
    }
    if (cmu_h264_bit(b)) {
        cmu_h264_u(b, 4);
        if (cmu_h264_bit(b)) {
            cmu_h264_u(b, 24);
        }
    }
    if (cmu_h264_bit(b)) {
        cmu_h264_ue(b);
        cmu_h264_ue(b);
    }
    if (cmu_h264_bit(b)) {
        s->units_in_tick = cmu_h264_u(b, 32);
        s->time_scale = cmu_h264_u(b, 32);
        s->fixed_rate = cmu_h264_bit(b);
    }
    if ((nal = cmu_h264_bit(b))) {
        cmu_h264_skip_hrd(b);
    }
    if ((vcl = cmu_h264_bit(b))) {
        cmu_h264_skip_hrd(b);
    }
    if (nal || vcl) {
        cmu_h264_bit(b);
    }
    cmu_h264_bit(b);
    if (cmu_h264_bit(b)) {
        cmu_h264_bit(b);
        for (unsigned i = 0; i < 4; i++) {
            cmu_h264_ue(b);
        }
        s->reorder = cmu_h264_ue(b);
        cmu_h264_ue(b);
    }
}

static inline void cmu_h264_parse_sps(CmuH264 *d, CmuH264Bits *b)
{
    CmuH264Sps s = { .reorder = -1 };
    uint32_t id, v, w, h;

    s.profile = cmu_h264_u(b, 8);
    s.constraints = cmu_h264_u(b, 8);
    s.level = cmu_h264_u(b, 8);
    id = cmu_h264_ue(b);
    memset(s.scale4, 16, sizeof(s.scale4));
    memset(s.scale8, 16, sizeof(s.scale8));
    if (s.profile >= 100 && s.profile != 144) {     /* High and above */
        unsigned chroma = cmu_h264_ue(b);
        bool other = chroma != 1;
        if (chroma == 3) {
            cmu_h264_bit(b);
        }
        other |= cmu_h264_ue(b) != 0;
        other |= cmu_h264_ue(b) != 0;
        other |= cmu_h264_bit(b);
        if (other) {
            s.result = CMU_H264_UNSUPPORTED;
        } else if ((s.matrix = cmu_h264_bit(b))) {
            cmu_h264_scaling(b, s.scale4, s.scale8, 2, NULL);
        }
    }
    s.frame_num_bits = (v = cmu_h264_ue(b)) + 4;
    if (v > 12) {
        b->over = true;
    }
    s.poc_type = v = cmu_h264_ue(b);
    if (v == 0) {
        s.poc_lsb_bits = (v = cmu_h264_ue(b)) + 4;
        if (v > 12) {
            b->over = true;
        }
    } else if (v == 1) {
        s.delta_pic_order_always_zero = cmu_h264_bit(b);
        cmu_h264_se(b);
        cmu_h264_se(b);
        v = cmu_h264_ue(b);
        for (unsigned i = 0; i < v && i < 255; i++) {
            cmu_h264_se(b);
        }
    } else if (v > 2) {
        b->over = true;
    }
    s.refs = (v = cmu_h264_ue(b));
    if (v > 16) {
        b->over = true;
    }
    s.gaps = cmu_h264_bit(b);
    w = cmu_h264_ue(b);
    h = cmu_h264_ue(b);
    if (!cmu_h264_bit(b)) {                          /* frame_mbs_only_flag */
        s.result = CMU_H264_UNSUPPORTED;
        cmu_h264_bit(b);
    }
    cmu_h264_bit(b);                                 /* direct_8x8_inference_flag */
    if (w >= CMU_H264_MAX_WIDTH / 16 || h >= CMU_H264_MAX_HEIGHT / 16) {
        s.result = CMU_H264_UNSUPPORTED;
    } else {
        s.width_mbs = w + 1;
        s.height_mbs = h + 1;
    }
    if (cmu_h264_bit(b)) {
        s.cropped = true;
        for (unsigned i = 0; i < 4; i++) {
            v = cmu_h264_ue(b);
            if (v > 1000) {
                b->over = true;
            }
            s.crop[i] = v * 2;
        }
        if (!s.result && (s.crop[0] + s.crop[1] >= s.width_mbs * 16 || s.crop[2] + s.crop[3] >= s.height_mbs * 16)) {
            b->over = true;
        }
    }
    if (b->over || id > 31) {
        return;
    }
    if (cmu_h264_bit(b)) {
        cmu_h264_vui(b, &s);                         /* Damage here only loses timing. */
    }
    s.valid = true;
    d->sps[id] = s;
    d->last_sps = id;
}

static inline void cmu_h264_parse_pps(CmuH264 *d, CmuH264Bits *b)
{
    CmuH264Pps p = {0};
    uint32_t id = cmu_h264_ue(b), sps = cmu_h264_ue(b), v;
    const CmuH264Sps *s;

    if (b->over || id > 255 || sps > 31 || !d->sps[sps].valid) {
        return;
    }
    s = &d->sps[sps];
    p.sps = sps;
    p.cabac = cmu_h264_bit(b);
    p.pic_order_present = cmu_h264_bit(b);
    if (cmu_h264_ue(b)) {                            /* slice groups */
        p.result = CMU_H264_UNSUPPORTED;
        p.valid = !b->over;
        if (p.valid) {
            d->pps[id] = p;
        }
        return;
    }
    p.refs = (v = cmu_h264_ue(b)) + 1;
    if (v > 31) {
        b->over = true;
    }
    cmu_h264_ue(b);
    p.weighted = cmu_h264_bit(b);
    cmu_h264_u(b, 2);
    p.qp = cmu_h264_clip(cmu_h264_se(b), -26, 25) + 26;
    cmu_h264_se(b);
    p.chroma_offset[0] = p.chroma_offset[1] = cmu_h264_clip(cmu_h264_se(b), -12, 12);
    p.deblocking_control = cmu_h264_bit(b);
    p.constrained_intra = cmu_h264_bit(b);
    p.redundant = cmu_h264_bit(b);
    memcpy(p.scale4, s->scale4, sizeof(p.scale4));
    memcpy(p.scale8, s->scale8, sizeof(p.scale8));
    if (!b->over && b->bit < b->size) {
        p.transform8 = cmu_h264_bit(b);
        if (cmu_h264_bit(b)) {
            cmu_h264_scaling(b, p.scale4, p.scale8, p.transform8 ? 2 : 0, s->matrix ? s : NULL);
        }
        p.chroma_offset[1] = cmu_h264_clip(cmu_h264_se(b), -12, 12);
    }
    p.valid = !b->over;
    if (p.valid) {
        d->pps[id] = p;
    }
}

/* Frame store */
static inline void cmu_h264_release(CmuH264 *d)
{
    free(d->memory);
    free(d->mb);
    free(d->rbsp);
    d->memory = NULL;
    d->mb = NULL;
    d->rbsp = NULL;
    d->rbsp_size = 0;
}

static inline void cmu_h264_reset(CmuH264 *d)
{
    cmu_h264_release(d);
    memset(d, 0, sizeof(*d));
    d->active = d->current = d->last_sps = -1;
}

static inline bool cmu_h264_activate(CmuH264 *d, int id)
{
    const CmuH264Sps *s = &d->sps[id];
    size_t luma = (size_t)s->width_mbs * s->height_mbs * 256;

    if (d->active < 0 || d->width_mbs != s->width_mbs || d->height_mbs != s->height_mbs) {
        free(d->memory);
        free(d->mb);
        d->memory = calloc(CMU_H264_FRAMES, luma * 3 / 2);
        d->mb = calloc(s->width_mbs * s->height_mbs, sizeof(*d->mb));
        if (!d->memory || !d->mb) {
            d->active = -1;
            cmu_h264_fail(d, CMU_H264_NO_MEMORY, "memory");
            return false;
        }
        d->width_mbs = s->width_mbs;
        d->height_mbs = s->height_mbs;
        for (unsigned i = 0; i < CMU_H264_FRAMES; i++) {
            uint8_t *p = d->memory + i * (luma * 3 / 2);
            d->frame[i] = (CmuH264Frame){ .plane = { p, p + luma, p + luma + luma / 4 } };
        }
    }
    for (unsigned i = 0; i < CMU_H264_FRAMES; i++) {
        d->frame[i].reference = 0;
    }
    d->active = id;
    d->current = -1;
    return true;
}

/* A frame no reference uses and that was not decoded last. */
static inline int cmu_h264_free_frame(CmuH264 *d)
{
    for (int i = 0; i < CMU_H264_FRAMES; i++) {
        if (!d->frame[i].reference && i != d->current) {
            return i;
        }
    }
    return -1;
}

/* FrameNumWrap relative to the current frame. */
static inline int cmu_h264_wrap(const CmuH264 *d, const CmuH264Frame *f)
{
    return f->frame_num > d->frame_num ? f->frame_num - (1 << d->sps[d->active].frame_num_bits) : f->frame_num;
}

static inline void cmu_h264_sliding_window(CmuH264 *d)
{
    unsigned count = 0, limit = d->sps[d->active].refs ? d->sps[d->active].refs : 1;
    int oldest = -1;

    for (int i = 0; i < CMU_H264_FRAMES; i++) {
        const CmuH264Frame *f = &d->frame[i];
        if (!f->reference || i == d->current) {
            continue;
        }
        count++;
        if (f->reference == 1 && (oldest < 0 || cmu_h264_wrap(d, f) < cmu_h264_wrap(d, &d->frame[oldest]))) {
            oldest = i;
        }
    }
    if (count >= limit && oldest >= 0) {
        d->frame[oldest].reference = 0;
    }
}

static inline void cmu_h264_drop_long(CmuH264 *d, int index)
{
    for (int i = 0; i < CMU_H264_FRAMES; i++) {
        if (d->frame[i].reference == 2 && d->frame[i].long_index == index) {
            d->frame[i].reference = 0;
        }
    }
}

static inline CmuH264Frame *cmu_h264_short(CmuH264 *d, int number)
{
    for (int i = 0; i < CMU_H264_FRAMES; i++) {
        if (d->frame[i].reference == 1 && i != d->current && cmu_h264_wrap(d, &d->frame[i]) == number) {
            return &d->frame[i];
        }
    }
    return NULL;
}

/* Marking after a reference picture (8.2.5). */
static inline void cmu_h264_mark(CmuH264 *d)
{
    CmuH264Frame *f = &d->frame[d->current], *other;

    f->reference = 1;
    f->frame_num = d->frame_num;
    d->prev_ref_frame_num = d->frame_num;
    if (d->idr) {
        if (d->long_term_idr) {
            f->reference = 2;
            f->long_index = 0;
        }
        return;
    }
    if (!d->adaptive) {
        cmu_h264_sliding_window(d);
        return;
    }
    for (unsigned i = 0; i < d->marking_size; i++) {
        uint32_t a = d->marking[i].a, b = d->marking[i].b;
        switch (d->marking[i].op) {
        case 1:
            if ((other = cmu_h264_short(d, d->frame_num - (int)a - 1))) {
                other->reference = 0;
            }
            break;
        case 2:
            cmu_h264_drop_long(d, a);
            break;
        case 3:
            if ((other = cmu_h264_short(d, d->frame_num - (int)a - 1))) {
                cmu_h264_drop_long(d, b);
                other->reference = 2;
                other->long_index = b;
            }
            break;
        case 4:
            for (int k = 0; k < CMU_H264_FRAMES; k++) {
                if (d->frame[k].reference == 2 && d->frame[k].long_index >= (int)a) {
                    d->frame[k].reference = 0;
                }
            }
            break;
        case 5:
            for (int k = 0; k < CMU_H264_FRAMES; k++) {
                if (k != d->current) {
                    d->frame[k].reference = 0;
                }
            }
            f->frame_num = d->prev_ref_frame_num = 0;
            break;
        case 6:
            cmu_h264_drop_long(d, a);
            f->reference = 2;
            f->long_index = a;
            break;
        }
    }
}

static inline bool cmu_h264_first_list(CmuH264 *d)
{
    unsigned n = 0, shorts;

    memset(d->list, -1, sizeof(d->list));
    for (int i = 0; i < CMU_H264_FRAMES; i++) {
        if (d->frame[i].reference == 1 && i != d->current && n < 32) {
            unsigned k = n++;
            for (; k && cmu_h264_wrap(d, &d->frame[d->list[k - 1]]) < cmu_h264_wrap(d, &d->frame[i]); k--) {
                d->list[k] = d->list[k - 1];
            }
            d->list[k] = i;
        }
    }
    shorts = n;
    for (int i = 0; i < CMU_H264_FRAMES; i++) {
        if (d->frame[i].reference == 2 && i != d->current && n < 32) {
            unsigned k = n++;
            for (; k > shorts && d->frame[d->list[k - 1]].long_index > d->frame[i].long_index; k--) {
                d->list[k] = d->list[k - 1];
            }
            d->list[k] = i;
        }
    }
    for (unsigned i = d->list_size; i < 32; i++) {
        d->list[i] = -1;
    }
    return true;
}

static inline void cmu_h264_modify_list(CmuH264 *d, CmuH264Bits *b)
{
    int limit = 1 << d->sps[d->active].frame_num_bits, predicted = d->frame_num;
    unsigned index = 0;

    for (;;) {
        uint32_t op = cmu_h264_ue(b), v;
        int found = -1;
        if (op == 3 || b->over) {
            return;
        }
        v = cmu_h264_ue(b);
        if (op > 2 || index >= d->list_size || v >= (uint32_t)limit) {
            b->over = true;
            return;
        }
        if (op < 2) {
            int number;
            predicted += op ? (int)v + 1 : -(int)v - 1;
            predicted = (predicted + limit) % limit;
            number = predicted > d->frame_num ? predicted - limit : predicted;
            for (int i = 0; i < CMU_H264_FRAMES; i++) {
                if (d->frame[i].reference == 1 && i != d->current && cmu_h264_wrap(d, &d->frame[i]) == number) {
                    found = i;
                }
            }
        } else {
            for (int i = 0; i < CMU_H264_FRAMES; i++) {
                if (d->frame[i].reference == 2 && i != d->current && d->frame[i].long_index == (int)v) {
                    found = i;
                }
            }
        }
        if (found < 0) {
            cmu_h264_fail(d, CMU_H264_MISSING_REFERENCE, "reference list");
            return;
        }
        {
            int8_t old[33];
            unsigned to = index + 1;
            memcpy(old, d->list, 32);
            old[32] = -1;
            d->list[index] = found;
            for (unsigned from = index; from < 32 && to < 32; from++) {
                if (old[from] != found) {
                    d->list[to++] = old[from];
                }
            }
            for (unsigned i = d->list_size; i < 32; i++) {
                d->list[i] = -1;
            }
        }
        index++;
    }
}

static inline void cmu_h264_levels(CmuH264 *d)
{
    static const uint8_t norm4[6][3] = { {10, 16, 13}, {11, 18, 14}, {13, 20, 16}, {14, 23, 18}, {16, 25, 20}, {18, 29, 23} };
    static const uint8_t norm8[6][6] = {
        {20, 18, 32, 19, 25, 24}, {22, 19, 35, 21, 28, 26}, {26, 23, 42, 24, 33, 31},
        {28, 25, 45, 26, 35, 33}, {32, 28, 51, 30, 40, 38}, {36, 32, 58, 34, 46, 43}
    };
    for (unsigned q = 0; q < 6; q++) {
        for (unsigned i = 0; i < 16; i++) {
            unsigned x = i & 3, y = i >> 2;
            unsigned k = !(x & 1) && !(y & 1) ? 0 : (x & 1) && (y & 1) ? 1 : 2;
            for (unsigned l = 0; l < 6; l++) {
                d->level4[l][q][i] = d->p->scale4[l][i] * norm4[q][k];
            }
        }
        for (unsigned i = 0; i < 64; i++) {
            unsigned x = i & 7, y = i >> 3, k;
            if (!(x & 3) && !(y & 3)) {
                k = 0;
            } else if ((x & 1) && (y & 1)) {
                k = 1;
            } else if ((x & 3) == 2 && (y & 3) == 2) {
                k = 2;
            } else if ((!(x & 3) && (y & 1)) || ((x & 1) && !(y & 3))) {
                k = 3;
            } else if ((!(x & 3) && (y & 3) == 2) || ((x & 3) == 2 && !(y & 3))) {
                k = 4;
            } else {
                k = 5;
            }
            for (unsigned l = 0; l < 2; l++) {
                d->level8[l][q][i] = d->p->scale8[l][i] * norm8[q][k];
            }
        }
    }
}

/* CABAC engine (9.3) */
static inline void cmu_h264_cabac_engine(CmuH264 *d)
{
    d->range = 510;
    d->code = cmu_h264_u(&d->bits, 9);
}

static inline void cmu_h264_cabac_start(CmuH264 *d)
{
    const int8_t *t = cmu_h264_context_init[d->slice_p ? 1 + d->cabac_init : 0];

    while (d->bits.bit & 7) {
        cmu_h264_bit(&d->bits);
    }
    for (unsigned i = 0; i < CMU_H264_CONTEXTS; i++) {
        int s = cmu_h264_clip(((t[2 * i] * d->qp) >> 4) + t[2 * i + 1], 1, 126);
        d->state[i] = s <= 63 ? (63 - s) << 1 : (s - 64) << 1 | 1;
    }
    cmu_h264_cabac_engine(d);
    d->last_delta = false;
}

static inline void cmu_h264_renorm(CmuH264 *d)
{
    while (d->range < 256) {
        d->range <<= 1;
        d->code = d->code << 1 | cmu_h264_bit(&d->bits);
    }
}

static inline unsigned cmu_h264_ae(CmuH264 *d, unsigned context)
{
    static const uint8_t less[64] = {
        0, 0, 1, 2, 2, 4, 4, 5, 6, 7, 8, 9, 9, 11, 11, 12, 13, 13, 15, 15, 16, 16, 18, 18, 19, 19, 21, 21, 22, 22,
        23, 24, 24, 25, 26, 26, 27, 27, 28, 29, 29, 30, 30, 30, 31, 32, 32, 33, 33, 33, 34, 34, 35, 35, 35, 36,
        36, 36, 37, 37, 37, 38, 38, 63
    };
    uint8_t *s = &d->state[context >= 399 ? context - CMU_H264_CONTEXT_GAP : context];
    unsigned p = *s >> 1, bit = *s & 1, lps = cmu_h264_range_lps[p][d->range >> 6 & 3];

    d->range -= lps;
    if (d->code >= d->range) {
        d->code -= d->range;
        d->range = lps;
        *s = less[p] << 1 | (p ? bit : !bit);
        bit = !bit;
    } else if (p < 62) {
        *s += 2;
    }
    cmu_h264_renorm(d);
    return bit;
}

static inline unsigned cmu_h264_bypass(CmuH264 *d)
{
    d->code = d->code << 1 | cmu_h264_bit(&d->bits);
    if (d->code >= d->range) {
        d->code -= d->range;
        return 1;
    }
    return 0;
}

static inline unsigned cmu_h264_terminate(CmuH264 *d)
{
    d->range -= 2;
    if (d->code >= d->range) {
        return 1;
    }
    cmu_h264_renorm(d);
    return 0;
}

/* Neighbours. Same slice only; NULL if not available. */
static inline CmuH264Mb *cmu_h264_near(CmuH264 *d, unsigned address, int dx, int dy)
{
    int x = (int)(address % d->width_mbs) + dx, y = (int)(address / d->width_mbs) + dy;
    CmuH264Mb *m;
    if (x < 0 || y < 0 || x >= (int)d->width_mbs) {
        return NULL;
    }
    m = &d->mb[y * d->width_mbs + x];
    return m->slice == d->slice && m->kind ? m : NULL;
}

/* Macroblock and 4x4 raster index holding block (x, y), -1 <= x, y; x up to 4. */
static inline CmuH264Mb *cmu_h264_block(CmuH264 *d, unsigned address, int x, int y, unsigned *index)
{
    CmuH264Mb *m = &d->mb[address];
    *index = (y & 3) * 4 + (x & 3);
    if (x < 0 || y < 0 || x > 3) {
        if (x > 3 && y >= 0) {
            return NULL;
        }
        m = cmu_h264_near(d, address, x < 0 ? -1 : x > 3 ? 1 : 0, y < 0 ? -1 : 0);
    }
    return m;
}

static inline bool cmu_h264_is_intra(const CmuH264Mb *m) { return m->kind >= CMU_MB_I4 && m->kind <= CMU_MB_PCM; }

/* Residual blocks. kind: 0 I16 DC, 1 I16 AC, 2 luma 4x4, 3 chroma DC, 4 chroma AC, 5 luma 8x8.
 * out gets levels in scan order, from position first. Returns the coefficient count. */
static inline unsigned cmu_h264_cabac_block(CmuH264 *d, unsigned kind, int coded, int32_t *out, unsigned size)
{
    static const uint8_t cbf[5] = { 85, 89, 93, 97, 101 };
    static const uint16_t map[6] = { 105, 120, 134, 149, 152, 402 }, last[6] = { 166, 181, 195, 210, 213, 417 };
    static const uint16_t magnitude[6] = { 227, 237, 247, 257, 266, 426 };
    static const uint8_t map8[63] = {
        0, 1, 2, 3, 4, 5, 5, 4, 4, 3, 3, 4, 4, 4, 5, 5, 4, 4, 4, 4, 3, 3, 6, 7, 7, 7, 8, 9, 10, 9, 8, 7,
        7, 6, 11, 12, 13, 11, 6, 7, 8, 9, 14, 10, 9, 8, 6, 11, 12, 13, 11, 6, 9, 14, 10, 9, 11, 12, 13, 11,
        14, 10, 12
    };
    static const uint8_t last8[63] = {
        0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2, 2,
        3, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 5, 5, 5, 5, 6, 6, 6, 6, 7, 7, 7, 7, 8, 8, 8
    };
    uint8_t position[64];
    unsigned n = 0, i, above = 0, ones = 0;

    if (kind != 5 && !cmu_h264_ae(d, cbf[kind] + coded)) {
        return 0;
    }
    for (i = 0; i < size - 1; i++) {
        unsigned a = kind == 5 ? map8[i] : kind == 3 ? (i < 2 ? i : 2) : i;
        unsigned b = kind == 5 ? last8[i] : a;
        if (cmu_h264_ae(d, map[kind] + a)) {
            position[n++] = i;
            if (cmu_h264_ae(d, last[kind] + b)) {
                break;
            }
        }
    }
    if (i == size - 1) {
        position[n++] = i;
    }
    for (i = n; i--;) {
        unsigned value = 1, limit = 4 - (kind == 3);
        if (cmu_h264_ae(d, magnitude[kind] + (above ? 0 : ones < 3 ? 1 + ones : 4))) {
            unsigned context = magnitude[kind] + 5 + (above < limit ? above : limit);
            value = 2;
            while (value < 15 && cmu_h264_ae(d, context)) {
                value++;
            }
            if (value == 15) {
                unsigned k = 0;
                while (cmu_h264_bypass(d)) {
                    value += 1u << k;
                    if (++k > 20) {
                        d->bits.over = true;
                        return 0;
                    }
                }
                while (k--) {
                    value += cmu_h264_bypass(d) << k;
                }
            }
            above++;
        } else {
            ones++;
        }
        out[position[i]] = cmu_h264_bypass(d) ? -(int32_t)value : (int32_t)value;
    }
    return n;
}

static inline int cmu_h264_code(CmuH264Bits *b, const uint8_t *len, const uint8_t *code, unsigned count)
{
    uint32_t v = 0;
    for (unsigned n = 1; n <= 16; n++) {
        v = v << 1 | cmu_h264_bit(b);
        for (unsigned i = 0; i < count; i++) {
            if (len[i] == n && code[i] == v) {
                return i;
            }
        }
    }
    b->over = true;
    return 0;
}

/* near: predicted coefficient count, -1 for chroma DC. */
static inline unsigned cmu_h264_cavlc_block(CmuH264 *d, int near, int32_t *out, unsigned size)
{
    CmuH264Bits *b = &d->bits;
    int32_t level[16];
    unsigned table = near < 2 ? 0 : near < 4 ? 1 : near < 8 ? 2 : 3;
    unsigned token, total, ones, suffix, zeros = 0, at;

    token = near < 0 ? cmu_h264_code(b, cmu_h264_chroma_token_len, cmu_h264_chroma_token_bits, 20)
                     : cmu_h264_code(b, cmu_h264_coeff_token_len + 68 * table, cmu_h264_coeff_token_bits + 68 * table, 68);
    total = token >> 2;
    ones = token & 3;
    if (!total) {
        return 0;
    }
    if (total > size) {
        b->over = true;
        return 0;
    }
    suffix = total > 10 && ones < 3;
    for (unsigned i = 0; i < total; i++) {
        if (i < ones) {
            level[i] = cmu_h264_bit(b) ? -1 : 1;
        } else {
            unsigned prefix = 0, code, bits;
            while (!cmu_h264_bit(b)) {
                if (++prefix > 25 || b->over) {
                    b->over = true;
                    return 0;
                }
            }
            bits = prefix == 14 && !suffix ? 4 : prefix >= 15 ? prefix - 3 : suffix;
            code = ((prefix < 15 ? prefix : 15) << suffix) + cmu_h264_u(b, bits);
            code += prefix >= 15 && !suffix ? 15 : 0;
            code += prefix >= 16 ? (1u << (prefix - 3)) - 4096 : 0;
            code += i == ones && ones < 3 ? 2 : 0;
            level[i] = code & 1 ? -(int32_t)(code / 2) - 1 : (int32_t)(code / 2) + 1;
            suffix += !suffix;
            if (suffix < 6 && abs(level[i]) > 3 << (suffix - 1)) {
                suffix++;
            }
        }
    }
    if (total < size) {
        zeros = near < 0 ? cmu_h264_code(b, cmu_h264_chroma_zeros_len + 4 * (total - 1), cmu_h264_chroma_zeros_bits + 4 * (total - 1), 4)
                         : cmu_h264_code(b, cmu_h264_zeros_len + 16 * (total - 1), cmu_h264_zeros_bits + 16 * (total - 1), 16);
    }
    at = total - 1 + zeros;
    if (at >= size) {
        b->over = true;
        return 0;
    }
    for (unsigned i = 0; i < total; i++) {
        out[at] = level[i];
        if (i + 1 < total) {
            unsigned run = 0;
            if (zeros) {
                unsigned row = (zeros < 7 ? zeros : 7) - 1;
                run = cmu_h264_code(b, cmu_h264_run_len + 16 * row, cmu_h264_run_bits + 16 * row, 16);
                if (run > zeros) {
                    b->over = true;
                    return 0;
                }
                zeros -= run;
            }
            at -= run + 1;
        }
    }
    return total;
}

/* Coded flag or count of the block left of or above luma/chroma block (x, y). */
static inline int cmu_h264_count(CmuH264 *d, unsigned address, unsigned plane, int x, int y, bool flag)
{
    unsigned index;
    CmuH264Mb *m;

    if (plane) {
        m = x < 0 || y < 0 ? cmu_h264_near(d, address, x < 0 ? -1 : 0, y < 0 ? -1 : 0) : &d->mb[address];
        index = 12 + 4 * plane + (y & 1) * 2 + (x & 1);
    } else {
        m = cmu_h264_block(d, address, x, y, &index);
    }
    if (!m) {
        return flag ? cmu_h264_is_intra(&d->mb[address]) : -1;
    }
    return flag ? m->coeffs[index] != 0 : m->coeffs[index];
}

static inline unsigned cmu_h264_coeffs(CmuH264 *d, unsigned address, unsigned kind, unsigned plane, int x, int y,
                                       int32_t *out, unsigned size)
{
    int a, b;
    if (d->p->cabac) {
        a = cmu_h264_count(d, address, plane, x - 1, y, true);
        b = cmu_h264_count(d, address, plane, x, y - 1, true);
        return cmu_h264_cabac_block(d, kind, a + 2 * b, out, size);
    }
    a = cmu_h264_count(d, address, plane, x - 1, y, false);
    b = cmu_h264_count(d, address, plane, x, y - 1, false);
    return cmu_h264_cavlc_block(d, a >= 0 && b >= 0 ? (a + b + 1) >> 1 : a >= 0 ? a : b >= 0 ? b : 0, out, size);
}

static inline unsigned cmu_h264_dc_block(CmuH264 *d, unsigned address, unsigned plane, int32_t *out)
{
    CmuH264Mb *m = &d->mb[address], *a, *b;
    unsigned n, coded, intra = cmu_h264_is_intra(m);

    if (!d->p->cabac) {
        if (plane) {
            return cmu_h264_cavlc_block(d, -1, out, 4);
        }
        return cmu_h264_coeffs(d, address, 0, 0, 0, 0, out, 16);
    }
    a = cmu_h264_near(d, address, -1, 0);
    b = cmu_h264_near(d, address, 0, -1);
    coded = (a ? a->dc >> plane & 1 : intra) + 2 * (b ? b->dc >> plane & 1 : intra);
    n = cmu_h264_cabac_block(d, plane ? 3 : 0, coded, out, plane ? 4 : 16);
    m->dc |= (n != 0) << plane;
    return n;
}

static inline void cmu_h264_residual(CmuH264 *d, unsigned address)
{
    CmuH264Mb *m = &d->mb[address];

    memset(d->block, 0, sizeof(d->block));
    memset(d->block8, 0, sizeof(d->block8));
    memset(d->dc, 0, sizeof(d->dc));
    if (m->kind == CMU_MB_I16) {
        cmu_h264_dc_block(d, address, 0, d->dc[0]);
    }
    for (unsigned i = 0; i < 16 && !d->bits.over; i++) {
        unsigned r = cmu_h264_raster[i], x = r & 3, y = r >> 2, part = i >> 2;
        if (!(m->cbp >> part & 1)) {
            continue;
        }
        if (m->kind == CMU_MB_I16) {
            m->coeffs[r] = cmu_h264_coeffs(d, address, 1, 0, x, y, d->block[r] + 1, 15);
        } else if (!m->transform8) {
            m->coeffs[r] = cmu_h264_coeffs(d, address, 2, 0, x, y, d->block[r], 16);
        } else if (d->p->cabac) {
            if (!(i & 3)) {
                unsigned n = cmu_h264_cabac_block(d, 5, 0, d->block8[part], 64);
                m->coeffs[r] = m->coeffs[r + 1] = m->coeffs[r + 4] = m->coeffs[r + 5] = n > 16 ? 16 : n;
            }
        } else {
            int32_t v[16] = {0};
            m->coeffs[r] = cmu_h264_coeffs(d, address, 2, 0, x, y, v, 16);
            for (unsigned k = 0; k < 16; k++) {
                d->block8[part][4 * k + (i & 3)] = v[k];
            }
        }
    }
    if (m->cbp >> 4) {
        cmu_h264_dc_block(d, address, 1, d->dc[1]);
        cmu_h264_dc_block(d, address, 2, d->dc[2]);
    }
    if (m->cbp >> 4 == 2) {
        for (unsigned i = 0; i < 8 && !d->bits.over; i++) {
            m->coeffs[16 + i] = cmu_h264_coeffs(d, address, 4, 1 + i / 4, i & 1, i >> 1 & 1, d->block[16 + i] + 1, 15);
        }
    }
}

/* level * scale * 2^(qp / 6 - base), rounded. The clip is wider than the range a
 * valid stream may use and keeps damaged ones from overflowing. */
static inline int32_t cmu_h264_scale(int32_t level, int32_t scale, unsigned qp, unsigned base)
{
    int64_t v = (int64_t)level * scale;
    unsigned s = qp / 6;
    v = s >= base ? v * (1 << (s - base)) : (v + (1 << (base - 1 - s))) >> (base - s);
    return v > 1 << 20 ? 1 << 20 : v < -(1 << 20) ? -(1 << 20) : (int32_t)v;
}

/* Transforms: scan order in, added to the picture. */
static inline void cmu_h264_add4(uint8_t *p, unsigned stride, const int32_t *level, const int32_t *scale, unsigned qp,
                                 bool dc_ready)
{
    int32_t c[16], t[16];

    for (unsigned i = 0; i < 16; i++) {
        unsigned r = cmu_h264_zigzag4[i];
        c[r] = i == 0 && dc_ready ? level[0] : cmu_h264_scale(level[i], scale[r], qp, 4);
    }
    for (unsigned i = 0; i < 4; i++) {
        const int32_t *r = c + 4 * i;
        int32_t e = r[0] + r[2], f = r[0] - r[2], g = (r[1] >> 1) - r[3], h = r[1] + (r[3] >> 1);
        t[4 * i] = e + h;
        t[4 * i + 1] = f + g;
        t[4 * i + 2] = f - g;
        t[4 * i + 3] = e - h;
    }
    for (unsigned x = 0; x < 4; x++) {
        int32_t e = t[x] + t[8 + x], f = t[x] - t[8 + x], g = (t[4 + x] >> 1) - t[12 + x], h = t[4 + x] + (t[12 + x] >> 1);
        int32_t v[4] = { e + h, f + g, f - g, e - h };
        for (unsigned y = 0; y < 4; y++) {
            p[y * stride + x] = cmu_h264_pixel(p[y * stride + x] + ((v[y] + 32) >> 6));
        }
    }
}

static inline void cmu_h264_line8(const int32_t *in, unsigned step, int32_t out[8])
{
    int32_t a = in[0] + in[4 * step], b = in[0] - in[4 * step];
    int32_t c = (in[2 * step] >> 1) - in[6 * step], e = in[2 * step] + (in[6 * step] >> 1);
    int32_t o1 = -in[3 * step] + in[5 * step] - in[7 * step] - (in[7 * step] >> 1);
    int32_t o3 = in[step] + in[7 * step] - in[3 * step] - (in[3 * step] >> 1);
    int32_t o5 = -in[step] + in[7 * step] + in[5 * step] + (in[5 * step] >> 1);
    int32_t o7 = in[3 * step] + in[5 * step] + in[step] + (in[step] >> 1);
    int32_t e0 = a + e, e2 = b + c, e4 = b - c, e6 = a - e;
    int32_t f1 = o1 + (o7 >> 2), f3 = o3 + (o5 >> 2), f5 = (o3 >> 2) - o5, f7 = o7 - (o1 >> 2);
    out[0] = e0 + f7;
    out[1] = e2 + f5;
    out[2] = e4 + f3;
    out[3] = e6 + f1;
    out[4] = e6 - f1;
    out[5] = e4 - f3;
    out[6] = e2 - f5;
    out[7] = e0 - f7;
}

static inline void cmu_h264_add8(uint8_t *p, unsigned stride, const int32_t *level, const int32_t *scale, unsigned qp)
{
    int32_t c[64], t[64], v[8];

    for (unsigned i = 0; i < 64; i++) {
        unsigned r = cmu_h264_zigzag8[i];
        c[r] = cmu_h264_scale(level[i], scale[r], qp, 6);
    }
    for (unsigned y = 0; y < 8; y++) {
        cmu_h264_line8(c + 8 * y, 1, t + 8 * y);
    }
    for (unsigned x = 0; x < 8; x++) {
        cmu_h264_line8(t + x, 8, v);
        for (unsigned y = 0; y < 8; y++) {
            p[y * stride + x] = cmu_h264_pixel(p[y * stride + x] + ((v[y] + 32) >> 6));
        }
    }
}

static inline unsigned cmu_h264_chroma_qp(int qp, int offset)
{
    static const uint8_t high[22] = { 29, 30, 31, 32, 32, 33, 34, 34, 35, 35, 36, 36, 37, 37, 37, 38, 38, 38, 39, 39, 39, 39 };
    int v = cmu_h264_clip(qp + offset, 0, 51);
    return v < 30 ? v : high[v - 30];
}

/* Intra prediction. Samples of macroblocks outside the slice, or predicted from
 * other pictures under constrained_intra_pred, do not count. */
static inline bool cmu_h264_intra_ok(CmuH264 *d, unsigned address, int dx, int dy)
{
    CmuH264Mb *m = cmu_h264_near(d, address, dx, dy);
    return m && (!d->p->constrained_intra || cmu_h264_is_intra(m));
}

/* Edge samples e: e[0] is the corner, e[1...] to the right, e[-1...] down. */
static inline void cmu_h264_directional(uint8_t *p, unsigned stride, unsigned mode, unsigned n, const uint8_t *e,
                                        bool left, bool above)
{
    const uint8_t *t = e + 1;
#define L(i) e[-1 - (int)(i)]
#define F3(a, b, c) (((a) + 2 * (b) + (c) + 2) >> 2)
#define F2(a, b) (((a) + (b) + 1) >> 1)
    for (int y = 0; y < (int)n; y++) {
        for (int x = 0; x < (int)n; x++) {
            int v = 0, z;
            switch (mode) {
            case 0:
                v = t[x];
                break;
            case 1:
                v = L(y);
                break;
            case 2:
                if (x || y) {
                    v = p[0];
                } else if (left || above) {
                    for (unsigned i = 0; i < n; i++) {
                        v += (above ? t[i] : 0) + (left ? L(i) : 0);
                    }
                    v = left && above ? (v + (int)n) / (2 * (int)n) : (v + (int)n / 2) / (int)n;
                } else {
                    v = 128;
                }
                break;
            case 3:
                z = x + y;
                v = z == 2 * (int)n - 2 ? F3(t[z], t[z + 1], t[z + 1]) : F3(t[z], t[z + 1], t[z + 2]);
                break;
            case 4:
                z = x - y;
                v = F3(e[z - 1], e[z], e[z + 1]);
                break;
            case 5:
                z = 2 * x - y;
                v = z >= 0 ? (z & 1 ? F3(e[x - (y >> 1) - 1], e[x - (y >> 1)], e[x - (y >> 1) + 1])
                                    : F2(e[x - (y >> 1)], e[x - (y >> 1) + 1]))
                  : z == -1 ? F3(L(0), e[0], t[0]) : F3(e[-(y - 2 * x)], e[-(y - 2 * x) + 1], e[-(y - 2 * x) + 2]);
                break;
            case 6:
                z = 2 * y - x;
                v = z >= 0 ? (z & 1 ? F3(e[-(y - (x >> 1)) + 1], e[-(y - (x >> 1))], e[-(y - (x >> 1)) - 1])
                                    : F2(e[-(y - (x >> 1))], e[-(y - (x >> 1)) - 1]))
                  : z == -1 ? F3(L(0), e[0], t[0]) : F3(e[x - 2 * y], e[x - 2 * y - 1], e[x - 2 * y - 2]);
                break;
            case 7:
                z = x + (y >> 1);
                v = y & 1 ? F3(t[z], t[z + 1], t[z + 2]) : F2(t[z], t[z + 1]);
                break;
            default:
                z = x + 2 * y;
                if (z > 2 * (int)n - 3) {
                    v = L(n - 1);
                } else if (z == 2 * (int)n - 3) {
                    v = F3(L(n - 2), L(n - 1), L(n - 1));
                } else {
                    z = y + (x >> 1);
                    v = x & 1 ? F3(L(z), L(z + 1), L(z + 2)) : F2(L(z), L(z + 1));
                }
                break;
            }
            p[y * stride + x] = v;
        }
    }
#undef L
#undef F2
#undef F3
}

static inline bool cmu_h264_mode_ok(unsigned mode, bool left, bool above, bool corner)
{
    switch (mode) {
    case 0: case 3: case 7:
        return above;
    case 1: case 8:
        return left;
    case 2:
        return true;
    default:
        return left && above && corner;
    }
}

static inline void cmu_h264_intra_small(CmuH264 *d, unsigned address, unsigned bx, unsigned by, unsigned n)
{
    CmuH264Mb *m = &d->mb[address];
    unsigned stride = d->width_mbs * 16, size = n * 4;     /* n: 1 for 4x4, 2 for 8x8 */
    uint8_t *p = d->frame[d->current].plane[0] + (address / d->width_mbs * 16 + by * 4) * stride +
                 address % d->width_mbs * 16 + bx * 4;
    uint8_t raw[64] = {0}, smooth[64] = {0}, *e = raw + 24, *f = smooth + 24;
    bool left = bx || cmu_h264_intra_ok(d, address, -1, 0), above = by || cmu_h264_intra_ok(d, address, 0, -1);
    bool corner = bx && by ? true : bx ? above : by ? left : cmu_h264_intra_ok(d, address, -1, -1);
    bool right;
    unsigned mode = m->mode[by * 4 + bx];

    if (by == 0) {
        right = bx + n < 4 ? above : cmu_h264_intra_ok(d, address, 1, -1);
    } else {
        right = bx + n < 4 && cmu_h264_order[(by - 1) * 4 + bx + n] < cmu_h264_order[by * 4 + bx];
    }
    if (!cmu_h264_mode_ok(mode, left, above, corner)) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, "intra mode without its samples");
        return;
    }
    if (corner) {
        e[0] = p[-(int)stride - 1];
    }
    if (above) {
        memcpy(e + 1, p - stride, size);
        if (right) {
            memcpy(e + 1 + size, p - stride + size, size);
        } else {
            memset(e + 1 + size, e[size], size);
        }
    }
    if (left) {
        for (unsigned i = 0; i < size; i++) {
            e[-1 - (int)i] = p[(int)(i * stride) - 1];
        }
    }
    if (n == 2) {
        int s = size;
        if (above) {
            f[1] = corner ? (e[0] + 2 * e[1] + e[2] + 2) >> 2 : (3 * e[1] + e[2] + 2) >> 2;
            for (int i = 2; i < 2 * s; i++) {
                f[i] = (e[i - 1] + 2 * e[i] + e[i + 1] + 2) >> 2;
            }
            f[2 * s] = (e[2 * s - 1] + 3 * e[2 * s] + 2) >> 2;
        }
        if (left) {
            f[-1] = corner ? (e[0] + 2 * e[-1] + e[-2] + 2) >> 2 : (3 * e[-1] + e[-2] + 2) >> 2;
            for (int i = 2; i < s; i++) {
                f[-i] = (e[-i + 1] + 2 * e[-i] + e[-i - 1] + 2) >> 2;
            }
            f[-s] = (e[-s + 1] + 3 * e[-s] + 2) >> 2;
        }
        if (corner) {
            f[0] = above && left ? (e[-1] + 2 * e[0] + e[1] + 2) >> 2
                 : above ? (3 * e[0] + e[1] + 2) >> 2 : left ? (3 * e[0] + e[-1] + 2) >> 2 : e[0];
        }
        e = f;
    }
    cmu_h264_directional(p, stride, mode, size, e, left, above);
}

static inline void cmu_h264_plane(uint8_t *p, unsigned stride, int n)
{
    int h = 0, v = 0, half = n / 2, a, b, c;
    for (int i = 1; i <= half; i++) {
        h += i * (p[half - 1 + i - (int)stride] - p[half - 1 - i - (int)stride]);
        v += i * (p[(half - 1 + i) * (int)stride - 1] - p[(half - 1 - i) * (int)stride - 1]);
    }
    b = n == 16 ? (5 * h + 32) >> 6 : (34 * h + 32) >> 6;
    c = n == 16 ? (5 * v + 32) >> 6 : (34 * v + 32) >> 6;
    a = 16 * (p[(n - 1) * (int)stride - 1] + p[n - 1 - (int)stride]);
    for (int y = 0; y < n; y++) {
        for (int x = 0; x < n; x++) {
            p[y * (int)stride + x] = cmu_h264_pixel((a + b * (x - half + 1) + c * (y - half + 1) + 16) >> 5);
        }
    }
}

static inline void cmu_h264_intra16(CmuH264 *d, unsigned address, uint8_t *p, unsigned stride)
{
    bool left = cmu_h264_intra_ok(d, address, -1, 0), above = cmu_h264_intra_ok(d, address, 0, -1);
    unsigned mode = d->mb[address].mode[0];

    if ((mode == 0 && !above) || (mode == 1 && !left) ||
        (mode == 3 && !(left && above && cmu_h264_intra_ok(d, address, -1, -1)))) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, "intra mode without its samples");
        return;
    }
    if (mode == 3) {
        cmu_h264_plane(p, stride, 16);
        return;
    }
    for (unsigned y = 0, dc = 0; y < 16; y++) {
        if (mode == 0) {
            memcpy(p + y * stride, p - stride, 16);
        } else if (mode == 1) {
            memset(p + y * stride, p[(int)(y * stride) - 1], 16);
        } else {
            if (!y) {
                for (int i = 0; i < 16; i++) {
                    dc += (above ? p[i - (int)stride] : 0) + (left ? p[i * (int)stride - 1] : 0);
                }
                dc = left && above ? (dc + 16) >> 5 : left || above ? (dc + 8) >> 4 : 128;
            }
            memset(p + y * stride, dc, 16);
        }
    }
}

static inline void cmu_h264_intra_chroma(CmuH264 *d, unsigned address, uint8_t *p, unsigned stride)
{
    bool left = cmu_h264_intra_ok(d, address, -1, 0), above = cmu_h264_intra_ok(d, address, 0, -1);
    unsigned mode = d->mb[address].chroma_mode;         /* 0 DC, 1 left, 2 above, 3 plane */

    if ((mode == 2 && !above) || (mode == 1 && !left) ||
        (mode == 3 && !(left && above && cmu_h264_intra_ok(d, address, -1, -1)))) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, "intra mode without its samples");
        return;
    }
    if (mode == 3) {
        cmu_h264_plane(p, stride, 8);
    } else if (mode) {
        for (unsigned y = 0; y < 8; y++) {
            if (mode == 2) {
                memcpy(p + y * stride, p - stride, 8);
            } else {
                memset(p + y * stride, p[(int)(y * stride) - 1], 8);
            }
        }
    } else {
        uint8_t dc[4];
        for (unsigned k = 0; k < 4; k++) {
            unsigned x = (k & 1) * 4, y = (k >> 1) * 4, a = 0, l = 0;
            for (unsigned i = 0; i < 4; i++) {
                a += above ? p[(int)(x + i) - (int)stride] : 0;
                l += left ? p[(int)((y + i) * stride) - 1] : 0;
            }
            if (left && above && (k == 0 || k == 3)) {
                dc[k] = (a + l + 4) >> 3;
            } else if (above && (k != 2 || !left)) {
                dc[k] = (a + 2) >> 2;
            } else {
                dc[k] = left ? (l + 2) >> 2 : 128;
            }
        }
        for (unsigned y = 0; y < 8; y++) {
            memset(p + y * stride, dc[(y >> 2) * 2], 4);
            memset(p + y * stride + 4, dc[(y >> 2) * 2 + 1], 4);
        }
    }
}

/* Inter prediction. x, y, w, h in luma samples of the picture. */
static inline void cmu_h264_fetch(const uint8_t *plane, int width, int height, int x, int y, int w, int h, uint8_t *out)
{
    for (int j = 0; j < h; j++) {
        const uint8_t *row = plane + (size_t)cmu_h264_clip(y + j, 0, height - 1) * width;
        if (x >= 0 && x + w <= width) {
            memcpy(out + j * 32, row + x, w);
        } else {
            for (int i = 0; i < w; i++) {
                out[j * 32 + i] = row[cmu_h264_clip(x + i, 0, width - 1)];
            }
        }
    }
}

static inline int cmu_h264_tap(int a, int b, int c, int d, int e, int f) { return a - 5 * b + 20 * c + 20 * d - 5 * e + f; }

static inline void cmu_h264_luma(const uint8_t *plane, int width, int height, int mx, int my, int w, int h, uint8_t *out,
                                 unsigned stride)
{
    uint8_t in[32 * 21];
    int fx = mx & 3, fy = my & 3;
    const uint8_t *s = in + 2 * 32 + 2;

    cmu_h264_fetch(plane, width, height, (mx >> 2) - 2, (my >> 2) - 2, w + 5, h + 5, in);
#define ROW(p) cmu_h264_tap((p)[-2], (p)[-1], (p)[0], (p)[1], (p)[2], (p)[3])
#define COLUMN(p) cmu_h264_tap((p)[-64], (p)[-32], (p)[0], (p)[32], (p)[64], (p)[96])
#define HALF(v) cmu_h264_pixel(((v) + 16) >> 5)
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            const uint8_t *p = s + y * 32 + x;
            int v;
            if (!fx && !fy) {
                v = p[0];
            } else if (!fy) {
                v = HALF(ROW(p));
                v = fx == 2 ? v : (v + p[fx == 3] + 1) >> 1;
            } else if (!fx) {
                v = HALF(COLUMN(p));
                v = fy == 2 ? v : (v + p[fy == 3 ? 32 : 0] + 1) >> 1;
            } else if ((fx & 1) && (fy & 1)) {
                v = (HALF(ROW(p + (fy == 3 ? 32 : 0))) + HALF(COLUMN(p + (fx == 3))) + 1) >> 1;
            } else {
                int m = (cmu_h264_tap(ROW(p - 64), ROW(p - 32), ROW(p), ROW(p + 32), ROW(p + 64), ROW(p + 96)) + 512) >> 10;
                v = cmu_h264_pixel(m);
                if (fy != 2) {
                    v = (v + HALF(ROW(p + (fy == 3 ? 32 : 0))) + 1) >> 1;
                } else if (fx != 2) {
                    v = (v + HALF(COLUMN(p + (fx == 3))) + 1) >> 1;
                }
            }
            out[y * stride + x] = v;
        }
    }
#undef ROW
#undef COLUMN
#undef HALF
}

static inline void cmu_h264_weight(uint8_t *p, unsigned stride, int w, int h, int log_wd, int weight, int offset)
{
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            int v = p[y * stride + x] * weight;
            p[y * stride + x] = cmu_h264_pixel((log_wd ? (v + (1 << (log_wd - 1))) >> log_wd : v) + offset);
        }
    }
}

/* Block (x, y) of w x h luma samples inside the macroblock. */
static inline void cmu_h264_inter(CmuH264 *d, unsigned address, int x, int y, int w, int h)
{
    CmuH264Mb *m = &d->mb[address];
    unsigned index = m->ref[(y >> 3) * 2 + (x >> 3)];
    const int16_t *mv = m->mv[(y >> 2) * 4 + (x >> 2)];
    int width = d->width_mbs * 16, height = d->height_mbs * 16;
    int px = address % d->width_mbs * 16 + x, py = address / d->width_mbs * 16 + y;
    const CmuH264Frame *from = &d->frame[d->list[index]];
    uint8_t **to = d->frame[d->current].plane, *p = to[0] + (size_t)py * width + px;
    /* Far outside the picture every sample is an edge sample. */
    int mx = cmu_h264_clip(px * 4 + mv[0], -4 * 64, 4 * (width + 64)), my = cmu_h264_clip(py * 4 + mv[1], -4 * 64, 4 * (height + 64));

    cmu_h264_luma(from->plane[0], width, height, mx, my, w, h, p, width);
    if (d->p->weighted) {
        cmu_h264_weight(p, width, w, h, d->log_wd[0], d->weight[index][0], d->offset[index][0]);
    }
    for (unsigned c = 1; c < 3; c++) {
        uint8_t in[32 * 9];
        int fx = mx & 7, fy = my & 7, cw = w / 2, ch = h / 2;
        p = to[c] + (size_t)(py / 2) * (width / 2) + px / 2;
        cmu_h264_fetch(from->plane[c], width / 2, height / 2, mx >> 3, my >> 3, cw + 1, ch + 1, in);
        for (int j = 0; j < ch; j++) {
            for (int i = 0; i < cw; i++) {
                const uint8_t *s = in + j * 32 + i;
                p[j * (width / 2) + i] = ((8 - fx) * (8 - fy) * s[0] + fx * (8 - fy) * s[1] + (8 - fx) * fy * s[32] +
                                          fx * fy * s[33] + 32) >> 6;
            }
        }
        if (d->p->weighted) {
            cmu_h264_weight(p, width / 2, cw, ch, d->log_wd[1], d->weight[index][c], d->offset[index][c]);
        }
    }
}

/* Motion vectors */
static inline int cmu_h264_neighbour_mv(CmuH264 *d, unsigned address, int x, int y, int from, const int16_t **mv)
{
    static const int16_t zero[2];
    unsigned index;
    CmuH264Mb *m = cmu_h264_block(d, address, x, y, &index);

    *mv = zero;
    if (!m || (m == &d->mb[address] && cmu_h264_order[index] >= cmu_h264_order[from])) {
        return -2;
    }
    if (m->kind != CMU_MB_P && m->kind != CMU_MB_SKIP) {
        return -1;
    }
    *mv = m->mv[index];
    return m->ref[(index >> 3) * 2 + (index >> 1 & 1)];
}

static inline int cmu_h264_median(int a, int b, int c)
{
    int low = a < b ? a : b, high = a < b ? b : a;
    return c < low ? low : c > high ? high : c;
}

/* Prediction for the partition at 4x4 block (x, y) of w x h blocks. shape 1: 16x8, 2: 8x16. */
static inline void cmu_h264_predict_mv(CmuH264 *d, unsigned address, int x, int y, int w, int ref, unsigned shape,
                                       int16_t out[2])
{
    const int16_t *a, *b, *c;
    int from = y * 4 + x;
    int ra = cmu_h264_neighbour_mv(d, address, x - 1, y, from, &a);
    int rb = cmu_h264_neighbour_mv(d, address, x, y - 1, from, &b);
    int rc = cmu_h264_neighbour_mv(d, address, x + w, y - 1, from, &c);
    const int16_t *only = NULL;

    if (rc == -2) {
        rc = cmu_h264_neighbour_mv(d, address, x - 1, y - 1, from, &c);
    }
    if (shape == 1 && y == 0 && rb == ref) {
        only = b;
    } else if (shape == 1 && y && ra == ref) {
        only = a;
    } else if (shape == 2 && x == 0 && ra == ref) {
        only = a;
    } else if (shape == 2 && x && rc == ref) {
        only = c;
    } else if (rb == -2 && rc == -2 && ra != -2) {
        only = a;
    } else if ((ra == ref) + (rb == ref) + (rc == ref) == 1) {
        only = ra == ref ? a : rb == ref ? b : c;
    }
    for (unsigned i = 0; i < 2; i++) {
        out[i] = only ? only[i] : cmu_h264_median(a[i], b[i], c[i]);
    }
}

static inline void cmu_h264_skip_mv(CmuH264 *d, unsigned address, int16_t out[2])
{
    const int16_t *a, *b;
    int ra = cmu_h264_neighbour_mv(d, address, -1, 0, 0, &a), rb = cmu_h264_neighbour_mv(d, address, 0, -1, 0, &b);

    if (ra == -2 || rb == -2 || (!ra && !a[0] && !a[1]) || (!rb && !b[0] && !b[1])) {
        out[0] = out[1] = 0;
    } else {
        cmu_h264_predict_mv(d, address, 0, 0, 4, 0, 0, out);
    }
}

static inline int cmu_h264_mvd(CmuH264 *d, unsigned address, int x, int y, unsigned part)
{
    unsigned index, sum = 0, base = part ? 47 : 40, context, k = 3;
    CmuH264Mb *m;
    int v;

    if (!d->p->cabac) {
        return cmu_h264_se(&d->bits);
    }
    if ((m = cmu_h264_block(d, address, x - 1, y, &index))) {
        sum += m->mvd[index][part];
    }
    if ((m = cmu_h264_block(d, address, x, y - 1, &index))) {
        sum += m->mvd[index][part];
    }
    if (!cmu_h264_ae(d, base + (sum < 3 ? 0 : sum > 32 ? 2 : 1))) {
        return 0;
    }
    for (v = 1, context = 3; v < 9 && cmu_h264_ae(d, base + context); v++) {
        context += context < 6;
    }
    if (v == 9) {
        while (cmu_h264_bypass(d)) {
            v += 1 << k;
            if (++k > 16) {
                d->bits.over = true;
                return 0;
            }
        }
        while (k--) {
            v += cmu_h264_bypass(d) << k;
        }
    }
    return cmu_h264_bypass(d) ? -v : v;
}

static inline void cmu_h264_motion(CmuH264 *d, unsigned address, int x, int y, int w, int h, unsigned shape)
{
    CmuH264Mb *m = &d->mb[address];
    int16_t mv[2];
    int delta[2];

    cmu_h264_predict_mv(d, address, x, y, w, m->ref[(y >> 1) * 2 + (x >> 1)], shape, mv);
    delta[0] = cmu_h264_mvd(d, address, x, y, 0);
    delta[1] = cmu_h264_mvd(d, address, x, y, 1);
    for (int j = y; j < y + h; j++) {
        for (int i = x; i < x + w; i++) {
            for (unsigned k = 0; k < 2; k++) {
                m->mv[j * 4 + i][k] = (int16_t)((unsigned)mv[k] + (unsigned)delta[k]);
                m->mvd[j * 4 + i][k] = abs(delta[k]) > 64 ? 64 : abs(delta[k]);
            }
        }
    }
}

static inline int cmu_h264_ref_index(CmuH264 *d, unsigned address, int part)
{
    int x = part & 1, y = part >> 1;
    unsigned v = 0, index, context;
    CmuH264Mb *m;

    if (d->list_size == 1) {
        return 0;
    }
    if (!d->p->cabac) {
        v = d->list_size == 2 ? !cmu_h264_bit(&d->bits) : cmu_h264_ue(&d->bits);
    } else {
        context = 0;
        if ((m = cmu_h264_block(d, address, x * 2 - 1, y * 2, &index)) && m->ref[(index >> 3) * 2 + (index >> 1 & 1)] > 0) {
            context = 1;
        }
        if ((m = cmu_h264_block(d, address, x * 2, y * 2 - 1, &index)) && m->ref[(index >> 3) * 2 + (index >> 1 & 1)] > 0) {
            context += 2;
        }
        while (cmu_h264_ae(d, 54 + context)) {
            context = (context >> 2) + 4;
            if (++v > 31) {
                break;
            }
        }
    }
    if (v >= d->list_size) {
        d->bits.over = true;
        return 0;
    }
    return v;
}

/* Macroblock syntax */
static inline unsigned cmu_h264_intra_type(CmuH264 *d, unsigned address)
{
    unsigned base = 17, context = 0, step = 0, v;

    if (!d->slice_p) {
        CmuH264Mb *a = cmu_h264_near(d, address, -1, 0), *b = cmu_h264_near(d, address, 0, -1);
        context = (a && a->kind != CMU_MB_I4 && a->kind != CMU_MB_I8) + (b && b->kind != CMU_MB_I4 && b->kind != CMU_MB_I8);
        base = 3;
        step = 1;
    }
    if (!cmu_h264_ae(d, base + context)) {
        return 0;
    }
    if (cmu_h264_terminate(d)) {
        return 25;
    }
    base += 2 * step;
    v = 1 + 12 * cmu_h264_ae(d, base + 1);
    if (cmu_h264_ae(d, base + 2)) {
        v += 4 + 4 * cmu_h264_ae(d, base + 2 + step);
    }
    v += 2 * cmu_h264_ae(d, base + 3 + step);
    return v + cmu_h264_ae(d, base + 3 + 2 * step);
}

/* P types 0-3 (16x16, 16x8, 8x16, 8x8), 4 (8x8, every reference 0), intra from 5. */
static inline unsigned cmu_h264_mb_type(CmuH264 *d, unsigned address)
{
    unsigned v;
    if (!d->p->cabac) {
        v = cmu_h264_ue(&d->bits) + (d->slice_p ? 0 : 5);
        d->bits.over |= v > 30;
        return v;
    }
    if (!d->slice_p) {
        return 5 + cmu_h264_intra_type(d, address);
    }
    if (cmu_h264_ae(d, 14)) {
        return 5 + cmu_h264_intra_type(d, address);
    }
    if (!cmu_h264_ae(d, 15)) {
        return 3 * cmu_h264_ae(d, 16);
    }
    return 2 - cmu_h264_ae(d, 17);
}

static inline unsigned cmu_h264_cbp(CmuH264 *d, unsigned address)
{
    static const uint8_t intra[48] = {
        47, 31, 15, 0, 23, 27, 29, 30, 7, 11, 13, 14, 39, 43, 45, 46, 16, 3, 5, 10, 12, 19, 21, 26, 28, 35, 37, 42,
        44, 1, 2, 4, 8, 17, 18, 20, 24, 6, 9, 22, 25, 32, 33, 34, 36, 40, 38, 41
    };
    static const uint8_t inter[48] = {
        0, 16, 1, 2, 4, 8, 32, 3, 5, 10, 12, 15, 47, 7, 11, 13, 14, 6, 9, 31, 35, 37, 42, 44, 33, 34, 36, 40, 39,
        43, 45, 46, 17, 18, 20, 24, 19, 21, 26, 28, 23, 27, 29, 30, 22, 25, 38, 41
    };
    CmuH264Mb *m = &d->mb[address], *a = cmu_h264_near(d, address, -1, 0), *b = cmu_h264_near(d, address, 0, -1);
    unsigned v, context, cbp = 0;

    if (!d->p->cabac) {
        v = cmu_h264_ue(&d->bits);
        if (v > 47) {
            d->bits.over = true;
            return 0;
        }
        return cmu_h264_is_intra(m) ? intra[v] : inter[v];
    }
    for (unsigned i = 0; i < 4; i++) {
        unsigned left = i & 1 ? cbp >> (i - 1) & 1 : a ? a->cbp >> (i + 1) & 1 : 1;
        unsigned above = i & 2 ? cbp >> (i - 2) & 1 : b ? b->cbp >> (i + 2) & 1 : 1;
        cbp |= cmu_h264_ae(d, 73 + !left + 2 * !above) << i;
    }
    context = (a && a->cbp >> 4) + 2 * (b && b->cbp >> 4);
    if (cmu_h264_ae(d, 77 + context)) {
        context = 4 + (a && a->cbp >> 4 == 2) + 2 * (b && b->cbp >> 4 == 2);
        cbp |= (1 + cmu_h264_ae(d, 77 + context)) << 4;
    }
    return cbp;
}

static inline bool cmu_h264_transform_flag(CmuH264 *d, unsigned address)
{
    CmuH264Mb *a, *b;
    if (!d->p->cabac) {
        return cmu_h264_bit(&d->bits);
    }
    a = cmu_h264_near(d, address, -1, 0);
    b = cmu_h264_near(d, address, 0, -1);
    return cmu_h264_ae(d, 399 + (a && a->transform8) + (b && b->transform8));
}

static inline void cmu_h264_qp_delta(CmuH264 *d)
{
    int v = 0;
    if (!d->p->cabac) {
        v = cmu_h264_se(&d->bits);
    } else {
        unsigned context = d->last_delta, n = 0;
        while (cmu_h264_ae(d, 60 + context)) {
            context = 2 + (context >> 1);
            if (++n > 104) {
                d->bits.over = true;
                return;
            }
        }
        v = n & 1 ? (int)(n + 1) / 2 : -(int)(n / 2);
        d->last_delta = v != 0;
    }
    if (v < -26 || v > 25) {
        d->bits.over = true;
        return;
    }
    d->qp = (d->qp + v + 52) % 52;
}

static inline void cmu_h264_intra_modes(CmuH264 *d, unsigned address)
{
    CmuH264Mb *m = &d->mb[address];
    unsigned step = m->transform8 ? 4 : 1;

    for (unsigned i = 0; i < 16; i += step) {
        unsigned r = cmu_h264_raster[i], index;
        int predicted = 9, mode;
        for (unsigned side = 0; side < 2; side++) {
            CmuH264Mb *n = cmu_h264_block(d, address, (int)(r & 3) - !side, (int)(r >> 2) - (int)side, &index);
            int v = 2;
            if (!n || (d->p->constrained_intra && !cmu_h264_is_intra(n))) {
                predicted = -1;
                break;
            }
            if (n->kind == CMU_MB_I4 || n->kind == CMU_MB_I8) {
                v = n->mode[index];
            }
            predicted = v < predicted ? v : predicted;
        }
        predicted = predicted < 0 ? 2 : predicted;
        mode = predicted;
        if (d->p->cabac ? !cmu_h264_ae(d, 68) : !cmu_h264_bit(&d->bits)) {
            if (d->p->cabac) {
                mode = cmu_h264_ae(d, 69);
                mode |= cmu_h264_ae(d, 69) << 1;
                mode |= cmu_h264_ae(d, 69) << 2;
            } else {
                mode = cmu_h264_u(&d->bits, 3);
            }
            mode += mode >= predicted;
        }
        m->mode[r] = mode;
        if (step == 4) {
            m->mode[r + 1] = m->mode[r + 4] = m->mode[r + 5] = mode;
        }
    }
}

static inline unsigned cmu_h264_chroma_mode(CmuH264 *d, unsigned address)
{
    CmuH264Mb *a, *b;
    unsigned v;
    if (!d->p->cabac) {
        v = cmu_h264_ue(&d->bits);
        d->bits.over |= v > 3;
        return v & 3;
    }
    a = cmu_h264_near(d, address, -1, 0);
    b = cmu_h264_near(d, address, 0, -1);
    if (!cmu_h264_ae(d, 64 + (a && a->chroma_mode) + (b && b->chroma_mode))) {
        return 0;
    }
    return !cmu_h264_ae(d, 67) ? 1 : !cmu_h264_ae(d, 67) ? 2 : 3;
}

static inline void cmu_h264_reconstruct(CmuH264 *d, unsigned address)
{
    CmuH264Mb *m = &d->mb[address];
    unsigned stride = d->width_mbs * 16, mbx = address % d->width_mbs, mby = address / d->width_mbs;
    uint8_t **plane = d->frame[d->current].plane, *luma = plane[0] + (size_t)mby * 16 * stride + mbx * 16;
    bool intra = cmu_h264_is_intra(m);
    unsigned qp = m->qp;
    const int32_t *scale = d->level4[intra ? 0 : 3][qp % 6];

    if (m->kind == CMU_MB_I16) {
        int32_t t[16], f[16];
        cmu_h264_intra16(d, address, luma, stride);
        for (unsigned i = 0; i < 16; i++) {
            f[cmu_h264_zigzag4[i]] = d->dc[0][i];
        }
        for (unsigned pass = 0; pass < 2; pass++) {
            for (unsigned i = 0; i < 4; i++) {
                int32_t *r = f + 4 * i, a = r[0] + r[1], b = r[0] - r[1], c = r[2] + r[3], e = r[2] - r[3];
                t[i] = a + c;
                t[4 + i] = a - c;
                t[8 + i] = b - e;
                t[12 + i] = b + e;
            }
            memcpy(f, t, sizeof(f));
        }
        for (unsigned i = 0; i < 16; i++) {
            d->block[i][0] = cmu_h264_scale(f[i], scale[0], qp, 6);
        }
    }
    for (unsigned i = 0; i < 16; i++) {
        unsigned r = cmu_h264_raster[i], x = r & 3, y = r >> 2;
        uint8_t *p = luma + y * 4 * stride + x * 4;
        if (m->transform8) {
            if (i & 3) {
                continue;
            }
            if (m->kind == CMU_MB_I8) {
                cmu_h264_intra_small(d, address, x, y, 2);
            }
            if (m->cbp >> (i >> 2) & 1) {
                cmu_h264_add8(p, stride, d->block8[i >> 2], d->level8[!intra][qp % 6], qp);
            }
        } else {
            if (m->kind == CMU_MB_I4) {
                cmu_h264_intra_small(d, address, x, y, 1);
            }
            if (m->coeffs[r] || (m->kind == CMU_MB_I16 && d->block[r][0])) {
                cmu_h264_add4(p, stride, d->block[r], scale, qp, m->kind == CMU_MB_I16);
            }
        }
    }
    for (unsigned c = 0; c < 2; c++) {
        uint8_t *p = plane[1 + c] + (size_t)mby * 8 * (stride / 2) + mbx * 8;
        unsigned q = cmu_h264_chroma_qp(qp, d->p->chroma_offset[c]);
        const int32_t *s = d->level4[(intra ? 0 : 3) + 1 + c][q % 6], *v = d->dc[1 + c];
        int32_t f[4] = { v[0] + v[1] + v[2] + v[3], v[0] - v[1] + v[2] - v[3], v[0] + v[1] - v[2] - v[3], v[0] - v[1] - v[2] + v[3] };
        if (intra) {
            cmu_h264_intra_chroma(d, address, p, stride / 2);
        }
        for (unsigned i = 0; i < 4 && m->cbp >> 4; i++) {
            int32_t *b = d->block[16 + 4 * c + i];
            /* Not rounded; clipped as in cmu_h264_scale. */
            b[0] = (int32_t)(((int64_t)cmu_h264_clip(f[i], -(1 << 20), 1 << 20) * s[0] * (1 << (q / 6))) >> 5);
            b[0] = cmu_h264_clip(b[0], -(1 << 20), 1 << 20);
            if (b[0] || m->coeffs[16 + 4 * c + i]) {
                cmu_h264_add4(p + (i >> 1) * 4 * (stride / 2) + (i & 1) * 4, stride / 2, b, s, q, true);
            }
        }
    }
}

static inline void cmu_h264_finish_inter(CmuH264 *d, unsigned address)
{
    CmuH264Mb *m = &d->mb[address];
    for (unsigned i = 0; i < 4; i++) {
        int frame = d->list[(unsigned)m->ref[i]];
        if (frame < 0 || d->frame[frame].missing) {
            cmu_h264_fail(d, CMU_H264_MISSING_REFERENCE, "reference frame");
            return;
        }
        m->picture[i] = frame;
    }
}

static inline void cmu_h264_pcm(CmuH264 *d, unsigned address)
{
    CmuH264Mb *m = &d->mb[address];
    CmuH264Bits *b = &d->bits;
    unsigned stride = d->width_mbs * 16, mbx = address % d->width_mbs, mby = address / d->width_mbs;

    /* The last bit the arithmetic decoder read is the last one its encoder wrote. */
    while (b->bit & 7) {
        b->bit++;
    }
    for (unsigned c = 0; c < 3; c++) {
        unsigned n = c ? 8 : 16, s = c ? stride / 2 : stride;
        for (unsigned y = 0; y < n; y++) {
            for (unsigned x = 0; x < n; x++) {
                d->frame[d->current].plane[c][((size_t)mby * n + y) * s + mbx * n + x] = cmu_h264_u(b, 8);
            }
        }
    }
    m->qp = 0;
    m->cbp = 0x2f;
    m->dc = 7;
    memset(m->coeffs, 16, sizeof(m->coeffs));
    if (d->p->cabac) {
        cmu_h264_cabac_engine(d);
        d->last_delta = false;
    }
}

static inline void cmu_h264_macroblock(CmuH264 *d, unsigned address, bool skip)
{
    CmuH264Mb *m = &d->mb[address];
    unsigned type;

    *m = (CmuH264Mb){
        .kind = CMU_MB_SKIP, .slice = d->slice, .qp = d->qp, .alpha = d->alpha, .beta = d->beta, .deblock = d->deblock,
        .chroma_offset = { d->p->chroma_offset[0], d->p->chroma_offset[1] }, .picture = { -1, -1, -1, -1 },
    };
    if (skip) {
        int16_t mv[2];
        cmu_h264_skip_mv(d, address, mv);
        for (unsigned i = 0; i < 16; i++) {
            memcpy(m->mv[i], mv, sizeof(mv));
        }
        d->last_delta = false;
        d->skipped++;
        cmu_h264_finish_inter(d, address);
        if (d->result == CMU_H264_OK) {
            cmu_h264_inter(d, address, 0, 0, 16, 16);
        }
        return;
    }
    type = cmu_h264_mb_type(d, address);
    if (d->bits.over) {
        return;
    }
    if (type >= 5) {
        type -= 5;
        d->intra++;
        m->kind = !type ? CMU_MB_I4 : type == 25 ? CMU_MB_PCM : CMU_MB_I16;
        if (m->kind == CMU_MB_PCM) {
            cmu_h264_pcm(d, address);
            return;
        }
        if (m->kind == CMU_MB_I4) {
            if (d->p->transform8 && cmu_h264_transform_flag(d, address)) {
                m->kind = CMU_MB_I8;
                m->transform8 = true;
            }
            cmu_h264_intra_modes(d, address);
        } else {
            m->mode[0] = (type - 1) & 3;
        }
        m->chroma_mode = cmu_h264_chroma_mode(d, address);
        m->cbp = m->kind == CMU_MB_I16 ? (type > 12 ? 15 : 0) | ((type - 1) / 4 % 3) << 4 : cmu_h264_cbp(d, address);
    } else {
        unsigned sub[4] = {0};
        bool small = false;
        m->kind = CMU_MB_P;
        if (type >= 3) {
            for (unsigned i = 0; i < 4; i++) {
                if (d->p->cabac) {
                    sub[i] = cmu_h264_ae(d, 21) ? 0 : !cmu_h264_ae(d, 22) ? 1 : cmu_h264_ae(d, 23) ? 2 : 3;
                } else {
                    sub[i] = cmu_h264_ue(&d->bits);
                    d->bits.over |= sub[i] > 3;
                }
                small |= sub[i] != 0;
            }
        }
        for (unsigned i = 0; i < 4 && !d->bits.over; i++) {
            if (type != 4 && (i == 0 || type >= 3 || (type == 1 && i == 2) || (type == 2 && i == 1))) {
                m->ref[i] = cmu_h264_ref_index(d, address, i);
                if (type == 0) {
                    m->ref[1] = m->ref[2] = m->ref[3] = m->ref[0];
                } else if (type == 1) {
                    m->ref[i + 1] = m->ref[i];
                } else if (type == 2) {
                    m->ref[i + 2] = m->ref[i];
                }
            }
        }
        if (d->bits.over) {
            return;
        }
        if (type == 0) {
            cmu_h264_motion(d, address, 0, 0, 4, 4, 0);
        } else if (type == 1) {
            cmu_h264_motion(d, address, 0, 0, 4, 2, 1);
            cmu_h264_motion(d, address, 0, 2, 4, 2, 1);
        } else if (type == 2) {
            cmu_h264_motion(d, address, 0, 0, 2, 4, 2);
            cmu_h264_motion(d, address, 2, 0, 2, 4, 2);
        } else {
            for (unsigned i = 0; i < 4; i++) {
                int x = (i & 1) * 2, y = (i >> 1) * 2, w = sub[i] < 2 ? 2 : 1, h = sub[i] & 1 ? 1 : 2;
                for (int j = 0; j < 2; j += h) {
                    for (int k = 0; k < 2; k += w) {
                        cmu_h264_motion(d, address, x + k, y + j, w, h, 0);
                    }
                }
            }
        }
        cmu_h264_finish_inter(d, address);
        if (d->bits.over || d->result != CMU_H264_OK) {
            return;
        }
        if (type < 3) {
            for (unsigned i = 0; i < (type ? 2 : 1); i++) {
                cmu_h264_inter(d, address, type == 2 && i ? 8 : 0, type == 1 && i ? 8 : 0, type == 2 ? 8 : 16, type == 1 ? 8 : 16);
            }
        } else {
            for (unsigned i = 0; i < 16; i += 1) {
                unsigned r = cmu_h264_raster[i], s = sub[i >> 2], k = i & 3;
                if (s == 0 ? k : s == 1 ? k & 1 : s == 2 ? k > 1 : 0) {
                    continue;
                }
                cmu_h264_inter(d, address, (r & 3) * 4, (r >> 2) * 4, s < 2 ? 8 : 4, s & 1 ? 4 : 8);
            }
        }
        m->cbp = cmu_h264_cbp(d, address);
        if ((m->cbp & 15) && d->p->transform8 && !small) {
            m->transform8 = cmu_h264_transform_flag(d, address);
        }
    }
    if (m->cbp || m->kind == CMU_MB_I16) {
        cmu_h264_qp_delta(d);
        m->qp = d->qp;
        cmu_h264_residual(d, address);
    } else {
        d->last_delta = false;
        memset(d->dc, 0, sizeof(d->dc));
    }
    if (!d->bits.over) {
        cmu_h264_reconstruct(d, address);
    }
}

/* Deblocking (8.7) */
static inline void cmu_h264_edge(uint8_t *p, int across, int along, unsigned count, unsigned each, const uint8_t bs[4],
                                 unsigned qp, int alpha_offset, int beta_offset, bool chroma)
{
    static const uint8_t alphas[52] = {
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 4, 5, 6, 7, 8, 9, 10, 12, 13, 15, 17, 20, 22, 25, 28, 32,
        36, 40, 45, 50, 56, 63, 71, 80, 90, 101, 113, 127, 144, 162, 182, 203, 226, 255, 255
    };
    static const uint8_t betas[52] = {
        0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10,
        11, 11, 12, 12, 13, 13, 14, 14, 15, 15, 16, 16, 17, 17, 18, 18
    };
    static const uint8_t clips[52][3] = {
        {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0}, {0, 0, 1}, {0, 0, 1},
        {0, 0, 1}, {0, 0, 1}, {0, 1, 1}, {0, 1, 1}, {1, 1, 1}, {1, 1, 1}, {1, 1, 1}, {1, 1, 1}, {1, 1, 2}, {1, 1, 2},
        {1, 1, 2}, {1, 1, 2}, {1, 2, 3}, {1, 2, 3}, {2, 2, 3}, {2, 2, 4}, {2, 3, 4}, {2, 3, 4}, {3, 3, 5}, {3, 4, 6},
        {3, 4, 6}, {4, 5, 7}, {4, 5, 8}, {4, 6, 9}, {5, 7, 10}, {6, 8, 11}, {6, 8, 13}, {7, 10, 14}, {8, 11, 16},
        {9, 12, 18}, {10, 13, 20}, {11, 15, 23}, {13, 17, 25}
    };
    unsigned index = cmu_h264_clip((int)qp + alpha_offset, 0, 51);
    int alpha = alphas[index], beta = betas[cmu_h264_clip((int)qp + beta_offset, 0, 51)];

    for (unsigned i = 0; i < count; i++, p += along) {
        unsigned s = bs[i / each];
        int p0 = p[-across], p1 = p[-2 * across], q0 = p[0], q1 = p[across], p2, q2;
        bool ap, aq;
        if (!s || abs(p0 - q0) >= alpha || abs(p1 - p0) >= beta || abs(q1 - q0) >= beta) {
            continue;
        }
        if (chroma) {
            if (s == 4) {
                p[-across] = (2 * p1 + p0 + q1 + 2) >> 2;
                p[0] = (2 * q1 + q0 + p1 + 2) >> 2;
            } else {
                int tc = clips[index][s - 1] + 1;
                int delta = cmu_h264_clip((4 * (q0 - p0) + p1 - q1 + 4) >> 3, -tc, tc);
                p[-across] = cmu_h264_pixel(p0 + delta);
                p[0] = cmu_h264_pixel(q0 - delta);
            }
            continue;
        }
        p2 = p[-3 * across];
        q2 = p[2 * across];
        ap = abs(p2 - p0) < beta;
        aq = abs(q2 - q0) < beta;
        if (s == 4) {
            bool strong = abs(p0 - q0) < (alpha >> 2) + 2;
            if (ap && strong) {
                int p3 = p[-4 * across];
                p[-across] = (p2 + 2 * p1 + 2 * p0 + 2 * q0 + q1 + 4) >> 3;
                p[-2 * across] = (p2 + p1 + p0 + q0 + 2) >> 2;
                p[-3 * across] = (2 * p3 + 3 * p2 + p1 + p0 + q0 + 4) >> 3;
            } else {
                p[-across] = (2 * p1 + p0 + q1 + 2) >> 2;
            }
            if (aq && strong) {
                int q3 = p[3 * across];
                p[0] = (p1 + 2 * p0 + 2 * q0 + 2 * q1 + q2 + 4) >> 3;
                p[across] = (p0 + q0 + q1 + q2 + 2) >> 2;
                p[2 * across] = (2 * q3 + 3 * q2 + q1 + q0 + p0 + 4) >> 3;
            } else {
                p[0] = (2 * q1 + q0 + p1 + 2) >> 2;
            }
        } else {
            int tc0 = clips[index][s - 1], tc = tc0 + ap + aq;
            int delta = cmu_h264_clip((4 * (q0 - p0) + p1 - q1 + 4) >> 3, -tc, tc);
            if (ap) {
                p[-2 * across] = p1 + cmu_h264_clip((p2 + ((p0 + q0 + 1) >> 1) - 2 * p1) >> 1, -tc0, tc0);
            }
            if (aq) {
                p[across] = q1 + cmu_h264_clip((q2 + ((p0 + q0 + 1) >> 1) - 2 * q1) >> 1, -tc0, tc0);
            }
            p[-across] = cmu_h264_pixel(p0 + delta);
            p[0] = cmu_h264_pixel(q0 - delta);
        }
    }
}

/* Coefficients in the transform block that holds 4x4 block i. */
static inline bool cmu_h264_has_coeffs(const CmuH264Mb *m, unsigned i)
{
    if (m->transform8) {
        i &= ~5u;
        return m->coeffs[i] || m->coeffs[i + 1] || m->coeffs[i + 4] || m->coeffs[i + 5];
    }
    return m->coeffs[i] != 0;
}

static inline void cmu_h264_deblock(CmuH264 *d)
{
    unsigned stride = d->width_mbs * 16;
    uint8_t **plane = d->frame[d->current].plane;

    for (unsigned a = 0; a < d->width_mbs * d->height_mbs; a++) {
        const CmuH264Mb *q = &d->mb[a];
        unsigned mbx = a % d->width_mbs, mby = a / d->width_mbs;
        if (q->deblock == 1) {
            continue;
        }
        for (unsigned down = 0; down < 2; down++) {
            for (unsigned edge = 0; edge < 4; edge++) {
                const CmuH264Mb *p = q;
                uint8_t bs[4];
                unsigned any = 0;
                if (!edge) {
                    if (down ? !mby : !mbx) {
                        continue;
                    }
                    p = q - (down ? d->width_mbs : 1);
                    if (q->deblock == 2 && p->slice != q->slice) {
                        continue;
                    }
                }
                for (unsigned i = 0; i < 4; i++) {
                    unsigned iq = down ? edge * 4 + i : i * 4 + edge, ip = down ? ((edge + 3) & 3) * 4 + i : i * 4 + ((edge + 3) & 3);
                    if (cmu_h264_is_intra(p) || cmu_h264_is_intra(q)) {
                        bs[i] = edge ? 3 : 4;
                    } else if (cmu_h264_has_coeffs(p, ip) || cmu_h264_has_coeffs(q, iq)) {
                        bs[i] = 2;
                    } else {
                        bs[i] = p->picture[(ip >> 3) * 2 + (ip >> 1 & 1)] != q->picture[(iq >> 3) * 2 + (iq >> 1 & 1)] ||
                                abs(p->mv[ip][0] - q->mv[iq][0]) >= 4 || abs(p->mv[ip][1] - q->mv[iq][1]) >= 4;
                    }
                    any |= bs[i];
                }
                if (!any) {
                    continue;
                }
                if (!(edge & 1) || !q->transform8) {
                    cmu_h264_edge(plane[0] + ((size_t)mby * 16 + (down ? edge * 4 : 0)) * stride + mbx * 16 + (down ? 0 : edge * 4),
                                  down ? stride : 1, down ? 1 : stride, 16, 4, bs, (p->qp + q->qp + 1) >> 1, q->alpha, q->beta, false);
                }
                for (unsigned c = 0; c < 2 && !(edge & 1); c++) {
                    unsigned qp = (cmu_h264_chroma_qp(p->qp, q->chroma_offset[c]) + cmu_h264_chroma_qp(q->qp, q->chroma_offset[c]) + 1) >> 1;
                    cmu_h264_edge(plane[1 + c] + ((size_t)mby * 8 + (down ? edge * 2 : 0)) * (stride / 2) + mbx * 8 + (down ? 0 : edge * 2),
                                  down ? stride / 2 : 1, down ? 1 : stride / 2, 8, 2, bs, qp, q->alpha, q->beta, true);
                }
            }
        }
    }
}

/* Slices */
static inline void cmu_h264_slice_data(CmuH264 *d, unsigned address)
{
    unsigned total = d->width_mbs * d->height_mbs;
    CmuH264Bits *b = &d->bits;

    if (d->p->cabac) {
        b->size++;                  /* The stop bit is the last bit the arithmetic decoder reads. */
        cmu_h264_cabac_start(d);
    }
    for (;;) {
        bool skip = false;
        if (address >= total) {
            cmu_h264_fail(d, CMU_H264_DAMAGED, "too many macroblocks");
            return;
        }
        if (d->slice_p && d->p->cabac) {
            CmuH264Mb *l = cmu_h264_near(d, address, -1, 0), *u = cmu_h264_near(d, address, 0, -1);
            skip = cmu_h264_ae(d, 11 + (l && l->kind != CMU_MB_SKIP) + (u && u->kind != CMU_MB_SKIP));
        } else if (d->slice_p) {
            for (unsigned run = cmu_h264_ue(b); run && !b->over; run--) {
                if (address >= total) {
                    cmu_h264_fail(d, CMU_H264_DAMAGED, "too many macroblocks");
                    return;
                }
                cmu_h264_macroblock(d, address++, true);
                d->decoded++;
                if (d->result != CMU_H264_OK) {
                    return;
                }
            }
            if (!b->over && b->bit >= b->size) {
                return;
            }
            if (address >= total) {
                cmu_h264_fail(d, CMU_H264_DAMAGED, "too many macroblocks");
                return;
            }
        }
        if (!b->over) {
            cmu_h264_macroblock(d, address++, skip);
            d->decoded++;
        }
        if (b->over) {
            cmu_h264_fail(d, CMU_H264_DAMAGED, "syntax");
        }
        if (d->result != CMU_H264_OK || (d->p->cabac ? cmu_h264_terminate(d) : b->bit >= b->size)) {
            return;
        }
    }
}

static inline void cmu_h264_weights(CmuH264 *d, CmuH264Bits *b)
{
    uint32_t v = cmu_h264_ue(b), w = cmu_h264_ue(b);
    if (v > 7 || w > 7) {
        b->over = true;
        return;
    }
    d->log_wd[0] = v;
    d->log_wd[1] = w;
    for (unsigned i = 0; i < d->list_size; i++) {
        for (unsigned c = 0; c < 3; c++) {
            d->weight[i][c] = 1 << d->log_wd[c != 0];
            d->offset[i][c] = 0;
        }
        if (cmu_h264_bit(b)) {
            d->weight[i][0] = cmu_h264_clip(cmu_h264_se(b), -128, 127);
            d->offset[i][0] = cmu_h264_clip(cmu_h264_se(b), -128, 127);
        }
        if (cmu_h264_bit(b)) {
            for (unsigned c = 1; c < 3; c++) {
                d->weight[i][c] = cmu_h264_clip(cmu_h264_se(b), -128, 127);
                d->offset[i][c] = cmu_h264_clip(cmu_h264_se(b), -128, 127);
            }
        }
    }
}

/* First slice of a picture: frame store, gaps in frame_num. */
static inline bool cmu_h264_start_picture(CmuH264 *d, int sps, int frame_num)
{
    const CmuH264Sps *s = &d->sps[sps];
    int limit = 1 << s->frame_num_bits;

    if (d->active != sps || d->width_mbs != s->width_mbs || d->height_mbs != s->height_mbs) {
        if (!d->idr) {
            cmu_h264_fail(d, CMU_H264_MISSING_REFERENCE, "stream does not start with an IDR picture");
            return false;
        }
        if (!cmu_h264_activate(d, sps)) {
            return false;
        }
    }
    if (d->idr) {
        d->prev_ref_frame_num = 0;
        for (int i = 0; i < CMU_H264_FRAMES; i++) {
            d->frame[i].reference = 0;
        }
    } else if (frame_num != d->prev_ref_frame_num && frame_num != (d->prev_ref_frame_num + 1) % limit) {
        int missing = (d->prev_ref_frame_num + 1) % limit, count = (frame_num - missing + limit) % limit;
        if (!s->gaps) {
            cmu_h264_fail(d, CMU_H264_MISSING_REFERENCE, "gap in frame_num");
            return false;
        }
        for (missing = count > 16 ? (frame_num - 16 + limit) % limit : missing; missing != frame_num; missing = (missing + 1) % limit) {
            int i;
            d->frame_num = missing;
            cmu_h264_sliding_window(d);
            i = cmu_h264_free_frame(d);
            if (i < 0) {
                break;
            }
            d->frame[i].reference = 1;
            d->frame[i].missing = true;
            d->frame[i].frame_num = missing;
            d->prev_ref_frame_num = missing;
        }
    }
    d->frame_num = frame_num;
    d->current = cmu_h264_free_frame(d);
    if (d->current < 0) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, "too many reference frames");
        return false;
    }
    d->frame[d->current].missing = false;
    memset(d->mb, 0, sizeof(*d->mb) * d->width_mbs * d->height_mbs);
    d->started = true;
    return true;
}

static inline void cmu_h264_parse_slice(CmuH264 *d, unsigned nal, unsigned importance)
{
    CmuH264Bits *b = &d->bits;
    uint32_t first = cmu_h264_ue(b), type = cmu_h264_ue(b), id = cmu_h264_ue(b), v;
    const CmuH264Sps *s;
    int frame_num;

    if (b->over || type > 9 || id > 255 || !d->pps[id].valid) {
        cmu_h264_fail(d, b->over || type > 9 || id > 255 ? CMU_H264_DAMAGED : CMU_H264_MISSING_REFERENCE, "slice header");
        return;
    }
    d->p = &d->pps[id];
    s = &d->sps[d->p->sps];
    type %= 5;
    if (type != 0 && type != 2) {
        cmu_h264_fail(d, CMU_H264_UNSUPPORTED, type == 1 ? "B slice" : "switching slice");
        return;
    }
    if (!s->valid || s->result || d->p->result) {
        cmu_h264_fail(d, CMU_H264_UNSUPPORTED, "sample format, interlace or slice groups");
        return;
    }
    d->slice_p = type == 0;
    frame_num = cmu_h264_u(b, s->frame_num_bits);
    if (!d->started) {
        d->idr = nal == 5;
        d->reference = importance != 0;
        if (d->idr && frame_num) {
            cmu_h264_fail(d, CMU_H264_DAMAGED, "slice header");
            return;
        }
        if (!cmu_h264_start_picture(d, d->p->sps, frame_num)) {
            return;
        }
        d->slice = 0;
    } else if (d->active != d->p->sps || d->frame_num != frame_num || d->idr != (nal == 5)) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, "slices of two pictures");
        return;
    }
    if (nal == 5) {
        cmu_h264_ue(b);
        if (d->slice_p) {
            cmu_h264_fail(d, CMU_H264_DAMAGED, "P slice in an IDR picture");
            return;
        }
    }
    if (s->poc_type == 0) {
        cmu_h264_u(b, s->poc_lsb_bits);
        if (d->p->pic_order_present) {
            cmu_h264_se(b);
        }
    } else if (s->poc_type == 1 && !s->delta_pic_order_always_zero) {
        cmu_h264_se(b);
        if (d->p->pic_order_present) {
            cmu_h264_se(b);
        }
    }
    if (d->p->redundant && cmu_h264_ue(b)) {
        return;                                 /* redundant copy */
    }
    if (d->slice_p) {
        d->list_size = d->p->refs;
        if (cmu_h264_bit(b)) {
            d->list_size = (v = cmu_h264_ue(b)) + 1;
            if (v > 31) {
                cmu_h264_fail(d, CMU_H264_DAMAGED, "slice header");
                return;
            }
        }
        cmu_h264_first_list(d);
        if (cmu_h264_bit(b)) {
            cmu_h264_modify_list(d, b);
        }
        if (d->p->weighted) {
            cmu_h264_weights(d, b);
        }
    }
    if (importance) {
        d->marking_size = 0;
        d->adaptive = d->long_term_idr = false;
        if (nal == 5) {
            cmu_h264_bit(b);
            d->long_term_idr = cmu_h264_bit(b);
        } else if ((d->adaptive = cmu_h264_bit(b))) {
            while ((v = cmu_h264_ue(b)) && !b->over) {
                unsigned n = d->marking_size;
                if (v > 6 || n == sizeof(d->marking) / sizeof(d->marking[0])) {
                    b->over = true;
                    break;
                }
                d->marking[n].op = v;
                d->marking[n].a = v == 5 ? 0 : cmu_h264_ue(b) & 0xffff;
                d->marking[n].b = v == 3 ? cmu_h264_ue(b) & 0xffff : 0;
                d->marking_size++;
            }
        }
    }
    d->cabac_init = 0;
    if (d->p->cabac && d->slice_p) {
        d->cabac_init = v = cmu_h264_ue(b);
        b->over |= v > 2;
    }
    d->qp = d->p->qp + cmu_h264_clip(cmu_h264_se(b), -100, 100);
    d->deblock = 0;
    d->alpha = d->beta = 0;
    if (d->p->deblocking_control) {
        d->deblock = v = cmu_h264_ue(b);
        b->over |= v > 2;
        if (v != 1) {
            d->alpha = 2 * cmu_h264_clip(cmu_h264_se(b), -6, 6);
            d->beta = 2 * cmu_h264_clip(cmu_h264_se(b), -6, 6);
        }
    }
    if (b->over || d->qp < 0 || d->qp > 51 || first != d->decoded) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, first != d->decoded ? "macroblocks missing" : "slice header");
        return;
    }
    d->slice++;
    d->slices++;
    d->slice_types |= d->slice_p ? 1 : 2;
    cmu_h264_levels(d);
    cmu_h264_slice_data(d, first);
}

/* Next start code at or after from: offset of its 00 00 01, or size. */
static inline size_t cmu_h264_start_code(const uint8_t *data, size_t size, size_t from)
{
    for (size_t i = from; i + 3 <= size; i++) {
        if (!data[i] && !data[i + 1] && data[i + 2] == 1) {
            return i;
        }
    }
    return size;
}

/* Decodes one picture from an Annex B stream. used: bytes that belong to it. The
 * end of data ends the last NAL unit. headers_only stops after parameter sets,
 * before the first slice; NO_PICTURE then means none was found.
 * cut: nothing follows the picture, so more data may belong to it.
 */
static inline CmuH264Result cmu_h264_decode(CmuH264 *d, const uint8_t *data, size_t size, bool headers_only, size_t *used)
{
    size_t at = cmu_h264_start_code(data, size, 0);

    d->result = CMU_H264_OK;
    d->reason = NULL;
    d->started = false;
    d->decoded = d->intra = d->skipped = d->slices = d->slice_types = 0;
    if (d->rbsp_size < size) {
        free(d->rbsp);
        d->rbsp = malloc(size);
        d->rbsp_size = d->rbsp ? size : 0;
        if (!d->rbsp) {
            *used = 0;
            return CMU_H264_NO_MEMORY;
        }
    }
    while (at < size) {
        size_t begin = at + 3, end = cmu_h264_start_code(data, size, begin);
        unsigned nal, importance;
        if (begin == size) {
            break;
        }
        nal = data[begin] & 31;
        importance = data[begin] >> 5 & 3;
        if (nal == 1 || nal == 5 || (nal >= 2 && nal <= 4)) {
            if (headers_only) {
                *used = at;
                return CMU_H264_OK;
            }
            /* first_mb_in_slice 0 is a single 1 bit. */
            if (d->slices && begin + 1 < end && data[begin + 1] & 0x80) {
                break;
            }
            d->bits = cmu_h264_unescape(d->rbsp, data + begin + 1, end - begin - 1);
            if (nal >= 2 && nal <= 4) {
                cmu_h264_fail(d, CMU_H264_UNSUPPORTED, "data partitions");
                d->slices += !d->slices;
            } else if (d->result == CMU_H264_OK) {
                cmu_h264_parse_slice(d, nal, importance);
                if (!d->slices) {
                    d->slices = 1;              /* A refused picture is still one picture. */
                }
            }
        } else if (nal == 7 || nal == 8 || nal == 9) {
            if (d->slices) {
                break;
            }
            if (nal != 9) {
                CmuH264Bits b = cmu_h264_unescape(d->rbsp, data + begin + 1, end - begin - 1);
                (nal == 7 ? cmu_h264_parse_sps : cmu_h264_parse_pps)(d, &b);
            }
        }
        at = end;
    }
    *used = at;
    d->cut = at == size || at + 3 == size;
    if (!d->slices) {
        return CMU_H264_NO_PICTURE;
    }
    if (d->result == CMU_H264_OK && d->decoded != d->width_mbs * d->height_mbs) {
        cmu_h264_fail(d, CMU_H264_DAMAGED, "macroblocks missing");
    }
    if (d->result == CMU_H264_OK) {
        cmu_h264_deblock(d);
        if (d->reference) {
            cmu_h264_mark(d);
        }
    }
    return d->result;
}

#endif
