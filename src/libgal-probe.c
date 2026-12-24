/* SPDX-License-Identifier: GPL-2.0-or-later
 * ARM32 ABI probe for the supplied CMU libGAL-wl.so (SONAME libGAL.so).
 * Calls the ORIGINAL public HAL API through dlopen; no ioctl/command emulation.
 * Prototypes checked against the original ELF and Vivante GPL 4.5 headers;
 * original 4.6.9 Get2DEngine itself constructs BITMAP=6, ARGB8888=212, pool=1.
 * Run inside the matching original ARM userspace: libgal-probe STAGE [LIBRARY].
 * STAGE: init, surface, clear, blit, filter. Default library: /libGAL.so.
 * CMUEMU_LIBGAL_DIRECT_2D=1 selects the genuine gco2D_Construct entry point;
 * the default retains gcoHAL_Get2DEngine, including its original warm-up.
 */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef void *GalObject;
typedef int GalStatus;
typedef struct GalRect { int32_t left, top, right, bottom; } GalRect;
enum { GAL_BITMAP = 6, GAL_ARGB8888 = 212, GAL_POOL_DEFAULT = 1,
       GAL_HARDWARE_2D = 2, GAL_CACHE_CLEAN = 1,
       GAL_CACHE_INVALIDATE = 2, GAL_CACHE_FLUSH = 3 };

typedef struct GalApi {
    GalStatus (*gcoOS_Construct)(void *, GalObject *);
    GalStatus (*gcoOS_Destroy)(GalObject);
    GalStatus (*gcoHAL_Construct)(void *, GalObject, GalObject *);
    GalStatus (*gcoHAL_Destroy)(GalObject);
    GalStatus (*gcoHAL_SetHardwareType)(GalObject, int);
    GalStatus (*gcoHAL_Get2DEngine)(GalObject, GalObject *);
    GalStatus (*gco2D_Construct)(GalObject, GalObject *);
    GalStatus (*gco2D_Destroy)(GalObject);
    GalStatus (*gcoHAL_Commit)(GalObject, int);
    GalStatus (*gcoSURF_Construct)(GalObject, unsigned, unsigned, unsigned,
                                 int, int, int, GalObject *);
    GalStatus (*gcoSURF_Destroy)(GalObject);
    GalStatus (*gcoSURF_GetAlignedSize)(GalObject, unsigned *, unsigned *, int *);
    GalStatus (*gcoSURF_Lock)(GalObject, uint32_t *, void **);
    GalStatus (*gcoSURF_Unlock)(GalObject, void *);
    GalStatus (*gcoSURF_CPUCacheOperation)(GalObject, int);
    GalStatus (*gco2D_SetTarget)(GalObject, uint32_t, uint32_t, int, uint32_t);
    GalStatus (*gco2D_SetColorSource)(GalObject, uint32_t, uint32_t, int,
                                     int, uint32_t, int, int, uint32_t);
    GalStatus (*gco2D_SetSource)(GalObject, GalRect *);
    GalStatus (*gco2D_SetClipping)(GalObject, GalRect *);
    GalStatus (*gco2D_DisableAlphaBlend)(GalObject);
    GalStatus (*gco2D_Clear)(GalObject, uint32_t, GalRect *, uint32_t,
                            uint8_t, uint8_t, int);
    GalStatus (*gco2D_Blit)(GalObject, uint32_t, GalRect *, uint8_t, uint8_t, int);
    GalStatus (*gco2D_Flush)(GalObject);
    GalStatus (*gco2D_SetKernelSize)(GalObject, uint8_t, uint8_t);
    GalStatus (*gco2D_SetFilterType)(GalObject, int);
    GalStatus (*gco2D_FilterBlitEx)(GalObject, uint32_t, uint32_t,
        uint32_t, uint32_t, uint32_t, uint32_t, int, int, uint32_t, uint32_t,
        GalRect *, uint32_t, uint32_t, int, int, uint32_t, uint32_t,
        GalRect *, GalRect *);
} GalApi;

static void failure(const char *step, int code)
{
    printf("PROBE FAIL step=%s exit=%d\n", step, code);
    fflush(stdout);
    /* Leave a failed/hung driver state untouched for the external harness.
     * In particular do not submit cleanup work after a failed GPU operation.
     */
    _exit(code);
}

static void beginning(const char *step)
{ printf("CALL %s\n", step); fflush(stdout); }
static void returned(const char *step, GalStatus status)
{
    printf("RETURN %s status=%d\n", step, status);
    fflush(stdout);
    if (status < 0) failure(step, 20);
}
#define CALL(expression) do { beginning(#expression); returned(#expression, (expression)); } while (0)
#define BIND(name) do { \
    void *symbol; const char *error; \
    dlerror(); symbol = dlsym(library, #name); error = dlerror(); \
    if (error || !symbol) { \
        printf("DLSYM FAIL %s error=%s\n", #name, error ? error : "null symbol"); \
        failure("dlsym", 11); \
    } \
    _Static_assert(sizeof api.name == sizeof symbol, "function pointer ABI"); \
    memcpy(&api.name, &symbol, sizeof symbol); \
    printf("SYMBOL %s=%p\n", #name, symbol); fflush(stdout); \
} while (0)

typedef struct Surface {
    GalObject object;
    uint32_t address[3];
    void *memory[3];
    unsigned width, height;
    int stride;
} Surface;

enum { WIDTH = 16, HEIGHT = 8 };
static const uint32_t sentinel = UINT32_C(0xa55a9669);
static const uint32_t clear_color = UINT32_C(0xff123456);
static const uint32_t source_colors[4] = {
    UINT32_C(0xffff0000), UINT32_C(0xff00ff00),
    UINT32_C(0xff0000ff), UINT32_C(0xffffffff)
};

static Surface surface(GalApi *a, GalObject hal, const char *name)
{
    Surface s = {0};
    CALL(a->gcoSURF_Construct(hal, WIDTH, HEIGHT, 1, GAL_BITMAP,
                              GAL_ARGB8888, GAL_POOL_DEFAULT, &s.object));
    CALL(a->gcoSURF_GetAlignedSize(s.object, &s.width, &s.height, &s.stride));
    CALL(a->gcoSURF_Lock(s.object, s.address, s.memory));
    printf("SURFACE %s handle=%p gpu=0x%08x cpu=%p aligned=%ux%u stride=%d\n",
           name, s.object, s.address[0], s.memory[0], s.width, s.height, s.stride);
    fflush(stdout);
    if (!s.object || !s.memory[0] || s.width < WIDTH || s.height < HEIGHT ||
        s.stride < WIDTH * 4 || s.stride > 1048576 || (s.stride & 3))
        failure("surface layout", 21);
    return s;
}

static void put_pixel(const Surface *s, unsigned x, unsigned y, uint32_t value)
{
    uint8_t *p = (uint8_t *)s->memory[0] + (size_t)y * s->stride + x * 4;
    for (unsigned i = 0; i < 4; i++) p[i] = (uint8_t)(value >> (8 * i));
}
static uint32_t get_pixel(const Surface *s, unsigned x, unsigned y)
{
    const volatile uint8_t *p = (volatile uint8_t *)s->memory[0] +
                                (size_t)y * s->stride + x * 4;
    uint32_t value = 0;
    for (unsigned i = 0; i < 4; i++) value |= (uint32_t)p[i] << (8 * i);
    return value;
}
static void fill(const Surface *s, int source)
{
    for (unsigned y = 0; y < HEIGHT; y++) for (unsigned x = 0; x < WIDTH; x++)
        put_pixel(s, x, y, source ? source_colors[(x+y) & 3] : sentinel);
}

/* Explicit public-API captures and bounded unit-copy tests. All backing
 * bytes are initialized before submission, including aligned rows/padding.
 * FilterBlitEx's20-argument ARM32 ABI is verified against original14e14 and
 * the public GPL header; this direct entry does not invoke Get2DEngine.
 */
static void filter_capture(GalApi *a, GalObject hal, GalObject engine,
                           const Surface *src, const Surface *dst)
{
    const char *name = getenv("CMUEMU_LIBGAL_FILTER_CASE");
    const char *size = getenv("CMUEMU_LIBGAL_FILTER_KERNEL");
    const char *pattern = getenv("CMUEMU_LIBGAL_FILTER_PATTERN");
    const char *unit_env = getenv("CMUEMU_LIBGAL_FILTER_UNIT_COPY");
    int unit_copy = unit_env && !strcmp(unit_env, "1");
    GalRect sr = {0, 0, 8, 4}, dr = {0, 0, 12, 4};
    GalRect sub = {1, 1, 7, 3};
    GalRect *subrect = NULL;
    if (!name) name = "h-up";
    if (!size) size = "9";
    if (!pattern) pattern = "ramp";
    if (!strcmp(name, "v-up")) dr = (GalRect){0, 0, 8, 6};
    else if (!strcmp(name, "h-down")) { sr.right = 12; dr.right = 8; }
    else if (!strcmp(name, "v-down")) { sr.bottom = 6; dr.right = 8; }
    else if (!strcmp(name, "mixed")) dr.bottom = 6;
    else if (!strcmp(name, "identity")) dr.right = 8;
    else if (!strcmp(name, "unit-offset") || !strcmp(name, "unit-crop")) {
        sr = (GalRect){2, 1, 10, 5}; dr = (GalRect){3, 2, 11, 6};
        if (!strcmp(name, "unit-crop")) subrect = &sub;
    }
    else if (!strcmp(name, "subrect")) {
        sr = (GalRect){2, 1, 10, 5}; dr = (GalRect){3, 1, 15, 7};
    } else if (strcmp(name, "h-up")) failure("filter case", 2);
    if (!size[0] || size[1] || !strchr("13579", size[0])) failure("filter kernel", 2);
    if (strcmp(pattern, "ramp") && strcmp(pattern, "zero") && strcmp(pattern, "impulse"))
        failure("filter pattern", 2);
    unsigned kernel = (unsigned)(size[0] - '0');
    if (src->height > 64 || dst->height > 64 || src->stride > 4096 || dst->stride > 4096)
        failure("filter backing bound", 21);
    for (unsigned role = 0; role < 2; role++) {
        const Surface *s = role ? dst : src;
        for (unsigned y = 0; y < s->height; y++)
            for (unsigned x = 0; x < (unsigned)s->stride / 4; x++) {
                uint32_t value = sentinel;
                if (!role) {
                    value = 0;
                    if (!strcmp(pattern, "ramp"))
                        value = ((0x40u + ((x*13u+y*7u) & 0xbfu)) << 24) |
                                (((x*29u+y*17u) & 255u) << 16) |
                                (((x*11u+y*31u) & 255u) << 8) |
                                ((x*3u+y*47u) & 255u);
                    else if (!strcmp(pattern, "impulse") && x == 3 && y == 2)
                        value = UINT32_MAX;
                }
                put_pixel(s, x, y, value);
            }
    }
    printf("FILTER_REQUEST case=%s kernel=%u pattern=%s src=%d,%d,%d,%d dst=%d,%d,%d,%d",
           name, kernel, pattern, sr.left, sr.top, sr.right, sr.bottom,
           dr.left, dr.top, dr.right, dr.bottom);
    if (subrect) printf(" sub=%d,%d,%d,%d", sub.left, sub.top, sub.right, sub.bottom);
    printf("\n");
    fflush(stdout);
    CALL(a->gcoSURF_CPUCacheOperation(src->object, GAL_CACHE_CLEAN));
    CALL(a->gcoSURF_CPUCacheOperation(dst->object, GAL_CACHE_FLUSH));
    CALL(a->gco2D_SetKernelSize(engine, (uint8_t)kernel, (uint8_t)kernel));
    CALL(a->gco2D_SetFilterType(engine, 0)); /* Original SYNC/Lanczos selector. */
    CALL(a->gco2D_DisableAlphaBlend(engine));
    CALL(a->gco2D_FilterBlitEx(engine, src->address[0], (uint32_t)src->stride,
        0, 0, 0, 0, GAL_ARGB8888, 0, src->width, src->height, &sr,
        dst->address[0], (uint32_t)dst->stride, GAL_ARGB8888, 0,
        dst->width, dst->height, &dr, subrect));
    CALL(a->gco2D_Flush(engine));
    CALL(a->gcoHAL_Commit(hal, 1));
    if (unit_copy && kernel == 1 &&
        (!strcmp(name, "identity") || !strcmp(name, "unit-offset") || !strcmp(name, "unit-crop"))) {
        unsigned mismatches = 0;
        GalRect copy_sr = sr, copy_dr = dr;
        if (subrect) {
            copy_sr = (GalRect){sr.left+sub.left, sr.top+sub.top,
                                sr.left+sub.right, sr.top+sub.bottom};
            copy_dr = (GalRect){dr.left+sub.left, dr.top+sub.top,
                                dr.left+sub.right, dr.top+sub.bottom};
        }
        CALL(a->gcoSURF_CPUCacheOperation(dst->object, GAL_CACHE_INVALIDATE));
        for (unsigned y = 0; y < HEIGHT; y++) for (unsigned x = 0; x < WIDTH; x++) {
            uint32_t expected = sentinel;
            if ((int)x >= copy_dr.left && (int)x < copy_dr.right &&
                (int)y >= copy_dr.top && (int)y < copy_dr.bottom)
                expected = get_pixel(src, (unsigned)(copy_sr.left + (int)x - copy_dr.left),
                                          (unsigned)(copy_sr.top + (int)y - copy_dr.top));
            if (get_pixel(dst, x, y) != expected) mismatches++;
        }
        printf("READBACK stage=filter pixels=%u mismatches=%u mode=unit-copy\n", WIDTH*HEIGHT, mismatches);
        for (unsigned y = 0; y < HEIGHT; y++) {
            printf("PIXELS stage=filter y=%u values=", y);
            for (unsigned x = 0; x < WIDTH; x++)
                printf("%s%08x", x ? "," : "", get_pixel(dst, x, y));
            printf("\n");
        }
        fflush(stdout);
        if (mismatches) failure("unit-copy pixel readback", 22);
        return;
    }
    /* Returning here would be unexpected with the current decode-only model.
     * Do not issue PROBE PASS or interpret a returned wait as correct pixels.
     */
    failure("filter execution has no pixel oracle", 23);
}

static void verify(const Surface *s, int blit)
{
    unsigned mismatches = 0;
    for (unsigned y = 0; y < HEIGHT; y++) for (unsigned x = 0; x < WIDTH; x++) {
        uint32_t expected = sentinel, actual = get_pixel(s, x, y);
        if (blit) {
            /* Source rect[1,1,5,4) copied to destination[3,2,7,5). */
            if (x >= 3 && x < 7 && y >= 2 && y < 5)
                expected = source_colors[((x-3+1)+(y-2+1)) & 3];
        } else if (x >= 2 && x < 6 && y >= 1 && y < 4) expected = clear_color;
        if (actual != expected) {
            if (mismatches < 8) printf("MISMATCH x=%u y=%u actual=0x%08x expected=0x%08x\n",
                                       x, y, actual, expected);
            mismatches++;
        }
    }
    printf("READBACK stage=%s pixels=%u mismatches=%u samples="
           "%08x,%08x,%08x,%08x\n", blit ? "blit" : "clear", WIDTH*HEIGHT,
           mismatches, get_pixel(s, 0, 0), get_pixel(s, 2, 1),
           get_pixel(s, 3, 2), get_pixel(s, 15, 7));
    fflush(stdout);
    for (unsigned y = 0; y < HEIGHT; y++) {
        printf("PIXELS stage=%s y=%u values=", blit ? "blit" : "clear", y);
        for (unsigned x = 0; x < WIDTH; x++)
            printf("%s%08x", x ? "," : "", get_pixel(s, x, y));
        printf("\n");
        fflush(stdout);
    }
    if (mismatches) failure("pixel readback", 22);
}

int main(int argc, char **argv)
{
    const char *stage = argc > 1 ? argv[1] : "init";
    const char *path = argc > 2 ? argv[2] : "/libGAL.so";
    const char *direct_env = getenv("CMUEMU_LIBGAL_DIRECT_2D");
    int direct_2d = direct_env && !strcmp(direct_env, "1");
    int blit = !strcmp(stage, "blit"), init = !strcmp(stage, "init");
    int surface_only = !strcmp(stage, "surface");
    int filter = !strcmp(stage, "filter");
    GalApi api = {0};
    GalObject os = NULL, hal = NULL, engine = NULL;
    Surface dst = {0}, src = {0};
    if (argc > 3 || (!init && !surface_only && !blit && !filter && strcmp(stage, "clear"))) {
        fprintf(stderr, "usage: %s {init|surface|clear|blit|filter} [original-library]\n", argv[0]);
        return 2;
    }
    if (filter && !direct_2d) failure("filter capture requires direct constructor", 2);
    printf("PROBE BEGIN stage=%s library=%s pointer_bytes=%u\n", stage, path,
           (unsigned)sizeof(void *));
    fflush(stdout);
    if (sizeof(void *) != 4 || sizeof(int) != 4 || sizeof(GalRect) != 16)
        failure("requires ARM32 original ABI", 3);
    beginning("dlopen original libGAL");
    void *library = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        printf("DLOPEN FAIL error=%s\n", dlerror());
        failure("dlopen", 10);
    }
    printf("RETURN dlopen handle=%p\n", library); fflush(stdout);
    BIND(gcoOS_Construct); BIND(gcoOS_Destroy);
    BIND(gcoHAL_Construct); BIND(gcoHAL_Destroy); BIND(gcoHAL_SetHardwareType);
    BIND(gcoHAL_Get2DEngine); BIND(gcoHAL_Commit);
    BIND(gco2D_Construct); BIND(gco2D_Destroy);
    BIND(gcoSURF_Construct); BIND(gcoSURF_Destroy); BIND(gcoSURF_GetAlignedSize);
    BIND(gcoSURF_Lock); BIND(gcoSURF_Unlock); BIND(gcoSURF_CPUCacheOperation);
    BIND(gco2D_SetTarget); BIND(gco2D_SetColorSource); BIND(gco2D_SetSource);
    BIND(gco2D_SetClipping); BIND(gco2D_DisableAlphaBlend);
    BIND(gco2D_Clear); BIND(gco2D_Blit); BIND(gco2D_Flush);
    if (filter) {
        BIND(gco2D_SetKernelSize); BIND(gco2D_SetFilterType); BIND(gco2D_FilterBlitEx);
    }
    CALL(api.gcoOS_Construct(NULL, &os));
    CALL(api.gcoHAL_Construct(NULL, os, &hal));
    CALL(api.gcoHAL_SetHardwareType(hal, GAL_HARDWARE_2D));
    printf("ENGINE_ENTRY %s\n", direct_2d ? "gco2D_Construct" : "gcoHAL_Get2DEngine");
    fflush(stdout);
    if (direct_2d) CALL(api.gco2D_Construct(hal, &engine));
    else CALL(api.gcoHAL_Get2DEngine(hal, &engine));
    printf("HANDLES os=%p hal=%p engine2d=%p\n", os, hal, engine); fflush(stdout);
    if (!os || !hal || !engine) failure("null constructed handle", 21);
    if (init) goto cleanup;
    dst = surface(&api, hal, "destination");
    if (surface_only) goto cleanup;
    if (filter) {
        src = surface(&api, hal, "source");
        filter_capture(&api, hal, engine, &src, &dst);
        goto cleanup;
    }
    fill(&dst, 0);
    CALL(api.gcoSURF_CPUCacheOperation(dst.object, GAL_CACHE_FLUSH));
    GalRect clip = {0, 0, WIDTH, HEIGHT};
    GalRect destination = blit ? (GalRect){3, 2, 7, 5} : (GalRect){2, 1, 6, 4};
    CALL(api.gco2D_SetTarget(engine, dst.address[0], (uint32_t)dst.stride, 0, dst.width));
    CALL(api.gco2D_SetClipping(engine, &clip));
    CALL(api.gco2D_DisableAlphaBlend(engine));
    if (blit) {
        src = surface(&api, hal, "source");
        fill(&src, 1);
        CALL(api.gcoSURF_CPUCacheOperation(src.object, GAL_CACHE_CLEAN));
        CALL(api.gco2D_SetColorSource(engine, src.address[0], (uint32_t)src.stride,
                                    GAL_ARGB8888, 0, src.width, 0, 0, 0));
        GalRect source = {1, 1, 5, 4};
        CALL(api.gco2D_SetSource(engine, &source));
        CALL(api.gco2D_Blit(engine, 1, &destination, 0xcc, 0xcc, GAL_ARGB8888));
    } else {
        CALL(api.gco2D_Clear(engine, 1, &destination, clear_color, 0, 0, GAL_ARGB8888));
    }
    CALL(api.gco2D_Flush(engine));
    CALL(api.gcoHAL_Commit(hal, 1)); /* Wait for real driver completion. */
    CALL(api.gcoSURF_CPUCacheOperation(dst.object, GAL_CACHE_INVALIDATE));
    verify(&dst, blit);
cleanup:
    if (src.object) {
        CALL(api.gcoSURF_Unlock(src.object, src.memory[0]));
        CALL(api.gcoSURF_Destroy(src.object));
    }
    if (dst.object) {
        CALL(api.gcoSURF_Unlock(dst.object, dst.memory[0]));
        CALL(api.gcoSURF_Destroy(dst.object));
    }
    CALL(api.gcoHAL_Commit(hal, 1));
    if (direct_2d) CALL(api.gco2D_Destroy(engine));
    CALL(api.gcoHAL_Destroy(hal));
    CALL(api.gcoOS_Destroy(os));
    printf("PROBE PASS stage=%s\n", stage); fflush(stdout);
    /* Do not dlclose: retain the library for its original process destructor. */
    return 0;
}
