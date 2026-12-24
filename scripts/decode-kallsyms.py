"""Recover legacy ARM32 absolute kallsyms from a local decompressed memory dump."""
import argparse
import bisect
import json
import struct
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dump', type=Path)
parser.add_argument('--base', type=lambda s: int(s, 0), default=0x80008000)
parser.add_argument('--out', type=Path, default=Path('local/kallsyms.json'))
parser.add_argument('--lookup', type=lambda s: int(s, 0), action='append', default=[])
args = parser.parse_args()
blob = args.dump.read_bytes()
words = struct.unpack('<' + 'I' * (len(blob) // 4), blob[:len(blob) // 4 * 4])
candidates = []
start = 0
for index, value in enumerate(words):
    if not args.base <= value < args.base + len(blob) + 0x100000 or index > start and value < words[index - 1]:
        count = index - start
        if count > 1000 and value == count:
            candidates.append((count, start * 4))
        start = index + 1
symbols = None
for count, offset in sorted(candidates, reverse=True):
    try:
        position = offset + count * 4 + 4
        while blob[position] == 0:
            position += 1
        compressed = []
        for _ in range(count):
            size = blob[position]
            if size == 0:
                raise ValueError('Empty symbol')
            compressed.append(blob[position + 1:position + 1 + size])
            position += 1 + size
        for alignment in (4, 8, 16):
            try:
                markers = (position + alignment - 1) & ~(alignment - 1)
                token_start = markers + ((count + 255) // 256) * 4
                token_start = (token_start + alignment - 1) & ~(alignment - 1)
                cursor = token_start
                tokens, offsets = [], []
                for _ in range(256):
                    offsets.append(cursor - token_start)
                    end = blob.index(b'\0', cursor)
                    tokens.append(blob[cursor:end].decode('ascii'))
                    cursor = end + 1
                token_index = (cursor + alignment - 1) & ~(alignment - 1)
                if struct.unpack_from('<256H', blob, token_index) != tuple(offsets):
                    continue
                addresses = struct.unpack_from('<' + 'I' * count, blob, offset)
                names = [''.join(tokens[token] for token in name) for name in compressed]
                symbols = list(zip(addresses, names))
                break
            except (ValueError, UnicodeDecodeError, struct.error, IndexError):
                continue
        if symbols:
            break
    except (ValueError, IndexError):
        continue
if not symbols:
    raise ValueError('No validated legacy absolute kallsyms table found; relative/new formats are unsupported')
args.out.parent.mkdir(parents=True, exist_ok=True)
args.out.write_text(json.dumps(symbols) + '\n')
print('Recovered', len(symbols), 'symbols to', args.out)
addresses = [entry[0] for entry in symbols]
for address in args.lookup:
    index = bisect.bisect_right(addresses, address) - 1
    if index < 0:
        print(hex(address), 'before first symbol')
    else:
        value, name = symbols[index]
        print(hex(address), name, '+', hex(address - value))
