"""Analyze native Traffic Alert guest telemetry, process memory and captured pixels."""
import argparse
import base64
from collections import Counter
import gzip
import io
import json
from pathlib import Path
import re

from PIL import Image

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--run', type=Path, required=True)
p.add_argument('--inputs', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
p.add_argument('--warmup', type=float, default=120)
args = p.parse_args()
if args.out.exists() or args.warmup < 0:
    p.error('Choose a fresh output directory and nonnegative warmup')
serial = (args.run / 'serial.log').read_text(errors='replace')
probe = json.loads((args.run / 'probe.json').read_text())
inputs = json.loads(args.inputs.read_text())
def rows(label):
    block = re.search(r'^CMUEMU_TRAFFIC_' + label + r'_BEGIN\r?\n(.*?)^CMUEMU_TRAFFIC_' + label + r'_END\r?$', serial, re.M | re.S)
    if not block:
        raise ValueError('Missing complete ' + label + ' block')
    return [json.loads(line) for line in block[1].splitlines() if line.strip()]
samples, telemetry = rows('SAMPLES'), rows('TELEMETRY')
if not samples or not telemetry:
    p.error('Missing memory or actual browser telemetry')
first = samples[0]['uptime']
for row in samples:
    row['seconds'] = round(row['uptime'] - first, 3)
window = [row for row in samples if row['seconds'] >= args.warmup]
def metric(values):
    values = [(x, y) for x, y in values if y is not None]
    if not values:
        return None
    mean_x = sum(x for x, _ in values) / len(values)
    mean_y = sum(y for _, y in values) / len(values)
    denominator = sum((x - mean_x) ** 2 for x, _ in values)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in values) / denominator * 60 if denominator else None
    return {'samples': len(values), 'first': values[0][1], 'last': values[-1][1],
            'min': min(v for _, v in values), 'max': max(v for _, v in values),
            'delta': values[-1][1] - values[0][1], 'slope_per_minute': slope}
processes = {}
for name in ('opera', 'daemon', 'L_jciMMUI', 'L_jciVBS'):
    values = []
    for row in window:
        process = row.get(name) if name in ('opera', 'daemon') else next((v for v in row['services'] if v.get('name') == name), None)
        if process:
            values.append((row['seconds'], process))
    processes[name] = {key: metric([(time, proc.get(key)) for time, proc in values])
                       for key in ('rss_kib', 'pss_kib', 'fd', 'threads')}
visible = [row for row in telemetry if row['display'] != 'none' and 'hlShow' in row['classes']]
errors = sorted({message for row in telemetry for message in row['errors']})
times = [row['milliseconds'] / 1000 for row in telemetry if row['milliseconds'] / 1000 >= args.warmup]
warm_telemetry = [row for row in telemetry if row['milliseconds'] / 1000 >= args.warmup]
gaps = [b - a for a, b in zip(times, times[1:])]
node_groups = {}
for row in visible:
    layout = 'full' if 'hlLay-full' in row['classes'] else 'halo'
    node_groups.setdefault(layout, []).append(row['widgetNodes'])
health = sorted({int(value) for value in re.findall(r'Health check response counter is (\d+)\.', serial)})
sequences = [(row['seconds'], row.get('sequence')) for row in samples if row.get('sequence') is not None]
args.out.mkdir(parents=True)
frames = []
for label, encoded in re.findall(r'^CMUEMU_TRAFFIC_FRAME_BEGIN (frame-\d+)\r?\n(.*?)^CMUEMU_TRAFFIC_FRAME_END \1\r?$', serial, re.M | re.S):
    if len(encoded) > 4 * 1024 * 1024:
        raise ValueError('Oversized frame')
    raw = base64.b64decode(''.join(encoded.splitlines()), validate=True)
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        pixels = stream.read(800 * 480 * 3 + 64)
    if not pixels.startswith(b'P6\n800 480\n255\n') or len(pixels) != 800 * 480 * 3 + 15:
        raise ValueError('Unexpected frame size')
    im = Image.open(io.BytesIO(pixels))
    im.save(args.out / (label + '.png'))
    frames.append({'file': label + '.png', 'size': list(im.size)})
checks = {'guest_completed': probe['guest_completed'], 'traffic_collected': 'CMUEMU_TRAFFIC_COLLECTED' in serial,
          'opera_alive_at_end': probe['opera_alive_at_final_sample'],
          'opera_and_daemon_alive_in_all_samples': all(row['opera']['alive'] and row['daemon']['alive'] for row in samples),
          'no_browser_errors_observed': not errors, 'visible_widget_samples': len(visible) >= 5,
          'both_layouts_observed': set(node_groups) == {'halo', 'full'},
          'original_engine_observed': any('Presto/' in row['ua'] for row in telemetry),
          'no_observed_long_telemetry_gap_after_warmup': bool(gaps) and max(gaps) < 15,
          'daemon_sequence_advanced': len(sequences) > 1 and sequences[-1][1] > sequences[0][1],
          'captured_frames': bool(frames), 'gui_health_responses_observed': len(health) >= 2,
          'no_kernel_panic': not probe['kernel_panic'], 'no_host_timeout': not probe['timeout']}
if probe['original_mcu_peer_selected']:
    checks['original_mcu_link_completed'] = bool(probe.get('mcu') and
        probe['mcu']['reason'] == 'spi-transport-closed' and probe.get('mcu_link') and
        not any(probe['mcu_link']['guest_protocol_errors_observed'].values()))
report = {'checks': checks, 'passed': all(checks.values()), 'source_sha256': inputs['source_sha256'],
          'feed_selection': inputs.get('feed_selection', 'auto'),
          'gps': inputs['gps'], 'voice': inputs['voice'], 'instrumentation': inputs['instrumentation'],
          'duration_sampled_seconds': samples[-1]['seconds'], 'warmup_seconds': args.warmup,
          'window_seconds': window[-1]['seconds'] - window[0]['seconds'] if len(window) > 1 else 0,
          'process_metrics_after_warmup': processes, 'samples': samples,
          'telemetry_samples': len(telemetry), 'max_telemetry_gap_after_warmup_seconds': max(gaps) if gaps else None,
          'visible_widget_samples': len(visible), 'context_counts': dict(Counter(row['context'] for row in telemetry)),
          'overspeed_widget_samples': sum('hlOver' in row['classes'] for row in visible),
          'urgent_widget_samples': sum('hlUrgent' in row['classes'] for row in visible),
          'widget_node_counts_by_layout': {key: sorted(set(value)) for key, value in node_groups.items()},
          'script_count_range': [min(row['scripts'] for row in telemetry), max(row['scripts'] for row in telemetry)],
          'script_count_range_after_warmup': [min(row['scripts'] for row in warm_telemetry), max(row['scripts'] for row in warm_telemetry)] if warm_telemetry else None,
          'browser_errors': errors, 'browser_error_occurrences_capped_at_16': max(len(row['errors']) for row in telemetry),
          'health_response_counters': health, 'frames': frames,
          'native_mmui': True, 'original_mcu': probe['original_mcu_peer_selected'],
          'mcu_stop_reason': (probe.get('mcu') or {}).get('reason'),
          'original_kernel': False, 'vivante_rendering': False, 'physical_audio_validated': False,
          'scope': 'Finite native-service software-rendered guest test; synthetic GPS/speed and layout taps. RSS trends do not establish a vehicle leak or physical performance.'}
(args.out / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps({key: value for key, value in report.items() if key != 'samples'}, indent=2))
raise SystemExit(0 if report['passed'] else 2)
