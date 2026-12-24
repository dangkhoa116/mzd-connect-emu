"""Extract TOOB kernel records locally without executing firmware update scripts."""
import argparse
import gzip
import hashlib
import json
import struct
import zipfile
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('input', type=Path, help='Firmware .up, TOOB image, or gzipped TOOB image')
parser.add_argument('--out', type=Path, default=Path('local/boot'))
args = parser.parse_args()
if zipfile.is_zipfile(args.input):
    with zipfile.ZipFile(args.input) as archive:
        info = archive.getinfo('linux1/e0000000001.dat.gz')
        if info.file_size > 64 * 1024 * 1024:
            raise ValueError('Unexpected boot member size')
        blob = archive.read(info)
else:
    blob = args.input.read_bytes()
for _ in range(2):
    if blob[:2] != b'\x1f\x8b':
        break
    blob = gzip.decompress(blob)
if blob[:4] != b'TOOB' or len(blob) < 0x44:
    raise ValueError('Expected CMU TOOB header')
count = struct.unpack_from('<I', blob, 4)[0]
if count > 16 or 0x44 + count * 20 > len(blob):
    raise ValueError('Invalid record count')
records = []
seen = set()
# Validate all ranges before writing any payload.
for index in range(count):
    tag, size, offset, blocks, kind = struct.unpack_from('<5I', blob, 0x44 + index * 20)
    start = offset * 512
    if tag != 20 or size > blocks * 512 or start < 512 or start + size > len(blob) or kind in seen:
        raise ValueError('Invalid or duplicate boot record')
    seen.add(kind)
    name = {2: 'zImage', 1: 'cmdline', 0: 'initramfs'}.get(kind, f'record-{kind}')
    data = blob[start:start + size]
    if kind == 2 and (len(data) < 0x30 or struct.unpack_from('<I', data, 0x24)[0] != 0x016f2818):
        raise ValueError('Kernel is not an ARM zImage')
    records.append((name, data, {'kind': kind, 'bytes': size, 'offset': start,
                    'sha256': hashlib.sha256(data).hexdigest()}))
args.out.mkdir(parents=True, exist_ok=True)
for name, data, metadata in records:
    path = args.out / name
    if path.exists():
        raise FileExistsError(f'Refusing to overwrite {path}')
for name, data, metadata in records:
    (args.out / name).write_bytes(data)
report = {'format': 'CMU TOOB', 'records': {name: metadata for name, _, metadata in records}}
(args.out / 'boot-records.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
