/* SPDX-License-Identifier: MIT
 * Fixed LVDS lab controls. Completion means applied compositor mode, not
 * physical ACC, CPU suspend or a claim that the restored HMI is correct.
 */
#include <dbus/dbus.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
static void require(int ok,const char *why) {if(!ok){fprintf(stderr,"LVDS: %s\n",why);exit(1);}}
int main(int argc,char **argv) {
    if(argc!=2 || (strcmp(argv[1],"normal") && strcmp(argv[1],"blank") && strcmp(argv[1],"status")))return 64;
    const char *address=getenv("JCI_HMI_BUS");
    if(!address)address="unix:path=/tmp/dbus_hmi_socket";
    DBusError error=DBUS_ERROR_INIT;
    DBusConnection *bus=dbus_connection_open_private(address,&error);
    require(bus && dbus_bus_register(bus,&error),error.message ? error.message : "bus registration");
    dbus_bus_add_match(bus,"type='signal',interface='com.jci.lvds'",&error);
    dbus_connection_flush(bus);
    int status=!strcmp(argv[1],"status");
    const char *method=status ? "GetDisplayStatus" : !strcmp(argv[1],"blank") ? "SetSleepMode" : "SetNormalMode";
    const char *signal=status ? "DisplayStatus" : !strcmp(argv[1],"blank") ? "SleepModeResp" : "NormalModeResp";
    DBusMessage *call=dbus_message_new_method_call("com.jci.lvds","/com/jci/lvds","com.jci.lvds",method);
    dbus_uint32_t id=8,action=0; unsigned char byte=0;
    if(status)require(dbus_message_append_args(call,DBUS_TYPE_UINT32,&id,DBUS_TYPE_INVALID),"status arguments");
    else {
        DBusMessageIter top,part;dbus_message_iter_init_append(call,&top);
        require(dbus_message_iter_open_container(&top,DBUS_TYPE_STRUCT,NULL,&part),"open record");
        require(dbus_message_iter_append_basic(&part,DBUS_TYPE_UINT32,&id) &&
            dbus_message_iter_append_basic(&part,DBUS_TYPE_UINT32,&action) &&
            dbus_message_iter_append_basic(&part,DBUS_TYPE_BYTE,&byte) &&
            dbus_message_iter_append_basic(&part,DBUS_TYPE_BYTE,&byte) &&
            dbus_message_iter_close_container(&top,&part),"mode arguments");
    }
    DBusMessage *reply=dbus_connection_send_with_reply_and_block(bus,call,3000,&error);
    require(reply!=NULL,error.message ? error.message : "method reply");
    require(dbus_message_has_signature(reply,status ? "u" : "s"),"reply signature");
    dbus_message_unref(reply);dbus_message_unref(call);
    for(int i=0;i<40;i++) {
        dbus_connection_read_write(bus,100);DBusMessage *m;
        while((m=dbus_connection_pop_message(bus))) {
            if(dbus_message_is_signal(m,"com.jci.lvds",signal)) {
                if(status) {
                    require(dbus_message_has_signature(m,"(ay)"),"status signature");
                    DBusMessageIter top,record,array;unsigned char *bytes;int n;
                    dbus_message_iter_init(m,&top);dbus_message_iter_recurse(&top,&record);dbus_message_iter_recurse(&record,&array);
                    dbus_message_iter_get_fixed_array(&array,&bytes,&n);
                    require(n==17 && (bytes[6]==1 || bytes[6]==2),"status payload");
                    printf("DISPLAY_APPLIED %s\n",bytes[6]==1 ? "blank" : "normal");
                } else {
                    dbus_int16_t value=0;
                    require(dbus_message_get_args(m,NULL,DBUS_TYPE_INT16,&value,DBUS_TYPE_INVALID) && value==1,"mode completion");
                    printf("DISPLAY_APPLIED %s\n",argv[1]);
                }
                dbus_message_unref(m);dbus_connection_close(bus);dbus_connection_unref(bus);return 0;
            }
            dbus_message_unref(m);
        }
    }
    require(0,"completion timeout");return 1;
}
