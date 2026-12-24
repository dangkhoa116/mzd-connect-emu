/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded model of the i.MX6 VPU (CODA960) as the original libvpu.so.4 drives it:
 * firmware start, H.264 decoding instances, stream ring, frame buffers and display
 * flags. Register names follow Linux v4.19 drivers/media/platform/coda (GPLv2+);
 * offsets and the parameter table were checked against the library's own accesses.
 * The downloaded firmware is not run. The JPEG unit, encoders, other codecs,
 * rotation, tiled and field layouts are not modelled. Version, buffer counts and
 * output without reorder delay are assumptions.
 */
#ifndef CMU_VPU_BIT_H
#define CMU_VPU_BIT_H
#ifndef CMU_H264_DECODER_H
#include "h264-decoder.h"
#endif

enum {
    CMU_VPU_REGISTERS = 0x4000, CMU_VPU_INSTANCES = 4, CMU_VPU_BUFFERS = 32,
    CMU_VPU_MAX_STREAM = 8 << 20,
};
#define CMU_VPU_VERSION 0xf0203101u         /* CODA960, 3.1.1: assumed */

/* Registers */
enum {
    CMU_BIT_CODE_RUN = 0x000, CMU_BIT_INT_CLEAR = 0x00c, CMU_BIT_INT_STATUS = 0x010, CMU_BIT_CUR_PC = 0x018,
    CMU_BIT_SW_RESET_STATUS = 0x034, CMU_BIT_PARA_BUF = 0x108, CMU_BIT_FRAME_MEM_CTRL = 0x110,
    CMU_BIT_STREAM_PARAM = 0x114, CMU_BIT_RD_PTR = 0x120, CMU_BIT_WR_PTR = 0x124,
    CMU_BIT_FRAME_START = 0x144, CMU_BIT_FRAME_END = 0x148, CMU_BIT_DISPLAY_FLAGS = 0x150,
    CMU_BIT_BUSY = 0x160, CMU_BIT_COMMAND = 0x164, CMU_BIT_INDEX = 0x168, CMU_BIT_STANDARD = 0x16c,
    CMU_BIT_INT_ENABLE = 0x170, CMU_BIT_INT_REASON = 0x174, CMU_BIT_AUX_STANDARD = 0x178,
    CMU_GDI_BUS_STATUS = 0x10f4,
};

/* Commands */
enum {
    CMU_VPU_SEQ_INIT = 1, CMU_VPU_SEQ_END = 2, CMU_VPU_PIC_RUN = 3, CMU_VPU_SET_FRAMES = 4, CMU_VPU_FLUSH = 8,
    CMU_VPU_SLEEP = 10, CMU_VPU_WAKE = 11, CMU_VPU_GET_VERSION = 15,
};

/* Picture results */
#define CMU_VPU_NONE_LEFT 0xffffffffu       /* display: stream finished; decoded: no free buffer */
#define CMU_VPU_SKIPPED 0xfffffffeu
#define CMU_VPU_NO_DISPLAY 0xfffffffdu

typedef bool (*CmuVpuRead)(void *opaque, uint32_t physical, void *data, size_t size);
typedef bool (*CmuVpuWrite)(void *opaque, uint32_t physical, const void *data, size_t size);

typedef struct CmuVpuInstance {
    bool open;
    CmuH264 h264;
    uint32_t start, size;                   /* stream ring */
    unsigned buffers, stride;
    bool interleaved;
    uint32_t plane[CMU_VPU_BUFFERS][3];
    uint8_t buffer_of[CMU_H264_FRAMES];     /* guest buffer of each decoded frame */
} CmuVpuInstance;

typedef struct CmuVpu {
    uint32_t reg[CMU_VPU_REGISTERS / 4];
    CmuVpuInstance *instance[CMU_VPU_INSTANCES];
    CmuVpuRead read;
    CmuVpuWrite write;
    void *opaque;
    bool irq;
    bool pending;                           /* PIC_RUN decoded, completion not yet signalled */
    uint8_t *stream;
    size_t stream_size;
    uint64_t pictures, refused;
    const char *reason;                     /* last refusal */
} CmuVpu;

static inline uint32_t *cmu_vpu_reg(CmuVpu *v, uint32_t offset) { return &v->reg[offset / 4]; }

static inline void cmu_vpu_close(CmuVpu *v, unsigned index)
{
    if (v->instance[index]) {
        cmu_h264_reset(&v->instance[index]->h264);
        free(v->instance[index]);
        v->instance[index] = NULL;
    }
}

static inline void cmu_vpu_reset(CmuVpu *v)
{
    for (unsigned i = 0; i < CMU_VPU_INSTANCES; i++) {
        cmu_vpu_close(v, i);
    }
    free(v->stream);
    v->stream = NULL;
    v->stream_size = 0;
    memset(v->reg, 0, sizeof(v->reg));
    v->irq = v->pending = false;
}

/* Copies the unread part of the ring. False: bad pointers or memory. */
static inline bool cmu_vpu_fetch(CmuVpu *v, const CmuVpuInstance *n, size_t *size)
{
    uint32_t rd = *cmu_vpu_reg(v, CMU_BIT_RD_PTR), wr = *cmu_vpu_reg(v, CMU_BIT_WR_PTR), first;

    if (!n->size || n->size > CMU_VPU_MAX_STREAM || rd < n->start || rd - n->start >= n->size ||
        wr < n->start || wr - n->start > n->size) {
        return false;
    }
    *size = wr >= rd ? wr - rd : n->size - (rd - wr);
    if (v->stream_size < n->size) {
        free(v->stream);
        v->stream = malloc(n->size);
        v->stream_size = v->stream ? n->size : 0;
        if (!v->stream) {
            return false;
        }
    }
    first = wr >= rd ? wr - rd : n->start + n->size - rd;
    return (!first || v->read(v->opaque, rd, v->stream, first)) &&
           (*size == first || v->read(v->opaque, n->start, v->stream + first, *size - first));
}

static inline void cmu_vpu_consume(CmuVpu *v, const CmuVpuInstance *n, size_t used)
{
    uint32_t *rd = cmu_vpu_reg(v, CMU_BIT_RD_PTR);
    *rd = n->start + (uint32_t)((*rd - n->start + used) % n->size);
}

static inline bool cmu_vpu_stream_end(CmuVpu *v) { return *cmu_vpu_reg(v, CMU_BIT_STREAM_PARAM) & 4; }

static inline void cmu_vpu_seq_init(CmuVpu *v, CmuVpuInstance *n)
{
    size_t size, used;
    const CmuH264Sps *s;

    n->start = *cmu_vpu_reg(v, 0x180);
    n->size = *cmu_vpu_reg(v, 0x184) << 10;
    for (uint32_t r = 0x1c0; r < 0x200; r += 4) {
        *cmu_vpu_reg(v, r) = 0;
    }
    if (*cmu_vpu_reg(v, CMU_BIT_STANDARD) || *cmu_vpu_reg(v, CMU_BIT_AUX_STANDARD)) {
        v->reason = "only H.264 decoding is modelled";
        v->refused++;
        return;
    }
    if (!cmu_vpu_fetch(v, n, &size)) {
        v->reason = "stream ring";
        v->refused++;
        return;
    }
    cmu_h264_decode(&n->h264, v->stream, size, true, &used);
    if (n->h264.last_sps < 0) {
        *cmu_vpu_reg(v, 0x1c0) = cmu_vpu_stream_end(v) ? 0 : 0x10;      /* more data needed */
        return;
    }
    s = &n->h264.sps[n->h264.last_sps];
    if (s->result) {
        v->reason = "sample format, size or interlace";
        v->refused++;
        return;
    }
    /* The parameter sets stay in the ring: the first picture run reads them again. */
    *cmu_vpu_reg(v, 0x1c4) = s->width_mbs * 16 << 16 | s->height_mbs * 16;
    *cmu_vpu_reg(v, 0x1c8) = s->aspect_idc == 255 ? (uint32_t)s->aspect[0] << 16 | s->aspect[1] : s->aspect_idc;
    *cmu_vpu_reg(v, 0x1cc) = (s->refs ? s->refs : 1) + 2;
    *cmu_vpu_reg(v, 0x1d0) = 0;
    if (s->cropped) {
        *cmu_vpu_reg(v, 0x1d8) = (uint32_t)s->crop[0] << 16 | s->crop[1];
        *cmu_vpu_reg(v, 0x1dc) = (uint32_t)s->crop[2] << 16 | s->crop[3];
    }
    *cmu_vpu_reg(v, 0x1e4) = s->time_scale;
    *cmu_vpu_reg(v, 0x1e8) = s->units_in_tick * 2;
    *cmu_vpu_reg(v, 0x1ec) = s->profile | s->level << 8 | 1 << 17 | (s->constraints >> 7 & 1) << 19 |
                             (s->constraints >> 6 & 1) << 20 | (s->constraints >> 5 & 1) << 21 | (s->constraints >> 4 & 1) << 22;
    *cmu_vpu_reg(v, 0x1c0) = 1;
}

static inline void cmu_vpu_set_frames(CmuVpu *v, CmuVpuInstance *n)
{
    uint32_t count = *cmu_vpu_reg(v, 0x180), stride = *cmu_vpu_reg(v, 0x184) & 0xffff;
    uint32_t control = *cmu_vpu_reg(v, CMU_BIT_FRAME_MEM_CTRL), table[CMU_VPU_BUFFERS * 3];

    n->buffers = 0;
    n->interleaved = control >> 2 & 1;
    if (count > CMU_VPU_BUFFERS || (control >> 9 & 7) || !stride || stride & 7 ||
        !v->read(v->opaque, *cmu_vpu_reg(v, CMU_BIT_PARA_BUF), table, sizeof(table))) {
        v->reason = "frame buffers";
        v->refused++;
        return;
    }
    /* Y, Cb, Cr of each buffer; the two words of each 64 bits are swapped. */
    for (unsigned i = 0; i < count * 3; i++) {
        n->plane[i / 3][i % 3] = table[i ^ 1];
    }
    n->stride = stride;
    n->buffers = count;
}

static inline int cmu_vpu_free_buffer(CmuVpu *v, const CmuVpuInstance *n)
{
    uint32_t busy = *cmu_vpu_reg(v, CMU_BIT_DISPLAY_FLAGS);
    for (unsigned i = 0; i < CMU_H264_FRAMES; i++) {
        if (n->h264.frame[i].reference && !n->h264.frame[i].missing) {
            busy |= 1u << n->buffer_of[i];
        }
    }
    for (unsigned i = 0; i < n->buffers; i++) {
        if (!(busy >> i & 1)) {
            return i;
        }
    }
    return -1;
}

static inline bool cmu_vpu_store(CmuVpu *v, const CmuVpuInstance *n, unsigned buffer)
{
    const CmuH264 *h = &n->h264;
    const CmuH264Frame *f = &h->frame[h->current];
    unsigned width = h->width_mbs * 16, height = h->height_mbs * 16;
    const uint32_t *to = n->plane[buffer];
    uint8_t row[CMU_H264_MAX_WIDTH];
    bool ok = n->stride >= width;

    for (unsigned y = 0; ok && y < height; y++) {
        ok = v->write(v->opaque, to[0] + y * n->stride, f->plane[0] + (size_t)y * width, width);
    }
    for (unsigned y = 0; ok && y < height / 2; y++) {
        const uint8_t *cb = f->plane[1] + (size_t)y * width / 2, *cr = f->plane[2] + (size_t)y * width / 2;
        if (n->interleaved) {
            for (unsigned x = 0; x < width / 2; x++) {
                row[2 * x] = cb[x];
                row[2 * x + 1] = cr[x];
            }
            ok = v->write(v->opaque, to[1] + y * n->stride, row, width);
        } else {
            ok = v->write(v->opaque, to[1] + y * (n->stride / 2), cb, width / 2) &&
                 v->write(v->opaque, to[2] + y * (n->stride / 2), cr, width / 2);
        }
    }
    return ok;
}

static inline void cmu_vpu_picture(CmuVpu *v, CmuVpuInstance *n)
{
    CmuH264 *h = &n->h264;
    uint32_t start = *cmu_vpu_reg(v, CMU_BIT_RD_PTR);
    const CmuH264Sps *s;
    CmuH264Result result;
    size_t size, used;
    int buffer;

    for (uint32_t r = 0x1bc; r < 0x200; r += 4) {
        *cmu_vpu_reg(v, r) = 0;
    }
    *cmu_vpu_reg(v, 0x19c) = 0xffffffff;            /* no frame packing message */
    *cmu_vpu_reg(v, 0x1a0) = *cmu_vpu_reg(v, 0x1a4) = 0;
    *cmu_vpu_reg(v, 0x1c4) = CMU_VPU_NO_DISPLAY;
    *cmu_vpu_reg(v, 0x1dc) = CMU_VPU_SKIPPED;
    *cmu_vpu_reg(v, CMU_BIT_FRAME_START) = *cmu_vpu_reg(v, CMU_BIT_FRAME_END) = start;
    if (!n->buffers || !cmu_vpu_fetch(v, n, &size)) {
        v->reason = n->buffers ? "stream ring" : "no frame buffers";
        v->refused++;
        return;
    }
    if ((buffer = cmu_vpu_free_buffer(v, n)) < 0) {
        *cmu_vpu_reg(v, 0x1d8) = 1;
        *cmu_vpu_reg(v, 0x1dc) = CMU_VPU_NONE_LEFT;
        return;
    }
    result = cmu_h264_decode(h, v->stream, size, false, &used);
    if (result == CMU_H264_NO_PICTURE || (result == CMU_H264_DAMAGED && h->cut)) {
        /* Nothing, or a picture whose end is not there yet. */
        if (!cmu_vpu_stream_end(v)) {
            *cmu_vpu_reg(v, 0x1d8) = 0x10;
            return;
        }
        cmu_vpu_consume(v, n, size);
        if (result == CMU_H264_NO_PICTURE) {
            *cmu_vpu_reg(v, 0x1d8) = 1;
            *cmu_vpu_reg(v, 0x1c4) = *cmu_vpu_reg(v, 0x1dc) = CMU_VPU_NONE_LEFT;
            return;
        }
    } else {
        /* Zeros at the end may begin a start code whose rest is not there yet. */
        for (unsigned i = 0; used == size - i && i < 3 && used && !v->stream[used - 1]; i++) {
            used--;
        }
        cmu_vpu_consume(v, n, used);
    }
    *cmu_vpu_reg(v, CMU_BIT_FRAME_END) = *cmu_vpu_reg(v, CMU_BIT_RD_PTR);
    if (result == CMU_H264_OK) {
        n->buffer_of[h->current] = buffer;
    }
    if (result != CMU_H264_OK || !cmu_vpu_store(v, n, buffer)) {
        v->reason = result ? h->reason : "frame buffer memory";
        v->refused++;
        *cmu_vpu_reg(v, 0x1c8) = h->width_mbs * h->height_mbs - h->decoded;
        return;
    }
    s = &h->sps[h->active];
    *cmu_vpu_reg(v, CMU_BIT_DISPLAY_FLAGS) |= 1u << buffer;
    *cmu_vpu_reg(v, 0x1bc) = h->width_mbs * 16 << 16 | h->height_mbs * 16;
    *cmu_vpu_reg(v, 0x1c4) = *cmu_vpu_reg(v, 0x1dc) = buffer;
    *cmu_vpu_reg(v, 0x1cc) = (h->slice_types & 1) | (h->idr ? 0 : 1 << 6);
    *cmu_vpu_reg(v, 0x1d4) = h->qp;
    *cmu_vpu_reg(v, 0x1d8) = 1;
    if (s->cropped) {
        *cmu_vpu_reg(v, 0x1e0) = (uint32_t)s->crop[0] << 16 | s->crop[1];
        *cmu_vpu_reg(v, 0x1e4) = (uint32_t)s->crop[2] << 16 | s->crop[3];
    }
    v->pictures++;
}

static inline void cmu_vpu_command(CmuVpu *v, uint32_t command)
{
    unsigned index = *cmu_vpu_reg(v, CMU_BIT_INDEX) & (CMU_VPU_INSTANCES - 1);
    CmuVpuInstance *n = v->instance[index];

    if (command == CMU_VPU_SEQ_INIT) {
        cmu_vpu_close(v, index);
        n = v->instance[index] = calloc(1, sizeof(*n));
        if (n) {
            cmu_h264_reset(&n->h264);
        }
    }
    *cmu_vpu_reg(v, CMU_BIT_BUSY) = 0;
    switch (command) {
    case CMU_VPU_SEQ_INIT:
        if (n) {
            cmu_vpu_seq_init(v, n);
        } else {
            *cmu_vpu_reg(v, 0x1c0) = 0;
        }
        break;
    case CMU_VPU_SEQ_END:
        cmu_vpu_close(v, index);
        break;
    case CMU_VPU_PIC_RUN:
        if (n) {
            cmu_vpu_picture(v, n);
        } else {
            *cmu_vpu_reg(v, 0x1d8) = 0;
            *cmu_vpu_reg(v, 0x1c4) = CMU_VPU_NO_DISPLAY;
            *cmu_vpu_reg(v, 0x1dc) = CMU_VPU_SKIPPED;
            v->reason = "no sequence";
            v->refused++;
        }
        *cmu_vpu_reg(v, CMU_BIT_BUSY) = 1;
        v->pending = true;
        break;
    case CMU_VPU_SET_FRAMES:
        if (n) {
            cmu_vpu_set_frames(v, n);
        }
        break;
    case CMU_VPU_FLUSH:
        if (n) {
            *cmu_vpu_reg(v, CMU_BIT_RD_PTR) = n->start;
        }
        break;
    case CMU_VPU_GET_VERSION:
        *cmu_vpu_reg(v, 0x1c0) = CMU_VPU_VERSION;
        *cmu_vpu_reg(v, 0x1c4) = 0;
        break;
    case 0: case CMU_VPU_SLEEP: case CMU_VPU_WAKE:      /* 0: the driver clears the register */
        break;
    default:
        v->reason = "command";
        v->refused++;
        break;
    }
}

/* Ends a picture run: called some time after pending was set. */
static inline void cmu_vpu_finish(CmuVpu *v)
{
    if (!v->pending) {
        return;
    }
    v->pending = false;
    *cmu_vpu_reg(v, CMU_BIT_BUSY) = 0;
    if (*cmu_vpu_reg(v, CMU_BIT_INT_ENABLE) >> CMU_VPU_PIC_RUN & 1) {
        *cmu_vpu_reg(v, CMU_BIT_INT_REASON) |= 1u << CMU_VPU_PIC_RUN;
        *cmu_vpu_reg(v, CMU_BIT_INT_STATUS) = 1;
        v->irq = true;
    }
}

static inline uint32_t cmu_vpu_read(CmuVpu *v, uint32_t offset)
{
    if (offset >= CMU_VPU_REGISTERS) {
        return 0;
    }
    switch (offset) {
    case CMU_BIT_SW_RESET_STATUS:
        return 0;
    case CMU_GDI_BUS_STATUS:
        return 0x77;                        /* bus idle */
    default:
        return *cmu_vpu_reg(v, offset);
    }
}

static inline void cmu_vpu_write(CmuVpu *v, uint32_t offset, uint32_t value)
{
    if (offset >= CMU_VPU_REGISTERS) {
        return;
    }
    switch (offset) {
    case CMU_BIT_CODE_RUN:
        *cmu_vpu_reg(v, offset) = value & 1;
        *cmu_vpu_reg(v, CMU_BIT_CUR_PC) = value & 1;    /* not zero: firmware running */
        *cmu_vpu_reg(v, CMU_BIT_BUSY) = 0;
        break;
    case CMU_BIT_INT_CLEAR:
        if (value & 1) {
            *cmu_vpu_reg(v, CMU_BIT_INT_STATUS) = 0;
            v->irq = false;
        }
        break;
    case CMU_BIT_INT_STATUS: case CMU_BIT_CUR_PC:
        break;
    case CMU_BIT_COMMAND:
        *cmu_vpu_reg(v, offset) = value;
        if (!v->pending) {
            cmu_vpu_command(v, value);
        }
        break;
    default:
        *cmu_vpu_reg(v, offset) = value;
        break;
    }
}

#endif
