/* SPDX-License-Identifier: MIT
 * Bounded Vivante front-end control subset. No rendering, MMU or event IRQs.
 * Command format reference: etnaviv rnndb/cmdstream.xml.
 */
#ifndef CMU_GPU_FE_H
#define CMU_GPU_FE_H
#include <stdbool.h>
#include <stdint.h>

typedef bool (*CmuFeRead)(void *opaque, uint32_t address, uint32_t *word);
typedef enum CmuFeResult {
    CMU_FE_RUN, CMU_FE_WAIT, CMU_FE_END,
    CMU_FE_BAD_FETCH, CMU_FE_UNSUPPORTED
} CmuFeResult;
typedef struct CmuFe {
    uint32_t pc, header;
    uint64_t limit;
    uint64_t instructions, waits, links;
    CmuFeResult result;
} CmuFe;

static inline bool cmu_fe_start(CmuFe *s, uint32_t address, unsigned units)
{
    *s = (CmuFe){.pc = address, .result = CMU_FE_BAD_FETCH};
    if ((address & 7) || !units || units > 65535 ||
        (uint64_t)address + (uint64_t)units * 8 > UINT32_MAX) {
        return false;
    }
    s->limit = (uint64_t)address + (uint64_t)units * 8;
    s->result = CMU_FE_RUN;
    return true;
}

/* WAIT yields to the caller; retry observes guest writes on subsequent fetches.
 * The caller controls scheduling. This does not model GPU clock cycles.
 * Unsupported commands stop at their original PC, with no completion/IRQ.
 */
static inline CmuFeResult cmu_fe_step(CmuFe *s, CmuFeRead read, void *opaque)
{
    uint32_t word, argument;
    unsigned op;
    if (s->result != CMU_FE_RUN && s->result != CMU_FE_WAIT) {
        return s->result;
    }
    if ((s->pc & 7) || (uint64_t)s->pc + 8 > s->limit ||
        !read(opaque, s->pc, &word) || !read(opaque, s->pc + 4, &argument)) {
        return s->result = CMU_FE_BAD_FETCH;
    }
    s->header = word;
    op = word >> 27;
    if (op == 7 && (word & 0x07ff0000) == 0) {
        s->waits++;
        s->pc += 8;
        s->result = CMU_FE_WAIT;
    } else if (op == 8 && (word & 0x07ff0000) == 0) {
        unsigned units = word & 0xffff;
        uint64_t end = (uint64_t)argument + (uint64_t)units * 8;
        if (!units || (argument & 7) || end > UINT32_MAX) {
            return s->result = CMU_FE_BAD_FETCH;
        }
        s->pc = argument;
        s->limit = end;
        s->links++;
        s->result = CMU_FE_RUN;
    } else if (word == 0x18000000 || word == 0x10000000) {
        /* An END with EVENT_ENABLE is deliberately unsupported. */
        s->pc += 8;
        s->result = op == 2 ? CMU_FE_END : CMU_FE_RUN;
    } else {
        return s->result = CMU_FE_UNSUPPORTED;
    }
    s->instructions++;
    return s->result;
}
#endif
