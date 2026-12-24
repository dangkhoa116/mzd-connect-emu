/* SPDX-License-Identifier: GPL-2.0-or-later */
#include "camera.h"
#include <assert.h>
#include <stdio.h>

enum { W = 16, H = 4 };         /* one field */
static uint8_t ram[3][H][W * 2];
static unsigned reads;

static bool get(void *opaque, uint32_t address, void *data, size_t size)
{
    (void)opaque;
    reads++;
    assert(address + size <= sizeof ram);
    memcpy(data, (uint8_t *)ram + address, size);
    return true;
}

static CmuFields fields(void)
{
    CmuIpuImage m = { .format = CMU_IPU_UYVY, .width = W, .height = H, .stride = W * 2, .bytes_per_pixel = 2 };
    CmuFields f = { .read = get, .previous = m, .current = m, .next = m };
    f.current.base = sizeof ram[0];
    f.next.base = 2 * sizeof ram[0];
    return f;
}

static uint8_t at(CmuFields *f, unsigned y)
{
    uint8_t line[W * 2];
    assert(cmu_fields_read(f, y * W * 2, line, sizeof line));
    return line[5];
}

static uint8_t reg(CmuDecoder *d, uint8_t number)
{
    cmu_decoder_start(d);
    cmu_decoder_write(d, number);
    return cmu_decoder_read(d);
}

static void put(CmuDecoder *d, uint8_t number, uint8_t value)
{
    cmu_decoder_start(d);
    cmu_decoder_write(d, number);
    cmu_decoder_write(d, value);
}

int main(void)
{
    CmuDecoder d = { .signal = true };
    CmuFields f = fields();
    CmuIpuImage image;
    uint8_t a[CMU_CAMERA_WIDTH * 2], b[CMU_CAMERA_WIDTH * 2];

    /* Decoder: what the driver and the services test, and separate maps. */
    assert(reg(&d, 0x11) == 0x40 && (reg(&d, 0x13) & 0x69) == 0x69 && reg(&d, 0x10) & 1);
    d.signal = false;
    assert(!reg(&d, 0x13) && !reg(&d, 0x10));
    put(&d, 0x43, 7);
    put(&d, 0x0e, 0x20);
    assert(reg(&d, 0x43) == 0);
    put(&d, 0x43, 9);
    put(&d, 0x0e, 0);
    assert(reg(&d, 0x43) == 7);

    /* Picture: the block moves between the two fields of a frame, the bars do not. */
    cmu_camera_line(210, 3, a);
    cmu_camera_line(211, 3, b);
    assert(memcmp(a, b, sizeof a));
    cmu_camera_line(10, 3, a);
    cmu_camera_line(11, 4, b);
    assert(!memcmp(a, b, sizeof a));

    /* Still picture: the missing lines come from the other fields. */
    for (unsigned y = 0; y < H; y++) {
        memset(ram[0][y], 100 + y, W * 2);
        memset(ram[1][y], 20 * y, W * 2);
        memset(ram[2][y], 102 + y, W * 2);
    }
    assert(cmu_fields_image(&f, &image) == CMU_IPU_OK && image.height == 2 * H && image.width == W);
    assert(at(&f, 0) == 0 && at(&f, 2) == 20 && at(&f, 1) == 101 && at(&f, 7) == 104);
    /* Motion: from the lines above and below; the last line has only one. */
    memset(ram[2], 200, sizeof ram[2]);
    assert(at(&f, 1) == 10 && at(&f, 7) == 60);
    f.current_is_odd = true;
    assert(at(&f, 1) == 0 && at(&f, 0) == 0 && at(&f, 2) == 10);
    f.always_moving = true;
    reads = 0;
    assert(at(&f, 4) == 30 && reads == 2);
    /* Refused: different sizes, planar formats. */
    f.next.height--;
    assert(cmu_fields_image(&f, &image) == CMU_IPU_BAD_GEOMETRY);
    f = fields();
    f.current.format = CMU_IPU_NV12;
    f.current.bytes_per_pixel = 1;
    assert(cmu_fields_image(&f, &image) == CMU_IPU_UNSUPPORTED);
    puts("camera: ok");
    return 0;
}
