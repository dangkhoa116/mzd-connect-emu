/* SPDX-License-Identifier: MIT
 * Whitelisted synthetic guidance through supplied OEM ARM libraries.
 * Queue/callback success is not physical HUD delivery.
 */
#include <dlfcn.h>
#include <stddef.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
struct display {uint32_t icon;uint16_t distance;uint8_t unit;uint16_t limit;uint8_t speed_unit,sync;};
struct text {const char *road;uint8_t sync;};
_Static_assert(sizeof(struct display)==12 && offsetof(struct display,limit)==8,"OEM ARM display ABI");
static atomic_int replies,failures;
static void error_cb(void *c,void *user){(void)c;(void)user;puts("HUD_CLIENT_CONNECTION_ERROR");}
static void result_cb(void *c,uint8_t result,void *user){(void)c;(void)user;printf("HUD_CLIENT_OEM_REPLY result=%u\n",result);if(result!=100)atomic_fetch_add(&failures,1);atomic_fetch_add(&replies,1);}
static void status_cb(void *c,uint8_t result,void *user){(void)c;(void)user;printf("HUD_CLIENT_OEM_STATUS value=%u\n",result);atomic_fetch_add(&replies,1);}
int main(int argc,char **argv) {
    if(argc!=2)return 64;
    unsigned icon=3,distance=1500,unit=1,limit=60,sync=1;const char *road="EMU HUD TEST";
    int send_display=1,send_text=1;
    if(!strcmp(argv[1],"left")){icon=2;sync=2;}
    else if(!strcmp(argv[1],"right")){}
    else if(!strcmp(argv[1],"clear")){icon=distance=unit=limit=0;road=" ";sync=3;}
    else if(!strcmp(argv[1],"sign")){icon=distance=0;unit=1;limit=60;road="EMU SIGN ONLY";sync=5;}
    else if(!strcmp(argv[1],"display_only")){distance=2500;limit=80;send_text=0;}
    else if(!strcmp(argv[1],"text_only")){road="EMU ROAD UPDATE";send_display=0;}
    else if(!strcmp(argv[1],"partial")){icon=2;distance=3000;sync=2;send_text=0;}
    else if(!strcmp(argv[1],"destination")){icon=8;distance=limit=0;road="DESTINATION";sync=4;}
    else if(!strcmp(argv[1],"uturn_left")){icon=13;road="U TURN LEFT";sync=2;}
    else if(!strcmp(argv[1],"uturn_right")){icon=10;road="U TURN RIGHT";sync=7;}
    else if(!strcmp(argv[1],"straight")){icon=1;sync=6;}
    else if(!strcmp(argv[1],"long")){road="Duong Nguyen Van Linh dai hon hai muoi mot ky tu";sync=4;distance=15;unit=3;}
    else if(!strcmp(argv[1],"mismatch")){sync=5;}
    else if(!strcmp(argv[1],"unicode")){road="Đường \"A\" \\ B";sync=6;}
    else if(!strcmp(argv[1],"roundabout")){icon=40;sync=7;}
    else if(!strcmp(argv[1],"invalid_sync")){sync=5;}
    else if(strcmp(argv[1],"status"))return 64;
    setvbuf(stdout,NULL,_IOLBF,0);
    void *db=dlopen("libjcidbus.so",RTLD_NOW|RTLD_GLOBAL),*nav=dlopen("libjcivbsnaviclient.so",RTLD_NOW|RTLD_GLOBAL);
    if(!db || !nav){fprintf(stderr,"HUD_CLIENT_LIBRARY_MISSING %s\n",dlerror());return 1;}
#define RESOLVE(handle,type,name) type name=dlsym(handle,#name);if(!name)return 1
    typedef void *(*create_fn)(void *,int);
    typedef int (*connect_fn)(void *,const char *,int,void *);
    typedef int (*start_fn)(void *);
    typedef void (*stop_fn)(void *);
    typedef int (*send_fn)(void *,void *,void *,void *,void *);
    typedef int (*status_fn)(void *,void *,void *);
    RESOLVE(db,create_fn,JCIDBUS_conn_create);RESOLVE(db,connect_fn,JCIDBUS_conn_connect);
    RESOLVE(db,start_fn,JCIDBUS_worker_start);RESOLVE(db,stop_fn,JCIDBUS_worker_stop);
    RESOLVE(db,stop_fn,JCIDBUS_conn_disconnect);RESOLVE(db,stop_fn,JCIDBUS_conn_free);
    RESOLVE(nav,send_fn,VBS_NAVI_SetHUDDisplayMsgReq);RESOLVE(nav,send_fn,VBS_NAVI_TMC_SetHUD_Display_Msg2);
    RESOLVE(nav,status_fn,VBS_NAVI_GetHUDStatus);
    void *conn=JCIDBUS_conn_create(error_cb,0);if(!conn)return 1;
    if(!JCIDBUS_conn_connect(conn,"com.jci.emu.hudprobe",0,NULL)){JCIDBUS_conn_free(conn);return 1;}
    JCIDBUS_worker_start(conn);
    int rc=0,expected=2;
    if(!strcmp(argv[1],"status")){expected=1;rc=VBS_NAVI_GetHUDStatus(conn,status_cb,NULL);}
    else {
        struct display d={icon,distance,unit,limit,limit?1:0,sync};
        struct text t={road,!strcmp(argv[1],"mismatch")?6:!strcmp(argv[1],"invalid_sync")?8:sync};
        expected=send_display+send_text;
        if(send_display)rc=VBS_NAVI_SetHUDDisplayMsgReq(conn,&d,NULL,result_cb,NULL);
        if(!rc && send_text)rc=VBS_NAVI_TMC_SetHUD_Display_Msg2(conn,&t,NULL,result_cb,NULL);
    }
    printf("HUD_CLIENT_QUEUED case=%s result=%d synthetic=true\n",argv[1],rc);
    for(unsigned i=0;i<50 && atomic_load(&replies)<expected;i++)usleep(100000);
    JCIDBUS_worker_stop(conn);JCIDBUS_conn_disconnect(conn);JCIDBUS_conn_free(conn);
    printf("HUD_CLIENT_FINISHED callbacks=%d expected=%d failures=%d\n",atomic_load(&replies),expected,atomic_load(&failures));
    return rc || atomic_load(&replies)!=expected || atomic_load(&failures);
}
