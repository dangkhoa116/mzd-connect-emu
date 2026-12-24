/* SPDX-License-Identifier: GPL-2.0-or-later
 * Bounded VR geometry, documented unit-copy subset and an approximate FIR option.
 * Sources: original libGAL 0x5aec8..0x5bb74 and etnaviv state_2d.xml.
 * VR_CONFIG_EX masks cross-checked against Vivante AQDrawingEngine.h,
 * coolsnowwolf/lede commit 80122feac964889bc69b62420cedfefaaf701eb0.
 * A valid plan alone never implies executable work. Unit-copy additionally
 * requires every phase to be an exact center delta, unit scale and a sampled
 * source window wholly inside the source bounding box.
 * Boundary samples, phase and channel rounding are unresolved on hardware:
 * cmu_filter_approx assumes them and says so.
 */
#ifndef CMU_GPU_FILTER_H
#define CMU_GPU_FILTER_H
#ifndef CMU_GPU_2D_H
#include "gpu-2d.h"
#endif

#define CMU_FILTER_KERNEL_WORDS 77u
#define CMU_FILTER_MAX_PIXELS 65536u

typedef struct CmuFilter {
    uint32_t reg[9]; /* 1220,1224,12e4,1298,129c,12a0,12a4,12a8,12ac. */
    uint32_t kernel[CMU_FILTER_KERNEL_WORDS];
    uint64_t written[2]; /* Register bits 0..8, kernel bits 9..85. */
} CmuFilter;

static inline void cmu_filter_init(CmuFilter *s) { *s = (CmuFilter){0}; }
static inline int cmu_filter_index(uint32_t address)
{
    if (address == 0x1220) return 0;
    if (address == 0x1224) return 1;
    if (address == 0x12e4) return 2;
    if (address >= 0x1298 && address <= 0x12ac && !(address & 3))
        return 3 + (int)((address - 0x1298) / 4);
    if (address >= 0x1800 && address <= 0x1930 && !(address & 3))
        return 9 + (int)((address - 0x1800) / 4);
    return -1;
}
static inline bool cmu_filter_has(const CmuFilter *s, unsigned index)
{ return (s->written[index / 64] & (UINT64_C(1) << (index % 64))) != 0; }
static inline bool cmu_filter_state(CmuFilter *s, uint32_t address, uint32_t value)
{
    int index = cmu_filter_index(address);
    if (index < 0) return false;
    if (index == 2) {
        /* VR_CONFIG_EX: 0=update,1=preserve. Only ordinary two-pass
         * AUTO line-width/default tap state is recognized by this subset.
         * Raw write masks/reserved filler are never retained as data.
         */
        uint32_t effective = cmu_2d_masked_field(s->reg[2], value, 3, 8);
        effective = cmu_2d_masked_field(effective, value, 0xf0, 0x100);
        /* Retain even unsupported one-pass controls, so an enabled field
         * cannot be silently discarded and later accepted as default state.
         */
        effective = cmu_2d_masked_field(effective,value,0x200,0x400);
        effective = cmu_2d_masked_field(effective,value,0x800,0x1000);
        effective = cmu_2d_masked_field(effective,value,0x2000,0x4000);
        value = cmu_2d_masked_field(effective,value,0x78000,0x80000);
    }
    if (index < 9) s->reg[index] = value;
    else s->kernel[index - 9] = value;
    s->written[index / 64] |= UINT64_C(1) << (index % 64);
    return true;
}

typedef struct CmuFilterPlan {
    uint32_t source, destination, source_stride, destination_stride;
    uint32_t source_left, source_top, target_left, target_top;
    uint32_t source_width, source_height, target_width, target_height;
    uint32_t sample_left, sample_top; /* Integer part of half-pixel origin. */
    uint64_t source_start, source_limit, target_start, target_limit;
    uint32_t scale;
    unsigned axis;
} CmuFilterPlan;

/* Return OK only for a recognized bounded plan. No RAM callbacks, pixel
 * writes, event, or successful work completion are possible in this helper.
 * Output remains unchanged on every failure.
 */
static inline Cmu2dResult cmu_filter_plan(const CmuFilter *s, const Cmu2d *draw,
                                         unsigned axis, CmuFilterPlan *plan)
{
    const unsigned required[] = {0x1200,0x1204,0x1208,0x120c,
                                 0x1228,0x122c,0x1230,0x1234,0x125c};
    const unsigned disabled[] = {0x126c,0x127c,0x1280,0x12bc,0x12d0,
                                 0x12d4,0x12d8,0x1300};
    if (!s || !draw || !plan) return CMU_2D_BAD_ACCESS;
    if (axis > 1 || draw->pe20) return CMU_2D_UNSUPPORTED;
    for (unsigned i = 0; i < sizeof required / sizeof required[0]; i++)
        if (!cmu_2d_has(draw, required[i])) return CMU_2D_BAD_COMMAND;
    for (unsigned i = 0; i < sizeof disabled / sizeof disabled[0]; i++)
        if (cmu_2d_reg(draw, disabled[i])) return CMU_2D_UNSUPPORTED;
    uint32_t sc = cmu_2d_reg(draw,0x120c), dc = cmu_2d_reg(draw,0x1234);
    if ((sc != 6 && sc != 0x06000006) ||
        (dc != 6 && dc != 0x80000006) ||
        cmu_2d_reg(draw,0x125c) != 0x0020cccc ||
        cmu_2d_reg(draw,0x1208) & ~0xffffu ||
        cmu_2d_reg(draw,0x1230) & ~0xffffu ||
        cmu_2d_reg(draw,0x12e8) != UINT32_MAX ||
        cmu_2d_reg(draw,0x12ec) != UINT32_MAX || s->reg[2])
        return CMU_2D_UNSUPPORTED;
    /* Inactive-axis factors may legitimately remain unwritten/stale. */
    if (!cmu_filter_has(s, axis)) return CMU_2D_BAD_COMMAND;
    for (unsigned i = 3; i < 9 + CMU_FILTER_KERNEL_WORDS; i++)
        if (!cmu_filter_has(s,i)) return CMU_2D_BAD_COMMAND;
    for (unsigned row = 0; row < 17; row++) {
        int32_t sum = 0;
        for (unsigned tap = 0; tap < 9; tap++) {
            unsigned index = row*9 + tap;
            uint32_t bits = (s->kernel[index/2] >> ((index%2)*16)) & 0xffff;
            sum += bits & 0x8000 ? (int32_t)bits - 65536 : (int32_t)bits;
        }
        if (sum != 16384) return CMU_2D_UNSUPPORTED;
    }
    /* Only153 halfwords are coefficients. Original5aec8 writes no final
     * padding halfword, while5b218 uploads all77 words; padding is inert.
     */
    uint32_t sl=s->reg[3]&0xffff, st=s->reg[3]>>16;
    uint32_t sr=s->reg[4]&0xffff, sbottom=s->reg[4]>>16;
    uint32_t dl=s->reg[7]&0xffff, dt=s->reg[7]>>16;
    uint32_t dr=s->reg[8]&0xffff, dbottom=s->reg[8]>>16;
    if (sl > 32767 || st > 32767 || sr > 32767 || sbottom > 32767 ||
        dl > 32767 || dt > 32767 || dr > 32767 || dbottom > 32767 ||
        sr <= sl || sbottom <= st || dr <= dl || dbottom <= dt)
        return CMU_2D_BAD_COMMAND;
    if ((s->reg[5]&0xffff) != 0x8000 || (s->reg[6]&0xffff) != 0x8000)
        return CMU_2D_UNSUPPORTED;
    uint32_t ox=s->reg[5]>>16, oy=s->reg[6]>>16;
    uint32_t sw=sr-sl, sh=sbottom-st, dw=dr-dl, dh=dbottom-dt;
    if (sw < 2 || sh < 2 || dw < 2 || dh < 2 ||
        sw > 32767 || sh > 32767 || dw > 32767 || dh > 32767)
        return CMU_2D_BAD_COMMAND;
    uint32_t expected=s->reg[axis];
    if (expected == 0x10000) {
        /* Original FilterBlitEx adds a relative destination subrect to both
         * source origin and target TL. The bbox/factor still describe the
         * full API rectangles; the emitted target window can be smaller.
         * Unit scale permits an exact sampled window with no FIR inference.
         */
        if (ox < sl || oy < st || (uint64_t)ox+dw > sr ||
            (uint64_t)oy+dh > sbottom) return CMU_2D_UNSUPPORTED;
    } else {
        /* Preserve the earlier bounded full-window scaling decoder. Cropped
         * scaling has no independently established sampling semantics.
         */
        if (ox != sl || oy != st ||
            (axis == 0 && sh != dh) || (axis == 1 && sw != dw))
            return CMU_2D_UNSUPPORTED;
        uint32_t source_extent=axis?sh:sw, target_extent=axis?dh:dw;
        expected=(uint32_t)(((uint64_t)(source_extent-1)<<16)/(target_extent-1));
        if (s->reg[axis] != expected) return CMU_2D_UNSUPPORTED;
    }
    uint64_t source_pixels=(uint64_t)sw*sh, target_pixels=(uint64_t)dw*dh;
    if (source_pixels > CMU_FILTER_MAX_PIXELS || target_pixels > CMU_FILTER_MAX_PIXELS)
        return CMU_2D_LIMIT;
    uint32_t sb=cmu_2d_reg(draw,0x1200), ss=cmu_2d_reg(draw,0x1204);
    uint32_t db=cmu_2d_reg(draw,0x1228), ds=cmu_2d_reg(draw,0x122c);
    uint64_t slo,shi,dlo,dhi;
    if (cmu_2d_reg(draw,0x1208) < sr || cmu_2d_reg(draw,0x1230) < dr ||
        !cmu_2d_span(sb,ss,4,sl,st,sw,sh,&slo,&shi) ||
        !cmu_2d_span(db,ds,4,dl,dt,dw,dh,&dlo,&dhi)) return CMU_2D_BAD_ACCESS;
    if (slo < dhi && dlo < shi) return CMU_2D_UNSUPPORTED;
    *plan = (CmuFilterPlan){.source=sb, .destination=db,
        .source_stride=ss, .destination_stride=ds,
        .source_left=sl, .source_top=st, .target_left=dl, .target_top=dt,
        .source_width=sw, .source_height=sh, .target_width=dw, .target_height=dh,
        .sample_left=ox, .sample_top=oy,
        .source_start=slo, .source_limit=shi, .target_start=dlo, .target_limit=dhi,
        .scale=expected, .axis=axis};
    return CMU_2D_OK;
}

/* GC320 TRM Rev1.0 section2.6 describes unit-factor FilterBlit as a copy.
 * Restrict further to all17 center-delta phases, so no FIR phase, boundary
 * extension, signed MAC or fractional rounding choice affects logical pixels.
 * This models final logical pixels, not hardware prefetch/cache/fault ordering.
 * RAM-only/no-alias pinning is the adapter's responsibility as for DRAW_2D.
 */
static inline Cmu2dResult cmu_filter_unit_copy(const CmuFilter *s, const Cmu2d *draw,
                                              unsigned axis, Cmu2dRead read,
                                              Cmu2dPrepare prepare,
                                              Cmu2dCommit commit, void *opaque)
{
    CmuFilterPlan plan;
    Cmu2dResult result=cmu_filter_plan(s,draw,axis,&plan);
    if (result != CMU_2D_OK) return result;
    if (!read || !prepare || !commit) return CMU_2D_BAD_ACCESS;
    if (plan.scale != 0x10000) return CMU_2D_UNSUPPORTED;
    for (unsigned index=0;index<153;index++) {
        uint32_t tap=(s->kernel[index/2]>>((index%2)*16))&0xffff;
        if (tap != (index%9==4 ? 16384u : 0u)) return CMU_2D_UNSUPPORTED;
    }
    /* Reuse transactional raw BLIT mechanics on LOCAL state. VR target-window
     * clipping differs from ordinary DRAW clipping; live register state stays
     * untouched and no guest DRAW packet is manufactured or submitted.
     */
    Cmu2d copy=*draw;
    uint32_t tl=plan.target_left | plan.target_top<<16;
    uint32_t br=(plan.target_left+plan.target_width) |
                (plan.target_top+plan.target_height)<<16;
    cmu_2d_state(&copy,0x1234,cmu_2d_reg(draw,0x1234)|0x2000);
    cmu_2d_state(&copy,0x1210,plan.sample_left | plan.sample_top<<16);
    cmu_2d_state(&copy,0x1260,tl);
    cmu_2d_state(&copy,0x1264,br);
    const uint32_t rectangle[2]={tl,br};
    return cmu_2d_draw(&copy,0x20000100,rectangle,2,read,prepare,commit,opaque);
}

/* APPROXIMATE separable FIR for the scaled plans, a separate opt-in. It is not
 * a hardware result. From the uploaded table (original 0x5aec8): row r holds
 * the taps for a sample r/32-1/2 pixel from the center of tap 4, so rows 0..16
 * serve the fractions 0..1/2 and the mirrored rows the rest. Assumptions: the
 * fraction is truncated to 1/32, samples outside the source box repeat its
 * edge, the sum is exact, halves round up and channels saturate to 0..255.
 */
static inline int32_t cmu_filter_tap(const CmuFilter *s, unsigned row, unsigned tap)
{
    unsigned index=row*9+tap;
    uint32_t bits=(s->kernel[index/2]>>((index%2)*16))&0xffff;
    return bits & 0x8000 ? (int32_t)bits-65536 : (int32_t)bits;
}
static inline bool cmu_filter_approx_pixel(const CmuFilter *s, const CmuFilterPlan *plan,
                                          uint32_t x, uint32_t y, Cmu2dRead read,
                                          void *opaque, uint32_t *value)
{
    /* The origin has the fraction 1/2 and, for these plans, no crop. */
    uint64_t position=0x8000+(uint64_t)(plan->axis?y:x)*plan->scale;
    int64_t center=(int64_t)(position>>16);
    int64_t last=(int64_t)(plan->axis?plan->source_height:plan->source_width)-1;
    unsigned phase=(unsigned)(position&0xffff)>>11;
    bool mirror=phase>16;
    int64_t sum[4]={0};
    if (mirror) phase=32-phase;
    for (unsigned tap=0;tap<9;tap++) {
        int32_t weight=cmu_filter_tap(s,phase,mirror?8-tap:tap);
        if (!weight) continue;
        int64_t at=center+(int64_t)tap-4;
        uint8_t pixel[4];
        at=at<0?0:at>last?last:at;
        uint64_t address=(uint64_t)plan->source+
            ((uint64_t)plan->source_top+(plan->axis?(uint64_t)at:y))*plan->source_stride+
            ((uint64_t)plan->source_left+(plan->axis?x:(uint64_t)at))*4;
        if (!read(opaque,(uint32_t)address,pixel,4)) return false;
        for (unsigned channel=0;channel<4;channel++) sum[channel]+=(int64_t)weight*pixel[channel];
    }
    *value=0;
    for (unsigned channel=0;channel<4;channel++) {
        int64_t rounded=sum[channel]<0?0:(sum[channel]+8192)>>14;
        *value|=(uint32_t)(rounded>255?255:rounded)<<(channel*8);
    }
    return true;
}
/* Source and target do not overlap (cmu_filter_plan), so the second pass reads
 * what the first one checked; no write happens before every access is checked.
 */
static inline Cmu2dResult cmu_filter_approx(const CmuFilter *s, const Cmu2d *draw,
                                           unsigned axis, Cmu2dRead read,
                                           Cmu2dPrepare prepare,
                                           Cmu2dCommit commit, void *opaque)
{
    CmuFilterPlan plan;
    Cmu2dResult result=cmu_filter_plan(s,draw,axis,&plan);
    if (result != CMU_2D_OK) return result;
    if (!read || !prepare || !commit) return CMU_2D_BAD_ACCESS;
    if (plan.scale == 0x10000) return CMU_2D_UNSUPPORTED;
    for (unsigned pass=0;pass<2;pass++)
        for (uint32_t y=0;y<plan.target_height;y++)
            for (uint32_t x=0;x<plan.target_width;x++) {
                Cmu2dWrite write={.bytes=4};
                write.address=(uint32_t)((uint64_t)plan.destination+
                    ((uint64_t)plan.target_top+y)*plan.destination_stride+
                    ((uint64_t)plan.target_left+x)*4);
                if (!cmu_filter_approx_pixel(s,&plan,x,y,read,opaque,&write.value) ||
                    (!pass && !prepare(opaque,write.address,4))) return CMU_2D_BAD_ACCESS;
                if (pass) commit(opaque,&write);
            }
    return CMU_2D_OK;
}
#endif
