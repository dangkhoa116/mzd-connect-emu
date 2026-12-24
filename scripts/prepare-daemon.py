"""Stage a disposable guest image with an untouched daemon, map and synthetic QL13 GPS."""
import argparse
import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--base-image', type=Path, required=True, help='Offline ext2 image with restored original metadata')
p.add_argument('--daemon-dir', type=Path, required=True)
p.add_argument('--map', type=Path, required=True)
p.add_argument('--route', type=Path, required=True, help='JSON points [[longitude,latitude],...]')
p.add_argument('--seconds', type=int, default=3600, help='Guest uptime seconds, not host duration')
p.add_argument('--module-seconds', type=int, default=86400, help='Synthetic module steps; separate from live daemon duration')
p.add_argument('--debugfs', default='debugfs')
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.out.exists() or not 30 <= args.seconds <= 86400 or not 0 <= args.module_seconds <= 604800:
    p.error('Use a fresh output directory, 30..86400 guest seconds and 0..604800 module steps')
if any(c in str(args.out.resolve()) for c in '\n\r"'):
    p.error('Unsupported output path')
inputs = {'speedmapd.lua': args.daemon_dir/'speedmapd.lua', 'speedmap-cmd.lua': args.daemon_dir/'speedmap-cmd.lua',
          'speedmap.bin': args.map, 'daemon-harness.lua':repo/'examples/daemon-harness.lua',
          'daemon-module.lua':repo/'examples/daemon-module.lua',
          'start.sh':repo/'examples/daemon-start.sh', 'boot.sh':repo/'examples/daemon-boot.sh'}
for path in [args.base_image, args.route, *inputs.values()]:
    if not path.is_file() or any(c in str(path.resolve()) for c in '\n\r"'):
        p.error(f'Missing/unsupported input path: {path}')
args.out.mkdir(parents=True)
stage = args.out/'stage'
stage.mkdir()
for name,path in inputs.items():
    shutil.copyfile(path,stage/name)
route = json.loads(args.route.read_text())
points = route['points']
if len(points) < 2:
    p.error('Route needs at least two points')
trace = []
for pts in (points, list(reversed(points))):
    carry = 0.
    for a,b in zip(pts,pts[1:]):
        dx=(b[0]-a[0])*111320*math.cos(math.radians((a[1]+b[1])/2))
        dy=(b[1]-a[1])*110574
        distance=math.hypot(dx,dy)
        s=carry
        while s < distance:
            f=s/distance
            trace.append(f'{a[1]+(b[1]-a[1])*f:.8f},{a[0]+(b[0]-a[0])*f:.8f},{math.degrees(math.atan2(dx,dy))%360:.3f}\n')
            s+=60/3.6
        carry=s-distance
(stage/'trace.csv').write_text(''.join(trace))
(stage/'seconds').write_text(str(args.seconds)+'\n')
(stage/'module-seconds').write_text(str(args.module_seconds)+'\n')
(stage/'cfg').write_text('layout=halo\nover=3\nbeat=1\nreach=1\ncp=1\nlang=vi\nvoice=beep\nshow=1.2.4.10.11\ntheme=auto\nsize=100\ncpsize=100\n')
image=args.out/'rootfs.ext2'
subprocess.run(['cp','--reflink=auto','--sparse=always',str(args.base_image),str(image)],check=True)
commands=['mkdir /emu']
for path in sorted(stage.iterdir()):
    commands.append(f'write "{path.resolve()}" /emu/{path.name}')
    commands.append(f'set_inode_field /emu/{path.name} mode 0100644')
batch=args.out/'debugfs.commands'
batch.write_text('\n'.join(commands)+'\n')
result=subprocess.run([args.debugfs,'-w','-f',str(batch),str(image)],capture_output=True,text=True)
(args.out/'debugfs.log').write_text(result.stdout+result.stderr)
if result.returncode or any(word in result.stderr for word in ('File not found','Could not','No space','Usage:')):
    raise SystemExit('debugfs failed; inspect local debugfs.log')
(args.out/'console.txt').write_text('/busybox sh /newroot/emu/boot.sh\n')
record={'scope':'original kernel/ARM Lua live daemon and CGI; no GUI, native LDS or audio',
        'guest_seconds':args.seconds,'module_seconds':args.module_seconds,'speed_kmh':60,'route_seconds':len(trace),
        'route_metadata':{k:v for k,v in route.items() if k!='points'},
        'gps':'interpolated at 1 Hz, forward/reverse, 5s timestamp freeze/600s; synthetic, not recorded',
        'voice':'beep logic, no voice files or audio device; clip playback not exercised',
        'sha256':{name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in inputs.items()},
        'image':str(image.resolve())}
(args.out/'input.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record,indent=2))
