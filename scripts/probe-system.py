"""Bounded original-kernel boot probe on upstream QEMU SABRE Lite; no GPU model."""
import argparse
import json
import subprocess
import struct
import time
import os
import re
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--gpu-fe-probe', action='store_true', help='Execute a bounded WAIT/LINK/NOP/END subset; no rendering, identity or completion IRQs')
parser.add_argument('--gpu-reset-probe', action='store_true', help='Enable diagnostic 3D reset/idle control only; no GPU execution')
parser.add_argument('--clock-probe', action='store_true', help='Enable bounded GPT counter/virtual-clock diagnostics; no timer semantics changed')
parser.add_argument('--vip-stub', action='store_true', help='Enable the experimental synthetic VIP SPI/GPIO protocol probe')
parser.add_argument('--sd-bus', default='/cmu-usdhc3/sd-bus', help='CMU uses USDHC3; select another QEMU SD bus if needed')
parser.add_argument('--sd-image', type=Path, help='Optional whole-device SD image; writes are redirected to a temporary snapshot')
parser.add_argument('--append-extra', default='', help='Explicit additional guest kernel arguments for diagnostic/adapted boots')
parser.add_argument('--console-commands', type=Path, help='Optional trusted guest-shell commands sent after the ready marker')
parser.add_argument('--console-ready', default='CMUEMU: diagnostic shell ready')
parser.add_argument('--stop-marker', help='Stop after this complete guest serial line is observed')
parser.add_argument('--qemu', default='qemu-system-arm')
parser.add_argument('--cpus', type=int, choices=(1,2,4), default=4, help='Explicit diagnostic CPU count; default SABRE Lite quad-core')
parser.add_argument('--kernel', type=Path, required=True)
parser.add_argument('--initrd', type=Path, required=True)
parser.add_argument('--icount-shift', type=int, choices=range(0, 11), help='Optional deterministic instruction-count timing; diagnostic mode')
parser.add_argument('--machine-id', type=lambda value: int(value, 0), help='Optional legacy ARM board ID, e.g. 0xefd for the inspected JCI kernel')
parser.add_argument('--init-preload', help='Diagnostic-only guest LD_PRELOAD path included in the supplied initramfs')
parser.add_argument('--debug-initcalls', action='store_true')
parser.add_argument('--seconds', type=int, default=15)
parser.add_argument('--out', type=Path, default=Path('runs/system-probe'))
args = parser.parse_args()
if not 1 <= args.seconds <= 3600:
    parser.error('--seconds must be between 1 and 3600 (host wall seconds)')
for path in (args.kernel, args.initrd):
    if not path.is_file():
        parser.error(f'Missing local input: {path}')
args.out.mkdir(parents=True, exist_ok=True)
command = [args.qemu, '-M', 'sabrelite', '-smp', str(args.cpus), '-m', '1G', '-display', 'none',
           '-monitor', 'none', '-serial', 'null', '-serial', 'stdio', '-nic', 'none',
           '-kernel', str(args.kernel.resolve()), '-initrd', str(args.initrd.resolve()),
           '-append', 'console=ttymxc1,115200 earlyprintk loglevel=8 panic=0']
if args.gpu_reset_probe:
    command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-reset-probe,value=on']
if args.gpu_fe_probe:
    command += ['-global', 'driver=fsl-imx6,property=cmu-gpu-fe-probe,value=on']
if args.clock_probe:
    command += ['-global', 'driver=imx6.gpt,property=cmu-clock-probe,value=on']
if args.vip_stub:
    command += ['-global', 'driver=cmu.vip-stub,property=enabled,value=on']
if args.sd_image is not None:
    if not args.sd_image.is_file():
        parser.error('Missing SD image')
    drive_path = str(args.sd_image.resolve()).replace(',', ',,')
    command += ['-drive', f'file={drive_path},format=raw,if=none,id=cmu-rootfs',
                '-device', f'sd-card,drive=cmu-rootfs,bus={args.sd_bus}', '-snapshot']
if args.append_extra:
    command[command.index('-append') + 1] += ' ' + args.append_extra
if args.icount_shift is not None:
    command += ['-icount', f'shift={args.icount_shift},align=off,sleep=off']
if args.machine_id is not None:
    if not 0 <= args.machine_id <= 0xffffffff:
        parser.error('machine ID must fit uint32')
    # Keep QEMU-generated ATAGs and kernel placement; only replace initial r1.
    stub = args.out.resolve() / 'legacy-bootstub.bin'
    stub.write_bytes(struct.pack('<7I', 0xe3a00000, 0xe59f1004, 0xe59f2004, 0xe59ff004,
                                args.machine_id, 0x10000100, 0x10010000))
    command += ['-device', f'loader,file={stub},addr=0x10001000,cpu-num=0,force-raw=on']
if args.debug_initcalls:
    command[command.index('-append') + 1] += ' initcall_debug lpj=8495104'
if args.init_preload:
    if not args.init_preload.startswith('/') or any(c.isspace() for c in args.init_preload):
        parser.error('Use an absolute guest preload path without spaces')
    command[command.index('-append') + 1] += ' LD_PRELOAD=' + args.init_preload
version = subprocess.check_output([args.qemu, '--version'], text=True).splitlines()[0]
timed_out = False
with (args.out / 'serial.log').open('w') as log:
    wall_start = time.monotonic()
    process = subprocess.Popen(command, stdin=subprocess.PIPE if args.console_commands else None,
                               stdout=log, stderr=subprocess.STDOUT,
                               env=dict(os.environ, TMPDIR=str(args.out.resolve())))
    deadline = time.monotonic() + args.seconds
    console_sent = False
    console_payload = None
    console_offset = 0
    marker_seen = False
    while process.poll() is None and time.monotonic() < deadline:
        serial = (args.out / 'serial.log').read_text(errors='replace')
        if args.stop_marker and args.stop_marker in serial.splitlines():
            marker_seen = True
            break
        if args.console_commands and console_payload is None:
            if args.console_ready in serial:
                console_payload = args.console_commands.read_bytes()
                if not console_payload.endswith(b'\n'):
                    console_payload += b'\n'
        if console_payload is not None and console_offset < len(console_payload):
            # Pace input to avoid overflowing the emulated UART receive FIFO.
            process.stdin.write(console_payload[console_offset:console_offset + 1])
            process.stdin.flush()
            console_offset += 1
            console_sent = console_offset == len(console_payload)
        time.sleep(0.025 if console_payload is not None and not console_sent else 0.25)
    if process.poll() is None:
        timed_out = not marker_seen
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
text = (args.out / 'serial.log').read_text(errors='replace')
panic = 'Kernel panic' in text
native_stopped = 'FATAL: init stopped' in text
shell_ready = 'CMUEMU: diagnostic shell ready' in text
status = ('kernel-panic' if panic else 'native-init-stopped' if native_stopped else
          'diagnostic-shell-observed' if shell_ready else
          'kernel-console-observed' if 'Linux version ' in text else
          'decompressor-only' if 'Uncompressing Linux... done, booting the kernel.' in text else
          'no-kernel-console')
report = {'qemu_version': version, 'status': status, 'timeout': timed_out,
          'cpus': args.cpus,
          'clock_probe': args.clock_probe,
          'clock_backstep_observed': 'CMUEMU_GPT_CLOCK_BACKSTEP_OBSERVED' in text.splitlines(),
          'late_compare_observed': 'CMUEMU_GPT_LATE_COMPARE_OBSERVED' in text.splitlines(),
          'clock_long_read_gap_observed': 'CMUEMU_GPT_CLOCK_LONG_GAP_OBSERVED' in text.splitlines(),
          'wall_seconds': time.monotonic() - wall_start,
          'stop_marker': args.stop_marker, 'stop_marker_observed': marker_seen,
          'exit_code': process.returncode, 'seconds': args.seconds, 'command': command,
          'machine_id_override': args.machine_id, 'initcall_debug': args.debug_initcalls,
          'sd_storage_adaptation': args.sd_image is not None, 'vip_protocol_stub': args.vip_stub, 'gpu_reset_probe': args.gpu_reset_probe, 'gpu_fe_probe': args.gpu_fe_probe, 'append_extra': args.append_extra,
          'gpu_fe_control_flow_observed': bool(re.search(r'CMU GPU\d FE: result=0 pc=0x[0-9a-f]+ instructions=\d+ waits=[1-9]\d* links=[1-9]\d*', text)),
          'gpu_fe_end_observed': bool(re.search(r'CMU GPU\d FE stopped: result=2 .*no completion IRQ', text)),
          'gpu_fe_unsupported_observed': bool(re.search(r'CMU GPU\d FE stopped: result=[34] ', text)),
          'diagnostic_shell_observed': shell_ready, 'kernel_panic_observed': panic,
          'native_init_stopped': native_stopped,
          'native_init_handoff_observed': 'CMUEMU: handing PID 1 to original init_cmu' in text,
          'galcore_delay_observed': 'gckOS_Delay' in text,
          'galcore_device_probe_failed': 'probe of galcore.0 failed with error' in text,
          'preloaded_module_acceptance_observed': 'accept explicitly preloaded module (EEXIST)' in text,
          'adapted_rootfs_mounted': 'CMUEMU: original rootfs mounted' in text,
          'console_command_marker_observed': bool(re.search(r'(?:^|[\r\n])CMUEMU_SHELL_COMMAND_OK[\r\n]', text)),
          'console_commands_sent': console_sent,
          'diagnostic_preload': args.init_preload, 'icount_shift': args.icount_shift,
          'lvds_log_observed': ' LVDS[' in text,
          'apbh_dma_probe_failed': 'probe of mxs-dma-apbh failed' in text,
          'full_cmu_boot': False, 'vivante_emulated': False}
(args.out / 'probe.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
# A kernel banner does not prove userspace/MMUI booted; this is only a probe.
raise SystemExit(3 if panic or native_stopped else 0 if status in ('kernel-console-observed', 'diagnostic-shell-observed') else 2)
