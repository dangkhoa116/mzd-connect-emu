#!/usr/bin/env python3
"""What the original VIP controller program tells the HUD when two programs share it.

The unmodified vip.mot runs in the MCU model. This script plays the car's VIM on its SPI:
a phone's navigation (no speed limit, three pieces of road name) every 441 ticks, and an
add-on that answers each arrow with the same arrow plus limit 60. The result is read from
the CAN frames the program sends by itself. Runs differ in when the phone starts. Control:
the same messages with the limit already in the phone's own arrow. Linux host only.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import socket
import subprocess

TICK = 32000            # instructions; about 1 ms, see docs/ADDON-LAB.md
LAST = 4900             # ticks; soon after, the program reads a register that is not modelled
START, EVERY = 1000, 441
ROAD = 'Nguyen Van Linh'


def message(number, data=b''):
    frame = (number.to_bytes(2, 'little') + bytes([len(data)]) + data).ljust(19, b'\0')
    return frame + bytes([sum(frame) & 255])


def arrow(distance, limit):
    return message(0x145, bytes([0xde, 0x5e, 3]) + distance.to_bytes(2, 'little') + b'\1'
                   + limit.to_bytes(2, 'little') + bytes([2 if limit else 0, 5]))


def pieces():
    return [message(0x145, bytes([0xde, 0x5f, 15 << 3 | k + 1, 5]) + ROAD[5 * k:5 * k + 5].encode('utf-16-le'))
            for k in range(3)]


def plan(shared, offset, gap):
    """(tick, message) in the order the car's VIM would send them."""
    out = [(0, message(2)), (100, message(0x144, b'\1'))]
    for k, at in enumerate(range(START + offset, LAST, EVERY)):
        distance = 9000 - 10 * k
        out += [(at, arrow(distance, 0 if shared else 60))] + [(at, piece) for piece in pieces()]
        out.append((at + gap, arrow(distance, 60)))
    return out


def decode(data):
    """CAN 0x3d1: arrow, distance, its unit, limit, its unit."""
    head, limit = int(data[:6], 16), int(data[6:9], 16)
    return head >> 18, head >> 3 & 0x7fff, head & 7, limit >> 2, limit & 3


def frames(text):
    return [(int(step) / TICK, *decode(data)) for data, step in
            re.findall(r'CAN_TX bus=1 id=0x3d1 length=8 data=(\w{16}) step=(\d+)', text)]


def play(args, shared, offset):
    name = f'{"shared" if shared else "control"}-{offset}'
    ours, theirs = socket.socketpair()
    env = {k: v for k, v in os.environ.items() if not k.startswith('CMU_MCU_')}
    env |= {'CMU_MCU_PROBE': '1', 'CMU_MCU_MAX_STEPS': str(LAST * TICK), 'CMU_MCU_CAN_MODES': '1',
            'CMU_MCU_TIMER0': '1', 'CMU_MCU_GPIO_INPUT': '255', 'CMU_MCU_CAN_ACK_PEERS': '3',
            'CMU_MCU_SPI_FD': str(theirs.fileno()), 'CMU_MCU_SPI_ON_CALL': '3200'}
    log = args.out / f'{name}.log'
    with log.open('w') as output:
        process = subprocess.Popen([args.simulator, '-m', 'm16c', args.image], env=env,
                                   pass_fds=(theirs.fileno(),), stdout=output, stderr=subprocess.STDOUT)
    theirs.close()
    ours.settimeout(120)
    todo = plan(shared, offset, args.gap)
    sent = now = 0
    acknowledge = waiting = False
    try:
        while True:
            fresh = not acknowledge and not waiting and sent < len(todo) and todo[sent][0] * TICK <= now
            ours.sendall(b'\xc1\x03' + bytes(18) if acknowledge else todo[sent][1] if fresh else message(0))
            reply = b''
            while len(reply) < 28:
                more = ours.recv(28 - len(reply))
                if not more:
                    raise ConnectionError
                reply += more
            number, now = int.from_bytes(reply[:2], 'little'), int.from_bytes(reply[20:], 'little')
            if fresh:
                sent, waiting = sent + 1, True
            elif number == 0x3c1:
                waiting = False
            acknowledge = number not in (0, 0x3c1, 0x3c2, 0xffff)
    except ConnectionError:
        pass
    finally:
        ours.close()
        process.wait(30)
    text = log.read_text(errors='replace')
    seen = [f for f in frames(text) if f[0] > START + offset]
    return {'case': 'shared' if shared else 'control', 'offset': offset, 'messages': sent,
            'whole run': '"reason":"instruction-limit"' in text,
            'every': sorted({round(b[0] - a[0]) for a, b in zip(seen, seen[1:])}),
            'limits': [f[4] for f in seen], 'arrows': sorted({f[1] for f in seen})}


def judge(runs):
    limits = {case: [x for r in runs if r['case'] == case for x in r['limits']] for case in ('shared', 'control')}
    return {'runs complete': all(r['whole run'] and r['arrows'] == [3] and len(r['limits']) > 5 for r in runs),
            'one frame every 400 ticks': all(r['every'] == [400] for r in runs),
            'control keeps the limit': set(limits['control']) == {60},
            'shared loses it now and then': set(limits['shared']) == {0, 60}
                                            and limits['shared'].count(0) < len(limits['shared']) / 5}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--simulator', type=Path, required=True, help='sim/m32c/run of build-mcu-sim.py')
    parser.add_argument('--image', type=Path, required=True, help='vip.mot of prepare-mcu-image.py')
    parser.add_argument('--gap', type=int, default=30, help="ticks from the phone's arrow to the add-on's answer")
    parser.add_argument('--jobs', type=int, default=10)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    cases = [(shared, offset) for shared in (True, False) for offset in range(0, 50, 10)]
    with ThreadPoolExecutor(args.jobs) as pool:
        runs = list(pool.map(lambda case: play(args, *case), cases))
    checks = judge(runs)
    (args.out / 'report.json').write_text(json.dumps({'checks': checks, 'runs': runs}, indent=2) + '\n')
    for run in runs:
        print(run['case'], run['offset'], run['every'], *run['limits'])
    print(json.dumps(checks, indent=2))
    print('PASS' if all(checks.values()) else 'FAIL')
    return 0 if all(checks.values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
