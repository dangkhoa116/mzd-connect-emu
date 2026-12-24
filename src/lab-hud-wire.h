/* SPDX-License-Identifier: GPL-2.0-only
 * Bounded capture of checksum-accepted output from original VIM/VBS.
 * Only HUD DE5E/DE5F payloads are retained. No physical HUD claim.
 */
#ifndef CMU_LAB_HUD_WIRE_H
#define CMU_LAB_HUD_WIRE_H
static void lab_hud_wire(int id,const uint8_t *p,unsigned size,long ms) {
    struct hud_row {unsigned sequence,id,size;long ms;uint8_t bytes[14];};
    static struct hud_row rows[128];static unsigned total;static long epoch;
    if(access("/tmp/lab-hud-client",X_OK)!=0 || id!=0x145 ||
       !((size==10 && p[0]==0xde && p[1]==0x5e) || (size==14 && p[0]==0xde && p[1]==0x5f)))return;
    struct hud_row *r=&rows[total%128];r->sequence=++total;r->id=(unsigned)id;r->size=size;r->ms=ms;memcpy(r->bytes,p,size);
    if(total==1)epoch=ms;
    FILE *f=fopen("/tmp/lab-hud-wire.json.new","w");if(!f)return;
    fprintf(f,"{\"schema\":1,\"source\":\"original-vim-vip\",\"epoch\":\"%ld:%ld\",\"events\":[",(long)getpid(),epoch);
    unsigned first=total>128?total-128:0;
    for(unsigned i=first;i<total;i++) {
        r=&rows[i%128];if(i!=first)fputc(',',f);
        fprintf(f,"{\"sequence\":%u,\"ms\":%ld,\"id\":%u,\"payload\":[",r->sequence,r->ms,r->id);
        for(unsigned j=0;j<r->size;j++)fprintf(f,"%s%u",j?",":"",r->bytes[j]);
        fputs("]}",f);
    }
    fputs("]}\n",f);if(fclose(f)==0)(void)rename("/tmp/lab-hud-wire.json.new","/tmp/lab-hud-wire.json");
}
#endif
