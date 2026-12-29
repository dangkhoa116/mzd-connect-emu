/* SPDX-License-Identifier: MIT
 * Bounded functional subset of the Vivante GC2000 3D core (pixel pipes: 2).
 * Register, command and shader encodings: public etnaviv rnndb (state.xml,
 * state_3d.xml, common_3d.xml, isa.xml) and doc/hardware.md. The command
 * streams it has to accept were captured from the original 4.6.9.9754 EGL/GLES.
 *
 * Rendering is synchronous and uses host floating point. It is not a timing,
 * cache or bit-exactness model: sub-pixel snapping, interpolation, filtering
 * and rounding precision of the silicon are unknown. Anything outside the
 * subset stops the front end with a reason; nothing unknown is skipped.
 *
 * Host threads (cmu_3d_threads) only divide the pixels of one large triangle.
 * Each pixel is computed the same way, so the memory afterwards is the same.
 * Only a texture that is also the render target could show the difference.
 */
#ifndef CMU_GPU_3D_H
#define CMU_GPU_3D_H
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#ifdef __SSE2__
#include <emmintrin.h>
#endif
/* Include gpu-fe.h first: cmu_3d_step extends its command decoder. */

/* Host pointer of the 4 KiB page holding a GPU address, or NULL. */
typedef uint8_t *(*Cmu3dPage)(void *opaque, uint32_t address, bool write);
typedef void (*Cmu3dDirty)(void *opaque, uint8_t *page);
/* MMU (0x400..0x410) and event (0x3804) states belong to the device. */
typedef bool (*Cmu3dDevice)(void *opaque, uint32_t reg, uint32_t value);

enum { CMU_3D_PIPES = 2, CMU_3D_TLB = 256, CMU_3D_TEMPS = 64,
       CMU_3D_INSTRUCTIONS = 512, CMU_3D_MAX_STEPS = 65536,
       CMU_3D_MAX_SIZE = 8192, CMU_3D_VERTEX_CACHE = 64 };

typedef struct Cmu3dVertex {
    float p[4], v[12][4];
} Cmu3dVertex;

typedef struct Cmu3dSurface {
    uint32_t base[2], row;      /* row: bytes per line, or per row of 4x4 tiles */
    unsigned bytes;
    bool tiled, super, multi;
} Cmu3dSurface;

/* One level of a texture with 8-bit channels, read from the registers once. */
typedef struct Cmu3dTexture {
    uint32_t serial, face;      /* face: bytes from one cube face to the next */
    bool known, fast;
    Cmu3dSurface s;
    int limit[2];
    uint8_t wrap[2], from[4];   /* from: B G R A, 4 = one, 5 = zero */
} Cmu3dTexture;

typedef struct Cmu3d {
    uint32_t state[0x10000];
    struct { uint32_t tag; uint8_t *page; bool write; } tlb[CMU_3D_TLB];
    struct { uint32_t index; bool valid; Cmu3dVertex vertex; } cache[CMU_3D_VERTEX_CACHE];
    const char *why;            /* First unsupported or invalid item. */
    uint32_t why_value;
    uint64_t draws, resolves, pixels;
    Cmu3dPage page;
    Cmu3dDirty dirty;
    Cmu3dDevice device;
    void *opaque;
    uint32_t serial;            /* Changes with every command and register. */
    Cmu3dTexture textures[12][14];
    float byte[256];            /* n / 255 */
    struct Cmu3dPool *pool;     /* NULL: draw on the calling thread only. */
} Cmu3d;

static inline bool cmu_3d_stop(Cmu3d *g, const char *why, uint32_t value)
{
    if (!g->why) {
        g->why = why;
        g->why_value = value;
    }
    return false;
}

static inline void cmu_3d_init(Cmu3d *g, Cmu3dPage page, Cmu3dDirty dirty,
                               Cmu3dDevice device, void *opaque)
{
    memset(g, 0, sizeof *g);
    g->page = page;
    g->dirty = dirty;
    g->device = device;
    g->opaque = opaque;
    for (unsigned i = 0; i < 256; i++) {
        g->byte[i] = (float)i / 255.0f;
    }
}

static inline uint32_t cmu_3d_reg(const Cmu3d *g, uint32_t reg)
{
    return g->state[reg / 4];
}
static inline float cmu_3d_real(const Cmu3d *g, uint32_t reg)
{
    float value;
    memcpy(&value, &g->state[reg / 4], sizeof value);
    return value;
}

/* Guest page tables may change between commands: the cache lives for one. */
static inline void cmu_3d_flush(Cmu3d *g)
{
    for (unsigned i = 0; i < CMU_3D_TLB; i++) {
        if (g->tlb[i].page && g->tlb[i].write && g->dirty) {
            g->dirty(g->opaque, g->tlb[i].page);
        }
        g->tlb[i].page = NULL;
    }
    g->serial++;
}

static inline uint8_t *cmu_3d_memory(Cmu3d *g, uint32_t address, unsigned size, bool write)
{
    uint32_t tag = address >> 12;
    unsigned slot = (tag ^ tag >> 8) % CMU_3D_TLB;
    if ((address & 4095) + size > 4096) {
        cmu_3d_stop(g, "access crosses a page", address);
        return NULL;
    }
    if (!g->tlb[slot].page || g->tlb[slot].tag != tag || (write && !g->tlb[slot].write)) {
        uint8_t *page = g->page(g->opaque, address & ~4095u, write);
        if (g->tlb[slot].page && g->tlb[slot].write && g->dirty) {
            g->dirty(g->opaque, g->tlb[slot].page);
        }
        g->tlb[slot].page = page;
        g->tlb[slot].tag = tag;
        g->tlb[slot].write = write;
        if (!page) {
            cmu_3d_stop(g, "GPU address is not RAM", address);
            return NULL;
        }
    }
    return g->tlb[slot].page + (address & 4095);
}
static inline uint32_t cmu_3d_get(const uint8_t *p, unsigned bytes)
{
    uint32_t value = 0;
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    if (bytes == 4) {
        memcpy(&value, p, 4);
        return value;
    }
#endif
    for (unsigned i = 0; i < bytes; i++) {
        value |= (uint32_t)p[i] << (8 * i);
    }
    return value;
}
static inline void cmu_3d_put(uint8_t *p, unsigned bytes, uint32_t value)
{
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__
    if (bytes == 4) {
        memcpy(p, &value, 4);
        return;
    }
#endif
    for (unsigned i = 0; i < bytes; i++) {
        p[i] = (uint8_t)(value >> (8 * i));
    }
}
static inline bool cmu_3d_read(Cmu3d *g, uint32_t address, unsigned bytes, uint32_t *value)
{
    *value = 0;
    for (unsigned i = 0; i < bytes; i++) {      /* Client data may be unaligned. */
        uint8_t *p = cmu_3d_memory(g, address + i, 1, false);
        if (!p) {
            return false;
        }
        *value |= (uint32_t)*p << (8 * i);
    }
    return true;
}

/* 4x4 tiles, 64x64 supertiles, and their split over two pixel pipes. */
static inline uint32_t cmu_3d_address(const Cmu3dSurface *s, uint32_t x, uint32_t y)
{
    unsigned pipe = 0;
    uint32_t inside;
    if (!s->tiled) {
        return s->base[0] + y * s->row + x * s->bytes;
    }
    if (s->multi && s->super) {
        pipe = (x >> 3 ^ y >> 2) & 1;
        x = (x & ~8u) | (y & 4) << 1;
        y = (y >> 1 & ~3u) | (y & 3);
    } else if (s->multi) {
        pipe = (x >> 2 ^ y >> 2) & 1;
        x = (x & ~4u) | (y & 4);
        y = (y >> 1 & ~3u) | (y & 3);
    }
    inside = (y & 3) * 4 + (x & 3);
    if (!s->super) {
        return s->base[pipe] + (y >> 2) * s->row + ((x >> 2) * 16 + inside) * s->bytes;
    }
    inside |= (x >> 2 & 1) << 4 | (y >> 2 & 3) << 5 | (x >> 3 & 7) << 7 | (y >> 4 & 3) << 10;
    return s->base[pipe] + (y >> 6) * s->row * 16 + ((x >> 6) * 4096 + inside) * s->bytes;
}

/* Tile status: two bits for every 64 bytes counted from the surface base.
 * 1 = cleared. 2/3 = compressed: this model never writes those. For writes a
 * cleared tile is filled first and then marked as ordinary data.
 */
static inline uint8_t *cmu_3d_pixel(Cmu3d *g, const Cmu3dSurface *s, uint32_t x, uint32_t y,
                                    bool write, bool depth)
{
    uint32_t address = cmu_3d_address(s, x, y), config = cmu_3d_reg(g, 0x1654);
    if (s->tiled && config & (depth ? 1 : 2)) {
        uint32_t base = cmu_3d_reg(g, depth ? 0x1668 : 0x165c);
        uint32_t tile = (address - base) >> 6;
        uint32_t clear = cmu_3d_reg(g, depth ? 0x166c : 0x1660);
        uint8_t *status, *data;
        unsigned shift = tile % 4 * 2, kind;
        if (address < base) {
            cmu_3d_stop(g, "surface is outside its tile status", address);
            return NULL;
        }
        status = cmu_3d_memory(g, cmu_3d_reg(g, depth ? 0x1664 : 0x1658) + tile / 4, 1, false);
        if (!status) {
            return NULL;
        }
        kind = *status >> shift & 3;
        if (kind > 1) {
            cmu_3d_stop(g, "compressed tile", address);
            return NULL;
        }
        if (kind) {
            /* Reads fill too: the visible contents stay the same. */
            data = cmu_3d_memory(g, address & ~63u, 64, true);
            status = data ? cmu_3d_memory(g, cmu_3d_reg(g, depth ? 0x1664 : 0x1658) + tile / 4, 1, true) : NULL;
            if (!status) {
                return NULL;
            }
            for (unsigned i = 0; i < 64; i += 4) {
                cmu_3d_put(data + i, 4, clear);
            }
            *status &= (uint8_t)~(3u << shift);
        }
    }
    return cmu_3d_memory(g, address, s->bytes, write);
}

/* Render formats 0..6 of PE and RS, as 8-bit channels in B, G, R, A order;
 * 7 is YUY2, which RS only copies. */
static inline unsigned cmu_3d_format_bytes(unsigned format)
{
    return format < 5 || format == 7 ? 2 : format < 7 ? 4 : 0;
}
static inline void cmu_3d_layout(unsigned format, unsigned bits[4])
{
    static const uint8_t table[7][4] = {
        {4, 4, 4, 0}, {4, 4, 4, 4}, {5, 5, 5, 0}, {5, 5, 5, 1}, {5, 6, 5, 0}, {8, 8, 8, 0}, {8, 8, 8, 8}
    };
    for (unsigned i = 0; i < 4; i++) {
        bits[i] = table[format][i];
    }
}
static inline void cmu_3d_unpack(unsigned format, uint32_t value, float bgra[4])
{
    unsigned bits[4];
    cmu_3d_layout(format, bits);
    for (unsigned i = 0; i < 4; i++) {
        uint32_t top = (1u << bits[i]) - 1;
        bgra[i] = bits[i] ? (float)(value & top) / (float)top : 1.0f;
        value >>= bits[i];
    }
}
static inline float cmu_3d_clamp(float value)
{
    return value > 0 ? value < 1 ? value : 1 : 0;       /* NaN becomes 0. */
}
#ifdef __SSE2__
/* Four channels in memory order. Divide exactly as in the byte table.
 * MAXPS returns its second operand for NaN, as required by clamp. */
static inline __m128 cmu_3d_bytes4(uint32_t packed)
{
    __m128i bytes = _mm_cvtsi32_si128((int)packed);
    __m128i words = _mm_unpacklo_epi8(bytes, _mm_setzero_si128());
    __m128i channels = _mm_unpacklo_epi16(words, _mm_setzero_si128());
    return _mm_div_ps(_mm_cvtepi32_ps(channels), _mm_set1_ps(255.0f));
}
static inline uint32_t cmu_3d_pack4(__m128 value)
{
    value = _mm_min_ps(_mm_max_ps(value, _mm_setzero_ps()), _mm_set1_ps(1.0f));
    value = _mm_add_ps(_mm_mul_ps(value, _mm_set1_ps(255.0f)), _mm_set1_ps(0.5f));
    __m128i words = _mm_packs_epi32(_mm_cvttps_epi32(value), _mm_setzero_si128());
    return (uint32_t)_mm_cvtsi128_si32(_mm_packus_epi16(words, _mm_setzero_si128()));
}
#endif

static inline uint32_t cmu_3d_pack(unsigned format, const float bgra[4], uint32_t old, unsigned mask)
{
    unsigned bits[4], shift = 0;
    uint32_t value = 0;
    cmu_3d_layout(format, bits);
    for (unsigned i = 0; i < 4; i++) {
        uint32_t top = (1u << bits[i]) - 1;
        value |= (mask >> i & 1 ? (uint32_t)(cmu_3d_clamp(bgra[i]) * (float)top + 0.5f) : old >> shift & top) << shift;
        shift += bits[i];
    }
    return value;       /* The X bits of X formats are written as zero. */
}

/* Planar (YV12) or two-plane (NV12) 4:2:0 to YUY2 in 4x4 tiles. Each chroma row
 * serves two rows; whether the silicon mixes neighbours is unknown. */
static inline bool cmu_3d_yuv(Cmu3d *g)
{
    uint32_t config = cmu_3d_reg(g, 0x1678), window = cmu_3d_reg(g, 0x167c);
    uint32_t width = window & 0xffff, height = window >> 16;
    bool planar = !(config >> 4 & 3);
    Cmu3dSurface s = { { cmu_3d_reg(g, 0x1698), 0 }, cmu_3d_reg(g, 0x169c) * 4, 2, true, false, false };
    if (config & ~0x11u || !width || !height || width & 1 || width > CMU_3D_MAX_SIZE || height > CMU_3D_MAX_SIZE) {
        return cmu_3d_stop(g, "resolve YUV output", config);
    }
    for (uint32_t y = 0; y < height; y++) {
        for (uint32_t x = 0; x < width; x += 2) {
            uint32_t u = y / 2 * cmu_3d_reg(g, 0x168c) + cmu_3d_reg(g, 0x1688) + (planar ? x / 2 : x);
            uint32_t v = planar ? y / 2 * cmu_3d_reg(g, 0x1694) + cmu_3d_reg(g, 0x1690) + x / 2 : u + 1;
            uint32_t luma = cmu_3d_reg(g, 0x1680) + y * cmu_3d_reg(g, 0x1684) + x, part[4];
            uint8_t *p;
            if (!cmu_3d_read(g, luma, 1, &part[0]) || !cmu_3d_read(g, u, 1, &part[1]) ||
                !cmu_3d_read(g, luma + 1, 1, &part[2]) || !cmu_3d_read(g, v, 1, &part[3])) {
                return false;
            }
            p = cmu_3d_memory(g, cmu_3d_address(&s, x, y), 4, true);
            if (!p) {
                return false;
            }
            cmu_3d_put(p, 4, part[0] | part[1] << 8 | part[2] << 16 | part[3] << 24);
        }
    }
    g->resolves++;
    return true;
}

/* ---- Host threads ---- */
/* A block is 64x128 pixels: whole supertiles of both pipes, so that no two
 * blocks share a tile, or a byte of tile status. */
enum { CMU_3D_BLOCK_X = 64, CMU_3D_BLOCK_Y = 128, CMU_3D_PARALLEL = 4096 /* pixels */, CMU_3D_MAX_THREADS = 32 };

/* Work on one block; the blocks may run in any order and at the same time. */
typedef bool (*Cmu3dBlock)(Cmu3d *g, const void *what, unsigned block);

typedef struct Cmu3dWorker {
    struct Cmu3dPool *pool;
    const Cmu3d *owner;         /* Whose registers these are. */
    uint32_t bad;               /* First block that stopped. */
    Cmu3d g;                    /* Own registers, pages, reason and count. */
} Cmu3dWorker;

/* A page the caller has looked up. It is complete, and stays, once EPOCH is that
 * of the pool. */
typedef struct Cmu3dShared {
    uint64_t epoch;
    uint32_t key;               /* page number, and whether it may be written */
    uint8_t *page;
} Cmu3dShared;

typedef struct Cmu3dPool {
    Cmu3d *owner;
    unsigned count;
    Cmu3dWorker *workers[CMU_3D_MAX_THREADS];
    pthread_mutex_t lock, ask;
    pthread_cond_t wake, progress;
    /* Under lock. */
    uint64_t job;
    bool open;
    /* Atomic. */
    unsigned active, next, done, bad;
    int asked;                  /* 1: a worker waits for a page; 2: answered. */
    Cmu3dBlock block;
    const void *what;
    unsigned blocks;
    uint32_t address;
    bool write;
    uint8_t *page;
    /* One epoch: one command of one owner. */
    const Cmu3d *of;
    uint32_t serial;
    uint64_t epoch;
    Cmu3dShared pages[2048];
} Cmu3dPool;

static inline Cmu3dShared *cmu_3d_shared(Cmu3dPool *pool, uint32_t address, bool write)
{
    uint32_t key = address >> 12 << 1 | write;
    return &pool->pages[(key ^ key >> 11) % 2048];
}

static inline void cmu_3d_relax(unsigned *turns)
{
    if (++*turns > 200) {
        sched_yield();
    } else {
#if defined(__x86_64__) || defined(__i386__)
        __builtin_ia32_pause();
#endif
    }
}

/* Only the calling thread may use the device's memory callbacks. */
static inline uint8_t *cmu_3d_worker_page(void *opaque, uint32_t address, bool write)
{
    Cmu3dPool *pool = ((Cmu3dWorker *)opaque)->pool;
    Cmu3dShared *known = cmu_3d_shared(pool, address, write);
    uint8_t *page;
    unsigned turns = 0;
    if (__atomic_load_n(&known->epoch, __ATOMIC_ACQUIRE) == pool->epoch && known->key == (address >> 12 << 1 | write)) {
        return known->page;
    }
    pthread_mutex_lock(&pool->ask);
    pool->address = address;
    pool->write = write;
    pthread_mutex_lock(&pool->lock);
    __atomic_store_n(&pool->asked, 1, __ATOMIC_RELEASE);
    pthread_cond_signal(&pool->progress);
    pthread_mutex_unlock(&pool->lock);
    while (__atomic_load_n(&pool->asked, __ATOMIC_ACQUIRE) != 2) {
        cmu_3d_relax(&turns);
    }
    page = pool->page;
    __atomic_store_n(&pool->asked, 0, __ATOMIC_RELEASE);
    pthread_mutex_unlock(&pool->ask);
    return page;
}

static inline void *cmu_3d_worker(void *opaque)
{
    Cmu3dWorker *w = opaque;
    Cmu3dPool *pool = w->pool;
    uint64_t seen = 0;
    for (;;) {
        pthread_mutex_lock(&pool->lock);
        while (!pool->open || pool->job == seen) {
            pthread_cond_wait(&pool->wake, &pool->lock);
        }
        seen = pool->job;
        __atomic_add_fetch(&pool->active, 1, __ATOMIC_ACQ_REL);
        pthread_mutex_unlock(&pool->lock);
        if (w->owner != pool->owner || w->g.serial != pool->owner->serial) {
            memcpy(w->g.state, pool->owner->state, 0xe000);     /* past the last known state */
            memset(w->g.tlb, 0, sizeof w->g.tlb);
            memset(w->g.textures, 0, sizeof w->g.textures);
            w->g.serial = pool->owner->serial;
            w->owner = pool->owner;
        }
        for (;;) {
            unsigned block = __atomic_fetch_add(&pool->next, 1, __ATOMIC_ACQ_REL);
            if (block >= pool->blocks) {
                break;
            }
            if (block < __atomic_load_n(&pool->bad, __ATOMIC_ACQUIRE) && !pool->block(&w->g, pool->what, block)) {
                unsigned bad = __atomic_load_n(&pool->bad, __ATOMIC_ACQUIRE);
                w->bad = block;
                while (block < bad && !__atomic_compare_exchange_n(&pool->bad, &bad, block, false,
                                                                   __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
                }
            }
            if (__atomic_add_fetch(&pool->done, 1, __ATOMIC_ACQ_REL) == pool->blocks) {
                pthread_mutex_lock(&pool->lock);
                pthread_cond_signal(&pool->progress);
                pthread_mutex_unlock(&pool->lock);
            }
        }
        __atomic_sub_fetch(&pool->active, 1, __ATOMIC_ACQ_REL);
    }
    return NULL;
}

/* COUNT threads next to the caller, for the life of the process. Fewer than two
 * would not help. False if they cannot be made; drawing then stays serial. */
static inline bool cmu_3d_threads(Cmu3d *g, unsigned count)
{
    Cmu3dPool *pool;
    sigset_t all, old;
    count = count < CMU_3D_MAX_THREADS ? count : CMU_3D_MAX_THREADS;
    if (count < 2 || g->pool) {
        return count < 2;
    }
    pool = calloc(1, sizeof *pool);
    if (!pool) {
        return false;
    }
    pthread_mutex_init(&pool->lock, NULL);
    pthread_mutex_init(&pool->ask, NULL);
    pthread_cond_init(&pool->wake, NULL);
    pthread_cond_init(&pool->progress, NULL);
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &old);
    while (pool->count < count) {
        Cmu3dWorker *w = calloc(1, sizeof *w);
        pthread_t thread;
        if (!w) {
            break;
        }
        w->pool = pool;
        cmu_3d_init(&w->g, cmu_3d_worker_page, NULL, NULL, w);
        if (pthread_create(&thread, NULL, cmu_3d_worker, w)) {
            free(w);
            break;
        }
        pthread_detach(thread);
        pool->workers[pool->count++] = w;
    }
    pthread_sigmask(SIG_SETMASK, &old, NULL);
    if (!pool->count) {
        free(pool);
        return false;
    }
    g->pool = pool;
    return pool->count == count;
}

/* All blocks, by the threads if there are any. The result is that of block 0, 1,
 * 2... in turn, up to the first that stops. */
static inline bool cmu_3d_share(Cmu3d *g, Cmu3dBlock block, const void *what, unsigned blocks)
{
    Cmu3dPool *pool = g->pool;
    unsigned turns = 0;
    if (!pool || blocks < 2) {
        for (unsigned i = 0; i < blocks; i++) {
            if (!block(g, what, i)) {
                return false;
            }
        }
        return true;
    }
    pool->owner = g;
    pool->block = block;
    pool->what = what;
    pool->blocks = blocks;
    if (pool->of != g || pool->serial != g->serial) {
        pool->of = g;
        pool->serial = g->serial;
        pool->epoch++;
    }
    pool->next = pool->done = 0;
    pool->bad = UINT32_MAX;
    pthread_mutex_lock(&pool->lock);
    pool->job++;
    pool->open = true;
    pthread_cond_broadcast(&pool->wake);
    pthread_mutex_unlock(&pool->lock);
    while (__atomic_load_n(&pool->done, __ATOMIC_ACQUIRE) < pool->blocks) {
        if (__atomic_load_n(&pool->asked, __ATOMIC_ACQUIRE) == 1) {
            const char *why = g->why;
            uint32_t value = g->why_value;
            Cmu3dShared *known = cmu_3d_shared(pool, pool->address, pool->write);
            pool->page = cmu_3d_memory(g, pool->address, 1, pool->write);
            if (pool->page && known->epoch != pool->epoch) {
                known->key = pool->address >> 12 << 1 | pool->write;
                known->page = pool->page;
                __atomic_store_n(&known->epoch, pool->epoch, __ATOMIC_RELEASE);
            }
            g->why = why;               /* The worker reports it. */
            g->why_value = value;
            __atomic_store_n(&pool->asked, 2, __ATOMIC_RELEASE);
            turns = 0;
        } else if (turns >= 256) {
            /* Bursts of page requests need a quick response. During long
             * draws, sleep until a page is needed or the last block ends.
             * Recheck under the signalers' lock to avoid a lost wakeup. */
            pthread_mutex_lock(&pool->lock);
            while (__atomic_load_n(&pool->asked, __ATOMIC_ACQUIRE) != 1 &&
                   __atomic_load_n(&pool->done, __ATOMIC_ACQUIRE) < blocks) {
                pthread_cond_wait(&pool->progress, &pool->lock);
            }
            pthread_mutex_unlock(&pool->lock);
            turns = 0;
        } else {
            cmu_3d_relax(&turns);
        }
    }
    pthread_mutex_lock(&pool->lock);
    pool->open = false;                 /* Threads that come too late stay out. */
    pthread_mutex_unlock(&pool->lock);
    while (__atomic_load_n(&pool->active, __ATOMIC_ACQUIRE)) {
        cmu_3d_relax(&turns);
    }
    for (unsigned i = 0; i < pool->count; i++) {
        Cmu3dWorker *w = pool->workers[i];
        g->pixels += w->g.pixels;
        w->g.pixels = 0;
        if (w->g.why && w->bad == pool->bad) {
            cmu_3d_stop(g, w->g.why, w->g.why_value);
        }
        w->g.why = NULL;
    }
    return pool->bad == UINT32_MAX;
}

/* Can blocks of this surface be written in any order? Not if two could share a
 * byte of tile status, or a tile. */
static inline bool cmu_3d_apart(const Cmu3d *g, const Cmu3dSurface *s, bool depth)
{
    uint32_t status = cmu_3d_reg(g, depth ? 0x1668 : 0x165c);
    return !(cmu_3d_reg(g, 0x1654) & (depth ? 1 : 2)) ||
           !(((s->base[0] - status) | (s->base[1] - status) | s->row) & 255 || status & 63);
}

/* ---- Resolve engine: copy, fill, tiling and tile status removal ---- */
typedef struct Cmu3dResolve {
    Cmu3dSurface s[2];
    uint32_t x0[2], y0[2], width, height, total;
    unsigned columns, rows;     /* blocks of 64x128 source pixels */
} Cmu3dResolve;

static inline bool cmu_3d_resolve_block(Cmu3d *g, const void *what, unsigned block)
{
    const Cmu3dResolve *r = what;
    uint32_t config = cmu_3d_reg(g, 0x1604), clear = cmu_3d_reg(g, 0x163c);
    unsigned from = config & 31, to = config >> 8 & 31, mode = clear >> 16 & 3;
    unsigned half_x = config >> 5 & 1, half_y = config >> 6 & 1;
    bool copy4 = !mode && !half_x && !half_y && from == to && r->s[0].bytes == 4 &&
                 !(config >> 29 & 1) && !(r->s[0].tiled && (cmu_3d_reg(g, 0x1654) & 2));
    uint32_t low[2] = { 0, 0 }, high[2] = { r->width, r->height };
    if (r->columns) {
        uint32_t x = (r->x0[0] / CMU_3D_BLOCK_X + block % r->columns) * CMU_3D_BLOCK_X;
        uint32_t y = (r->y0[0] / CMU_3D_BLOCK_Y + block / r->columns) * CMU_3D_BLOCK_Y;
        low[0] = x > r->x0[0] ? x - r->x0[0] : 0;
        low[1] = y > r->y0[0] ? y - r->y0[0] : 0;
        x += CMU_3D_BLOCK_X - r->x0[0];
        y += CMU_3D_BLOCK_Y - r->y0[0];
        high[0] = x < high[0] ? x : high[0];
        high[1] = y < high[1] ? y : high[1];
    }
    for (uint32_t y = low[1]; y < high[1]; y += 1 + half_y) {
        /* A flip mirrors the rows of both pipe windows together. */
        uint32_t row = config >> 30 & 1 ? r->total - 1 - ((r->y0[0] + y) >> half_y) : (r->y0[1] + y) >> half_y;
        for (uint32_t x = low[0]; x < high[0]; x += 1 + half_x) {
            uint32_t address = cmu_3d_address(&r->s[1], (r->x0[1] + x) >> half_x, row);
            uint32_t value = cmu_3d_reg(g, 0x1640);
            uint8_t *p;
            /* Four adjacent pixels are contiguous even in split supertiles
             * when the run starts at a tile boundary. Preserve the forward
             * order for aliased surfaces and never batch across a page. */
            if (copy4 && !((r->x0[0] + x) & 3) && !((r->x0[1] + x) & 3) && x + 4 <= high[0]) {
                uint32_t src = cmu_3d_address(&r->s[0], r->x0[0] + x, r->y0[0] + y);
                if ((src & 4095) <= 4080 && (address & 4095) <= 4080) {
                    const uint8_t *q = cmu_3d_memory(g, src, 16, false);
                    if (!q || !(p = cmu_3d_memory(g, address, 16, true))) {
                        return false;
                    }
                    for (unsigned i = 0; i < 16; i += 4) {
                        cmu_3d_put(p + i, 4, cmu_3d_get(q + i, 4));
                    }
                    x += 3;
                    continue;
                }
            }
            if (!mode) {
                float sum[4] = {0}, one[4];
                unsigned count = 0;
                for (unsigned j = 0; j <= half_y; j++) {
                    for (unsigned i = 0; i <= half_x; i++, count++) {
                        p = cmu_3d_pixel(g, &r->s[0], r->x0[0] + x + i, r->y0[0] + y + j, false, false);
                        if (!p) {
                            return false;
                        }
                        value = cmu_3d_get(p, r->s[0].bytes);
                        if (half_x || half_y || from != to || config >> 29 & 1) {
                            cmu_3d_unpack(from, value, one);
                            for (unsigned k = 0; k < 4; k++) {
                                sum[k] += one[k];
                            }
                        }
                    }
                }
                if (half_x || half_y || from != to || config >> 29 & 1) {
                    for (unsigned k = 0; k < 4; k++) {
                        sum[k] /= (float)count;
                    }
                    if (config >> 29 & 1) {
                        float red = sum[2];
                        sum[2] = sum[0];
                        sum[0] = red;
                    }
                    value = cmu_3d_pack(to, sum, 0, 15);
                }
            }
            p = cmu_3d_memory(g, address, r->s[1].bytes, true);
            if (!p) {
                return false;
            }
            if (mode && (clear & 15) != 15) {
                uint32_t keep = 0;
                for (unsigned i = 0; i < 4; i++) {
                    keep |= clear >> i & 1 ? 0 : 0xffu << (i * 8);
                }
                value = (value & ~keep) | (cmu_3d_get(p, 4) & keep);
            }
            cmu_3d_put(p, r->s[1].bytes, value);
        }
    }
    return true;
}

static inline bool cmu_3d_resolve(Cmu3d *g)
{
    uint32_t config = cmu_3d_reg(g, 0x1604), clear = cmu_3d_reg(g, 0x163c);
    uint32_t window = cmu_3d_reg(g, 0x1620), width = window & 0xffff, height = window >> 16;
    unsigned from = config & 31, to = config >> 8 & 31, mode = clear >> 16 & 3;
    unsigned half_x = config >> 5 & 1, half_y = config >> 6 & 1;
    uint32_t total = (height + (cmu_3d_reg(g, 0x1704) >> 16)) >> half_y;
    if (cmu_3d_reg(g, 0x1678) & 1) {        /* Its own source, window and target. */
        return cmu_3d_yuv(g);
    }
    if (config & ~0x60005fffu || from > 7 || to > 7 ||
        ((from == 7 || to == 7) && (from != to || half_x || half_y || config >> 29 & 1))) {
        return cmu_3d_stop(g, "resolve configuration", config);
    }
    if (!width || !height || width > CMU_3D_MAX_SIZE || height > CMU_3D_MAX_SIZE) {
        return cmu_3d_stop(g, "resolve window", window);
    }
    if (cmu_3d_reg(g, 0x16a0) & 0x303) {
        return cmu_3d_stop(g, "resolve anti-aliasing or endian mode", cmu_3d_reg(g, 0x16a0));
    }
    /* One fill word: bits 0-3 enable its bytes. The original driver clears
     * only stencil with 0x0001; the open one repeats the four bits. */
    if (mode > 1 || (mode && (half_x || half_y || !(clear & 15) ||
        (clear >> 4 & 0xfff && (clear & 0xffff) != (clear & 15) * 0x1111) ||
        ((clear & 15) != 15 && cmu_3d_format_bytes(to) != 4)))) {
        return cmu_3d_stop(g, "resolve fill mode", clear);
    }
    if ((cmu_3d_reg(g, 0x160c) | cmu_3d_reg(g, 0x1614)) & 0x28000000) {
        return cmu_3d_stop(g, "resolve stride mode", cmu_3d_reg(g, 0x160c) | cmu_3d_reg(g, 0x1614));
    }
    for (unsigned pipe = 0; pipe < CMU_3D_PIPES; pipe++) {
        Cmu3dResolve r = { .width = width, .height = height, .total = total };
        Cmu3dSurface *s = r.s;
        uint32_t offset = cmu_3d_reg(g, 0x1700 + pipe * 4);
        for (unsigned i = 0; i < 2; i++) {
            uint32_t stride = cmu_3d_reg(g, i ? 0x1614 : 0x160c), address = i ? 0x16e0 : 0x16c0;
            bool multi = stride >> 30 & 1;
            s[i].tiled = config >> (i ? 14 : 7) & 1;
            s[i].super = stride >> 31;
            s[i].multi = multi;
            s[i].row = stride & 0x3ffff;
            s[i].bytes = cmu_3d_format_bytes(i ? to : from);
            /* Both pipes address the whole surface with their own window
             * offset. The original driver leaves a stale second address for
             * surfaces that are not split. */
            s[i].base[0] = cmu_3d_reg(g, address);
            s[i].base[1] = cmu_3d_reg(g, address + 4);
            r.x0[i] = offset & 0xffff;
            r.y0[i] = offset >> 16;
            if (!s[i].tiled && (s[i].super || multi) && (i || !mode)) {     /* a fill has no source */
                return cmu_3d_stop(g, "resolve tiling of a linear surface", stride);
            }
        }
        /* In place, or with odd halves: one part, in order. */
        if ((uint64_t)width * height >= CMU_3D_PARALLEL && (mode || s[0].base[0] != s[1].base[0]) &&
            !((offset & 1 && half_x) || (offset >> 16 & 1 && half_y)) && (mode || cmu_3d_apart(g, &s[0], false))) {
            r.columns = (r.x0[0] + width - 1) / CMU_3D_BLOCK_X - r.x0[0] / CMU_3D_BLOCK_X + 1;
            r.rows = (r.y0[0] + height - 1) / CMU_3D_BLOCK_Y - r.y0[0] / CMU_3D_BLOCK_Y + 1;
        }
        if (!cmu_3d_share(g, cmu_3d_resolve_block, &r, r.columns ? r.columns * r.rows : 1)) {
            return false;
        }
    }
    g->resolves++;
    return true;
}

/* ---- Textures ---- */
static inline void cmu_3d_etc1(const uint8_t *block, unsigned x, unsigned y, float rgba[4])
{
    static const uint8_t step[8][2] = { {2, 8}, {5, 17}, {9, 29}, {13, 42}, {18, 60}, {24, 80}, {33, 106}, {47, 183} };
    bool flip = block[3] & 1, second = flip ? y > 1 : x > 1;
    unsigned table = block[3] >> (second ? 2 : 5) & 7, bit = x * 4 + y;
    uint32_t low = (uint32_t)block[6] << 8 | block[7], high = (uint32_t)block[4] << 8 | block[5];
    int delta = step[table][low >> bit & 1];
    if (high >> bit & 1) {
        delta = -delta;
    }
    for (unsigned i = 0; i < 3; i++) {
        int base, value;
        if (block[3] & 2) {
            base = block[i] >> 3;
            if (second) {
                int d = block[i] & 7;
                base = (base + (d > 3 ? d - 8 : d)) & 31;
            }
            base = base << 3 | base >> 2;
        } else {
            base = (second ? block[i] : block[i] >> 4) & 15;
            base *= 17;
        }
        value = base + delta;
        rgba[i] = (float)(value < 0 ? 0 : value > 255 ? 255 : value) / 255.0f;
    }
    rgba[3] = 1;
}

static inline bool cmu_3d_texel(Cmu3d *g, unsigned unit, unsigned face, unsigned level, int x, int y, float rgba[4])
{
    uint32_t config = cmu_3d_reg(g, 0x2000 + unit * 4), extra = cmu_3d_reg(g, 0x21c0 + unit * 4);
    uint32_t size = cmu_3d_reg(g, 0x2040 + unit * 4);
    uint32_t base = cmu_3d_reg(g, 0x2400 + level * 64 + unit * 4), value;
    unsigned format = config >> 13 & 31, align = extra >> 26 & 7, more = extra & 63;
    int width = (int)((size & 0xffff) >> level), height = (int)(size >> 16 >> level);
    int limit[2] = { width ? width : 1, height ? height : 1 }, at[2] = { x, y };
    float raw[4], bgra[4];
    Cmu3dSurface s = { .base = { base, base }, .tiled = true, .super = align == 2 };
    uint8_t *p;
    for (unsigned i = 0; i < 2; i++) {
        unsigned wrap = config >> (3 + i * 2) & 3;
        int n = limit[i], c = at[i];
        if (wrap == 0) {
            c = (c % n + n) % n;
        } else if (wrap == 1) {
            c = (c % (2 * n) + 2 * n) % (2 * n);
            c = c < n ? c : 2 * n - 1 - c;
        } else if (wrap == 2) {
            c = c < 0 ? 0 : c >= n ? n - 1 : c;
        } else if (c < 0 || c >= n) {
            /* Border. The library offers no way to set its colour. */
            memset(rgba, 0, 4 * sizeof *rgba);
            return true;
        }
        at[i] = c;
    }
    x = at[0];
    y = at[1];
    if (format == 30) {         /* ETC1 blocks are stored in reading order. */
        unsigned pitch = ((unsigned)limit[0] + 3) / 4 * 8;
        base += face * pitch * (((unsigned)limit[1] + 3) / 4);
        p = cmu_3d_memory(g, base + (unsigned)y / 4 * pitch + (unsigned)x / 4 * 8, 8, false);
        if (!p) {
            return false;
        }
        cmu_3d_etc1(p, x & 3, y & 3, raw);
    } else {
        unsigned round = align == 0 ? 4 : align == 1 ? 16 : 64;
        s.bytes = format >= 1 && format <= 3 ? 1 : !format || format == 17 || (format >= 7 && format <= 10) ? 4 : 2;
        /* Format 0 goes on in the extra field; 12 there is 2-10-10-10. */
        if ((format ? more : more != 12) || format > 17 || align > 2) {
            return cmu_3d_stop(g, "texture format or layout", format | align << 8 | more << 16);
        }
        if ((config >> 20 & 3) == 3) {
            s.tiled = s.super = false;
            s.row = cmu_3d_reg(g, 0x2c00 + level * 64 + unit * 4);
        } else if (config >> 20 & 3) {
            return cmu_3d_stop(g, "texture addressing mode", config);
        } else {
            unsigned rows = align == 2 ? 64 : 4;
            s.row = ((unsigned)limit[0] + round - 1) / round * round * 4 * s.bytes;
            /* The six faces of a level follow each other. */
            s.base[0] += face * (s.row / 4) * (((unsigned)limit[1] + rows - 1) / rows * rows);
        }
        p = cmu_3d_memory(g, cmu_3d_address(&s, (uint32_t)x, (uint32_t)y), s.bytes, false);
        if (!p) {
            return false;
        }
        value = cmu_3d_get(p, s.bytes);
        if (!format) {
            for (unsigned i = 0; i < 3; i++) {
                raw[i] = (float)(value >> (i * 10) & 1023) / 1023.0f;
            }
            raw[3] = (float)(value >> 30) / 3.0f;
        } else if (format == 14 || format == 15) {      /* YUY2, UYVY: BT.601, video range */
            uint32_t both;
            unsigned luma = format == 14 ? 0 : 8;
            float l, u, v;
            p = cmu_3d_memory(g, cmu_3d_address(&s, (uint32_t)x ^ 1, (uint32_t)y), 2, false);
            if (!p) {
                return false;
            }
            both = x & 1 ? cmu_3d_get(p, 2) | value << 16 : value | cmu_3d_get(p, 2) << 16;
            l = ((float)(value >> luma & 255) - 16) * 1.164384f;
            u = (float)(both >> (8 - luma) & 255) - 128;
            v = (float)(both >> (24 - luma) & 255) - 128;
            raw[0] = cmu_3d_clamp((l + 1.596027f * v) / 255.0f);
            raw[1] = cmu_3d_clamp((l - 0.391762f * u - 0.812968f * v) / 255.0f);
            raw[2] = cmu_3d_clamp((l + 2.017232f * u) / 255.0f);
            raw[3] = 1;
        } else if (format > 15) {                       /* D16, D24 above 8 other bits */
            raw[0] = raw[1] = raw[2] = format == 16 ? (float)value / 65535.0f : (float)((double)(value >> 8) / 16777215.0);
            raw[3] = 1;
        } else if (format == 1) {
            raw[0] = raw[1] = raw[2] = 0;
            raw[3] = (float)value / 255.0f;
        } else if (format <= 3) {
            raw[0] = raw[1] = raw[2] = (float)value / 255.0f;
            raw[3] = format == 3 ? raw[0] : 1;
        } else if (format == 4) {
            raw[0] = raw[1] = raw[2] = (float)(value & 255) / 255.0f;
            raw[3] = (float)(value >> 8) / 255.0f;
        } else {
            static const uint8_t render[14] = { [5] = 1, [6] = 0, [7] = 6, [8] = 5, [9] = 6, [10] = 5,
                                                [11] = 4, [12] = 3, [13] = 2 };
            bool swap = format == 9 || format == 10;
            cmu_3d_unpack(render[format], value, bgra);
            raw[0] = bgra[swap ? 0 : 2];
            raw[1] = bgra[1];
            raw[2] = bgra[swap ? 2 : 0];
            raw[3] = bgra[3];
        }
    }
    for (unsigned i = 0; i < 4; i++) {
        unsigned from = extra >> (8 + i * 4) & 7;
        rgba[i] = from < 4 ? raw[from] : from == 5 ? 1 : 0;
    }
    return true;
}

static inline const Cmu3dTexture *cmu_3d_texture(Cmu3d *g, unsigned unit, unsigned level)
{
    Cmu3dTexture *t = &g->textures[unit][level];
    uint32_t config = cmu_3d_reg(g, 0x2000 + unit * 4), extra = cmu_3d_reg(g, 0x21c0 + unit * 4);
    uint32_t size = cmu_3d_reg(g, 0x2040 + unit * 4), base = cmu_3d_reg(g, 0x2400 + level * 64 + unit * 4);
    unsigned format = config >> 13 & 31, align = extra >> 26 & 7, mode = config >> 20 & 3;
    unsigned round = align == 0 ? 4 : align == 1 ? 16 : 64, rows = align == 2 ? 64 : 4;
    if (t->known && t->serial == g->serial) {
        return t;
    }
    memset(t, 0, sizeof *t);
    t->known = true;
    t->serial = g->serial;
    /* A8, and 8888 with or without alpha, in both orders. The rest is slower. */
    t->fast = (format == 1 || (format >= 7 && format <= 10)) && !(extra & 63) && align <= 2 && (!mode || mode == 3) &&
              (config >> 3 & 3) != 3 && (config >> 5 & 3) != 3;
    for (unsigned i = 0; i < 2; i++) {
        int n = (int)((i ? size >> 16 : size & 0xffff) >> level);
        t->limit[i] = n ? n : 1;
        t->wrap[i] = config >> (3 + i * 2) & 3;
    }
    t->s = (Cmu3dSurface){ .base = { base, base }, .bytes = format == 1 ? 1 : 4, .tiled = !mode, .super = !mode && align == 2 };
    if (mode) {
        t->s.row = cmu_3d_reg(g, 0x2c00 + level * 64 + unit * 4);
    } else {
        t->s.row = ((unsigned)t->limit[0] + round - 1) / round * round * 4 * t->s.bytes;
        t->face = t->s.row / 4 * (((unsigned)t->limit[1] + rows - 1) / rows * rows);
    }
    for (unsigned i = 0; i < 4; i++) {
        unsigned from = extra >> (8 + i * 4) & 7;
        if (from > 3) {
            t->from[i] = from == 5 ? 4 : 5;
        } else if (format == 1) {
            t->from[i] = from == 3 ? 3 : 5;
        } else if (from == 3) {
            t->from[i] = format == 7 || format == 9 ? 3 : 4;
        } else {
            t->from[i] = (uint8_t)(format < 9 ? 2 - from : from);
        }
    }
    return t;
}
static inline int cmu_3d_wrap(unsigned wrap, int c, int n)
{
    if (c >= 0 && c < n) {
        return c;
    }
    if (wrap == 0) {
        return (c % n + n) % n;
    }
    if (wrap == 1) {
        c = (c % (2 * n) + 2 * n) % (2 * n);
        return c < n ? c : 2 * n - 1 - c;
    }
    return c < 0 ? 0 : n - 1;
}

/* Nearest filtering and bilinear filtering exactly at a texel centre
 * need just one lookup. Do not fetch any zero-weight neighbour. */
static inline bool cmu_3d_point_sample(Cmu3d *g, const Cmu3dTexture *t,
                                      unsigned face, int x, int y, float rgba[4])
{
    x = cmu_3d_wrap(t->wrap[0], x, t->limit[0]);
    y = cmu_3d_wrap(t->wrap[1], y, t->limit[1]);
    uint32_t address = cmu_3d_address(&t->s, (uint32_t)x, (uint32_t)y) + face * t->face;
    const uint8_t *p = cmu_3d_memory(g, address, t->s.bytes, false);
    if (!p) {
        return false;
    }
    float channel[6] = {0, 0, 0, g->byte[p[0]], 1, 0};
    if (t->s.bytes == 4) {
        for (unsigned i = 0; i < 4; i++) {
            channel[i] = g->byte[p[i]];
        }
    }
    for (unsigned i = 0; i < 4; i++) {
        rgba[i] = channel[t->from[i]];
    }
    return true;
}

/* The same sums as cmu_3d_texel would give, for a fast texture. */
static inline bool cmu_3d_blend(Cmu3d *g, const Cmu3dTexture *t, unsigned face, int x, int y,
                                const float weight[4], float rgba[4])
{
    float sum[6] = {0};
#ifdef __SSE2__
    __m128 channels = _mm_setzero_ps();
#endif
    int at[2][2];
    Cmu3dSurface s = t->s;
    s.base[0] += face * t->face;
    for (int i = 0; i < 2; i++) {
        at[0][i] = cmu_3d_wrap(t->wrap[0], x + i, t->limit[0]);
        at[1][i] = cmu_3d_wrap(t->wrap[1], y + i, t->limit[1]);
    }
    for (unsigned n = 0; n < 4; n++) {
        const uint8_t *p;
        if (weight[n] == 0) {           /* adds nothing */
            continue;
        }
        p = cmu_3d_memory(g, cmu_3d_address(&s, (uint32_t)at[0][n & 1], (uint32_t)at[1][n >> 1]), s.bytes, false);
        if (!p) {
            return false;
        }
        if (s.bytes == 1) {
            sum[3] += g->byte[p[0]] * weight[n];
        } else {
#ifdef __SSE2__
            __m128 texel = cmu_3d_bytes4(cmu_3d_get(p, 4));
            channels = _mm_add_ps(channels, _mm_mul_ps(texel, _mm_set1_ps(weight[n])));
#else
            for (unsigned k = 0; k < 4; k++) {
                sum[k] += g->byte[p[k]] * weight[n];
            }
#endif
        }
        sum[4] += weight[n];
    }
#ifdef __SSE2__
    if (s.bytes == 4) {
        _mm_storeu_ps(sum, channels);
    }
#endif
    for (unsigned k = 0; k < 4; k++) {
        rgba[k] = sum[t->from[k]];
    }
    return true;
}

static inline bool cmu_3d_level(Cmu3d *g, unsigned unit, unsigned face, unsigned level, bool linear,
                                float s, float t, float rgba[4])
{
    uint32_t size = cmu_3d_reg(g, 0x2040 + unit * 4);
    int width = (int)((size & 0xffff) >> level), height = (int)(size >> 16 >> level);
    float u = s * (float)(width ? width : 1), v = t * (float)(height ? height : 1);
    float fu, fv;
    const Cmu3dTexture *fast = cmu_3d_texture(g, unit, level);
    if (!(fabsf(u) < 1e6f) || !(fabsf(v) < 1e6f)) {     /* Includes NaN. */
        u = v = 0;
    }
    if (!linear) {
        if (fast->fast) {
            return cmu_3d_point_sample(g, fast, face, (int)floorf(u), (int)floorf(v), rgba);
        }
        return cmu_3d_texel(g, unit, face, level, (int)floorf(u), (int)floorf(v), rgba);
    }
    u -= 0.5f;
    v -= 0.5f;
    fu = u - floorf(u);
    fv = v - floorf(v);
    if (fast->fast) {
        if (fu == 0 && fv == 0) {
            return cmu_3d_point_sample(g, fast, face, (int)floorf(u), (int)floorf(v), rgba);
        }
        const float weight[4] = { (1 - fu) * (1 - fv), fu * (1 - fv), (1 - fu) * fv, fu * fv };
        return cmu_3d_blend(g, fast, face, (int)floorf(u), (int)floorf(v), weight, rgba);
    }
    memset(rgba, 0, 4 * sizeof *rgba);
    for (int j = 0; j < 2; j++) {
        for (int i = 0; i < 2; i++) {
            float one[4], weight = (i ? fu : 1 - fu) * (j ? fv : 1 - fv);
            if (!cmu_3d_texel(g, unit, face, level, (int)floorf(u) + i, (int)floorf(v) + j, one)) {
                return false;
            }
            for (unsigned k = 0; k < 4; k++) {
                rgba[k] += one[k] * weight;
            }
        }
    }
    return true;
}

/* Face and position on it, OpenGL ES 2.0 table 3.21. face < 0: choose it. */
static inline int cmu_3d_face(const float way[3], int face, float *s, float *t)
{
    static const int8_t axes[6][4] = { {2, -1, 1, -1}, {2, 1, 1, -1}, {0, 1, 2, 1}, {0, 1, 2, -1}, {0, 1, 1, -1}, {0, -1, 1, -1} };
    float major;
    if (face < 0) {
        float x = fabsf(way[0]), y = fabsf(way[1]), z = fabsf(way[2]);
        unsigned axis = x >= y && x >= z ? 0 : y >= z ? 1 : 2;
        face = (int)axis * 2 + (way[axis] < 0);
    }
    major = fabsf(way[face / 2]);
    *s = (way[axes[face][0]] * (float)axes[face][1] / major + 1) * 0.5f;
    *t = (way[axes[face][2]] * (float)axes[face][3] / major + 1) * 0.5f;
    return face;
}

/* step: texture coordinates one pixel right and one pixel up, or NULL. */
static inline bool cmu_3d_filter(Cmu3d *g, unsigned unit, unsigned face, uint32_t config, float s, float t, float lod,
                                 float step[2][2], float rgba[4])
{
    uint32_t range, size;
    unsigned min, mip, mag, level;
    float low, high;
    range = cmu_3d_reg(g, 0x20c0 + unit * 4);
    size = cmu_3d_reg(g, 0x2040 + unit * 4);
    if (((config & 7) != 2 && (config & 7) != 5) || !(size & 0xffff) || !(size >> 16) || config >> 22 & 3 ||
        cmu_3d_reg(g, 0x21c0 + unit * 4) & 0x63000000 || (unit < 8 && cmu_3d_reg(g, 0x1720 + unit * 4) & 1)) {
        return cmu_3d_stop(g, "texture configuration", config);
    }
    min = config >> 7 & 3;
    mip = config >> 9 & 3;
    mag = config >> 11 & 3;
    /* log2 of the limit, 5.5 bits. The original driver keeps the filters
     * linear (2), the open one uses filter 3: both are taken. */
    if (step && config >> 24 && (min > 1 || mag > 1)) {
        /* EXT_texture_filter_anisotropic, the example method: N reads along
         * the longer side at the detail of the shorter. Silicon may differ. */
        float x = sqrtf(step[0][0] * step[0][0] + step[0][1] * step[0][1]);
        float y = sqrtf(step[1][0] * step[1][0] + step[1][1] * step[1][1]);
        float longer = fmaxf(x, y), shorter = fmaxf(fminf(x, y), 1e-6f), sum[4] = {0};
        unsigned limit = 1u << (config >> 29 < 4 ? config >> 29 : 4), n, axis = y > x;
        float ratio = ceilf(longer / shorter);
        n = ratio < (float)limit ? ratio > 1 ? (unsigned)ratio : 1 : limit;
        lod += longer > 0 ? log2f(longer / (float)n) : -32;
        config = (config & ~0xff001980u) | 2 << 7 | 2 << 11;
        for (unsigned i = 0; i < n; i++) {
            float at = ((float)i + 0.5f) / (float)n - 0.5f;
            if (!cmu_3d_filter(g, unit, face, config, s + step[axis][0] * at / (float)(size & 0xffff),
                               t + step[axis][1] * at / (float)(size >> 16), lod, NULL, rgba)) {
                return false;
            }
            for (unsigned k = 0; k < 4; k++) {
                sum[k] += rgba[k] / (float)n;
            }
        }
        memcpy(rgba, sum, sizeof sum);
        return true;
    }
    if (step) {
        float x = step[0][0] * step[0][0] + step[0][1] * step[0][1];
        float y = step[1][0] * step[1][0] + step[1][1] * step[1][1];
        lod += fmaxf(x, y) > 0 ? 0.5f * log2f(fmaxf(x, y)) : -32;
    }
    if (min == 3 || mip == 3 || mag == 3 || !min || !mag) {
        return cmu_3d_stop(g, "texture filter", config);
    }
    low = (float)(range >> 11 & 0x3ff) / 32.0f;
    high = (float)(range >> 1 & 0x3ff) / 32.0f;
    if (range & 1) {
        int bias = (int)(range >> 21 & 0x3ff);
        lod += (float)(bias > 511 ? bias - 1024 : bias) / 32.0f;
    }
    lod = lod > low ? lod < high ? lod : high : low;    /* NaN becomes low. */
    if (lod > 13) {
        return cmu_3d_stop(g, "texture level", range);
    }
    if (lod <= 0) {
        return cmu_3d_level(g, unit, face, 0, mag == 2, s, t, rgba);
    }
    if (mip == 2) {
        float next[4], part = lod - floorf(lod);
        level = (unsigned)lod;
        if (!cmu_3d_level(g, unit, face, level, min == 2, s, t, rgba)) {
            return false;
        }
        if (part > 0) {
            if (!cmu_3d_level(g, unit, face, level + 1, min == 2, s, t, next)) {
                return false;
            }
            for (unsigned k = 0; k < 4; k++) {
                rgba[k] += (next[k] - rgba[k]) * part;
            }
        }
        return true;
    }
    level = mip == 1 ? (unsigned)(lod + 0.5f) : (unsigned)low;
    return cmu_3d_level(g, unit, face, level, min == 2, s, t, rgba);
}

static inline bool cmu_3d_sample(Cmu3d *g, unsigned unit, unsigned face, float s, float t, float lod,
                                 float step[2][2], float rgba[4])
{
    if (unit >= 12) {
        return cmu_3d_stop(g, "texture unit", unit);
    }
    return cmu_3d_filter(g, unit, face, cmu_3d_reg(g, 0x2000 + unit * 4), s, t, lod, step, rgba);
}

/* ---- Shader ISA ---- */
typedef struct Cmu3dLane {
    float t[CMU_3D_TEMPS][4];
    int a[4];
    unsigned pc, calls[4], depth;
    bool done, killed, front;
} Cmu3dLane;

typedef struct Cmu3dShader {
    unsigned first, start, end, temps;  /* Instruction and register numbers. */
    uint32_t uniforms;
    bool pixel;
} Cmu3dShader;

static inline bool cmu_3d_condition(unsigned condition, float a, float b, bool *known)
{
    switch (condition) {
    case 0: return true;
    case 1: return a > b;
    case 2: return a < b;
    case 3: return a >= b;
    case 4: return a <= b;
    case 5: return a == b;
    case 6: return a != b;
    case 11: return a != 0;
    case 12: return a >= 0;
    case 13: return a > 0;
    case 14: return a <= 0;
    case 15: return a < 0;
    default: *known = false; return false;
    }
}

static inline bool cmu_3d_source(Cmu3d *g, const Cmu3dShader *sh, const Cmu3dLane *lane,
                                 const uint32_t w[4], unsigned n, float out[4])
{
    unsigned reg, swizzle, mode, group;
    bool negate, absolute;
    const float *from;
    float uniform[4];
    if (n == 0) {
        reg = w[1] >> 12 & 511; swizzle = w[1] >> 22 & 255; negate = w[1] >> 30 & 1;
        absolute = w[1] >> 31; mode = w[2] & 7; group = w[2] >> 3 & 7;
    } else if (n == 1) {
        reg = w[2] >> 7 & 511; swizzle = w[2] >> 17 & 255; negate = w[2] >> 25 & 1;
        absolute = w[2] >> 26 & 1; mode = w[2] >> 27 & 7; group = w[3] & 7;
    } else {
        reg = w[3] >> 4 & 511; swizzle = w[3] >> 14 & 255; negate = w[3] >> 22 & 1;
        absolute = w[3] >> 23 & 1; mode = w[3] >> 25 & 7; group = w[3] >> 28 & 7;
    }
    if (mode > 4) {
        return cmu_3d_stop(g, "shader addressing mode", w[n + (n < 2)]);
    }
    if (mode) {
        reg += (unsigned)lane->a[mode - 1];
    }
    if (group == 0) {
        if (reg >= sh->temps) {
            return cmu_3d_stop(g, "shader temporary number", reg);
        }
        from = lane->t[reg];
    } else if (group == 2 || group == 3) {
        reg += group == 3 ? 128 : 0;
        if (reg >= (sh->pixel ? 64u : 168u)) {
            return cmu_3d_stop(g, "shader uniform number", reg);
        }
        memcpy(uniform, &g->state[(sh->uniforms + reg * 16) / 4], sizeof uniform);
        from = uniform;
    } else if (group == 1 && !reg && sh->pixel) {       /* gl_FrontFacing as 1 or 0 */
        uniform[0] = uniform[1] = uniform[2] = uniform[3] = lane->front;
        from = uniform;
    } else {
        return cmu_3d_stop(g, "shader register group", group);
    }
    for (unsigned i = 0; i < 4; i++) {
        float value = from[swizzle >> (i * 2) & 3];
        value = absolute ? fabsf(value) : value;
        out[i] = negate ? -value : value;
    }
    return true;
}

/* Lanes are a 2x2 pixel quad (or one vertex). The lanes with the lowest
 * program counter run together, so derivatives see their neighbours. */
static inline bool cmu_3d_run(Cmu3d *g, const Cmu3dShader *sh, Cmu3dLane *lane, unsigned lanes)
{
    static const float zero[4];
    for (unsigned steps = 0; ; steps++) {
        unsigned pc = CMU_3D_INSTRUCTIONS, active = 0, op, condition, dst, comps, use;
        uint32_t w[4];
        float s[4][3][4], r[4][4];
        for (unsigned n = 0; n < lanes; n++) {
            if (!lane[n].done && lane[n].pc >= sh->end) {
                lane[n].done = true;
            }
            if (!lane[n].done && lane[n].pc < pc) {
                pc = lane[n].pc;
            }
        }
        if (pc == CMU_3D_INSTRUCTIONS) {
            return true;
        }
        if (steps == CMU_3D_MAX_STEPS || sh->first + pc >= CMU_3D_INSTRUCTIONS) {
            return cmu_3d_stop(g, "shader does not end", pc);
        }
        memcpy(w, &g->state[(0xc000 + (sh->first + pc) * 16) / 4], sizeof w);
        op = (w[0] & 63) | (w[2] >> 16 & 1) << 6;
        condition = w[0] >> 6 & 31;
        dst = w[0] >> 16 & 127;
        comps = w[0] >> 23 & 15;
        use = (w[1] >> 11 & 1) | (w[2] >> 6 & 1) << 1 | (w[3] >> 3 & 1) << 2;
        if ((w[1] >> 21 & 1 || w[2] >> 30) || w[3] >> 31 || w[3] & 0x01002000) {
            if (op != 0x16 && op != 0x14 && op != 0x24) {
                return cmu_3d_stop(g, "shader integer or dual-16 instruction", w[0]);
            }
        }
        for (unsigned n = 0; n < lanes; n++) {
            if (lane[n].done || lane[n].pc != pc) {
                continue;
            }
            active |= 1u << n;
            for (unsigned i = 0; i < 3; i++) {
                memcpy(s[n][i], zero, sizeof zero);
                if (use >> i & 1 && !(i == 2 && (op == 0x16 || op == 0x14 || op == 0x24)) &&
                    !cmu_3d_source(g, sh, &lane[n], w, i, s[n][i])) {
                    return false;
                }
            }
        }
        for (unsigned n = 0; n < lanes; n++) {
            const float *a = s[n][0], *b = s[n][1], *c = s[n][2];
            float *o = r[n], value;
            bool known = true, scalar = false;
            if (!(active >> n & 1)) {
                continue;
            }
            lane[n].pc = pc + 1;
            value = 0;
            switch (op) {
            case 0x00: continue;
            case 0x01: for (unsigned i = 0; i < 4; i++) { o[i] = a[i] + c[i]; } break;
            case 0x02: for (unsigned i = 0; i < 4; i++) { o[i] = a[i] * b[i] + c[i]; } break;
            case 0x03: for (unsigned i = 0; i < 4; i++) { o[i] = a[i] * b[i]; } break;
            case 0x04: o[0] = 1; o[1] = a[1] * b[1]; o[2] = a[2]; o[3] = b[3]; break;
            case 0x05: value = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; scalar = true; break;
            case 0x06: value = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]; scalar = true; break;
            case 0x07: case 0x08: {
                unsigned axis = op == 0x07 ? 1 : 2, near = n & ~axis, far = n | axis;
                if (lanes != 4) {
                    return cmu_3d_stop(g, "derivative outside a pixel shader", w[0]);
                }
                for (unsigned i = 0; i < 4; i++) {
                    o[i] = active >> near & active >> far & 1 ? s[far][0][i] - s[near][0][i] : 0;
                }
                break;
            }
            case 0x09: memcpy(o, c, 4 * sizeof *o); break;
            case 0x0a: case 0x0b:
                for (unsigned i = 0; i < 4; i++) {
                    if (comps >> i & 1) {
                        lane[n].a[i] = fabsf(c[i]) < 65536 ? (int)floorf(c[i]) : 0;
                    }
                }
                continue;
            case 0x0c: value = 1 / c[0]; scalar = true; break;
            case 0x0d: value = 1 / sqrtf(c[0]); scalar = true; break;
            case 0x0f:
                /* a cond b ? b : c, as the original compiler uses it. */
                for (unsigned i = 0; i < 4; i++) {
                    o[i] = cmu_3d_condition(condition, a[i], b[i], &known) ? b[i] : c[i];
                }
                break;
            case 0x10:
                for (unsigned i = 0; i < 4; i++) {
                    o[i] = cmu_3d_condition(condition, a[i], b[i], &known) ? 1 : 0;
                }
                break;
            case 0x11: value = exp2f(c[0]); scalar = true; break;
            case 0x12: value = log2f(c[0]); scalar = true; break;
            case 0x13: for (unsigned i = 0; i < 4; i++) { o[i] = c[i] - floorf(c[i]); } break;
            case 0x14:
                if (lane[n].depth == 4) {
                    return cmu_3d_stop(g, "shader call depth", w[0]);
                }
                lane[n].calls[lane[n].depth++] = pc + 1;
                lane[n].pc = w[3] >> 7 & 0x7fff;
                continue;
            case 0x15:
                if (!lane[n].depth) {
                    return cmu_3d_stop(g, "shader return without call", w[0]);
                }
                lane[n].pc = lane[n].calls[--lane[n].depth];
                continue;
            case 0x16:
                if (cmu_3d_condition(condition, a[0], b[0], &known)) {
                    lane[n].pc = w[3] >> 7 & 0x7fff;
                }
                if (!known) {
                    return cmu_3d_stop(g, "shader condition", w[0]);
                }
                continue;
            case 0x17: {
                bool kill = false;
                for (unsigned i = 0; i < 4; i++) {
                    kill |= cmu_3d_condition(condition, a[i], b[i], &known);
                }
                if (!known || !sh->pixel) {
                    return cmu_3d_stop(g, "shader kill form", w[0]);
                }
                /* A killed pixel keeps running as a helper for its quad. */
                lane[n].killed |= kill;
                continue;
            }
            case 0x18: case 0x19: case 0x1b: {
                unsigned unit = w[0] >> 27, swizzle = w[1] >> 3 & 255;
                float color[4], step[2][2] = {{0}}, lod = 0, at[2] = { a[0], a[1] };
                bool cube = unit < 12 && (cmu_3d_reg(g, 0x2000 + unit * 4) & 7) == 5;
                int face = cube ? cmu_3d_face(a, -1, &at[0], &at[1]) : 0;
                if (w[1] & 7) {
                    return cmu_3d_stop(g, "shader indexed sampler", w[1]);
                }
                if (op == 0x1b) {
                    lod = a[3];
                } else if (lanes == 4 && unit < 12) {
                    uint32_t size = cmu_3d_reg(g, 0x2040 + unit * 4);
                    for (unsigned axis = 1; axis < 3; axis++) {
                        unsigned near = n & ~axis, far = n | axis;
                        float one[2], two[2];
                        if (!(active >> near & active >> far & 1)) {
                            continue;
                        }
                        memcpy(one, s[near][0], sizeof one);
                        memcpy(two, s[far][0], sizeof two);
                        if (cube) {
                            cmu_3d_face(s[near][0], face, &one[0], &one[1]);
                            cmu_3d_face(s[far][0], face, &two[0], &two[1]);
                        }
                        step[axis - 1][0] = (two[0] - one[0]) * (float)(size & 0xffff);
                        step[axis - 1][1] = (two[1] - one[1]) * (float)(size >> 16);
                    }
                }
                if (op == 0x19) {
                    lod += a[3];
                }
                if (!cmu_3d_sample(g, unit, (unsigned)face, at[0], at[1], lod,
                                   op != 0x1b && lanes == 4 ? step : NULL, color)) {
                    return false;
                }
                for (unsigned i = 0; i < 4; i++) {
                    o[i] = color[swizzle >> (i * 2) & 3];
                }
                break;
            }
            case 0x21: value = sqrtf(c[0]); scalar = true; break;
            case 0x22: value = sinf(c[0] * 1.57079632679489662f); scalar = true; break;
            case 0x23: value = cosf(c[0] * 1.57079632679489662f); scalar = true; break;
            case 0x25: for (unsigned i = 0; i < 4; i++) { o[i] = floorf(c[i]); } break;
            case 0x26: for (unsigned i = 0; i < 4; i++) { o[i] = ceilf(c[i]); } break;
            case 0x27: for (unsigned i = 0; i < 4; i++) { o[i] = c[i] > 0 ? 1 : c[i] < 0 ? -1 : 0; } break;
            default:
                return cmu_3d_stop(g, "shader instruction", op);
            }
            if (!known) {
                return cmu_3d_stop(g, "shader condition", w[0]);
            }
            for (unsigned i = 0; scalar && i < 4; i++) {
                o[i] = value;
            }
            for (unsigned i = 0; i < 4 && w[0] >> 11 & 1; i++) {
                o[i] = cmu_3d_clamp(o[i]);
            }
            if (w[0] >> 12 & 1) {
                unsigned mode = w[0] >> 13 & 7, reg = dst;
                if (mode > 4) {
                    return cmu_3d_stop(g, "shader addressing mode", w[0]);
                }
                reg += mode ? (unsigned)lane[n].a[mode - 1] : 0;
                if (reg >= sh->temps) {
                    return cmu_3d_stop(g, "shader temporary number", reg);
                }
                for (unsigned i = 0; i < 4; i++) {
                    if (comps >> i & 1) {
                        lane[n].t[reg][i] = o[i];
                    }
                }
            }
        }
    }
}

/* ---- Vertices ---- */
static inline unsigned cmu_3d_byte(const Cmu3d *g, uint32_t reg, unsigned n)
{
    return cmu_3d_reg(g, reg + n / 4 * 4) >> (n % 4 * 8) & 255;
}

static inline bool cmu_3d_vertex(Cmu3d *g, uint32_t index, Cmu3dVertex *out)
{
    static const uint8_t bytes[16] = { 1, 1, 2, 2, 4, 4, 0, 0, 4, 2, 0, 4 };
    Cmu3dShader sh = { .first = cmu_3d_reg(g, 0x85c) & 0xffff, .start = cmu_3d_reg(g, 0x838),
                       .end = cmu_3d_reg(g, 0x800), .temps = cmu_3d_reg(g, 0x80c) & 63, .uniforms = 0x5000 };
    unsigned inputs = cmu_3d_reg(g, 0x808) & 31, outputs = cmu_3d_reg(g, 0x804) & 255;
    Cmu3dLane lane;
    if (inputs > 16 || !outputs || outputs > 13) {
        return cmu_3d_stop(g, "vertex shader inputs or outputs", inputs << 8 | outputs);
    }
    memset(&lane, 0, sizeof lane);
    lane.pc = sh.start;
    for (unsigned n = 0; n < inputs; n++) {
        uint32_t config = cmu_3d_reg(g, 0x600 + n * 4), control, address;
        unsigned type = config & 15, stream = config >> 8 & 15, count = config >> 12 & 3;
        unsigned reg = cmu_3d_byte(g, 0x820, n), normal = config >> 14 & 3;
        float *to;
        count = count ? count : 4;
        if (type == 12 || type == 13) {         /* 10-10-10-2, X in the top bits */
            uint32_t raw;
            control = cmu_3d_reg(g, 0x6a0 + stream * 4);
            if (config & 0x30 || stream > 7 || reg >= CMU_3D_TEMPS || normal == 3 || control & ~0xffu) {
                return cmu_3d_stop(g, "vertex element", config);
            }
            if (!cmu_3d_read(g, cmu_3d_reg(g, 0x680 + stream * 4) + index * control + (config >> 16 & 255), 4, &raw)) {
                return false;
            }
            for (unsigned i = 0; i < 4; i++) {
                unsigned size = i < 3 ? 10 : 2, shift = i < 3 ? 22 - i * 10 : 0;
                int number = (int)(raw >> shift & ((1u << size) - 1)), top = (1 << size) - 1;
                if (type == 12) {
                    number -= number >> (size - 1) << size;
                    top = (1 << (size - 1)) - 1;
                }
                lane.t[reg][i] = i < count ? normal ? fmaxf((float)number / (float)top, -1) : (float)number : i == 3;
            }
            continue;
        }
        if (!bytes[type] || config & 0x30 || stream > 7 || reg >= CMU_3D_TEMPS || normal == 3) {
            return cmu_3d_stop(g, "vertex element", config);
        }
        control = cmu_3d_reg(g, 0x6a0 + stream * 4);
        if (control & ~0xffu) {
            return cmu_3d_stop(g, "vertex stream control", control);
        }
        address = cmu_3d_reg(g, 0x680 + stream * 4) + index * control + (config >> 16 & 255);
        to = lane.t[reg];
        to[0] = to[1] = to[2] = 0;
        to[3] = 1;
        for (unsigned i = 0; i < count; i++) {
            uint32_t raw;
            float value;
            int32_t number;
            if (!cmu_3d_read(g, address + i * bytes[type], bytes[type], &raw)) {
                return false;
            }
            number = (int32_t)raw;
            if (type == 8) {
                memcpy(&value, &raw, sizeof value);
            } else if (type == 9) {
                unsigned power = raw >> 10 & 31;
                value = power == 31 ? raw & 1023 ? NAN : INFINITY
                      : ldexpf((float)(power ? 1024 + (raw & 1023) : raw & 1023), (int)(power ? power : 1) - 25);
                value = raw >> 15 ? -value : value;
            } else if (type == 11) {
                value = (float)number / 65536.0f;
            } else if (type & 1) {
                value = (float)raw;
                value = normal ? value / (type == 1 ? 255.0f : type == 3 ? 65535.0f : 4294967295.0f) : value;
            } else {
                number = type == 0 ? (int8_t)raw : type == 2 ? (int16_t)raw : number;
                value = (float)number;
                if (normal) {
                    value /= type == 0 ? 127.0f : type == 2 ? 32767.0f : 2147483647.0f;
                    value = value < -1 ? -1 : value;
                }
            }
            to[i] = value;
        }
    }
    if (!cmu_3d_run(g, &sh, &lane, 1)) {
        return false;
    }
    memset(out, 0, sizeof *out);
    for (unsigned n = 0; n < outputs; n++) {
        unsigned reg = cmu_3d_byte(g, 0x810, n);
        if (reg >= CMU_3D_TEMPS) {
            return cmu_3d_stop(g, "vertex output register", reg);
        }
        memcpy(n ? out->v[n - 1] : out->p, lane.t[reg], sizeof out->p);
    }
    return true;
}

/* ---- Pixel engine ---- */
static inline bool cmu_3d_compare(unsigned function, uint32_t a, uint32_t b)
{
    /* NEVER LESS EQUAL LEQUAL GREATER NOTEQUAL GEQUAL ALWAYS */
    return function >> (a < b ? 0 : a == b ? 1 : 2) & 1;
}
static inline uint32_t cmu_3d_stencil(unsigned operation, uint32_t old, uint32_t reference)
{
    switch (operation) {
    case 0: return old;
    case 1: return 0;
    case 2: return reference;
    case 3: return old < 255 ? old + 1 : 255;
    case 4: return old ? old - 1 : 0;
    case 5: return ~old & 255;
    case 6: return (old + 1) & 255;
    default: return (old - 1) & 255;
    }
}
static inline float cmu_3d_factor(unsigned function, unsigned i, const float s[4],
                                  const float d[4], const float k[4])
{
    switch (function) {
    case 0: return 0;
    case 1: return 1;
    case 2: return s[i];
    case 3: return 1 - s[i];
    case 4: return s[3];
    case 5: return 1 - s[3];
    case 6: return d[3];
    case 7: return 1 - d[3];
    case 8: return d[i];
    case 9: return 1 - d[i];
    case 10: return i == 3 ? 1 : fminf(s[3], 1 - d[3]);
    case 11: return k[3];
    case 12: return 1 - k[3];
    case 13: return k[i];
    default: return 1 - k[i];
    }
}

typedef struct Cmu3dTarget {
    Cmu3dSurface color, depth;
    unsigned format, mask;
    int x0, y0, x1, y1;
    unsigned varyings;
    Cmu3dShader shader;
    bool modulate;                 /* TEX t1, t1.xy followed by MUL t1, t1, t2 */
    unsigned samples, wide, high;   /* memory pixels of each pixel */
    uint8_t place[4], centre[16];   /* 1/16 pixel, x low: samples; shading point by coverage */
    int size;                       /* vertex output with the point size, or -1 */
    int8_t sprite[2][2];            /* varying and component of the point coordinate, or -1 */
} Cmu3dTarget;

/* Decode the compositor's common pair once per draw. With both LOD limits
 * at zero and no anisotropy, a 2D sample is independent of its neighbours.
 * Match all operand bits, including modifiers, address modes and swizzles. */
static inline bool cmu_3d_modulates(const Cmu3d *g, const Cmu3dTarget *t)
{
    const Cmu3dShader *sh = &t->shader;
    const uint32_t write_t1 = (15u << 23) | (1u << 16) | (1u << 12);
    const uint32_t read_t1 = (1u << 12) | (1u << 11);
    const uint32_t xyzw = 0xe4, xyyy = 0x54;
    const uint32_t *code;
    if (t->varyings != 2 || sh->start >= CMU_3D_INSTRUCTIONS ||
        sh->end != sh->start + 2 || sh->first + sh->end > CMU_3D_INSTRUCTIONS ||
        (cmu_3d_reg(g, 0x1010) & 1) || (cmu_3d_reg(g, 0x1004) & 63) != 1 ||
        (cmu_3d_reg(g, 0x2000) & 0xff000007) != 2 || cmu_3d_reg(g, 0x20c0)) {
        return false;
    }
    code = &g->state[(0xc000 + (sh->first + sh->start) * 16) / 4];
    return code[0] == (write_t1 | 0x18) && code[1] == (xyyy << 22 | read_t1 | xyzw << 3) &&
           !code[2] && !code[3] && code[4] == (write_t1 | 0x03) &&
           code[5] == (xyzw << 22 | read_t1) && code[6] == (xyzw << 17 | 2u << 7 | 1u << 6) && !code[7];
}

static inline bool cmu_3d_modulate(Cmu3d *g, Cmu3dLane lane[4])
{
    for (unsigned n = 0; n < 4; n++) {
        float *uv = lane[n].t[1], texel[4];
        if (!cmu_3d_sample(g, 0, 0, uv[0], uv[1], 0, NULL, texel)) {
            return false;
        }
        for (unsigned i = 0; i < 4; i++) {
            uv[i] = texel[i] * lane[n].t[2][i];
        }
    }
    return true;
}

static inline bool cmu_3d_output(Cmu3d *g, const Cmu3dTarget *t, uint32_t x, uint32_t y,
                                 float z, const float rgba[4], bool front)
{
    uint32_t config = cmu_3d_reg(g, 0x1400), stencil = cmu_3d_reg(g, 0x141c);
    uint32_t alpha = cmu_3d_reg(g, 0x1420), blend = cmu_3d_reg(g, 0x1428), old;
    float s[4] = { cmu_3d_clamp(rgba[2]), cmu_3d_clamp(rgba[1]), cmu_3d_clamp(rgba[0]), cmu_3d_clamp(rgba[3]) };
    uint8_t *p;
    if (alpha & 1 && !cmu_3d_compare(alpha >> 4 & 7, (uint32_t)(s[3] * 255 + 0.5f), alpha >> 8 & 255)) {
        return true;
    }
    if (config & 3) {
        bool deep = config >> 4 & 1, pass;
        uint32_t top = deep ? 0xffffff : 0xffff, depth, fresh, now;
        p = cmu_3d_pixel(g, &t->depth, x, y, false, true);
        if (!p) {
            return false;
        }
        now = cmu_3d_get(p, t->depth.bytes);
        fresh = (uint32_t)((double)cmu_3d_clamp(z) * top + 0.5);
        depth = deep ? now >> 8 : now;
        pass = cmu_3d_compare(config >> 8 & 7, fresh, depth);
        old = now;
        if (deep && stencil & 3) {
            uint32_t operation = cmu_3d_reg(g, 0x1418), have = now & 255;
            uint32_t reference = stencil >> 8 & 255, mask = stencil >> 16 & 255, write = stencil >> 24;
            bool match;
            if ((stencil & 3) == 2 && !front) {
                operation >>= 16;
                reference = cmu_3d_reg(g, 0x14a0) & 255;
                mask = cmu_3d_reg(g, 0x14b8) & 255;
                write = cmu_3d_reg(g, 0x14b8) >> 8 & 255;
            }
            match = cmu_3d_compare(operation & 7, reference & mask, have & mask);
            uint32_t next = cmu_3d_stencil(!match ? operation >> 8 & 7 : pass ? operation >> 4 & 7 : operation >> 12 & 7,
                                           have, reference);
            now = (now & ~write) | (next & write);
            pass = pass && match;
        }
        if (pass && config >> 12 & 1) {
            now = deep ? fresh << 8 | (now & 255) : fresh;
        }
        if (now != old) {
            p = cmu_3d_pixel(g, &t->depth, x, y, true, true);
            if (!p) {
                return false;
            }
            cmu_3d_put(p, t->depth.bytes, now);
        }
        if (!pass) {
            return true;
        }
    }
    p = cmu_3d_pixel(g, &t->color, x, y, true, false);
    if (!p) {
        return false;
    }
    /* Full BGRA8 source-over with premultiplied colour. Each byte is
     * independent. Keep the same float division table and rounding. */
    if (blend == 0x05110511 && t->format == 6 && t->mask == 15) {
        if (s[3] == 0 && s[0] == 0 && s[1] == 0 && s[2] == 0) {
            g->pixels++;
            return true;
        }
        float remain = 1 - s[3];
#ifdef __SSE2__
        if (remain == 0) {
            cmu_3d_put(p, 4, cmu_3d_pack4(_mm_loadu_ps(s)));
            g->pixels++;
            return true;
        }
        __m128 dst = cmu_3d_bytes4(cmu_3d_get(p, 4));
        __m128 value = _mm_add_ps(_mm_loadu_ps(s), _mm_mul_ps(dst, _mm_set1_ps(remain)));
        cmu_3d_put(p, 4, cmu_3d_pack4(value));
#else
        for (unsigned i = 0; i < 4; i++) {
            float value = s[i] + g->byte[p[i]] * remain;
            p[i] = (uint8_t)(cmu_3d_clamp(value) * 255 + 0.5f);
        }
#endif
        g->pixels++;
        return true;
    }
    old = cmu_3d_get(p, t->color.bytes);
    if (blend & 1) {
        uint32_t packed = cmu_3d_reg(g, 0x1424);
        float d[4], k[4], result[4];
        cmu_3d_unpack(t->format, old, d);
        for (unsigned i = 0; i < 4; i++) {
            k[i] = (float)(packed >> (i * 8) & 255) / 255.0f;
        }
        for (unsigned i = 0; i < 4; i++) {
            unsigned shift = i == 3 && blend >> 16 & 1 ? 16 : 0;
            float a = s[i] * cmu_3d_factor(blend >> (shift + 4) & 15, i, s, d, k);
            float b = d[i] * cmu_3d_factor(blend >> (shift + 8) & 15, i, s, d, k);
            switch (blend >> (shift + 12) & 7) {
            case 0: result[i] = a + b; break;
            case 1: result[i] = a - b; break;
            case 2: result[i] = b - a; break;
            case 3: result[i] = fminf(s[i], d[i]); break;
            case 4: result[i] = fmaxf(s[i], d[i]); break;
            default: return cmu_3d_stop(g, "blend equation", blend);
            }
        }
        memcpy(s, result, sizeof s);
    }
    cmu_3d_put(p, t->color.bytes, cmu_3d_pack(t->format, s, old, t->mask));
    g->pixels++;
    return true;
}

/* ---- Triangles ---- */
typedef struct Cmu3dCorner {
    int64_t x, y;               /* 1/256 pixel; the real snapping is unknown. */
    double z, w;                /* Depth and 1/w. */
    const Cmu3dVertex *vertex;
} Cmu3dCorner;

static inline int64_t cmu_3d_edge(const Cmu3dCorner *a, const Cmu3dCorner *b, int64_t x, int64_t y)
{
    return (b->x - a->x) * (y - a->y) - (b->y - a->y) * (x - a->x);
}

/* Clip coordinates to the window. */
static inline bool cmu_3d_project(Cmu3d *g, const Cmu3dVertex *vertex, Cmu3dCorner *c)
{
    double w = 1.0 / vertex->p[3];
    double x = (vertex->p[0] * w * cmu_3d_real(g, 0xa00) + cmu_3d_real(g, 0xa0c)) * 256;
    double y = (vertex->p[1] * w * cmu_3d_real(g, 0xa04) + cmu_3d_real(g, 0xa10)) * 256;
    if (!(fabs(x) < 1e9) || !(fabs(y) < 1e9)) {
        return cmu_3d_stop(g, "vertex outside the raster range", 0);
    }
    *c = (Cmu3dCorner){ llrint(x), llrint(y), 0, w, vertex };
    /* GC1000 and later take OpenGL -w..w depth without shader help. */
    c->z = (vertex->p[2] * w * 0.5 + 0.5) * cmu_3d_real(g, 0xa08) + cmu_3d_real(g, 0xa14);
    return true;
}

/* One triangle, ready to draw. */
typedef struct Cmu3dRaster {
    const Cmu3dTarget *t;
    Cmu3dCorner c[3];
    int64_t area, low[2], high[2], bias[3];
    double shift;
    bool front;
    unsigned columns;           /* blocks side by side */
} Cmu3dRaster;

/* The compositor's TEX + MUL shader needs two texture coordinates and
 * four colour components. With one sample, coverage and interpolation
 * use the same edge values at the pixel centre. Bias only the coverage
 * test. Keep the order of the double sums and the float conversions. */
static inline bool cmu_3d_composite(Cmu3d *g, const Cmu3dRaster *r,
                                    int64_t x0, int64_t y0, int64_t x1, int64_t y1)
{
    const Cmu3dCorner *c = r->c;
    int64_t row[3], dx[3], dy[3];
    double attr[3][6];
    bool white = true;
    for (unsigned i = 0; i < 3; i++) {
        const Cmu3dCorner *a = &c[(i + 1) % 3], *b = &c[(i + 2) % 3];
        row[i] = cmu_3d_edge(a, b, x0 * 256 + 128, y0 * 256 + 128);
        dx[i] = (a->y - b->y) * 256;
        dy[i] = (b->x - a->x) * 256;
        for (unsigned k = 0; k < 6; k++) {
            attr[i][k] = k < 2 ? c[i].vertex->v[0][k] : c[i].vertex->v[1][k - 2];
            if (k >= 2 && attr[i][k] != 1) white = false;
        }
    }
    for (int64_t y = y0; y < y1; y += 2) {
        int64_t edge[3];
        for (unsigned i = 0; i < 3; i++) {
            edge[i] = row[i];
            row[i] += 2 * dy[i];
        }
        for (int64_t x = x0; x < x1; x += 2) {
            int64_t e[3][4];
            float depth[4], rgba[4][4];
            unsigned mask = 15;
            for (unsigned i = 0; i < 3; i++) {
                e[i][0] = edge[i];
                e[i][1] = edge[i] + dx[i];
                e[i][2] = edge[i] + dy[i];
                e[i][3] = e[i][2] + dx[i];
                edge[i] += 2 * dx[i];
                for (unsigned n = 0; n < 4; n++) {
                    if (e[i][n] + r->bias[i] < 0) {
                        mask &= ~(1u << n);
                    }
                }
            }
            if (x < r->low[0]) mask &= 10;
            if (y < r->low[1]) mask &= 12;
            if (x + 1 >= r->high[0]) mask &= 5;
            if (y + 1 >= r->high[1]) mask &= 3;
            if (!mask) {
                continue;
            }
            /* Sample all four lanes before any writes, including helper
             * lanes on the edges, just like the shader interpreter. */
            for (unsigned n = 0; n < 4; n++) {
                double sum[6] = {0}, w = 0, z = r->shift;
                float texel[4];
                for (unsigned i = 0; i < 3; i++) {
                    double part = (double)e[i][n] / (double)r->area;
                    double share = part * c[i].w;
                    w += share;
                    z += part * c[i].z;
                    for (unsigned k = 0; k < (white ? 2u : 6u); k++) {
                        sum[k] += share * attr[i][k];
                    }
                }
                depth[n] = (float)z;
                if (!cmu_3d_sample(g, 0, 0, (float)(sum[0] / w), (float)(sum[1] / w), 0, NULL, texel)) {
                    return false;
                }
                /* All four white components would sum to w exactly. */
                float one = white && (!isfinite(w) || w == 0) ? NAN : 1;
                for (unsigned k = 0; k < 4; k++)
                    rgba[n][k] = texel[k] * (white ? one : (float)(sum[k + 2] / w));
            }
            for (unsigned n = 0; n < 4; n++) {
                if ((mask & (1u << n)) &&
                    !cmu_3d_output(g, r->t, (uint32_t)x + (n & 1), (uint32_t)y + (n >> 1),
                                   depth[n], rgba[n], r->front)) {
                    return false;
                }
            }
        }
    }
    return true;
}

/* The quads from X0, Y0 (even) up to X1, Y1. */
static inline bool cmu_3d_quads(Cmu3d *g, const Cmu3dRaster *r, int64_t x0, int64_t y0, int64_t x1, int64_t y1)
{
    const Cmu3dTarget *t = r->t;
    if (t->modulate && t->samples == 1) {
        return cmu_3d_composite(g, r, x0, y0, x1, y1);
    }
    const Cmu3dCorner *c = r->c;
    const int64_t area = r->area, *low = r->low, *high = r->high;
    const double shift = r->shift;
    const bool front = r->front;
    /* cmu_3d_edge with its bias, as a sum: start + right * x + down * y. */
    int64_t start[3], right[3], down[3];
    for (unsigned i = 0; i < 3; i++) {
        const Cmu3dCorner *a = &c[(i + 1) % 3], *b = &c[(i + 2) % 3];
        right[i] = a->y - b->y;
        down[i] = b->x - a->x;
        start[i] = -right[i] * a->x - down[i] * a->y + r->bias[i];
    }
    /* Only the active registers are cleared below. Reuse the scratch space
     * so hardened builds need not initialise 64 registers per lane per quad. */
    Cmu3dLane lane[4];
    for (int64_t y = y0; y < y1; y += 2) {
        for (int64_t x = x0; x < x1; x += 2) {
            float depth[4][4];
            unsigned covered = 0, hits[4] = {0};        /* pixels; samples of each */
            for (unsigned n = 0; n < 4; n++) {
                int64_t px = x + (n & 1), py = y + (n >> 1);
                bool window = px >= low[0] && px < high[0] && py >= low[1] && py < high[1];
                for (unsigned k = 0; k < t->samples && window; k++) {
                    int64_t sx = px * 256 + (t->place[k] & 15) * 16, sy = py * 256 + (t->place[k] >> 4) * 16;
                    bool inside = true;
                    for (unsigned i = 0; i < 3; i++) {
                        inside &= start[i] + right[i] * sx + down[i] * sy >= 0;
                    }
                    hits[n] |= (unsigned)inside << k;
                }
                covered |= (unsigned)!!hits[n] << n;
            }
            if (!covered) {
                continue;
            }
            for (unsigned n = 0; n < 4; n++) {
                int64_t px = x + (n & 1), py = y + (n >> 1), at[2];
                unsigned place = t->samples > 1 && hits[n] ? t->centre[hits[n]] : 0x88;
                double part[3], share[3], w = 0, z = shift;
                for (unsigned k = 0; t->samples > 1 && k < t->samples; k++) {
                    int64_t sx = px * 256 + (t->place[k] & 15) * 16, sy = py * 256 + (t->place[k] >> 4) * 16;
                    double deep = shift;
                    for (unsigned i = 0; i < 3 && hits[n] >> k & 1; i++) {
                        deep += (double)cmu_3d_edge(&c[(i + 1) % 3], &c[(i + 2) % 3], sx, sy) / (double)area * c[i].z;
                    }
                    depth[n][k] = (float)deep;
                }
                at[0] = px * 256 + (place & 15) * 16;
                at[1] = py * 256 + (place >> 4) * 16;
                lane[n].killed = false;
                for (unsigned i = 0; i < 3; i++) {
                    part[i] = (double)cmu_3d_edge(&c[(i + 1) % 3], &c[(i + 2) % 3], at[0], at[1]) / (double)area;
                    share[i] = part[i] * c[i].w;
                    w += share[i];
                    z += part[i] * c[i].z;
                }
                /* Modulation only reads t1 and t2, both fully written below. */
                if (!t->modulate) {
                    lane[n].pc = t->shader.start;
                    lane[n].depth = 0;
                    lane[n].done = false;
                    lane[n].front = front;
                    memset(lane[n].a, 0, sizeof lane[n].a);
                    memset(lane[n].t, 0, t->shader.temps * sizeof lane[n].t[0]);
                    lane[n].t[0][0] = (float)((double)at[0] / 256);
                    lane[n].t[0][1] = (float)((double)at[1] / 256);
                    lane[n].t[0][2] = (float)z;
                    lane[n].t[0][3] = (float)w;
                }
                if (t->samples == 1) {     /* Both use the pixel centre. */
                    depth[n][0] = (float)z;
                }
                for (unsigned v = 0; v < t->varyings; v++) {
                    for (unsigned k = 0; k < 4; k++) {
                        double sum = 0;
                        for (unsigned i = 0; i < 3; i++) {
                            sum += share[i] * c[i].vertex->v[v][k];
                        }
                        lane[n].t[v + 1][k] = (float)(sum / w);
                    }
                }
            }
            /* Bypass: the first varying is the colour. */
            if (t->modulate) {
                if (!cmu_3d_modulate(g, lane)) {
                    return false;
                }
            } else if (!(cmu_3d_reg(g, 0x1010) & 1) && !cmu_3d_run(g, &t->shader, lane, 4)) {
                return false;
            }
            for (unsigned n = 0; n < 4; n++) {
                for (unsigned k = 0; k < t->samples && !lane[n].killed; k++) {
                    if (hits[n] >> k & 1 &&
                        !cmu_3d_output(g, t, ((uint32_t)x + (n & 1)) * t->wide + (k & (t->wide - 1)),
                                       ((uint32_t)y + (n >> 1)) * t->high + k / t->wide, depth[n][k],
                                       lane[n].t[cmu_3d_reg(g, 0x1004) & 63], front)) {
                        return false;
                    }
                }
            }
        }
    }
    return true;
}

static inline bool cmu_3d_block(Cmu3d *g, const void *what, unsigned block)
{
    const Cmu3dRaster *r = what;
    int64_t x0 = (r->low[0] / CMU_3D_BLOCK_X + block % r->columns) * CMU_3D_BLOCK_X, x1 = x0 + CMU_3D_BLOCK_X;
    int64_t y0 = (r->low[1] / CMU_3D_BLOCK_Y + block / r->columns) * CMU_3D_BLOCK_Y, y1 = y0 + CMU_3D_BLOCK_Y;
    for (unsigned i = 0; i < 3; i++) {      /* Wholly outside one edge? */
        const Cmu3dCorner *a = &r->c[(i + 1) % 3], *b = &r->c[(i + 2) % 3];
        int64_t x = b->y > a->y ? x0 : x1, y = b->x > a->x ? y1 : y0;
        if (cmu_3d_edge(a, b, x * 256, y * 256) + r->bias[i] < 0) {
            return true;
        }
    }
    x0 = x0 > (r->low[0] & ~1) ? x0 : r->low[0] & ~1;
    y0 = y0 > (r->low[1] & ~1) ? y0 : r->low[1] & ~1;
    return cmu_3d_quads(g, r, x0, y0, x1 < r->high[0] ? x1 : r->high[0], y1 < r->high[1] ? y1 : r->high[1]);
}

/* polygon: culling and depth offset apply; points and lines have neither. */
static inline bool cmu_3d_fill(Cmu3d *g, const Cmu3dTarget *t, const Cmu3dCorner in[3], bool polygon)
{
    Cmu3dRaster r = { .t = t, .c = { in[0], in[1], in[2] } };
    Cmu3dCorner *c = r.c;
    int64_t area, *low = r.low, *high = r.high;
    uint32_t config = cmu_3d_reg(g, 0xa34);
    bool front;
    area = cmu_3d_edge(&c[0], &c[1], c[2].x, c[2].y);
    if (!area || (polygon && (config >> 8 & 3) == (area > 0 ? 1u : 2u))) {
        /* 1 = "CW", 2 = "CCW" as seen with y pointing down: the original
         * driver writes 2 to drop GL back faces without a y flip. */
        return true;
    }
    front = area > 0;           /* The driver puts GL front state in the low fields. */
    if (!front) {
        Cmu3dCorner swap = c[1];
        c[1] = c[2];
        c[2] = swap;
        area = -area;
    }
    front = front || !polygon;
    low[0] = low[1] = INT64_MAX;
    high[0] = high[1] = INT64_MIN;
    for (unsigned i = 0; i < 3; i++) {
        const Cmu3dCorner *a = &c[(i + 1) % 3], *b = &c[(i + 2) % 3];
        bool owns = b->y < a->y || (b->y == a->y && b->x > a->x);
        r.bias[i] = owns ? 0 : -1;
        low[0] = c[i].x < low[0] ? c[i].x : low[0];
        low[1] = c[i].y < low[1] ? c[i].y : low[1];
        high[0] = c[i].x > high[0] ? c[i].x : high[0];
        high[1] = c[i].y > high[1] ? c[i].y : high[1];
    }
    low[0] = (low[0] >> 8) > t->x0 ? low[0] >> 8 : t->x0;
    low[1] = (low[1] >> 8) > t->y0 ? low[1] >> 8 : t->y0;
    high[0] = (high[0] >> 8) + 1 < t->x1 ? (high[0] >> 8) + 1 : t->x1;
    high[1] = (high[1] >> 8) + 1 < t->y1 ? (high[1] >> 8) + 1 : t->y1;
    if (polygon) {
        double dx1 = (double)(c[1].x - c[0].x) / 256, dy1 = (double)(c[1].y - c[0].y) / 256;
        double dx2 = (double)(c[2].x - c[0].x) / 256, dy2 = (double)(c[2].y - c[0].y) / 256;
        double dz1 = c[1].z - c[0].z, dz2 = c[2].z - c[0].z, d = dx1 * dy2 - dx2 * dy1;
        double sx = fabs((dz1 * dy2 - dz2 * dy1) / d), sy = fabs((dx1 * dz2 - dx2 * dz1) / d);
        r.shift = cmu_3d_real(g, 0xc10) * (sx > sy ? sx : sy) + cmu_3d_real(g, 0xc14);
    }
    r.area = area;
    r.front = front;
    if (g->pool && low[0] < high[0] && low[1] < high[1] &&
        (high[0] - low[0]) * (high[1] - low[1]) >= CMU_3D_PARALLEL &&
        cmu_3d_apart(g, &t->color, false) && cmu_3d_apart(g, &t->depth, true)) {
        r.columns = (unsigned)((high[0] - 1) / CMU_3D_BLOCK_X - low[0] / CMU_3D_BLOCK_X) + 1;
        return cmu_3d_share(g, cmu_3d_block, &r, r.columns *
                            ((unsigned)((high[1] - 1) / CMU_3D_BLOCK_Y - low[1] / CMU_3D_BLOCK_Y) + 1));
    }
    return cmu_3d_quads(g, &r, low[0] & ~1, low[1] & ~1, high[0], high[1]);
}

/* Two triangles of a box whose corners go around. */
static inline bool cmu_3d_box(Cmu3d *g, const Cmu3dTarget *t, const Cmu3dCorner c[4])
{
    Cmu3dCorner rest[3] = { c[0], c[2], c[3] };
    return cmu_3d_fill(g, t, c, false) && cmu_3d_fill(g, t, rest, false);
}

/* A square around the vertex. The point coordinate runs 0..1 over it. */
static inline bool cmu_3d_point(Cmu3d *g, const Cmu3dTarget *t, const Cmu3dVertex *in)
{
    Cmu3dVertex v[4];
    Cmu3dCorner c[4];
    const float *p = in->p;
    float size = cmu_3d_real(g, 0xa1c) * 2;     /* the register holds half of it */
    if (!(p[3] > 0) || fabsf(p[0]) > p[3] || fabsf(p[1]) > p[3] || fabsf(p[2]) > p[3]) {
        return true;
    }
    if (t->size >= 0) {
        size = t->size ? in->v[t->size - 1][0] : 1;
    }
    size = size > 0 ? size < 8192 ? size : 8192 : 0;
    for (unsigned i = 0; i < 4; i++) {
        unsigned right = i == 1 || i == 2, below = i > 1;
        int64_t half = llrint(size * 128.0);
        v[i] = *in;
        for (unsigned k = 0; k < 2; k++) {
            if (t->sprite[k][0] >= 0) {
                v[i].v[t->sprite[k][0]][t->sprite[k][1]] = (float)(k ? below : right);
            }
        }
        if (!cmu_3d_project(g, &v[i], &c[i])) {
            return false;
        }
        c[i].x += right ? half : -half;
        c[i].y += below ? half : -half;
    }
    return cmu_3d_box(g, t, c);
}

/* The aliased wide line of OpenGL ES 2.0 (3.4.2.1): a box with ends along the
 * minor axis. With whole widths it lights that many pixels in every step. */
static inline bool cmu_3d_line(Cmu3d *g, const Cmu3dTarget *t, const Cmu3dVertex *in)
{
    Cmu3dVertex v[2] = { in[0], in[1] };
    Cmu3dCorner e[2], c[4];
    int64_t half = llrint(cmu_3d_real(g, 0xa18) * 256.0);
    bool steep;
    for (unsigned plane = 0; plane < 3; plane++) {
        double d[2];
        for (unsigned i = 0; i < 2; i++) {
            const float *p = v[i].p;
            d[i] = plane == 0 ? p[3] - 1e-6 : plane == 1 ? (double)p[3] + p[2] : (double)p[3] - p[2];
        }
        if (d[0] < 0 && d[1] < 0) {
            return true;
        }
        if (d[0] < 0 || d[1] < 0) {
            double at = d[0] / (d[0] - d[1]);
            const float *a = v[0].p, *b = v[1].p;
            Cmu3dVertex cut;
            for (unsigned k = 0; k < 4; k++) {
                cut.p[k] = (float)(a[k] + (b[k] - a[k]) * at);
            }
            for (unsigned n = 0; n < 12; n++) {
                for (unsigned k = 0; k < 4; k++) {
                    cut.v[n][k] = (float)(v[0].v[n][k] + (v[1].v[n][k] - v[0].v[n][k]) * at);
                }
            }
            v[d[0] < 0 ? 0 : 1] = cut;
        }
    }
    if (!cmu_3d_project(g, &v[0], &e[0]) || !cmu_3d_project(g, &v[1], &e[1])) {
        return false;
    }
    half = half > 128 ? half : 128;
    steep = llabs(e[1].y - e[0].y) > llabs(e[1].x - e[0].x);
    if (cmu_3d_reg(g, 0xc18) & 1) {     /* Light the last pixel too. */
        int64_t *end = steep ? &e[1].y : &e[1].x, from = steep ? e[0].y : e[0].x, middle = (*end >> 8) * 256 + 128;
        *end = from <= *end ? *end > middle ? *end : middle + 1 : *end < middle ? *end : middle;
    }
    if (!steep) {
        /* A line on the edge of two rows belongs to the higher one: OpenVG
         * draws its 256x1 colour ramps with a line at y = 0. */
        e[0].y++;
        e[1].y++;
    }
    for (unsigned i = 0; i < 4; i++) {
        c[i] = e[i == 1 || i == 2];
        *(steep ? &c[i].x : &c[i].y) += i > 1 ? half : -half;
    }
    return cmu_3d_box(g, t, c);
}

static inline bool cmu_3d_triangle(Cmu3d *g, const Cmu3dTarget *t, const Cmu3dVertex *in)
{
    Cmu3dVertex ring[2][7];
    Cmu3dCorner c[7], part[3];
    unsigned count = 3, side = 0;
    memcpy(ring[0], in, 3 * sizeof *in);
    /* Clip to w > 0 and -w <= z <= w; x and y are left to the scissor. */
    for (unsigned plane = 0; plane < 3 && count; plane++, side ^= 1) {
        unsigned made = 0;
        double distance[7];
        for (unsigned i = 0; i < count; i++) {
            const float *p = ring[side][i].p;
            distance[i] = plane == 0 ? p[3] - 1e-6 : plane == 1 ? (double)p[3] + p[2] : (double)p[3] - p[2];
        }
        for (unsigned i = 0; i < count; i++) {
            unsigned next = (i + 1) % count;
            if (distance[i] >= 0) {
                ring[side ^ 1][made++] = ring[side][i];
            }
            if ((distance[i] >= 0) != (distance[next] >= 0)) {
                double at = distance[i] / (distance[i] - distance[next]);
                const float *a = ring[side][i].p, *b = ring[side][next].p;
                float *o = ring[side ^ 1][made++].p;
                for (unsigned k = 0; k < sizeof(Cmu3dVertex) / sizeof(float); k++) {
                    o[k] = (float)(a[k] + (b[k] - a[k]) * at);
                }
            }
        }
        count = made;
    }
    for (unsigned i = 0; i < count; i++) {
        if (!cmu_3d_project(g, &ring[side][i], &c[i])) {
            return false;
        }
    }
    for (unsigned i = 2; i < count; i++) {
        part[0] = c[0];
        part[1] = c[i - 1];
        part[2] = c[i];
        if (!cmu_3d_fill(g, t, part, true)) {
            return false;
        }
    }
    return true;
}

static inline bool cmu_3d_setup(Cmu3d *g, Cmu3dTarget *t)
{
    uint32_t color = cmu_3d_reg(g, 0x142c), depth = cmu_3d_reg(g, 0x1400);
    uint32_t inputs = cmu_3d_reg(g, 0x1008), counts = cmu_3d_reg(g, 0x3820);
    uint32_t multi;
    unsigned total = 0;
    memset(t, 0, sizeof *t);
    t->format = color & 15;
    t->mask = color >> 8 & 15;
    if (t->format > 6 || color & 0x7f002000) {
        return cmu_3d_stop(g, "render target format", color);
    }
    /* Samples sit side by side: 2x doubles the width, 4x the height too. */
    multi = cmu_3d_reg(g, 0x3818);
    if ((multi & 3) == 3 || multi & ~0xf3u) {
        return cmu_3d_stop(g, "multisampling", multi);
    }
    t->samples = 1u << (multi & 3);
    t->wide = t->samples > 1 ? 2 : 1;
    t->high = t->samples > 2 ? 2 : 1;
    if (t->samples == 1) {
        t->place[0] = 0x88;
    } else {
        for (unsigned i = 0; i < 16; i++) {
            t->centre[i] = (uint8_t)cmu_3d_byte(g, 0xe40, i);
            t->place[i & 3] = (uint8_t)cmu_3d_byte(g, 0xe10, i & 3);
        }
        if ((multi >> 4 & ((1u << t->samples) - 1)) != (1u << t->samples) - 1) {
            return cmu_3d_stop(g, "sample mask", multi);
        }
    }
    if (cmu_3d_reg(g, 0x1010) & ~3u || inputs & 0x10000) {
        return cmu_3d_stop(g, "pixel shader control", cmu_3d_reg(g, 0x1010) | inputs);
    }
    if (!(cmu_3d_reg(g, 0xe08) & 1)) {
        /* gl_FragDepthEXT: no state tells where the shader leaves the depth. */
        return cmu_3d_stop(g, "shader depth output", cmu_3d_reg(g, 0xe08));
    }
    if ((cmu_3d_reg(g, 0xa34) >> 12 & 3) != 2) {
        return cmu_3d_stop(g, "fill mode", cmu_3d_reg(g, 0xa34));
    }
    if (cmu_3d_reg(g, 0x14a8) != ~0u || cmu_3d_reg(g, 0x14ac) != ~0u) {
        return cmu_3d_stop(g, "dithering", cmu_3d_reg(g, 0x14a8));
    }
    if (cmu_3d_reg(g, 0x3824)) {
        return cmu_3d_stop(g, "occlusion query", cmu_3d_reg(g, 0x3824));
    }
    if ((depth & 3) == 2 || (cmu_3d_reg(g, 0x141c) & 3) == 3) {
        return cmu_3d_stop(g, "W depth or stencil mode", depth);
    }
    t->color = (Cmu3dSurface){ { cmu_3d_reg(g, 0x1460), cmu_3d_reg(g, 0x1464) },
                               cmu_3d_reg(g, 0x1434) * 4, cmu_3d_format_bytes(t->format),
                               true, color >> 20 & 1, true };
    t->depth = (Cmu3dSurface){ { cmu_3d_reg(g, 0x1480), cmu_3d_reg(g, 0x1484) },
                               cmu_3d_reg(g, 0x1414) * 4, depth >> 4 & 1 ? 4 : 2,
                               true, depth >> 26 & 1, true };
    /* Scissor edges carry a small fraction above the whole pixel. */
    t->x0 = (int)fminf(fmaxf(cmu_3d_real(g, 0xc00), 0), CMU_3D_MAX_SIZE);
    t->y0 = (int)fminf(fmaxf(cmu_3d_real(g, 0xc04), 0), CMU_3D_MAX_SIZE);
    t->x1 = (int)fminf(fmaxf(cmu_3d_real(g, 0xc08), 0), CMU_3D_MAX_SIZE);
    t->y1 = (int)fminf(fmaxf(cmu_3d_real(g, 0xc0c), 0), CMU_3D_MAX_SIZE);
    t->varyings = (inputs & 31) ? (inputs & 31) - 1 : 0;
    if (t->varyings > 8) {
        return cmu_3d_stop(g, "number of varyings", inputs);
    }
    /* Use of each component: 1 vertex output, 2 and 3 point coordinate. */
    memset(t->sprite, -1, sizeof t->sprite);
    for (unsigned i = 0; i < t->varyings; i++) {
        for (unsigned k = 0; k < (counts >> (i * 4) & 7) && total < 32; k++, total++) {
            unsigned use = cmu_3d_reg(g, 0x3828 + total / 16 * 4) >> (total % 16 * 2) & 3;
            if (use > 1) {
                t->sprite[use - 2][0] = (int8_t)i;
                t->sprite[use - 2][1] = (int8_t)k;
            }
        }
    }
    /* A vertex shader that sets the size returns it last. */
    t->size = cmu_3d_reg(g, 0xa34) >> 2 & 1 ? (int)(cmu_3d_reg(g, 0x804) & 255) - 1 : -1;
    if ((cmu_3d_reg(g, 0x100c) & 127) > CMU_3D_TEMPS || (cmu_3d_reg(g, 0x100c) & 127) <= t->varyings ||
        (cmu_3d_reg(g, 0x1004) & 127) >= (cmu_3d_reg(g, 0x100c) & 127)) {
        return cmu_3d_stop(g, "pixel shader registers", cmu_3d_reg(g, 0x100c));
    }
    t->shader = (Cmu3dShader){ cmu_3d_reg(g, 0x101c) & 0xffff, cmu_3d_reg(g, 0x1018),
                               cmu_3d_reg(g, 0x1000), cmu_3d_reg(g, 0x100c) & 127, 0x7000, true };
    t->modulate = cmu_3d_modulates(g, t);
    return true;
}

static inline bool cmu_3d_fetch(Cmu3d *g, uint32_t position, bool indexed, uint32_t offset, Cmu3dVertex *out)
{
    unsigned slot;
    if (indexed) {
        uint32_t control = cmu_3d_reg(g, 0x648), bytes = 1u << (control & 3);
        if (control & ~3u || (control & 3) == 3) {
            return cmu_3d_stop(g, "index stream control", control);
        }
        if (!cmu_3d_read(g, cmu_3d_reg(g, 0x644) + position * bytes, bytes, &position)) {
            return false;
        }
        position += offset;
    }
    slot = position % CMU_3D_VERTEX_CACHE;
    if (!g->cache[slot].valid || g->cache[slot].index != position) {
        g->cache[slot].valid = false;
        if (!cmu_3d_vertex(g, position, &g->cache[slot].vertex)) {
            return false;
        }
        g->cache[slot].valid = true;
        g->cache[slot].index = position;
    }
    *out = g->cache[slot].vertex;
    return true;
}

static inline bool cmu_3d_draw(Cmu3d *g, unsigned type, uint32_t start, uint32_t count,
                               bool indexed, uint32_t offset)
{
    Cmu3dTarget t;
    Cmu3dVertex v[3];
    unsigned corners = type == 1 ? 1 : type < 4 || type == 7 ? 2 : 3;
    if (!type || type > 7) {
        return cmu_3d_stop(g, "primitive type", type);
    }
    if (count > 1u << 20) {
        return cmu_3d_stop(g, "primitive count", count);
    }
    if (!cmu_3d_setup(g, &t)) {
        return false;
    }
    for (unsigned i = 0; i < CMU_3D_VERTEX_CACHE; i++) {
        g->cache[i].valid = false;
    }
    g->serial++;
    for (uint32_t n = 0; n < count; n++) {
        uint32_t at[3] = { n * corners, n * corners + 1, n * corners + 2 };
        bool good;
        if (type == 3 || type == 7) {           /* strip; loop: the last line goes back */
            at[0] = n;
            at[1] = type == 7 && n + 1 == count ? 0 : n + 1;
        } else if (type == 5) {
            at[0] = n + (n & 1); at[1] = n + 1 - (n & 1); at[2] = n + 2;
        } else if (type == 6) {
            at[0] = 0; at[1] = n + 1; at[2] = n + 2;
        }
        for (unsigned i = 0; i < corners; i++) {
            if (!cmu_3d_fetch(g, start + at[i], indexed, offset, &v[i])) {
                return false;
            }
        }
        good = corners == 1 ? cmu_3d_point(g, &t, v) : corners == 2 ? cmu_3d_line(g, &t, v) : cmu_3d_triangle(g, &t, v);
        if (!good) {
            return false;
        }
    }
    g->draws++;
    return true;
}

/* ---- State loading ---- */
static inline bool cmu_3d_known(uint32_t reg)
{
    static const uint16_t ranges[][2] = {
        {0x0600, 0x0650}, {0x0670, 0x0670}, {0x0678, 0x07bc},           /* FE */
        {0x0800, 0x0838}, {0x085c, 0x085c}, {0x0900, 0x091c}, {0x0924, 0x0924},
        {0x0a00, 0x0a84}, {0x0a8c, 0x0a8c}, {0x0c00, 0x0c24},           /* PA, SE */
        {0x0e00, 0x0e08}, {0x0e10, 0x0e1c}, {0x0e40, 0x0e7c},           /* RA */
        {0x1000, 0x1010}, {0x1018, 0x101c},                             /* PS */
        {0x1400, 0x1434}, {0x1454, 0x1484}, {0x14a0, 0x14b8},           /* PE */
        {0x1500, 0x1504}, {0x1520, 0x1524}, {0x1580, 0x1588},
        {0x1600, 0x1708}, {0x1720, 0x177c},                             /* RS, TS */
        {0x2000, 0x276c}, {0x2c00, 0x2f6c}, {0x3008, 0x3008},           /* TE */
        {0x3800, 0x3850}, {0x3c00, 0x3c00},                             /* GL */
        {0x5000, 0x5a7c}, {0x7000, 0x73fc}, {0xc000, 0xdffc},           /* Shaders */
    };
    for (unsigned i = 0; i < sizeof ranges / sizeof ranges[0]; i++) {
        if (reg >= ranges[i][0] && reg <= ranges[i][1]) {
            return true;
        }
    }
    return reg == 0x3fffc;      /* Documented dummy state used as padding. */
}

/* A set mask bit leaves its field unchanged. */
static inline uint32_t cmu_3d_masked(uint32_t reg, uint32_t old, uint32_t value)
{
    static const struct { uint16_t reg; uint8_t bit; uint32_t field; } masks[] = {
        {0xa34, 3, 1 << 2}, {0xa34, 5, 1 << 4}, {0xa34, 10, 3 << 8}, {0xa34, 14, 3 << 12},
        {0xa34, 18, 3 << 16}, {0xa34, 23, 1 << 22},
        {0x1400, 3, 3}, {0x1400, 5, 1 << 4}, {0x1400, 11, 7 << 8}, {0x1400, 13, 1 << 12},
        {0x1400, 17, 1 << 16}, {0x1400, 19, 1 << 18}, {0x1400, 21, 1 << 20},
        {0x1400, 25, 1 << 24}, {0x1400, 27, 1 << 26},
        {0x1418, 3, 7}, {0x1418, 7, 7 << 4}, {0x1418, 11, 7 << 8}, {0x1418, 15, 7 << 12},
        {0x1418, 19, 7 << 16}, {0x1418, 23, 7 << 20}, {0x1418, 27, 7 << 24}, {0x1418, 31, 7u << 28},
        {0x141c, 4, 3}, {0x141c, 5, 0xff00}, {0x141c, 6, 0xff0000}, {0x141c, 7, 0xff000000u},
        {0x1420, 1, 1}, {0x1420, 7, 7 << 4}, {0x1420, 16, 0xff00},
        {0x1428, 1, 1}, {0x1428, 2, 15 << 4}, {0x1428, 3, 15 << 8}, {0x1428, 15, 7 << 12},
        {0x1428, 17, 1 << 16}, {0x1428, 18, 15 << 20}, {0x1428, 19, 15 << 24}, {0x1428, 31, 7u << 28},
        {0x142c, 4, 15}, {0x142c, 12, 15 << 8}, {0x142c, 17, 1 << 16}, {0x142c, 21, 1 << 20},
        {0x142c, 31, 0x7f000000}, {0x14a0, 8, 255}, {0x14a0, 9, 0xffff0000u},
        {0x3818, 3, 3}, {0x3818, 8, 15 << 4}, {0x3818, 15, 7 << 12}, {0x3818, 19, 3 << 16},
    };
    uint32_t keep = 0, bits = 0;
    for (unsigned i = 0; i < sizeof masks / sizeof masks[0]; i++) {
        if (masks[i].reg == reg) {
            bits |= 1u << masks[i].bit;
            keep |= value >> masks[i].bit & 1 ? masks[i].field : 0;
        }
    }
    return ((value & ~keep) | (old & keep)) & ~bits;
}

static inline bool cmu_3d_state(Cmu3d *g, uint32_t reg, uint32_t value, bool fixed)
{
    if ((reg >= 0x400 && reg <= 0x410) || reg == 0x3804) {
        return g->device(g->opaque, reg, value) || cmu_3d_stop(g, "device state", reg);
    }
    if (!cmu_3d_known(reg)) {
        return cmu_3d_stop(g, "unknown state", reg);
    }
    if (fixed) {
        float real = (float)((double)(int32_t)value / 65536.0);
        memcpy(&value, &real, sizeof value);
    }
    g->state[reg / 4] = cmu_3d_masked(reg, g->state[reg / 4], value);
    g->serial++;
    if (reg == 0x64c || reg == 0x650) {     /* Older names of vertex stream 0. */
        g->state[(reg == 0x64c ? 0x680 : 0x6a0) / 4] = value;
    }
    if (reg == 0x1600) {
        return cmu_3d_resolve(g);
    }
    if (reg == 0x16b0) {
        return cmu_3d_stop(g, "in-place resolve", value);
    }
    return true;
}

/* LOAD_STATE, DRAW and STALL; the rest is the shared front-end control. */
static inline CmuFeResult cmu_3d_step(Cmu3d *g, CmuFe *fe, CmuFeRead read, void *opaque)
{
    uint32_t header, words[6];
    unsigned op, count;
    bool good = true;
    if (fe->result != CMU_FE_RUN && fe->result != CMU_FE_WAIT) {
        return fe->result;
    }
    if ((fe->pc & 7) || (uint64_t)fe->pc + 8 > fe->limit || !read(opaque, fe->pc, &header)) {
        return fe->result = CMU_FE_BAD_FETCH;
    }
    op = header >> 27;
    if (op == 1) {
        unsigned n = header >> 16 & 0x3ff;
        uint32_t reg = (header & 0xffff) * 4;
        n = n ? n : 1024;
        count = (n + 2) / 2 * 2;
        if ((uint64_t)fe->pc + count * 4 > fe->limit) {
            return fe->result = CMU_FE_BAD_FETCH;
        }
        fe->header = header;
        for (unsigned i = 0; i < n && good; i++) {
            uint32_t value;
            if (!read(opaque, fe->pc + 4 + i * 4, &value)) {
                return fe->result = CMU_FE_BAD_FETCH;
            }
            good = cmu_3d_state(g, reg + i * 4, value, header >> 26 & 1);
        }
    } else if (op == 5 || op == 6 || op == 9) {
        count = op == 5 ? 4 : op == 6 ? 6 : 2;
        if ((uint64_t)fe->pc + count * 4 > fe->limit) {
            return fe->result = CMU_FE_BAD_FETCH;
        }
        fe->header = header;
        for (unsigned i = 0; i < count; i++) {
            if (!read(opaque, fe->pc + i * 4, &words[i])) {
                return fe->result = CMU_FE_BAD_FETCH;
            }
        }
        /* Every earlier command has already completed, so STALL is done. */
        if (op != 9) {
            good = cmu_3d_draw(g, words[1] & 255, words[2], words[3], op == 6, op == 6 ? words[4] : 0);
        }
    } else {
        return cmu_fe_step(fe, read, opaque);
    }
    cmu_3d_flush(g);
    if (!good) {
        return fe->result = CMU_FE_UNSUPPORTED;
    }
    fe->pc += count * 4;
    fe->instructions++;
    return fe->result = CMU_FE_RUN;
}
#endif
