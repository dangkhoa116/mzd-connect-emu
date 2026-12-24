"""Build a pinned GNU M16C simulator plus explicit diagnostic board hooks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

repo = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source-archive', type=Path, required=True,
                    help='https://ftp.gnu.org/gnu/gdb/gdb-13.2.tar.xz')
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--jobs', type=int, default=3)
args = parser.parse_args()
digest = 'fd5bebb7be1833abdb6e023c2f498a354498281df9d05523d8915babeb893f0a'
with args.source_archive.open('rb') as stream:
    if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
        parser.error('GDB source hash does not match the pinned release')
if args.out.exists() or not 1 <= args.jobs <= 16:
    parser.error('Choose a fresh directory and 1..16 build jobs')
args.out.mkdir(parents=True)
out = args.out.resolve()
with tarfile.open(args.source_archive) as archive:
    archive.extractall(out, filter='data')
source = out / 'gdb-13.2'
build = out / 'build'
build.mkdir()
patch = repo / 'patches/gdb-13.2-m16c-board-probe.patch'
# A Windows checkout may contain CRLF; the GDB source uses LF.
patch_data = patch.read_bytes().replace(b'\r\n', b'\n')
subprocess.run(['git', 'apply', '--check', '-'], input=patch_data, cwd=source, check=True)
subprocess.run(['git', 'apply', '-'], input=patch_data, cwd=source, check=True)
shutil.copyfile(repo / 'src/mcu-probe.c', source / 'sim/m32c/cmu-probe.c')
for name in ('mcu-can.h', 'mcu-can-live.h'):
    shutil.copyfile(repo / 'src' / name, source / 'sim/m32c' / name)
commands = [[source / 'configure', '--target=m32c-elf', '--disable-gdb',
             '--disable-gdbserver', '--disable-binutils', '--disable-gas',
             '--disable-ld', '--disable-gprof', '--disable-nls', '--disable-werror',
             '--without-guile', '--without-python', '--without-zstd'],
            ['make', '-j' + str(args.jobs), 'MAKEINFO=true', 'all-sim']]
with (out / 'build.log').open('w') as log:
    for command in commands:
        subprocess.run([str(v) for v in command], cwd=build,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
test_env = {k: v for k, v in os.environ.items() if not k.startswith('CMU_MCU_')}
test_env['CMU_MCU_PROBE'] = '1'
for name in ('core', 'peripherals'):
    test = out / ('mcu-' + name + '-test')
    subprocess.run([os.environ.get('CC', 'gcc'), '-O2', '-I' + str(source / 'sim/m32c'),
                    str(repo / ('tests/mcu-' + name + '.c')), str(build / 'sim/m32c/libsim.a'),
                    str(build / 'bfd/.libs/libbfd.a'), str(build / 'opcodes/.libs/libopcodes.a'),
                    str(build / 'libiberty/libiberty.a'), '-lz', '-ldl', '-o', str(test)], check=True)
    with (out / (name + '-test.log')).open('w') as log:
        subprocess.run([str(test)], env=test_env, stdout=log, stderr=subprocess.STDOUT, check=True)
can_test = out / 'mcu-can-test'
subprocess.run([os.environ.get('CC', 'gcc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                '-fsanitize=address,undefined', str(repo / 'tests/mcu-can.c'), '-o', str(can_test)], check=True)
with (out / 'can-test.log').open('w') as log:
    subprocess.run([str(can_test)], env=dict(test_env, ASAN_OPTIONS='detect_leaks=0'),
                   stdout=log, stderr=subprocess.STDOUT, check=True)
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
result = {'source_url': 'https://ftp.gnu.org/gnu/gdb/gdb-13.2.tar.xz',
          'source_sha256': digest, 'patch_sha256': hashlib.sha256(patch_data).hexdigest(),
          'board_sha256': sha(repo / 'src/mcu-probe.c'),
          'can_model_sha256': sha(repo / 'src/mcu-can.h'),
          'can_live_sha256': sha(repo / 'src/mcu-can-live.h'),
          'test_sha256': {name: sha(repo / ('tests/mcu-' + name + '.c'))
                          for name in ('core', 'peripherals', 'can')},
          'license': 'GPL-3.0-or-later',
          'simulator': str(build / 'sim/m32c/run'), 'core_test_passed': True,
          'peripheral_test_passed': True, 'can_test_passed': True}
(out / 'build.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
