"""Build a local SD-rootfs adaptation; this does not reproduce NAND/FlashFX boot."""
import argparse
import json
import os
import subprocess
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--firmware-root', type=Path, required=True)
parser.add_argument('--initramfs', type=Path, required=True)
parser.add_argument('--out', type=Path, default=Path('local/sd'))
parser.add_argument('--init-trace-so', type=Path, help='Optional ARM diagnostic preload for native-init tracing')
parser.add_argument('--reuse-image', type=Path, help='Reuse an existing local image without modifying it')
parser.add_argument('--mke2fs', default='mke2fs')
parser.add_argument('--image-mib', type=int, default=1024)
args = parser.parse_args()
fw = args.firmware_root.resolve()
if args.out.exists():
    parser.error('Output directory exists; select a fresh location')
if args.image_mib < 512 or args.image_mib & (args.image_mib - 1):
    parser.error('Image MiB must be a power of two, at least 512')
inputs = [(fw / 'bin/busybox', 'busybox'), (fw / 'lib/libm.so.6', 'libm.so.6'),
          (repo / 'examples/sd-init.sh', 'emu-sd-init')]
for module, name in [('drivers/mmc/core/mmc_core', 'mmc_core'),
                     ('drivers/mmc/host/sdhci', 'sdhci'),
                     ('drivers/mmc/host/sdhci-platform', 'sdhci-platform'),
                     ('drivers/mmc/card/mmc_block', 'mmc_block'), ('fs/ext2/ext2', 'ext2')]:
    inputs.append((fw / 'lib/modules/3.0.35/kernel' / (module + '.ko'), 'emu-' + name + '.ko'))
if args.init_trace_so:
    inputs.append((args.init_trace_so.resolve(), 'emu-inittrace.so'))
for path, name in inputs:
    if not path.is_file():
        parser.error(f'Missing input: {path}')
args.out.mkdir(parents=True)
previous = args.initramfs.resolve()
for index, (path, name) in enumerate(inputs):
    destination = args.out / f'initramfs-{index}.gz'
    subprocess.run(['python3', str(repo / 'scripts/add-initramfs-file.py'), str(previous),
                    str(path), '--name', name, '--out', str(destination)], check=True)
    previous = destination.resolve()
if args.reuse_image:
    image = args.reuse_image.resolve()
    if not image.is_file():
        parser.error('Missing image selected for reuse')
else:
    image = args.out / 'rootfs.ext2'
    with image.open('wb') as handle:
        handle.truncate(args.image_mib * 1024 * 1024)
    env = dict(os.environ)
    if (fw / 'etc/mke2fs.conf').is_file():
        env['MKE2FS_CONFIG'] = str(fw / 'etc/mke2fs.conf')
    subprocess.run([args.mke2fs, '-F', '-t', 'ext2', '-b', '4096', '-I', '128',
                    '-O', 'filetype,sparse_super,large_file', '-d', str(fw), str(image)],
                   check=True, env=env)
report = {'storage': 'adapted SD/ext2, not NAND/FlashFX', 'image': str(image.resolve()),
          'initramfs': str(previous), 'sd_bus': '/cmu-usdhc3/sd-bus',
          'guest_kernel_args': 'rdinit=/emu-sd-init LD_LIBRARY_PATH=/lib:/',
          'native_init_option': 'Add emu_native=1 for an experimental original init_cmu handoff; not a completed native boot.'}
(args.out / 'storage.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
