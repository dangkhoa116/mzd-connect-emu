/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded VG FE2.0 control interpreter. Not the GC3D five-bit FE encoding.
 * Encodings cross-checked with original CMU galcore 4.6.9.9754 emitters and
 * Vivante's GPL gc_hal_kernel_hardware_command_vg.c. No shaders/tessellation.
 */
#ifndef CMU_GPU_VG_H
#define CMU_GPU_VG_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef bool (*CmuVgRead)(void *, uint32_t, uint32_t *);
typedef bool (*CmuVgState)(void *, unsigned, uint32_t, uint32_t);
typedef bool (*CmuVgEvent)(void *, unsigned);
typedef enum CmuVgResult {
    CMU_VG_RUN, CMU_VG_END, CMU_VG_BAD_FETCH, CMU_VG_BAD_COMMAND,
    CMU_VG_UNSUPPORTED, CMU_VG_STACK_FAULT
} CmuVgResult;
typedef struct CmuVgFrame { uint32_t pc; uint64_t limit; } CmuVgFrame;
typedef struct CmuVg {
    uint32_t pc, header;
    uint64_t limit, instructions, state_words, fetches, calls, returns, events;
    unsigned depth;
    CmuVgFrame stack[8]; /* Explicit implementation bound, not hardware depth. */
    CmuVgResult result;
} CmuVg;

static inline bool cmu_vg_range(uint32_t address, uint32_t units, uint64_t *end)
{
    /* VG low bits 00=physical, 10=virtual. Preserve the tag across advances. */
    if ((address & 1) || ((address & ~3u) & 7) || !units || units > 0x1fffff) {
        return false;
    }
    *end = (uint64_t)address + (uint64_t)units * 8;
    return *end <= UINT32_MAX;
}

static inline bool cmu_vg_start(CmuVg *s, uint32_t address, uint32_t units)
{
    *s = (CmuVg){.pc = address, .result = CMU_VG_BAD_FETCH};
    if (!cmu_vg_range(address, units, &s->limit)) return false;
    s->result = CMU_VG_RUN;
    return true;
}

static inline CmuVgResult cmu_vg_step(CmuVg *s, CmuVgRead read,
                                     CmuVgState state, CmuVgEvent event,
                                     void *opaque)
{
    uint32_t header, argument;
    uint64_t target_end;
    if (s->result != CMU_VG_RUN) return s->result;
    if ((uint64_t)s->pc + 8 > s->limit || !read ||
        !read(opaque, s->pc, &header) || !read(opaque, s->pc + 4, &argument)) {
        return s->result = CMU_VG_BAD_FETCH;
    }
    s->header = header;
    switch (header >> 28) {
    case 0: /* END carries an event ID, not the generic FE END opcode. */
        if (header & ~31u) return s->result = CMU_VG_BAD_COMMAND;
        if ((header & 31) && (!event || !event(opaque, header & 31))) {
            return s->result = CMU_VG_UNSUPPORTED;
        }
        if (header & 31) s->events++;
        s->pc += 8;
        s->result = CMU_VG_END;
        break;
    case 3: { /* STATE: word address[11:0], pipe[13:12], count[27:16]. */
        uint32_t count = (header >> 16) & 0xfff;
        uint32_t first = header & 0xfff;
        uint64_t bytes = ((uint64_t)count + 2) / 2 * 8;
        if ((header & 0xc000) || !count || first + count > 0x1000) {
            return s->result = CMU_VG_BAD_COMMAND;
        }
        if ((uint64_t)s->pc + bytes > s->limit) return s->result = CMU_VG_BAD_FETCH;
        if (!state) return s->result = CMU_VG_UNSUPPORTED;
        for (uint32_t i = 0; i < count; i++) {
            uint32_t value;
            if (!read(opaque, s->pc + 4 + i * 4, &value)) return s->result = CMU_VG_BAD_FETCH;
            if (!state(opaque, (header >> 12) & 3, first + i, value)) {
                return s->result = CMU_VG_UNSUPPORTED;
            }
            s->state_words++;
        }
        s->pc += (uint32_t)bytes;
        break;
    }
    case 5: /* FETCH: target and prefetch count in 64-bit units. */
    case 6: /* CALL: same target, with a bounded return window. */
        if ((header & 0x0fe00000) || !cmu_vg_range(argument, header & 0x1fffff, &target_end)) {
            return s->result = CMU_VG_BAD_COMMAND;
        }
        if (header >> 28 == 6) {
            if (s->depth == 8) return s->result = CMU_VG_STACK_FAULT;
            s->stack[s->depth++] = (CmuVgFrame){s->pc + 8, s->limit};
            s->calls++;
        } else {
            s->fetches++;
        }
        s->pc = argument;
        s->limit = target_end;
        break;
    case 7: /* RETURN has an eight-byte slot even with no argument. */
        if (header != 0x70000000) return s->result = CMU_VG_BAD_COMMAND;
        if (!s->depth) return s->result = CMU_VG_STACK_FAULT;
        s->depth--;
        s->pc = s->stack[s->depth].pc;
        s->limit = s->stack[s->depth].limit;
        s->returns++;
        break;
    case 9:
        /* RESTART begin/end regions interact with VG rendering. Encoding is
         * known (bit24=end, count21, target); it is NOT a simple FETCH/LINK.
         * Stop until region replay/tessellation semantics are implemented. */
        return s->result = CMU_VG_UNSUPPORTED;
    default:
        return s->result = CMU_VG_UNSUPPORTED;
    }
    s->instructions++;
    return s->result;
}
#endif
