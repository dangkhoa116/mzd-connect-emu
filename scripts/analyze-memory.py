"""Analyze Opera allocator samples separately from host QEMU memory."""
import argparse
import json
import re
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('run', type=Path)
parser.add_argument('--warmup', type=float, default=180)
parser.add_argument('--minimum-window', type=float, default=240)
args = parser.parse_args()
data = json.loads((args.run / 'results.json').read_text())
telemetry, samples = data['telemetry'], data['samples']
allocator = []
path = args.run / 'allocator.xml'
if path.exists():
    # A live read or terminated process can leave one incomplete final record.
    for match in re.finditer(r'<sample\b.*?</sample>', path.read_text(), re.S):
        root = ET.fromstring(match.group())
        entry = root.find('opera')
        if entry is None:
            continue  # Earlier libc malloc_info diagnostics do not measure Opera.
        row = {'seconds': float(root.attrib['seconds'])}
        row.update({key: int(value) for key, value in entry.attrib.items()})
        if row['arena'] != row['allocated'] + row['free']:
            raise ValueError('Unexpected mallinfo ABI/accounting; discard this run')
        row['allocator_inuse'] = row['allocated'] + row['mmap']
        allocator.append(row)

def trend(rows, key):
    selected = [r for r in rows if r['seconds'] >= args.warmup]
    if len(selected) < 2:
        return None
    times = [r['seconds'] / 60 for r in selected]
    values = [r[key] for r in selected]
    mt, mv = statistics.mean(times), statistics.mean(values)
    denominator = sum((t-mt)**2 for t in times)
    return {'first': values[0], 'last': values[-1], 'minimum': min(values),
            'maximum': max(values), 'delta': values[-1]-values[0],
            'ols_per_minute': sum((t-mt)*(v-mv) for t,v in zip(times,values))/denominator if denominator else None,
            'window_seconds': selected[-1]['seconds']-selected[0]['seconds']}

gaps = [b['seconds']-a['seconds'] for a,b in zip(telemetry,telemetry[1:])]
if telemetry and samples:
    gaps.append(max(0, samples[-1]['seconds']-telemetry[-1]['seconds']))
errors = sum(len(t['errors']) for t in telemetry)
classes = [t['classes'] for t in telemetry]
report = {'metadata': data.get('metadata', {}), 'warmup_seconds': args.warmup,
          'last_process_sample_seconds': samples[-1]['seconds'] if samples else None,
          'telemetry_samples': len(telemetry), 'max_telemetry_gap_seconds': max(gaps, default=None),
          'javascript_errors': errors, 'allocator_samples': len(allocator),
          'contexts': sorted(set(t['context'] for t in telemetry)),
          'layouts': [name for name in ('halo','full') if any('hlLay-'+name in c for c in classes)],
          'warning_observed': any('hlOver' in c for c in classes),
          'node_range': [min((t['nodes'] for t in telemetry), default=0), max((t['nodes'] for t in telemetry), default=0)],
          'script_range': [min((t['scripts'] for t in telemetry), default=0), max((t['scripts'] for t in telemetry), default=0)],
          'host_pss_kib': trend(samples, 'Pss_kib') if samples and 'Pss_kib' in samples[0] else None,
          'host_private_dirty_kib':trend(samples,'Private_Dirty_kib') if samples and 'Private_Dirty_kib' in samples[0] else None,
          'host_anonymous_kib': trend(samples, 'Anonymous_kib') if samples and 'Anonymous_kib' in samples[0] else None,
          'opera_allocator_bytes': {key: trend(allocator,key) for key in ('allocated','free','arena','mmap','allocator_inuse')},
          'thread_range': [min((int(r['Threads']) for r in samples if r['seconds']>=args.warmup),default=0),max((int(r['Threads']) for r in samples if r['seconds']>=args.warmup),default=0)],
          'fd_range': [min((r['fds'] for r in samples if r['seconds']>=args.warmup),default=0),max((r['fds'] for r in samples if r['seconds']>=args.warmup),default=0)]}
window = report['opera_allocator_bytes']['allocator_inuse']
report['sufficient_allocator_window'] = bool(window and window['window_seconds']>=args.minimum_window)
outcome_path=args.run/'outcome.json'
outcome=json.loads(outcome_path.read_text()) if outcome_path.exists() else {}
report['runner_outcome']=outcome or None
report['feed_updates_observed']=outcome.get('feed_updates',samples[-1].get('requests',0) if samples else 0)
report['required_feed_updates']=outcome.get('required_feed_updates',max(1,int(((samples[-1]['seconds'] if samples else 0)-(telemetry[0]['seconds'] if telemetry else 0))*0.8)))
report['feed_update_pass']=report['feed_updates_observed']>=report['required_feed_updates']
post_gaps=[b['seconds']-a['seconds'] for a,b in zip(telemetry,telemetry[1:]) if a['seconds']>=args.warmup]
report['post_warmup_max_telemetry_gap_seconds']=max(post_gaps,default=None)
report['continuous_workload_pass'] = bool(telemetry and max(gaps,default=1000)<10 and not errors and report['feed_update_pass'])
report['limits'] = ['Original ARM Opera with Mesa and '+('original JCI GUI plus mock MMUI backend' if data.get('metadata',{}).get('original_gui') else 'mocked framework context')+', not native MMUI.',
                    'mallinfo covers the Opera allocator and dependent allocations, not isolated JavaScript heap.',
                    'Sampler adds one ARM thread and output file; compare timing against unsampled controls.',
                    'Host PSS includes QEMU; mmap is allocator virtual accounting, not resident memory.',
                    'A finite run cannot establish absence of a slow leak or explain a physical CMU reboot.']
(args.run / 'memory-summary.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
