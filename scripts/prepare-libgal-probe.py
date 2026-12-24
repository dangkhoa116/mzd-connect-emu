"""Append an ARM probe and original libGAL dependency closure to diagnostic CPIO.

Does not boot a VM, execute vendor scripts or change original archive entries.
Dependencies are copied only from the caller-supplied firmware root, not host
libraries. The build inputs remain private; manifests contain hashes only.
"""
import argparse
import gzip
import importlib.util
import json
import stat
from pathlib import Path, PurePosixPath
import struct

spec = importlib.util.spec_from_file_location('galcore_prepare', Path(__file__).with_name('prepare-galcore-trace.py'))
prep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prep)


def interpreter(blob):
    dependencies(blob)  # Validate the ELF header and segments first.
    offset = struct.unpack_from('<I', blob, 28)[0]
    count = struct.unpack_from('<H', blob, 44)[0]
    found = []
    for index in range(count):
        kind, start, _, _, size, _, _, _ = struct.unpack_from('<8I', blob, offset + index * 32)
        if kind == 3:
            raw = blob[start:start + size]
            if not raw.endswith(b'\0') or b'\0' in raw[:-1]:
                raise ValueError('Invalid PT_INTERP')
            found.append(raw[:-1].decode('ascii'))
    if len(found) != 1 or not found[0].startswith('/') or '..' in found[0].split('/'):
        raise ValueError('Expected one absolute safe PT_INTERP')
    return found[0]


def entry_payload(blob, row):
    namesize = int(blob[row['start'] + 94:row['start'] + 102], 16)
    begin = (row['start'] + 110 + namesize + 3) & ~3
    return blob[begin:begin + row['bytes']]


def resolve_archive_file(blob, entries, name):
    lookup = {str(PurePosixPath(row['name'])): row for row in entries}
    for _ in range(16):
        if name not in lookup:
            raise ValueError('Missing original interpreter entry: ' + name)
        row = lookup[name]
        payload = entry_payload(blob, row)
        if stat.S_ISREG(row['mode']):
            return name, payload
        if not stat.S_ISLNK(row['mode']):
            raise ValueError('Interpreter is not a regular file/symlink')
        target = payload.decode('utf-8')
        joined = target.lstrip('/') if target.startswith('/') else str(PurePosixPath(name).parent / target)
        parts = []
        for part in joined.split('/'):
            if part in ('', '.'):
                continue
            if part == '..':
                if not parts:
                    raise ValueError('Interpreter symlink escapes archive')
                parts.pop()
            else:
                parts.append(part)
        name = '/'.join(parts)
    raise ValueError('Interpreter symlink loop')


def dependencies(blob):
    """ELF32 little-endian ARM DT_NEEDED names; do not run the ELF/host ldd."""
    if len(blob) < 52 or blob[:7] != b'\x7fELF\x01\x01\x01' or struct.unpack_from('<H', blob, 18)[0] != 40:
        raise ValueError('Expected an ELF32 little-endian ARM input')
    phoff = struct.unpack_from('<I', blob, 28)[0]
    phentsize, phnum = struct.unpack_from('<HH', blob, 42)
    if phentsize != 32 or phnum > 128 or phoff + phnum * 32 > len(blob):
        raise ValueError('Invalid ELF program headers')
    segments, dynamic = [], None
    for index in range(phnum):
        kind, offset, address, _, size, _, _, _ = struct.unpack_from('<8I', blob, phoff + index * 32)
        if offset + size > len(blob):
            raise ValueError('ELF segment exceeds file')
        if kind == 1:
            segments.append((address, offset, size))
        elif kind == 2:
            if dynamic is not None or size % 8:
                raise ValueError('Invalid ELF dynamic segment')
            dynamic = (offset, size)
    if dynamic is None:
        return []
    entries = []
    for offset in range(dynamic[0], dynamic[0] + dynamic[1], 8):
        tag, value = struct.unpack_from('<II', blob, offset)
        if tag == 0:
            break
        entries.append((tag, value))
    else:
        raise ValueError('Missing DT_NULL')
    strings = [value for tag, value in entries if tag == 5]
    sizes = [value for tag, value in entries if tag == 10]
    if len(strings) != 1 or len(sizes) != 1:
        raise ValueError('Missing or duplicate ELF string table')
    mappings = [offset + strings[0] - address for address, offset, size in segments
                if address <= strings[0] and strings[0] + sizes[0] <= address + size]
    if len(mappings) != 1:
        raise ValueError('ELF string table is not file-backed')
    table = blob[mappings[0]:mappings[0] + sizes[0]]
    names = []
    for tag, value in entries:
        if tag != 1:
            continue
        if value >= len(table) or b'\0' not in table[value:]:
            raise ValueError('Invalid DT_NEEDED offset')
        name = table[value:table.index(b'\0', value)].decode('ascii')
        if not name or '/' in name or name in ('.', '..'):
            raise ValueError('Unsafe dependency name')
        names.append(name)
    return names


def prepare(root, initrd, probe, tracer, out):
    if out.exists() or out.is_symlink():
        raise ValueError('Output exists; select a fresh directory')
    root = root.resolve(strict=True)
    raw, original, entries, trailer = prep.load_archive(initrd)
    names = {str(PurePosixPath(row['name'])) for row in entries}
    if not {'emu-galcore.ko', 'emu-gpu-init', 'emu-gpu-deferred', 'emu-gpu-load'} <= names:
        raise ValueError('Use the prepared original-kernel galcore diagnostic initramfs')
    payloads = {'emu-libgal-probe': probe.read_bytes(), 'emu-libgal-trace.so': tracer.read_bytes()}
    manifest_inputs = {}
    needed = ['libGAL.so']
    loader_path = interpreter(payloads['emu-libgal-probe'])
    if len(PurePosixPath(loader_path).parts) == 2:
        # Custom probe uses a root-level interpreter copied from the firmware
        # library directory. This preserves the base initrd's different loader.
        needed.append(PurePosixPath(loader_path).name)
    for name, blob in payloads.items():
        needed.extend(dependencies(blob))
        manifest_inputs[name] = {'sha256': prep.sha(blob), 'bytes': len(blob)}
    while needed:
        name = needed.pop(0)
        if name in payloads:
            continue
        matches = [root / directory / name for directory in ('lib', 'usr/lib') if (root / directory / name).is_file()]
        if not matches:
            raise ValueError('Missing original firmware dependency: ' + name)
        source = matches[0].resolve(strict=True)
        if not source.is_relative_to(root):
            raise ValueError('Dependency escapes firmware root: ' + name)
        blob = source.read_bytes()
        needed.extend(dependencies(blob))
        payloads[name] = blob
        manifest_inputs[name] = {'source': str(source), 'sha256': prep.sha(blob), 'bytes': len(blob)}
    loader_name = loader_path.lstrip('/')
    if loader_name in payloads:
        loader_payload = payloads[loader_name]
    else:
        loader_source = (root / loader_name).resolve(strict=True)
        if not loader_source.is_relative_to(root):
            raise ValueError('Interpreter escapes firmware root')
        loader_name, loader_payload = resolve_archive_file(original, entries, loader_name)
        if loader_payload != loader_source.read_bytes():
            raise ValueError('Original initramfs interpreter differs from firmware root')
        manifest_inputs[loader_name] = {'source': str(loader_source), 'sha256': prep.sha(loader_payload), 'bytes': len(loader_payload)}
    script = '''#!/busybox sh
export LD_LIBRARY_PATH=/:/lib
echo CMUEMU_LIBGAL_RUN_BEGIN
LD_PRELOAD=/emu-libgal-trace.so /emu-libgal-probe "$@"
rc=$?
echo "CMUEMU_LIBGAL_RUN_DONE rc=$rc"
exit "$rc"
'''.encode()
    payloads['emu-libgal-run'] = script
    # An identical root-level dependency may already be present, e.g. libm.
    additions = []
    for name, blob in payloads.items():
        existing = [r for r in entries if str(PurePosixPath(r['name'])) == name]
        if existing:
            row = existing[0]
            if entry_payload(original, row) != blob:
                raise ValueError('Different existing CPIO entry: ' + name)
        else:
            additions.append((name, blob))
    inode = max(r['inode'] for r in entries)
    if inode + len(additions) > 0xffffffff:
        raise ValueError('CPIO inode overflow')
    extra = b''.join(prep.new_entry(name, blob, inode + i, 0o755 if name.startswith('emu-') or name == loader_name else 0o644)
                     for i, (name, blob) in enumerate(additions, 1))
    augmented = original[:trailer] + extra + original[trailer:]
    after, _ = prep.parse_newc(augmented)
    if after[:len(entries)] != entries:
        raise ValueError('Original CPIO entries changed')
    compressed = gzip.compress(augmented, mtime=0)
    report = {'scope': 'Original firmware libraries plus custom ARM workload/observational preload; no status overrides or native init',
              'original_initrd_sha256': prep.sha(raw), 'initrd_sha256': prep.sha(compressed),
              'original_entries_byte_preserved': True, 'inputs': manifest_inputs,
              'interpreter': {'path': loader_path, 'resolved_guest_name': loader_name, 'sha256': prep.sha(loader_payload)},
              'appended': [name for name, _ in additions], 'command': '/busybox sh /emu-libgal-run clear'}
    out.mkdir(parents=True)
    (out / 'initramfs.gz').write_bytes(compressed)
    (out / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('firmware-root', 'initrd', 'probe', 'tracer', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        report = prepare(args.firmware_root, args.initrd, args.probe, args.tracer, args.out)
    except (ValueError, OSError, UnicodeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
