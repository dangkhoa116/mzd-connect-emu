#!/usr/bin/env python3
"""Play a test film under the original HMI on the modelled overlay and check the colours.

Two guests: the original video sink, video controller and CarPlay screen; and a
control without the overlay and converter model, which must not show the film.
Use the output of prepare-compositor-lab.py. Linux host only.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location('home', Path(__file__).with_name('check-home.py'))
home = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home)
compositor = home.compositor

# The seven bars of videotestsrc, as Y, Cb, Cr.
BARS = [(235, 128, 128), (210, 16, 146), (170, 166, 16), (145, 54, 34), (106, 202, 222), (81, 90, 240), (41, 240, 110)]
BOX = (600, 20, 760, 100)       # examples/video-run.sh: red, half transparent


def expected(x, y):
    """Colour in the bars' part of the picture, or None near an edge."""
    if y >= 316 or min(abs(x - i * 800 / 7) for i in range(1, 7)) < 6:
        return None
    luma, cb, cr = BARS[x * 7 // 800]
    # The driver loads the full-range BT.601 matrix.
    film = [luma + 1.402 * (cr - 128), luma - .344 * (cb - 128) - .714 * (cr - 128), luma + 1.772 * (cb - 128)]
    if compositor.inside(BOX, x, y, 1):
        if not compositor.inside(BOX, x, y, -1):
            return None
        # Winston stores colours already multiplied by alpha (the control shows 128, 0, 0);
        # the display processor's formula multiplies them again.
        film = [.5 * new + .5 * old for new, old in zip((128, 0, 0), film)]
    return [min(255, max(0, value)) for value in film]


def compare(pixels, tolerance=4):
    result = {'checked': 0, 'wrong': 0, 'largest': 0, 'first': None}
    for y in range(480):
        for x in range(800):
            want = expected(x, y)
            if want is None:
                continue
            got = pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3]
            error = max(abs(a - b) for a, b in zip(got, want))
            result['checked'] += 1
            result['largest'] = round(max(result['largest'], error), 2)
            if error > tolerance:
                result['wrong'] += 1
                result['first'] = result['first'] or [x, y, list(got), [round(v, 1) for v in want]]
    result['pass'] = not result['wrong']
    return result


def run(args, name):
    options = [item for item in compositor.OPTIONS if name == 'film' or 'overlay' not in item]
    # Home before the film, Home during the film, the CarPlay screen during the film.
    result = home.run(args, name, ' cmuemu.video', ['home', 'covered', 'carplay'], options)
    pictures, text = result.pop('pictures'), result.pop('text')
    result.update(film_end=text.count('CMUEMU_FILM_END 0'),
                  videoctrl='CMUEMU_VIDEOCTRL_STARTED' in text, timeouts=text.count('wait_for_comp_timeout'),
                  picture=compare(pictures['carplay']) if pictures.get('carplay') else None)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=420)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    compositor.prepare(args)
    names = ['film', 'control']
    with ThreadPoolExecutor(len(names)) as pool:
        guests = dict(zip(names, pool.map(lambda n: run(args, n), names)))
    film, control = (guests[n] for n in names)
    box = home.FOCUS['home']
    covered = film['focus'].get('covered')
    film['pass'] = bool(film['videoctrl'] and film['compositor'] and film['browser'] and not film['stopped'] and
                        film['film_end'] == 2 and not film['timeouts'] and film['picture'] and film['picture']['pass'] and
                        covered and box[0] <= covered[0] <= box[1] and box[2] <= covered[1] <= box[3])
    # The control must get as far as the last picture and fail there, for the driver's own reason.
    control['pass'] = bool(control['videoctrl'] and control['picture'] and not control['picture']['pass'] and
                           control['timeouts'])
    report = {'scope': 'Original HMI, sink and kernel on bounded IPU models; not a car or CarPlay session',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'lab': json.loads((args.lab / 'manifest.json').read_text()),
              'guests': guests, 'pass': all(result['pass'] for result in guests.values())}
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    for name, result in guests.items():
        print(name, 'PASS' if result['pass'] else 'FAIL', {k: v for k, v in result.items() if k != 'pass'})
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
