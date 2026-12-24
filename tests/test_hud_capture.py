"""Host C boundary checks; synthetic packets, not native firmware evidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
SOURCE=r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static const char *directory;
static void path(char *out,size_t n,const char *original) {
    snprintf(out,n,"%s/%s",directory,strrchr(original,'/')+1);
}
static int available(const char *p,int mode){(void)p;(void)mode;return 0;}
static FILE *owned_open(const char *p,const char *mode){char name[512];path(name,sizeof(name),p);return fopen(name,mode);}
static int owned_rename(const char *a,const char *b){char from[512],to[512];path(from,sizeof(from),a);path(to,sizeof(to),b);return rename(from,to);}
#define access available
#define fopen owned_open
#define rename owned_rename
#include "lab-hud-wire.h"
#include "lab-vip-events.h"
int main(int argc,char **argv) {
    if(argc!=2)return 2;
    directory=argv[1];
    uint8_t bytes[16];unsigned id,size;
    if(!lab_vip_event("hud_present",1,&id,bytes,&size) || id!=0x124 || size!=16 || bytes[0]!=1 || bytes[9]!=1)return 3;
    if(lab_vip_event("hud_present",2,&id,bytes,&size))return 4;
    uint8_t packet[10]={0xde,0x5e,3,0xdc,5,1,60,0,1,1};
    for(int i=0;i<200;i++)lab_hud_wire(0x145,packet,10,100+i);
    lab_hud_wire(0x188,packet,10,999);
    packet[0]=0;lab_hud_wire(0x145,packet,10,999);
    lab_hud_wire(0x145,packet,0,999);
    return 0;
}
'''


class CaptureTests(unittest.TestCase):
    @unittest.skipUnless(os.name=='posix' and shutil.which('cc'),'POSIX C compiler required')
    def test_capture_remains_bounded_and_excludes_unrelated_packets(self):
        with tempfile.TemporaryDirectory(prefix='hud-capture-') as tmp:
            root=Path(tmp);source=root/'test.c';source.write_text(SOURCE)
            binary=root/'capture'
            compile_result=subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                            '-I'+str(ROOT/'src'),str(source),'-o',str(binary)],capture_output=True,text=True)
            self.assertEqual(compile_result.returncode,0,compile_result.stderr)
            subprocess.run([str(binary),str(root)],check=True,capture_output=True)
            p=root/'lab-hud-wire.json';data=json.loads(p.read_text())
            self.assertLess(p.stat().st_size,20000)
            self.assertEqual(len(data['events']),128)
            self.assertEqual(data['events'][0]['sequence'],73)
            self.assertEqual(data['events'][-1]['sequence'],200)
            self.assertFalse((root/'lab-hud-wire.json.new').exists())
