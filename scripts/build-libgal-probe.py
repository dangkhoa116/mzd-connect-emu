"""Build ARM probes against the supplied original libc/libdl, without a modern runtime."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--firmware-root', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--cc', default='arm-linux-gnueabi-gcc')
args = parser.parse_args()
if args.out.exists():
    parser.error('Select a fresh output directory')
repo = Path(__file__).resolve().parents[1]
root = args.firmware_root.resolve(strict=True)
libc, libdl = (root / 'lib' / n for n in ('libc.so.6', 'libdl.so.2'))
for path in (libc, libdl):
    if not path.is_file():
        parser.error('Missing original library: ' + str(path))
args.out.mkdir(parents=True)
common = [args.cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1', '-marm', '-march=armv7-a',
          '-mfloat-abi=softfp', '-fno-stack-protector', '-fno-builtin', '-nostdlib',
          '-Wl,--hash-style=both', '-Wl,-rpath-link,' + str(root / 'lib')]
crt = [subprocess.check_output([args.cc, '-print-file-name=' + name], text=True).strip()
       for name in ('crt1.o', 'crti.o', 'crtn.o')]
commands = [common + ['-no-pie', '-fno-pie', '-Wl,--dynamic-linker=/ld-linux.so.3',
                      crt[0], crt[1], str(repo / 'src/libgal-probe.c'), str(libdl), str(libc),
                      '-lgcc', crt[2], '-o', str(args.out / 'libgal-probe')],
            common + ['-fPIC', '-shared', str(repo / 'src/libgal-ioctl-trace.c'), str(libc),
                      '-lgcc', '-o', str(args.out / 'libgal-trace.so')]]
for command in commands:
    subprocess.run(command, check=True)
report = {'scope': 'Custom workload and observational tracer linked to original firmware libc/libdl; no replacement GAL',
          'commands': commands, 'compiler': subprocess.check_output([args.cc, '--version'], text=True).splitlines()[0],
          'inputs': {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in (libc, libdl, repo / 'src/libgal-probe.c', repo / 'src/libgal-ioctl-trace.c')},
          'outputs': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in args.out.iterdir() if p.is_file()}}
(args.out / 'build.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report['outputs'], indent=2))
