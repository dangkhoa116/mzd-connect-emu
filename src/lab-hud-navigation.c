/* SPDX-License-Identifier: MIT
 * Original Settings ExtConnect/ExtGet/ExtSet callbacks, as used by OEM UIA.
 * The getters are asynchronous callbacks, not pointers to output values.
 */
#include <dlfcn.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#ifndef HUD_SETTINGS_LIBRARY
#define HUD_SETTINGS_LIBRARY "libjcisettings_client.so"
#endif
#ifndef HUD_DBUS_LIBRARY
#define HUD_DBUS_LIBRARY "libjcidbus.so"
#endif
static atomic_int connection_status,nav_sequence,nav_value,variant_sequence,variant_value;
static void connected(int status){atomic_store(&connection_status,status);}
static void disconnected(int status){(void)status;atomic_store(&connection_status,-1);}
static void got_navigation(int16_t value){atomic_store(&nav_value,value);atomic_fetch_add(&nav_sequence,1);}
static void got_variant(uint8_t value){atomic_store(&variant_value,value);atomic_fetch_add(&variant_sequence,1);}
static void set_reply(int ignored){(void)ignored;}
static int wait_for(atomic_int *counter,int old,unsigned attempts){
    for(unsigned i=0;i<attempts;i++){
        if(atomic_load(counter)!=old)return 1;
        usleep(50000);
    }
    return 0;
}
static int wait_change(atomic_int *counter,int old){return wait_for(counter,old,100);}
int main(int argc,char **argv) {
    int variant_request=argc==2 && (!strcmp(argv[1],"variant0") || !strcmp(argv[1],"variant1") || !strcmp(argv[1],"variant2"));
    if(argc!=2 || (!variant_request && strcmp(argv[1],"status") && strcmp(argv[1],"on") && strcmp(argv[1],"off")))return 64;
    alarm(35);
    if(!dlopen(HUD_DBUS_LIBRARY,RTLD_NOW|RTLD_GLOBAL)){
        fprintf(stderr,"HUD_NAV_DBUS_LIBRARY %s\n",dlerror());return 1;
    }
    void *lib=dlopen(HUD_SETTINGS_LIBRARY,RTLD_NOW|RTLD_GLOBAL);
    if(!lib){fprintf(stderr,"HUD_NAV_LIBRARY %s\n",dlerror());return 1;}
    if(getenv("HUD_NAV_DEBUG")){
        void (*level)(int)=dlsym(RTLD_DEFAULT,"COMMON_Log_LevelSet");
        if(level)level(7);
    }
    typedef int (*connect_fn)(char *,void (*)(int),void (*)(int),void **);
    typedef int (*disconnect_fn)(void **);
    typedef int (*get_fn)(void *,void (*)(int16_t));
    typedef int (*get_u8_fn)(void *,void (*)(uint8_t));
    typedef int (*set_fn)(void *,int16_t,void (*)(int));
    typedef int (*set_u8_fn)(void *,uint8_t,void (*)(int));
    connect_fn connect_client=dlsym(lib,"BLM_SETTINGS_Client_ExtConnect");
    disconnect_fn disconnect_client=dlsym(lib,"BLM_SETTINGS_Client_ExtDisconnect");
    get_fn get_navigation=dlsym(lib,"SETTINGS_Client_ExtGet_NavigationSignal");
    set_fn set_navigation=dlsym(lib,"SETTINGS_Client_ExtSet_NavigationSignal");
    get_u8_fn get_variant=dlsym(lib,"SETTINGS_Client_ExtGet_Hud_Type");
    set_u8_fn set_variant=dlsym(lib,"SETTINGS_Client_ExtSet_Hud_Type");
    if(!connect_client || !disconnect_client || !get_navigation || !set_navigation || !get_variant || !set_variant)return 1;
    void *connection=NULL;
    int status=connect_client("com.jci.settings.hudemulator0",connected,disconnected,&connection),rc=1;
    if(status!=100 || !connection){fprintf(stderr,"HUD_NAV_CONNECT status=%d\n",status);return 1;}
    if(!wait_for(&connection_status,0,400) || atomic_load(&connection_status)!=100){
        fprintf(stderr,"HUD_NAV_CONNECTED callback=%d\n",atomic_load(&connection_status));goto done;
    }
    if(variant_request){
        int wanted=argv[1][7]-'0';
        status=set_variant(connection,(uint8_t)wanted,set_reply);
        if(status!=100)goto failure;
        int matched=0;
        for(unsigned i=0;i<5;i++){
            int before=atomic_load(&variant_sequence);
            status=get_variant(connection,got_variant);
            if(status!=100 || !wait_change(&variant_sequence,before))goto failure;
            if(atomic_load(&variant_value)==wanted){matched=1;break;}
            usleep(200000);
        }
        if(!matched)goto failure;
    }else if(strcmp(argv[1],"status")){
        int wanted=!strcmp(argv[1],"on")?1:2;
        status=set_navigation(connection,(int16_t)wanted,set_reply);
        if(status!=100)goto failure;
        int matched=0;
        for(unsigned i=0;i<5;i++){
            int before=atomic_load(&nav_sequence);
            status=get_navigation(connection,got_navigation);
            if(status!=100 || !wait_change(&nav_sequence,before))goto failure;
            if(atomic_load(&nav_value)==wanted){matched=1;break;}
            usleep(200000);
        }
        if(!matched)goto failure;
    }
    int before=atomic_load(&nav_sequence);
    status=get_navigation(connection,got_navigation);
    if(status!=100 || !wait_change(&nav_sequence,before))goto failure;
    before=atomic_load(&variant_sequence);
    status=get_variant(connection,got_variant);
    if(status!=100 || !wait_change(&variant_sequence,before))goto failure;
    int value=atomic_load(&nav_value),variant=atomic_load(&variant_value);
    if((value!=1 && value!=2) || variant<0 || variant>2)goto failure;
    printf("HUD_NAVIGATION_VALUE %d\nHUD_VARIANT_VALUE %d\n",value,variant);rc=0;goto done;
 failure:
    fprintf(stderr,"HUD_NAV_READBACK status=%d navigation=%d variant=%d\n",status,atomic_load(&nav_value),atomic_load(&variant_value));
 done:
    status=disconnect_client(&connection);
    if(status!=100){fprintf(stderr,"HUD_NAV_DISCONNECT status=%d\n",status);rc=1;}
    if(status==100 && !wait_for(&connection_status,100,100)){
        fprintf(stderr,"HUD_NAV_DISCONNECTED callback missing\n");rc=1;
    }
    /* The SDK frees connection resources on detached threads. Wait for the
     * original disconnect callback, then end this one-shot process without
     * racing SDK C++ static destructors against those detached threads. */
    fflush(NULL);alarm(0);_exit(rc);
}
