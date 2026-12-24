/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded legacy Vivante address translation. No MMUv2, TLB timing or IRQs.
 * The original CMU 4.6.9.9754 SetPage/BuildVirtualAddress/SplitMemory routines
 * establish the two distinct legacy address tags and raw 4 KiB PTE format.
 * Physical access callbacks must enforce the caller's actual guest-RAM bounds.
 */
#ifndef CMU_GPU_MMU_H
#define CMU_GPU_MMU_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef bool (*CmuMmuRead)(void *opaque, uint32_t physical, void *data, size_t size);

typedef enum CmuMmuMode {
    CMU_MMU_PHYSICAL,
    CMU_MMU_LEGACY_3D,
    CMU_MMU_LEGACY_VG,
    CMU_MMU_UNSUPPORTED_MODE
} CmuMmuMode;

typedef enum CmuMmuResult {
    CMU_MMU_OK,
    CMU_MMU_BAD_SELECTOR,
    CMU_MMU_BAD_TABLE,
    CMU_MMU_BAD_ENTRY,
    CMU_MMU_BAD_ACCESS,
    CMU_MMU_BAD_RANGE,
    CMU_MMU_UNSUPPORTED
} CmuMmuResult;

typedef struct CmuMmu {
    CmuMmuMode mode;
    uint32_t table_base;
    uint32_t table_entries;
    /* Legacy 3D direct addresses are relative to this explicit memory base.
     * VG physical addresses are absolute; VG ConvertLogical clears low bits.
     */
    uint32_t memory_base;
} CmuMmu;

static inline CmuMmuResult cmu_mmu_decode(const CmuMmu *mmu, uint32_t address,
                                         uint32_t *offset, bool *virtual_address,
                                         uint64_t *limit)
{
    if (!mmu) {
        return CMU_MMU_BAD_ACCESS;
    }
    *offset = address;
    *virtual_address = false;
    *limit = UINT64_C(0x100000000);
    switch (mmu->mode) {
    case CMU_MMU_PHYSICAL:
        return CMU_MMU_OK;
    case CMU_MMU_LEGACY_3D:
        *virtual_address = (address & UINT32_C(0x80000000)) != 0;
        *offset = address & UINT32_C(0x7fffffff);
        *limit = UINT64_C(0x80000000);
        return CMU_MMU_OK;
    case CMU_MMU_LEGACY_VG:
        if ((address & 3) != 0 && (address & 3) != 2) {
            return CMU_MMU_BAD_SELECTOR;
        }
        *virtual_address = (address & 3) == 2;
        *offset = address & ~UINT32_C(3);
        return CMU_MMU_OK;
    default:
        return CMU_MMU_UNSUPPORTED;
    }
}

/* Translate an already decoded byte address; splitting out the tag once keeps
 * VG virtual transfers tagged even when they cross a page boundary.
 * No PTE or translation result is cached: guest table writes are visible.
 */
static inline CmuMmuResult cmu_mmu_page(const CmuMmu *mmu, uint32_t offset,
                                       bool virtual_address, uint32_t *physical,
                                       CmuMmuRead read, void *opaque)
{
    uint64_t table_address, translated;
    uint32_t index, entry;
    uint8_t data[4];
    if (!mmu || !physical || !read) {
        return CMU_MMU_BAD_ACCESS;
    }
    if (!virtual_address) {
        translated = offset;
        if (mmu->mode == CMU_MMU_LEGACY_3D) {
            translated += mmu->memory_base;
        }
        if (translated > UINT32_MAX) {
            return CMU_MMU_BAD_RANGE;
        }
        *physical = (uint32_t)translated;
        return CMU_MMU_OK;
    }
    index = offset >> 12;
    if ((mmu->table_base & 3) || index >= mmu->table_entries) {
        return CMU_MMU_BAD_TABLE;
    }
    table_address = (uint64_t)mmu->table_base + (uint64_t)index * 4;
    if (table_address > UINT32_MAX - 3) {
        return CMU_MMU_BAD_TABLE;
    }
    if (!read(opaque, (uint32_t)table_address, data, sizeof data)) {
        return CMU_MMU_BAD_ACCESS;
    }
    entry = (uint32_t)data[0] | (uint32_t)data[1] << 8 |
            (uint32_t)data[2] << 16 | (uint32_t)data[3] << 24;
    /* VGMMU initializes unused entries to all ones. The original legacy
     * SetPage stores a page-aligned physical base without MMUv2 flag bits.
     */
    if (entry == UINT32_MAX || (entry & UINT32_C(0xfff))) {
        return CMU_MMU_BAD_ENTRY;
    }
    *physical = entry | (offset & UINT32_C(0xfff));
    return CMU_MMU_OK;
}

static inline CmuMmuResult cmu_mmu_translate(const CmuMmu *mmu, uint32_t address,
                                            uint32_t *physical, CmuMmuRead read,
                                            void *opaque)
{
    uint32_t offset;
    uint64_t limit;
    bool virtual_address;
    CmuMmuResult result = cmu_mmu_decode(mmu, address, &offset, &virtual_address, &limit);
    if (result != CMU_MMU_OK) {
        return result;
    }
    return cmu_mmu_page(mmu, offset, virtual_address, physical, read, opaque);
}

/* A failure can leave a prefix of data filled, but never reports success for
 * the remaining bytes. Preflight every page separately before any draw writes.
 */
static inline CmuMmuResult cmu_mmu_read(const CmuMmu *mmu, uint32_t address,
                                       void *data, size_t size, CmuMmuRead read,
                                       void *opaque)
{
    uint32_t offset, physical;
    uint64_t limit;
    uint8_t *destination = data;
    bool virtual_address;
    CmuMmuResult result = cmu_mmu_decode(mmu, address, &offset, &virtual_address, &limit);
    if (result != CMU_MMU_OK) {
        return result;
    }
    if (!read || (size && !data)) {
        return CMU_MMU_BAD_ACCESS;
    }
    if ((uint64_t)size > limit - offset) {
        return CMU_MMU_BAD_RANGE;
    }
    while (size) {
        size_t chunk = 4096 - (offset & 4095);
        if (chunk > size) {
            chunk = size;
        }
        result = cmu_mmu_page(mmu, offset, virtual_address, &physical, read, opaque);
        if (result != CMU_MMU_OK) {
            return result;
        }
        if ((uint64_t)physical + chunk > UINT64_C(0x100000000)) {
            return CMU_MMU_BAD_RANGE;
        }
        if (!read(opaque, physical, destination, chunk)) {
            return CMU_MMU_BAD_ACCESS;
        }
        size -= chunk;
        destination += chunk;
        if (size) {
            offset += (uint32_t)chunk;
        }
    }
    return CMU_MMU_OK;
}
#endif
