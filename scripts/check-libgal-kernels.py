"""Fingerprint and compare original-libGAL coefficients under qemu-user; no GPU pixel claim."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess

EXPECTED_GAL = 'bd293e649a4fd093f8c5244e7c31cd0fa3e694203a2b2128c3021900ddf585a3'
ENTRY = 0x5aec8
FINGERPRINT = bytes.fromhex('40c39fe5f04f2de90380a0e10c8b2ded0070a0e30cc08fe034d04de20c30a0e1')

def digest(path):
    data = path.read_bytes()
    return {'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}

def mapped_bytes(data, address, count):
    if data[:6] != b'\x7fELF\x01\x01' or struct.unpack_from('<H', data, 18)[0] != 40:
        raise ValueError('Expected little-endian ARM ELF32')
    offset = struct.unpack_from('<I', data, 28)[0]
    entry_size, entries = struct.unpack_from('<HH', data, 42)
    for i in range(entries):
        ptype, poff, va, _, size = struct.unpack_from('<IIIII', data, offset+i*entry_size)
        if ptype == 1 and va <= address and address+count <= va+size:
            return data[poff+address-va:poff+address-va+count]
    raise ValueError('Function fingerprint outside file-backed LOAD segments')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware-root', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=Path(__file__).resolve().parents[1] / 'src/libgal-kernel-oracle.c')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cc', default='arm-linux-gnueabi-gcc')
    parser.add_argument('--qemu', default='qemu-arm')
    args = parser.parse_args()
    root, source = args.firmware_root.resolve(strict=True), args.source.resolve(strict=True)
    if args.out.exists():
        parser.error('Select a fresh output directory')
    gal = root/'usr/lib/libGAL-wl.so'
    if digest(gal)['sha256'] != EXPECTED_GAL:
        parser.error('Original whole-library SHA256 mismatch; no internal call allowed')
    if mapped_bytes(gal.read_bytes(), ENTRY, len(FINGERPRINT)) != FINGERPRINT:
        parser.error('Original function fingerprint mismatch; no internal call allowed')
    # Resolve and bind every DT_NEEDED original ELF. No replacement GAL/runtime.
    inputs, pending = {}, [gal, root/'lib/ld-linux.so.3', source,
                          root/'lib/libc.so.6', root/'lib/libdl.so.2', root/'lib/libm.so.6']
    while pending:
        path = pending.pop().resolve(strict=True)
        if path != source and not path.is_relative_to(root):
            parser.error('Original dependency escapes firmware root: ' + str(path))
        if str(path) in inputs:
            continue
        inputs[str(path)] = digest(path)
        if path == source:
            continue
        dynamic = subprocess.check_output(['arm-linux-gnueabi-readelf', '-d', str(path)], text=True)
        for name in re.findall(r'\(NEEDED\).*\[([^\]]+)\]', dynamic):
            if '/' in name or name in ('.', '..'):
                parser.error('Unsafe original dependency name: ' + name)
            candidates = [root/'lib'/name, root/'usr/lib'/name]
            target = next((p for p in candidates if p.is_file()), None)
            if target is None:
                parser.error('Missing original dependency: '+name)
            pending.append(target)
    crt = [subprocess.check_output([args.cc, '-print-file-name='+x], text=True).strip()
           for x in ['crt1.o', 'crti.o', 'crtn.o']]
    for path in [Path(__file__).resolve(), *(Path(x) for x in crt),
                 Path(subprocess.check_output([args.cc, '-print-libgcc-file-name'], text=True).strip())]:
        inputs[str(path)] = digest(path)
    out = args.out.resolve()
    out.mkdir(parents=True)
    command = [args.cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O0', '-marm',
               '-march=armv7-a', '-mfpu=vfpv3-d16', '-mfloat-abi=softfp', '-ffp-contract=off',
               '-fno-stack-protector', '-fno-builtin', '-nostdlib', '-no-pie', '-fno-pie',
               '-Wl,--hash-style=both', '-Wl,--dynamic-linker=/lib/ld-linux.so.3',
               '-Wl,-rpath-link,'+str(root/'lib'), crt[0], crt[1], str(source),
               str(root/'lib/libdl.so.2'), str(root/'lib/libm.so.6'), str(root/'lib/libc.so.6'),
               '-lgcc', crt[2], '-o', str(out/'oracle-arm')]
    subprocess.run(command, check=True)
    reports, rows = {}, {}
    for mode in ('original', 'reconstruct', 'compare'):
        runcommand = [args.qemu, '-cpu', 'cortex-a9', '-L', str(root), '-E',
                      'LD_LIBRARY_PATH=/usr/lib:/lib', str(out/'oracle-arm'), '--'+mode]
        run = subprocess.run(runcommand, capture_output=True, timeout=20)
        (out/(mode+'.jsonl')).write_bytes(run.stdout)
        (out/(mode+'.stderr')).write_bytes(run.stderr)
        rows[mode] = [json.loads(x) for x in run.stdout.splitlines()]
        reports[mode] = {'command': runcommand, 'exit': run.returncode,
                         'cases': len(rows[mode]), 'stderr': run.stderr.decode()}
    keys = lambda r: (r['kernel'], r['src'], r['dst'])
    reference = {keys(r): r['rows'] for r in rows['original']}
    expected_keys = {(k, src, dst) for k in (1, 3, 5, 7, 9) for src, dst in
                     ((64,128),(16,32),(128,64),(32,16),(5,3),(3,5),(17,7),
                      (7,17),(9,9),(1,9),(9,1),(8,12),(4,6),(12,8),(6,4),(8,8),(4,4))}
    separate_match = len(rows['original']) == len(expected_keys) and set(reference) == expected_keys and all(
        len(rows[mode]) == len(expected_keys) and {keys(r) for r in rows[mode]} == expected_keys and
        all(reference.get(keys(r)) == r['rows'] for r in rows[mode])
        for mode in ('reconstruct', 'compare'))
    passed = separate_match and all(r['exit'] == 0 for r in reports.values()) and all(
        r['different'] == 0 and r['padding'] == 0xa5a5 and r['status'] == 0 and
        len(r['rows']) == 17 and all(len(row) == 9 and sum(row) == 16384 for row in r['rows'])
        for mode in rows for r in rows[mode])
    outputs = {p.name: digest(p) for p in out.iterdir() if p.is_file()}
    manifest = {'scope': 'Coefficient oracle only: original instructions versus independent binary32 reconstruction; no GPU pixel, traversal or timing oracle',
                'pass': passed, 'compiler': subprocess.check_output([args.cc, '--version'], text=True).splitlines()[0],
                'qemu': subprocess.check_output([args.qemu, '--version'], text=True).splitlines()[0],
                'build': command, 'function_vaddr': hex(ENTRY), 'function_fingerprint': FINGERPRINT.hex(),
                'independent_process_rows_match': separate_match,
                'coefficient_comparisons': len(expected_keys) * 153,
                'modes': reports, 'inputs': inputs, 'outputs': outputs}
    (out/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    print(json.dumps({k:v for k,v in manifest.items() if k not in ('inputs','outputs','build')}, indent=2))
    return 0 if passed else 1

if __name__ == '__main__':
    raise SystemExit(main())
