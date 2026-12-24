"""Plot guest process RSS from a native Traffic Alert test summary."""
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--summary', type=Path, required=True)
p.add_argument('--out', type=Path, required=True, help='Output prefix for PNG and SVG')
args = p.parse_args()
report = json.loads(args.summary.read_text())
samples = report['samples']
fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True, constrained_layout=True)
for name, axis in [('opera', axes[0]), ('L_jciMMUI', axes[1]), ('L_jciVBS', axes[1]), ('daemon', axes[1])]:
    points = []
    for sample in samples:
        proc = sample.get(name) if name in ('opera', 'daemon') else next((item for item in sample['services'] if item.get('name') == name), None)
        if proc and proc.get('rss_kib') is not None:
            points.append((sample['seconds'] / 60, proc['rss_kib'] / 1024))
    axis.plot([x for x, _ in points], [y for _, y in points], label=name, linewidth=1.6)
for axis in axes:
    axis.axvspan(0, report['warmup_seconds'] / 60, color='gray', alpha=.12)
    axis.set_ylabel('Guest RSS (MiB)')
    axis.grid(alpha=.25)
    axis.legend(loc='best')
axes[1].set_xlabel('Elapsed guest minutes from first process sample')
axes[0].set_title('Traffic Alert / original Opera and MMUI / QL13 synthetic GPS')
subtitle = 'Generic ARM Linux + Mesa; shaded interval excluded from trend fit'
if report.get('mcu_stop_reason') not in (None, 'spi-transport-closed'):
    subtitle += '\nMCU did not complete: ' + report['mcu_stop_reason']
fig.suptitle(subtitle, fontsize=10)
args.out.parent.mkdir(parents=True, exist_ok=True)
for suffix in ('.png', '.svg'):
    target = Path(str(args.out) + suffix)
    fig.savefig(target, dpi=150)
    if suffix == '.svg':
        target.write_text('\n'.join(line.rstrip() for line in target.read_text().splitlines()) + '\n')
print(str(args.out) + '.png')
