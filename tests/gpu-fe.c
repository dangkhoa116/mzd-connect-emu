/* SPDX-License-Identifier: MIT */
#include <assert.h>
#include <stdio.h>
#include "../src/gpu-fe.h"

typedef struct Memory { uint32_t words[16]; } Memory;
static bool read_word(void *opaque, uint32_t address, uint32_t *word)
{
    Memory *m = opaque;
    if (address < 0x1000 || address >= 0x1040 || (address & 3)) return false;
    *word = m->words[(address - 0x1000) / 4];
    return true;
}
int main(void)
{
    /* Actual original galcore startup form, then CPU patches its LINK target. */
    Memory m = {{0x380000c8, 0, 0x40000002, 0x1000}};
    CmuFe s;
    assert(cmu_fe_start(&s, 0x1000, 2));
    for (int i = 0; i < 3; i++) {
        assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_WAIT);
        assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_RUN);
        assert(s.pc == 0x1000);
    }
    m.words[3] = 0x1010;
    m.words[4] = 0x18000000;
    m.words[6] = 0x10000000;
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_WAIT);
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_RUN);
    assert(s.pc == 0x1010);
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_RUN);
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_END);
    assert(s.instructions == 10 && s.waits == 4 && s.links == 4);
    /* Draws, state writes and event ENDs must never silently complete. */
    const uint32_t unsupported[] = {0x20000100, 0x28000000, 0x08010000,
                                    0x10000101, 0xffffffff};
    for (unsigned i = 0; i < sizeof(unsupported)/sizeof(*unsupported); i++) {
        m.words[0] = unsupported[i];
        assert(cmu_fe_start(&s, 0x1000, 2));
        assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_UNSUPPORTED);
        assert(s.pc == 0x1000 && s.instructions == 0);
    }
    assert(!cmu_fe_start(&s, 0x1004, 2));
    assert(!cmu_fe_start(&s, 0xfffffff8, 2));
    assert(!cmu_fe_start(&s, 0xfffffff8, 1));
    assert(!cmu_fe_start(&s, 0x1000, 0));
    m.words[0] = 0x40000002; m.words[1] = 0xfffffff8;
    assert(cmu_fe_start(&s, 0x1000, 2));
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_BAD_FETCH);
    m.words[1] = 0x2000;
    assert(cmu_fe_start(&s, 0x1000, 2));
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_RUN);
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_BAD_FETCH);
    m.words[0] = 0x18000000;
    assert(cmu_fe_start(&s, 0x1000, 1));
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_RUN);
    assert(cmu_fe_step(&s, read_word, &m) == CMU_FE_BAD_FETCH);
    puts("GPU FE: guest patch visibility, control flow, bounds and unsupported commands pass");
}
