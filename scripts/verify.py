from pathlib import Path
import json, statistics
from PIL import Image
import os
r=Path(os.environ.get('RUN_DIR',str(Path(__file__).resolve().parents[1]/'runs/latest')))
d=json.loads((r/'results.json').read_text());t=d['telemetry'];s=d['samples']
assert t and all(not x['errors'] for x in t)
assert all('Presto/2.12.362' in x['ua'] for x in t)
assert any('hlLay-full' in x['classes'] for x in t)
assert any(x['context']=='carplay/CarPlayUI' for x in t)
captures={}
for name in ('halo-ql13','full-ql13','carplay-context','carplay-warning'):
 im=Image.open(r/(name+'.png')).convert('RGBA');assert im.size==(800,480)
 visible=sum(1 for px in im.getdata() if px[3]>0)
 assert visible>5000,(name,visible)
 captures[name]={'visible_pixels':visible}
gaps=[b['seconds']-a['seconds'] for a,b in zip(t,t[1:])]
summary={'status':'Captures present; continuous warning workload FAIL' if max(gaps)>10 else 'PASS', 'max_telemetry_gap_seconds':max(gaps), 'telemetry_samples':len(t),'last_route_requests_observed':s[-1]['requests'],'captures':captures,'host_only_samples':{'at_30s':min(s,key=lambda x:abs(x['seconds']-30)), 'last':s[-1]},'limitations':'QEMU+softpipe RSS/CPU are not CMU measurements. Font and native framework adaptations apply. No real CarPlay/audio or Vivante.'}
(r/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(summary,ensure_ascii=False,indent=2))

raise SystemExit(1 if max(gaps)>=10 else 0)
