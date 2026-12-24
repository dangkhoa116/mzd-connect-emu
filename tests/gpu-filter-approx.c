/* SPDX-License-Identifier: GPL-2.0-or-later
 * The approximate FIR against results worked out by hand: phase, mirror, edge,
 * rounding, saturation, both axes, and no write after any failed access.
 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/gpu-filter.h"

enum { BYTES=8192, SOURCE=0x100, TARGET=0x1000, STRIDE=64 };
typedef struct Memory {
    uint8_t bytes[BYTES];
    uint32_t deny_read, deny_prepare;
    unsigned commits;
} Memory;

static bool read_ram(void *opaque,uint32_t address,void *data,size_t size)
{
    Memory *m=opaque;
    assert((uint64_t)address+size<=BYTES);
    if (address==m->deny_read) return false;
    memcpy(data,m->bytes+address,size);
    return true;
}
static bool prepare_ram(void *opaque,uint32_t address,size_t size)
{
    Memory *m=opaque;
    return (uint64_t)address+size<=BYTES && address!=m->deny_prepare;
}
static void commit_ram(void *opaque,const Cmu2dWrite *write)
{
    Memory *m=opaque;
    for (unsigned i=0;i<4;i++) m->bytes[write->address+i]=(uint8_t)(write->value>>(i*8));
    m->commits++;
}
static void tap(CmuFilter *f,unsigned row,unsigned column,int value)
{
    unsigned index=row*9+column,shift=(index%2)*16;
    uint32_t word=f->kernel[index/2]&~(0xffffu<<shift);
    assert(cmu_filter_state(f,0x1800+(index/2)*4,word|(uint32_t)(value&0xffff)<<shift));
}
/* A 4-pixel line on `axis`, two equal lines wide, scaled to 5 pixels. */
static void setup(CmuFilter *f,Cmu2d *d,Memory *m,unsigned axis,const uint8_t line[4][4])
{
    const uint32_t state[][2]={{0x1200,SOURCE},{0x1204,STRIDE},{0x1208,8},{0x120c,6},
        {0x1228,TARGET},{0x122c,STRIDE},{0x1230,8},{0x1234,6},{0x125c,0x0020cccc},
        {0x12e8,UINT32_MAX},{0x12ec,UINT32_MAX}};
    cmu_filter_init(f);
    cmu_2d_init(d,false);
    memset(m,0,sizeof *m);
    memset(m->bytes,0xa7,sizeof m->bytes);
    for (unsigned i=0;i<sizeof state/sizeof state[0];i++)
        assert(cmu_2d_state(d,state[i][0],state[i][1]));
    /* Source box (1,1) with neighbors outside it that must not be read in. */
    for (unsigned at=0;at<4;at++)
        for (unsigned other=0;other<2;other++) {
            unsigned x=1+(axis?other:at),y=1+(axis?at:other);
            memcpy(m->bytes+SOURCE+y*STRIDE+x*4,line[at],4);
        }
    assert(cmu_filter_state(f,axis?0x1224:0x1220,0xc000)); /* floor((3<<16)/4) */
    assert(cmu_filter_state(f,0x1298,0x00010001));
    assert(cmu_filter_state(f,0x129c,axis?0x00050003:0x00030005));
    assert(cmu_filter_state(f,0x12a0,0x18000));
    assert(cmu_filter_state(f,0x12a4,0x18000));
    assert(cmu_filter_state(f,0x12a8,0));
    assert(cmu_filter_state(f,0x12ac,axis?0x00050002:0x00020005));
    for (unsigned word=0;word<77;word++) assert(cmu_filter_state(f,0x1800+word*4,0));
    for (unsigned row=0;row<17;row++) tap(f,row,4,16384);
    tap(f,0,3,8192);  tap(f,0,4,8192);   /* sample halfway */
    tap(f,8,3,4096);  tap(f,8,4,12288);  /* a quarter before the center */
    tap(f,16,3,-4096); tap(f,16,4,20480); /* on the center, sharpening */
}
int main(void)
{
    static const uint8_t line[4][4]={{0,10,255,7},{100,20,255,7},{201,0,255,7},{255,200,255,7}};
    /* Positions .5, 1.25, 2, 2.75, 3.5. */
    static const uint8_t expected[5][4]={
        {0,10,255,7},     /* its left neighbor is the edge itself */
        {75,18,255,7},    /* 75; 17.5 up */
        {151,10,255,7},   /* 150.5 up; 10 */
        {215,50,255,7},   /* mirrored: 214.5 up; 50 */
        {255,250,255,7}}; /* 268.5 saturates; 250 */
    CmuFilter f; Cmu2d d; Memory m;
    for (unsigned axis=0;axis<2;axis++) {
        setup(&f,&d,&m,axis,line);
        assert(cmu_filter_approx(&f,&d,axis,read_ram,prepare_ram,commit_ram,&m)==CMU_2D_OK);
        assert(m.commits==10);
        for (unsigned y=0;y<8;y++)
            for (unsigned x=0;x<8;x++) {
                unsigned at=axis?y:x,other=axis?x:y;
                static const uint8_t guard[4]={0xa7,0xa7,0xa7,0xa7};
                assert(!memcmp(m.bytes+TARGET+y*STRIDE+x*4,
                               at<5&&other<2?expected[at]:guard,4));
            }
        /* The last source and target pixels fail: nothing was written. */
        for (unsigned kind=0;kind<2;kind++) {
            setup(&f,&d,&m,axis,line);
            Memory before;
            if (kind) m.deny_prepare=axis?TARGET+4*STRIDE+4:TARGET+STRIDE+16;
            else m.deny_read=axis?SOURCE+4*STRIDE+8:SOURCE+2*STRIDE+16;
            before=m;
            assert(cmu_filter_approx(&f,&d,axis,read_ram,prepare_ram,commit_ram,&m)==CMU_2D_BAD_ACCESS);
            assert(!memcmp(&before,&m,sizeof m));
        }
    }
    /* Below zero, and the unit scale stays with the documented copy. */
    static const uint8_t dark[4][4]={{9,9,9,9},{9,9,9,9},{255,255,255,255},{0,0,0,0}};
    setup(&f,&d,&m,0,dark);
    assert(cmu_filter_approx(&f,&d,0,read_ram,prepare_ram,commit_ram,&m)==CMU_2D_OK);
    assert(m.bytes[TARGET+16]==0);
    assert(cmu_filter_state(&f,0x1220,0x10000));
    assert(cmu_filter_state(&f,0x12ac,0x00020004));
    assert(cmu_filter_approx(&f,&d,0,read_ram,prepare_ram,commit_ram,&m)==CMU_2D_UNSUPPORTED);
    puts("approximate FIR: phase, mirror, edge, rounding, saturation and failure checks passed");
    return 0;
}
