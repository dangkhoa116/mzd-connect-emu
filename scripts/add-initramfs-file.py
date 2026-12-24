"""Append one diagnostic file before a newc trailer; preserve original entries."""
import argparse
import gzip
import stat
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('archive', type=Path)
parser.add_argument('file', type=Path)
parser.add_argument('--name', required=True, help='New top-level guest filename')
parser.add_argument('--out', required=True, type=Path)
args = parser.parse_args()
if '/' in args.name or args.name in ('', '.', '..', 'TRAILER!!!') or '\x00' in args.name:
    parser.error('Use a new top-level filename')
if args.out.exists():
    parser.error('Output exists; select a new path')
blob = args.archive.read_bytes()
if blob[:2] == b'\x1f\x8b':
    blob = gzip.decompress(blob)
position = 0
max_inode = 0
while True:
    if blob[position:position + 6] not in (b'070701', b'070702'):
        raise ValueError('Expected complete newc CPIO archive')
    fields = [int(blob[position + 6 + j * 8:position + 14 + j * 8], 16) for j in range(13)]
    size, name_size = fields[6], fields[11]
    if name_size < 1:
        raise ValueError('Invalid CPIO filename')
    name_end = position + 110 + name_size
    name = blob[position + 110:name_end - 1].decode()
    start = (name_end + 3) & ~3
    if name_end > len(blob) or start + size > len(blob):
        raise ValueError('Truncated CPIO entry')
    if name == args.name:
        raise ValueError('Refusing to replace existing guest file')
    if name == 'TRAILER!!!':
        break
    max_inode = max(max_inode, fields[0])
    position = (start + size + 3) & ~3
name = args.name.encode() + b'\0'
data = args.file.read_bytes()
fields = [max_inode + 1, stat.S_IFREG | 0o755, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name), 0]
entry = b'070701' + ''.join(f'{value:08x}' for value in fields).encode() + name
entry += b'\0' * (-len(entry) % 4)
entry += data
entry += b'\0' * (-len(entry) % 4)
args.out.parent.mkdir(parents=True, exist_ok=True)
args.out.write_bytes(gzip.compress(blob[:position] + entry + blob[position:], mtime=0))
print('Created diagnostic initramfs:', args.out)
