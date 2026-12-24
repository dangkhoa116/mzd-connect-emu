"""Plot sanitized daemon analyses; requires matplotlib, no firmware inputs."""
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('analyses',nargs='+',type=Path)
p.add_argument('--out',type=Path,required=True)
args=p.parse_args()
fig,axes=plt.subplots(2,2,figsize=(12,8),layout='constrained')
failed=False
for path in args.analyses:
    d=json.loads(path.read_text())
    failed=failed or not d['pass']
    name=path.stem
    samples=d['samples']
    t=[s['seconds']/60 for s in samples]
    line,=axes[0,0].plot(t,[s['rss_kib']/1024 for s in samples],label=name)
    color=line.get_color()
    axes[0,1].plot(t,[(s['cached_kib']-samples[0]['cached_kib'])/1024 for s in samples],label=name,color=color)
    axes[1,0].plot(t,[s['files']['drive.log']/1024 for s in samples],label=f'{name} active',color=color)
    axes[1,0].plot(t,[s['files']['drive.log.1']/1024 for s in samples],label=f'{name} rotated',color=color,linestyle='--')
    m=d['module_samples']
    if d['inputs']['module_seconds']:
        axes[1,1].plot([s['seconds']/3600 for s in m],[s['lua_heap_kib']/1024 for s in m],label=name,color=color)
        g=d['module_after_gc']
        axes[1,1].scatter([g['seconds']/3600],[g['lua_heap_kib']/1024],marker='v',s=65,color=color,
                      label=f'{name} final GC (cache max {d["module"]["max_cache_tiles"]})')
titles=['Live daemon guest RSS','Guest Linux file cache, change since first sample',
        'Live drive log rotation','Separate Lua module loop (automatic GC)']
ylabels=['MiB','MiB','KiB','Lua heap MiB, includes trace']
for ax,title,ylabel in zip(axes.flat,titles,ylabels):
    ax.set_title(title,fontsize=11)
    ax.set_ylabel(ylabel)
    ax.set_xlabel('Guest uptime minutes' if ax is not axes[1,1] else 'Synthetic fix hours')
    ax.grid(alpha=.25)
    ax.legend(fontsize=8)
axes[1,0].axhline(200000/1024,color='gray',linestyle=':',linewidth=1)
fig.suptitle('Original ARM Lua / CMU kernel — synthetic QL13 memory workload\n'+
             ('Some live cadence checks FAILED; see case reports. ' if failed else '')+
             'No native GUI, LDS or audio',fontsize=12)
args.out.parent.mkdir(parents=True,exist_ok=True)
fig.savefig(args.out,dpi=160)
