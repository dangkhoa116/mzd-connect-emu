/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/gpu-filter.h"

enum { SOURCE=0x1000, DEST=0x50000 };
static void ds(Cmu2d *d,uint32_t address,uint32_t value)
{ assert(cmu_2d_state(d,address,value)); }
static void fs(CmuFilter *f,uint32_t address,uint32_t value)
{ assert(cmu_filter_state(f,address,value)); }
static const int16_t kernel[17][9]={
    {-206,979,-2719,10138,10138,-2719,979,-206,0},
    {-190,940,-2623,9465,10798,-2793,1009,-222,0},
    {-172,894,-2505,8779,11436,-2842,1029,-235,0},
    {-153,841,-2370,8085,12050,-2863,1039,-245,0},
    {-135,783,-2218,7387,12637,-2855,1038,-253,0},
    {-116,720,-2053,6689,13192,-2816,1025,-257,0},
    {-98,654,-1877,5994,13714,-2744,999,-258,0},
    {-81,585,-1692,5307,14196,-2637,960,-254,0},
    {-65,515,-1501,4631,14637,-2495,908,-246,0},
    {-50,444,-1306,3969,15034,-2316,842,-233,0},
    {-37,374,-1109,3326,15384,-2099,761,-216,0},
    {-25,304,-913,2703,15685,-1844,667,-193,0},
    {-16,237,-719,2105,15934,-1551,559,-165,0},
    {-9,172,-528,1532,16129,-1219,438,-131,0},
    {-4,111,-344,989,16270,-850,304,-92,0},
    {-1,53,-167,478,16355,-443,157,-48,0},
    {0,0,0,0,16384,0,0,0,0}
};
static void setup(CmuFilter *f,Cmu2d *d,unsigned axis)
{
    cmu_filter_init(f);
    cmu_2d_init(d,false);
    ds(d,0x1200,SOURCE); ds(d,0x1204,axis?1024:256);
    ds(d,0x1208,axis?256:64); ds(d,0x120c,0x06000006);
    ds(d,0x1228,DEST); ds(d,0x122c,axis?256:1024);
    ds(d,0x1230,axis?64:256); ds(d,0x1234,0x80000006);
    ds(d,0x125c,0x0020cccc);
    ds(d,0x12d8,0xfffff6ff); ds(d,0x12d8,0xfffff664);
    fs(f,axis?0x1224:0x1220,axis?0x7bde:0x7efd);
    fs(f,0x12e4,0xfffffff4);
    fs(f,0x1298,0); fs(f,0x129c,axis?0x00100040:0x00200040);
    fs(f,0x12a0,0x8000); fs(f,0x12a4,0x8000);
    fs(f,0x12a8,0); fs(f,0x12ac,axis?0x00200040:0x00200080);
    for (unsigned word=0;word<77;word++) {
        unsigned index=word*2;
        uint32_t low=(uint16_t)kernel[index/9][index%9];
        uint32_t high=index+1<153?(uint16_t)kernel[(index+1)/9][(index+1)%9]:0;
        fs(f,0x1800+word*4,low|(high<<16));
    }
}
static void success(unsigned axis)
{
    CmuFilter f; Cmu2d d; CmuFilterPlan p;
    setup(&f,&d,axis);
    assert(cmu_filter_plan(&f,&d,axis,&p)==CMU_2D_OK);
    assert(p.source==SOURCE && p.destination==DEST && p.axis==axis);
    assert(p.source_width==64 && p.source_height==(axis?16:32));
    assert(p.target_width==(axis?64:128) && p.target_height==32);
    assert(p.source_stride==(axis?1024:256));
    assert(p.destination_stride==(axis?256:1024));
    assert(p.scale==(axis?0x7bdeu:0x7efdu));
}
static void reject(CmuFilter *f,Cmu2d *d,unsigned axis,Cmu2dResult result)
{
    CmuFilterPlan p,old;
    memset(&p,0xa5,sizeof p); old=p;
    assert(cmu_filter_plan(f,d,axis,&p)==result);
    assert(memcmp(&p,&old,sizeof p)==0);
}
int main(void)
{
    CmuFilter f; Cmu2d d;
    success(0); success(1);
    setup(&f,&d,1); reject(&f,&d,2,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); d.pe20=true; reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); d.written[0]&=~UINT64_C(1); reject(&f,&d,1,CMU_2D_BAD_COMMAND);
    setup(&f,&d,1); f.written[1]&=~(UINT64_C(1)<<21); reject(&f,&d,1,CMU_2D_BAD_COMMAND);
    setup(&f,&d,1); f.kernel[0]^=1; reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); f.kernel[76]|=0xa5a5u<<16;
    CmuFilterPlan padded;
    assert(cmu_filter_plan(&f,&d,1,&padded)==CMU_2D_OK);
    setup(&f,&d,1); fs(&f,0x12e4,0xfffff8ff); reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); fs(&f,0x1224,0x7bdf); reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); fs(&f,0x12a0,0); reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); ds(&d,0x127c,1); reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); ds(&d,0x1234,0x80000004); reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); ds(&d,0x1228,SOURCE); reject(&f,&d,1,CMU_2D_UNSUPPORTED);
    setup(&f,&d,1); ds(&d,0x122c,0); reject(&f,&d,1,CMU_2D_BAD_ACCESS);
    setup(&f,&d,1); fs(&f,0x129c,0x10000040); fs(&f,0x12ac,0x10000040); fs(&f,0x1224,0x10000); reject(&f,&d,1,CMU_2D_LIMIT);
    setup(&f,&d,1); fs(&f,0x129c,0x00010040); reject(&f,&d,1,CMU_2D_BAD_COMMAND);
    setup(&f,&d,1); CmuFilter old=f;
    assert(!cmu_filter_state(&f,0x1294,1));
    assert(!cmu_filter_state(&f,0x1801,0));
    assert(!cmu_filter_state(&f,0x1934,0));
    assert(memcmp(&f,&old,sizeof f)==0);
    puts("gpu-filter: bounded VR state/kernel/plan decode passed; general FIR unsupported");
    return 0;
}
