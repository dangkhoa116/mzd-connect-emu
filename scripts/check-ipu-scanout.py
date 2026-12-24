"""Check diagnostic IPU1 CPMEM scanout against exact QEMU PPM pixels."""
import argparse
import hashlib
import json
import os
import selectors
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--qemu', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--with-2d', action='store_true', help='Also check FE2D -> RAM -> IPU pixels')
parser.add_argument('--walker-fields', '--captured-setup', dest='walker_fields', action='store_true',
                    help='Check documented block/walker fields; captured-setup is a deprecated CLI alias')
args = parser.parse_args()
if args.walker_fields and not args.with_2d:
    parser.error('--walker-fields requires --with-2d')
if args.out.exists():
    parser.error('Select a fresh output directory')
args.out.mkdir(parents=True)
checks, transcript = {}, []
process = None
selector = selectors.DefaultSelector()
pending = bytearray()
irq_levels = {}
base, channel, bit = 0x02400000, 0x027005c0, 1 << 23
try:
    with tempfile.TemporaryDirectory(prefix='cmu-ipu-qtest-') as temporary, (args.out / 'qemu.log').open('w') as log:
        qmp_path = str(Path(temporary) / 'qmp.sock')
        command = [str(args.qemu.resolve()), '-M', 'sabrelite', '-smp', '1', '-m', '1G',
                   '-display', 'none', '-serial', 'none', '-monitor', 'none', '-nic', 'none',
                   '-qtest', 'stdio', '-qtest-log', '/dev/null', '-qmp', f'unix:{qmp_path},server=on,wait=off',
                   '-global', 'driver=fsl-imx6,property=cmu-ipu-scanout-probe,value=on']
        if args.with_2d:
            loop = Path(temporary) / 'loop.bin'
            loop.write_bytes(struct.pack('<I', 0xeafffffe))
            command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-draw-probe,value=on',
                        '-device', f'loader,file={loop},addr=0x10010000,cpu-num=0,force-raw=on']
        else:
            command += ['-S']
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, bufsize=0)
        selector.register(process.stdout, selectors.EVENT_READ)

        def query(command):
            process.stdin.write((command + '\n').encode())
            process.stdin.flush()
            deadline = time.monotonic() + 3
            while True:
                while b'\n' not in pending:
                    if not selector.select(max(0, deadline - time.monotonic())):
                        raise TimeoutError(command)
                    chunk = os.read(process.stdout.fileno(), 4096)
                    if not chunk:
                        raise RuntimeError('QEMU closed qtest output')
                    pending.extend(chunk)
                raw, _, remaining = pending.partition(b'\n')
                pending[:] = remaining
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

        def write(address, value):
            query(f'writel {address:#x} {value:#x}')

        def read(address):
            return query(f'readl {address:#x}')

        def words(address, values):
            for index, value in enumerate(values):
                write(address + index * 4, value)

        # Force machine realization before connecting to QMP.
        assert read(base + 0x208004) == 0
        with socket.socket(socket.AF_UNIX) as qmp:
            qmp.settimeout(3)
            qmp.connect(qmp_path)
            stream = qmp.makefile('rwb', buffering=0)
            assert 'QMP' in json.loads(stream.readline())

            def monitor(name, arguments=None):
                request = {'execute': name}
                if arguments:
                    request['arguments'] = arguments
                stream.write((json.dumps(request) + '\n').encode())
                while True:
                    reply = json.loads(stream.readline())
                    if 'event' not in reply:
                        break
                if 'error' in reply:
                    raise RuntimeError(reply)
                return reply['return']

            def pixels(name):
                path = args.out.resolve() / (name + '.qemu.ppm')
                monitor('screendump', {'filename': str(path)})
                data = path.read_bytes()
                magic, dimensions, maximum, rgb = data.split(b'\n', 3)
                assert magic == b'P6' and maximum == b'255'
                width, height = map(int, dimensions.split())
                # Pinned QEMU ppm_save writes Pixman's four-byte-aligned
                # line stride, even for P6. Retain that raw dump and save a
                # canonical PPM for ordinary image readers.
                stride = (width * 3 + 3) & ~3
                assert len(rgb) == stride * height
                rgb = b''.join(rgb[y * stride:y * stride + width * 3] for y in range(height))
                (args.out / (name + '.ppm')).write_bytes(
                    b'P6\n%d %d\n255\n' % (width, height) + rgb)
                return width, height, rgb

            monitor('qmp_capabilities')
            # Independent literal 2x2 RGB32, stride12, EBA0=0x10020000,
            # EBA1=0x10021000; three reserved words after each160-bit word.
            cpmem = [0, 0, 0, 0x20000000, 0x00000400, 0, 0, 0,
                     0x02004000, 0x00400840, 0x00e00000, 0xfff002c0, 0x00006208, 0, 0, 0]
            words(channel, cpmem)
            words(0x10020000, [0x01ff0000, 0x0200ff00, 0xa5a5a5a5, 0x030000ff, 0x04ffffff])
            words(0x10021000, [0x11010203, 0x22040506, 0xb6b6b6b6, 0x33070809, 0x440a0b0c])
            write(base + 0x200268, bit)
            assert read(base + 0x200268) == bit
            checks['disabled_idmac_preserves_ready'] = True
            write(base + 0x208004, bit)
            assert read(base + 0x200268) == 0
            assert pixels('rgb32-buffer0') == (2, 2, bytes.fromhex('ff000000ff000000ffffffff'))
            checks['rgb32_stride_alpha_and_literal_pixels'] = True
            write(base + 0x200270, bit)
            assert read(base + 0x200270) == 0
            previous = pixels('rgb32-buffer1')
            assert previous == (2, 2, bytes(range(1, 13)))
            checks['explicit_second_buffer'] = True
            write(channel + 12, cpmem[3] | 0x800)  # Unsupported BPP1.
            write(base + 0x200268, bit)
            assert read(base + 0x200268) == bit
            assert pixels('unsupported-keeps-frame') == previous
            checks['unsupported_format_preserves_ready_and_frame'] = True
            write(channel + 12, cpmem[3])
            write(channel + 32, 0x02000000)  # EBA0=0x10000000, valid RAM.
            write(channel + 32, 0x00000000)  # EBA0=0, outside guest RAM.
            write(base + 0x208004, bit)
            assert read(base + 0x200268) == bit
            assert pixels('fault-keeps-frame') == previous
            checks['invalid_dma_preserves_ready_and_frame'] = True
            # RGB565 2x2 stride6, same physical buffers. Row padding is ignored.
            cpmem[3], cpmem[11], cpmem[12] = 0x20001800, 0xf2c00140, 0x00082ca0
            words(channel, cpmem)
            words(0x10020000, [0x07e0f800, 0x001fa5a5, 0x0000ffff])
            write(base + 0x208004, bit)
            assert read(base + 0x200268) == 0
            assert pixels('rgb565') == (2, 2, bytes.fromhex('ff000000ff000000ffffffff'))
            checks['rgb565_exact_expansion_and_stride'] = True
            write(base + 0x200268, 1 << 22)
            assert read(base + 0x200268) == 0
            checks['other_channels_do_not_report_completion'] = True
            if args.with_2d:
                gpu, commands = 0x00134000, 0x10040000
                query('irq_intercept_in /machine/soc/a9mpcore')
                write(gpu + 0x14, 0x3fffffff)

                def state(reg, value):
                    return [0x08010000 | (reg >> 2), value]

                def submit(program, address=commands):
                    assert len(program) % 2 == 0
                    words(commands, program)
                    write(gpu + 0x654, address)
                    write(gpu + 0x658, 0x10000 | (len(program) // 2))
                    deadline = time.monotonic() + 3
                    while not read(gpu + 4) and time.monotonic() < deadline:
                        time.sleep(.002)
                    assert read(gpu + 4), '2D did not stop within the bound'

                def setup(blit=False, destination=0x10020000):
                    return (state(0x3800, 1) + state(0x1228, destination) + state(0x122c, 32) +
                            state(0x1234, 0x2006 if blit else 6) +
                            state(0x125c, 0x20cccc if blit else 0x200000) +
                            state(0x1260, 0) + state(0x1264, 0x00020002) + state(0x12c0, 0x7f123456))

                draw = [0x20000100, 0, 0, 0x00020002]
                tail = state(0x3804, 0x45) + [0x10000000, 0]
                submit(setup() + draw + tail)
                assert irq_levels.get(10), '2D event did not reach GIC SPI10'
                assert read(gpu + 0x10) == 1 << 5
                assert not irq_levels.get(10)
                for offset in (0, 4, 32, 36):
                    assert read(0x10020000 + offset) == 0x7f123456
                cpmem[3], cpmem[11], cpmem[12] = 0x20000000, 0xfff007c0, 0x00006208
                words(channel, cpmem)
                write(base + 0x200268, bit)
                assert pixels('2d-clear-ipu') == (2, 2, bytes.fromhex('123456') * 4)
                checks['fe2d_clear_ram_gic_and_ipu_pixels'] = True

                words(0x10021000, [0x01ff0000, 0x0200ff00])
                words(0x10021020, [0x030000ff, 0x04ffffff])
                source = (state(0x1200, 0x10021000) + state(0x1204, 32) +
                          state(0x120c, 0x06000000) + state(0x1210, 0))
                blit = setup(True) + source + draw + tail
                # Command fetch uses original legacy3D tagbit31 and raw PTE.
                write(0x10050000, commands)
                write(gpu + 0x400, 0x10050000)
                submit(blit, 0x80000000)
                assert read(gpu + 0x10) == 1 << 5
                write(base + 0x200268, bit)
                previous = pixels('2d-blit-mmu-ipu')
                assert previous == (2, 2, bytes.fromhex('ff000000ff000000ffffffff'))
                checks['mmu_command_fetch_blit_and_ipu_pixels'] = True

                # Unsupported tiled state stops before DRAW and later event.
                submit(setup(True) + source + state(0x1234, 0x2106) + draw + tail)
                assert read(gpu + 0x10) == 0
                write(base + 0x200268, bit)
                assert pixels('2d-rejected-keeps-frame') == previous
                checks['unsupported_draw_has_no_event_or_pixel_change'] = True

                # Last pixel lies outside RAM: earlier prepares cannot commit.
                write(0x4fffffe0, 0xaabbccdd)
                submit(setup(destination=0x4fffffe0) + draw + tail)
                assert read(gpu + 0x10) == 0
                assert read(0x4fffffe0) == 0xaabbccdd
                checks['late_draw_fault_is_transactional'] = True

                submit(setup(destination=0x80000000) + draw + tail)
                assert read(gpu + 0x10) == 0
                checks['virtual_pixel_buffer_is_explicitly_unsupported'] = True
                if args.walker_fields:
                    def configured(block=0x30003, config=0x80000006):
                        return setup() + state(0x1324, block) + state(0x1234, config) + draw + tail

                    for block in (0, 0x30003, 0x30008, 0x40003, 0x40008, 0x80008):
                        submit(configured(block))
                        assert read(gpu + 0x10) == 1 << 5
                        write(base + 0x200268, bit)
                        previous = pixels('block-' + hex(block))
                        assert previous == (2, 2, bytes.fromhex('123456') * 4)
                    checks['documented_blocks_and_walker_without_preset'] = True
                    submit(configured(config=6))
                    assert read(gpu + 0x10) == 1 << 5
                    write(base + 0x200268, bit)
                    assert pixels('walker-disabled') == previous
                    checks['walker_bit_off_preserves_linear_clear'] = True
                    for label, block, config in (
                        ('unsupported_width_exponent', 0x30009, 0x80000006),
                        ('unsupported_height_exponent', 0x90003, 0x80000006),
                        ('unsupported_destination_flag', 0x30003, 0xa0000006),
                        ('unsupported_line', 0x30003, 0x80001006)):
                        submit(configured(block, config))
                        assert read(gpu + 0x10) == 0
                        write(base + 0x200268, bit)
                        assert pixels('reject-' + label) == previous
                        checks['documented_reject_' + label] = True
                    submit(setup(True) + source + state(0x120c, 0x06008006) + draw + tail)
                    assert read(gpu + 0x10) == 0
                    write(base + 0x200268, bit)
                    assert pixels('reject-mono') == previous
                    checks['walker_bit_does_not_implement_mono_blit'] = True
finally:
    selector.close()
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    result = {'pass': len(checks) == (19 if args.walker_fields else 12 if args.with_2d else 7) and all(checks.values()), 'checks': checks,
              'walker_fields': args.walker_fields, 'captured_setup_probe': False,
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'scope': 'Synthetic CPMEM/MMIO and exact PPM pixels; Linux v4.19-derived IPUv3H diagnostic only; no original CMU scanout, DI timing or EOF IRQ claim',
              'transcript': transcript}
    (args.out / 'checks.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(checks, indent=2))
raise SystemExit(0 if result['pass'] else 1)
