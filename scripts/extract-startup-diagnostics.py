"""Extract bounded private diagnostic blocks; raw files must stay under local/runs."""
import argparse
import base64
import gzip
import io
import json
from pathlib import Path
import re
import tempfile

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--serial', type=Path, required=True)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.out.exists():
    p.error('Choose a fresh output directory')
blocks = re.findall(r'^CMUEMU_DIAGNOSTIC_BEGIN ([a-z0-9-]+)\r?\n(.*?)^CMUEMU_DIAGNOSTIC_END \1\r?$',
                    args.serial.read_text(errors='replace'), re.M | re.S)
if not blocks:
    p.error('No complete diagnostic blocks')
counts = {}
events = {}
args.out.parent.mkdir(parents=True, exist_ok=True)
# A corrupt/interleaved UART dump must not leave apparently complete evidence.
with tempfile.TemporaryDirectory(prefix='.cmu-diagnostics-', dir=args.out.parent) as temporary:
    directory = Path(temporary) / 'evidence'
    directory.mkdir()
    for name, encoded in blocks:
        if name in counts or len(counts) >= 64 or len(encoded) > 12 * 1024 * 1024:
            raise ValueError('Duplicate/oversized diagnostic block')
        raw = base64.b64decode(''.join(encoded.splitlines()), validate=True)
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            data = stream.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError('Decompressed log exceeds bound')
        (directory / (name + '.log')).write_bytes(data)
        counts[name] = len(data)
        if name == 'sm-syslog':
            labels = {'normal_state': 'system_smm_StateEnter 859, SYSTEM_NormalState',
                      'boot_finished': 'Bootup finished!', 'tau_timeout': 'Tau connected timeout!',
                      'tau_disconnected': 'Tau is disconnected!',
                      'audio_manager_started': 'Audio manager service started!'}
            for line in data.decode(errors='replace').splitlines():
                timestamp = re.search(r'\[(\d+)\.(\d+):(\d+):(\d+)\.(\d+)\]', line)
                if timestamp:
                    day, hour, minute, second, fraction = timestamp.groups()
                    seconds = int(day) * 86400 + int(hour) * 3600 + int(minute) * 60 + int(second) + float('0.' + fraction)
                    for label, marker in labels.items():
                        if marker in line:
                            events.setdefault(label, []).append(round(seconds, 9))
    report = {'private_log_bytes': counts, 'startup_event_guest_seconds': events,
              'first_startup_event_order': sorted(events, key=lambda name: events[name][0]),
              'normal_state_observed': bool(events.get('normal_state')),
              'home_screen_verified': False, 'publish_raw_logs': False,
              'scope': 'Log timestamps only; image inspection is required to identify the final UI'}
    (directory / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    directory.rename(args.out)
print(json.dumps(report, indent=2))
