/* SPDX-License-Identifier: GPL-2.0-or-later
 * Stand-in for the car's analogue reverse camera and its ADV7182 video decoder.
 * Only what the original driver and services read is modelled: identity, lock
 * and standard. Every other register just keeps its value. The picture is made
 * up here: NTSC size (720x486), two fields per frame, colour bars, and a white block that
 * moves one step with every field. No sync, noise, or picture controls.
 *
 * Also the video deinterlacer of the display unit, for its use with a camera:
 * previous, current and next field in, whole frames out. The real filter has more
 * lines and a motion measure we do not know. Here a missing pixel is the mean of
 * the fields before and after where these agree, else the mean of the lines above
 * and below.
 */
#ifndef CMU_CAMERA_H
#define CMU_CAMERA_H
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#ifndef CMU_IPU_OVERLAY_H
#include "ipu-overlay.h"
#endif

enum { CMU_CAMERA_WIDTH = 720, CMU_CAMERA_HEIGHT = 486, CMU_CAMERA_ADDRESS = 0x20 };

typedef struct CmuDecoder {
    uint8_t map[4][256], at;    /* register 0x0e chooses the map; 0x00-0x0f shown in all */
    bool addressed, signal;
} CmuDecoder;

static inline uint8_t *cmu_decoder_cell(CmuDecoder *d, uint8_t reg)
{
    unsigned sub = d->map[0][0x0e] >> 5 & 7;
    return &d->map[reg < 0x10 ? 0 : sub == 1 ? 1 : sub == 2 ? 2 : sub == 4 ? 3 : 0][reg];
}

static inline void cmu_decoder_start(CmuDecoder *d)
{
    d->addressed = false;
}

static inline void cmu_decoder_write(CmuDecoder *d, uint8_t value)
{
    if (!d->addressed) {
        d->at = value;
        d->addressed = true;
    } else {
        *cmu_decoder_cell(d, d->at++) = value;
    }
}

static inline uint8_t cmu_decoder_read(CmuDecoder *d)
{
    uint8_t reg = d->at++;

    if (!(d->map[0][0x0e] & 0xe0)) {
        switch (reg) {
        case 0x10: return d->signal ? 0x05 : 0;     /* locked, colour carrier locked, NTSC M */
        case 0x11: return 0x40;                     /* the revision the driver expects */
        case 0x13: return d->signal ? 0x69 : 0;     /* line lock, normal field length, interlaced */
        }
    }
    return *cmu_decoder_cell(d, reg);
}

/* One pixel as Y, U, V: seven 75 % bars, grey steps in the lowest quarter. */
static inline void cmu_camera_pixel(unsigned x, unsigned y, unsigned field, uint8_t out[3])
{
    static const uint8_t bars[8][3] = {
        { 180, 128, 128 }, { 162, 44, 142 }, { 131, 156, 44 }, { 112, 72, 58 },
        { 84, 184, 198 }, { 65, 100, 212 }, { 35, 212, 114 }, { 16, 128, 128 } };
    unsigned block = field * 4 % (CMU_CAMERA_WIDTH - 40);

    if (y >= 200 && y < 240 && x >= block && x < block + 40) {
        out[0] = 235, out[1] = out[2] = 128;
    } else if (y >= CMU_CAMERA_HEIGHT * 3 / 4) {
        out[0] = 16 + x * 8 / CMU_CAMERA_WIDTH * 27, out[1] = out[2] = 128;
    } else {
        memcpy(out, bars[x * 7 / CMU_CAMERA_WIDTH], 3);
    }
}

/* Line y of a frame, as U Y V Y. The odd lines are the later field. */
static inline void cmu_camera_line(unsigned y, unsigned frame, uint8_t *out)
{
    uint8_t p[3];

    for (unsigned x = 0; x < CMU_CAMERA_WIDTH; x++) {
        cmu_camera_pixel(x, y, frame * 2 + (y & 1), p);
        out[x * 2 + 1] = p[0];
        if (!(x & 1)) {
            out[x * 2] = p[1];
            out[x * 2 + 2] = p[2];
        }
    }
}

typedef struct CmuFields {
    CmuIpuImage previous, current, next;
    bool current_is_odd, always_moving;
    CmuIpuRead read;
    CmuIpuWrite write;
    void *opaque;
} CmuFields;

enum { CMU_FIELDS_STILL = 8 };      /* largest difference that counts as no motion */

/* The frame made of three packed fields, as an image to read through cmu_fields_read. */
static inline CmuIpuResult cmu_fields_image(const CmuFields *f, CmuIpuImage *image)
{
    const CmuIpuImage *c = &f->current;

    if (c->bytes_per_pixel != 2 || !cmu_ipu_is_yuv(c)) {
        return CMU_IPU_UNSUPPORTED;
    }
    if (c->height * 2 > CMU_IPU_MAX_SIDE || f->previous.width != c->width || f->next.width != c->width ||
        f->previous.height != c->height || f->next.height != c->height ||
        f->previous.format != c->format || f->next.format != c->format) {
        return CMU_IPU_BAD_GEOMETRY;
    }
    *image = *c;
    image->base = 0;
    image->height = c->height * 2;
    image->stride = c->width * 2;
    return CMU_IPU_OK;
}

static inline bool cmu_fields_line(const CmuFields *f, const CmuIpuImage *m, uint32_t y, uint8_t *out)
{
    return f->read(f->opaque, m->base + y * m->stride, out, m->width * 2);
}

static inline bool cmu_fields_read(void *opaque, uint32_t address, void *data, size_t size)
{
    const CmuFields *f = opaque;
    uint32_t bytes = f->current.width * 2, y = address / bytes, half = y / 2, above, below;
    uint8_t a[CMU_IPU_MAX_SIDE * 2], b[CMU_IPU_MAX_SIDE * 2], p[CMU_IPU_MAX_SIDE * 2], n[CMU_IPU_MAX_SIDE * 2];
    uint8_t *out = data;

    if (address % bytes || size != bytes || half >= f->current.height) {
        return false;
    }
    if ((y & 1) == f->current_is_odd) {
        return cmu_fields_line(f, &f->current, half, out);
    }
    above = f->current_is_odd ? (half ? half - 1 : 0) : half;
    below = f->current_is_odd ? half : half + 1 < f->current.height ? half + 1 : half;
    if (!cmu_fields_line(f, &f->current, above, a) || !cmu_fields_line(f, &f->current, below, b) ||
        (!f->always_moving && (!cmu_fields_line(f, &f->previous, half, p) || !cmu_fields_line(f, &f->next, half, n)))) {
        return false;
    }
    for (uint32_t i = 0; i < bytes; i++) {
        bool still = !f->always_moving && (p[i] > n[i] ? p[i] - n[i] : n[i] - p[i]) <= CMU_FIELDS_STILL;
        out[i] = still ? (p[i] + n[i] + 1) / 2 : (a[i] + b[i] + 1) / 2;
    }
    return true;
}

static inline bool cmu_fields_write(void *opaque, uint32_t address, const void *data, size_t size)
{
    const CmuFields *f = opaque;
    return f->write(f->opaque, address, data, size);
}
#endif
