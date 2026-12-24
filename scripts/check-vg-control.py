"""Exercise real QEMU VG MMIO, legacy page walks and GIC delivery without firmware."""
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
vg = 0x02204000
ram = 0x10020000
table = 0x10030000
irq_levels = {}
pending_output = bytearray()
process = None
selector = selectors.DefaultSelector()

try:
    with tempfile.TemporaryDirectory(prefix='cmu-vg-qtest-') as temporary, (args.out / 'qemu.log').open('w') as log:
        loop = Path(temporary) / 'loop.bin'
        loop.write_bytes(struct.pack('<I', 0xeafffffe))
        # A synthetic ARM branch-to-self advances virtual timers; no guest
        # firmware is supplied or run. The packaged build has no qtest accel.
        command = [str(args.qemu.resolve()), '-M', 'sabrelite', '-smp', '1', '-m', '1G',
                   '-accel', 'tcg', '-display', 'none', '-serial', 'none', '-monitor', 'none',
                   '-nic', 'none', '-qtest', 'stdio', '-qtest-log', '/dev/null',
                   '-global', 'driver=fsl-imx6,property=cmu-gpu-fe-probe,value=on',
                   '-global', 'driver=fsl-imx6,property=cmu-gpu-vg-control-probe,value=on',
                   '-global', 'driver=fsl-imx6,property=cmu-gpu-event-control-probe,value=on',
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

        def execute(address, count):
            write(vg + 0x500, address)
            write(vg + 0x504, count)
            deadline = time.monotonic() + 3
            while not read(vg + 4) and time.monotonic() < deadline:
                time.sleep(.002)
            assert read(vg + 4), 'VG did not stop within the bound'

        assert read(vg + 0x1c) == 1 << 28
        assert read(0x0013001c) == 0 and read(0x0013401c) == 0
        checks['feature_isolated_to_explicit_vg_mode'] = True
        # Observe the actual GIC input, independent of secure distributor
        # register visibility. VG is SPI11 (architectural interrupt43).
        query('irq_intercept_in /machine/soc/a9mpcore')
        write(vg + 0x14, 0)
        words(ram, [7, 0])
        execute(ram, 1)
        assert not irq_levels.get(11, False), 'Masked event asserted the GIC line'
        write(vg + 0x14, 1 << 7)
        assert irq_levels.get(11), 'Unmasking a pending event must assert VG IRQ'
        assert read(vg + 0x10) == 1 << 7
        assert read(vg + 0x10) == 0
        assert not irq_levels.get(11), 'ACK must lower the GIC input'
        checks['masked_event_and_read_to_clear_gic_delivery'] = True
        write(vg + 0x14, 0xfffffffe)
        words(ram, [0x30010e01, 4, 0x50000001, ram + 0x40])
        words(ram + 0x40, [8, 0])
        execute(ram, 2)
        assert read(vg + 0x10) == (1 << 4) | (1 << 8)
        checks['state_event_fetch_end'] = True
        words(ram, [0x30010e01, 0x5e, 13, 0])
        execute(ram, 2)
        assert read(vg + 0x10) == (1 << 30) | (1 << 13)
        checks['original_power_stall_slot30_and_end13'] = True
        words(ram, [31, 0])
        execute(ram, 1)
        assert read(vg + 0x10) == 0
        checks['bus_error_is_not_a_success_event'] = True
        words(ram, [0x60000001, ram + 0x40, 9, 0])
        words(ram + 0x40, [0x70000000, 0])
        execute(ram, 2)
        assert read(vg + 0x10) == 1 << 9
        checks['call_return_end'] = True
        words(ram, [0x30010001, 0xdeadbeef, 10, 0])
        execute(ram, 2)
        assert read(vg + 0x10) == 0
        checks['unsupported_state_cannot_complete_later_end'] = True
        words(ram, [0x90000002, ram, 10, 0])
        execute(ram, 2)
        assert read(vg + 0x10) == 0
        checks['restart_is_not_a_fake_fetch_or_completion'] = True
        words(ram, [11, 0])
        write(table, ram)
        for offset in (0x400, 0x404, 0x408, 0x40c, 0x410):
            write(vg + offset, table)
        execute(2, 1)  # index0, virtual tag10; raw PTE -> physical RAM.
        assert read(vg + 0x10) == 1 << 11
        checks['legacy_vg_page_walk'] = True
        write(table, 0xffffffff)
        execute(2, 1)
        assert read(vg + 0x10) == 0
        checks['invalid_page_cannot_complete'] = True
        # Restore a different live mapping; no invented stale TLB entry.
        words(ram + 0x1000, [12, 0])
        write(table, ram + 0x1000)
        execute(2, 1)
        assert read(vg + 0x10) == 1 << 12
        checks['guest_page_table_edits_visible'] = True
        write(vg + 0x14, 0xffffffff)
        words(ram, [0, 0])
        execute(ram, 1)
        assert read(vg + 0x10) == 0
        checks['end_zero_not_normal_completion'] = True
        generic = 0x00130000

        def execute_generic(address, count):
            write(generic + 0x654, address)
            write(generic + 0x658, 0x10000 | count)
            deadline = time.monotonic() + 3
            while not read(generic + 4) and time.monotonic() < deadline:
                time.sleep(.002)
            assert read(generic + 4)

        write(generic + 0x14, 0)
        words(ram, [0x08010e01, 0x40, 0x10000000, 0])
        execute_generic(ram, 2)
        assert not irq_levels.get(9, False)
        write(generic + 0x14, 1)
        assert irq_levels.get(9)
        assert read(generic + 0x10) == 1
        assert not irq_levels.get(9)
        checks['generic_event_zero_mask_ack_and_gic'] = True
        # Unknown3D work must stop before a later normal completion event.
        words(ram, [0x28000000, 0, 0x08010e01, 0x40, 0x10000000, 0])
        execute_generic(ram, 3)
        assert read(generic + 0x10) == 0 and not irq_levels.get(9)
        checks['generic_unsupported_3d_cannot_complete'] = True
        words(ram, [0x08050100, table, table, table, table, table,
                    0x08010e01, 0x40, 0x10000000, 0])
        execute_generic(ram, 5)
        assert read(generic + 0x10) == 1
        assert read(generic + 0x400) == table
        words(ram, [0x08010e01, 0x40, 0x10000000, 0])
        write(table, ram)
        execute_generic(0x80000000, 2)
        assert read(generic + 0x10) == 1
        checks['generic_load_state_mmu_and_virtual_command_fetch'] = True
finally:
    selector.close()
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    result = {'pass': len(checks) == 15 and all(checks.values()), 'checks': checks,
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'scope': 'Synthetic ARM loop + qtest; real VG/MMU/GIC model, no firmware, draw or physical timing claim',
              'transcript': transcript}
    (args.out / 'checks.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result['checks'], indent=2))
raise SystemExit(0 if result['pass'] else 1)
