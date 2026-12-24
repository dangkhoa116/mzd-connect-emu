from pathlib import Path
import os,subprocess,time,threading,json,copy,shutil,hashlib,shlex
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
R=Path(__file__).resolve().parents[1]
OUT=Path(os.environ.get('RUN_DIR',str(R/'runs/latest'))).resolve();OUT.mkdir(parents=True,exist_ok=True)
FW=Path(os.environ['CMU_FIRMWARE_ROOT']).resolve();HMI=Path(os.environ['CMU_HMI_DIR']).resolve()
MESA=Path(os.environ['CMU_MESA_ROOT']).resolve();RUNTIME=Path(os.environ.get('CMU_RUNTIME_ROOT',str(R/'local/runtime-root'))).resolve()
PROFILE=Path(os.environ.get('CMU_PROFILE',str(R/'local/opera-home'))).resolve()
packets=json.loads(Path(os.environ.get('CMU_FEED',str(R/'examples/synthetic-feed.json'))).read_text())
DURATION=float(os.environ.get('DURATION','185'));URGENT_AT=float(os.environ.get('URGENT_AT','150'))
PORT=int(os.environ.get('CMU_HTTP_PORT','8899'))
CSS_OVERRIDE=Path(os.environ['CMU_CSS_OVERRIDE']).read_bytes() if os.environ.get('CMU_CSS_OVERRIDE') else b''
WARNING_PERIOD=float(os.environ.get('WARNING_PERIOD','0'));WARNING_ON=float(os.environ.get('WARNING_ON','30'))
CYCLE_SECONDS=float(os.environ.get('CYCLE_SECONDS','0'))
if not packets:raise ValueError('Empty route feed')
if os.environ.get('CMU_HEAP_SAMPLER') and hashlib.sha256((FW/'jci/opera/opera').read_bytes()).hexdigest()!='0807ab186b322f6b1c3f745ca0d438e838d40fa0fc068dfc0f5aa5cc2202b724':raise ValueError('Allocator ABI only checked for the documented original Opera hash')
started=time.monotonic();telemetry=[];count=0
cfg={'voice':'off','cp':True,'lang':'vi','layout':'halo','beat':False,'theme':'light','over':3,'reach':1}
boot='''window.__errors=[];window.__context='system/HomeScreen';window.onerror=function(m,u,l){__errors.push(String(m)+':'+l);};window.framework={getCurrentApp:function(){return __context.split('/')[0];},getCurrCtxtId:function(){return __context.split('/')[1];},common:{beep:function(){}}};window.SPEEDMAP_NATIVE=false;window.SPEEDMAP_CMD='/cmd/';window.SPEEDMAP_SAVED_URL='/cfg.js';window.SPEEDMAP_FEEDS=['script-http'];setTimeout(function(){var e=document.createEvent('MouseEvents');e.initMouseEvent('click',true,true,window,1,0,0,0,0,false,false,false,false,0,null);document.querySelector('.hlW').dispatchEvent(e);},60000);setTimeout(function(){window.__context='carplay/CarPlayUI';},120000);setInterval(function(){var x=new XMLHttpRequest();x.open('POST','/telemetry',true);var a=document.querySelectorAll('.hlBadge'),names=[];for(var i=0;i<a.length;i++){names.push(getComputedStyle(a[i],null).getPropertyValue('animation-name'));}x.send(JSON.stringify({ua:navigator.userAgent,render:{width:innerWidth,height:innerHeight,hidden:document.hidden,rootDisplay:document.querySelector('.hlW')?getComputedStyle(document.querySelector('.hlW'),null).display:''},errors:__errors,nodes:document.getElementsByTagName('*').length,scripts:document.getElementsByTagName('script').length,text:document.body.innerText,context:__context,classes:document.querySelector('.hlW')?document.querySelector('.hlW').className:'',animation:names}));},2000);'''
if CYCLE_SECONDS>0 or os.environ.get('CMU_FIXED_CONTEXT')=='1':
 first=boot.index('setTimeout(function()');last=boot.index('setInterval(function(){var x=new XMLHttpRequest',first)
 boot=boot[:first]+boot[last:]
if CYCLE_SECONDS>0:
 boot += "setInterval(function(){window.__cycles=(window.__cycles||0)+1;if(window.__cycles%2===0)window.__context=(window.__context==='system/HomeScreen'?'carplay/CarPlayUI':'system/HomeScreen');var e=document.createEvent('MouseEvents');e.initMouseEvent('click',true,true,window,1,0,0,0,0,false,false,false,false,0,null);document.querySelector('.hlW').dispatchEvent(e);},"+str(int(CYCLE_SECONDS*1000))+");"
metadata={'opera_sha256':hashlib.sha256((FW/'jci/opera/opera').read_bytes()).hexdigest(),
 'widget_js_sha256':hashlib.sha256((HMI/'speedmap.js').read_bytes()).hexdigest(),
 'widget_css_sha256':hashlib.sha256((HMI/'speedmap.css').read_bytes()).hexdigest(),
 'css_override_sha256':hashlib.sha256(CSS_OVERRIDE).hexdigest() if CSS_OVERRIDE else None,
 'allocator_sampler':bool(os.environ.get('CMU_HEAP_SAMPLER')),
 'warning_period_seconds':WARNING_PERIOD,'warning_on_seconds':WARNING_ON,'cycle_seconds':CYCLE_SECONDS,
 'native_mmui':False,'fixed_context':os.environ.get('CMU_FIXED_CONTEXT')=='1','opera_flags':shlex.split(os.environ.get('CMU_OPERA_FLAGS','')),'renderer':'Mesa '+os.environ.get('CMU_GALLIUM_DRIVER','llvmpipe'),'route_provenance':'external feed; synthetic unless independently documented'}
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  global count
  path=self.path.split('?')[0]
  if path=='/':b=('<!doctype html><html><head><meta charset="utf-8"><style>@font-face{font-family:Tipperary;src:url(/font.ttf)}body{margin:0;background:#202733;font-family:Tipperary,sans-serif;width:800px;height:480px;overflow:hidden}</style><link rel="stylesheet" href="/speedmap.css"></head><body><script>'+boot+'</script><script src="/speedmap.js"></script></body></html>').encode();ct='text/html'
  elif path in ('/speedmap.js','/speedmap.css'):b=(HMI/path[1:]).read_bytes();b+=b'\n*{-o-animation:none!important;animation:none!important;}' if path.endswith('.css') and os.environ.get('DISABLE_ANIM')=='1' else b'';b+=b'\n'+CSS_OVERRIDE if path.endswith('.css') else b'';ct='text/javascript' if path.endswith('.js') else 'text/css'
  elif path=='/font-semibold.ttf':b=(FW/'jci/fonts/TipperarySemibold.ttf').read_bytes();ct='font/ttf'
  elif path=='/font.ttf':
   fonts=list((FW/'jci/fonts').glob('Tipperary*.ttf'));b=fonts[0].read_bytes() if fonts else b'';ct='font/ttf'
  elif path=='/cfg.js':b=('SPEEDMAP_SAVED('+json.dumps(cfg)+');').encode();ct='text/javascript'
  elif path=='/cmd/data.js':
   sec=int(time.monotonic()-started);p=copy.deepcopy(packets[(200+sec)%len(packets)]);count+=1
   if sec>=URGENT_AT and (WARNING_PERIOD<=0 or (sec-URGENT_AT)%WARNING_PERIOD<WARNING_ON):p={'gps':{'ok':True,'kmh':85},'road':{'limit':60,'name':'Đại Lộ Bình Dương'},'ahead':[{'type':11,'dist':190-(sec%15)*10},{'type':1,'limit':70,'dist':260-(sec%15)*10}],'say':{'n':0}}
   p['seq']=count;p['cfg']=cfg;b=('SPEEDMAP_FEED('+json.dumps(p)+');').encode();ct='text/javascript'
  else:b=b'';ct='text/plain'
  self.send_response(200);self.send_header('Content-Type',ct+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
 def do_POST(self):
  a=json.loads(self.rfile.read(int(self.headers['Content-Length'])));a['seconds']=round(time.monotonic()-started,1);telemetry.append(a);self.send_response(200);self.end_headers()
server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();runtime=OUT/'wayland-runtime';runtime.mkdir(exist_ok=True);runtime.chmod(0o700);env=dict(os.environ,XDG_RUNTIME_DIR=str(runtime),BRIDGE_OUT=str(OUT));blog=(OUT/'bridge.log').open('w');bridge=subprocess.Popen([str(R/'build/bridge')],env=env,stdout=blog,stderr=blog);time.sleep(.5)
args=[os.environ.get('QEMU_ARM','qemu-arm'),'-cpu','cortex-a9','-L',str(RUNTIME)]
for k,v in {'LD_LIBRARY_PATH':str(MESA/'lib/arm-linux-gnueabi')+':'+str(MESA/'usr/lib/arm-linux-gnueabi')+':/jci/lib:/usr/lib:/lib','LIBGL_DRIVERS_PATH':str(MESA/'usr/lib/arm-linux-gnueabi/dri'),'__EGL_VENDOR_LIBRARY_FILENAMES':str(MESA/'usr/share/glvnd/egl_vendor.d/50_mesa.json'),'LIBGL_ALWAYS_SOFTWARE':'1','GALLIUM_DRIVER':os.environ.get('CMU_GALLIUM_DRIVER','llvmpipe'),'LP_NUM_THREADS':os.environ.get('CMU_RENDER_THREADS','1'),'EGL_PLATFORM':'wayland','OPERA_DIR':'/jci/opera/opera_dir','OPERA_HOME':str(PROFILE),'FREETYPE_FONT_SET':'YES','OPERA_FONTS':'/jci/fonts','XDG_RUNTIME_DIR':str(runtime),'WAYLAND_DISPLAY':'wayland-cmu','WAYLAND_IVI_SURFACE_ID':'2'}.items():args+=['-E',k+'='+v]
if os.environ.get('CMU_HEAP_SAMPLER'):
 args += ['-E','LD_PRELOAD='+str(Path(os.environ['CMU_HEAP_SAMPLER']).resolve()),'-E','CMU_MALLOC_LOG='+str(OUT/'allocator.xml')]
args += [str(FW/'jci/opera/opera'),'--noWatchdogs']+shlex.split(os.environ.get('CMU_OPERA_FLAGS',''))+['-u','http://127.0.0.1:'+str(PORT)+'/']
log=(OUT/'opera.log').open('w');p=subprocess.Popen(args,stdout=log,stderr=log);samples=[];taken=set();hz=os.sysconf('SC_CLK_TCK')
def snap(label):
 from PIL import Image
 try:
  m=json.loads((OUT/'frame.json').read_text());b=(OUT/'frame.raw').read_bytes();im=Image.frombytes('RGBA',(m['width'],m['height']),b,'raw','BGRA',m['stride']);im.save(OUT/(label+'.png'));return True
 except (ValueError,OSError):return False
completed=False;failure=None
try:
 while time.monotonic()-started<DURATION:
  sec=time.monotonic()-started
  if p.poll() is not None:raise RuntimeError('Opera exit '+str(p.returncode))
  status=Path('/proc/'+str(p.pid)+'/status').read_text().splitlines();stat=Path('/proc/'+str(p.pid)+'/stat').read_text().rsplit(')',1)[1].split();row={'seconds':round(sec,1),'requests':count,'cpu_seconds':(int(stat[11])+int(stat[12]))/hz}
  for k in ('VmRSS','VmSize','Threads'):row[k]=next(x.split(':',1)[1].strip() for x in status if x.startswith(k+':'))
  for line in Path('/proc/'+str(p.pid)+'/smaps_rollup').read_text().splitlines():
   if line.split(':',1)[0] in ('Pss','Private_Dirty','Anonymous','Swap'):row[line.split(':',1)[0]+'_kib']=int(line.split()[1])
  row['fds']=len(list(Path('/proc/'+str(p.pid)+'/fd').iterdir()));samples.append(row)
  for at,name in ((min(40,DURATION-5),'halo-ql13'),(85,'full-ql13'),(140,'carplay-context'),(175,'carplay-warning')):
   if sec>=at and name not in taken and snap(name):taken.add(name)
  (OUT/'results.json').write_text(json.dumps({'engine':'original unmodified CMU ARM Opera, Mesa '+os.environ.get('CMU_GALLIUM_DRIVER','llvmpipe')+', legacy IVI bridge','metadata':metadata,'telemetry':telemetry,'samples':samples},ensure_ascii=False,indent=2));print(json.dumps(row),flush=True);time.sleep(5)
 snap('final')
 assert telemetry and not any(x['errors'] for x in telemetry),telemetry[-1:]
 assert max([b['seconds']-a['seconds'] for a,b in zip(telemetry,telemetry[1:])]+[time.monotonic()-started-telemetry[-1]['seconds']])<10,'Telemetry stalled for at least 10 seconds'
 assert count>=max(1,int((DURATION-telemetry[0]['seconds'])*0.8)),('Insufficient feed updates',count)
 completed=True
 print('PASS original ARM Opera loaded widget; updates',count,'UA',telemetry[-1]['ua'],flush=True)
except BaseException as error:
 failure=type(error).__name__+': '+str(error)
 raise
finally:
 (OUT/'outcome.json').write_text(json.dumps({'completed':completed,'failure':failure,'duration_seconds':time.monotonic()-started,'feed_updates':count,'required_feed_updates':max(1,int((DURATION-telemetry[0]['seconds'])*0.8)) if telemetry else None,'browser_exit_code_before_cleanup':p.poll()},indent=2)+'\n')
 for child in (p,bridge):
  if child.poll() is None:
   child.terminate()
   try:child.wait(timeout=5)
   except subprocess.TimeoutExpired:child.kill();child.wait()
 server.shutdown()
