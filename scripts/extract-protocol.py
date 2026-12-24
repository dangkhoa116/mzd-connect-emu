import struct,subprocess,re,json
from pathlib import Path
import os
root=Path(os.environ['CMU_FIRMWARE_ROOT'])/'usr/lib';all=[]
for f in [root/'libwayland-ivi-client.so.0.0.0',root/'libwayland-ivi-shell-client.so.1.1.0']:
 b=f.read_bytes();ph=struct.unpack_from('<I',b,28)[0];ps,pn=struct.unpack_from('<HH',b,42);loads=[]
 for i in range(pn):
  typ,off,va,pa,fs,ms,fl,al=struct.unpack_from('<8I',b,ph+i*ps)
  if typ==1:loads.append((va,off,fs))
 def off(va):return next(o+va-v for v,o,n in loads if v<=va<v+n)
 def ints(va,n):return struct.unpack_from('<'+'I'*n,b,off(va))
 def string(va):
  p=off(va);return b[p:b.index(b'\0',p)].decode()
 syms={}
 for l in subprocess.check_output(['readelf','--dyn-syms','-W',str(f)],text=True).splitlines():
  a=l.split()
  if len(a)>=8 and a[0].endswith(':'):
   try:syms[int(a[0][:-1])]=(int(a[1],16),a[7])
   except ValueError:pass
 rel={}
 for l in subprocess.check_output(['readelf','-rW',str(f)],text=True).splitlines():
  a=l.split()
  if len(a)>=3 and a[2].startswith('R_ARM_'):
   va=int(a[0],16);sym=int(a[1],16)>>8
   if sym and sym in syms:rel[va]=syms[sym][1]
 for va,name in list(syms.values()):
  if not va or not name.startswith('wl_ivi') or not name.endswith('_interface'):continue
  np,ver,nm,mp,ne,ep=ints(va,6);item={'name':string(np),'version':ver}
  for label,count,ptr in [('requests',nm,mp),('events',ne,ep)]:
   rows=[]
   for i in range(count):
    namep,sigp,tp=ints(ptr+i*12,3);sig=string(sigp);types=[]
    for j,c in enumerate(sig):
     if c.isdigit() or c=='?':continue
     addr=tp+j*4 if tp else 0;types.append(rel.get(addr))
    rows.append({'name':string(namep),'signature':sig,'types':types})
   item[label]=rows
  all.append(item)
print(json.dumps(all,indent=2));Path('legacy-protocol.json').write_text(json.dumps(all,indent=2))
