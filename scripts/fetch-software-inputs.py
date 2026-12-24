"""Download pinned public software dependencies into a fresh local directory."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import urllib.request

repo = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--out', type=Path, required=True)
p.add_argument('--dpkg-deb', default='dpkg-deb')
p.add_argument('--cache', type=Path, help='Optional directory of already downloaded package files; hashes are still required')
p.add_argument('--with-kernel-source', action='store_true', help='Also fetch the source for the 2 GiB userspace kernel')
args = p.parse_args()
if args.out.exists():
    p.error('Output exists; choose a fresh directory')
args.out.mkdir(parents=True)
cfg = json.loads((repo / 'config/software-inputs.json').read_text())
packages = args.out / 'packages'
packages.mkdir()
selected = cfg['packages'] + (cfg.get('kernel_source', []) if args.with_kernel_source else [])
for item in selected:
    name = item['url'].rsplit('/', 1)[-1]
    dest = packages / name
    partial = packages / (name + '.partial')
    cached = args.cache / name if args.cache else None
    if cached and cached.is_file():
        shutil.copyfile(cached, partial)
    else:
        with urllib.request.urlopen(item['url'], timeout=90) as inp, partial.open('wb') as out:
            while chunk := inp.read(1024 * 1024):
                out.write(chunk)
    with partial.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != item['sha256'] or partial.stat().st_size != item['size']:
        raise SystemExit('Package integrity check failed: ' + name)
    partial.rename(dest)
    subprocess.run([args.dpkg_deb, '-x', str(dest), str(args.out / 'root')], check=True)
    print('Verified and extracted ' + name, flush=True)
(args.out / 'inputs.json').write_text(json.dumps(cfg, indent=2) + '\n')
