/* SPDX-License-Identifier: GPL-2.0-or-later
 * Coefficient research oracle for pinned original libGAL only.
 * Run with check-libgal-kernels.py: it validates the complete library SHA
 * before any internal function call. This is not a GPU pixel oracle.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <math.h>
#include <stddef.h>
_Static_assert(sizeof(void*) == 4, "ARM32 only");
typedef struct Cache { uint32_t unused; uint8_t kernel, pad[3]; uint32_t key, dirty; void *data; } Cache;
_Static_assert(sizeof(Cache)==20 && offsetof(Cache,kernel)==4 &&
               offsetof(Cache,key)==8 && offsetof(Cache,dirty)==12 &&
               offsetof(Cache,data)==16, "Original ARM32 kernel cache ABI");
typedef int (*Generator)(unsigned,unsigned,unsigned,Cache*);
static void model(unsigned k, unsigned src, unsigned dst, int16_t *out) {
    unsigned radius=k/2, pad=(9-k)/2;
    float scale=(float)dst/(float)src;
    float phase=0.5f;
    if(scale>1.0f) scale=1.0f;
    for(unsigned row=0;row<17;row++) {
        float weights[9], sum=0.0f;
        uint16_t isum=0;
        for(unsigned j=0;j<9;j++) {
            int tap=(int)j-(int)pad;
            float value=0.0f;
            if(tap>=0 && tap<(int)k) {
                if(k==1) value=1.0f;
                else {
                    float x=(float)(tap-(int)radius);
                    x=x+phase;
                    x=x*scale;
                    if(x==0.0f) value=1.0f;
                    else if(x>=-(float)radius && x<=(float)radius) {
                        float px=x*0x1.921fb6p+1f;
                        float pr=px/(float)radius;
                        float a=sinf(px)/px;
                        float b=sinf(pr)/pr;
                        value=a*b;
                    }
                }
            }
            weights[j]=value;
            sum=sum+value;
        }
        for(unsigned j=0;j<9;j++) {
            float v=weights[j]/sum;
            int c=v==0.0f?0:v>=1.0f?16384:v<=-1.0f?-16384:(int)(v*16384.0f);
            out[row*9+j]=(int16_t)c;
            isum=(uint16_t)(isum+(uint16_t)c);
        }
        int residual=(int16_t)(uint16_t)(16384-isum);
        int n=residual<0?-residual:residual;
        int sign=residual<0?-1:1;
        int start=(9-n)/2;
        if(start<0 || start+n>9) {fprintf(stderr,"unexpected residual %d\n",residual);_exit(90);}
        for(int j=start;j<start+n;j++) out[row*9+j]=(int16_t)(out[row*9+j]+sign);
        phase=phase-0.03125f;
    }
}
int main(int argc,char **argv) {
    const char *mode=argc>1?argv[1]:"--compare";
    const char *path=argc>2?argv[2]:"/usr/lib/libGAL-wl.so";
    int original=!strcmp(mode,"--original"), reconstruct=!strcmp(mode,"--reconstruct");
    if(!original && !reconstruct && strcmp(mode,"--compare")) {
        fprintf(stderr,"usage: %s [--compare|--original|--reconstruct] [libGAL]\n",argv[0]);
        return 1;
    }
    Generator generate=NULL;
    if(!reconstruct) {
        void *lib=dlopen(path,RTLD_LAZY|RTLD_LOCAL);
        if(!lib){fprintf(stderr,"dlopen: %s\n",dlerror());return 2;}
        void *symbol=dlsym(lib,"gco2D_Construct");
        Dl_info info;
        if(!symbol || !dladdr(symbol,&info)){fprintf(stderr,"cannot resolve base\n");return 3;}
        const uint32_t fingerprint[]={0xe59fc340,0xe92d4ff0,0xe1a08003,0xed2d8b0c,
                                      0xe3a07000,0xe08fc00c,0xe24dd034,0xe1a0300c};
        const void *entry=(const void*)((uintptr_t)info.dli_fbase+0x5aec8);
        if(memcmp(entry,fingerprint,sizeof fingerprint)) {
            fprintf(stderr,"original function fingerprint mismatch\n");return 5;
        }
        generate=(Generator)(uintptr_t)entry;
    }
    const unsigned sizes[][2]={{64,128},{16,32},{128,64},{32,16},{5,3},{3,5},
        {17,7},{7,17},{9,9},{1,9},{9,1},{8,12},{4,6},{12,8},{6,4},{8,8},{4,4}};
    unsigned mismatches=0;
    for(unsigned k=1;k<=9;k+=2) for(unsigned i=0;i<sizeof sizes/sizeof sizes[0];i++) {
        uint32_t data[78];
        int16_t expected[153];
        memset(data,0xa5,sizeof data);
        Cache cache={.data=data};
        unsigned src=sizes[i][0],dst=sizes[i][1];
        int status=0;
        if(!reconstruct) status=generate(k,src,dst,&cache);
        int16_t *actual=(int16_t*)((char*)data+4);
        if(reconstruct) model(k,src,dst,actual);
        else if(!original) model(k,src,dst,expected);
        unsigned different=0;
        if(!original && !reconstruct)
            for(unsigned n=0;n<153;n++) if(actual[n]!=expected[n])different++;
        mismatches+=different;
        if(status || ((uint16_t*)data)[155]!=0xa5a5 || data[0]!=0xa5a5a5a5)mismatches++;
        printf("{\"mode\":\"%s\",\"kernel\":%u,\"src\":%u,\"dst\":%u,\"status\":%d,\"key\":%u,\"dirty\":%u,\"padding\":%u,\"different\":%u,\"rows\":[",mode,k,src,dst,status,cache.key,cache.dirty,(unsigned)((uint16_t*)data)[155],different);
        for(unsigned row=0;row<17;row++) {
            printf("%s[",row?",":"");
            for(unsigned j=0;j<9;j++)printf("%s%d",j?",":"",actual[row*9+j]);
            printf("]");
        }
        printf("]}\n");
    }
    if(!reconstruct) {
    /* Endpoint-key collisions: raw dst/src scale is not part of the key. */
    const unsigned collisions[][4]={{3,2,5,3},{4,3,7,5}};
    for(unsigned pair=0;pair<sizeof collisions/sizeof collisions[0];pair++) {
    uint32_t data[78], fresh[78];
    int16_t saved[153];
    memset(data,0xa5,sizeof data); memset(fresh,0xa5,sizeof fresh);
    Cache c={.data=data}, f={.data=fresh};
    const unsigned *dims=collisions[pair];
    int ca=generate(9,dims[0],dims[1],&c);
    memcpy(saved,(char*)data+4,sizeof saved);
    c.dirty=0;
    int cb=generate(9,dims[2],dims[3],&c);
    int cf=generate(9,dims[2],dims[3],&f);
    unsigned changed=0;
    for(unsigned n=0;n<153;n++) if(((int16_t*)((char*)fresh+4))[n]!=saved[n])changed++;
    int reused=!memcmp(saved,(char*)data+4,sizeof saved);
    fprintf(stderr,"cache-collision %u->%u then %u->%u first-status=%d second-status=%d fresh-status=%d key=%u fresh-key=%u dirty=%u reused=%d fresh-differences=%u\n",dims[0],dims[1],dims[2],dims[3],ca,cb,cf,c.key,f.key,c.dirty,reused,changed);
    if(ca || cb || cf || c.key!=f.key || c.dirty || !reused || !changed)mismatches++;
    }
    }
    fflush(stdout);
    _exit(mismatches?4:0);
}
