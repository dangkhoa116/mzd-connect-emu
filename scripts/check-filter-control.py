"""Check VR decoding stops before pixels/events, including zero and nonzero sources."""
import argparse
import hashlib
import json
import os
import selectors
import struct
import subprocess
import tempfile
import time
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--qemu', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
args = parser.parse_args()
if args.out.exists():
    parser.error('Select a fresh output directory')
args.out.mkdir(parents=True)
checks = {}
transcript = []
gpu = 0x00134000
ram = 0x10020000
irq_levels = {}
pending_output = bytearray()
process = None
selector = selectors.DefaultSelector()

try:
    with tempfile.TemporaryDirectory(prefix='cmu-filter-qtest-') as temporary, (args.out / 'qemu.log').open('w') as log:
        loop = Path(temporary) / 'loop.bin'
        loop.write_bytes(struct.pack('<I', 0xeafffffe))
        # A synthetic ARM branch-to-self advances virtual timers; no guest
        # firmware is supplied or run. The packaged build has no qtest accel.
        command = [str(args.qemu.resolve()), '-M', 'sabrelite', '-smp', '1', '-m', '1G',
                   '-accel', 'tcg', '-display', 'none', '-serial', 'none', '-monitor', 'none',
                   '-nic', 'none', '-qtest', 'stdio', '-qtest-log', '/dev/null',
                   '-global', 'driver=fsl-imx6,property=cmu-gpu-fe-probe,value=on',
                   '-global', 'driver=fsl-imx6,property=cmu-gpu-2d-draw-probe,value=on',
                   '-global', 'driver=fsl-imx6,property=cmu-gpu-2d-pe20-probe,value=off',
                   '-device', f'loader,file={loop},addr=0x10010000,cpu-num=0,force-raw=on']
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=log, bufsize=0)
        selector.register(process.stdout, selectors.EVENT_READ)

        def query(command):
            process.stdin.write((command + '\n').encode())
            process.stdin.flush()
            deadline = time.monotonic() + 3
            while True:
                while b'\n' not in pending_output:
                    if not selector.select(max(0, deadline - time.monotonic())):
                        raise TimeoutError(command)
                    chunk = os.read(process.stdout.fileno(), 4096)
                    if not chunk:
                        raise RuntimeError('QEMU closed qtest output')
                    pending_output.extend(chunk)
                raw, _, remaining = pending_output.partition(b'\n')
                pending_output[:] = remaining
                reply = raw.decode().strip()
                if reply.startswith('IRQ '):
                    _, level, number = reply.split()
                    irq_levels[int(number)] = level == 'raise'
                    transcript.append(['async', reply])
                    continue
                break
            if not reply.startswith('OK'):
                raise RuntimeError((command, reply))
            transcript.append([command, reply])
            return int(reply.split()[1], 16) if len(reply.split()) > 1 else None

        def read(address):
            return query(f'readl {address:#x}')

        def write(address, value):
            query(f'writel {address:#x} {value:#x}')

        def words(address, data):
            for index, value in enumerate(data):
                write(address + index * 4, value)

        query('irq_intercept_in /machine/soc/a9mpcore')
        write(gpu+0x14,0x3fffffff)
        source,destination=0x10060000,0x10070000
        def state(reg,value):
            return [0x08010000 | (reg>>2),value]
        def submit(program):
            words(ram,program)
            write(gpu+0x654,ram)
            write(gpu+0x658,0x10000 | len(program)//2)
            deadline=time.monotonic()+3
            while not read(gpu+4) and time.monotonic()<deadline:
                time.sleep(.002)
            assert read(gpu+4)
        tail=state(0x3804,0x45)+[0x10000000,0]
        def setup(axis,padding=0):
            # Synthetic normalized center-tap kernel; this never executes.
            taps=[0]*154
            for row in range(17): taps[row*9+4]=16384
            taps[153]=padding
            packed=[taps[i] | taps[i+1]<<16 for i in range(0,154,2)]
            p=state(0x3800,1)+[0x084d0600]+packed
            if len(p)%2:p+=[0]
            for reg,value in ((0x1200,source),(0x1204,1024 if axis else 256),
                    (0x1208,256 if axis else 64),(0x120c,0x06000006),
                    (0x1228,destination),(0x122c,256 if axis else 1024),
                    (0x1230,64 if axis else 256),(0x1234,0x80000006),
                    (0x125c,0x20cccc),(0x1224 if axis else 0x1220,0x7bde if axis else 0x7efd),
                    (0x12e4,0xfffffff4),(0x1298,0),(0x129c,0x00100040 if axis else 0x00200040),
                    (0x12a0,0x8000),(0x12a4,0x8000),(0x12a8,0),(0x12ac,0x00200040 if axis else 0x00200080)):
                p+=state(reg,value)
            return p
        # START_MASK=1 preserves execution, so a later unrelated event can run.
        submit(state(0x3800,1)+state(0x1294,8)+tail)
        assert read(gpu+0x10)==1<<5
        checks['masked_start_is_no_kick']=True
        for axis in (0,1):
            for value in (0,0x01020304):
                write(source,value);write(destination,0xa55a9669)
                submit(setup(axis)+state(0x1294,axis)+tail)
                assert read(gpu+0x10)==0 and not irq_levels.get(10)
                assert read(destination)==0xa55a9669 and read(source)==value
                checks[f'axis_{axis}_source_{value:#x}_no_pixels_or_event']=True
        for name,value in (('one_pass',2),('reserved_bit',4)):
            submit(setup(1)+state(0x1294,value)+tail)
            assert read(gpu+0x10)==0 and read(destination)==0xa55a9669
            checks[name+'_no_completion']=True
        submit(setup(1,0xa5a5)+state(0x1294,1)+tail)
        assert read(gpu+0x10)==0 and read(destination)==0xa55a9669
        assert (args.out/'qemu.log').read_text().count('filter: decoded=1 execute=unsupported')==5
        checks['inert_padding_decodes_but_never_completes']=True
        submit(setup(1)+state(0x1234,0x80000004)+state(0x1294,1)+tail)
        assert read(gpu+0x10)==0 and read(destination)==0xa55a9669
        checks['unsupported_format_no_completion']=True
finally:
    selector.close()
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    result = {'pass': len(checks) == 9 and all(checks.values()), 'checks': checks,
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'scope': 'Synthetic ARM loop + qtest; VR plan decode only, all kicks stop without pixels/events',
              'transcript': transcript}
    (args.out / 'checks.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result['checks'], indent=2))
raise SystemExit(0 if result['pass'] else 1)
