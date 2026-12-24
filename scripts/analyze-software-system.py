"""Extract bounded frame evidence and service states from a local guest serial log."""
import argparse
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import re

from PIL import Image

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--serial', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.out.exists():
    p.error('Choose a fresh output directory')
args.out.mkdir(parents=True)
serial = args.serial.read_text(errors='replace')
lines = serial.splitlines()
expected = b'P6\n800 480\n255\n' + (b'\xff\0\0' * 200 + b'\0\xff\0' * 200 +
                                        b'\0\0\xff' * 200 + b'\xff\xff\xff' * 200) * 480
def frame(begin, end, name):
    if begin not in lines or end not in lines:
        return None
    first = lines.index(begin) + 1
    last = lines.index(end, first)
    encoded = ''.join(lines[first:last])
    if len(encoded) > 4 * 1024 * 1024:
        raise ValueError('Frame exceeds the diagnostic size bound')
    data = base64.b64decode(encoded, validate=True)
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        pixels = stream.read(len(expected) + 1)
    if len(pixels) != len(expected) or not pixels.startswith(b'P6\n800 480\n255\n'):
        raise ValueError('Unexpected frame format/size')
    im = Image.open(io.BytesIO(pixels))
    im.save(args.out / (name + '.png'))
    colors = im.getcolors(maxcolors=800 * 480)
    return {'sha256': hashlib.sha256(pixels).hexdigest(), 'size': list(im.size),
            'nonblack_pixels': sum(count for count, pixel in colors if pixel != (0, 0, 0)),
            'exact_colorbars': pixels == expected}

states = {}
started = []
for line in lines:
    match = re.fullmatch(r'([^,]+),([^,]+),(SM_SVC_[A-Z_]+),([0-9.]+)', line)
    if match:
        _, service, event, timestamp = match.groups()
        states[service] = event
        if event == 'SM_SVC_CMD_STARTED':
            started.append({'service': service, 'guest_timestamp': float(timestamp)})
health = sorted({int(x) for x in re.findall(r'Health check response counter is (\d+)\.', serial)})
memory = []
for match in re.finditer(r'(?:^|\n)Name:\s*([^\n]+)\n(.*?nonvoluntary_ctxt_switches:[^\n]*)', serial, re.S):
    name, body = match.groups()
    rss = re.search(r'(?:^|\n)VmRSS:\s*(\d+) kB', body)
    threads = re.search(r'(?:^|\n)Threads:\s*(\d+)', body)
    if rss and threads:
        memory.append({'name': name.strip(), 'rss_kib': int(rss[1]), 'threads': int(threads[1])})
report = {'pattern': frame('CMUEMU_FRAME_GZIP_BASE64_BEGIN', 'CMUEMU_FRAME_GZIP_BASE64_END', 'pattern'),
          'ui': frame('CMUEMU_UI_FRAME_BEGIN', 'CMUEMU_UI_FRAME_END', 'ui'),
          'frame_callback': 'SOFTWARE_CLIENT_FRAME_OK' in lines,
          'service_last_events': states, 'started_events': started,
          'health_response_counters_observed': health,
          'intro_race_fix_enabled': 'CMUEMU_INTRO_RACE_FIX_ENABLED' in lines,
          'opera_alive_marker': 'CMUEMU_OPERA_ALIVE' in lines,
          'guest_completed': 'CMUEMU_VIRT_SERVICES_DONE' in lines,
          'memory_samples': memory,
          'home_screen_verified': False,
          'scope': 'Rendering/service evidence; UI screen identity requires image inspection',
          'full_cmu_boot': False, 'original_kernel': False, 'vivante_emulated': False,
          'physical_performance_measurement': False}
(args.out / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
