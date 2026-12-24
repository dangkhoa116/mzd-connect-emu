"""Bounded QEMU/GDB trace of original galcore startup, without changing statuses.

Requires a separately prepared diagnostic initramfs with /emu-gpu-deferred and
/emu-gpu-load. Uses section-relative fingerprints from an explicit profile.
No graphics, original storage, or physical-device fidelity is established.
"""
import argparse
import hashlib
import importlib.util
import json
import re
import select
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signed(value):
    return value - 0x100000000 if value & 0x80000000 else value


FILTER_CASES = ('h-up', 'v-up', 'h-down', 'v-down', 'mixed', 'identity', 'subrect', 'unit-offset', 'unit-crop')
FILTER_COPY_RECTS = {'identity': ([0, 0, 8, 4], [0, 0, 8, 4]),
                     'unit-offset': ([2, 1, 10, 5], [3, 2, 11, 6]),
                     'unit-crop': ([3, 2, 9, 4], [4, 3, 10, 5])}
FILTER_CROP_REQUEST = ([2, 1, 10, 5], [3, 2, 11, 6], [1, 1, 7, 3])


def filter_source_pixel(pattern, x, y):
    if pattern == 'zero':
        return 0
    if pattern == 'impulse':
        return 0xffffffff if (x, y) == (3, 2) else 0
    if pattern != 'ramp':
        raise ValueError('Unknown initialized filter pattern')
    return ((0x40 + ((x * 13 + y * 7) & 0xbf)) << 24 |
            ((x * 29 + y * 17) & 255) << 16 |
            ((x * 11 + y * 31) & 255) << 8 |
            ((x * 3 + y * 47) & 255))


def capture_filter_memory(observations, read, case, kernel, pattern):
    """Check caller-initialized GPU backing at a stopped command, not pixels from filtering."""
    requests = re.findall(r'^FILTER_REQUEST case=(\S+) kernel=(\d+) pattern=(\S+)'
                          r' src=([0-9,]+) dst=([0-9,]+)(?: sub=([0-9,]+))?\s*$', observations, re.M)
    if len(requests) != 1 or requests[0][:3] != (case, str(kernel), pattern):
        raise ValueError('No unique matching filter request')
    results = {}
    for role in ('source', 'destination'):
        rows = re.findall(r'^SURFACE ' + role + r' .* gpu=(0x[0-9a-f]+) cpu=\S+'
                          r' aligned=(\d+)x(\d+) stride=(\d+)\s*$', observations, re.M)
        if len(rows) != 1:
            raise ValueError('No unique filter surface: ' + role)
        address = int(rows[0][0], 16)
        width, height, stride = map(int, rows[0][1:])
        size = stride * height
        if not (16 <= width <= 64 and 8 <= height <= 64 and width * 4 <= stride <= 4096
                and stride % 4 == 0 and 0 < size <= 4096
                and 0x10000000 <= address <= 0x50000000 - size):
            raise ValueError('Filter backing outside bounded physical RAM snapshot')
        data = b''.join(read(address + offset, min(256, size - offset))
                        for offset in range(0, size, 256))
        if len(data) != size:
            raise ValueError('Truncated filter backing read')
        expected = bytearray()
        for y in range(height):
            for x in range(stride // 4):
                value = 0xa55a9669
                if role == 'source':
                    value = filter_source_pixel(pattern, x, y)
                expected += struct.pack('<I', value)
        results[role] = dict(address=hex(address), width=width, height=height, stride=stride,
                             bytes=size, sha256=hashlib.sha256(data).hexdigest(),
                             matches_initialized_backing=data == expected,
                             nonzero_bytes=sum(value != 0 for value in data))
    return dict(inputs_validated=all(row['matches_initialized_backing'] for row in results.values()),
                scope='Stopped physical backing, including padding; no filtered-pixel validation',
                request=dict(case=case, kernel=kernel, pattern=pattern,
                             source_rect=list(map(int, requests[0][3].split(','))),
                             target_rect=list(map(int, requests[0][4].split(','))),
                             target_subrect=(list(map(int, requests[0][5].split(',')))
                                             if requests[0][5] else None)),
                surfaces=results)


def filter_observations(log):
    """Recognized filter geometry is deliberately never a successful draw."""
    pattern = (r'CMU GPU(\d) filter: decoded=([01]) execute=unsupported pixels=0'
               r' pc=(0x[0-9a-f]+) axis=(\d+) src=(0x[0-9a-f]+) dst=(0x[0-9a-f]+)'
               r' source=(\d+)x(\d+) target=(\d+)x(\d+) plan_result=(\d+)')
    return [dict(core=int(core), decoded=bool(int(decoded)), execution='unsupported',
                 pixels=0, pc=pc, axis=int(axis), source=src, destination=dst,
                 source_size=[int(sw), int(sh)], target_size=[int(tw), int(th)],
                 plan_result=int(result))
            for core, decoded, pc, axis, src, dst, sw, sh, tw, th, result in re.findall(pattern, log)]


def requested_hardware_draw(stage, observations, draws):
    """A constructor warm-up or CPU fallback cannot validate the requested job."""
    if stage not in ('clear', 'blit'):
        return False
    surfaces = re.findall(r'^SURFACE destination .* gpu=(0x[0-9a-f]+) ', observations, re.M)
    if len(surfaces) != 1:
        return False
    expected_rect = [0x10002, 0x40006] if stage == 'clear' else [0x20003, 0x50007]
    expected_command = 0 if stage == 'clear' else 2
    return any(d['result'] == 0 and d['pixels'] == 12 and d['core'] == 1 and d['count'] == 1 and
               int(d['destination'], 16) == int(surfaces[0], 16) and d['command'] == expected_command and
               [int(v, 16) for v in d['rect']] == expected_rect for d in draws)


def filter_copy_observations(log, name='filter-copy'):
    pattern = (r'CMU GPU(\d) ' + name + r': result=(\d+) pixels=(\d+) pc=(0x[0-9a-f]+) axis=(\d+)'
               r' src=(0x[0-9a-f]+) dst=(0x[0-9a-f]+) source_rect=([0-9,]+) target_rect=([0-9,]+)')
    return [dict(core=int(core), result=int(result), pixels=int(pixels), pc=pc, axis=int(axis),
                 source=src, destination=dst, source_rect=list(map(int, sr.split(','))),
                 target_rect=list(map(int, dr.split(','))))
            for core, result, pixels, pc, axis, src, dst, sr, dr in re.findall(pattern, log)]


def requested_filter_copy(observations, copies, case, kernel, pattern):
    if case not in FILTER_COPY_RECTS or kernel != 1:
        return False
    sr, dr = FILTER_COPY_RECTS[case]
    request_sr, request_dr = sr, dr
    suffix = ''
    if case == 'unit-crop':
        request_sr, request_dr, sub = FILTER_CROP_REQUEST
        suffix = f' sub={",".join(map(str, sub))}'
    request = (f'FILTER_REQUEST case={case} kernel=1 pattern={pattern} '
               f'src={",".join(map(str, request_sr))} dst={",".join(map(str, request_dr))}{suffix}')
    if [line for line in observations.splitlines() if line.startswith('FILTER_REQUEST ')] != [request]:
        return False
    buffers = {}
    for role in ('source', 'destination'):
        matches = re.findall(r'^SURFACE ' + role + r' .* gpu=(0x[0-9a-f]+) ', observations, re.M)
        if len(matches) != 1:
            return False
        buffers[role] = int(matches[0], 16)
    count = (dr[2]-dr[0]) * (dr[3]-dr[1])
    return any(row['core'] == 1 and row['result'] == 0 and row['pixels'] == count and row['axis'] == 0 and
               int(row['source'], 16) == buffers['source'] and
               int(row['destination'], 16) == buffers['destination'] and
               row['source_rect'] == request_sr and row['target_rect'] == dr for row in copies)


def verify_pixel_rows(stage, observations, filter_case=None, filter_pattern=None):
    """Independently compare all128 raw guest pixels, including untouched guards."""
    rows = re.findall(r'^PIXELS stage=' + re.escape(str(stage)) + r' y=(\d+) values=([0-9a-f,]+)\s*$', observations, re.M)
    result = {'pass': False, 'width': 16, 'height': 8, 'pixels': [], 'mismatches': []}
    if stage not in ('clear', 'blit', 'filter') or len(rows) != 8 or sorted(int(y) for y, _ in rows) != list(range(8)):
        return result
    if stage == 'filter' and filter_case not in FILTER_COPY_RECTS:
        return result
    colors = [0xffff0000, 0xff00ff00, 0xff0000ff, 0xffffffff]
    pixels = []
    for y, text in sorted(rows, key=lambda row: int(row[0])):
        values = text.split(',')
        if len(values) != 16 or any(len(v) != 8 for v in values):
            return result
        pixels.extend(int(v, 16) for v in values)
    for index, actual in enumerate(pixels):
        x, y = index % 16, index // 16
        expected = 0xa55a9669
        if stage == 'clear' and 2 <= x < 6 and 1 <= y < 4:
            expected = 0xff123456
        elif stage == 'blit' and 3 <= x < 7 and 2 <= y < 5:
            expected = colors[((x - 2) + (y - 1)) % 4]
        elif stage == 'filter':
            sr, dr = FILTER_COPY_RECTS[filter_case]
            if dr[0] <= x < dr[2] and dr[1] <= y < dr[3]:
                expected = filter_source_pixel(filter_pattern, sr[0]+x-dr[0], sr[1]+y-dr[1])
        if actual != expected:
            result['mismatches'].append({'x': x, 'y': y, 'actual': hex(actual), 'expected': hex(expected)})
    result['pixels'] = [hex(v) for v in pixels]
    result['pass'] = not result['mismatches']
    return result


def verify_embedded_driver(initrd, expected):
    """Bind the complete guest payload to the profiled external ELF hash."""
    path = Path(__file__).with_name('prepare-galcore-trace.py')
    spec = importlib.util.spec_from_file_location('galcore_initramfs', path)
    prep = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(prep)
    _, blob, entries, _ = prep.load_archive(initrd)
    matches = [entry for entry in entries
               if str(PurePosixPath(entry['name'])) == 'emu-galcore.ko']
    if len(matches) != 1:
        raise ValueError('Initramfs must contain exactly one emu-galcore.ko')
    entry = matches[0]
    namesize = int(blob[entry['start'] + 94:entry['start'] + 102], 16)
    begin = (entry['start'] + 110 + namesize + 3) & ~3
    actual = hashlib.sha256(blob[begin:begin + entry['bytes']]).hexdigest()
    if actual != expected:
        raise ValueError('Embedded galcore hash differs from the profiled external driver')
    return actual


def arm_branch_target(pc, word):
    if word & 0x0f000000 != 0x0b000000:
        raise ValueError('Expected a direct ARM BL, not an indirect call or veneer')
    immediate = word & 0xffffff
    if immediate & 0x800000:
        immediate -= 0x1000000
    return (pc + 8 + (immediate << 2)) & 0xffffffff


class Remote:
    """Minimal acknowledged GDB Remote Serial Protocol for QEMU ARM."""
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(3)
        self.sock.connect(str(path))

    def byte(self):
        data = self.sock.recv(1)
        if not data:
            raise EOFError('QEMU debugger disconnected')
        return data

    def send(self, payload):
        raw = payload.encode('ascii')
        packet = b'$' + raw + b'#' + f'{sum(raw) & 255:02x}'.encode()
        self.sock.sendall(packet)
        ack = self.byte()
        if ack != b'+':
            raise RuntimeError(f'Unexpected GDB acknowledgement {ack!r}')

    def receive(self):
        while self.byte() != b'$':
            pass
        raw = bytearray()
        while True:
            byte = self.byte()
            if byte == b'#':
                break
            raw += byte
        checksum = self.byte() + self.byte()
        if int(checksum, 16) != sum(raw) & 255:
            self.sock.sendall(b'-')
            raise ValueError('GDB reply checksum mismatch')
        self.sock.sendall(b'+')
        # QEMU may run-length encode register/memory replies.
        decoded = bytearray()
        index = 0
        while index < len(raw):
            if raw[index] == ord('*'):
                if not decoded or index + 1 >= len(raw):
                    raise ValueError('Malformed GDB run-length encoding')
                decoded += decoded[-1:] * (raw[index + 1] - 29)
                index += 2
            elif raw[index] == ord('}'):
                decoded.append(raw[index + 1] ^ 0x20)
                index += 2
            else:
                decoded.append(raw[index])
                index += 1
        return decoded.decode('ascii')

    def command(self, payload):
        self.send(payload)
        return self.receive()

    def registers(self):
        reply = self.command('g')
        raw = bytes.fromhex(reply)
        if len(raw) < 64:
            raise ValueError('Expected the ARM r0..r15 register prefix')
        return struct.unpack('<16I', raw[:64])

    def memory(self, address, count):
        reply = self.command(f'm{address:x},{count:x}')
        if reply.startswith('E'):
            raise ValueError(f'GDB read failed at {address:#x}: {reply}')
        raw = bytes.fromhex(reply)
        if len(raw) != count:
            raise ValueError('Short GDB memory read')
        return raw

    def word(self, address):
        return struct.unpack('<I', self.memory(address, 4))[0]

    def breakpoint(self, address, enabled):
        reply = self.command(f'{"Z" if enabled else "z"}0,{address:x},4')
        if reply != 'OK':
            raise ValueError(f'QEMU rejected breakpoint {address:#x}: {reply}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'initrd', 'driver', 'profile', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=120, help='Total host-wall bound')
    parser.add_argument('--max-events', type=int, default=80)
    parser.add_argument('--synthetic-2d-model', type=lambda value: int(value, 0),
                        help='Explicit lab-only chip-model read for core 2D; not a physical CMU identity')
    parser.add_argument('--vg-control-probe', action='store_true',
                        help='Explicit partial VG FE2.0/MMU/event model; RESTART/draw remain unsupported')
    parser.add_argument('--libgal-stage', choices=('init', 'surface', 'clear', 'blit', 'filter'),
                        help='After probe0, run the original-library ARM workload')
    parser.add_argument('--libgal-manifest', type=Path, help='Complete prepared workload manifest, bound to initrd entries')
    parser.add_argument('--gpu-2d-draw-probe', action='store_true', help='Enable explicit bounded PE20 2D drawing model')
    parser.add_argument('--synthetic-2d-features', type=lambda value: int(value, 0), default=0,
                        help='Explicit lab capability word, not recovered physical GPU features')
    parser.add_argument('--legacy-2d-probe', action='store_true', help='Decode original PE10 pixel state instead of PE20')
    parser.add_argument('--libgal-direct', action='store_true', help='Use public gco2D_Construct instead of Get2DEngine warm-up')
    parser.add_argument('--captured-2d-setup-probe', action='store_true',
                        help='Deprecated compatibility flag for older QEMU; current patch series ignores it')
    parser.add_argument('--generic-event-control-probe', action='store_true',
                        help='Generic FE MMU/event-only control; no 3D drawing or shader execution')
    parser.add_argument('--command-page-snapshot', action='store_true',
                        help='On an unsupported command, read its bounded4KiB physical page for private RE')
    parser.add_argument('--filter-case', choices=FILTER_CASES)
    parser.add_argument('--filter-kernel', type=int, choices=(1, 3, 5, 7, 9))
    parser.add_argument('--filter-pattern', choices=('ramp', 'zero', 'impulse'))
    parser.add_argument('--vr-unit-copy-probe', action='store_true',
                        help='Explicit documented unit-copy subset; scaled/non-delta FIR remains unsupported')
    parser.add_argument('--vr-filter-approx', action='store_true',
                        help='Approximate FIR scaling with assumed edges and rounding; not a hardware result')
    args = parser.parse_args()
    if args.vr_filter_approx and not (args.gpu_2d_draw_probe and args.legacy_2d_probe):
        parser.error('--vr-filter-approx requires --gpu-2d-draw-probe and --legacy-2d-probe')
    if args.vr_unit_copy_probe and not (args.gpu_2d_draw_probe and args.legacy_2d_probe):
        parser.error('--vr-unit-copy-probe requires --gpu-2d-draw-probe and --legacy-2d-probe')
    if args.libgal_stage == 'filter':
        if not args.libgal_direct:
            parser.error('Filter capture requires --libgal-direct; the wrapper has a separate warm-up')
        args.filter_case = args.filter_case or 'h-up'
        args.filter_kernel = args.filter_kernel or 9
        args.filter_pattern = args.filter_pattern or 'ramp'
        args.command_page_snapshot = True
    elif any(value is not None for value in (args.filter_case, args.filter_kernel, args.filter_pattern)):
        parser.error('--filter-* options require --libgal-stage filter')
    if not 15 <= args.seconds <= 600 or not 1 <= args.max_events <= 200:
        parser.error('Use 15..600 seconds and 1..200 events')
    if args.synthetic_2d_model is not None and not 1 <= args.synthetic_2d_model <= 0xffffffff:
        parser.error('Synthetic model must be a nonzero uint32')
    if not 0 <= args.synthetic_2d_features <= 0xffffffff:
        parser.error('Synthetic features must fit uint32')
    for path in (args.qemu, args.kernel, args.initrd, args.driver, args.profile):
        if not path.is_file():
            parser.error(f'Missing input {path}')
    if args.out.exists():
        parser.error('Output directory exists; select a fresh run')
    profile = json.loads(args.profile.read_text())
    if digest(args.driver) != profile['driver_sha256']:
        parser.error('Driver hash does not match the explicit trace profile')
    if digest(args.kernel) != profile['kernel_sha256']:
        parser.error('Kernel hash does not match the explicit trace profile')
    try:
        embedded_hash = verify_embedded_driver(args.initrd, profile['driver_sha256'])
        if args.libgal_stage:
            if not args.libgal_manifest:
                parser.error('--libgal-stage requires --libgal-manifest')
            path = Path(__file__).with_name('prepare-galcore-trace.py')
            spec = importlib.util.spec_from_file_location('cpio_workload', path)
            prep = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(prep)
            _, blob, entries, _ = prep.load_archive(args.initrd)
            workload = json.loads(args.libgal_manifest.read_text())
            if digest(args.initrd) != workload['initrd_sha256']:
                raise ValueError('Workload manifest does not match the complete initramfs')
            for name, record in workload['inputs'].items():
                matches = [r for r in entries if str(PurePosixPath(r['name'])) == name]
                if len(matches) != 1:
                    raise ValueError('Missing or duplicate workload payload: ' + name)
                row = matches[0]
                size = int(blob[row['start'] + 94:row['start'] + 102], 16)
                start = (row['start'] + 110 + size + 3) & ~3
                if hashlib.sha256(blob[start:start + row['bytes']]).hexdigest() != record['sha256']:
                    raise ValueError('Workload payload differs from manifest: ' + name)
    except (OSError, ValueError, EOFError) as error:
        parser.error(str(error))
    args.out.mkdir(parents=True)
    wall_start = time.monotonic()
    deadline = wall_start + args.seconds
    report = {'status': 'incomplete', 'events': [], 'full_cmu_boot': False,
              'vivante_emulated': False, 'firmware_status_overrides': False,
              'synthetic_2d_model': args.synthetic_2d_model,
              'vg_control_probe': args.vg_control_probe,
              'gpu_2d_draw_probe': args.gpu_2d_draw_probe,
              'synthetic_2d_features': args.synthetic_2d_features,
              'legacy_2d_probe': args.legacy_2d_probe,
              'libgal_stage': args.libgal_stage,
              'libgal_direct': args.libgal_direct,
              'filter_case': args.filter_case, 'filter_kernel': args.filter_kernel,
              'filter_pattern': args.filter_pattern,
              'vr_unit_copy_probe': args.vr_unit_copy_probe,
              'vr_filter_approx': args.vr_filter_approx,
              'captured_2d_setup_probe': args.captured_2d_setup_probe,
              'generic_event_control_probe': args.generic_event_control_probe,
              'tracer_sha256': digest(Path(__file__)),
              'embedded_driver_sha256': embedded_hash,
              'scope': 'Original kernel, minimal initramfs, synthetic reset/FE, one CPU, icount shift 3; no GUI or physical timing claim',
              'inputs': {name: {'path': str(getattr(args, name).resolve()),
                                 'sha256': digest(getattr(args, name))}
                         for name in ('qemu', 'kernel', 'initrd', 'driver', 'profile')}}
    process = None
    remote = None
    running = False
    serial_path = args.out / 'serial.log'
    device_path = args.out / 'qemu.log'
    workload_start = None
    device_start = None
    report['qemu_device_log_separate'] = True
    if args.libgal_stage:
        report['workload_manifest'] = workload

    def serial():
        return serial_path.read_text(errors='replace')

    def device_log():
        return device_path.read_text(errors='replace')

    def wait_until(marker=None):
        nonlocal running
        while time.monotonic() < deadline:
            if marker == 'CMUEMU_LIBGAL_RUN_DONE' and workload_start is not None:
                stops = re.findall(r'CMU GPU(\d) FE stopped: result=([34]) pc=(0x[0-9a-f]+) header=(0x[0-9a-f]+)',
                                   device_log()[device_start:])
                if stops:
                    pause()
                    core, result, pc, header = stops[0]
                    report['gpu_stop'] = {'core': int(core), 'result': int(result),
                                          'pc': pc, 'header': header}
                    if remote.command('Qqemu.PhyMemMode:1') != 'OK':
                        raise ValueError('Physical read mode unavailable')
                    try:
                        data = remote.memory(int(pc, 16), 128)
                        report['gpu_stop']['physical_words'] = [hex(v) for v in struct.unpack('<32I', data)]
                        report['gpu_stop']['snapshot_header_matches'] = int.from_bytes(data[:4], 'little') == int(header, 16)
                        if args.command_page_snapshot:
                            page = int(pc, 16) & ~0xfff
                            if not 0x10000000 <= page <= 0x4ffff000:
                                raise ValueError('Command page is outside diagnostic DRAM')
                            captured = b''.join(remote.memory(page + offset, 256) for offset in range(0, 4096, 256))
                            report['gpu_stop']['command_page_base'] = hex(page)
                            report['gpu_stop']['command_page_words'] = [hex(v) for v in struct.unpack('<1024I', captured)]
                        if args.libgal_stage == 'filter':
                            report['filter_memory'] = capture_filter_memory(
                                serial()[workload_start:], remote.memory,
                                args.filter_case, args.filter_kernel, args.filter_pattern)
                    finally:
                        if remote.command('Qqemu.PhyMemMode:0') != 'OK':
                            raise ValueError('Could not restore virtual read mode')
                    return 'gpu-unsupported'
            if marker is not None and any(line == marker or line.startswith(marker + ' ')
                                          for line in serial().splitlines()):
                return None
            if process.poll() is not None:
                raise RuntimeError(f'QEMU exited early: {process.returncode}')
            ready, _, _ = select.select([remote.sock], [], [], .05)
            if ready:
                reply = remote.receive()
                running = False
                if not reply.startswith(('T', 'S')):
                    raise RuntimeError(f'Unexpected debugger event {reply}')
                return reply
        raise TimeoutError('Bounded galcore trace reached its host-wall deadline')

    def resume():
        nonlocal running
        remote.send('c')
        running = True

    def pause():
        nonlocal running
        if running:
            remote.sock.sendall(b'\x03')
            reply = remote.receive()
            if not reply.startswith(('T', 'S')):
                raise RuntimeError(f'Unexpected interrupt reply {reply}')
            running = False

    def console(command):
        if not running:
            resume()
        for byte in (command + '\n').encode():
            if time.monotonic() >= deadline:
                raise TimeoutError('Console command exceeded run deadline')
            process.stdin.write(bytes([byte]))
            process.stdin.flush()
            time.sleep(.02)

    def verify_memory(address, expected, size=4):
        found = hashlib.sha256(remote.memory(address, size)).hexdigest()
        if found != expected:
            raise ValueError(f'Runtime instruction fingerprint mismatch at {address:#x}')

    try:
        with tempfile.TemporaryDirectory(prefix='cmu-gpu-trace-') as temporary, serial_path.open('wb') as log, device_path.open('wb') as device:
            socket_path = Path(temporary) / 'gdb.sock'
            bootstub = args.out.resolve() / 'legacy-bootstub.bin'
            bootstub.write_bytes(struct.pack('<7I', 0xe3a00000, 0xe59f1004, 0xe59f2004,
                                            0xe59ff004, 0xefd, 0x10000100, 0x10010000))
            command = [str(args.qemu.resolve()), '-M', 'sabrelite', '-smp', '1', '-m', '1G',
                       '-display', 'none', '-monitor', 'none', '-serial', 'null', '-serial', 'stdio',
                       '-nic', 'none', '-S', '-gdb', f'unix:{socket_path},server=on,wait=off',
                       '-kernel', str(args.kernel.resolve()), '-initrd', str(args.initrd.resolve()),
                       '-append', 'console=ttymxc1,115200 earlyprintk loglevel=8 panic=0 rdinit=/emu-gpu-init LD_LIBRARY_PATH=/lib:/ lpj=8495104',
                       '-icount', 'shift=3,align=off,sleep=off',
                       '-global', 'driver=fsl-imx6,property=cmu-gpu-fe-probe,value=on',
                       '-device', f'loader,file={bootstub},addr=0x10001000,cpu-num=0,force-raw=on']
            report['command'] = command
            if args.synthetic_2d_model is not None:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-model-probe,value=' + str(args.synthetic_2d_model)]
            if args.vg_control_probe:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-vg-control-probe,value=on']
            if args.gpu_2d_draw_probe:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-draw-probe,value=on']
            if args.synthetic_2d_features:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-features-probe,value=' + str(args.synthetic_2d_features)]
            if args.legacy_2d_probe:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-pe20-probe,value=off']
            if args.captured_2d_setup_probe:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-2d-captured-setup-probe,value=on']
            if args.vr_unit_copy_probe:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-vr-unit-copy-probe,value=on']
            if args.vr_filter_approx:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-vr-filter-approx,value=on']
            if args.generic_event_control_probe:
                command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-event-control-probe,value=on']
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=device)
            while not socket_path.exists():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError('QEMU GDB socket was not created')
                time.sleep(.05)
            remote = Remote(socket_path)
            remote.command('qSupported')
            remote.command('?')
            resume()
            if wait_until('CMUEMU_GPU_SHELL_READY') is not None:
                raise RuntimeError('Unexpected debug stop before diagnostic shell')
            console("/busybox sh /emu-gpu-deferred; /busybox grep ' do_one_initcall$' /proc/kallsyms; echo CMUEMU_TRACE_SYMBOLS_DONE")
            if wait_until('CMUEMU_TRACE_SYMBOLS_DONE') is not None:
                raise RuntimeError('Unexpected debug stop during symbol discovery')
            pause()
            matches = re.findall(r'^([0-9a-fA-F]{8})\s+\w\s+do_one_initcall\s*$', serial(), re.M)
            if len(set(matches)) != 1 or int(matches[0], 16) == 0:
                raise ValueError('No unique nonzero kernel do_one_initcall address')
            kernel_entry = int(matches[0], 16)
            report['do_one_initcall'] = hex(kernel_entry)
            remote.breakpoint(kernel_entry, True)
            console('/busybox sh /emu-gpu-load')
            wait_until()
            registers = remote.registers()
            if registers[15] != kernel_entry:
                raise ValueError('Stopped outside the requested module-init hook')
            module_entry = registers[0]
            verify_memory(module_entry, profile['init_prefix_sha256'], 16)
            driver_struct = remote.word(module_entry + profile['init_driver_literal'])
            probe = remote.word(driver_struct)
            verify_memory(probe, profile['probe_prefix_sha256'], 16)
            caller = probe + profile['construct_call_offset']
            construct = arm_branch_target(caller, remote.word(caller))
            text_base = construct - profile['construct_symbol_offset']
            verify_memory(construct, profile['construct_prefix_sha256'], 16)
            report['runtime_sections'] = {'.init.text': hex(module_entry),
                                          '.devinit.text': hex(probe), '.text': hex(text_base)}
            remote.breakpoint(kernel_entry, False)
            sites = {}
            for site in profile['sites']:
                base = probe if site['section'] == '.devinit.text' else text_base
                address = base + site['offset']
                verify_memory(address, site['instruction_sha256'])
                sites[address] = site
                remote.breakpoint(address, True)
            resume()
            while len(report['events']) < args.max_events:
                wait_until()
                registers = remote.registers()
                address = registers[15]
                if address not in sites:
                    raise RuntimeError(f'Unexpected stop at {address:#x}')
                site = sites[address]
                event = {'site': site['name'], 'pc': hex(address), 'r0': registers[0],
                         'r0_signed': signed(registers[0]), 'r1': registers[1],
                         'r3': registers[3], 'lr': hex(registers[14])}
                if site.get('object_r4'):
                    obj = registers[4]
                    event['hardware'] = {'pointer': hex(obj), 'core': remote.word(obj + 0xc),
                                         'model': hex(remote.word(obj + 0x10)),
                                         'revision': hex(remote.word(obj + 0x14)),
                                         'features': hex(remote.word(obj + 0x18))}
                    if site.get('type_ready'):
                        event['hardware']['type'] = remote.word(obj + 0xa8)
                if site['name'] == '2d-type-check':
                    event['type'] = registers[3]
                    event['type_matches_2'] = registers[3] == 2
                if site.get('command_pointer_fp_offset') is not None:
                    pointer = remote.word(registers[11] + site['command_pointer_fp_offset'])
                    event['command_pointer'] = hex(pointer)
                    event['command_words'] = [hex(remote.word(pointer + i * 4)) for i in range(4)]
                report['events'].append(event)
                with (args.out / 'events.jsonl').open('a') as events:
                    events.write(json.dumps(event) + '\n')
                print(json.dumps(event), flush=True)
                remote.breakpoint(address, False)
                reply = remote.command('s')
                if not reply.startswith(('T', 'S')):
                    raise RuntimeError(f'Unexpected single-step reply {reply}')
                remote.breakpoint(address, True)
                if site['name'] == 'probe-flattened-error':
                    report['flattened_status'] = signed(remote.registers()[0])
                if site['name'] == 'probe-return':
                    report['driver_probe_status'] = signed(registers[0])
                    # Finish the declared insmod command and preserve its real exit.
                    for other in sites:
                        remote.breakpoint(other, False)
                    resume()
                    wait_until('CMUEMU_GPU_INSMOD_DONE')
                    pause()
                    rc = re.findall(r'^CMUEMU_GPU_INSMOD_DONE rc=(\d+)\s*$', serial(), re.M)
                    if len(rc) != 1:
                        raise ValueError('No unique executed insmod result marker')
                    report['insmod_exit_code'] = int(rc[0])
                    report['status'] = 'trace-complete'
                    if args.libgal_stage:
                        if report['driver_probe_status'] != 0:
                            report['workload_status'] = 'not-run-driver-probe-failed'
                        else:
                            workload_start = len(serial())
                            device_start = len(device_log())
                            filter_env = (f'CMUEMU_LIBGAL_FILTER_CASE={args.filter_case} '
                                          f'CMUEMU_LIBGAL_FILTER_KERNEL={args.filter_kernel} '
                                          f'CMUEMU_LIBGAL_FILTER_PATTERN={args.filter_pattern} '
                                          if args.libgal_stage == 'filter' else '')
                            if args.vr_unit_copy_probe and args.libgal_stage == 'filter':
                                filter_env += 'CMUEMU_LIBGAL_FILTER_UNIT_COPY=1 '
                            console(filter_env + ('CMUEMU_LIBGAL_DIRECT_2D=1 ' if args.libgal_direct else '') +
                                    '/busybox sh /emu-libgal-run ' + args.libgal_stage)
                            workload_stop = wait_until('CMUEMU_LIBGAL_RUN_DONE')
                            pause()
                            exits = re.findall(r'^CMUEMU_LIBGAL_RUN_DONE rc=(\d+)\s*$', serial(), re.M)
                            if workload_stop == 'gpu-unsupported':
                                report['workload_status'] = 'unsupported-command'
                            elif len(exits) != 1:
                                raise ValueError('No unique workload exit marker')
                            else:
                                report['workload_exit_code'] = int(exits[0])
                                passed = bool(re.search(r'^PROBE PASS stage=' + args.libgal_stage + r'\s*$', serial(), re.M))
                                report['workload_status'] = 'passed' if passed and int(exits[0]) == 0 else 'failed'
                            report['workload_observations'] = [line for line in serial().splitlines()
                                if line.startswith(('PROBE ', 'CALL ', 'RETURN ', 'SURFACE ', 'HANDLES ', 'ENGINE_ENTRY ', 'PIXELS ',
                                                    'READBACK ', 'MISMATCH ', 'FILTER_REQUEST ', 'CMUEMU_LIBGAL_'))]
                            report['gpu_draws'] = [dict(core=int(core), result=int(result), pixels=int(pixels), pc=pc,
                                                        destination=dst, command=int(command), count=int(count), rect=[tl, br],
                                                        captured_setup=bool(int(compat)))
                                for core, result, pixels, pc, dst, command, count, tl, br, compat in re.findall(
                                    r'CMU GPU(\d) draw: result=(\d+) pixels=(\d+) pc=(0x[0-9a-f]+)'
                                    r' dst=(0x[0-9a-f]+) command=(\d+) count=(\d+) rect=(0x[0-9a-f]+),(0x[0-9a-f]+) compat=(\d+)',
                                    device_log()[device_start:])]
                            report['gpu_filters'] = filter_observations(device_log()[device_start:])
                            report['gpu_filter_copies'] = filter_copy_observations(device_log()[device_start:])
                            report['gpu_filter_approximations'] = filter_copy_observations(
                                device_log()[device_start:], 'filter-approx')
                            report['hardware_draw_observed'] = requested_hardware_draw(
                                args.libgal_stage, serial()[workload_start:], report['gpu_draws'])
                            if args.libgal_stage == 'filter':
                                report['hardware_draw_observed'] = args.vr_unit_copy_probe and requested_filter_copy(
                                    serial()[workload_start:], report['gpu_filter_copies'],
                                    args.filter_case, args.filter_kernel, args.filter_pattern)
                            report['captured_setup_used'] = any(d['captured_setup'] for d in report['gpu_draws'])
                            report['pixel_readback'] = verify_pixel_rows(args.libgal_stage, serial()[workload_start:],
                                                                         args.filter_case, args.filter_pattern)
                            report['pixels_validated'] = report['hardware_draw_observed'] and report['pixel_readback']['pass'] and bool(re.search(
                                r'^READBACK stage=' + args.libgal_stage + r' pixels=128 mismatches=0 ', serial()[workload_start:], re.M))
                            if report['pixel_readback']['pixels']:
                                rgb = b''.join(bytes([(int(v, 16) >> 16) & 255, (int(v, 16) >> 8) & 255, int(v, 16) & 255])
                                               for v in report['pixel_readback']['pixels'])
                                (args.out / 'readback.ppm').write_bytes(b'P6\n16 8\n255\n' + rgb)
                            checked_stage = args.libgal_stage in ('clear', 'blit') or args.libgal_stage == 'filter' and args.vr_unit_copy_probe
                            if checked_stage and report['workload_status'] == 'passed' and not report['hardware_draw_observed']:
                                report['workload_status'] = 'pixels-without-hardware-draw'
                            if checked_stage and report['workload_status'] == 'passed' and not report['pixels_validated']:
                                report['workload_status'] = 'pixel-validation-failed'
                            if report['workload_status'] == 'passed' and report['captured_setup_used']:
                                report['workload_status'] = 'passed-captured-setup'
                    break
                resume()
            else:
                report['status'] = 'event-limit'
    except Exception as error:
        report['error'] = f'{type(error).__name__}: {error}'
        if args.libgal_stage:
            report['status'] = 'workload-incomplete'
            report['workload_status'] = 'incomplete'
        print(report['error'], flush=True)
    finally:
        if remote:
            remote.sock.close()
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        report['exit_code'] = process.returncode if process else None
        report['host_wall_seconds'] = time.monotonic() - wall_start
        (args.out / 'trace.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'status': report['status'], 'events': len(report['events']),
                      'error': report.get('error'), 'out': str(args.out)}), flush=True)
    return 0 if report['status'] == 'trace-complete' else 2


if __name__ == '__main__':
    raise SystemExit(main())
