"""Summarize original-MCU SPI frames without publishing raw firmware traces."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--mcu-log', type=Path, required=True)
p.add_argument('--guest-serial', type=Path)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.out.exists():
    p.error('Choose a new output file')
text = args.mcu_log.read_text(errors='replace')
words = re.findall(r'^CMU_MCU_SPI bits=(\d+) rx=0x([0-9a-f]+) tx=0x([0-9a-f]+) step=(\d+)$', text, re.M)
if not words or any(int(bits) != 8 for bits, *_ in words):
    p.error('Expected a nonempty byte-mode MCU SPI capture')
records = [json.loads(line.removeprefix('CMU_MCU_RESULT ')) for line in text.splitlines()
           if line.startswith('CMU_MCU_RESULT ')]

def frames(column):
    data = bytes(int(word[column], 16) for word in words)
    packets = [data[i:i + 20] for i in range(0, len(data) // 20 * 20, 20)]
    invalid = []
    ids = Counter()
    for number, frame in enumerate(packets, 1):
        message_id = int.from_bytes(frame[:2], 'little')
        ids[f'0x{message_id:03x}'] += 1
        control = message_id in (0x3c1, 0x3c2) and frame[2:] == bytes(18)
        checksum = frame[2] <= 16 and frame[19] == sum(frame[:19]) % 256
        if not (control or checksum):
            invalid.append(number)
    return {'complete_frames': len(packets), 'trailing_bytes': len(data) % 20,
            'invalid_frames': len(invalid), 'first_invalid_frame_numbers': invalid[:16],
            'message_id_counts': dict(sorted(ids.items()))}

guest = args.guest_serial.read_text(errors='replace') if args.guest_serial else ''
result = {'host_to_mcu': frames(1), 'mcu_to_host': frames(2),
          'cpu': {k: v for k, v in (records[-1] if records else {}).items() if k != 'mmio'},
          'guest_hello_acked': bool(re.search(r'^MCU_HELLO_ACKED\r?$', guest, re.M)),
          'guest_protocol_errors_observed': {
              key: guest.count(value) for key, value in {
                  'checksum': 'CheckSum Result is NG',
                  'unexpected_ack': 'ACK reception other than expected',
                  'unexpected_nak': 'NACK reception other than expected',
                  'bridge_timeout': 'MCU serial transfer: Connection timed out'}.items()},
          'guest_log_coverage': 'Selected startup and final log excerpts; counts are observations, not exhaustive totals',
          'full_mcu_validated': False, 'physical_timing_validated': False,
          'vivante_rendering': False}
args.out.parent.mkdir(parents=True, exist_ok=True)
args.out.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
