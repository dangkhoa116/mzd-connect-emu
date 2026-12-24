"""Compare two analyzed Traffic Alert runs without treating RSS as physical performance."""
import argparse
import json
from pathlib import Path
import statistics

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--baseline', type=Path, required=True)
p.add_argument('--candidate', type=Path, required=True)
p.add_argument('--baseline-label', required=True)
p.add_argument('--candidate-label', required=True)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.out.exists():
    p.error('Choose a fresh output directory')
reports = [json.loads(path.read_text()) for path in (args.baseline, args.candidate)]
labels = [args.baseline_label, args.candidate_label]
if labels[0] == labels[1]:
    p.error('Use distinct labels')
matching = {key: reports[0][key] == reports[1][key] for key in
            ('feed_selection', 'gps', 'voice', 'instrumentation', 'warmup_seconds')}
matching.update({key: reports[0]['source_sha256'][key] == reports[1]['source_sha256'][key]
                 for key in ('speedmap.bin', 'speedmap-cmd.lua', 'start.sh', 'harness.lua', 'monitor.js')})
if not all(matching.values()):
    p.error('Unmatched workload: ' + ', '.join(key for key, value in matching.items() if not value))

def points(report, name):
    result = []
    for sample in report['samples']:
        proc = sample.get(name) if name in ('opera', 'daemon') else next(
            (item for item in sample['services'] if item.get('name') == name), None)
        if proc and proc.get('rss_kib') is not None:
            result.append((sample['seconds'], proc['rss_kib']))
    return result

comparison = {}
for name in ('opera', 'daemon', 'L_jciMMUI', 'L_jciVBS'):
    values = []
    for label, report in zip(labels, reports):
        metric = report['process_metrics_after_warmup'][name]
        window = [rss for seconds, rss in points(report, name) if seconds >= report['warmup_seconds']]
        if not window:
            p.error('No warm process samples: ' + name)
        values.append({'label': label, **metric, 'median_rss_kib': statistics.median(window)})
    change = values[1]['median_rss_kib'] - values[0]['median_rss_kib']
    comparison[name] = {'runs': values, 'candidate_minus_baseline_median_kib': change,
                        'candidate_minus_baseline_median_percent': 100 * change / values[0]['median_rss_kib']}
result = {'labels': labels, 'matching_workload_fields': matching, 'processes': comparison,
          'runs': [{key: report[key] for key in ('duration_sampled_seconds', 'window_seconds',
                   'warmup_seconds', 'passed', 'checks', 'browser_errors',
                   'browser_error_occurrences_capped_at_16', 'widget_node_counts_by_layout',
                   'max_telemetry_gap_after_warmup_seconds', 'mcu_stop_reason')} for report in reports],
          'scope': 'One finite observation per version, generic ARM Linux and Mesa. Hardware/build matching requires separate provenance. No CPU, FPS, physical Vivante or audio performance measurement; RSS differences do not establish a leak or a statistically significant optimization.'}
for row, report in zip(result['runs'], reports):
    row['max_sampled_zombies'] = max(sample['zombies'] for sample in report['samples'])
    row['max_sampled_processes'] = max(sample['processes'] for sample in report['samples'])
    row['final_temporary_files_bytes'] = report['samples'][-1]['files']
    row['script_count_range_after_warmup'] = report['script_count_range_after_warmup']
args.out.mkdir(parents=True)
(args.out / 'comparison.json').write_text(json.dumps(result, indent=2) + '\n')

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True, constrained_layout=True)
for name, axis in zip(('opera', 'daemon'), axes):
    for label, report in zip(labels, reports):
        data = [(s, rss) for s, rss in points(report, name) if s >= report['warmup_seconds']]
        axis.plot([s / 60 for s, _ in data], [rss / 1024 for _, rss in data], label=label)
    axis.set_ylabel(name + ' RSS (MiB)')
    axis.grid(alpha=.25)
    axis.legend()
axes[-1].set_xlabel('Guest minutes from first process sample')
fig.suptitle('Traffic Alert / native Opera and services / QL13 synthetic GPS\n'
             'Single runs; first ' + str(reports[0]['warmup_seconds']) +
             ' s excluded; MCU completion recorded separately', fontsize=11)
for suffix in ('.png', '.svg'):
    target = args.out / ('memory-comparison' + suffix)
    fig.savefig(target, dpi=150)
    if suffix == '.svg':
        target.write_text('\n'.join(line.rstrip() for line in target.read_text().splitlines()) + '\n')
print(json.dumps({name: {k: v for k, v in row.items() if k != 'runs'}
                  for name, row in comparison.items()}, indent=2))
