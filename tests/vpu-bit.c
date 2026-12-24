/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Streams of tests/fixtures/h264 through the decoder and the BIT processor registers. */
#include <assert.h>
#include <stdio.h>
#include "../src/vpu-bit.h"

enum { MEMORY = 8 << 20, RING = 0x10000, PARAMETERS = 0x1000, FRAMES = 0x100000 };
static uint8_t *memory;
static uint32_t denied;

static bool load(void *opaque, uint32_t at, void *data, size_t size)
{
    (void)opaque;
    if ((uint64_t)at + size > MEMORY) {
        return false;
    }
    memcpy(data, memory + at, size);
    return true;
}

static bool store(void *opaque, uint32_t at, const void *data, size_t size)
{
    (void)opaque;
    if ((uint64_t)at + size > MEMORY || (denied && at <= denied && at + size > denied)) {
        return false;
    }
    memcpy(memory + at, data, size);
    return true;
}

/* RFC 1321 */
typedef struct { uint32_t s[4]; uint64_t n; uint8_t b[64]; } Md5;
static void md5_block(Md5 *m)
{
    static const uint8_t turn[16] = { 7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21 };
    static uint32_t k[64];
    uint32_t w[16], a = m->s[0], b = m->s[1], c = m->s[2], d = m->s[3];
    if (!k[0]) {
        /* floor(2^32 * |sin(i + 1)|), by the angle addition formulas. */
        long double s1 = 0.84147098480789650665L, c1 = 0.54030230586813971740L, s = s1, co = c1;
        for (unsigned i = 0; i < 64; i++) {
            long double next = s * c1 + co * s1;
            k[i] = (uint32_t)((s < 0 ? -s : s) * 4294967296.0L);
            co = co * c1 - s * s1;
            s = next;
        }
        assert(k[0] == 0xd76aa478 && k[63] == 0xeb86d391);
    }
    for (unsigned i = 0; i < 16; i++) {
        w[i] = m->b[4 * i] | m->b[4 * i + 1] << 8 | m->b[4 * i + 2] << 16 | (uint32_t)m->b[4 * i + 3] << 24;
    }
    for (unsigned i = 0; i < 64; i++) {
        uint32_t f = i < 16 ? (b & c) | (~b & d) : i < 32 ? (d & b) | (~d & c) : i < 48 ? b ^ c ^ d : c ^ (b | ~d);
        unsigned g = i < 16 ? i : i < 32 ? (5 * i + 1) & 15 : i < 48 ? (3 * i + 5) & 15 : (7 * i) & 15, r = turn[(i / 16) * 4 + i % 4];
        f += a + k[i] + w[g];
        a = d;
        d = c;
        c = b;
        b += f << r | f >> (32 - r);
    }
    m->s[0] += a;
    m->s[1] += b;
    m->s[2] += c;
    m->s[3] += d;
}

static void md5_add(Md5 *m, const uint8_t *data, size_t size)
{
    while (size--) {
        m->b[m->n++ & 63] = *data++;
        if (!(m->n & 63)) {
            md5_block(m);
        }
    }
}

static void md5_text(Md5 *m, char out[33])
{
    uint64_t bits = m->n * 8;
    uint8_t pad = 0x80, zero = 0, length[8];
    md5_add(m, &pad, 1);
    while ((m->n & 63) != 56) {
        md5_add(m, &zero, 1);
    }
    for (unsigned i = 0; i < 8; i++) {
        length[i] = bits >> 8 * i;
    }
    md5_add(m, length, 8);
    for (unsigned i = 0; i < 16; i++) {
        sprintf(out + 2 * i, "%02x", m->s[i / 4] >> 8 * (i % 4) & 255);
    }
}
static const Md5 md5_start = { .s = { 0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476 } };

static uint8_t *slurp(const char *folder, const char *name, size_t *size)
{
    char path[1024];
    uint8_t *data;
    FILE *f;
    snprintf(path, sizeof(path), "%s/%s.h264", folder, name);
    f = fopen(path, "rb");
    assert(f);
    fseek(f, 0, SEEK_END);
    *size = ftell(f);
    rewind(f);
    data = malloc(*size);
    assert(data && fread(data, 1, *size, f) == *size);
    fclose(f);
    return data;
}

/* Visible part, plane by plane. */
static void hash_picture(Md5 *m, const CmuH264Sps *s, const uint8_t *const plane[3], unsigned stride)
{
    for (unsigned p = 0; p < 3; p++) {
        unsigned k = p ? 2 : 1, left = s->crop[0] / k, right = (s->width_mbs * 16 - s->crop[1]) / k;
        for (unsigned y = s->crop[2] / k; y < (s->height_mbs * 16u - s->crop[3]) / k; y++) {
            md5_add(m, plane[p] + y * (stride / k) + left, right - left);
        }
    }
}

static CmuH264Result direct(const uint8_t *data, size_t size, char hash[33], unsigned *pictures)
{
    CmuH264 *d = calloc(1, sizeof(*d));
    CmuH264Result result;
    Md5 m = md5_start;
    size_t used;

    assert(d);
    cmu_h264_reset(d);
    *pictures = 0;
    while ((result = cmu_h264_decode(d, data, size, false, &used)) == CMU_H264_OK) {
        const uint8_t *const plane[3] = { d->frame[d->current].plane[0], d->frame[d->current].plane[1], d->frame[d->current].plane[2] };
        hash_picture(&m, &d->sps[d->active], plane, d->width_mbs * 16);
        ++*pictures;
        data += used;
        size -= used;
    }
    md5_text(&m, hash);
    cmu_h264_reset(d);
    free(d);
    return result;
}

static void set(CmuVpu *v, uint32_t offset, uint32_t value) { cmu_vpu_write(v, offset, value); }
static uint32_t get(CmuVpu *v, uint32_t offset) { return cmu_vpu_read(v, offset); }

/* The order of writes is the one the original library used [pc]. */
static void start(CmuVpu *v)
{
    memset(v, 0, sizeof(*v));
    v->read = load;
    v->write = store;
    set(v, CMU_BIT_PARA_BUF, PARAMETERS);
    set(v, CMU_BIT_INT_ENABLE, 8);
    set(v, CMU_BIT_BUSY, 1);
    set(v, CMU_BIT_CODE_RUN, 1);
    assert(!get(v, CMU_BIT_BUSY) && get(v, CMU_BIT_CUR_PC));
    set(v, CMU_BIT_COMMAND, CMU_VPU_GET_VERSION);
    assert(get(v, 0x1c0) >> 16 == 0xf020);
    assert(get(v, CMU_BIT_SW_RESET_STATUS) == 0 && get(v, CMU_GDI_BUS_STATUS) == 0x77);
}

static void sequence(CmuVpu *v, unsigned ring_kb)
{
    set(v, CMU_BIT_STREAM_PARAM, 8);
    set(v, 0x180, RING);
    set(v, 0x184, ring_kb);
    set(v, CMU_BIT_COMMAND, CMU_VPU_SEQ_INIT);
}

static void frames(CmuVpu *v, unsigned count, unsigned stride, unsigned height, bool interleaved)
{
    for (unsigned i = 0; i < count * 3; i++) {
        uint32_t base = FRAMES + i / 3 * stride * height * 3 / 2, at = base + (i % 3 ? stride * height + (i % 3 - 1) * stride * height / 4 : 0);
        memcpy(memory + PARAMETERS + (i ^ 1) * 4, &at, 4);
    }
    set(v, CMU_BIT_FRAME_MEM_CTRL, 0x1000 | interleaved << 2);
    set(v, 0x180, count);
    set(v, 0x184, stride);
    set(v, CMU_BIT_COMMAND, CMU_VPU_SET_FRAMES);
}

static void picture(CmuVpu *v)
{
    set(v, CMU_BIT_COMMAND, CMU_VPU_PIC_RUN);
    assert(get(v, CMU_BIT_BUSY) == 1 && !v->irq);
    cmu_vpu_finish(v);
    assert(!get(v, CMU_BIT_BUSY) && v->irq && get(v, CMU_BIT_INT_REASON) == 8);
    set(v, CMU_BIT_INT_REASON, 0);
    set(v, CMU_BIT_INT_CLEAR, 1);
    assert(!v->irq);
}

/* Whole stream through a ring smaller than the stream, in pieces that split pictures.
 * piece 0 to 3: each piece ends that many bytes after the beginning of a 00 00 01. */
static void ring(const uint8_t *data, size_t size, unsigned piece, bool interleaved, const char *want, unsigned pictures)
{
    static CmuVpu v;
    const unsigned ring_kb = 8;
    uint32_t wr = RING;
    unsigned shown = 0, waits = 0, stride = 0;
    size_t at = 0;
    Md5 m = md5_start;
    char hash[33];

    start(&v);
    set(&v, CMU_BIT_RD_PTR, RING);
    set(&v, CMU_BIT_WR_PTR, RING);
    sequence(&v, ring_kb);
    assert(get(&v, 0x1c0) == 0x10);                     /* no data yet */
    for (;;) {
        uint32_t rd = get(&v, CMU_BIT_RD_PTR), held = (wr - rd + ring_kb * 1024) % (ring_kb * 1024);
        size_t next = piece > 3 ? size : cmu_h264_start_code(data, size, at + (piece ? 0 : 1)) + piece;
        for (unsigned i = 0; (piece > 3 ? i < piece : at < next) && at < size && held < ring_kb * 1024 - 1; i++, held++) {
            memory[wr] = data[at++];
            wr = wr + 1 == RING + ring_kb * 1024 ? RING : wr + 1;
        }
        set(&v, CMU_BIT_WR_PTR, wr);
        if (!stride) {
            sequence(&v, ring_kb);
            if (get(&v, 0x1c0) == 0x10 && at < size) {
                continue;
            }
            assert(get(&v, 0x1c0) == 1);
            stride = get(&v, 0x1c4) >> 16;
            assert(get(&v, 0x1cc) >= 3);
            frames(&v, get(&v, 0x1cc) + 1, stride, get(&v, 0x1c4) & 0xffff, interleaved);
        }
        set(&v, CMU_BIT_STREAM_PARAM, at == size ? 0xc : 8);
        picture(&v);
        if (get(&v, 0x1c4) == CMU_VPU_NONE_LEFT) {
            break;
        }
        if (get(&v, 0x1d8) == 0x10) {
            waits++;
            assert(get(&v, 0x1c4) == CMU_VPU_NO_DISPLAY && at < size);
            continue;
        }
        assert(get(&v, 0x1d8) == 1 && get(&v, 0x1c4) == get(&v, 0x1dc) && get(&v, 0x19c) >> 31);
        {
            unsigned i = get(&v, 0x1c4), height = get(&v, 0x1bc) & 0xffff;
            uint8_t *y = memory + FRAMES + i * stride * height * 3 / 2, *split = malloc(stride * height / 2);
            const uint8_t *plane[3] = { y, y + stride * height, y + stride * height * 5 / 4 };
            assert(split && get(&v, CMU_BIT_DISPLAY_FLAGS) >> i & 1);
            if (interleaved) {
                for (unsigned k = 0; k < stride * height / 4; k++) {
                    split[k] = plane[1][2 * k];
                    split[stride * height / 4 + k] = plane[1][2 * k + 1];
                }
                plane[1] = split;
                plane[2] = split + stride * height / 4;
            }
            hash_picture(&m, &v.instance[0]->h264.sps[v.instance[0]->h264.active], plane, stride);
            free(split);
            /* The next picture must not use a buffer that is still shown. */
            set(&v, CMU_BIT_DISPLAY_FLAGS, 1u << i);
        }
        shown++;
    }
    md5_text(&m, hash);
    assert(shown == pictures && waits && !strcmp(hash, want));
    assert(!v.refused);
    set(&v, CMU_BIT_COMMAND, CMU_VPU_SEQ_END);
    assert(!v.instance[0]);
    cmu_vpu_reset(&v);
}

static void corners(const uint8_t *data, size_t size)
{
    static CmuVpu v;
    uint32_t rd;

    start(&v);
    memcpy(memory + RING, data, size);
    set(&v, CMU_BIT_RD_PTR, RING);
    set(&v, CMU_BIT_WR_PTR, RING + size);
    picture(&v);                                        /* before the sequence */
    assert(get(&v, 0x1dc) == CMU_VPU_SKIPPED && !get(&v, 0x1d8) && v.refused == 1);
    set(&v, CMU_BIT_STANDARD, 11);                      /* another codec */
    sequence(&v, 64);
    assert(!get(&v, 0x1c0) && v.refused == 2);
    set(&v, CMU_BIT_STANDARD, 0);
    sequence(&v, 64);
    assert(get(&v, 0x1c0) == 1 && get(&v, CMU_BIT_RD_PTR) == RING);
    picture(&v);                                        /* without frame buffers */
    assert(!get(&v, 0x1d8) && v.refused == 3);
    set(&v, 0x180, 33);
    set(&v, 0x184, 176);
    set(&v, CMU_BIT_COMMAND, CMU_VPU_SET_FRAMES);
    assert(v.refused == 4 && !v.instance[0]->buffers);
    frames(&v, 4, 176, 144, true);
    set(&v, CMU_BIT_DISPLAY_FLAGS, 15);                 /* every buffer shown */
    picture(&v);
    assert(get(&v, 0x1dc) == CMU_VPU_NONE_LEFT && get(&v, 0x1c4) == CMU_VPU_NO_DISPLAY && get(&v, CMU_BIT_RD_PTR) == RING);
    set(&v, CMU_BIT_DISPLAY_FLAGS, 1);
    picture(&v);
    assert(get(&v, 0x1dc) == 1 && get(&v, CMU_BIT_DISPLAY_FLAGS) == 3 && !(get(&v, 0x1cc) & 7));
    rd = get(&v, CMU_BIT_RD_PTR);
    assert(rd > RING);
    /* Buffer 1 holds the reference although it is no longer shown. */
    set(&v, CMU_BIT_DISPLAY_FLAGS, 1);
    picture(&v);
    assert(get(&v, 0x1dc) == 2 && (get(&v, 0x1cc) & 7) == 1);
    /* Bad stream pointers, memory that cannot be written. */
    set(&v, CMU_BIT_WR_PTR, RING + (64 << 10) + 1);
    picture(&v);
    assert(!get(&v, 0x1d8));
    set(&v, CMU_BIT_WR_PTR, RING + size);
    set(&v, CMU_BIT_DISPLAY_FLAGS, 0);
    denied = FRAMES + 100;
    picture(&v);
    assert(!get(&v, 0x1d8) && get(&v, 0x1c4) == CMU_VPU_NO_DISPLAY);
    denied = 0;
    set(&v, CMU_BIT_COMMAND, CMU_VPU_FLUSH);
    assert(get(&v, CMU_BIT_RD_PTR) == RING);
    set(&v, CMU_BIT_COMMAND, 9);
    assert(v.reason && !strcmp(v.reason, "command"));
    assert(!get(&v, 0x5000));
    set(&v, 0x5000, 1);
    cmu_vpu_reset(&v);
}

/* Damaged streams may give any picture or an error, never a bad access. */
static void damage(const uint8_t *data, size_t size, unsigned rounds, unsigned *failed)
{
    static uint32_t seed = 1;
    uint8_t *copy = malloc(size);
    char hash[33];
    unsigned pictures;

    assert(copy);
    for (unsigned i = 0; i < rounds; i++) {
        size_t length = size;
        memcpy(copy, data, size);
        for (unsigned k = 0; k < 1 + i % 6; k++) {
            seed = seed * 1664525 + 1013904223;
            copy[(seed >> 8) % (i & 1 ? size : 64)] ^= 1u << (seed >> 5 & 7);
        }
        if (i % 5 == 4) {
            length = (seed >> 7) % size;
        }
        *failed += direct(copy, length, hash, &pictures) != CMU_H264_NO_PICTURE;
    }
    free(copy);
}

int main(int argc, char **argv)
{
    char path[1024], line[256], name[32], action[16], want[33], hash[33];
    unsigned pictures, seen, streams = 0, failed = 0;
    FILE *index;

    assert(argc == 2);
    memory = calloc(1, MEMORY);
    snprintf(path, sizeof(path), "%s/index.txt", argv[1]);
    index = fopen(path, "r");
    assert(memory && index);
    while (fgets(line, sizeof(line), index)) {
        size_t size;
        uint8_t *data;
        CmuH264Result result;
        if (*line == '#') {
            continue;
        }
        assert(sscanf(line, "%31s %u %15s %32s", name, &pictures, action, want) == 4);
        data = slurp(argv[1], name, &size);
        if (strcmp(name, "film")) {                     /* the long one is for the guest */
            result = direct(data, size, hash, &seen);
            if (!strcmp(action, "decode")) {
                if (result != CMU_H264_NO_PICTURE || seen != pictures || strcmp(hash, want)) {
                    printf("%s: result %d, %u pictures, %s\n", name, result, seen, hash);
                    return 1;
                }
            } else {
                assert(result == CMU_H264_UNSUPPORTED && seen < pictures);
            }
            if (size < 11000) {
                damage(data, size, 60, &failed);
            }
        }
        if (!strcmp(name, "cavlc") || !strcmp(name, "cabac")) {
            for (unsigned piece = 0; piece <= 3; piece++) {
                ring(data, size, piece, piece & 1, want, pictures);
            }
            ring(data, size, 1337, false, want, pictures);
            ring(data, size, 1337, true, want, pictures);
        }
        if (!strcmp(name, "cabac")) {
            corners(data, size);
        }
        free(data);
        streams++;
    }
    fclose(index);
    free(memory);
    assert(streams == 11 && failed > 100);
    printf("%u streams, %u damaged streams stopped\n", streams, failed);
    return 0;
}
