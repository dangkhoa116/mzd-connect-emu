/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../src/gpu-filter.h"

enum { RAM_BYTES=8192, SOURCE=0x100, TARGET=0x1000,
       SOURCE_STRIDE=64, TARGET_STRIDE=96, WIDTH=5, HEIGHT=3 };
typedef struct Memory {
    uint8_t bytes[RAM_BYTES];
    uint32_t deny_read, deny_prepare;
    unsigned reads, prepares, commits;
} Memory;

/* Literal ARGB words include transparent, almost transparent, intermediate,
 * and opaque pixels. The expected bytes never depend on the helper's plan.
 */
static const uint32_t pixels[HEIGHT][WIDTH] = {
    {0x00123456,0x01020304,0x7f98abcd,0xff00ff00,0x80402010},
    {0xffffffff,0x00000000,0x11223344,0xfedcba98,0x55010203},
    {0xdeadbeef,0x0200ff80,0x990000ff,0x7fffffff,0xff010203}
};
static void put32(uint8_t *p,uint32_t word)
{ for (unsigned i=0;i<4;i++) p[i]=(uint8_t)(word>>(i*8)); }
static bool read_ram(void *opaque,uint32_t address,void *data,size_t size)
{
    Memory *m=opaque;
    m->reads++;
    if ((uint64_t)address+size>RAM_BYTES ||
        (m->deny_read && address<=m->deny_read &&
         (uint64_t)address+size>m->deny_read)) return false;
    memcpy(data,m->bytes+address,size);
    return true;
}
static bool prepare_ram(void *opaque,uint32_t address,size_t size)
{
    Memory *m=opaque;
    m->prepares++;
    return (uint64_t)address+size<=RAM_BYTES &&
        !(m->deny_prepare && address<=m->deny_prepare &&
          (uint64_t)address+size>m->deny_prepare);
}
static void commit_ram(void *opaque,const Cmu2dWrite *write)
{
    Memory *m=opaque;
    assert(write->bytes==4 && (uint64_t)write->address+4<=RAM_BYTES);
    m->commits++;
    put32(m->bytes+write->address,write->value);
}
static void ds(Cmu2d *d,uint32_t address,uint32_t value)
{ assert(cmu_2d_state(d,address,value)); }
static void fs(CmuFilter *f,uint32_t address,uint32_t value)
{ assert(cmu_filter_state(f,address,value)); }
static void coefficient(CmuFilter *f,unsigned row,unsigned tap,uint16_t bits)
{
    unsigned index=row*9+tap,shift=(index%2)*16;
    uint32_t value=f->kernel[index/2];
    value=(value&~(0xffffu<<shift))|((uint32_t)bits<<shift);
    fs(f,0x1800+(index/2)*4,value);
}
static void setup(CmuFilter *f,Cmu2d *d,Memory *m,unsigned axis)
{
    cmu_filter_init(f);
    cmu_2d_init(d,false);
    memset(m,0,sizeof *m);
    memset(m->bytes,0xa7,sizeof m->bytes);
    for (unsigned y=0;y<HEIGHT;y++)
        for (unsigned x=0;x<WIDTH;x++)
            put32(m->bytes+SOURCE+(y+1)*SOURCE_STRIDE+(x+2)*4,pixels[y][x]);
    ds(d,0x1200,SOURCE); ds(d,0x1204,SOURCE_STRIDE);
    ds(d,0x1208,16); ds(d,0x120c,0x06000006);
    ds(d,0x1228,TARGET); ds(d,0x122c,TARGET_STRIDE);
    ds(d,0x1230,24); ds(d,0x1234,0x80000006);
    ds(d,0x125c,0x0020cccc);
    /* These ordinary DRAW values must neither clip VR work nor be changed
     * when the helper constructs its local copy state.
     */
    ds(d,0x1210,0x7fff7fff);
    ds(d,0x1260,0x00070007); ds(d,0x1264,0x00070007);
    fs(f,axis?0x1224:0x1220,0x10000);
    /* The inactive axis is deliberately stale and must not select scaling. */
    fs(f,axis?0x1220:0x1224,0x12345);
    fs(f,0x1298,0x00010002); fs(f,0x129c,0x00040007);
    fs(f,0x12a0,0x00028000); fs(f,0x12a4,0x00018000);
    fs(f,0x12a8,0x00020003); fs(f,0x12ac,0x00050008);
    for (unsigned word=0;word<77;word++) fs(f,0x1800+word*4,0);
    for (unsigned row=0;row<17;row++) coefficient(f,row,4,16384);
    /* Original generator leaves this padding halfword untouched. */
    fs(f,0x1930,f->kernel[76]|0xbeef0000u);
}
static void call(CmuFilter *f,Cmu2d *d,Memory *m,unsigned axis,Cmu2dResult result)
{
    CmuFilter old_filter=*f;
    Cmu2d old_draw=*d;
    uint8_t before[RAM_BYTES];
    memcpy(before,m->bytes,sizeof before);
    assert(cmu_filter_unit_copy(f,d,axis,read_ram,prepare_ram,commit_ram,m)==result);
    assert(!memcmp(f,&old_filter,sizeof *f));
    assert(!memcmp(d,&old_draw,sizeof *d));
    if (result!=CMU_2D_OK) {
        assert(m->commits==0);
        assert(!memcmp(m->bytes,before,sizeof before));
    }
}
static void success(unsigned axis,bool duplicate_format,bool walker_bit)
{
    CmuFilter f; Cmu2d d; Memory m;
    uint8_t expected[RAM_BYTES];
    setup(&f,&d,&m,axis);
    ds(&d,0x120c,duplicate_format?0x06000006:6);
    ds(&d,0x1234,walker_bit?0x80000006:6);
    memcpy(expected,m.bytes,sizeof expected);
    for (unsigned y=0;y<HEIGHT;y++)
        for (unsigned x=0;x<WIDTH;x++)
            put32(expected+TARGET+(y+2)*TARGET_STRIDE+(x+3)*4,pixels[y][x]);
    call(&f,&d,&m,axis,CMU_2D_OK);
    assert(m.reads==15 && m.prepares==15 && m.commits==15);
    /* Includes every source byte, target guard, row padding and untouched RAM. */
    assert(!memcmp(m.bytes,expected,sizeof expected));
}
static void crop_setup(CmuFilter *f,Cmu2d *d,Memory *m,unsigned axis,bool edge)
{
    setup(f,d,m,axis);
    /* 3x2 interior selection, or 2x2 touching source right/bottom edges. */
    fs(f,0x12a0,edge?0x00058000:0x00038000);
    fs(f,0x12a4,0x00028000);
    fs(f,0x12a8,0x00030004);
    fs(f,0x12ac,edge?0x00050006:0x00050007);
}
static void cropped(unsigned axis,bool edge)
{
    /* Independent literal selections from the source pattern. Target values
     * must come from integer sampling origin, not the source bounding-box TL.
     */
    static const uint32_t interior[2][3]={
        {0x00000000,0x11223344,0xfedcba98},
        {0x0200ff80,0x990000ff,0x7fffffff}
    };
    static const uint32_t boundary[2][2]={
        {0xfedcba98,0x55010203},
        {0x7fffffff,0xff010203}
    };
    CmuFilter f; Cmu2d d; Memory m; CmuFilterPlan p;
    uint8_t expected[RAM_BYTES];
    unsigned width=edge?2:3,count=width*2;
    crop_setup(&f,&d,&m,axis,edge);
    assert(cmu_filter_plan(&f,&d,axis,&p)==CMU_2D_OK);
    assert(p.source_left==2 && p.source_top==1);
    assert(p.source_width==5 && p.source_height==3);
    assert(p.sample_left==(edge?5u:3u) && p.sample_top==2);
    assert(p.target_left==4 && p.target_top==3);
    assert(p.target_width==width && p.target_height==2 && p.scale==0x10000);
    memcpy(expected,m.bytes,sizeof expected);
    for (unsigned y=0;y<2;y++)
        for (unsigned x=0;x<width;x++)
            put32(expected+TARGET+(y+3)*TARGET_STRIDE+(x+4)*4,
                  edge?boundary[y][x]:interior[y][x]);
    call(&f,&d,&m,axis,CMU_2D_OK);
    assert(m.reads==count && m.prepares==count && m.commits==count);
    assert(!memcmp(m.bytes,expected,sizeof expected));

    /* Reads/preparations outside the selected rectangle must not be needed. */
    crop_setup(&f,&d,&m,axis,edge);
    m.deny_read=0x148; /* Source bbox TL, outside both cropped selections. */
    m.deny_prepare=0x10cc; /* Destination from the old full-window case. */
    call(&f,&d,&m,axis,CMU_2D_OK);
    assert(m.reads==count && m.prepares==count && m.commits==count);
    assert(!memcmp(m.bytes,expected,sizeof expected));

    /* The failure is the final selected pixel, not the full bbox's last one. */
    crop_setup(&f,&d,&m,axis,edge);
    m.deny_read=edge?0x1d8:0x1d4;
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
    assert(m.reads==count && m.prepares==count);
    crop_setup(&f,&d,&m,axis,edge);
    m.deny_prepare=edge?0x1194:0x1198;
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
    assert(m.reads==count-1 && m.prepares==count);
}
static void crop_rejects(unsigned axis)
{
    CmuFilter f; Cmu2d d; Memory m;
    const uint32_t bad_origin[][2]={
        {0x12a0,0x00018000}, /* Integer X below source bbox. */
        {0x12a4,0x00008000}, /* Integer Y below source bbox. */
        {0x12a0,0x00058000}, /* 5+width3 exceeds right7. */
        {0x12a4,0x00038000}, /* 3+height2 exceeds bottom4. */
        {0x12a0,0x00038001}, /* X fraction must remain exactly half. */
        {0x12a4,0x00027fff}, /* Y fraction just below half. */
        {0x12a0,0xffff8000}, /* Large/signed integer cannot wrap into bbox. */
        {0x12a4,0xffff8000}
    };
    for (unsigned i=0;i<sizeof bad_origin/sizeof bad_origin[0];i++) {
        crop_setup(&f,&d,&m,axis,false);
        fs(&f,bad_origin[i][0],bad_origin[i][1]);
        call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);
        assert(!m.reads && !m.prepares);
    }
    crop_setup(&f,&d,&m,axis,false); fs(&f,0x12ac,0x00050005);
    call(&f,&d,&m,axis,CMU_2D_BAD_COMMAND); /* Width1 remains out of scope. */
    crop_setup(&f,&d,&m,axis,false); fs(&f,0x12ac,0x00040007);
    call(&f,&d,&m,axis,CMU_2D_BAD_COMMAND); /* Height1 remains out of scope. */
    crop_setup(&f,&d,&m,axis,false); ds(&d,0x1200,0xfffffffc);
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
    crop_setup(&f,&d,&m,axis,false); ds(&d,0x1228,0xfffffffc);
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
    crop_setup(&f,&d,&m,axis,false); ds(&d,0x1204,0xffffffe0);
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
}
static void rejects(unsigned axis)
{
    CmuFilter f; Cmu2d d; Memory m; CmuFilterPlan plan;
    setup(&f,&d,&m,axis);
    /* A valid, scaled delta-kernel plan is still outside unit-copy support. */
    fs(&f,0x12ac,axis?0x00070008:0x0005000c);
    fs(&f,axis?0x1224:0x1220,0x8000);
    assert(cmu_filter_plan(&f,&d,axis,&plan)==CMU_2D_OK);
    call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);

    /* Literal original K9 phase0, with the remaining phases left as delta.
     * Unit geometry alone must not authorize a general FIR table.
     */
    static const int16_t k9[]={-206,979,-2719,10138,10138,-2719,979,-206,0};
    setup(&f,&d,&m,axis);
    for (unsigned tap=0;tap<9;tap++) coefficient(&f,0,tap,(uint16_t)k9[tap]);
    assert(cmu_filter_plan(&f,&d,axis,&plan)==CMU_2D_OK);
    call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);

    /* One balanced, normalized but non-delta phase is enough to reject. */
    setup(&f,&d,&m,axis);
    coefficient(&f,8,3,1); coefficient(&f,8,4,16383);
    assert(cmu_filter_plan(&f,&d,axis,&plan)==CMU_2D_OK);
    call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);
    setup(&f,&d,&m,axis);
    f.written[1]&=~(UINT64_C(1)<<21); /* Last uploaded word missing. */
    call(&f,&d,&m,axis,CMU_2D_BAD_COMMAND);

    const uint32_t bad_draw[][2]={
        {0x120c,0x04000004}, /* Source format. */
        {0x1234,0x80000004}, /* Target format. */
        {0x126c,1},         /* Color source/pattern configuration. */
        {0x127c,1},         /* Alpha enable. */
        {0x1280,1},         /* Alpha mode. */
        {0x1300,1},         /* Color multiplication. */
        {0x12e8,0xfffffffe}, /* Dither pattern. */
        {0x12ec,0xfffffffe}, /* Other dither half. */
        {0x12d8,1}          /* YUV conversion control. */
    };
    for (unsigned i=0;i<sizeof bad_draw/sizeof bad_draw[0];i++) {
        setup(&f,&d,&m,axis);
        ds(&d,bad_draw[i][0],bad_draw[i][1]);
        call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);
        assert(!m.reads && !m.prepares);
    }
    setup(&f,&d,&m,axis); call(&f,&d,&m,2,CMU_2D_UNSUPPORTED);
    setup(&f,&d,&m,axis); fs(&f,0x12e4,0x2000);
    call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);
    const uint32_t bad_origin[][2]={{0x12a0,0x00028001},{0x12a4,0x00018001},
                                   {0x12a0,0x00038000}};
    for (unsigned i=0;i<sizeof bad_origin/sizeof bad_origin[0];i++) {
        setup(&f,&d,&m,axis); fs(&f,bad_origin[i][0],bad_origin[i][1]);
        call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);
    }
    setup(&f,&d,&m,axis); ds(&d,0x1228,SOURCE);
    call(&f,&d,&m,axis,CMU_2D_UNSUPPORTED);
    assert(!m.reads && !m.prepares);

    /* Failure on the final pixel happens after earlier reads/prepares but
     * must preserve the complete destination, source, guards and padding.
     */
    setup(&f,&d,&m,axis); m.deny_read=0x1d8;
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
    assert(m.reads==15 && m.prepares==15);
    setup(&f,&d,&m,axis); m.deny_prepare=0x119c;
    call(&f,&d,&m,axis,CMU_2D_BAD_ACCESS);
    assert(m.reads==14 && m.prepares==15);
}
int main(void)
{
    for (unsigned axis=0;axis<2;axis++) {
        for (unsigned format=0;format<2;format++)
            for (unsigned walker=0;walker<2;walker++) success(axis,format,walker);
        cropped(axis,false); cropped(axis,true); crop_rejects(axis);
        rejects(axis);
    }
    puts("gpu-filter-copy: literal ARGB unit copies, immutable state and atomic rejects passed");
    return 0;
}
