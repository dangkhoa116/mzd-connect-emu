"""Create an offline diagnostic SD with root, persist, data and account partitions.

This changes the storage backend; it does not implement FlashFX or Reliance.
All inputs are read-only. Use QEMU -snapshot when booting the generated image.
"""
import argparse
import json
import shutil
import struct
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root-image', type=Path, required=True)
parser.add_argument('--firmware-root', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--mke2fs', default='mke2fs')
args = parser.parse_args()
root = args.root_image.resolve()
backup = args.firmware_root / 'jci/integration/config-mfg-bak/passwd'
if not root.is_file() or not backup.is_file():
    parser.error('An existing raw ext2 root and firmware backup account database are required')
if args.out.exists():
    parser.error('Output exists; choose a fresh offline directory')
mib = 1024 * 1024
if root.stat().st_size != 1024 * mib:
    parser.error('This diagnostic layout requires an exactly 1024 MiB root image')
args.out.mkdir(parents=True)
seed = args.out / 'account-seed'
seed.mkdir(mode=0o700)
shutil.copyfile(backup, seed / 'passwd')
(seed / 'passwd').chmod(0o644)
layout = [('root', 1, 1024), ('persist', 1025, 128),
          ('data', 1153, 128), ('accounts', 1281, 8)]
parts = [root]
for name, _, size in layout[1:]:
    part = args.out / (name + '.ext2')
    with part.open('wb') as stream:
        stream.truncate(size * mib)
    cmd = [args.mke2fs, '-q', '-F', '-t', 'ext2', '-b', '4096', '-I', '128',
           '-O', 'filetype,sparse_super,large_file', '-L', 'EMU_' + name]
    if name == 'accounts':
        cmd += ['-d', str(seed)]
    subprocess.run(cmd + [str(part)], check=True)
    parts.append(part)
target = args.out / 'firmware-sd.img'
with target.open('wb') as dest:
    dest.truncate(2048 * mib)  # QEMU SD capacity must be a power of two.
    mbr = bytearray(512)
    for index, ((_, start, size), source) in enumerate(zip(layout, parts)):
        # LBA-only partitions; CHS is saturated, Linux consumes the LBA fields.
        struct.pack_into('<B3sB3sII', mbr, 446 + index * 16,
                         0, b'\xfe\xff\xff', 0x83, b'\xfe\xff\xff',
                         start * 2048, size * 2048)
        dest.seek(start * mib)
        with source.open('rb') as inp:
            while chunk := inp.read(1024 * 1024):
                if chunk.count(0) == len(chunk):
                    dest.seek(len(chunk), 1)
                else:
                    dest.write(chunk)
    mbr[510:] = b'\x55\xaa'
    dest.seek(0)
    dest.write(mbr)
report = {'image': str(target.resolve()), 'input_root': str(root),
          'partitions': [{'number': i + 1, 'name': name, 'start_mib': start,
                          'size_mib': size} for i, (name, start, size) in enumerate(layout)],
          'scope': 'SD/ext2 storage substitution; no NAND, FlashFX or Reliance emulation',
          'accounts': 'Firmware backup copied locally; contents omitted from report'}
(args.out / 'storage.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
