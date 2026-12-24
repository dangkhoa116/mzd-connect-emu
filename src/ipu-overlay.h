/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded IPUv3 image converter and display processor subset: what the original
 * V4L2 output driver needs to put video over or under the user interface.
 * Field and register layouts: Linux v4.19 drivers/gpu/ipu-v3 (ipu-cpmem.c,
 * ipu-ic.c, ipu-dp.c; GPLv2+). Bilinear phase, 2:1 and 4:1 averaging, chroma
 * replication and final rounding are assumptions. Everything else is refused.
 */
#ifndef CMU_IPU_OVERLAY_H
#define CMU_IPU_OVERLAY_H
#ifndef CMU_IPU_SCANOUT_H
#include "ipu-scanout.h"
#endif
#include <string.h>

typedef bool (*CmuIpuWrite)(void *opaque, uint32_t physical, const void *data, size_t size);

enum { CMU_IPU_YUV420 = 2, CMU_IPU_NV12 = 4, CMU_IPU_RGB = 7, CMU_IPU_YUYV = 8, CMU_IPU_UYVY = 10 };
enum { CMU_IPU_MAX_SIDE = 1024 };

typedef struct CmuIpuImage {
    uint32_t format, width, height, stride, chroma_stride, base, u, v, bytes_per_pixel;
    uint8_t bits[3], shift[3];      /* RGB components, from bit 0 of the pixel */
} CmuIpuImage;

static inline bool cmu_ipu_is_yuv(const CmuIpuImage *image)
{
    return image->format != CMU_IPU_RGB;
}

/* buffer is 0 or 1. Offsets, scrolling, interlace, rotation, flips, band mode
 * and per-pixel alpha channels are refused. */
static inline CmuIpuResult cmu_ipu_image(const uint32_t cpmem[16], unsigned buffer, CmuIpuImage *image)
{
    CmuIpuImage m = {0};
    uint32_t bpp = cmu_ipu_field(cpmem, 0, 107, 3);
    bool planar;

    if (buffer > 1) {
        return CMU_IPU_BAD_ARGUMENT;
    }
    m.format = cmu_ipu_field(cpmem, 1, 85, 4);
    planar = m.format == CMU_IPU_YUV420 || m.format == CMU_IPU_NV12;
    if (cpmem[0] || (cpmem[3] & 0x1fffc7ff) || cmu_ipu_field(cpmem, 1, 58, 20) ||
        cmu_ipu_field(cpmem, 1, 89, 4) || cmu_ipu_field(cpmem, 1, 95, 7) ||
        (planar ? (cpmem[1] & 0x3fff) || cpmem[2] >> 26 : cpmem[1] || cpmem[2])) {
        return CMU_IPU_UNSUPPORTED;
    }
    m.width = cmu_ipu_field(cpmem, 0, 125, 13) + 1;
    m.height = cmu_ipu_field(cpmem, 0, 138, 12) + 1;
    m.stride = cmu_ipu_field(cpmem, 1, 102, 14) + 1;
    m.base = cmu_ipu_field(cpmem, 1, buffer ? 29 : 0, 29) << 3;
    if (planar) {
        m.bytes_per_pixel = 1;
        m.chroma_stride = cmu_ipu_field(cpmem, 1, 128, 14) + 1;
        m.u = m.base + (cmu_ipu_field(cpmem, 0, 46, 22) << 3);
        m.v = m.base + (cmu_ipu_field(cpmem, 0, 68, 22) << 3);
        if (m.chroma_stride < (m.format == CMU_IPU_NV12 ? m.width : m.width / 2) || m.height & 1) {
            return CMU_IPU_BAD_GEOMETRY;
        }
    } else if ((m.format == CMU_IPU_YUYV || m.format == CMU_IPU_UYVY) && bpp == 3) {
        m.bytes_per_pixel = 2;
    } else if (m.format == CMU_IPU_RGB && (bpp == 0 || bpp == 1 || bpp == 3)) {
        unsigned total = bpp == 0 ? 32 : bpp == 1 ? 24 : 16;
        m.bytes_per_pixel = total / 8;
        for (unsigned i = 0; i < 3; i++) {
            unsigned bits = cmu_ipu_field(cpmem, 1, 116 + 3 * i, 3) + 1;
            unsigned offset = cmu_ipu_field(cpmem, 1, 128 + 5 * i, 5);
            if (offset + bits > total) {
                return CMU_IPU_UNSUPPORTED;
            }
            m.bits[i] = bits;
            m.shift[i] = total - offset - bits;
        }
    } else {
        return CMU_IPU_UNSUPPORTED;
    }
    if (m.width > CMU_IPU_MAX_SIDE || m.height > CMU_IPU_MAX_SIDE ||
        m.stride < m.width * m.bytes_per_pixel || (cmu_ipu_is_yuv(&m) && m.width & 1)) {
        return CMU_IPU_BAD_GEOMETRY;
    }
    *image = m;
    return CMU_IPU_OK;
}

/* Fetch one line as three bytes per pixel: Y, U, V or R, G, B. */
static inline bool cmu_ipu_line(const CmuIpuImage *m, uint32_t y, uint8_t *out, CmuIpuRead read, void *opaque)
{
    uint8_t row[CMU_IPU_MAX_SIDE * 4], u[CMU_IPU_MAX_SIDE], v[CMU_IPU_MAX_SIDE];
    bool nv12 = m->format == CMU_IPU_NV12;

    if (!read(opaque, m->base + y * m->stride, row, m->width * m->bytes_per_pixel)) {
        return false;
    }
    if (m->bytes_per_pixel == 1 &&
        (!read(opaque, m->u + y / 2 * m->chroma_stride, u, nv12 ? m->width : m->width / 2) ||
         (!nv12 && !read(opaque, m->v + y / 2 * m->chroma_stride, v, m->width / 2)))) {
        return false;
    }
    for (uint32_t x = 0; x < m->width; x++, out += 3) {
        const uint8_t *pair = row + (x & ~1u) * 2;
        switch (m->format) {
        case CMU_IPU_NV12:
            out[0] = row[x], out[1] = u[x & ~1u], out[2] = u[x | 1];
            break;
        case CMU_IPU_YUV420:
            out[0] = row[x], out[1] = u[x / 2], out[2] = v[x / 2];
            break;
        case CMU_IPU_YUYV:
            out[0] = row[x * 2], out[1] = pair[1], out[2] = pair[3];
            break;
        case CMU_IPU_UYVY:
            out[0] = row[x * 2 + 1], out[1] = pair[0], out[2] = pair[2];
            break;
        default: {
            uint32_t pixel = 0;
            for (unsigned i = 0; i < m->bytes_per_pixel; i++) {
                pixel |= (uint32_t)row[x * m->bytes_per_pixel + i] << (8 * i);
            }
            for (unsigned i = 0; i < 3; i++) {
                uint32_t top = (1u << m->bits[i]) - 1;
                out[i] = ((pixel >> m->shift[i] & top) * 255 + top / 2) / top;
            }
        }
        }
    }
    return true;
}

/* Memory to memory task: scale, and change the layout within YUV or within RGB.
 * resize is the task's PRP_ENC/PRP_VF/PP_RSC register. work holds the source and
 * one output line: (source pixels + 1024) * 4 bytes. The destination is written
 * only after the whole source was read. */
static inline CmuIpuResult cmu_ipu_convert(const CmuIpuImage *in, const CmuIpuImage *out, uint32_t resize,
                                           uint8_t *work, size_t size, CmuIpuRead read, CmuIpuWrite write,
                                           void *opaque)
{
    uint32_t ratio[2] = { resize & 0x3fff, resize >> 16 & 0x3fff };
    uint32_t down[2] = { resize >> 14 & 3, resize >> 30 };
    uint32_t side[2] = { in->width >> down[0], in->height >> down[1] };
    size_t pixels = (size_t)in->width * in->height;
    uint8_t *line = work + pixels * 3;

    if (size < (pixels + CMU_IPU_MAX_SIDE) * 4 || down[0] > 2 || down[1] > 2 || !ratio[0] || !ratio[1] ||
        !side[0] || !side[1]) {
        return CMU_IPU_BAD_ARGUMENT;
    }
    if (cmu_ipu_is_yuv(in) != cmu_ipu_is_yuv(out) || out->bytes_per_pixel == 1) {
        return CMU_IPU_UNSUPPORTED;
    }
    for (uint32_t y = 0; y < in->height; y++) {
        if (!cmu_ipu_line(in, y, work + (size_t)y * in->width * 3, read, opaque)) {
            return CMU_IPU_READ_FAULT;
        }
    }
    /* Main processing: average 2 or 4 lines and columns, in place. */
    for (uint32_t y = 0; (down[0] || down[1]) && y < side[1]; y++) {
        for (uint32_t x = 0; x < side[0]; x++) {
            for (unsigned c = 0; c < 3; c++) {
                uint32_t sum = 0, count = 1u << (down[0] + down[1]);
                for (uint32_t i = 0; i < count; i++) {
                    uint32_t sx = (x << down[0]) + (i & ((1u << down[0]) - 1));
                    uint32_t sy = (y << down[1]) + (i >> down[0]);
                    sum += work[((size_t)sy * in->width + sx) * 3 + c];
                }
                work[((size_t)y * side[0] + x) * 3 + c] = (sum + count / 2) / count;
            }
        }
    }
    for (uint32_t y = 0; y < out->height; y++) {
        uint32_t row_at = y * ratio[1], fy = row_at & 8191, y0 = row_at >> 13, y1;
        uint8_t row[CMU_IPU_MAX_SIDE * 4];

        y0 = y0 < side[1] ? y0 : side[1] - 1;
        y1 = y0 + 1 < side[1] ? y0 + 1 : y0;
        for (uint32_t x = 0; x < out->width; x++) {
            uint32_t at = x * ratio[0], fx = at & 8191, x0 = at >> 13, x1;
            x0 = x0 < side[0] ? x0 : side[0] - 1;
            x1 = x0 + 1 < side[0] ? x0 + 1 : x0;
            for (unsigned c = 0; c < 3; c++) {
                const uint8_t *a = work + (size_t)y0 * side[0] * 3 + c, *b = work + (size_t)y1 * side[0] * 3 + c;
                uint64_t top = a[x0 * 3] * (8192 - fx) + a[x1 * 3] * fx;
                uint64_t low = b[x0 * 3] * (8192 - fx) + b[x1 * 3] * fx;
                line[x * 3 + c] = (top * (8192 - fy) + low * fy + (1u << 25)) >> 26;
            }
        }
        for (uint32_t x = 0; x < out->width; x++) {
            const uint8_t *p = line + x * 3;
            if (out->format == CMU_IPU_RGB) {
                uint32_t pixel = 0;
                for (unsigned i = 0; i < 3; i++) {
                    pixel |= (uint32_t)(p[i] >> (8 - out->bits[i])) << out->shift[i];
                }
                for (unsigned i = 0; i < out->bytes_per_pixel; i++) {
                    row[x * out->bytes_per_pixel + i] = pixel >> (8 * i);
                }
            } else {
                /* One chroma pair for two pixels, from the even one. */
                unsigned luma = out->format == CMU_IPU_UYVY;
                row[x * 2 + luma] = p[0];
                row[x * 2 + !luma] = (line + (x & ~1u) * 3)[x & 1 ? 2 : 1];
            }
        }
        if (!write(opaque, out->base + y * out->stride, row, out->width * out->bytes_per_pixel)) {
            return CMU_IPU_READ_FAULT;
        }
    }
    return CMU_IPU_OK;
}

/* Display processor registers of the synchronous flow, from DP base + 0. */
enum { CMU_DP_COM_CONF = 0, CMU_DP_GRAPH_WIND = 1, CMU_DP_FG_POS = 2, CMU_DP_CSC = 17 };
enum { CMU_DP_FG_ON = 1, CMU_DP_GRAPHIC_IS_FG = 2, CMU_DP_GLOBAL_ALPHA = 4, CMU_DP_COLOR_KEY = 8,
       CMU_DP_CSC_MODE = 0x300, CMU_DP_CSC_FG = 0x300 };

static inline int cmu_dp_signed(uint32_t value, unsigned bits)
{
    return (int)(value << (32 - bits)) >> (32 - bits);
}

static inline uint32_t cmu_dp_rgb(const uint32_t *dp, const uint8_t *p, bool convert)
{
    const uint32_t *r = dp + CMU_DP_CSC;
    uint32_t out = 0xff;

    for (unsigned i = 0; i < 3; i++) {
        static const uint8_t at[3][3] = { {0, 1, 2}, {3, 4, 5}, {6, 7, 8} };
        uint32_t bias = i == 0 ? r[4] >> 16 : i == 1 ? r[5] & 0xffff : r[5] >> 16;
        int sum = cmu_dp_signed(bias & 0x3fff, 14) * 64, shift = 6 + (bias >> 14);

        for (unsigned c = 0; c < 3; c++) {
            unsigned n = at[i][c];
            sum += cmu_dp_signed(r[n / 2] >> (n & 1 ? 16 : 0) & 0x3ff, 10) * p[c];
        }
        sum = convert ? (sum + (1 << (shift - 1))) >> shift : p[i];
        out = out << 8 | (uint32_t)(sum < 0 ? 0 : sum > 255 ? 255 : sum);
    }
    return out;
}

/* Put the foreground over the background picture in place. pixels are
 * 0xffRRGGBB, width x height. Lines of the foreground outside are cut off.
 * Alpha belongs to the graphic plane, which the UI makes the background: one
 * value for all, or local, the fourth byte of each background pixel in argb. */
static inline CmuIpuResult cmu_dp_combine(uint32_t *pixels, uint32_t width, uint32_t height,
                                          const uint8_t *argb, const CmuIpuImage *fg, const uint32_t *dp, CmuIpuRead read, void *opaque)
{
    uint32_t conf = dp[CMU_DP_COM_CONF], key = dp[CMU_DP_GRAPH_WIND] & 0xffffff;
    uint32_t alpha = dp[CMU_DP_GRAPH_WIND] >> 24, left = dp[CMU_DP_FG_POS] >> 16 & 0x7ff;
    uint32_t top = dp[CMU_DP_FG_POS] & 0x7ff;
    bool convert = cmu_ipu_is_yuv(fg);
    uint8_t line[CMU_IPU_MAX_SIDE * 3];

    if (!(conf & CMU_DP_FG_ON)) {
        return CMU_IPU_OK;
    }
    /* Cursor, gamma and conversion of the background are refused. */
    if ((!(conf & CMU_DP_GLOBAL_ALPHA) && (!argb || conf & CMU_DP_GRAPHIC_IS_FG)) || (conf & ~0x30fu) ||
        (conf & CMU_DP_CSC_MODE) != (convert ? CMU_DP_CSC_FG : 0)) {
        return CMU_IPU_UNSUPPORTED;
    }
    for (uint32_t y = 0; y < fg->height && top + y < height; y++) {
        uint32_t *target = pixels + (size_t)(top + y) * width + left;
        if (!cmu_ipu_line(fg, y, line, read, opaque)) {
            return CMU_IPU_READ_FAULT;
        }
        for (uint32_t x = 0; x < fg->width && left + x < width; x++) {
            uint32_t video = cmu_dp_rgb(dp, line + x * 3, convert), base = target[x];
            uint32_t graphic = conf & CMU_DP_GRAPHIC_IS_FG ? video : base;
            uint32_t other = conf & CMU_DP_GRAPHIC_IS_FG ? base : video, mixed = 0xff;
            uint32_t a = conf & CMU_DP_GLOBAL_ALPHA ? alpha : argb[((size_t)(top + y) * width + left + x) * 4 + 3];

            a = (conf & CMU_DP_COLOR_KEY) && (graphic & 0xffffff) == key ? 0 : a + (a > 127);

            for (int shift = 16; shift >= 0; shift -= 8) {
                mixed = mixed << 8 | (((graphic >> shift & 255) * a + (other >> shift & 255) * (256 - a) + 128) >> 8);
            }
            target[x] = mixed;
        }
    }
    return CMU_IPU_OK;
}
#endif
