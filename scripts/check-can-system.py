"""Live CAN through the whole chain: virtual CAN, original VIP firmware, original Linux VIM/VBS and HMI.

Three guests side by side, each in its own private network: a silent bus, frames on a receive-only
bridge, and the same with transmission allowed. GUEST is a folder made by
prepare-software-system.py with --mcu-bridge. No adapter, not a car result.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('live', HERE / 'check-can-live.py')
live = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live)
CASES = {'silent': (False, False), 'receive only': (True, False), 'both ways': (True, True)}
# Numbers the firmware accepts on its second bus (a sample), and none that it sends itself.
IDS = [0x130, 0x165, 0x167, 0x202, 0x20a, 0x211, 0x215, 0x21b, 0x21c, 0x21d, 0x228, 0x240, 0x249, 0x24a, 0x24b, 0x25d, 0x274,
       0x340, 0x35f, *range(0x80, 0x100, 3), *range(0x400, 0x4e0, 2)]
FILES = ('qemu', 'kernel', 'initrd', 'root_image', 'mesa_image', 'simulator', 'image')


def inside(args):
    """One guest, already in the private network."""
    frames, transmit = CASES[args.case]
    bus, ear = (socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) for _ in range(2))
    bus.bind(('vcan1',))
    ear.bind(('vcan1',))
    ear.settimeout(.2)
    heard, sent, done = [], 0, threading.Event()

    def listen():
        while True:
            try:
                number, length, data = live.FRAME.unpack(ear.recv(16))
                if number not in IDS:
                    heard.append(number)
            except TimeoutError:
                if done.is_set():
                    return
    listener = threading.Thread(target=listen)
    listener.start()
    command = [sys.executable, '-B', str(HERE / 'run-software-system.py'), '--audio-devices', '--mcu-steps', '1000000000',
               '--mcu-can-interface', '0=vcan0', '--mcu-can-interface', '1=vcan1', '--mcu-can-ack-peers', '3',
               '--seconds', '240', '--out', str(args.out), *(['--mcu-can-transmit'] if transmit else [])]
    for name in FILES:
        command += [{'simulator': '--mcu-simulator', 'image': '--mcu-image'}.get(name, '--' + name.replace('_', '-')), str(getattr(args, name))]
    begun = time.monotonic()
    runner = subprocess.Popen(command, stdout=subprocess.DEVNULL)
    while runner.poll() is None:
        if frames:
            step = int((time.monotonic() - begun) / 5)      # new made-up data every 5 s, zeros in between
            data = bytes((step * 37 + 16 * (k + 1)) & 255 if step % 2 else 0 for k in range(8))
            bus.send(live.FRAME.pack(IDS[sent % len(IDS)], 8, data))
            sent += 1
        time.sleep(.005)
    done.set()
    listener.join()
    print(json.dumps({'exit': runner.returncode, 'sent': sent, 'heard': heard}))


def spi(folder):
    """Payloads the VIP firmware sent to Linux: {message number: set of data}."""
    data = bytes(int(tx, 16) for tx in re.findall(r'^CMU_MCU_SPI bits=8 rx=0x[0-9a-f]+ tx=0x([0-9a-f]+) step=\d+$',
                                                 (folder / 'mcu.log').read_text(errors='replace'), re.M))
    result = {}
    for i in range(0, len(data) // 20 * 20, 20):
        result.setdefault(int.from_bytes(data[i:i + 2], 'little'), set()).add(data[i + 2:i + 19].hex())
    return result


def settings(folder):
    """Vehicle-setting answers that the original VBS logged and passed on."""
    subprocess.run([sys.executable, '-B', str(HERE / 'extract-startup-diagnostics.py'), '--serial', str(folder / 'serial.log'),
                    '--out', str(folder / 'logs')], check=True, stdout=subprocess.DEVNULL)
    log = (folder / 'logs/sm-syslog.log').read_text(errors='replace')
    return len(re.findall(r'VBS_SETTINGS_\w+_Customize\w+ .*Sending the ', log))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in FILES + ('out',):
        parser.add_argument('--' + name.replace('_', '-'), type=Path, required=True)
    parser.add_argument('--case', choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.case:
        return inside(args)
    args.out.mkdir(parents=True)

    def run(case):
        folder = args.out / case.replace(' ', '-')
        command = [*live.PRIVATE, sys.executable, '-B', __file__, '--case', case, '--out', str(folder)]
        for name in FILES:
            command += ['--' + name.replace('_', '-'), str(getattr(args, name))]
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(f'{case}: {done.stderr}')
        return {**json.loads(done.stdout), 'probe': json.loads((folder / 'probe.json').read_text()), 'spi': spi(folder), 'vbs': settings(folder)}
    with ThreadPoolExecutor(3) as pool:
        result = dict(zip(CASES, pool.map(run, CASES)))
    for case, r in result.items():
        p, r['new'] = r['probe'], {k for k in r['spi'] if k not in result['silent']['spi']}
        print(f"{case}: put on the bus {r['sent']}, taken by the firmware {p['mcu']['can_received'][1]}, "
              f"SPI messages to Linux {p['mcu_link']['mcu_to_host']['complete_frames']}, "
              f"kinds not seen on the silent bus {len(r['new'])}, settings passed on by VBS {r['vbs']}, "
              f"firmware frames on the bus {len(r['heard'])}, bridge {p['mcu_can_live']}")
    silent, receive, both = result.values()
    checks = {
        'all three guests start the original HMI with an intact SPI link': all(not r['exit'] for r in result.values()),
        'silent bus: the firmware takes nothing and VBS passes nothing on': silent['probe']['mcu']['can_received'] == [0, 0] and not silent['vbs'],
        'frames reach the firmware': all(r['probe']['mcu']['can_received'][1] > 1000 for r in (receive, both)),
        'the firmware tells Linux about them': all(len(r['new']) >= 10 for r in (receive, both)),
        'the original VBS passes them on': all(r['vbs'] >= 5 for r in (receive, both)),
        'receive only: nothing leaves': not silent['heard'] and not receive['heard'] and receive['probe']['mcu_can_live']['transmitted'] == 0,
        'both ways: every firmware frame leaves': len(both['heard']) == both['probe']['mcu_can_live']['transmitted'] > 0}
    for name, passed in checks.items():
        print('PASS' if passed else 'FAIL', name)
    return 0 if all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
