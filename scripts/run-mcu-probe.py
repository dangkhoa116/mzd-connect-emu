"""Run original VIP CPU code with bounded, explicitly selected board diagnostics."""
import argparse
import can_bridge
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--simulator', type=Path, required=True)
parser.add_argument('--image', type=Path, required=True)
parser.add_argument('--steps', type=int, default=500000)
parser.add_argument('--seconds', type=int, default=30)
parser.add_argument('--can-modes', action='store_true')
parser.add_argument('--can-input', type=Path, help='Explicit CAN events: instruction bus hex-id flags hex-data (or -), at most 256 lines')
parser.add_argument('--can-interface', type=can_bridge.parse, action='append', default=[], metavar='BUS=NAME',
                    help='Live SocketCAN interface on CAN0 or CAN1, for example 0=can0; receive only')
parser.add_argument('--can-transmit', action='store_true', help="Also send the firmware's frames; virtual interfaces only")
parser.add_argument('--can-ack-peers', type=lambda s: int(s, 0), default=0, help='Explicit virtual CAN ACK peer bitmask: bit 0 CAN0, bit 1 CAN1')
parser.add_argument('--gpio-input', type=lambda s: int(s, 0),
                    help='Explicit synthetic byte input on every port; omit to stop on unconnected GPIO')
parser.add_argument('--timer0-instruction-ticks', action='store_true',
                    help='One TA0 timer-source tick per instruction; not cycle accurate')
parser.add_argument('--trace-application', action='store_true', help='Private detailed CPU trace, potentially large')
parser.add_argument('--trace-can', action='store_true', help='Private CPU trace of 200000 instructions after first accepted CAN input, omitting the known idle loop')
parser.add_argument('--spi-input', type=Path, help='Explicit external-master input bytes for SS0, maximum 4096 bytes')
parser.add_argument('--spi-word-ticks', type=int, default=8, help='Instruction ticks between SPI words in each 20-byte burst')
parser.add_argument('--spi-frame-gap-ticks', type=int, default=8192, help='Instruction ticks between 20-byte master bursts')
parser.add_argument('--out', type=Path, required=True)
args = parser.parse_args()
if args.can_input or args.can_ack_peers:
    if not args.can_modes or not 0 <= args.can_ack_peers <= 3:
        parser.error('CAN stimuli require --can-modes and an ACK mask in 0..3')
    if args.can_input and (not args.can_input.is_file() or args.can_input.stat().st_size > 32768):
        parser.error('CAN input must be an existing file of at most 32768 bytes')
if args.can_interface and (args.can_input or not args.can_modes):
    parser.error('--can-interface needs --can-modes and no --can-input')
if args.can_transmit and not args.can_interface:
    parser.error('--can-transmit needs --can-interface')
if args.out.exists() or not 1 <= args.steps <= 1000000000 or not 1 <= args.seconds <= 60:
    parser.error('Choose a fresh directory, 1..1000000000 steps and 1..60 wall seconds')
if args.gpio_input is not None and not 0 <= args.gpio_input <= 255:
    parser.error('GPIO input must fit one byte')
if not all(1 <= value <= 1000000 for value in (args.spi_word_ticks, args.spi_frame_gap_ticks)):
    parser.error('SPI intervals must be in 1..1000000 instruction ticks')
spec = importlib.util.spec_from_file_location('mcu_image', Path(__file__).with_name('prepare-mcu-image.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
image = module.inspect_srec(args.image.read_bytes())
args.out.mkdir(parents=True)
env = {k: v for k, v in os.environ.items() if not k.startswith('CMU_MCU_')}
env.update(CMU_MCU_PROBE='1', CMU_MCU_MAX_STEPS=str(args.steps))
for enabled, name in [(args.can_modes, 'CMU_MCU_CAN_MODES'),
                      (args.trace_can, 'CMU_MCU_TRACE_CAN'),
                      (args.timer0_instruction_ticks, 'CMU_MCU_TIMER0'),
                      (args.trace_application, 'CMU_MCU_TRACE_APP')]:
    if enabled:
        env[name] = '1'
if args.gpio_input is not None:
    env['CMU_MCU_GPIO_INPUT'] = str(args.gpio_input)
if args.can_input:
    env['CMU_MCU_CAN_INPUT'] = str(args.can_input.resolve())
if args.can_ack_peers:
    env['CMU_MCU_CAN_ACK_PEERS'] = str(args.can_ack_peers)
if args.spi_input is not None:
    if not args.spi_input.is_file() or args.spi_input.stat().st_size > 4096:
        parser.error('SPI input must be an existing file of at most 4096 bytes')
    env['CMU_MCU_SPI_INPUT'] = str(args.spi_input.resolve())
    env['CMU_MCU_SPI_WORD_TICKS'] = str(args.spi_word_ticks)
    env['CMU_MCU_SPI_FRAME_GAP_TICKS'] = str(args.spi_frame_gap_ticks)
bridge = can_bridge.Bridge(dict(args.can_interface), args.can_transmit) if args.can_interface else None
if bridge:
    env['CMU_MCU_CAN_FD'] = str(bridge.fd)
timed_out = False
with (args.out / 'serial.log').open('w') as log:
    try:
        process = subprocess.run([str(args.simulator.resolve()), '-m', 'm16c', str(args.image.resolve())],
                                 env=env, stdout=log, stderr=subprocess.STDOUT, timeout=args.seconds,
                                 pass_fds=(bridge.fd,) if bridge else ())
        exit_code = process.returncode
    except subprocess.TimeoutExpired:
        timed_out, exit_code = True, None
if bridge:
    bridge.close()
text = (args.out / 'serial.log').read_text(errors='replace')
records = [line.removeprefix('CMU_MCU_RESULT ') for line in text.splitlines()
           if line.startswith('CMU_MCU_RESULT ')]
cpu = json.loads(records[-1]) if records else None
result = {'image': image, 'simulator_sha256': hashlib.sha256(args.simulator.read_bytes()).hexdigest(),
          'steps_requested': args.steps, 'wall_timeout': timed_out, 'exit_code': exit_code,
          'cpu': cpu, 'firmware_modified': False, 'full_mcu_boot': False,
          'spi_connected_to_cmu': False, 'physical_timing_validated': False,
          'can_input_sha256': hashlib.sha256(args.can_input.read_bytes()).hexdigest() if args.can_input else None,
          'can_ack_peer_mask': args.can_ack_peers, 'can_live': bridge.counts if bridge else None,
          'spi_master_scenario': None if args.spi_input is None else {
              'input_sha256': hashlib.sha256(args.spi_input.read_bytes()).hexdigest(),
              'input_bytes': args.spi_input.stat().st_size, 'burst_bytes': 20,
              'start_instruction': 1500000, 'word_instruction_ticks': args.spi_word_ticks,
              'frame_gap_instruction_ticks': args.spi_frame_gap_ticks},
          'scope': 'GNU M16C core, documented reset subset, diagnostic register latches; unknown SFR reads stop'}
(args.out / 'probe.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k: v for k, v in result.items() if k not in ('image', 'cpu')} |
                 {'cpu': {k: v for k, v in (cpu or {}).items() if k != 'mmio'}}, indent=2))
# Reaching an instruction limit or an unsupported device is not a boot pass.
raise SystemExit(3 if timed_out or cpu is None else 2)
