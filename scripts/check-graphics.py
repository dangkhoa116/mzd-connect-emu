"""Build and run the bounded graphics models with strict GCC and sanitizers."""
import argparse
import hashlib
import json
from pathlib import Path
import os
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--cc', default='gcc')
parser.add_argument('--out', type=Path, required=True)
args = parser.parse_args()
if args.out.exists():
    parser.error('Select a fresh output file')
repo = Path(__file__).resolve().parents[1]
results = {}
with tempfile.TemporaryDirectory(prefix='cmu-graphics-check-') as temporary:
    for name in ('gpu-fe', 'gpu-vg', 'gpu-mmu', 'gpu-2d', 'gpu-filter', 'gpu-filter-copy', 'gpu-filter-approx', 'gpu-3d',
                 'gpu-2d-raster', 'ipu-scanout', 'ipu-overlay', 'vpu-bit'):
        source = repo / 'tests' / (name + '.c')
        header = repo / 'src' / (('gpu-filter' if name.startswith('gpu-filter') else name) + '.h')
        target = Path(temporary) / name
        command = [args.cc, '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', '-pedantic',
                   '-fsanitize=address,undefined', str(source), '-o', str(target), '-lm']
        build = subprocess.run(command, capture_output=True, text=True)
        result = {'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
                  'header_sha256': hashlib.sha256(header.read_bytes()).hexdigest(),
                  'build_exit': build.returncode, 'build_output': build.stdout + build.stderr}
        if build.returncode == 0:
            run = subprocess.run([str(target)] + ([str(repo / 'tests/fixtures/h264')] if name == 'vpu-bit' else []), env={**os.environ, 'ASAN_OPTIONS': 'detect_leaks=0'},
                                 capture_output=True, text=True)
            result.update(run_exit=run.returncode, output=run.stdout + run.stderr)
        results[name] = result
report = {'pass': all(r.get('run_exit') == 0 for r in results.values()),
          'compiler': subprocess.check_output([args.cc, '--version'], text=True).splitlines()[0],
          'checks': results, 'scope': 'Host semantics and memory bounds; no firmware or GPU timing validation'}
args.out.parent.mkdir(parents=True, exist_ok=True)
args.out.write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
raise SystemExit(0 if report['pass'] else 1)
