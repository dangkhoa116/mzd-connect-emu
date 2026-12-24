#!/usr/bin/env python3
"""Build the GLES2 workload and append it, with the original EGL/GLES closure, to a diagnostic CPIO.

Linux host only. Libraries come only from the caller's firmware root and stay
in the private output directory; the repository gets no firmware bytes.
"""
import argparse
import gzip
import importlib.util
import json
from pathlib import Path, PurePosixPath
import struct
import subprocess

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('libgal_prepare', HERE / 'prepare-libgal-probe.py')
gal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gal)

# Loaded with dlopen by the probe or by the original libraries themselves.
RUNTIME = ['libEGL.so.1', 'libGLESv2.so.2', 'libGLSLC.so', 'libGAL.so',
           'libOpenVG.so', 'libGLESv1_CM.so.1']
INIT = '''#!/busybox sh
export PATH=/bin:/sbin:/usr/bin:/usr/sbin LD_LIBRARY_PATH=/lib:/
/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
/busybox mount -t proc proc /proc
/busybox mount -t sysfs sysfs /sys
for name in com_jci com_jci_cpp_nvram; do
    /busybox insmod "/lib/modules/3.0.35/kernel/jci/$name.ko"
done
[ -e /proc/deferred_init ] && echo 1 > /proc/deferred_init
/busybox insmod /emu-galcore.ko
echo "CMUEMU_GLES_INSMOD rc=$?"
stage=info
for word in $(/busybox cat /proc/cmdline); do
    case "$word" in cmuemu.stage=*) stage=${word#cmuemu.stage=} ;; esac
done
# The original libraries dlopen each other by these firmware link names.
/busybox ln -s libEGL.so.1 /libEGL.so
/busybox ln -s libGLESv2.so.2 /libGLESv2.so
/busybox ln -s libGLESv1_CM.so.1 /libGLESv1_CM.so
export LD_LIBRARY_PATH=/:/lib
/emu-gles-probe "$stage"
echo "CMUEMU_GLES_DONE rc=$?"
while :; do /busybox sleep 60; done
'''


def soname(blob):
    """DT_SONAME of an already validated ELF, or None."""
    gal.dependencies(blob)
    phoff = struct.unpack_from('<I', blob, 28)[0]
    count = struct.unpack_from('<H', blob, 44)[0]
    rows = [struct.unpack_from('<8I', blob, phoff + i * 32) for i in range(count)]
    dynamic = [r for r in rows if r[0] == 2]
    if not dynamic:
        return None
    tags = {}
    for offset in range(dynamic[0][1], dynamic[0][1] + dynamic[0][4], 8):
        tag, value = struct.unpack_from('<II', blob, offset)
        if not tag:
            break
        tags.setdefault(tag, value)
    if 14 not in tags or 5 not in tags:
        return None
    base = next(r[1] + tags[5] - r[2] for r in rows if r[0] == 1 and r[2] <= tags[5] < r[2] + r[4])
    start = base + tags[14]
    return blob[start:blob.index(b'\0', start)].decode('ascii')


def find(root, name):
    """By file name, then by SONAME (extractions on Windows lose the symlinks)."""
    folders = [root / 'lib', root / 'usr/lib']
    for folder in folders:
        if (folder / name).is_file():
            return (folder / name).resolve(strict=True)
    stem = name.split('.so')[0]
    for folder in folders:
        for path in sorted(folder.glob(stem + '*')) + sorted(folder.glob('ld-*')):
            if path.is_file() and path.read_bytes()[:4] == b'\x7fELF' and soname(path.read_bytes()) == name:
                return path.resolve(strict=True)
    raise ValueError('Missing original firmware library: ' + name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware-root', type=Path, required=True)
    parser.add_argument('--initrd', type=Path, required=True, help='Prepared galcore diagnostic initramfs')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cc', default='arm-linux-gnueabi-gcc')
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    root = args.firmware_root.resolve(strict=True)
    args.out.mkdir(parents=True)
    probe = args.out / 'gles-probe'
    crt = [subprocess.check_output([args.cc, '-print-file-name=' + n], text=True).strip()
           for n in ('crt1.o', 'crti.o', 'crtn.o')]
    subprocess.run([args.cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1', '-marm', '-march=armv7-a',
                    '-mfloat-abi=softfp', '-mfpu=vfpv3-d16', '-fno-stack-protector', '-fno-builtin', '-nostdlib',
                    '-no-pie', '-fno-pie', '-Wl,--hash-style=both', '-Wl,--dynamic-linker=/ld-linux.so.3',
                    '-Wl,-rpath-link,' + str(root / 'lib'), crt[0], crt[1],
                    str(HERE.parent / 'src/gles-probe.c'), str(find(root, 'libdl.so.2')), str(find(root, 'libc.so.6')),
                    '-lgcc', crt[2], '-o', str(probe)], check=True)
    raw, original, entries, trailer = gal.prep.load_archive(args.initrd)
    present = {str(PurePosixPath(r['name'])): r for r in entries}
    if 'emu-galcore.ko' not in present:
        parser.error('Use the prepared galcore diagnostic initramfs')
    payloads = {'emu-gles-probe': probe.read_bytes(), 'emu-gles-init': INIT.encode()}
    needed, inputs = RUNTIME + ['ld-linux.so.3'] + gal.dependencies(payloads['emu-gles-probe']), {}
    while needed:
        name = needed.pop(0)
        if name in payloads:
            continue
        source = find(root, name)
        payloads[name] = source.read_bytes()
        inputs[name] = {'source': source.name, 'sha256': gal.prep.sha(payloads[name])}
        needed += gal.dependencies(payloads[name])
    additions = []
    for name, blob in payloads.items():
        if name not in present:
            additions.append((name, blob))
        elif gal.entry_payload(original, present[name]) != blob:
            parser.error('Different existing CPIO entry: ' + name)
    inode = max(r['inode'] for r in entries)
    extra = b''.join(gal.prep.new_entry(name, blob, inode + i, 0o755 if name.startswith(('emu-', 'ld-')) else 0o644)
                     for i, (name, blob) in enumerate(additions, 1))
    image = gzip.compress(original[:trailer] + extra + original[trailer:], 5, mtime=0)
    (args.out / 'initramfs.gz').write_bytes(image)
    (args.out / 'manifest.json').write_text(json.dumps(
        {'scope': 'Original EGL/GLES libraries with a custom workload; no replacement driver',
         'base_initrd_sha256': gal.prep.sha(raw), 'initrd_sha256': gal.prep.sha(image),
         'libraries': inputs, 'appended': [n for n, _ in additions]}, indent=2) + '\n')
    print(args.out / 'initramfs.gz', len(image))


if __name__ == '__main__':
    main()
