"""Plot sampled gauge inputs and independent recorder RSS from a native guest."""
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--samples',type=Path,required=True)
p.add_argument('--out',type=Path,required=True)
args=p.parse_args()
rows=[json.loads(line) for line in args.samples.read_text().splitlines() if line.strip()]
rows=[r for r in rows if r.get('kind')=='sample']
if not rows: p.error('No samples')
rows.sort(key=lambda r:r['t'])
fig,axes=plt.subplots(3,1,figsize=(10,7),sharex=True,constrained_layout=True)
for key,label in [('with_cache','Including cache'),('without_cache','Without cache')]:
    axes[0].plot([r['t'] for r in rows],[r['gauge'][key] for r in rows],label=label)
axes[0].axhline(80,color='orange',linestyle='--',linewidth=.8)
axes[0].axhline(90,color='red',linestyle='--',linewidth=.8)
axes[0].set_ylabel('Native MEM gauge (%)');axes[0].set_ylim(0,105)
for key,label in [('anon','Anonymous'),('shmem','Shared / tmpfs')]:
    axes[1].plot([r['t'] for r in rows],[r['mem'].get(key,0)/1024 for r in rows],label=label)
axes[1].set_ylabel('System memory (MiB)')
points=[(r['t'],proc['rss']/1024) for r in rows for proc in r['processes'].values()
        if proc.get('role')=='recorder' and proc.get('rss') is not None]
axes[2].plot([x for x,_ in points],[y for _,y in points],label='Recorder RSS')
axes[2].set_ylabel('Recorder RSS (MiB)');axes[2].set_xlabel('Guest uptime (seconds)')
for axis in axes:axis.legend(loc='best');axis.grid(alpha=.25)
fig.suptitle('Original Opera/MMUI / isolated ARM guest / bounded anonymous allocation\n'
             'MCU peer did not complete; no physical CMU durability or CPU claim',fontsize=10)
args.out.parent.mkdir(parents=True,exist_ok=True)
for extension in ('.png','.svg'):
    target=Path(str(args.out)+extension);fig.savefig(target,dpi=150)
    if extension=='.svg':target.write_text('\n'.join(line.rstrip() for line in target.read_text().splitlines())+'\n')
print(str(args.out)+'.png')
