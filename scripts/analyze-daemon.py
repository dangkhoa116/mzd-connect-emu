"""Summarize sanitized guest measurements; never infer vehicle OOM from a finite soak."""
import argparse
import json
import re
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('run', type=Path)
p.add_argument('--inputs', type=Path, required=True)
p.add_argument('--warmup', type=float, default=300)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
records = {}
for line in (args.run/'serial.log').read_text(errors='replace').splitlines():
    match = re.fullmatch(r'CMUEMU_(DAEMON_\w+|MODULE_\w+) (\{.*\})', line)
    if match:
        records.setdefault(match[1], []).append(json.loads(match[2]))
inputs = json.loads(args.inputs.read_text())
inputs.pop('image', None)
probe = json.loads((args.run/'probe.json').read_text()) if (args.run/'probe.json').is_file() else {}
samples = records.get('DAEMON_SAMPLE', [])
for sample in samples:
    total, free, cached = sample['memtotal_kib'], sample['memfree_kib'], sample['cached_kib']
    # Observed in supplied firmware jci_cpu_gauge; not Linux MemAvailable.
    with_cache = 100 - int(100 * free / total)
    without_cache = 100 - int(100 * (free + cached) / total)
    sample['gauge'] = {'with_cache_percent':with_cache,'without_cache_percent':without_cache,
                       'cache_width_percent':with_cache-without_cache}
warm = [s for s in samples if s['seconds'] >= args.warmup]
result = (records.get('DAEMON_RESULT') or [{}])[-1]
module_result = (records.get('MODULE_RESULT') or [{}])[-1]

def series(rows, key):
    values = [(r['seconds'],r[key]) for r in rows if isinstance(r.get(key),(int,float))]
    if not values:
        return None
    mean_t = sum(t for t,v in values)/len(values)
    mean_v = sum(v for t,v in values)/len(values)
    denom = sum((t-mean_t)**2 for t,v in values)
    return {'first':values[0][1], 'last':values[-1][1], 'minimum':min(v for t,v in values),
            'maximum':max(v for t,v in values), 'delta':values[-1][1]-values[0][1],
            'slope_per_guest_hour':(sum((t-mean_t)*(v-mean_v) for t,v in values)/denom*3600) if denom else None}

rotations = sum(b['files']['drive.log'] < a['files']['drive.log'] for a,b in zip(samples,samples[1:]))
checks = {'completion_marker': probe.get('stop_marker_observed') is True,
          'no_kernel_panic': probe.get('kernel_panic_observed') is False,
          'daemon_alive': result.get('alive') is True,
          'requested_guest_duration': result.get('seconds',0) >= inputs['guest_seconds'],
          'long_post_warmup_window': len(warm)>2 and warm[-1]['seconds']-warm[0]['seconds'] >= 1800,
          'no_new_http_failures_after_warmup': bool(warm) and warm[-1]['http_failures']==warm[0]['http_failures'],
          'fresh_sequences': result.get('distinct_sequences',0) >= 0.65*inputs['guest_seconds'],
          'sequence_gap_below_10_guest_seconds': result.get('max_sequence_gap_seconds',float('inf')) < 10,
          'real_road_and_camera': result.get('road_samples',0)>0 and result.get('camera_samples',0)>0,
          'no_sampled_zombies': bool(samples) and max(s['zombies'] for s in samples)==0,
          'drive_log_rotation_observed': rotations>0,
          'drive_log_size_bounded': bool(samples) and max(s['files']['drive.log'] for s in samples)<202000,
          'module_complete': module_result.get('complete') is True and module_result.get('seconds')==inputs['module_seconds'],
          'module_cache_at_most_16_tiles': 0 < module_result.get('max_cache_tiles',0) <= 16}
report = {'scope':inputs['scope'], 'inputs':inputs, 'checks':checks,'pass':all(checks.values()),
          'module_pass': (module_result.get('complete') is True and
                          module_result.get('seconds')==inputs['module_seconds'] and
                          module_result.get('max_cache_tiles')==16 and module_result.get('cache_misses',0)>16 and
                          module_result.get('road_fixes',0)>0 and module_result.get('alert_clips',0)>0)
                         if inputs['module_seconds'] else None,
          'timing':{'icount_shift':probe.get('icount_shift'),'host_wall_seconds':probe.get('wall_seconds'),
                    'cpus':probe.get('cpus',4),
                    'guest_seconds':result.get('seconds'),
                    'note':'Instruction-count clock; durations are guest uptime. No claim about CMU CPU, FPS or wall performance.'},
          'daemon':result,'warmup_seconds':args.warmup,
          'post_warmup_window_seconds': [warm[0]['seconds'],warm[-1]['seconds']] if warm else None,
          'post_warmup':{k:series(warm,k) for k in ('rss_kib','fd','threads','processes','memfree_kib','cached_kib','buffers_kib','shmem_kib')},
          'drive_log_rotations_observed':rotations, 'samples':samples,
          'module_samples':records.get('MODULE_SAMPLE',[]),
          'module_after_gc':(records.get('MODULE_AFTER_GC') or [None])[-1], 'module':module_result,
          'limitations':['No native MMUI, Opera, CarPlay or audio in this VM workload.',
                         'GPS command replaced; native LDS DBus/tester recovery is not exercised.',
                         'Module soak is separate from live daemon; only final post-loop sample forces a full GC.',
                         'Process/FD/zombie counts are periodic snapshots; transient peaks can be missed.',
                         'Finite RAM trends cannot establish or exclude a slow vehicle leak.']}
args.out.parent.mkdir(parents=True,exist_ok=True)
args.out.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:report[k] for k in ('pass','checks','timing','daemon','post_warmup')},indent=2))
raise SystemExit(0 if report['pass'] else 1)
