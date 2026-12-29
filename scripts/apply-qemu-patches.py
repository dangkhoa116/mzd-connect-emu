"""Apply the complete pinned patch series, preserving unknown source edits."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, required=True)
args = parser.parse_args()
source = args.source.resolve()
repo = Path(__file__).resolve().parents[1]
# Shared interpreters/decoders are compiled by QEMU and the host tests.
# Refuse to overwrite an unknown copy, just as for the tracked patch targets.
shared_headers = {}
legacy_shared_hashes = {
    'ipu-scanout.h': {'4d427415e17b479cda09dfe5c05837935694eb288dcdc08a4a6846fc97858d65'},
    'gpu-3d.h': {'b87fc99465d9ba012a96ba8684019e91f836dff0df9dfa6b382ee19180015853',
                 '4b75b565b29438d0de3094eef9811368f55126975b37a1a98fa051ac4e5cbb4e',
                 '44e4c84c33a34230b3e22d0a544b309eb6b3d19ca9753bef0e2920236dc283ea',
                 '51cde08f0bb166f0c5f1df6cc82fb2451dd4ce323d16a41d771b15e3013c4525',
                 'd4c6f37b5c9bc11060fd3ddead3b8e0039579afdd47739e755b7dc2d6aa2bdbc',
                 '766bb2b67c2902dafe0a9d41b29afd0db4614bcf87acba37fbf48bda4186299a',
                 '5a3ff27939a546828c17bae024c835d0e228bc09d7059ea84c0cf9e248e4114f'},
    'gpu-2d-raster.h': {'7d39ba6045448550a803fda7350ac4e8c3368a166f5f292389e4a4e54aa8b16b',
                        '5ebfa7caa152ccdfb4c42af2e7c30c036327148a5331218cb03b1f338d7c115d',
                        '4e3674e11e798f7e632c4de89dcecefd9c8ecfa4dc8b1826b9d89ddc031f3e2e'},
    'gpu-filter.h': {'100af054e9ffcff4d10b06039308a29bc6e9b46b53e5036c7d856424b8b3558b',
                     'dc896e2d3d1fdba989550eda242bd9ada13548cc408bea0601df4fb8cd537841',
                     'f54c15b9a8e1b9d0068d155a245cda277fb2e3c7992323970b744ee3ad1f09d1',
                     'fbfce8f23edb98a2bbc4bff39bf7354b978711f276a76638aee1ad67aa860868'},
    # Verified graphics-control version, upgraded for original PE10/masked
    # state semantics. Unknown header edits still fail before any writes.
    'gpu-2d.h': {'3bdd2652200742d83f6a72625b7ecfcaa25267d904ff30ba0e884f1d55f9ceb4',
                 'c3e061f2e599cb29cfd09588408ecc2309d5a1be41440cbc24eec668c0317682',
                 '00add90004da02da021109b511d3ae4a685e247edb110e27dcc640f2cd1ed740'},
}
for name in ('gpu-fe.h', 'gpu-vg.h', 'gpu-mmu.h', 'gpu-2d.h', 'gpu-filter.h', 'gpu-3d.h',
             'gpu-2d-raster.h', 'ipu-scanout.h', 'ipu-overlay.h', 'h264-tables.h', 'h264-decoder.h', 'vpu-bit.h', 'tuner.h', 'camera.h'):
    header = source / ('include/hw/misc/cmu-' + name)
    expected_header = (repo / 'src' / name).read_bytes().replace(b'\r\n', b'\n')
    if header.exists() and header.read_bytes() != expected_header:
        if hashlib.sha256(header.read_bytes()).hexdigest() not in legacy_shared_hashes.get(name, set()):
            parser.error(f'{name} has unknown edits; preserve them and select a fresh source tree')
    shared_headers[header] = expected_header
expected_commit = '98f88efe8f07067667b8d9b1a5ce9551d34036c1'
commit = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
if commit != expected_commit:
    parser.error('Source must be the pinned QEMU v10.0.13 commit')
files = ['hw/misc/imx6_ccm.c', 'hw/arm/fsl-imx6.c', 'include/hw/arm/fsl-imx6.h',
         'hw/timer/imx_gpt.c', 'include/hw/timer/imx_gpt.h',
         'target/arm/kvm-consts.h', 'target/arm/tcg/psci.c', 'hw/rtc/pl031.c',
         'target/arm/helper.c', 'target/arm/cpu.h',
         'hw/char/imx_serial.c', 'hw/gpio/imx_gpio.c', 'include/hw/gpio/imx_gpio.h',
         'hw/usb/dev-storage-classic.c', 'include/hw/usb/msd.h', 'hw/sd/sd.c', 'hw/usb/dev-network.c',
         'accel/tcg/cpu-exec.c', 'accel/tcg/tb-context.h', 'accel/tcg/tb-jmp-cache.h', 'accel/tcg/tb-maint.c',
         'accel/tcg/cputlb.c', 'accel/tcg/translate-all.c', 'util/qemu-timer.c']
original = {name: subprocess.check_output(['git', '-C', str(source), 'show', 'HEAD:' + name]) for name in files}
with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    subprocess.run(['git', 'init', '-q', str(work)], check=True)
    for name, data in original.items():
        path = work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    prefixes = [original]
    for patch in sorted((repo / 'patches').glob('[0-9][0-9][0-9][0-9]-*.patch')):
        # A Windows checkout may contain CRLF. Upstream source and generated
        # headers use LF; line-ending conversion is not an unknown source edit.
        patch_data = patch.read_bytes().replace(b'\r\n', b'\n')
        subprocess.run(['git', 'apply', '--check', '-'], input=patch_data, cwd=work, check=True)
        subprocess.run(['git', 'apply', '-'], input=patch_data, cwd=work, check=True)
        prefixes.append({name: (work / name).read_bytes() for name in files})
    expected = {name: (work / name).read_bytes() for name in files}
    actual = {name: (source / name).read_bytes() for name in files}
    if actual == expected:
        print('Complete QEMU patch series already applied')
    elif actual in prefixes:
        for name, data in expected.items():
            if actual[name] != data:
                (source / name).write_bytes(data)
        print('Applied complete QEMU patch series from a verified prefix')
    else:
        parser.error('Source does not match a known patch prefix; preserve local edits and use a fresh pinned checkout')
    for header, expected_header in shared_headers.items():
        if not header.exists() or header.read_bytes() != expected_header:
            header.write_bytes(expected_header)
