/* SPDX-License-Identifier: GPL-2.0-only
 * Explicit synthetic VIP application messages recovered from supplied 74.x
 * VIM and libjcimod_can/BCM/settings consumers. These are not physical CAN IDs.
 * Raw wheel values have deliberately no asserted real-world unit.
 */
#ifndef CMU_LAB_VIP_EVENTS_H
#define CMU_LAB_VIP_EVENTS_H
#include <stdint.h>
#include <string.h>
static int lab_vip_event(const char *name,int value,unsigned *id,uint8_t p[16],unsigned *size) {
    /* HEC carries a complete record. Preserve sibling fields across requests.
     * Explicit lab initial record: parking brake on, ignition byte1; zero
     * reverse/illumination/brightness/car-mode/engine-off/dimmer/driver bytes.
     * Nothing is sent implicitly at startup. */
    static uint8_t hec[11]={1,0,1,0,0,0,0,0,0,1,0};
    static uint8_t brake=0,gear=0;
    memset(p,0,16);
    /* The public DD61 selector dispatches HEC's full display record: mask
     * byte 1, a reserved byte, then 14 fields. Field 7 expands to u32 at
     * output offset 8 (HUDEquipStat). Zero sibling fields are explicit. */
    if(!strcmp(name,"hud_present") && value>=0 && value<=1) {
        *id=0x124;*size=16;p[0]=1;p[9]=value;return 1;
    }
    if ((!strcmp(name,"switch_enter") || !strcmp(name,"switch_back") || !strcmp(name,"switch_home")) && value>=0 && value<=1) {
        *id=!strcmp(name,"switch_enter") ? 0xab : !strcmp(name,"switch_back") ? 0xb3 : 0xb2;
        *size=1; p[0]=value; return 1;
    }
    if (!strcmp(name,"speed_raw") && value>=0 && value<=65535) {
        *id=0x100; *size=9; p[0]=1;
        for (int i=0;i<4;i++) {p[1+2*i]=value; p[2+2*i]=value>>8;}
        return 1;
    }
    /* Original VIM GPIO monitor: CAN_Day_Mode 0=night, 1=day.
     * Settings' AUTO consumer watches the real gpiolib edge notification. */
    if (!strcmp(name,"illumination") && value>=0 && value<=1) {
        *id=0xe0; *size=1; p[0]=value; return 1;
    }
    if ((!strcmp(name,"parking_brake") || !strcmp(name,"reverse")) && value>=0 && value<=1) {
        hec[!strcmp(name,"parking_brake") ? 2 : 1]=value;
        *id=0x118; *size=11; memcpy(p,hec,11); return 1;
    }
    if (!strcmp(name,"ignition_raw") && value>=0 && value<=255) {
        hec[9]=value; *id=0x118; *size=11; memcpy(p,hec,11); return 1;
    }
    if ((!strcmp(name,"brake_pedal") && value>=0 && value<=1) || (!strcmp(name,"gear_raw") && value>=0 && value<=255)) {
        if (!strcmp(name,"brake_pedal")) brake=value; else gear=value;
        *id=0x103; *size=3; p[0]=3; p[1]=brake; p[2]=gear; return 1;
    }
    if ((!strcmp(name,"encoder1_cw") || !strcmp(name,"encoder1_ccw") || !strcmp(name,"encoder2_cw") || !strcmp(name,"encoder2_ccw")) && value>=1 && value<=20) {
        *id=!strcmp(name,"encoder1_cw") ? 0x84 : !strcmp(name,"encoder1_ccw") ? 0x85 : !strcmp(name,"encoder2_cw") ? 0x86 : 0x87;
        *size=1; p[0]=value; return 1;
    }
    return 0;
}
#endif
