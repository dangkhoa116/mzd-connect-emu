"""Extract native recorder evidence and check it independently of MCU completion."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--run',type=Path,required=True)
p.add_argument('--inputs',type=Path,required=True)
p.add_argument('--analyzer',type=Path,required=True,help='External Traffic tools/analyze_memory.py from the pinned checkout')
p.add_argument('--out',type=Path,required=True)
args=p.parse_args()
if args.out.exists():p.error('Choose a fresh output directory')
serial=(args.run/'serial.log').read_text(errors='replace')
probe=json.loads((args.run/'probe.json').read_text())
inputs=json.loads(args.inputs.read_text())
def block(label):
    found=re.search(r'^CMUEMU_MEMORY_'+label+r'_BEGIN\r?\n(.*?)^CMUEMU_MEMORY_'+label+r'_END\r?$',serial,re.M|re.S)
    if not found:raise ValueError('Missing complete recorder '+label)
    return found[1]
text=block('RECORDER')
records=[json.loads(line) for line in text.splitlines() if line.strip()]
samples=[row for row in records if row.get('kind')=='sample']
status=json.loads(block('STATUS'))
pressure_text=block('PRESSURE').strip()
pressure=json.loads(pressure_text) if pressure_text else None
args.out.mkdir(parents=True)
(args.out/'memory.jsonl').write_text(text)
(args.out/'status.json').write_text(json.dumps(status,indent=2)+'\n')
subprocess.run([sys.executable,str(args.analyzer),str(args.out),'--out',str(args.out/'summary.json')],check=True)
summary=json.loads((args.out/'summary.json').read_text())
critical=[r for r in samples if r['mode']=='critical']
checks={'samples_collected':len(samples)>=5,'valid_records':not summary['malformed_records'],
        'guest_completed':probe['guest_completed'],'opera_alive_at_end':probe['opera_alive_at_final_sample'],
        'recorder_observed':any(proc.get('role')=='recorder' for row in samples for proc in row['processes'].values()),
        'final_targeted_sync_succeeded':status['sync_ok'], 'no_reported_write_errors':status['write_errors']==0,
        'no_dropped_records':status['dropped_records']==0,'final_pending_buffer_empty':status['pending_bytes']==0,
        'recorder_stopped_cleanly':status.get('stopped') is True}
if inputs.get('memory_pressure'):
    checks.update({'native_gauge_alarm_observed':bool(critical) and max(r['gauge']['without_cache'] for r in critical)>90,
        'bounded_pressure_worker_observed':bool(pressure and 0<pressure['allocated_mib']<=880),
        'normal_after_pressure':bool(critical) and samples[-1]['mode']=='normal',
        'native_opera_and_mmui_observed_during_pressure':bool(critical) and all(
            {'opera','mmui'} <= {p.get('role') for p in row['processes'].values()} for row in critical)})
report={'checks':checks,'independent_recorder_checks_passed':all(checks.values()),
        'source_sha256':inputs['source_sha256'],'feed_selection':inputs['feed_selection'],
        'memory_pressure':pressure,'runtime_status':status,'summary':summary,
        'mcu_stop_reason':(probe.get('mcu') or {}).get('reason'),
        'complete_mcu':(probe.get('mcu') or {}).get('reason')=='spi-transport-closed',
        'scope':'Recorder evidence in a disposable ARM/Mesa snapshot guest. External analyzer is pinned separately. Independent pass does not imply complete MCU, physical CMU flash durability, or physical audio validation.'}
(args.out/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'checks':checks,'passed':report['independent_recorder_checks_passed'],'mcu':report['mcu_stop_reason']},indent=2))
raise SystemExit(0 if report['independent_recorder_checks_passed'] else 2)
