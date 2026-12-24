"""The original VIP firmware behind the live CAN bridge, on the kernel's virtual CAN. No adapter, no car.

Frames go to CAN0; the firmware's own come out of CAN1. Four runs side by side, each in its
own private network: a silent bus, frames on a receive-only
bridge, the same with transmission allowed, and transmission without a peer that acknowledges.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
FRAME = struct.Struct('=IB3x8s')
CASES = {'silent': (False, False, 3), 'receive only': (True, False, 3), 'both ways': (True, True, 3), 'no peer': (True, True, 0)}
PRIVATE = ['unshare', '-rn', 'sh', '-c', 'for i in 0 1; do ip link add vcan$i type vcan && ip link set vcan$i up || exit 1; done; exec "$@"', 'sh']


def inside(args):
    """One run, already in the private network."""
    frames, transmit, peers = CASES[args.case]
    bus, other = (socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) for _ in range(2))
    bus.bind(('vcan0',))
    other.bind(('vcan1',))
    other.settimeout(.2)
    heard, sent, done = [], 0, threading.Event()

    def listen():
        while True:
            try:
                number, length, data = FRAME.unpack(other.recv(16))
                heard.append([number, data[:length].hex()])
            except TimeoutError:
                if done.is_set():
                    return
    listener = threading.Thread(target=listen)
    listener.start()
    runner = subprocess.Popen([sys.executable, '-B', str(HERE / 'run-mcu-probe.py'), '--simulator', str(args.simulator),
                               '--image', str(args.image), '--can-modes', '--gpio-input', '255', '--timer0-instruction-ticks',
                               '--can-interface', '0=vcan0', '--can-interface', '1=vcan1', *(['--can-transmit'] if transmit else []),
                               '--can-ack-peers', str(peers), '--steps', str(args.steps), '--seconds', '60', '--out', str(args.out)],
                              stdout=subprocess.DEVNULL)
    while runner.poll() is None:
        if frames:
            bus.send(FRAME.pack(0x390, 8, bytes([1] * 8)))
            sent += 1
        time.sleep(.01)
    done.set()
    listener.join()
    text = (args.out / 'serial.log').read_text(errors='replace')
    own = [[int(i, 16), data] for i, data in re.findall(r'CMU_MCU_CAN_TX bus=1 id=(0x[0-9a-f]+) length=\d+ data=([0-9a-f]*)', text)]
    print(json.dumps({'sent': sent, 'heard': heard, 'own': own, 'probe': json.loads((args.out / 'probe.json').read_text())}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('simulator', 'image', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--steps', type=int, default=20000000)
    parser.add_argument('--case', choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.case:
        return inside(args)
    args.out.mkdir(parents=True)

    def run(case):
        done = subprocess.run([*PRIVATE, sys.executable, '-B', __file__, '--case', case, '--steps', str(args.steps), '--simulator',
                               str(args.simulator), '--image', str(args.image), '--out', str(args.out / case.replace(' ', '-'))],
                              capture_output=True, text=True)
        if done.returncode:
            raise SystemExit(f'{case}: {done.stderr}')
        return json.loads(done.stdout)
    with ThreadPoolExecutor(4) as pool:
        result = dict(zip(CASES, pool.map(run, CASES)))
    cpu = {case: r['probe']['cpu'] for case, r in result.items()}
    live = {case: r['probe']['can_live'] for case, r in result.items()}
    silent, receive, both, alone = CASES
    checks = {
        'a silent bus gives the firmware nothing': cpu[silent]['can_received'] == [0, 0],
        'the firmware gets frames': all(cpu[c]['can_received'][0] > 50 and cpu[c]['can_received'][1] == 0 for c in (receive, both, alone)),
        'one more interrupt for each': cpu[receive]['delivered_irqs'] - cpu[silent]['delivered_irqs'] == cpu[receive]['can_received'][0],
        'new firmware code runs': cpu[receive]['unique_pcs'] > cpu[silent]['unique_pcs'],
        'its own frames on CAN1 stay unheard while receive-only': all(result[c]['own'] and not result[c]['heard'] and
                                                               live[c]['not transmitted'] == len(result[c]['own']) for c in (silent, receive)),
        'heard exactly when allowed': result[both]['own'] and result[both]['heard'] == result[both]['own'],
        'nothing leaves without a peer': not result[alone]['own'] and not result[alone]['heard'],
    }
    checks = {name: bool(value) for name, value in checks.items()}
    report = {'scope': 'Original VIP firmware, model of its CAN controllers, virtual CAN; no adapter, not a car result',
              'image_sha256': result[silent]['probe']['image']['sha256'], 'checks': checks, 'pass': all(checks.values()),
              'runs': {c: {'sent': r['sent'], 'bridge': live[c], 'firmware received': cpu[c]['can_received'],
                           'firmware sent': cpu[c]['can_transmitted'], 'interrupts': cpu[c]['delivered_irqs']} for c, r in result.items()}}
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    print('PASS' if report['pass'] else 'FAIL')
    return 0 if report['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
