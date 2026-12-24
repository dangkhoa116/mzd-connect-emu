/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/ipu-scanout.h"

/* Independent literal CPMEM fixtures, not generated with the decoder's field
 * extraction logic. 2x2 RGB32 stride12 bases0x1000/0x2000; RGB565 stride6
 * bases0x3000/0x4000. Each data word has three reserved uint32_t slots.
 */
static const uint32_t rgb32[16] = {
    0, 0, 0, 0x20000000, 0x00000400, 0, 0, 0,
    0x00000200, 0x00000080, 0x00e00000, 0xfff002c0, 0x00006208, 0, 0, 0
};
static const uint32_t rgb565[16] = {
    0, 0, 0, 0x20001800, 0x00000400, 0, 0, 0,
    0x00000600, 0x00000100, 0x00e00000, 0xf2c00140, 0x00082ca0, 0, 0, 0
};

typedef struct Memory {
    uint8_t bytes[0x5000];
    unsigned reads;
    uint32_t deny;
} Memory;

static bool read_memory(void *opaque, uint32_t physical, void *data, size_t size)
{
    Memory *memory = opaque;
    memory->reads++;
    if ((uint64_t)physical + size > sizeof memory->bytes ||
        (memory->deny && physical <= memory->deny &&
         (uint64_t)physical + size > memory->deny)) {
        return false;
    }
    memcpy(data, memory->bytes + physical, size);
    return true;
}

static void put32(Memory *memory, unsigned address, uint32_t pixel)
{
    for (unsigned i = 0; i < 4; i++) {
        memory->bytes[address + i] = (uint8_t)(pixel >> (i * 8));
    }
}

static void untouched(const uint32_t *target)
{
    for (unsigned i = 0; i < 4; i++) {
        assert(target[i] == 0xdeadbeef);
    }
}

static void rejected(Memory *memory, const uint32_t *cpmem, unsigned buffer,
                     size_t capacity, CmuIpuResult expected)
{
    uint8_t scratch[16];
    uint32_t target[4] = {0xdeadbeef, 0xdeadbeef, 0xdeadbeef, 0xdeadbeef};
    CmuIpuLayout layout = {0};
    unsigned before = memory->reads;
    assert(cmu_ipu_scanout(cpmem, buffer, target, capacity, scratch, sizeof scratch,
                           read_memory, memory, &layout) == expected);
    untouched(target);
    assert(memory->reads == before);
    assert(layout.width == 0 && layout.pixels == 0);
}

int main(void)
{
    Memory memory = {0};
    uint32_t target[4], altered[16];
    uint8_t scratch[16];
    CmuIpuLayout layout;
    const uint32_t primary[4] = {0xffff0000, 0xff00ff00, 0xff0000ff, 0xffffffff};
    memset(memory.bytes, 0xa5, sizeof memory.bytes);
    put32(&memory, 0x1000, 0x01ff0000);
    put32(&memory, 0x1004, 0x0200ff00);
    put32(&memory, 0x100c, 0x030000ff);
    put32(&memory, 0x1010, 0x04ffffff);
    put32(&memory, 0x2000, 0x11010203);
    put32(&memory, 0x2004, 0x22040506);
    put32(&memory, 0x200c, 0x33070809);
    put32(&memory, 0x2010, 0x440a0b0c);
    assert(cmu_ipu_decode(rgb32, 0, 4, &layout) == CMU_IPU_OK);
    assert(layout.width == 2 && layout.height == 2 && layout.stride == 12 &&
           layout.base == 0x1000 && layout.bytes_per_pixel == 4 && layout.pixels == 4);
    assert(cmu_ipu_scanout(rgb32, 0, target, 4, scratch, sizeof scratch,
                           read_memory, &memory, &layout) == CMU_IPU_OK);
    assert(memcmp(target, primary, sizeof target) == 0);
    assert(memory.reads == 2);
    assert(cmu_ipu_scanout(rgb32, 1, target, 4, scratch, sizeof scratch,
                           read_memory, &memory, &layout) == CMU_IPU_OK);
    assert(layout.base == 0x2000 && target[0] == 0xff010203 &&
           target[1] == 0xff040506 && target[2] == 0xff070809 && target[3] == 0xff0a0b0c);

    /* Little-endian RGB565, with an unread padding halfword on each row. */
    memory.bytes[0x3000] = 0x00; memory.bytes[0x3001] = 0xf8;
    memory.bytes[0x3002] = 0xe0; memory.bytes[0x3003] = 0x07;
    memory.bytes[0x3006] = 0x1f; memory.bytes[0x3007] = 0x00;
    memory.bytes[0x3008] = 0xff; memory.bytes[0x3009] = 0xff;
    assert(cmu_ipu_scanout(rgb565, 0, target, 4, scratch, sizeof scratch,
                           read_memory, &memory, &layout) == CMU_IPU_OK);
    assert(memcmp(target, primary, sizeof target) == 0);
    assert(layout.stride == 6 && layout.bytes_per_pixel == 2 && layout.base == 0x3000);
    /* Non-extreme components exercise bit replication rather than only 0/255. */
    memory.bytes[0x4000] = 0x21; memory.bytes[0x4001] = 0x08;
    memset(memory.bytes + 0x4002, 0, 2);
    memset(memory.bytes + 0x4006, 0, 4);
    assert(cmu_ipu_scanout(rgb565, 1, target, 4, scratch, sizeof scratch,
                           read_memory, &memory, NULL) == CMU_IPU_OK);
    assert(target[0] == 0xff080408 && target[1] == 0xff000000 &&
           target[2] == 0xff000000 && target[3] == 0xff000000);

    rejected(&memory, rgb32, 2, 4, CMU_IPU_BAD_ARGUMENT);
    rejected(&memory, NULL, 0, 4, CMU_IPU_BAD_ARGUMENT);
    rejected(&memory, rgb32, 0, 3, CMU_IPU_BAD_GEOMETRY);
    memcpy(altered, rgb32, sizeof altered);
    altered[10] &= ~UINT32_C(0x01e00000); /* PFS0, not RGB. */
    rejected(&memory, altered, 0, 4, CMU_IPU_UNSUPPORTED);
    memcpy(altered, rgb32, sizeof altered);
    altered[3] |= UINT32_C(1) << 11; /* Unsupported24-bit BPP. */
    rejected(&memory, altered, 0, 4, CMU_IPU_UNSUPPORTED);
    memcpy(altered, rgb32, sizeof altered);
    altered[12] ^= 1; /* Red offset mismatch. */
    rejected(&memory, altered, 0, 4, CMU_IPU_UNSUPPORTED);
    memcpy(altered, rgb32, sizeof altered);
    altered[3] |= UINT32_C(1) << 17; /* SO/interlacing. */
    rejected(&memory, altered, 0, 4, CMU_IPU_UNSUPPORTED);
    memcpy(altered, rgb32, sizeof altered);
    altered[3] |= UINT32_C(1) << 23; /* Rotation. */
    rejected(&memory, altered, 0, 4, CMU_IPU_UNSUPPORTED);
    memcpy(altered, rgb32, sizeof altered);
    altered[12] |= UINT32_C(1) << 21; /* CRE compression. */
    rejected(&memory, altered, 0, 4, CMU_IPU_UNSUPPORTED);
    memcpy(altered, rgb32, sizeof altered);
    altered[11] = (altered[11] & ~UINT32_C(0x000fffc0)) | 0x40; /* Stride2. */
    rejected(&memory, altered, 0, 4, CMU_IPU_BAD_GEOMETRY);
    memcpy(altered, rgb32, sizeof altered);
    altered[8] = (altered[8] & UINT32_C(0xe0000000)) | 0x1fffffff; /* Basefffffff8. */
    rejected(&memory, altered, 0, 4, CMU_IPU_BAD_RANGE);

    for (unsigned i = 0; i < 4; i++) {
        target[i] = 0xdeadbeef;
    }
    unsigned before = memory.reads;
    assert(cmu_ipu_scanout(rgb32, 0, target, 4, scratch, 15,
                           read_memory, &memory, NULL) == CMU_IPU_BAD_ARGUMENT);
    assert(cmu_ipu_scanout(rgb32, 0, target, 4, target, sizeof target,
                           read_memory, &memory, NULL) == CMU_IPU_BAD_ARGUMENT);
    assert(cmu_ipu_scanout(rgb32, 0, target, 4, scratch, sizeof scratch,
                           NULL, &memory, NULL) == CMU_IPU_BAD_ARGUMENT);
    assert(memory.reads == before);
    untouched(target);
    memset(&layout, 0, sizeof layout);
    memory.deny = 0x100c;
    assert(cmu_ipu_scanout(rgb32, 0, target, 4, scratch, sizeof scratch,
                           read_memory, &memory, &layout) == CMU_IPU_READ_FAULT);
    assert(memory.reads == before + 2);
    untouched(target);
    assert(layout.width == 0);
    memory.deny = 0;
    memcpy(altered, rgb32, sizeof altered);
    altered[8] = (altered[8] & UINT32_C(0xe0000000)) | 0x1000; /* Unmapped8000. */
    assert(cmu_ipu_scanout(altered, 0, target, 4, scratch, sizeof scratch,
                           read_memory, &memory, NULL) == CMU_IPU_READ_FAULT);
    untouched(target);
    puts("IPU scanout: literal CPMEM RGB32/RGB565, stride, buffer swap and atomic failure pass");
    return 0;
}
