"""Exercise patched device MMIO through QEMU qtest; no firmware input needed."""
import argparse
import json
import selectors
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--qemu', required=True)
parser.add_argument('--check-gpu-reset', action='store_true', help='Check inert reset control and absence of command completion')
parser.add_argument('--check-vip', action='store_true', help='Also check the optional synthetic SPI framing probe')
parser.add_argument('--gpu-2d-model', type=lambda value: int(value, 0),
                    help='Check an explicit synthetic read-only 2D identity; requires --check-gpu-reset')
parser.add_argument('--out', type=Path, default=Path('runs/device-model-check.json'))
args = parser.parse_args()
if args.gpu_2d_model is not None and (not args.check_gpu_reset or not 1 <= args.gpu_2d_model <= 0xffffffff):
    parser.error('--gpu-2d-model requires GPU reset checks and a nonzero uint32')
command = [args.qemu, '-machine', 'sabrelite', '-accel', 'tcg', '-S', '-display', 'none',
           '-monitor', 'none', '-serial', 'none', '-qtest', 'stdio', '-qtest-log', '/dev/null']
if args.check_gpu_reset:
    command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-reset-probe,value=on']
if args.check_vip:
    command += ['-global', 'driver=cmu.vip-stub,property=enabled,value=on']
if args.gpu_2d_model is not None:
    command += ['-global', f'driver=fsl-imx6,property=cmu-gpu-2d-model-probe,value={args.gpu_2d_model}']
process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, text=True)
selector = selectors.DefaultSelector()
selector.register(process.stdout, selectors.EVENT_READ)
transcript = []
def query(command):
    process.stdin.write(command + '\n')
    process.stdin.flush()
    if not selector.select(timeout=3):
        raise TimeoutError(command)
    response = process.stdout.readline().strip()
    if not response.startswith('OK'):
        raise RuntimeError((command, response))
    transcript.append([command, response])
    return int(response.split()[1], 16) if len(response.split()) > 1 else None

def read(address):
    return query(f'readl {address:#x}')
def write(address, value):
    query(f'writel {address:#x} {value:#x}')
try:
    sensor = 0x020c8180
    assert read(sensor) & 1, 'Expected powered-down reset state'
    write(sensor + 8, 1)
    assert not read(sensor) & 4, 'No conversion requested yet'
    write(sensor + 4, 2)
    value = read(sensor)
    assert value & 4 and (value >> 8) & 0xfff == 1563, 'Conversion must finish with synthetic code'
    write(sensor, 0xabc00002)
    assert read(sensor) >> 20 == 0xabc, 'Alarm/control writes must survive'
    assert (read(sensor) >> 8) & 0xfff == 1563, 'Measured code is read-only'
    write(sensor + 4, 1)
    assert not read(sensor) & (4 | 0xfff00), 'Powerdown invalidates measurement'
    for ring in (0x02101000, 0x02102000):
        write(ring + 0x6c, 1)
        assert read(ring + 0x4c) & 0xc == 8, 'Flush must halt the ring'
        write(ring + 0x6c, 1)
        assert read(ring + 0x6c) & 1 == 0, 'Reset command must self-clear'
        assert read(ring + 0x4c) & 0xc == 0, 'Reset must clear halted status'
        write(ring + 0x0c, 16)
        assert read(ring + 0x14) == 0, 'Unimplemented crypto engine must not advertise job capacity'
        write(ring + 0x1c, 1)
        assert read(ring + 0x3c) == 0, 'Unsupported job must not be reported completed'
    if args.check_gpu_reset:
        gpu = 0x00130000
        write(gpu, 0x900)
        assert read(gpu) == 0x30900, 'Expected synthetic stable-clock status'
        assert read(gpu + 4) == 1, 'Inert front end has no work'
        assert read(gpu + 0x20) == 0, 'Probe must not advertise a GPU identity'
        write(gpu + 0x658, 0x10002)
        assert read(gpu + 0x10) == 0, 'Unsupported GPU commands must not produce completion interrupts'
        gpu2d = 0x00134000
        assert read(gpu2d) == 0x30000, '2D and 3D register banks must be independent'
        write(gpu2d, 0x100)
        assert read(gpu2d) == 0x30100 and read(gpu) == 0x30900
        assert read(0x02204000) == 0x30000, 'VG bank must also be independent'
        expected_model = args.gpu_2d_model or 0
        assert read(gpu2d + 0x20) == expected_model, '2D identity must match only the explicit probe input'
        write(gpu2d + 0x20, 0xffffffff)
        assert read(gpu2d + 0x20) == expected_model, 'Identity must be read-only'
        for bank in (gpu, gpu2d, 0x02204000):
            for offset in (0x18, 0x1c, 0x24, 0x34, 0x74, 0x84, 0x88, 0x94):
                assert read(bank + offset) == 0, 'Identity probe must not add revisions/features'
        assert read(gpu + 0x20) == 0 and read(0x02204020) == 0, '2D input must not change 3D/VG identity'
        write(gpu2d + 0x658, 0x10002)
        assert read(gpu2d + 0x10) == 0, 'Identity input must not fabricate GPU completions'

    if args.check_vip:
        spi = 0x0200c000
        control = (159 << 20) | 0x11
        def exchange(tx):
            write(spi + 8, control)
            for offset in range(0, 20, 4):
                write(spi + 4, int.from_bytes(tx[offset:offset + 4], 'big'))
            write(spi + 8, control | 4)
            return b''.join(read(spi).to_bytes(4, 'big') for _ in range(5))
        established = bytes([2]) + bytes(18) + bytes([2])
        packet = exchange(established)
        assert packet[:3] == bytes([2, 0, 0]), ('Expected communications-established header', packet.hex())
        assert sum(packet[:19]) & 0xff == packet[19], 'SPI packet checksum mismatch'
        # VIM uses a special transport ACK, not an ordinary checksummed ID frame.
        ack = exchange(bytes([0xc1, 3]) + bytes(18))
        assert ack == bytes([0xc1, 3]) + bytes(18), ('Incorrect transport ACK', ack.hex())
        assert exchange(bytes(20)) == bytes(20), 'ACK must return the transport to idle'
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({'status': 'PASS', 'vip_framing_checked': args.check_vip, 'gpu_reset_checked': args.check_gpu_reset, 'synthetic_2d_model': args.gpu_2d_model, 'transcript': transcript,
        'limits': 'Synthetic fixed sensor, CAAM reset/control and optional VIP framing only; no crypto, VIP firmware or Vivante execution.'}, indent=2) + '\n')
    print('PASS: sensor and CAAM checks' + ('; VIP initial frame, transport ACK and idle verified' if args.check_vip else '') + ('; independent GPU reset banks and absent completion verified' if args.check_gpu_reset else ''))
finally:
    selector.close()
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
