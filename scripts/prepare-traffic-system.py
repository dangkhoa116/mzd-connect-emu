"""Stage an external Traffic Alert workload in a disposable software-system root image."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess

repo = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--base-image', type=Path, required=True)
p.add_argument('--traffic-root', type=Path, required=True)
p.add_argument('--map', type=Path, required=True)
p.add_argument('--route', type=Path, required=True, help='Private QL13 JSON points [[longitude,latitude],...]')
p.add_argument('--feed', choices=('auto', 'xhr-http'), default='auto', help='Diagnostic selection; auto preserves the original feed order')
p.add_argument('--memory-recorder', action='store_true', help='Run the external independent recorder; collect its bounded logs')
p.add_argument('--memory-pressure', action='store_true', help='Lab-only bounded anonymous allocation during the short recorder test')
p.add_argument('--debugfs', default='debugfs')
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.memory_pressure and not args.memory_recorder:
    p.error('--memory-pressure requires --memory-recorder')
if args.out.exists():
    p.error('Choose a fresh output directory; never edit an image used by a VM')
inputs = {'speedmapd.lua': args.traffic_root / 'daemon/speedmapd.lua',
          'speedmap-cmd.lua': args.traffic_root / 'daemon/speedmap-cmd.lua',
          'speedmap.js': args.traffic_root / 'hmi/speedmap.js',
          'speedmap.css': args.traffic_root / 'hmi/speedmap.css',
          'speedmap.bin': args.map, 'start.sh': repo / 'examples/traffic-system-start.sh',
          'harness.lua': repo / 'examples/traffic-system.lua',
          'monitor.js': repo / 'examples/traffic-system-monitor.js'}
if args.memory_recorder:
    inputs['speedmap-memory.lua'] = args.traffic_root / 'daemon/speedmap-memory.lua'
if args.memory_pressure:
    inputs['pressure.lua'] = repo / 'examples/traffic-memory-pressure.lua'
for path in [args.base_image, args.route, *inputs.values(), args.out]:
    if any(c in str(path.resolve()) for c in '\n\r"\\'):
        p.error('Unsupported path characters')
for path in [args.base_image, args.route, *inputs.values()]:
    if not path.is_file():
        p.error('Missing input: ' + str(path))
route = json.loads(args.route.read_text())
points = route['points']
if not 2 <= len(points) <= 100000 or any(len(v) != 2 or not all(math.isfinite(n) for n in v)
    or not -180 <= v[0] <= 180 or not -90 <= v[1] <= 90 for v in points):
    p.error('Expected bounded finite longitude/latitude geometry')
args.out.mkdir(parents=True)
out = args.out.resolve()
stage = out / 'stage'
stage.mkdir()
for name, path in inputs.items():
    shutil.copyfile(path, stage / name)
if args.feed != 'auto':
    monitor = stage / 'monitor.js'
    monitor.write_bytes(('window.SPEEDMAP_FEEDS = ' + json.dumps([args.feed]) + ';\n').encode() + monitor.read_bytes())
trace = []
for geometry in (points, list(reversed(points))):
    carry = 0.
    for a, b in zip(geometry, geometry[1:]):
        dx = (b[0] - a[0]) * 111320 * math.cos(math.radians((a[1] + b[1]) / 2))
        dy = (b[1] - a[1]) * 110574
        distance = math.hypot(dx, dy)
        position = carry
        while position < distance:
            if len(trace) >= 100000:
                p.error('Trace exceeds 100000 one-second fixes')
            f = position / distance
            trace.append(f'{a[1] + (b[1] - a[1]) * f:.8f},{a[0] + (b[0] - a[0]) * f:.8f},{math.degrees(math.atan2(dx, dy)) % 360:.3f}\n')
            position += 60 / 3.6
        carry = position - distance
if not trace or len(trace) > 100000:
    p.error('Trace must contain 1..100000 one-second fixes')
(stage / 'trace.csv').write_text(''.join(trace))
(stage / 'cfg').write_text('layout=halo\nover=3\nbeat=0\nreach=1\ncp=1\nlang=vi\nvoice=off\nshow=1.2.4.10.11\ntheme=light\nsize=100\ncpsize=100\n')
image = out / 'rootfs.ext2'
subprocess.run(['cp', '--reflink=auto', '--sparse=always', str(args.base_image), str(image)], check=True)
original = stage / 'index.original.html'
subprocess.run([args.debugfs, '-R', f'dump /jci/gui/index.html "{original}"', str(image)],
               check=True, stdout=subprocess.DEVNULL)
html = original.read_bytes()
if b'emu-traffic' in html or html.count(b'</body>') != 1:
    p.error('Expected an unmodified original GUI index with one closing body tag')
injection = (b'<link rel="stylesheet" href="emu-traffic/speedmap.css">'
             b'<script src="emu-traffic/monitor.js"></script>'
             b'<script src="emu-traffic/speedmap.js"></script>')
(stage / 'index.html').write_bytes(html.replace(b'</body>', injection + b'</body>'))
commands = ['mkdir /emu', 'mkdir /emu/traffic', 'mkdir /jci/gui/emu-traffic']
for path in sorted(stage.iterdir()):
    if path.name == 'index.html':
        target = '/jci/gui/index.html'
        commands.append('rm ' + target)
    elif path.name in ('speedmap.js', 'speedmap.css', 'monitor.js'):
        target = '/jci/gui/emu-traffic/' + path.name
    else:
        target = '/emu/traffic/' + path.name
    commands += [f'write "{path}" {target}', f'set_inode_field {target} mode 0100644']
batch = out / 'debugfs.commands'
batch.write_text('\n'.join(commands) + '\n')
result = subprocess.run([args.debugfs, '-w', '-f', str(batch), str(image)], capture_output=True, text=True)
(out / 'debugfs.log').write_text(result.stdout + result.stderr)
if result.returncode or any(s in result.stderr for s in ('File not found', 'Could not', 'No space', 'Usage:', 'already exists')):
    raise SystemExit('Image staging failed; inspect the private debugfs.log')
record = {'image': str(image), 'traffic_version': 'external; see source hashes',
          'source_sha256': {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in inputs.items()},
          'route_sha256': hashlib.sha256(args.route.read_bytes()).hexdigest(), 'trace_fixes': len(trace),
          'feed_selection': args.feed,
          'staged_sha256': {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in stage.iterdir()},
          'gps': 'QL13 geometry, synthetic 1 Hz positions at 60 km/h, offset 240; reported speed 85 km/h for 60s/180s to exercise overspeed',
          'voice': 'off; physical audio and CarPlay not tested',
          'instrumentation': 'DOM telemetry every 5s, guest /proc every 10s, synthetic layout tap every 90s',
          'source_application_modified': False, 'gui_index_injection': True,
          'memory_recorder': args.memory_recorder, 'memory_pressure': args.memory_pressure,
          'native_mmui': True, 'native_lds': False, 'vivante_rendering': False}
(out / 'input.json').write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps(record, indent=2))
