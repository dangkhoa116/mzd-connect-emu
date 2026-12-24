"""Real native client against an explicit OEM library ABI double, not firmware."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
DOUBLE=r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <unistd.h>
static int connected;
static void (*on_disconnect)(int);
static int16_t value=2;
static uint8_t variant;
struct job {int kind,value;void *callback;};
static void *deliver(void *arg){struct job *j=arg;usleep(j->kind==2?5500000:30000);if(j->kind==2)((void (*)(int))j->callback)(j->value);else if(j->kind)((void (*)(uint8_t))j->callback)((uint8_t)j->value);else ((void (*)(int16_t))j->callback)((int16_t)j->value);free(j);return NULL;}
static int queue(int kind,int v,void *cb){if(getenv("HUD_ABI_REJECT"))return 201;struct job *j=malloc(sizeof(*j));if(!j)abort();*j=(struct job){kind,v,cb};pthread_t t;if(pthread_create(&t,NULL,deliver,j))abort();pthread_detach(t);return 100;}
int BLM_SETTINGS_Client_ExtConnect(char *name,void (*ok)(int),void (*bad)(int),void **handle) {
 on_disconnect=bad;if(strcmp(name,"com.jci.settings.hudemulator0"))abort();connected=1;*handle=&connected;puts("ABI_CONNECT");if(getenv("HUD_ABI_SLOW_CONNECT"))return queue(2,100,(void *)ok);ok(100);return 100;
}
int BLM_SETTINGS_Client_ExtDisconnect(void **handle){if(!connected || *handle!=&connected)abort();connected=0;*handle=NULL;puts("ABI_DISCONNECT");on_disconnect(100);return 100;}
int SETTINGS_Client_ExtGet_NavigationSignal(void *c,void (*cb)(int16_t)){if(!connected || c!=&connected)abort();return queue(0,value,(void *)cb);}
int SETTINGS_Client_ExtSet_NavigationSignal(void *c,int16_t v,void (*cb)(int)){if(!connected || c!=&connected || !cb || (v!=1 && v!=2))abort();value=v;cb(100);return 100;}
int SETTINGS_Client_ExtGet_Hud_Type(void *c,void (*cb)(uint8_t)){if(!connected || c!=&connected)abort();return queue(1,variant,(void *)cb);}
int SETTINGS_Client_ExtSet_Hud_Type(void *c,uint8_t v,void (*cb)(int)){if(!connected || c!=&connected || !cb || v>2)abort();variant=v;cb(100);return 100;}
'''


@unittest.skipUnless(shutil.which('cc'),'C compiler required')
class NavigationClient(unittest.TestCase):
    def test_original_client_symbols_lifecycle_and_value_mapping(self):
        import os
        with tempfile.TemporaryDirectory(prefix='hud-nav-abi-') as folder:
            folder=Path(folder);source=folder/'double.c';source.write_text(DOUBLE)
            library=folder/'settings-double.so';binary=folder/'client'
            subprocess.run(['cc','-shared','-fPIC','-pthread','-Wall','-Wextra','-Werror',str(source),'-o',str(library)],check=True)
            subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',
                '-DHUD_SETTINGS_LIBRARY='+json.dumps(str(library)),
                '-DHUD_DBUS_LIBRARY='+json.dumps(str(library)),str(ROOT/'src/lab-hud-navigation.c'),'-ldl','-o',str(binary)],check=True)
            for op,value,variant in [('status',2,0),('on',1,0),('off',2,0),('variant2',2,2)]:
                run=subprocess.run([str(binary),op],capture_output=True,text=True,timeout=10,check=True)
                self.assertEqual(run.stdout.splitlines(),['ABI_CONNECT','HUD_NAVIGATION_VALUE '+str(value),'HUD_VARIANT_VALUE '+str(variant),'ABI_DISCONNECT'])
            slow=subprocess.run([str(binary),'status'],env=dict(os.environ,HUD_ABI_SLOW_CONNECT='1'),capture_output=True,text=True,timeout=12,check=True)
            self.assertIn('HUD_NAVIGATION_VALUE 2',slow.stdout)
            bad=subprocess.run([str(binary),'status'],env=dict(os.environ,HUD_ABI_REJECT='1'),capture_output=True,text=True,timeout=10)
            self.assertNotEqual(bad.returncode,0);self.assertNotIn('HUD_NAVIGATION_VALUE',bad.stdout)
            self.assertIn('status=201',bad.stderr);self.assertIn('ABI_DISCONNECT',bad.stdout)
            invalid=subprocess.run([str(binary),'on;reboot'],capture_output=True,text=True,timeout=10)
            self.assertEqual(invalid.returncode,64);self.assertEqual(invalid.stdout,'')


if __name__=='__main__':unittest.main()
