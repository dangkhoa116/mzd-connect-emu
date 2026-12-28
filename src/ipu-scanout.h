/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded IPUv3 CPMEM scanout subset, not yet matched to the original CMU.
 * Field definitions and canonical RGB layouts: Linux v4.19
 * drivers/gpu/ipu-v3/ipu-cpmem.c (Freescale / Mentor Graphics, GPLv2+).
 * No IDMAC/DI timing, channel readiness, interrupts or buffer-state mutation.
 */
#ifndef CMU_IPU_SCANOUT_H
#define CMU_IPU_SCANOUT_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef bool (*CmuIpuRead)(void *opaque, uint32_t physical, void *data, size_t size);

typedef enum CmuIpuResult {
    CMU_IPU_OK,
    CMU_IPU_BAD_ARGUMENT,
    CMU_IPU_UNSUPPORTED,
    CMU_IPU_BAD_GEOMETRY,
    CMU_IPU_BAD_RANGE,
    CMU_IPU_READ_FAULT
} CmuIpuResult;

typedef struct CmuIpuLayout {
    uint32_t width, height, stride, base, bytes_per_pixel;
    size_t pixels;
} CmuIpuLayout;

/* One channel is two 32-byte words, each with five data and three reserved
 * uint32_t values. Input values are host-decoded little-endian MMIO words.
 * Only internal, constant field positions/sizes are passed here.
 */
static inline uint32_t cmu_ipu_field(const uint32_t cpmem[16], unsigned word,
                                      unsigned bit, unsigned size)
{
    unsigned index = word * 8 + bit / 32, shift = bit % 32;
    uint64_t value = cpmem[index];
    if (shift + size > 32) {
        value |= (uint64_t)cpmem[index + 1] << 32;
    }
    return (uint32_t)(value >> shift) & ((UINT32_C(1) << size) - 1);
}

/* buffer is the caller-selected current buffer, strictly 0 or 1. Geometry
 * is bounded by the caller's pixel capacity as well as the CPMEM fields.
 * Only linear progressive canonical XRGB/ARGB8888 and RGB565 are supported.
 * No cropping, rotation, separate alpha, block mode or compression is implied.
 * On every failure, layout is unchanged and no physical reads are attempted.
 */
static inline CmuIpuResult cmu_ipu_decode(const uint32_t cpmem[16], unsigned buffer,
                                          size_t pixel_capacity,
                                          CmuIpuLayout *layout)
{
    CmuIpuLayout decoded;
    uint32_t bpp, widths, offsets;
    uint64_t pixels, row_bytes, span;
    if (!cpmem || !layout || buffer > 1) {
        return CMU_IPU_BAD_ARGUMENT;
    }
    bpp = cmu_ipu_field(cpmem, 0, 107, 3);
    widths = cmu_ipu_field(cpmem, 1, 116, 12);
    offsets = cmu_ipu_field(cpmem, 1, 128, 20);
    if (cmu_ipu_field(cpmem, 1, 85, 4) != 7) {
        return CMU_IPU_UNSUPPORTED;
    }
    if (bpp == 0 && widths == UINT32_C(0xfff) &&
        offsets == UINT32_C(0x06208)) {
        decoded.bytes_per_pixel = 4;
    } else if (bpp == 3 && widths == UINT32_C(0xf2c) &&
               offsets == UINT32_C(0x82ca0)) {
        decoded.bytes_per_pixel = 2;
    } else {
        return CMU_IPU_UNSUPPORTED;
    }
    /* Word0 before BPP contains crop/scroll/planar parameters. Bits110..124
     * include decimation, scan order, band/block mode, rotation and flipping.
     * Word1 ILO, alpha-load/tile-height and compression controls are excluded.
     * Burst length and AXI ID do not change the pixels and may be nonzero.
     */
    if (cpmem[0] || cpmem[1] || cpmem[2] ||
        (cpmem[3] & UINT32_C(0x1fffc7ff)) ||
        cmu_ipu_field(cpmem, 1, 58, 20) ||
        cmu_ipu_field(cpmem, 1, 89, 4) ||
        cmu_ipu_field(cpmem, 1, 95, 7) ||
        cmu_ipu_field(cpmem, 1, 148, 3)) {
        return CMU_IPU_UNSUPPORTED;
    }
    decoded.width = cmu_ipu_field(cpmem, 0, 125, 13) + 1;
    decoded.height = cmu_ipu_field(cpmem, 0, 138, 12) + 1;
    decoded.stride = cmu_ipu_field(cpmem, 1, 102, 14) + 1;
    decoded.base = cmu_ipu_field(cpmem, 1, buffer ? 29 : 0, 29) << 3;
    pixels = (uint64_t)decoded.width * decoded.height;
    row_bytes = (uint64_t)decoded.width * decoded.bytes_per_pixel;
    if (decoded.stride < row_bytes || pixels > pixel_capacity ||
        pixels > SIZE_MAX / sizeof(uint32_t) ||
        pixels > SIZE_MAX / decoded.bytes_per_pixel) {
        return CMU_IPU_BAD_GEOMETRY;
    }
    span = (uint64_t)(decoded.height - 1) * decoded.stride + row_bytes;
    if ((uint64_t)decoded.base + span > UINT64_C(0x100000000)) {
        return CMU_IPU_BAD_RANGE;
    }
    decoded.pixels = (size_t)pixels;
    *layout = decoded;
    return CMU_IPU_OK;
}

static inline bool cmu_ipu_overlap(const void *a, size_t a_size,
                                    const void *b, size_t b_size)
{
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x <= y ? y - x < a_size : x - y < b_size;
}

/* Target is packed host uint32_t 0xffRRGGBB; source is little-endian.
 * Scratch holds the entire tight source image, not stride padding. All source
 * rows must be readable before target is modified. A fault may modify scratch
 * but leaves target and optional layout unchanged. Scratch and target must not
 * overlap; the callback must not itself modify target. No allocations occur.
 */
static inline CmuIpuResult cmu_ipu_scanout(const uint32_t cpmem[16], unsigned buffer,
                                           uint32_t *target, size_t pixel_capacity,
                                           void *scratch, size_t scratch_capacity,
                                           CmuIpuRead read, void *opaque,
                                           CmuIpuLayout *layout)
{
    CmuIpuLayout decoded;
    CmuIpuResult result;
    size_t source_size, row_bytes;
    uint8_t *source = scratch;
    if (!target || !scratch || !read) {
        return CMU_IPU_BAD_ARGUMENT;
    }
    result = cmu_ipu_decode(cpmem, buffer, pixel_capacity, &decoded);
    if (result != CMU_IPU_OK) {
        return result;
    }
    source_size = decoded.pixels * decoded.bytes_per_pixel;
    if (source_size > scratch_capacity ||
        cmu_ipu_overlap(target, decoded.pixels * sizeof *target,
                        scratch, source_size)) {
        return CMU_IPU_BAD_ARGUMENT;
    }
    row_bytes = (size_t)decoded.width * decoded.bytes_per_pixel;
    for (uint32_t y = 0; y < decoded.height; y++) {
        uint32_t address = (uint32_t)((uint64_t)decoded.base +
                                      (uint64_t)y * decoded.stride);
        if (!read(opaque, address, source + (size_t)y * row_bytes, row_bytes)) {
            return CMU_IPU_READ_FAULT;
        }
    }
#ifdef CMU_IPU_ACCEL
    if (CMU_IPU_ACCEL(source, target, decoded.pixels, decoded.bytes_per_pixel)) {
        if (layout) {
            *layout = decoded;
        }
        return CMU_IPU_OK;
    }
#endif
    for (size_t i = 0; i < decoded.pixels; i++) {
        const uint8_t *p = source + i * decoded.bytes_per_pixel;
        uint32_t rgb;
        if (decoded.bytes_per_pixel == 4) {
            rgb = (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16;
        } else {
            uint32_t value = (uint32_t)p[0] | (uint32_t)p[1] << 8;
            uint32_t r = (value >> 11) & 31, g = (value >> 5) & 63;
            uint32_t b = value & 31;
            rgb = ((r << 3) | (r >> 2)) << 16 |
                  ((g << 2) | (g >> 4)) << 8 | (b << 3) | (b >> 2);
        }
        target[i] = UINT32_C(0xff000000) | rgb;
    }
    if (layout) {
        *layout = decoded;
    }
    return CMU_IPU_OK;
}
#endif
