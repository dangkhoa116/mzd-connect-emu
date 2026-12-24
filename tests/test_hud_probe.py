"""Whitelisted C probe argument -> OEM ABI calls against a synthetic backend."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE=r'''
#include <dlfcn.h>
#include <assert.h>
#include <string.h>
static void *fake_open(const char *,int);
static void *fake_sym(void *,const char *);
#define dlopen fake_open
#define dlsym fake_sym
#define main probe_main
#include "lab-hud-client.c"
#undef main
#undef dlopen
#undef dlsym
static int sent;
static void *fake_open(const char *name,int flags){(void)name;(void)flags;return (void *)1;}
static void *create(void *cb,int reserved){(void)cb;(void)reserved;return (void *)1;}
static int connect_bus(void *c,const char *n,int b,void *u){(void)c;(void)n;(void)b;(void)u;return 1;}
static int start(void *c){(void)c;return 1;}
static void stop(void *c){(void)c;}
static int send_display(void *c,void *raw,void *unused,void *cb,void *user){
    struct display *d=raw;(void)unused;
    assert(d->icon==0 && d->distance==0 && d->unit==1);
    assert(d->limit==60 && d->speed_unit==1 && d->sync==5);sent++;
    ((void (*)(void *,uint8_t,void *))cb)(c,100,user);return 0;
}
static int send_text(void *c,void *raw,void *unused,void *cb,void *user){
    struct text *t=raw;(void)unused;assert(!strcmp(t->road,"EMU SIGN ONLY") && t->sync==5);sent++;
    ((void (*)(void *,uint8_t,void *))cb)(c,100,user);return 0;
}
static int status(void *c,void *cb,void *u){(void)c;(void)cb;(void)u;return 0;}
static void *fake_sym(void *handle,const char *name){
    (void)handle;
    if(!strcmp(name,"JCIDBUS_conn_create"))return (void *)create;
    if(!strcmp(name,"JCIDBUS_conn_connect"))return (void *)connect_bus;
    if(!strcmp(name,"JCIDBUS_worker_start"))return (void *)start;
    if(!strcmp(name,"JCIDBUS_worker_stop") || !strcmp(name,"JCIDBUS_conn_disconnect") || !strcmp(name,"JCIDBUS_conn_free"))return (void *)stop;
    if(!strcmp(name,"VBS_NAVI_SetHUDDisplayMsgReq"))return (void *)send_display;
    if(!strcmp(name,"VBS_NAVI_TMC_SetHUD_Display_Msg2"))return (void *)send_text;
    if(!strcmp(name,"VBS_NAVI_GetHUDStatus"))return (void *)status;
    return 0;
}
int main(void){char *args[]={"hud-client","sign",0};int rc=probe_main(2,args);assert(sent==2);return rc;}
'''


class ProbeTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('gcc'),'gcc required')
    def test_sign_case_sends_paired_sign_only_fields_and_accepts_both_callbacks(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'probe.c';source.write_text(SOURCE)
            binary=Path(folder)/'probe'
            subprocess.run(['gcc','-std=gnu11','-Wall','-Wextra','-Werror','-fsanitize=undefined',
                            '-fno-sanitize-recover=all','-I',str(ROOT/'src'),str(source),'-ldl',
                            '-o',str(binary)],check=True)
            run=subprocess.run([str(binary)],capture_output=True,text=True,timeout=10,check=True)
            self.assertIn('case=sign',run.stdout)
            self.assertIn('callbacks=2 expected=2 failures=0',run.stdout)


if __name__=='__main__':unittest.main()
