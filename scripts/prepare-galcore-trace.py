"""Prepare a private original-kernel galcore diagnostic initramfs; never boot it.

Appends a BusyBox shell and explicit JCI/deferred-init/galcore helpers while
preserving every original CPIO entry byte-for-byte. No SD/NAND adaptation,
firmware modification, graphics implementation or native-GUI claim is made.
"""
import argparse
import gzip
import hashlib
import io
import json
import stat
from pathlib import Path, PurePosixPath


MAX_ARCHIVE = 64 * 1024 * 1024
MAX_NAME = 4096
SCRIPTS = {
    'emu-gpu-init': '''#!/busybox sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
export LD_LIBRARY_PATH=/lib:/
/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
/busybox mount -t proc proc /proc
/busybox mount -t sysfs sysfs /sys
echo 'CMUEMU_GPU: original kernel, private diagnostic initramfs; no native GUI or Vivante claim'
/busybox uname -a
for name in com_jci com_jci_cpp_nvram; do
    /busybox insmod "/lib/modules/3.0.35/kernel/jci/$name.ko"
    echo "CMUEMU_GPU_JCI_MODULE $name rc=$?"
done
echo 'CMUEMU_GPU_SHELL_READY'
echo 'CMUEMU_GPU: deferred init and galcore load are manual debugger-controlled commands'
exec /busybox sh
''',
    'emu-gpu-deferred': '''#!/busybox sh
export LD_LIBRARY_PATH=/lib:/
if [ -e /proc/deferred_init ]; then
    echo 'CMUEMU_GPU_DEFERRED_BEGIN'
    echo 1 > /proc/deferred_init
    echo "CMUEMU_GPU_DEFERRED_DONE rc=$?"
else
    echo 'CMUEMU_GPU_DEFERRED_ABSENT'
fi
''',
    'emu-gpu-load': '''#!/busybox sh
export LD_LIBRARY_PATH=/lib:/
echo 'CMUEMU_GPU_INSMOD_BEGIN'
/busybox insmod /emu-galcore.ko
rc=$?
echo "CMUEMU_GPU_INSMOD_DONE rc=$rc"
/busybox cat /proc/modules
exit "$rc"
''',
}


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def parse_newc(blob):
    """Validate an entire single newc archive; retain original entry boundaries."""
    if len(blob) > MAX_ARCHIVE:
        raise ValueError('CPIO archive exceeds diagnostic size bound')
    rows = []
    seen = set()
    offset = 0
    while True:
        if offset + 110 > len(blob) or blob[offset:offset+6] not in (b'070701', b'070702'):
            raise ValueError('Expected a complete newc CPIO header')
        try:
            fields = [int(blob[offset+6+i*8:offset+14+i*8], 16) for i in range(13)]
        except ValueError as error:
            raise ValueError('Invalid hexadecimal CPIO field') from error
        size, name_size = fields[6], fields[11]
        if not 1 <= name_size <= MAX_NAME:
            raise ValueError('Invalid CPIO filename size')
        name_end = offset + 110 + name_size
        start = (name_end + 3) & ~3
        end = (start + size + 3) & ~3
        if name_end > len(blob) or end > len(blob):
            raise ValueError('Truncated CPIO entry')
        raw_name = blob[offset+110:name_end]
        if raw_name[-1:] != b'\0' or b'\0' in raw_name[:-1]:
            raise ValueError('Invalid CPIO filename termination')
        name = raw_name[:-1].decode('utf-8')
        if not name or name.startswith('/') or '..' in name.split('/'):
            raise ValueError('Unsafe CPIO path')
        if blob[offset:offset+6] == b'070702' and sum(blob[start:start+size]) & 0xffffffff != fields[12]:
            raise ValueError('Invalid CPIO CRC')
        if name == 'TRAILER!!!':
            if size or any(blob[end:]):
                raise ValueError('Unexpected content after the CPIO trailer')
            return rows, offset
        canonical = str(PurePosixPath(name))
        if canonical in seen:
            raise ValueError(f'Duplicate CPIO filename: {name}')
        seen.add(canonical)
        rows.append({'name': name, 'inode': fields[0], 'mode': fields[1],
                     'start': offset, 'end': end, 'bytes': size,
                     'entry_sha256': sha(blob[offset:end])})
        offset = end


def load_archive(path):
    if path.stat().st_size > MAX_ARCHIVE:
        raise ValueError('Input initramfs exceeds diagnostic size bound')
    raw = path.read_bytes()
    if raw[:2] == b'\x1f\x8b':
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as handle:
            blob = handle.read(MAX_ARCHIVE + 1)
    else:
        blob = raw
    rows, trailer = parse_newc(blob)
    return raw, blob, rows, trailer


def new_entry(name, payload, inode, mode):
    encoded = name.encode('utf-8') + b'\0'
    fields = [inode, stat.S_IFREG | mode, 0, 0, 1, 0, len(payload),
              0, 0, 0, 0, len(encoded), 0]
    blob = b'070701' + ''.join(f'{value:08x}' for value in fields).encode() + encoded
    blob += b'\0' * (-len(blob) % 4)
    blob += payload
    return blob + b'\0' * (-len(blob) % 4)


def prepare(firmware_root, initramfs, out):
    # All source reads, format checks, collision checks and serialization happen
    # before the first write. This helper never invokes vendor installers.
    if out.exists() or out.is_symlink():
        raise ValueError('Output directory exists; select a fresh location')
    firmware_root = firmware_root.resolve(strict=True)
    initramfs = initramfs.resolve(strict=True)
    raw, original, before, trailer = load_archive(initramfs)
    names = {row['name'] for row in before}
    for required in ('lib/ld-linux.so.3', 'lib/libc.so.6',
                     'lib/modules/3.0.35/kernel/jci/com_jci.ko',
                     'lib/modules/3.0.35/kernel/jci/com_jci_cpp_nvram.ko'):
        if required not in names and './' + required not in names:
            raise ValueError(f'Original initramfs lacks required entry: {required}')
    sources = [('bin/busybox', 'busybox', 0o755),
               ('lib/libm.so.6', 'libm.so.6', 0o644),
               ('lib/modules/3.0.35/kernel/drivers/mxc/gpu-viv/galcore.ko', 'emu-galcore.ko', 0o644)]
    additions = []
    input_records = []
    for relative, name, mode in sources:
        source = firmware_root / relative
        if not source.is_file() or source.stat().st_size > MAX_ARCHIVE:
            raise ValueError(f'Missing or oversized input: {source}')
        payload = source.read_bytes()
        if len(payload) < 20 or payload[:6] != b'\x7fELF\x01\x01' or payload[18:20] != b'\x28\x00':
            raise ValueError(f'Expected ELF32 little-endian ARM input: {source}')
        additions.append((name, payload, mode))
        input_records.append({'source': str(source), 'guest_name': name,
                              'bytes': len(payload), 'sha256': sha(payload)})
    additions.extend((name, script.encode('utf-8'), 0o755) for name, script in SCRIPTS.items())
    normalized = {str(PurePosixPath(name)) for name in names}
    if any(name in normalized for name, _, _ in additions):
        raise ValueError('A diagnostic filename already exists in the original initramfs')
    inode = max((row['inode'] for row in before), default=0)
    if inode + len(additions) > 0xffffffff:
        raise ValueError('No free CPIO inode values for appended entries')
    extra = b''.join(new_entry(name, data, inode + index, mode)
                     for index, (name, data, mode) in enumerate(additions, 1))
    augmented = original[:trailer] + extra + original[trailer:]
    after, _ = parse_newc(augmented)
    if before != after[:len(before)]:
        raise ValueError('Original CPIO entries changed')
    compressed = gzip.compress(augmented, mtime=0)
    destination = out.resolve() / 'initramfs.gz'
    manifest = {
        'scope': 'Private original-kernel diagnostics; no full CMU boot or Vivante rendering claim',
        'firmware_root': str(firmware_root),
        'original_initramfs': str(initramfs), 'original_initramfs_sha256': sha(raw),
        'initrd': str(destination), 'initrd_sha256': sha(compressed),
        'original_entry_count': len(before), 'original_entries_byte_preserved': True,
        'guest_args': 'rdinit=/emu-gpu-init LD_LIBRARY_PATH=/lib:/',
        'ready_marker': 'CMUEMU_GPU_SHELL_READY',
        'deferred_command': '/busybox sh /emu-gpu-deferred',
        'galcore_command': '/busybox sh /emu-gpu-load',
        'auto_load_galcore': False, 'inputs': input_records,
        'appended_entries': [{'name': name, 'bytes': len(data), 'mode': oct(mode), 'sha256': sha(data)}
                             for name, data, mode in additions],
        'scripts': SCRIPTS,
        'original_cpio_entries': before,
    }
    out.mkdir(parents=True, exist_ok=False)
    destination.write_bytes(compressed)
    for name, script in SCRIPTS.items():
        (out / name).write_bytes(script.encode('utf-8'))
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware-root', type=Path, required=True)
    parser.add_argument('--initramfs', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = prepare(args.firmware_root, args.initramfs, args.out)
    except (OSError, ValueError, EOFError) as error:
        parser.error(str(error))
    print(json.dumps({key: result[key] for key in ('initrd', 'initrd_sha256',
                                                 'original_entry_count', 'guest_args', 'ready_marker')}, indent=2))


if __name__ == '__main__':
    main()
