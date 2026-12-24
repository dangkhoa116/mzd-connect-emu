"""Run original JCI GUI JavaScript in ARM Opera with an external mock MMUI backend."""
import argparse
import json
import copy
import hashlib
import mimetypes
import os
from pathlib import Path
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--widget',type=Path,help='External HMI directory; optional Traffic Alert overlay')
parser.add_argument('--feed',type=Path,help='External synthetic route packets for the widget')
parser.add_argument('--heap-sampler',type=Path,help='Optional checked ARM Opera allocator sampler')
parser.add_argument('--backend',type=Path,required=True,help='External mmui-server.js; source is not bundled')
parser.add_argument('--out',type=Path,default=Path('runs/jci-ui'))
parser.add_argument('--seconds',type=int,default=120)
parser.add_argument('--port',type=int,default=8903)
args=parser.parse_args()
repo=Path(__file__).resolve().parents[1]
fw=Path(os.environ['CMU_FIRMWARE_ROOT']).resolve();mesa=Path(os.environ['CMU_MESA_ROOT']).resolve()
profile=Path(os.environ['CMU_PROFILE']).resolve()
args.out.mkdir(parents=True,exist_ok=True)
runtime=args.out.resolve()/'wayland-runtime';runtime.mkdir(exist_ok=True,mode=0o700);runtime.chmod(0o700)
telemetry=[];samples=[];count=0;started=time.monotonic()
packets=json.loads(args.feed.read_text()) if args.feed else []
if args.widget and not packets:parser.error('--widget requires a nonempty --feed')
if args.heap_sampler and hashlib.sha256((fw/'jci/opera/opera').read_bytes()).hexdigest()!='0807ab186b322f6b1c3f745ca0d438e838d40fa0fc068dfc0f5aa5cc2202b724':parser.error('Unverified Opera allocator ABI')
boot='''<style>@font-face{font-family:Tipperary;src:url(/jci/fonts/Tipperary.ttf)}@font-face{font-family:"Tipperary Semibold";src:url(/jci/fonts/TipperarySemibold.ttf)}</style><script>
window.__emuErrors=[];window.onerror=function(m,u,l){__emuErrors.push(String(m)+':'+l);};
setInterval(function(){var x=new XMLHttpRequest();x.open('POST','/emu/telemetry',true);var c='';try{if(window.framework)c=String(framework.getCurrentApp())+'/'+String(framework.getCurrCtxtId());}catch(e){}x.send(JSON.stringify({ua:navigator.userAgent,errors:__emuErrors,context:c,classes:document.querySelector('.hlW')?document.querySelector('.hlW').className:'',scripts:document.getElementsByTagName('script').length,nodes:document.getElementsByTagName('*').length,text:document.body?document.body.innerText:''}));},2000);</script>'''
widget_boot=''
if args.widget:
 widget_boot='<link rel="stylesheet" href="/emu/speedmap.css"><script>window.SPEEDMAP_NATIVE=false;window.SPEEDMAP_CMD="/emu/";window.SPEEDMAP_SAVED_URL="/emu/cfg.js";window.SPEEDMAP_FEEDS=["script-http"];</script>'
 widget_boot+='<script src="/emu/speedmap.js"></script><script>setInterval(function(){var n=document.querySelector(".hlW");if(n){var e=document.createEvent("MouseEvents");e.initMouseEvent("click",true,true,window,1,0,0,0,0,false,false,false,false,0,null);n.dispatchEvent(e);}},60000);</script>'
cfg={'voice':'off','cp':True,'lang':'vi','layout':'halo','beat':False,'theme':'light','over':3,'reach':1}
metadata={'original_gui':True,'native_mmui':False,'renderer':os.environ.get('CMU_GALLIUM_DRIVER','llvmpipe'),'allocator_sampler':bool(args.heap_sampler),'widget':bool(args.widget),'route_provenance':'External map-derived synthetic GPS, not recorded driving'}
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
    global count
    path=self.path.split('?',1)[0]
    extra=None
    if path in ('/emu/speedmap.js','/emu/speedmap.css') and args.widget:
        extra=(args.widget/Path(path).name).read_bytes()
    elif path=='/emu/cfg.js':extra=('SPEEDMAP_SAVED('+json.dumps(cfg)+');').encode()
    elif path=='/emu/data.js' and packets:
        elapsed=int(time.monotonic()-started);packet=copy.deepcopy(packets[(200+elapsed)%len(packets)]);count+=1
        if elapsed>=60 and (elapsed-60)%60<30:
            packet={'gps':{'ok':True,'kmh':85},'road':{'limit':60,'name':'Đại Lộ Bình Dương'},'ahead':[{'type':11,'dist':190-(elapsed%15)*10}],'say':{'n':0}}
        packet.update(seq=count,cfg=cfg);extra=('SPEEDMAP_FEED('+json.dumps(packet)+');').encode()
    if extra is not None:
        self.send_response(200);self.send_header('Content-Type','text/css' if path.endswith('.css') else 'application/javascript');self.send_header('Content-Length',str(len(extra)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(extra);return
    target=(fw/path.lstrip('/')).resolve()
    allowed=any(target.is_relative_to(fw/'jci'/name) for name in ('gui','fonts','resources'))
    if not allowed or not target.is_file():self.send_error(404);return
    data=target.read_bytes()
    if path=='/jci/gui/index.html':data=data.replace(b'<head>',b'<head>'+boot.encode(),1).replace(b'</body>',widget_boot.encode()+b'</body>',1)
    self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(path)[0] or 'application/octet-stream');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
 def do_POST(self):
    row=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0'))));row['seconds']=time.monotonic()-started;telemetry.append(row);self.send_response(200);self.end_headers()
server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
children=[];logs=[];samples=[]
def spawn(command,name,env=None):
 log=(args.out/name).open('w');logs.append(log)
 child=subprocess.Popen(command,env=env,stdout=log,stderr=log);children.append(child);return child
try:
 backend=spawn(['node',str(args.backend.resolve())],'backend.log')
 bridge=spawn([str(repo/'build/bridge')],'bridge.log',dict(os.environ,XDG_RUNTIME_DIR=str(runtime),BRIDGE_OUT=str(args.out.resolve())))
 time.sleep(.5)
 if any(child.poll() is not None for child in children):raise RuntimeError('Backend or bridge exited; inspect logs')
 command=[os.environ.get('QEMU_ARM','qemu-arm'),'-cpu','cortex-a9','-L',str(Path(os.environ.get('CMU_RUNTIME_ROOT',repo/'local/runtime-root')).resolve())]
 env={'LD_LIBRARY_PATH':f'{mesa}/lib/arm-linux-gnueabi:{mesa}/usr/lib/arm-linux-gnueabi:/jci/lib:/usr/lib:/lib',
 'LIBGL_DRIVERS_PATH':str(mesa/'usr/lib/arm-linux-gnueabi/dri'),'__EGL_VENDOR_LIBRARY_FILENAMES':str(mesa/'usr/share/glvnd/egl_vendor.d/50_mesa.json'),
 'LIBGL_ALWAYS_SOFTWARE':'1','GALLIUM_DRIVER':os.environ.get('CMU_GALLIUM_DRIVER','llvmpipe'),'LP_NUM_THREADS':'1','EGL_PLATFORM':'wayland',
 'OPERA_DIR':'/jci/opera/opera_dir','OPERA_HOME':str(profile),'FREETYPE_FONT_SET':'YES','OPERA_FONTS':'/jci/fonts',
 'XDG_RUNTIME_DIR':str(runtime),'WAYLAND_DISPLAY':'wayland-cmu','WAYLAND_IVI_SURFACE_ID':'2'}
 for k,v in env.items():command+=['-E',k+'='+v]
 if args.heap_sampler:command+=['-E','LD_PRELOAD='+str(args.heap_sampler.resolve()),'-E','CMU_MALLOC_LOG='+str(args.out.resolve()/'allocator.xml')]
 command+=[str(fw/'jci/opera/opera'),'--noWatchdogs','-u',f'http://127.0.0.1:{args.port}/jci/gui/index.html']
 opera=spawn(command,'opera.log')
 while time.monotonic()-started<args.seconds:
    if opera.poll() is not None:break
    if backend.poll() is not None or bridge.poll() is not None:raise RuntimeError('Backend/bridge stopped during replay')
    status=Path(f'/proc/{opera.pid}/status').read_text().splitlines()
    row={'seconds':time.monotonic()-started,'requests':count,'fds':len(list(Path(f'/proc/{opera.pid}/fd').iterdir()))}
    for key in ('VmRSS','VmSize','Threads'):row[key]=next(line.split(':',1)[1].strip() for line in status if line.startswith(key+':'))
    for line in Path(f'/proc/{opera.pid}/smaps_rollup').read_text().splitlines():
        if line.split(':',1)[0] in ('Pss','Private_Dirty','Anonymous','Swap'):row[line.split(':',1)[0]+'_kib']=int(line.split()[1])
    samples.append(row)
    (args.out/'results.json').write_text(json.dumps({'native_mmui':False,'metadata':metadata,'target':'Original JCI GUI JavaScript with mock MMUI backend','telemetry':telemetry,'samples':samples},indent=2)+'\n')
    time.sleep(2)
 if (args.out/'frame.json').exists():
    from PIL import Image
    info=json.loads((args.out/'frame.json').read_text());raw=(args.out/'frame.raw').read_bytes()
    Image.frombytes('RGBA',(info['width'],info['height']),raw,'raw','BGRA',info['stride']).save(args.out/'final.png')
 (args.out/'outcome.json').write_text(json.dumps({'completed':time.monotonic()-started>=args.seconds,'duration_seconds':time.monotonic()-started,'feed_updates':count,'browser_exit_code_before_cleanup':opera.poll(),'native_mmui':False},indent=2)+'\n')
 print(json.dumps({'opera_exit':opera.poll(),'telemetry_samples':len(telemetry),'last':telemetry[-1] if telemetry else None},ensure_ascii=False))
finally:
 for child in reversed(children):
    if child.poll() is None:
        child.terminate()
        try:child.wait(timeout=3)
        except subprocess.TimeoutExpired:child.kill();child.wait()
 server.shutdown()
 for log in logs:log.close()
