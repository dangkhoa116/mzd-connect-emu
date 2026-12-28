"""Run firmware userspace in an isolated ARM virt guest with a generic kernel.

This is a software graphics compatibility path, not an original-CMU kernel boot.
"""
import argparse
import can_bridge
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import signal
import shlex
import subprocess
import sys
import time

from qemu_storage import writable_options

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--qemu', default='qemu-system-arm')
p.add_argument('--kernel', type=Path, required=True)
p.add_argument('--initrd', type=Path, required=True)
p.add_argument('--root-image', type=Path, required=True)
p.add_argument('--mesa-image', type=Path, required=True)
p.add_argument('--audio-devices', action='store_true', help='Two HDA duplex cards with a silent QEMU backend; no speaker/microphone fidelity claim')
p.add_argument('--audio-capture', action='store_true', help='Opt-in WAV output from virtual HDA cards into this private run')
p.add_argument('--usb-storage', action='store_true', help='Expose a real QEMU xHCI controller for optional USB mass-storage hotplug')
p.add_argument('--update-flash', action='store_true', help='CFI NOR banks for original update-state/boot-select storage in the virt guest')
p.add_argument('--steady-rtc', action='store_true', help='RTC on the host monotonic clock: a step of the host wall clock (WSL) cannot move a wake alarm')
p.add_argument('--firmware-reboot', action='store_true', help='Opt in to original init PID1 SIGTERM semantics through the generic-kernel reboot adapter')
p.add_argument('--state-dir', type=Path, help='Opt-in persistent root overlay and data disk; never changes the base root image')
p.add_argument('--qemu-img', default='qemu-img', help='qemu-img executable used only for persistent disk preparation')
p.add_argument('--mcu-simulator', type=Path, help='GNU M16C simulator built with the current board hooks; use a --mcu-bridge initramfs')
p.add_argument('--mcu-image', type=Path, help='Validated local VIP S-record, required with --mcu-simulator')
p.add_argument('--mcu-steps', type=int, default=100000000, help='MCU instruction ceiling, 1..1000000000; separate from host time limit')
p.add_argument('--mcu-can-input', type=Path, help='Explicit local CAN event file for the MCU peripheral model')
p.add_argument('--mcu-can-interface', type=can_bridge.parse, action='append', default=[], metavar='BUS=NAME',
                    help='Live SocketCAN interface on CAN0 or CAN1, for example 0=can0; receive only')
p.add_argument('--mcu-can-transmit', action='store_true', help="Also send the firmware's frames; virtual interfaces only")
p.add_argument('--mcu-can-ack-peers', type=lambda s: int(s, 0), default=0, help='Explicit virtual CAN ACK peer bitmask, 0..3')
p.add_argument('--owner-pid', type=int, help='Stop/reap the guest when this native MCP parent exits')
p.add_argument('--agent-serial', type=Path, help='Private Unix serial-control socket for native MCP')
p.add_argument('--agent-virtio', action='store_true', help='Separate agent control from the noisy boot console using virtio serial')
p.add_argument('--qmp', type=Path, help='Private Unix QMP socket for native MCP')
p.add_argument('--lab-server-port', type=int, help='Restricted SLIRP forward to a loopback HTTPS fixture only')
p.add_argument('--seconds', type=int, default=240, help='Host wall-time limit')
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.audio_capture and not args.audio_devices:
    p.error('--audio-capture requires --audio-devices')
if args.lab_server_port is not None and not 1 <= args.lab_server_port <= 65535:
    p.error('Invalid loopback fixture port')
if args.agent_virtio and not args.agent_serial:
    p.error('--agent-virtio requires --agent-serial')
if bool(args.mcu_simulator) != bool(args.mcu_image):
    p.error('--mcu-simulator and --mcu-image are required together')
if not 1 <= args.mcu_steps <= 1000000000:
    p.error('--mcu-steps must be in 1..1000000000')
if args.mcu_can_input or args.mcu_can_ack_peers:
    if not args.mcu_simulator or not 0 <= args.mcu_can_ack_peers <= 3:
        p.error('CAN stimuli require an MCU peer and ACK mask 0..3')
    if args.mcu_can_input and (not args.mcu_can_input.is_file() or args.mcu_can_input.stat().st_size > 32768):
        p.error('CAN input must be an existing file of at most 32768 bytes')
if (args.mcu_can_interface and (args.mcu_can_input or not args.mcu_simulator)) or (args.mcu_can_transmit and not args.mcu_can_interface):
    p.error('--mcu-can-interface needs an MCU peer and no --mcu-can-input; --mcu-can-transmit needs it')
if args.mcu_simulator:
    import importlib.util
    spec = importlib.util.spec_from_file_location('mcu_image', Path(__file__).with_name('prepare-mcu-image.py'))
    image_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(image_module)
    image_module.inspect_srec(args.mcu_image.read_bytes())
    if not args.mcu_simulator.is_file():
        p.error('MCU simulator is missing')
    mcu_hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in (
        ('mcu_simulator_sha256', args.mcu_simulator), ('mcu_image_sha256', args.mcu_image))}
    if args.mcu_can_input:
        mcu_hashes['mcu_can_input_sha256'] = hashlib.sha256(args.mcu_can_input.read_bytes()).hexdigest()
if args.out.exists() or not 10 <= args.seconds <= 3600:
    p.error('Choose a fresh output directory and 10..3600 host seconds')
for path in (args.kernel, args.initrd, args.root_image, args.mesa_image):
    if not path.is_file():
        p.error(f'Missing input: {path}')
args.out.mkdir(parents=True)
state_disks = None
if args.state_dir:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from native_mcp.storage import StateDisks
    state_disks = StateDisks(args.state_dir, args.root_image, qemu_img=args.qemu_img)
cmd = [args.qemu, '-M', 'virt,highmem=off', '-cpu', 'cortex-a15', '-smp', '2',
       '-m', '1024', '-display', 'none', '-monitor', 'none', '-serial', 'stdio',
       '-nic', 'none', '-kernel', str(args.kernel.resolve()),
       '-initrd', str(args.initrd.resolve()), '-append',
       'console=ttyAMA0 rdinit=/emu-virt-init panic=0 LD_LIBRARY_PATH=/lib:/']
if args.steady_rtc:
    cmd[1:1] = ['-rtc', 'clock=rt']
if args.agent_virtio:
    cmd[-1] += ' cmu_agent_virtio=1'
if args.firmware_reboot:
    cmd[-1] += ' cmu_pid1_reboot=1'
if state_disks:
    cmd[-1] += ' cmu_state=1'
    if os.environ.get('CMU_FAST_DISK') == '1':
        cmd[-1] += ' cmu_discard=1'
if args.lab_server_port is not None:
    bridge = shlex.join([sys.executable, str(Path(__file__).resolve().parents[1] / 'native_mcp/fixture_bridge.py'), str(args.lab_server_port)])
    cmd += ['-netdev', 'user,id=labnet,restrict=on,guestfwd=tcp:10.0.2.100:8443-cmd:' + bridge.replace(',', ',,'),
            '-device', 'virtio-net-device,netdev=labnet,id=labnic,mac=52:54:00:12:34:56']
queues = ',num-queues=2' if os.environ.get('CMU_FAST_DISK') == '1' else ''
for name, path in (('root', args.root_image), ('mesa', args.mesa_image)):
    disk = state_disks.root if name == 'root' and state_disks else path.resolve()
    fmt = 'qcow2' if name == 'root' and state_disks else 'raw'
    snapshot = 'off' if name == 'root' and state_disks else 'on'
    cmd += ['-drive', f'file={str(disk).replace(",", ",,")},format={fmt},snapshot={snapshot},if=none,id={name}',
            '-device', f'virtio-blk-device,drive={name}{queues}']
if state_disks:
    cmd += ['-drive', 'file=' + str(state_disks.data).replace(',', ',,') +
            ',format=raw,snapshot=off,if=none,id=persistent' + writable_options(args.qemu, state_disks.data),
            '-device', 'virtio-blk-device,drive=persistent' + queues]
if args.usb_storage:
    cmd += ['-device', 'qemu-xhci,id=nativeusb']
if args.update_flash:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from native_mcp.storage import update_flash
    flash_dir = (state_disks.directory if state_disks else args.out) / 'update-flash'
    banks = update_flash(flash_dir)
    cmd[cmd.index('-append')+1] += ' mtdparts=0.flash:64m(boot-reserved)ro,512k(update),256k(boot-select),-(unused)'
    # Bank0 must remain without a block backend: virt otherwise switches to
    # firmware boot instead of the explicit -kernel software-system path.
    for index, bank in enumerate(banks, 1):
        cmd += ['-drive', 'file=' + str(bank.resolve()).replace(',', ',,') +
                ',format=raw,if=pflash,unit=' + str(index) +
                ',snapshot=' + ('off' if state_disks else 'on')]
socket_path = args.out.resolve() / 'mcu.sock'
if args.mcu_simulator:
    if len(str(socket_path).encode()) > 100:
        p.error('Choose a shorter output path for the Unix socket')
    cmd += ['-chardev', f'socket,id=mcu,path={str(socket_path).replace(",", ",,")},server=on,wait=off',
            '-device', 'virtio-serial-device,id=mcubus',
            '-device', 'virtserialport,bus=mcubus.0,nr=1,chardev=mcu,name=cmu.vip']
if args.audio_devices:
    for index in (0, 1):
        backend = f'wav,id=audio{index},path=' + str((args.out / f'audio{index}.wav').resolve()).replace(',', ',,') if args.audio_capture else f'none,id=audio{index}'
        cmd += ['-audiodev', backend, '-device', f'intel-hda,id=hda{index}',
                '-device', f'hda-duplex,bus=hda{index}.0,audiodev=audio{index}']
if args.agent_serial:
    serial_address = str(args.agent_serial.resolve())
    if len(serial_address.encode()) > 100:
        p.error('Choose a shorter agent serial socket path')
    serial_log = str((args.out / 'serial.log').resolve()).replace(',', ',,')
    if args.agent_virtio:
        cmd[cmd.index('stdio')] = 'chardev:bootconsole'
        cmd += ['-chardev', 'file,id=bootconsole,path=' + serial_log,
                '-device', 'virtio-serial-device,id=agentbus',
                '-device', 'virtserialport,bus=agentbus.0,nr=1,chardev=agentconsole,name=cmu.agent']
        serial_log = str((args.out / 'agent.log').resolve()).replace(',', ',,')
    else:
        cmd[cmd.index('stdio')] = 'chardev:agentconsole'
    cmd += ['-chardev', 'socket,id=agentconsole,path=' + serial_address.replace(',', ',,') +
            ',server=on,wait=off,logfile=' + serial_log + ',logappend=on']
if args.qmp:
    qmp_address = str(args.qmp.resolve())
    if len(qmp_address.encode()) > 100:
        p.error('Choose a shorter QMP socket path')
    cmd += ['-qmp', 'unix:' + qmp_address.replace(',', ',,') + ',server=on,wait=off']
started = time.monotonic()
timeout = False
stop_requested = False
def request_stop(signum, frame):
    global stop_requested
    stop_requested = True
signal.signal(signal.SIGTERM, request_stop)
signal.signal(signal.SIGINT, request_stop)
mcu_process = None
mcu_log = None
can_live = None
with (args.out / ('qemu.log' if args.agent_serial else 'serial.log')).open('w') as log:
    process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT,
                               env=dict(os.environ, TMPDIR=str(args.out.resolve())))
    if args.mcu_simulator:
        try:
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            connect_deadline = time.monotonic() + 5
            while True:
                try:
                    connection.connect(str(socket_path))
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    if process.poll() is not None or time.monotonic() > connect_deadline:
                        raise RuntimeError('QEMU MCU serial socket did not become ready')
                    time.sleep(0.05)
            mcu_env = {k: v for k, v in os.environ.items() if not k.startswith('CMU_MCU_')}
            mcu_env.update(CMU_MCU_PROBE='1', CMU_MCU_MAX_STEPS=str(args.mcu_steps), CMU_MCU_CAN_MODES='1',
                           CMU_MCU_GPIO_INPUT='255', CMU_MCU_TIMER0='1', CMU_MCU_SPI_FD=str(connection.fileno()))
            if args.mcu_can_input:
                mcu_env['CMU_MCU_CAN_INPUT'] = str(args.mcu_can_input.resolve())
            if args.mcu_can_ack_peers:
                mcu_env['CMU_MCU_CAN_ACK_PEERS'] = str(args.mcu_can_ack_peers)
            if args.mcu_can_interface:
                can_live = can_bridge.Bridge(dict(args.mcu_can_interface), args.mcu_can_transmit)
                mcu_env['CMU_MCU_CAN_FD'] = str(can_live.fd)
            mcu_log = (args.out / 'mcu.log').open('w')
            mcu_process = subprocess.Popen([str(args.mcu_simulator.resolve()), '-m', 'm16c', str(args.mcu_image.resolve())],
                                           env=mcu_env, stdout=mcu_log, stderr=subprocess.STDOUT,
                                           pass_fds=(connection.fileno(), *((can_live.fd,) if can_live else ())))
        except BaseException:
            process.terminate()
            process.wait(timeout=5)
            raise
        finally:
            connection.close()
    deadline = started + args.seconds
    offset = 0
    tail = ''
    panic_seen = False
    while process.poll() is None and time.monotonic() < deadline and not stop_requested:
        if args.owner_pid and os.getppid() != args.owner_pid:
            stop_requested = True
            break
        if not (args.out / 'serial.log').exists():
            time.sleep(0.05)
            continue
        try:
            with (args.out / 'serial.log').open('rb') as reader:
                reader.seek(offset)
                chunk = reader.read()
                offset += len(chunk)
                tail += chunk.decode('utf-8', 'replace')
        except OSError as error:
            # WSL/DrvFS may transiently return ENODATA while QEMU appends a
            # large framed screenshot. Preserve the cursor and retry instead
            # of crashing the owner and terminating a healthy guest.
            if error.errno != errno.ENODATA:
                raise
            time.sleep(.05)
            continue
        if 'Kernel panic' in tail:
            panic_seen = True
            break
        tail = tail[-512:]
        time.sleep(0.25)
    if process.poll() is None:
        timeout = not panic_seen and not stop_requested
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
if mcu_process is not None:
    try:
        mcu_process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        mcu_process.terminate()
        try:
            mcu_process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            mcu_process.kill()
            mcu_process.wait()
    mcu_log.close()
serial = (args.out / 'serial.log').read_text(errors='replace') if (args.out / 'serial.log').exists() else ''
lines = serial.splitlines()
report = {'command': cmd, 'wall_seconds': time.monotonic() - started,
          'audio_capture_selected': args.audio_capture,
          'agent_transport': 'virtio-serial' if args.agent_virtio else 'console',
          'firmware_reboot_adapter': args.firmware_reboot,
          'usb_storage_controller': args.usb_storage,
          'persistent_state': str(state_disks.directory) if state_disks else None,
          'timeout': timeout, 'stop_requested': stop_requested, 'exit_code': process.returncode,
          'software_output_ready': 'SOFTWARE_OUTPUT_READY 800x480' in lines,
          'pattern_frame_callback': 'SOFTWARE_CLIENT_FRAME_OK' in lines,
          'opera_alive_at_final_sample': 'CMUEMU_OPERA_ALIVE' in lines,
          'guest_completed': 'CMUEMU_VIRT_SERVICES_DONE' in lines,
          'mmui_started': bool(re.search(r'^\d+,jciMMUI,SM_SVC_CMD_STARTED,', serial, re.M)),
          'mmui_stopped': bool(re.search(r'^[^,\r\n]+,jciMMUI,SM_SVC_CMD_STOPPED,', serial, re.M)),
          'kernel_panic': 'Kernel panic' in serial,
          'original_mcu_peer_selected': args.mcu_simulator is not None,
          'mcu_hello_acked': bool(re.search(r'^MCU_HELLO_ACKED\r?$', serial, re.M)),
          'full_cmu_boot': False, 'original_kernel': False,
          'vivante_emulated': False, 'audio_validated': False}
if mcu_process is not None:
    records = [line.removeprefix('CMU_MCU_RESULT ') for line in (args.out / 'mcu.log').read_text(errors='replace').splitlines()
               if line.startswith('CMU_MCU_RESULT ')]
    report['mcu'] = json.loads(records[-1]) if records else None
    report['mcu_exit_code'] = mcu_process.returncode
    report['mcu_instruction_limit'] = args.mcu_steps
    report['mcu_can_ack_peer_mask'] = args.mcu_can_ack_peers
    if can_live:
        can_live.close()
    report['mcu_can_live'] = can_live.counts if can_live else None
    report.update(mcu_hashes)
    report['mcu_timing'] = 'Instruction-time peripheral model; CPU pauses awaiting master packets only after SPI/DMA is armed; 8 ticks/byte, at least 65536 between frames; synthetic 100ms guest slots; no physical timing claim'
    report['mcu_link'] = None
    if report['mcu'] and report['mcu']['spi_live_frames']:
        subprocess.run([sys.executable, str(Path(__file__).with_name('analyze-mcu-link.py')),
                        '--mcu-log', str(args.out / 'mcu.log'), '--guest-serial', str(args.out / 'serial.log'),
                        '--out', str(args.out / 'mcu-link.json')], stdout=subprocess.DEVNULL, check=True)
        report['mcu_link'] = json.loads((args.out / 'mcu-link.json').read_text())
(args.out / 'probe.json').write_text(json.dumps(report, indent=2) + '\n')
if state_disks:
    state_disks.close()
print(json.dumps(report, indent=2))
passed = (report['guest_completed'] and report['software_output_ready'] and
          report['pattern_frame_callback'] and report['opera_alive_at_final_sample'] and
          report['mmui_started'] and not report['mmui_stopped'] and
          not report['kernel_panic'] and not timeout and not stop_requested)
if args.mcu_simulator:
    link = report['mcu_link']
    passed = (passed and report['mcu_hello_acked'] and link is not None and
              report['mcu']['reason'] == 'spi-transport-closed' and report['mcu_exit_code'] == 2 and
              all(link[direction]['complete_frames'] > 0 and not link[direction]['invalid_frames'] and
                  not link[direction]['trailing_bytes'] for direction in ('host_to_mcu', 'mcu_to_host')) and
              not any(link['guest_protocol_errors_observed'].values()))
raise SystemExit(0 if passed else 2)
