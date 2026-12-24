/*
 * Stand-in for the tuner unit behind the VIP: made-up stations, no radio signal.
 * Message layouts come from the original libjcimod_radio.so and libjcimod_can.so.
 * A request that is not understood is counted and not answered.
 */
#ifndef CMU_TUNER_H
#define CMU_TUNER_H
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

enum { TUNER_FM = 0, TUNER_AM = 0x21, TUNER_FM_LAST = 206, TUNER_AM_LAST = 120 };
enum { TUNER_NORMAL = 1, TUNER_SEEK_UP = 6, TUNER_SEEK_DOWN = 7, TUNER_SCAN = 8, TUNER_STORE = 10, TUNER_SCAN_HOLD = 11 };

typedef struct {
    uint8_t band, pty;
    uint16_t step, other, pi;   /* FM 87.5 + 0.1 (n - 1) MHz, AM 531 + 9 (n - 1) kHz; other: second frequency */
    char name[9];
} CmuStation;

static const CmuStation cmu_stations[] = {
    { TUNER_FM, 1, 16, 0, 0x1201, "LAB NEWS" },     /*  89.0 */
    { TUNER_FM, 10, 41, 96, 0x1202, "LAB POP " },   /*  91.5, also 97.0 */
    { TUNER_FM, 24, 76, 0, 0x1203, "LAB JAZZ" },    /*  95.0 */
    { TUNER_FM, 3, 126, 151, 0x1204, "TRAFFIC " },  /* 100.0, also 102.5 */
    { TUNER_FM, 11, 186, 0, 0x1205, "LAB ROCK" },   /* 106.0 */
    { TUNER_AM, 1, 12, 0, 0, "" },                  /*   630 */
    { TUNER_AM, 1, 53, 0, 0, "" },                  /*   999 */
};
#define CMU_STATIONS (sizeof(cmu_stations) / sizeof(cmu_stations[0]))

typedef void CmuTunerSend(void *opaque, uint16_t id, const uint8_t *data, unsigned length);

typedef struct {
    CmuTunerSend *send;
    void *opaque;
    uint8_t band, mode, af, reg, ta;
    bool playing;
    uint16_t step[2];           /* FM, AM */
    int64_t due;                /* ms; 0 = nothing pending */
    int64_t now;
    unsigned refused;
} CmuTuner;

static uint16_t *cmu_tuner_step(CmuTuner *t)
{
    return &t->step[t->band != TUNER_FM];
}

static const CmuStation *cmu_tuner_station(CmuTuner *t)
{
    unsigned step = *cmu_tuner_step(t);

    for (unsigned i = 0; i < CMU_STATIONS; i++) {
        if (cmu_stations[i].band == t->band && (cmu_stations[i].step == step || cmu_stations[i].other == step)) {
            return &cmu_stations[i];
        }
    }
    return NULL;
}

static void cmu_tuner_status(CmuTuner *t, unsigned mode)
{
    const CmuStation *s = cmu_tuner_station(t);
    unsigned step = *cmu_tuner_step(t);
    uint8_t data[13] = { 7, mode, t->band, step & 0xff, step >> 8 }, rds[6] = { 0x81, 0x10 };    /* 0x80: a second mask follows */

    t->mode = mode;
    if (s) {
        memcpy(data + 5, s->name, 8);
    }
    t->send(t->opaque, 0x198, data, sizeof(data));
    if (mode == TUNER_NORMAL && t->band == TUNER_FM) {
        rds[2] = rds[3] = s ? s->pty : 0;       /* received and requested programme type */
        rds[4] = s ? s->pi & 0xff : 0;
        rds[5] = s ? s->pi >> 8 : 0;
        t->send(t->opaque, 0x197, rds, sizeof(rds));
    }
}

/* One RDS value: AF, REG, TA (first mask) or the TA interruption (second mask). */
static void cmu_tuner_rds(CmuTuner *t, unsigned first, unsigned second, unsigned value)
{
    uint8_t data[3] = { second ? first | 0x80 : first, second ? second : value, value };

    t->send(t->opaque, 0x197, data, second ? 3 : 2);
}

static void cmu_tuner_next(CmuTuner *t, bool up)
{
    unsigned last = t->band == TUNER_FM ? TUNER_FM_LAST : TUNER_AM_LAST, step = *cmu_tuner_step(t);

    for (unsigned i = 0; i < last; i++) {
        step = up ? step % last + 1 : (step + last - 2) % last + 1;
        *cmu_tuner_step(t) = step;
        if (cmu_tuner_station(t)) {
            return;
        }
    }
}

static void cmu_tuner_start(CmuTuner *t, unsigned mode, unsigned wait)
{
    cmu_tuner_status(t, mode);
    t->due = t->now + wait;
}

/* Count, or the index'th (from 1) station of a band. */
static const CmuStation *cmu_tuner_list(uint8_t band, unsigned index, unsigned *count)
{
    const CmuStation *found = NULL;

    *count = 0;
    for (unsigned i = 0; i < CMU_STATIONS; i++) {
        if (cmu_stations[i].band == band && ++*count == index) {
            found = &cmu_stations[i];
        }
    }
    return found;
}

static void cmu_tuner_entry(CmuTuner *t, uint16_t id, unsigned first, unsigned index, const CmuStation *s)
{
    uint8_t part0[8] = { 1, 0, first, index }, part1[9] = { 1, 1 }, part2[5] = { 1, 2 };

    if (s) {
        part0[4] = s->step & 0xff;
        part0[5] = s->step >> 8;
        part0[6] = s->pi & 0xff;
        part0[7] = s->pi >> 8;
        memcpy(part1 + 2, s->name, 7);
        part2[2] = s->name[7];
        part2[3] = s->pty;
    }
    t->send(t->opaque, id, part0, sizeof(part0));
    t->send(t->opaque, id, part1, sizeof(part1));
    t->send(t->opaque, id, part2, sizeof(part2));
}

/* A request of the original VBS. Returns false when it is not for the tuner. */
static bool cmu_tuner_request(CmuTuner *t, unsigned id, const uint8_t *d, unsigned length, int64_t now)
{
    unsigned last = t->band == TUNER_FM ? TUNER_FM_LAST : TUNER_AM_LAST, count, key, value;
    const CmuStation *s;

    t->now = now;
    if (length < 3 || d[0] != 0xa0) {
        return false;
    }
    key = id << 8 | d[1];
    value = d[2];
    switch (key) {
    case 0x1b468:       /* audio source: 2 AM, 3 FM, others are not the tuner */
        t->playing = value == 2 || value == 3;
        t->due = 0;
        if (t->playing) {
            t->band = value == 3 ? TUNER_FM : TUNER_AM;
            cmu_tuner_status(t, TUNER_NORMAL);
        }
        return true;
    case 0x18314:       /* RDS switches AF, REG, TA: asked with 1 off, 2 on; answered with 0, 1 */
    case 0x18315:
    case 0x18317:
        if (value != 1 && value != 2) {
            break;
        }
        value--;
        *(d[1] == 0x14 ? &t->af : d[1] == 0x15 ? &t->reg : &t->ta) = value;
        cmu_tuner_rds(t, d[1] == 0x14 ? 0x02 : d[1] == 0x15 ? 0x08 : 0x10, 0, value);
        return true;
    }
    if (!t->playing) {
        return false;
    }
    switch (key) {
    case 0x19201:       /* n steps up, n steps down */
    case 0x19202:
        value %= last;
        *cmu_tuner_step(t) = (*cmu_tuner_step(t) - 1 + (d[1] == 1 ? value : last - value)) % last + 1;
        t->due = 0;
        cmu_tuner_status(t, TUNER_NORMAL);
        return true;
    case 0x1a109:       /* one frequency */
        value = length < 4 ? 0 : d[2] | d[3] << 8;
        if (!value || value > last) {
            break;
        }
        *cmu_tuner_step(t) = value;
        t->due = 0;
        cmu_tuner_status(t, TUNER_NORMAL);
        return true;
    case 0x19203:       /* seek: 1 stop, 2 up, 3 down */
    case 0x19205:       /* quick seek: 1 up, 2 down */
        value += d[1] == 5;
        if (value == 1) {
            t->due = 0;
            cmu_tuner_status(t, TUNER_NORMAL);
        } else if (value == 2 || value == 3) {
            cmu_tuner_start(t, value == 2 ? TUNER_SEEK_UP : TUNER_SEEK_DOWN, 600);
        } else {
            break;
        }
        return true;
    case 0x19206:       /* scan: 15 start, 1 stop */
        if (value == 15) {
            cmu_tuner_start(t, TUNER_SCAN, 600);
        } else if (value == 1) {
            t->due = 0;
            cmu_tuner_status(t, TUNER_NORMAL);
        } else {
            break;
        }
        return true;
    case 0x18211:       /* store the strongest stations */
        cmu_tuner_start(t, TUNER_STORE, 1000);
        return true;
    case 0x18b38: {     /* build the FM station list */
        uint8_t started[4] = { 1, 1, 1, 0 }, done[4] = { 1, 1, 2, 0 };

        cmu_tuner_list(TUNER_FM, 0, &count);
        done[3] = count;
        t->send(t->opaque, 0x18c, started, sizeof(started));
        t->send(t->opaque, 0x18c, done, sizeof(done));
        return true;
    }
    case 0x1903b:       /* one entry of that list */
        s = cmu_tuner_list(TUNER_FM, value, &count);
        if (!s) {
            break;
        }
        cmu_tuner_entry(t, 0x191, count, value, s);
        return true;
    case 0x1933f:       /* one stored station; without one, frequency 0 */
        if (length < 4 || !d[3] || d[3] > 10) {
            break;
        }
        cmu_tuner_entry(t, 0x194, value, d[3], cmu_tuner_list(t->band, d[3], &count));
        return true;
    }
    t->refused++;
    return false;
}

static void cmu_tuner_tick(CmuTuner *t, int64_t now)
{
    t->now = now;
    if (!t->due || now < t->due) {
        return;
    }
    t->due = 0;
    if (t->mode == TUNER_SEEK_UP || t->mode == TUNER_SEEK_DOWN) {
        cmu_tuner_next(t, t->mode == TUNER_SEEK_UP);
        cmu_tuner_status(t, TUNER_NORMAL);
    } else if (t->mode == TUNER_SCAN) {
        cmu_tuner_next(t, true);
        cmu_tuner_start(t, TUNER_SCAN_HOLD, 5000);
    } else if (t->mode == TUNER_SCAN_HOLD) {
        cmu_tuner_start(t, TUNER_SCAN, 600);
    } else if (t->mode == TUNER_STORE) {
        cmu_tuner_status(t, TUNER_NORMAL);
    }
}

/* What happens on the air: "weak" (the station fades), "traffic", "traffic-end". */
static bool cmu_tuner_event(CmuTuner *t, const char *name)
{
    if (!strcmp(name, "weak")) {
        const CmuStation *s = cmu_tuner_station(t);

        if (t->playing && t->af && s && s->other) {
            *cmu_tuner_step(t) = *cmu_tuner_step(t) == s->step ? s->other : s->step;
            cmu_tuner_status(t, TUNER_NORMAL);
        }
        return true;
    }
    if (!strcmp(name, "traffic") || !strcmp(name, "traffic-end")) {
        if (t->ta) {
            cmu_tuner_rds(t, 0, 0x04, !name[7]);
        }
        return true;
    }
    return false;
}

static void cmu_tuner_init(CmuTuner *t, CmuTunerSend *send, void *opaque)
{
    memset(t, 0, sizeof(*t));
    t->send = send;
    t->opaque = opaque;
    t->mode = TUNER_NORMAL;
    t->step[0] = 16;
    t->step[1] = 12;
}
#endif
