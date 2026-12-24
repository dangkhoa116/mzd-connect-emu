"""Receive classical SocketCAN frames and prepare bounded original-MCU input.

This tool never transmits and never configures an interface. Controller ACK,
listen-only mode, bit timing and electrical behavior belong to the adapter.
Arrival time -> instruction conversion is an explicit diagnostic mapping.
Raw captures may identify a vehicle; keep the fresh output directory private.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import socket
import struct
import time


def decode_frame(packet):
    if len(packet) != 16:
        raise ValueError('Only 16-byte classical CAN frames are accepted')
    identifier, length, data = struct.unpack('=IB3x8s', packet)
    if identifier & 0x20000000 or length > 8:
        raise ValueError('Error frame or invalid DLC')
    extended, remote = bool(identifier & 0x80000000), bool(identifier & 0x40000000)
    identifier &= 0x1fffffff
    if not extended and identifier > 0x7ff:
        raise ValueError('Standard identifier exceeds 11 bits')
    return identifier, int(extended) | (int(remote) << 1), bytes(length) if remote else data[:length]


def input_line(packet, elapsed, bus, rate, start):
    if not math.isfinite(elapsed) or elapsed < 0 or bus not in (0, 1) or rate <= 0:
        raise ValueError('Invalid diagnostic clock/bus')
    step = start + int(elapsed * rate)
    if not 0 <= step <= 1_000_000_000:
        raise ValueError('Instruction budget exceeded')
    identifier, flags, data = decode_frame(packet)
    return f'{step} {bus} {identifier:x} {flags} {data.hex() or "-"}\n'


def capture(args):
    if args.out.exists(): raise ValueError('Choose a fresh private output directory')
    if not hasattr(socket, 'AF_CAN'): raise ValueError('A Linux SocketCAN host is required')
    socket.if_nametoindex(args.interface)
    frames = []
    rejected = 0
    with socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) as source:
        source.bind((args.interface,))
        source.settimeout(.25)
        begin = time.monotonic()
        while time.monotonic() - begin < args.seconds and len(frames) < args.max_frames:
            try: packet = source.recv(72)
            except socket.timeout: continue
            elapsed = time.monotonic() - begin
            try: line = input_line(packet, elapsed, args.bus, args.instructions_per_second, args.start_instruction)
            except ValueError:
                rejected += 1
                continue
            frames.append(line)
    args.out.mkdir(parents=True, mode=0o700)
    payload = ''.join(frames).encode('ascii')
    target = args.out / 'can-input-private.txt'
    target.write_bytes(payload)
    report = {'scope':'SocketCAN receive only; explicit diagnostic instruction clock; not physical controller/timing validation',
              'frames':len(frames), 'rejected':rejected, 'bus':args.bus,
              'instructions_per_second':args.instructions_per_second,
              'start_instruction':args.start_instruction, 'input_sha256':hashlib.sha256(payload).hexdigest(),
              'transmit_calls':0, 'interface_configured':False}
    (args.out / 'capture.json').write_text(json.dumps(report, indent=2)+'\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interface', required=True)
    parser.add_argument('--bus', type=int, choices=(0,1), required=True)
    parser.add_argument('--seconds', type=int, choices=range(1,61), default=10, metavar='1..60')
    parser.add_argument('--max-frames', type=int, choices=range(1,257), default=256, metavar='1..256')
    parser.add_argument('--instructions-per-second', type=int, required=True)
    parser.add_argument('--start-instruction', type=int, default=2_000_000)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if not 1 <= args.instructions_per_second <= 1_000_000_000 or not 0 <= args.start_instruction <= 1_000_000_000:
        parser.error('Choose an explicit positive instruction rate and valid start instruction')
    if args.start_instruction + args.seconds * args.instructions_per_second > 1_000_000_000:
        parser.error('Selected arrival-time mapping exceeds the MCU instruction budget')
    print(json.dumps(capture(args),indent=2))
