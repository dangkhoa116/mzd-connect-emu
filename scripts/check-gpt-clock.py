"""Verify that the optional GPT clock probe preserves MMIO/timer behavior in qtest."""
import argparse
import hashlib
import json
import random
import selectors
import subprocess
from pathlib import Path

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--qemu',required=True)
p.add_argument('--baseline',help='Optional pre-probe QEMU binary for differential checking')
p.add_argument('--out',type=Path,default=Path('runs/gpt-clock-check.json'))
args=p.parse_args()

def exercise(binary,enabled,held_up=False):
    cmd=[binary,'-M','sabrelite','-accel','qtest','-display','none','-monitor','none',
         '-serial','none','-qtest','stdio','-qtest-log','/dev/null']
    if enabled:
        cmd+=['-global','driver=imx6.gpt,property=cmu-clock-probe,value=on']
    process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    selector=selectors.DefaultSelector();selector.register(process.stdout,selectors.EVENT_READ)
    digest=hashlib.sha256(); backward=[];reads=0; fired=[]
    def q(s):
        process.stdin.write(s+'\n');process.stdin.flush()
        if not selector.select(3):raise TimeoutError(s)
        answer=process.stdout.readline().strip()
        if not answer.startswith('OK'):raise RuntimeError((s,answer))
        digest.update((s+' '+answer+'\n').encode())
        return int(answer.split()[1],0) if len(answer.split())>1 else 0
    def w(offset,v):q(f'writel {0x02098000+offset:#x} {v:#x}')
    def counter():return q('readl 0x02098024')
    try:
        w(0,0x289);w(4,2);w(12,1)
        rng=random.Random(13);now=0;last=0
        for i in range(4000):
            now+=rng.randint(1,1000000);q(f'clock_set {now}')
            a=counter();reads+=1
            if a<last and last-a<22000000:backward.append([i,last,a])
            if i%3==0:w(16,(a+rng.randint(1000,40000))&0xffffffff)
            elif i%3==1:w(12,1)
            else:w(8,1)
            b=counter();reads+=1
            if b<a and a-b<22000000:backward.append([i,a,b])
            last=b
        # Cover natural 32-bit rollover and acknowledge/reprogram compare IRQs.
        for step in (195000000000,300000000,195225786000,1000000000):
            now+=step;q(f'clock_set {now}');a=counter();reads+=1
            w(8,0x3f);w(16,(a+22000)&0xffffffff)
        w(8,0x3f)
        a=counter();reads+=1
        w(16,(a-1000)&0xffffffff)
        assert q('readl 0x02098008') & 1 == 0, 'Past compare must not synthesize a completion IRQ'
        # The guest reads the counter and is held up before it writes the target.
        for delay,late in ((1000,2000),(1000,50000),(1000,10),(50000,100)) if held_up else ():
            w(8,0x3f);a=counter();now+=late*1000000000//22000000;q(f'clock_set {now}')
            w(16,(a+delay)&0xffffffff);fired.append(q('readl 0x02098008')&1)
            now+=100000*1000000000//22000000;q(f'clock_set {now}');fired.append(q('readl 0x02098008')&1)
    finally:
        selector.close();process.terminate();process.wait(timeout=5)
    stderr=process.stderr.read()
    return {'clock_probe':enabled,'reads':reads,'transcript_sha256':digest.hexdigest(),
            'unexpected_short_backsteps':backward,'fired':fired,'diagnostic_marker_seen':'CMUEMU_GPT_CLOCK_BACKSTEP_OBSERVED' in stderr,
            'late_compare_marker_seen':'CMUEMU_GPT_LATE_COMPARE_OBSERVED' in stderr,
            'long_gap_marker_seen':'CMUEMU_GPT_CLOCK_LONG_GAP_OBSERVED' in stderr}

plain=exercise(args.qemu,False);probe=exercise(args.qemu,True)
baseline=exercise(args.baseline,False) if args.baseline else None
held=exercise(args.qemu,False,True)
checks={'target_passed_while_held_up_fires_at_once':held['fired']==[1,1,1,1,0,1,0,1],
        'probe_preserves_transcript':plain['transcript_sha256']==probe['transcript_sha256'],
        'no_short_backsteps_in_qtest':not plain['unexpected_short_backsteps'],
        'no_false_probe_alarm_in_qtest':not probe['diagnostic_marker_seen'],
        'intentional_past_compare_logged':probe['late_compare_marker_seen'] and not plain['late_compare_marker_seen'],
        'intentional_long_gap_logged':probe['long_gap_marker_seen'] and not plain['long_gap_marker_seen'],
        'matches_baseline':baseline is None or baseline['transcript_sha256']==plain['transcript_sha256']}
out={'pass':all(checks.values()),'checks':checks,'plain':plain,'probe':probe,'baseline':baseline,'held_up':held['fired'],
     'scope':'Paused deterministic qtest, no firmware. Does not validate live icount/SMP monotonicity.'}
args.out.parent.mkdir(parents=True,exist_ok=True);args.out.write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out,indent=2))
raise SystemExit(0 if out['pass'] else 1)
