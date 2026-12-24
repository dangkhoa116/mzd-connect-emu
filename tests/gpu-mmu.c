/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/gpu-mmu.h"

typedef struct Memory {
    unsigned reads;
    uint32_t deny;
    uint8_t bytes[65536];
} Memory;

static bool read_memory(void *opaque, uint32_t physical, void *data, size_t size)
{
    Memory *m = opaque;
    m->reads++;
    if ((uint64_t)physical + size > sizeof m->bytes ||
        (m->deny && physical <= m->deny && (uint64_t)physical + size > m->deny)) {
        return false;
    }
    memcpy(data, m->bytes + physical, size);
    return true;
}

static void pte(Memory *m, uint32_t index, uint32_t value)
{
    unsigned offset = 0x1000 + index * 4;
    assert(offset + 4 <= sizeof m->bytes);
    for (unsigned i = 0; i < 4; i++) {
        m->bytes[offset + i] = (uint8_t)(value >> (i * 8));
    }
}

int main(void)
{
    Memory memory = {0};
    CmuMmu mmu = {CMU_MMU_LEGACY_VG, 0x1000, 16, 0};
    uint32_t physical = 0xfeedface;
    uint8_t result[16];
    pte(&memory, 1, 0x4000);
    pte(&memory, 2, 0x6000);
    assert(cmu_mmu_translate(&mmu, 0x1236, &physical, read_memory, &memory) == CMU_MMU_OK);
    assert(physical == 0x4234); /* VG selector 2 is not byte offset 2. */
    assert(cmu_mmu_translate(&mmu, 0x1234, &physical, read_memory, &memory) == CMU_MMU_OK);
    assert(physical == 0x1234);
    for (uint32_t selector = 1; selector <= 3; selector += 2) {
        assert(cmu_mmu_translate(&mmu, 0x1000 | selector, &physical, read_memory, &memory) == CMU_MMU_BAD_SELECTOR);
    }
    for (unsigned i = 0; i < 8; i++) {
        memory.bytes[0x4ff8 + i] = (uint8_t)(0xa0 + i);
        memory.bytes[0x6000 + i] = (uint8_t)(0xb0 + i);
    }
    assert(cmu_mmu_read(&mmu, 0x1ffa, result, sizeof result, read_memory, &memory) == CMU_MMU_OK);
    for (unsigned i = 0; i < 8; i++) {
        assert(result[i] == 0xa0 + i);
        assert(result[i + 8] == 0xb0 + i);
    }
    /* Guest PTE edits are visible: no stale translation cache. */
    pte(&memory, 1, 0x7000);
    assert(cmu_mmu_translate(&mmu, 0x1236, &physical, read_memory, &memory) == CMU_MMU_OK);
    assert(physical == 0x7234);
    pte(&memory, 1, UINT32_MAX);
    assert(cmu_mmu_translate(&mmu, 0x1002, &physical, read_memory, &memory) == CMU_MMU_BAD_ENTRY);
    pte(&memory, 1, 0x4005); /* Do not silently accept MMUv2 PTE flags. */
    assert(cmu_mmu_translate(&mmu, 0x1002, &physical, read_memory, &memory) == CMU_MMU_BAD_ENTRY);
    pte(&memory, 1, 0x4000);
    assert(cmu_mmu_translate(&mmu, 0x10002, &physical, read_memory, &memory) == CMU_MMU_BAD_TABLE);
    mmu.table_base = 0x1002;
    assert(cmu_mmu_translate(&mmu, 0x1002, &physical, read_memory, &memory) == CMU_MMU_BAD_TABLE);
    mmu.table_base = 0xfffffffc;
    assert(cmu_mmu_translate(&mmu, 0x1002, &physical, read_memory, &memory) == CMU_MMU_BAD_TABLE);
    mmu.table_base = 0x1000;
    memory.deny = 0x1004;
    assert(cmu_mmu_translate(&mmu, 0x1002, &physical, read_memory, &memory) == CMU_MMU_BAD_ACCESS);
    memory.deny = 0x4000;
    assert(cmu_mmu_read(&mmu, 0x1002, result, 4, read_memory, &memory) == CMU_MMU_BAD_ACCESS);
    memory.deny = 0;
    assert(cmu_mmu_read(&mmu, 0xfffffffe, result, 8, read_memory, &memory) == CMU_MMU_BAD_RANGE);
    mmu.mode = CMU_MMU_LEGACY_3D;
    assert(cmu_mmu_translate(&mmu, 0x80001234, &physical, read_memory, &memory) == CMU_MMU_OK);
    assert(physical == 0x4234);
    mmu.memory_base = 0x2000;
    assert(cmu_mmu_translate(&mmu, 0x1234, &physical, read_memory, &memory) == CMU_MMU_OK);
    assert(physical == 0x3234);
    mmu.memory_base = 0xf0000000;
    assert(cmu_mmu_translate(&mmu, 0x70000000, &physical, read_memory, &memory) == CMU_MMU_BAD_RANGE);
    assert(cmu_mmu_read(&mmu, 0xfffffffc, result, 8, read_memory, &memory) == CMU_MMU_BAD_RANGE);
    mmu.mode = CMU_MMU_PHYSICAL;
    assert(cmu_mmu_translate(&mmu, 0xffffffff, &physical, read_memory, &memory) == CMU_MMU_OK);
    assert(physical == UINT32_MAX);
    assert(cmu_mmu_read(&mmu, 0xffffffff, result, 2, read_memory, &memory) == CMU_MMU_BAD_RANGE);
    assert(cmu_mmu_read(&mmu, 0, NULL, 1, read_memory, &memory) == CMU_MMU_BAD_ACCESS);
    mmu.mode = CMU_MMU_UNSUPPORTED_MODE;
    assert(cmu_mmu_translate(&mmu, 0x1000, &physical, read_memory, &memory) == CMU_MMU_UNSUPPORTED);
    puts("GPU MMU: distinct legacy tags, live PTEs, cross-page reads and bounds pass");
    return 0;
}
