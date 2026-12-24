#!/usr/bin/env python3
"""Qtest the opt-in logical VR unit-copy subset; no firmware or physical GPU."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import struct
import subprocess
import tempfile
import time

GPU, COMMAND = 0x00134000, 0x10020000
SOURCE, DESTINATION = 0x10060000, 0x10070000
EVENT = 1 << 5
K9 = [
    [-206,979,-2719,10138,10138,-2719,979,-206,0],
    [-190,940,-2623,9465,10798,-2793,1009,-222,0],
    [-172,894,-2505,8779,11436,-2842,1029,-235,0],
    [-153,841,-2370,8085,12050,-2863,1039,-245,0],
    [-135,783,-2218,7387,12637,-2855,1038,-253,0],
    [-116,720,-2053,6689,13192,-2816,1025,-257,0],
    [-98,654,-1877,5994,13714,-2744,999,-258,0],
    [-81,585,-1692,5307,14196,-2637,960,-254,0],
    [-65,515,-1501,4631,14637,-2495,908,-246,0],
    [-50,444,-1306,3969,15034,-2316,842,-233,0],
    [-37,374,-1109,3326,15384,-2099,761,-216,0],
    [-25,304,-913,2703,15685,-1844,667,-193,0],
    [-16,237,-719,2105,15934,-1551,559,-165,0],
    [-9,172,-528,1532,16129,-1219,438,-131,0],
    [-4,111,-344,989,16270,-850,304,-92,0],
    [-1,53,-167,478,16355,-443,157,-48,0],
    [0,0,0,0,16384,0,0,0,0],
]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def state(register, value):
    return [0x08010000 | register//4, value]


def command_line(qemu, loop, enabled, draw=True, approx=False):
    command = [str(qemu), '-M', 'sabrelite', '-smp', '1', '-m', '1G',
               '-accel', 'tcg', '-display', 'none', '-serial', 'none',
               '-monitor', 'none', '-nic', 'none', '-qtest', 'stdio',
               '-qtest-log', '/dev/null',
               '-global', 'driver=fsl-imx6,property=cmu-gpu-fe-probe,value=on',
               '-global', 'driver=fsl-imx6,property=cmu-gpu-2d-pe20-probe,value=off']
    if draw:
        command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-draw-probe,value=on']
    if enabled:
        command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-vr-unit-copy-probe,value=on']
    if approx:
        command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-vr-filter-approx,value=on']
    return command + ['-device', f'loader,file={loop},addr=0x10010000,cpu-num=0,force-raw=on']


class Machine:
    def __init__(self, qemu, loop, output, enabled, approx=False):
        self.output = output
        output.mkdir()
        self.log_path = output/'qemu.log'
        self.log = self.log_path.open('w')
        self.command = command_line(qemu, loop, enabled, approx=approx)
        try:
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=self.log, bufsize=0)
        except Exception:
            self.log.close()
            raise
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.process.stdout, selectors.EVENT_READ)
        self.pending = bytearray()
        self.irqs = {}
        self.transcript = []
        try:
            self.query('irq_intercept_in /machine/soc/a9mpcore')
        except Exception:
            self.close()
            raise

    def query(self, command):
        self.process.stdin.write((command+'\n').encode())
        self.process.stdin.flush()
        deadline = time.monotonic()+3
        while True:
            while b'\n' not in self.pending:
                if not self.selector.select(max(0, deadline-time.monotonic())):
                    raise TimeoutError(command[:100])
                chunk = os.read(self.process.stdout.fileno(), 4096)
                if not chunk:
                    raise RuntimeError('QEMU closed qtest output: '+self.log_path.read_text()[-1000:])
                self.pending.extend(chunk)
            raw, _, rest = self.pending.partition(b'\n')
            self.pending[:] = rest
            reply = raw.decode().strip()
            if reply.startswith('IRQ '):
                _, level, number = reply.split()
                self.irqs[int(number)] = level == 'raise'
                self.transcript.append(['async', reply])
                continue
            if not reply.startswith('OK'):
                raise RuntimeError((command[:100], reply))
            def compact(text):
                return text if len(text)<200 else {'bytes':len(text), 'sha256':digest(text.encode()),
                                                   'prefix':text[:80]}
            self.transcript.append([compact(command), compact(reply)])
            return reply.split(maxsplit=1)[1] if ' ' in reply else None

    def read(self, address):
        return int(self.query(f'readl {address:#x}'), 16)

    def write(self, address, value):
        self.query(f'writel {address:#x} {value:#x}')

    def read_memory(self, address, size):
        raw = self.query(f'read {address:#x} {size:#x}')
        result = bytes.fromhex(raw[2:] if raw.startswith('0x') else raw)
        assert len(result)==size
        return result

    def write_memory(self, address, data):
        self.query(f'write {address:#x} {len(data):#x} 0x{data.hex()}')

    def submit(self, program):
        offset = self.log_path.stat().st_size
        self.write_memory(COMMAND, struct.pack('<%dI'%len(program), *program))
        self.write(GPU+0x654, COMMAND)
        self.write(GPU+0x658, 0x10000 | len(program)//2)
        deadline = time.monotonic()+3
        while not self.read(GPU+4):
            if time.monotonic()>deadline:
                raise TimeoutError('FE did not stop')
            time.sleep(.002)
        evidence = self.log_path.read_text()[offset:]
        stops = re.findall(r'CMU GPU1 FE stopped: result=(\d+) pc=(0x[0-9a-f]+) header=(0x[0-9a-f]+)', evidence)
        assert len(stops)==1, evidence[-1500:]
        result, pc, header = stops[0]
        return {'result':int(result), 'pc':int(pc,16), 'header':int(header,16)}

    def close(self):
        self.selector.close()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill(); self.process.wait()
        self.log.close()
        (self.output/'qtest.json').write_text(json.dumps(self.transcript, indent=2)+'\n')


def setup(axis, overrides=None, kernel=None):
    taps = [0]*154
    for row in range(17):
        taps[row*9+4] = 16384
    taps[153] = 0xbeef  # Final halfword is inert padding, not tap154.
    if kernel is not None:
        taps[:153] = [value & 0xffff for row in kernel for value in row]
    packed = [taps[index] | taps[index+1]<<16 for index in range(0,154,2)]
    registers = {
        0x1200:SOURCE, 0x1204:64, 0x1208:16, 0x120c:0x06000006,
        0x1228:DESTINATION, 0x122c:96, 0x1230:24, 0x1234:0x80000006,
        0x125c:0x20cccc, 0x126c:0, 0x127c:0, 0x1280:0,
        0x12bc:0, 0x12d0:0, 0x12d4:0, 0x12d8:0, 0x1300:0,
        0x12e8:0xffffffff, 0x12ec:0xffffffff,
        0x1224 if axis else 0x1220:0x10000, 0x12e4:0xfffffff4,
        0x1298:0x00010002, 0x129c:0x0005000a,
        0x12a0:0x28000, 0x12a4:0x18000,
        0x12a8:0x00020003, 0x12ac:0x0006000b,
    }
    registers.update(overrides or {})
    program = state(0x3800,1)+[0x084d0600]+packed
    for register,value in registers.items():
        program += state(register,value)
    return program


def case(machine, name, axis=0, overrides=None, kernel=None, success=False,
         event=True, mask=0xffffffff, expected_failure=None, kick=None,
         copy_rect=(2,1,3,2,8,4), follow_draw=False, scale=0x10000):
    machine.write(GPU+0x14, 0)
    assert machine.read(GPU+0x10)==0
    source = bytearray([0xd3]*2048)
    destination = bytearray([0xa5]*2048)
    # Distinct little-endian RGBA bytes, including nontrivial/nonzero alpha.
    for y in range(8):
        for x in range(16):
            for channel in range(4):
                source[128+y*64+x*4+channel]=(x*31+y*17+channel*53)&255
    machine.write_memory(SOURCE-128, source)
    machine.write_memory(DESTINATION-128, destination)
    ocram = bytes([0x69]*2048)
    machine.write_memory(0x00900080, ocram)
    dram_end = bytes([0x96]*4096)
    machine.write_memory(0x4ffff000, dram_end)
    mmio_guard = machine.read(GPU+0xcc)
    expected = bytearray(destination)
    if success:
        sx,sy,dx,dy,width,height=copy_rect
        for y in range(height):
            for x in range(width):
                # With center-delta taps a scaled line is its nearest pixel.
                along=((x if axis==0 else y)*scale+0x8000)>>16
                src=128+((y if axis==0 else along)+sy)*64+((along if axis==0 else x)+sx)*4
                dst=128+(y+dy)*96+(x+dx)*4
                expected[dst:dst+4]=source[src:src+4]
        if follow_draw:
            for y in range(2):
                for x in range(2):
                    src=128+y*64+x*4
                    dst=128+y*96+(x+12)*4
                    expected[dst:dst+4]=source[src:src+4]
    program = setup(axis, overrides, kernel)
    if follow_draw:
        # Seed ordinary-DRAW origin and clipping before VR. A local-state leak
        # would change or erase this separate subsequent2x2 raw BLIT.
        program += state(0x1210,0)+state(0x1260,0x0000000c)+state(0x1264,0x0002000e)
    kick_pc = COMMAND+len(program)*4
    program += state(0x1294, axis if kick is None else kick)
    if follow_draw:
        program += state(0x1234,0x80002006)+[0x20000100,0,0x0000000c,0x0002000e]
    if event:
        program += state(0x3804, 0x45)
    program += [0x10000000,0]
    machine.write(GPU+0x14, mask)
    stopped = machine.submit(program)
    actual = machine.read_memory(DESTINATION-128, len(destination))
    assert actual==bytes(expected), f'{name}: destination pixels/guards changed incorrectly'
    assert machine.read_memory(SOURCE-128,len(source))==bytes(source), name+': source changed'
    assert machine.read_memory(0x00900080,len(ocram))==ocram, name+': OCRAM changed'
    assert machine.read_memory(0x4ffff000,len(dram_end))==dram_end, name+': DRAM-end guard changed'
    assert machine.read(GPU+0xcc)==mmio_guard, name+': MMIO guard changed'
    if success:
        assert stopped['result']==2 and stopped['pc']==COMMAND+len(program)*4, (name,stopped)
        if event and not mask:
            assert not any(machine.irqs.values()), name+': masked EVENT asserted IRQ'
            machine.write(GPU+0x14, EVENT)
        if event:
            assert {number for number,raised in machine.irqs.items() if raised}=={10}, (name,machine.irqs)
            assert machine.read(GPU+0x10)==EVENT
            assert machine.read(GPU+0x10)==0
        else:
            assert machine.read(GPU+0x10)==0
        assert not any(machine.irqs.values()), (name,machine.irqs)
    else:
        assert stopped['result'] in (3,4) and stopped['pc']==kick_pc, (name,stopped,kick_pc)
        if expected_failure is not None:
            assert stopped['result']==expected_failure, (name,stopped)
        assert machine.read(GPU+0x10)==0 and not any(machine.irqs.values()), (name,machine.irqs)
    return {'pass':True,'axis':axis,'copy_expected':success,'event_in_program':event,
            'expected_source_sample_and_target_rect':list(copy_rect) if success else None,
            'follow_draw_proves_live_origin_clip_preserved':follow_draw,
            'event_masked_initially':mask==0,'stopped':stopped,
            'expected_stop_pc':COMMAND+len(program)*4 if success else kick_pc,
            'destination_sha256':digest(actual), 'source_sha256':digest(source),
            'all_pixel_and_guard_bytes_matched':True,
            'physical_gpu_validated':False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    args.out.mkdir(parents=True)
    qemu = args.qemu.resolve()
    initial_hash = digest(qemu.read_bytes())
    checks, commands = {}, {}
    machine = None
    error = None
    try:
        with tempfile.TemporaryDirectory(prefix='cmu-vr-unit-qtest-') as temporary:
            loop = Path(temporary)/'loop.bin'
            loop.write_bytes(struct.pack('<I',0xeafffffe))
            machine = Machine(qemu,loop,args.out/'enabled',True)
            commands['enabled']=machine.command
            checks['horizontal_delta_nonzero_origins_strides_mask_unmask_ack'] = case(
                machine,'H masked EVENT',success=True,mask=0)
            checks['vertical_delta_nonzero_origins_strides_event'] = case(
                machine,'V EVENT',axis=1,success=True)
            checks['copy_without_event_has_no_irq'] = case(
                machine,'H no EVENT',success=True,event=False)
            crop={0x12a0:0x38000,0x12a4:0x28000,
                  0x12a8:0x00030004,0x12ac:0x0005000a}
            crop_rect=(3,2,4,3,6,2)
            checks['cropped_horizontal_pixels_guards_event'] = case(
                machine,'cropped H',overrides=crop,success=True,copy_rect=crop_rect)
            checks['cropped_vertical_pixels_guards_event'] = case(
                machine,'cropped V',axis=1,overrides=crop,success=True,copy_rect=crop_rect)
            checks['cropped_copy_preserves_live_draw_origin_and_clip'] = case(
                machine,'cropped live-state preservation',overrides=crop,success=True,
                copy_rect=crop_rect,follow_draw=True,mask=0)
            balanced = [[0,0,0,0,16384,0,0,0,0] for _ in range(17)]
            balanced[7][4]-=1; balanced[7][5]+=1
            negatives = [
                ('k9_non_delta',{},K9,None,4),
                ('balanced_single_phase_non_delta',{},balanced,None,4),
                ('scaled_k1',{0x12ac:0x0006000f,0x1220:(7<<16)//11},None,None,4),
                ('format',{0x1234:0x80000004},None,None,4),
                ('alpha',{0x127c:1},None,None,4),
                ('fraction',{0x12a0:0x20000},None,None,4),
                ('one_pass',{},None,2,4),
                ('virtual_source',{0x1200:SOURCE|0x80000000},None,None,4),
                ('virtual_target',{0x1228:DESTINATION|0x80000000},None,None,4),
                ('overlap',{0x1228:SOURCE,0x122c:64,0x1230:16},None,None,4),
                ('ocram_source',{0x1200:0x00900100},None,None,3),
                ('ocram_target',{0x1228:0x00900100},None,None,3),
                ('mmio_source',{0x1200:GPU},None,None,3),
                ('mmio_target',{0x1228:GPU},None,None,3),
                ('late_source_span_outside_ram',{0x1200:0x4fffff00},None,None,3),
                ('late_target_span_outside_ram',{0x1228:0x4ffffe00},None,None,3),
            ]
            for name,overrides,kernel,kick,failure in negatives:
                checks[name]=case(machine,name,overrides=overrides,kernel=kernel,
                                  kick=kick,expected_failure=failure)
            crop_negatives=[
                ('cropped_origin_below_bbox_left',{0x12a0:0x18000},4),
                ('cropped_origin_below_bbox_top',{0x12a4:0x8000},4),
                ('cropped_origin_outside_bbox',{0x12a0:0xa8000},4),
                ('cropped_sample_right_beyond_bbox',{0x12a0:0x58000},4),
                ('cropped_sample_bottom_beyond_bbox',{0x12a4:0x48000},4),
                ('cropped_late_source_span_outside_ram',{0x1200:0x4fffff40},3),
                ('cropped_late_target_span_outside_ram',{0x1228:0x4ffffe80},3),
            ]
            for name,change,failure in crop_negatives:
                checks[name]=case(machine,name,overrides={**crop,**change},expected_failure=failure)
            machine.close(); machine=None
            machine=Machine(qemu,loop,args.out/'default-off',False)
            commands['default-off']=machine.command
            checks['default_off_delta_is_unsupported']=case(machine,'default-off',expected_failure=4)
            checks['default_off_cropped_delta_is_unsupported']=case(
                machine,'default-off cropped',overrides=crop,expected_failure=4)
            machine.close(); machine=None
            machine=Machine(qemu,loop,args.out/'approx',False,approx=True)
            commands['approx']=machine.command
            wide={0x12ac:0x0006000f,0x1220:(7<<16)//11}
            tall={0x12ac:0x0008000b,0x1224:(3<<16)//5}
            checks['approx_scaled_horizontal_pixels_guards_event']=case(
                machine,'approx H',overrides=wide,success=True,mask=0,
                copy_rect=(2,1,3,2,12,4),scale=wide[0x1220])
            checks['approx_scaled_vertical_pixels_guards_event']=case(
                machine,'approx V',axis=1,overrides=tall,success=True,
                copy_rect=(2,1,3,2,8,6),scale=tall[0x1224])
            checks['approx_late_target_span_outside_ram']=case(
                machine,'approx bounds',overrides={**wide,0x1228:0x4ffffe00},expected_failure=3)
            checks['approx_alone_leaves_unit_copy_unsupported']=case(
                machine,'approx unit',expected_failure=4)
            machine.close(); machine=None
            command=command_line(qemu,loop,True,draw=False)
            commands['missing-draw-realize']=command
            realize=subprocess.run(command,input=b'',capture_output=True,timeout=5)
            text=realize.stderr.decode(errors='replace')
            (args.out/'missing-draw.log').write_text(text)
            assert realize.returncode!=0 and 'requires cmu-gpu-2d-draw-probe' in text, text
            checks['unit_copy_without_draw_fails_realize']={'pass':True,'exit_code':realize.returncode}
            assert digest(qemu.read_bytes())==initial_hash, 'QEMU binary changed during checks'
    except Exception as failure:
        error=f'{type(failure).__name__}: {failure}'
    finally:
        if machine is not None:
            machine.close()
        result={'pass':error is None and len(checks)==36,'checks':checks,'error':error,
                'qemu_sha256':initial_hash,'commands':commands,
                'scope':'Synthetic ARM branch-to-self and qtest, no firmware. Opt-in logical '
                        'ARGB unit-copy with all17 center-delta phases, unit scale, physical '
                        'canonical RAM, bounded source subwindows, nonoverlap and atomic bounds. No physical GPU FIR, '
                        'prefetch/cache/fault order, timing or full-CMU validation. The approximate FIR is '
                        'checked with center-delta taps only; its edges and rounding are assumptions.',
                'physical_gpu_validated':False,'general_filtering_validated':False}
        (args.out/'checks.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'pass':result['pass'],'checks':list(checks),'error':error},indent=2))
    return 0 if result['pass'] else 1


if __name__=='__main__':
    raise SystemExit(main())
