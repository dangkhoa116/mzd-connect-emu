/* The tuner stand-in: answers, limits, and requests that must stay unanswered. */
#include <assert.h>
#include <stdio.h>
#include "tuner.h"

static struct { uint16_t id; uint8_t data[16]; unsigned length; } sent[64];
static unsigned count;

static void keep(void *opaque, uint16_t id, const uint8_t *data, unsigned length)
{
    assert(count < 64 && length <= 16);
    sent[count].id = id;
    sent[count].length = length;
    memcpy(sent[count++].data, data, length);
}

static CmuTuner t;

static bool ask(unsigned id, unsigned a, unsigned b, unsigned c, unsigned length)
{
    uint8_t d[4] = { 0xa0, a, b, c };

    count = 0;
    return cmu_tuner_request(&t, id, d, length, 1000);
}

static void status(unsigned mode, unsigned band, unsigned step, const char *name)
{
    static const char empty[8];

    assert(count && sent[0].id == 0x198 && sent[0].length == 13 && sent[0].data[0] == 7);
    assert(sent[0].data[1] == mode && sent[0].data[2] == band);
    assert((sent[0].data[3] | sent[0].data[4] << 8) == (int)step);
    assert(!memcmp(sent[0].data + 5, *name ? name : empty, 8));
}

int main(void)
{
    cmu_tuner_init(&t, keep, NULL);
    /* Not the selected source: no answer. */
    assert(!ask(0x192, 3, 2, 0, 3) && !count);
    assert(ask(0x1b4, 0x68, 0x10, 0, 4) && !count);
    assert(!ask(0x192, 1, 1, 0, 3) && !count);
    /* FM on: station with its RDS programme type and identification. */
    assert(ask(0x1b4, 0x68, 3, 0, 4));
    status(1, 0, 16, "LAB NEWS");
    assert(count == 2 && sent[1].id == 0x197 && sent[1].length == 6);
    assert(sent[1].data[0] == 0x81 && sent[1].data[1] == 0x10 && sent[1].data[2] == 1);
    assert((sent[1].data[4] | sent[1].data[5] << 8) == 0x1201);
    /* Steps wrap at both ends. */
    assert(ask(0x192, 1, 1, 0, 3));
    status(1, 0, 17, "");
    assert(ask(0x1a1, 9, TUNER_FM_LAST, 0, 8) && ask(0x192, 1, 1, 0, 3));
    status(1, 0, 1, "");
    assert(ask(0x192, 2, 1, 0, 3));
    status(1, 0, TUNER_FM_LAST, "");
    /* Seek up wraps to the first station, down goes back; the answer comes later. */
    assert(ask(0x192, 3, 2, 0, 3));
    status(6, 0, TUNER_FM_LAST, "");
    count = 0;
    cmu_tuner_tick(&t, 1599);
    assert(!count);
    cmu_tuner_tick(&t, 1600);
    status(1, 0, 16, "LAB NEWS");
    assert(ask(0x192, 5, 2, 0, 3));
    status(7, 0, 16, "LAB NEWS");
    count = 0;
    cmu_tuner_tick(&t, 1600);
    status(1, 0, 186, "LAB ROCK");
    /* A stopped seek stays stopped. */
    assert(ask(0x192, 3, 2, 0, 3) && ask(0x192, 3, 1, 0, 3));
    status(1, 0, 186, "LAB ROCK");
    count = 0;
    cmu_tuner_tick(&t, 9999);
    assert(!count);
    /* Scan holds each station for five seconds. */
    assert(ask(0x192, 6, 15, 0, 3));
    count = 0;
    cmu_tuner_tick(&t, 1600);
    status(11, 0, 16, "LAB NEWS");
    count = 0;
    cmu_tuner_tick(&t, 6599);
    assert(!count);
    cmu_tuner_tick(&t, 6600);
    status(8, 0, 16, "LAB NEWS");
    assert(ask(0x192, 6, 1, 0, 3));
    /* AM keeps its own frequency and has no RDS. */
    assert(ask(0x1b4, 0x68, 2, 0, 4) && count == 1);
    status(1, 0x21, 12, "");
    /* Alternative frequency: only with AF on, same programme. */
    assert(ask(0x1b4, 0x68, 3, 0, 4) && ask(0x1a1, 9, 41, 0, 8));
    count = 0;
    assert(cmu_tuner_event(&t, "weak") && !count);
    assert(ask(0x183, 0x14, 2, 0, 3) && count == 1 && sent[0].length == 2 && sent[0].data[0] == 2 && sent[0].data[1] == 1);
    count = 0;
    assert(cmu_tuner_event(&t, "weak"));
    status(1, 0, 96, "LAB POP ");
    /* Traffic interruption: only with TA on. */
    count = 0;
    assert(cmu_tuner_event(&t, "traffic") && !count);
    assert(ask(0x183, 0x17, 2, 0, 3) && sent[0].length == 2 && sent[0].data[0] == 0x10);
    count = 0;
    assert(cmu_tuner_event(&t, "traffic") && count == 1 && sent[0].data[0] == 0x80 && sent[0].data[1] == 4 && sent[0].data[2] == 1);
    count = 0;
    assert(cmu_tuner_event(&t, "traffic-end") && sent[0].data[2] == 0);
    assert(ask(0x183, 0x17, 1, 0, 3) && sent[0].data[0] == 0x10 && !sent[0].data[1]);
    assert(!cmu_tuner_event(&t, "other"));
    /* Station list: five entries, the sixth is refused. */
    assert(ask(0x18b, 0x38, 1, 0, 3) && count == 2 && sent[1].data[2] == 2 && sent[1].data[3] == 5);
    assert(ask(0x190, 0x3b, 2, 0, 3) && count == 3);
    assert(sent[0].data[2] == 5 && sent[0].data[3] == 2 && sent[0].data[4] == 41);
    assert(!memcmp(sent[1].data + 2, "LAB POP", 7) && sent[2].data[2] == ' ' && sent[2].data[3] == 10);
    t.refused = 0;
    assert(!ask(0x190, 0x3b, 6, 0, 3) && !ask(0x190, 0x3b, 0, 0, 3) && !count);
    /* Stored stations: an empty place has frequency 0. */
    assert(ask(0x182, 0x11, 1, 0, 3));
    status(10, 0, 96, "LAB POP ");
    assert(ask(0x193, 0x3f, 2, 6, 4) && count == 3 && !sent[0].data[4] && !sent[0].data[5]);
    /* Bad values and unknown requests. */
    assert(!ask(0x1a1, 9, 0, 0, 8) && !ask(0x1a1, 9, TUNER_FM_LAST + 1, 0, 8) && !ask(0x192, 9, 1, 0, 3));
    assert(!ask(0x183, 0x14, 3, 0, 3) && !ask(0x1bb, 0x45, 1, 0, 3) && !count && t.refused == 7);
    assert(!ask(0x192, 3, 2, 0, 2) && t.refused == 7);
    puts("tuner ok");
    return 0;
}
