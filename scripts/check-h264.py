#!/usr/bin/env python3
"""Decode H.264 with the original vpudec on the modelled VPU, under the original HMI.

Two guests: the CarPlay player's elements (vpudec, mfw_v4lsink) with a synthetic
stream in place of the phone; and a control without the VPU model, which must not
show the film. Use the output of prepare-compositor-lab.py. Linux host only.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import re

spec = importlib.util.spec_from_file_location('video', Path(__file__).with_name('check-video.py'))
video = importlib.util.module_from_spec(spec)
spec.loader.exec_module(video)
home, compositor = video.home, video.compositor
VPU = ['cmu-vpu-probe,value=on']


def shown(pixels):
    """Number of the film picture on the screen, from the moving square (3 pixels a picture)."""
    row = pixels[410 * 800 * 3:411 * 800 * 3]
    light = [x for x in range(800) if row[x * 3 + 1] > 120]
    return light[0] / 3 if len(light) == 60 and light[-1] - light[0] == 59 else None


def run(args, name):
    result = home.run(args, name, ' cmuemu.video cmuemu.h264', ['home', 'covered', 'carplay'],
                      compositor.OPTIONS + (VPU if name == 'h264' else []))
    pictures, text = result.pop('pictures'), result.pop('text')
    found = re.search(r'CMUEMU_H264_MD5 (\w{32})', text)
    device = (args.out / name / 'device').read_text(errors='replace')
    carplay = pictures.get('carplay')
    result.update(shown=shown(carplay) if carplay else None, film_end=text.count('CMUEMU_FILM_END 0'), md5=found and found.group(1),
                  refused=[line for line in device.splitlines() if 'CMU VPU refused' in line],
                  videoctrl='CMUEMU_VIDEOCTRL_STARTED' in text, timeouts=text.count('wait_for_comp_timeout'),
                  picture=video.compare(carplay) if carplay else None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=480)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    index = (Path(__file__).resolve().parents[1] / 'tests/fixtures/h264/index.txt').read_text()
    reference = next(line.split()[3] for line in index.splitlines() if line.startswith('motion '))
    compositor.prepare(args)
    names = ['h264', 'control']
    with ThreadPoolExecutor(len(names)) as pool:
        guests = dict(zip(names, pool.map(lambda n: run(args, n), names)))
    film, control = (guests[n] for n in names)
    box = home.FOCUS['home']
    covered = film['focus'].get('covered')
    # Three players end by themselves: the picture hash and the film twice.
    film['pass'] = bool(film['videoctrl'] and film['compositor'] and film['browser'] and not film['stopped'] and
                        film['film_end'] == 3 and film['md5'] == reference and not film['refused'] and
                        not film['timeouts'] and film['picture'] and film['picture']['pass'] and
                        film['shown'] and 100 < film['shown'] < 240 and  # taken about 6 s after the start
                        covered and box[0] <= covered[0] <= box[1] and box[2] <= covered[1] <= box[3])
    # The control must get as far as the last picture and fail there.
    control['pass'] = bool(control['videoctrl'] and control['picture'] and not control['picture']['pass'] and
                           control['md5'] != reference)
    report = {'scope': 'Original HMI, decoder element, VPU library and kernel on bounded models; not a car or CarPlay session',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(), 'reference_md5': reference,
              'lab': json.loads((args.lab / 'manifest.json').read_text()),
              'guests': guests, 'pass': all(result['pass'] for result in guests.values())}
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    for name, result in guests.items():
        print(name, 'PASS' if result['pass'] else 'FAIL', {k: v for k, v in result.items() if k != 'pass'})
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
