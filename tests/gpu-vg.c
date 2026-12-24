/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/gpu-vg.h"

typedef struct Test {
    uint32_t words[128], states[4096], events;
    unsigned writes;
    bool accept_states;
} Test;
static bool read_word(void *opaque, uint32_t address, uint32_t *word)
{
    Test *t = opaque;
    if ((address & 3) || address < 0x1000 || address >= 0x1200) return false;
    *word = t->words[(address - 0x1000) / 4];
    return true;
}
static bool state_word(void *opaque, unsigned pipe, uint32_t address, uint32_t value)
{
    Test *t = opaque;
    if (!t->accept_states || pipe != 0 || address >= 4096) return false;
    t->states[address] = value;
    t->writes++;
    return true;
}
static bool event(void *opaque, unsigned id)
{
    Test *t = opaque;
    if (id > 29) return false;
    t->events |= 1u << id;
    return true;
}
static CmuVgResult step(CmuVg *s, Test *t)
{
    return cmu_vg_step(s, read_word, state_word, event, t);
}
int main(void)
{
    CmuVg s;
    Test t = {.accept_states = true};
    /* FETCH, STATE(count3 + alignment), CALL -> STATE -> RETURN, then END. */
    t.words[0] = 0x50000008; t.words[1] = 0x1020;
    t.words[8] = 0x30030010;
    t.words[9] = 0x12345678; t.words[10] = 0x90abcdef; t.words[11] = 42;
    t.words[12] = 0x60000002; t.words[13] = 0x1080;
    t.words[14] = 7; /* END event7 */
    t.words[32] = 0x30010020; t.words[33] = 99;
    t.words[34] = 0x70000000;
    assert(cmu_vg_start(&s, 0x1000, 1));
    for (int i = 0; i < 5; i++) assert(step(&s, &t) == CMU_VG_RUN);
    assert(step(&s, &t) == CMU_VG_END);
    assert(t.states[0x10] == 0x12345678 && t.states[0x12] == 42 && t.states[0x20] == 99);
    assert(t.events == 1u << 7 && s.state_words == 4 && s.calls == 1 && s.returns == 1);
    /* END0 is reserved by the original interrupt enqueuer, not normal completion. */
    t.events = 0; t.words[0] = 0;
    assert(cmu_vg_start(&s, 0x1000, 1)); assert(step(&s, &t) == CMU_VG_END);
    assert(!t.events);
    /* Unknown graphics/RESTART and the unrelated 3D encoding never complete. */
    const uint32_t unsupported[] = {0x90000002, 0x91000000, 0x80000000, 0x08010e01, 0x18000000};
    for (unsigned i = 0; i < sizeof unsupported / sizeof *unsupported; i++) {
        t.words[0] = unsupported[i]; t.events = 0;
        assert(cmu_vg_start(&s, 0x1000, 1));
        CmuVgResult result = step(&s, &t);
        assert(result == CMU_VG_UNSUPPORTED || result == CMU_VG_BAD_COMMAND);
        assert(!t.events && !s.instructions && s.pc == 0x1000);
    }
    /* Empty/overflowing windows, invalid selectors, target faults and stack bounds. */
    assert(!cmu_vg_start(&s, 0x1000, 0));
    assert(!cmu_vg_start(&s, 0xfffffff8, 1));
    assert(!cmu_vg_start(&s, 0x1001, 1));
    assert(!cmu_vg_start(&s, 0x1004, 1));
    assert(cmu_vg_start(&s, 0x1002, 1)); /* tagged virtual address is valid */
    t.words[0] = 0x50000001; t.words[1] = 0x2000;
    assert(cmu_vg_start(&s, 0x1000, 1)); assert(step(&s, &t) == CMU_VG_RUN);
    assert(step(&s, &t) == CMU_VG_BAD_FETCH);
    t.words[0] = 0x70000000;
    assert(cmu_vg_start(&s, 0x1000, 1)); assert(step(&s, &t) == CMU_VG_STACK_FAULT);
    t.words[0] = 0x60000001; t.words[1] = 0x1000;
    assert(cmu_vg_start(&s, 0x1000, 1));
    for (int i = 0; i < 8; i++) assert(step(&s, &t) == CMU_VG_RUN);
    assert(step(&s, &t) == CMU_VG_STACK_FAULT);
    /* STATE payload must fit before callbacks; unsupported pipes/state stop. */
    t.words[0] = 0x30030010; t.writes = 0;
    assert(cmu_vg_start(&s, 0x1000, 1)); assert(step(&s, &t) == CMU_VG_BAD_FETCH);
    assert(!t.writes);
    t.words[0] = 0x30011010;
    assert(cmu_vg_start(&s, 0x1000, 1)); assert(step(&s, &t) == CMU_VG_UNSUPPORTED);
    t.words[0] = 0x30010fff;
    assert(cmu_vg_start(&s, 0x1000, 1)); assert(step(&s, &t) == CMU_VG_RUN);
    t.words[0] = 0x30020fff;
    assert(cmu_vg_start(&s, 0x1000, 2)); assert(step(&s, &t) == CMU_VG_BAD_COMMAND);
    puts("VG FE2.0: fetch/state/call/return/end, event isolation and fault bounds pass; RESTART/draw unsupported");
}
