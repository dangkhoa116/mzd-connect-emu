"""Extract and validate the private VIP S-record from a supplied CMU update."""
import argparse
import collections
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile


def inspect_srec(data):
    memory = {}
    records = collections.Counter()
    for number, line in enumerate(data.decode('ascii').splitlines(), 1):
        if not line or len(line) > 520 or not line.startswith('S'):
            raise ValueError(f'Invalid S-record at line {number}')
        kind = line[1]
        address_bytes = {'0': 2, '1': 2, '2': 3, '3': 4,
                         '5': 2, '6': 3, '7': 4, '8': 3, '9': 2}.get(kind)
        body = bytes.fromhex(line[2:])
        if address_bytes is None or len(body) < address_bytes + 2:
            raise ValueError('Unsupported or truncated S-record')
        if body[0] != len(body) - 1 or sum(body) % 256 != 255:
            raise ValueError(f'S-record length/checksum mismatch at line {number}')
        records[kind] += 1
        if kind not in ('1', '2', '3'):
            continue
        address = int.from_bytes(body[1:1 + address_bytes], 'big')
        payload = body[1 + address_bytes:-1]
        if address + len(payload) > 0x100000:
            raise ValueError('Image exceeds the M16C/60 20-bit address space')
        for offset, value in enumerate(payload):
            target = address + offset
            if target in memory and memory[target] != value:
                raise ValueError('Conflicting S-record overlap')
            memory[target] = value
    ranges = []
    for address in sorted(memory):
        if ranges and address == ranges[-1][1] + 1:
            ranges[-1][1] = address
        else:
            ranges.append([address, address])
    if any(address not in memory for address in range(0xffffc, 0x100000)):
        raise ValueError('Missing reset vector')
    reset = int.from_bytes(bytes(memory[a] for a in range(0xffffc, 0x100000)), 'little') & 0xfffff
    if reset not in memory:
        raise ValueError('Reset vector does not point to supplied code')
    return {'sha256': hashlib.sha256(data).hexdigest(), 'srec_bytes': len(data),
            'loaded_bytes': len(memory), 'records': dict(records),
            'ranges': ranges, 'reset_pc': reset}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware-up', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Choose a fresh private output directory')
    with zipfile.ZipFile(args.firmware_up) as archive:
        info = archive.getinfo('vip/e0000000002.dat.gz')
        if info.file_size > 4 * 1024 * 1024:
            parser.error('VIP archive entry exceeds the supported bound')
        compressed = archive.read(info)
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as source:
        image = source.read(8 * 1024 * 1024 + 1)
    if len(image) > 8 * 1024 * 1024:
        parser.error('VIP image exceeds the supported bound')
    result = inspect_srec(image)
    result.update({'cpu': 'M16C/60', 'part_reference': 'R5F35MCEJFF',
                   'source_entry': info.filename, 'firmware_modified': False})
    args.out.mkdir(parents=True)
    (args.out / 'vip.mot').write_bytes(image)
    (args.out / 'image.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
