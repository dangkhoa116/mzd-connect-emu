#!/usr/bin/env python3
"""Send a film to the car's own CarPlay receiver and player, and check the screen.

Linux host only. Use the lab of prepare-compositor-lab.py. One guest: the phone's
end of the stream is src/carplay-screen.c, everything after the TCP socket is
original. The same stream is sent four times: before the video controller allows it,
while it is allowed, until the controller stops it, and allowed again. The first and
the third are the controls: they must not show.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


h264 = module('check-h264')
home, video, compositor = h264.home, h264.video, h264.compositor
video.BOX = (-9, -9, -9, -9)        # no add-on box here
PICTURES = ['home', 'refused', 'carplay', 'stopped', 'again']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--android', action='store_true', help="the car's own Android Auto player instead")
    parser.add_argument('--timeout', type=float, default=480)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    compositor.prepare(args)
    result = home.run(args, 'carplay', ' cmuemu.video cmuemu.carplay' + ' cmuemu.android' * args.android, PICTURES, compositor.OPTIONS + h264.VPU)
    pictures, text = result.pop('pictures'), result.pop('text')
    device = (args.out / 'carplay' / 'device').read_text(errors='replace')
    sessions = [[int(n) for n in found]
                for found in re.findall(r'CARPLAY SESSION_END (-?\d+) refused=(\d+) keyframes=(\d+)', text)]
    result.update(sessions=sessions, sent=[int(n) for n in re.findall(r'CMUEMU_PHONE 0 CARPLAY SENT (\d+)', text)],
                  videoctrl='CMUEMU_VIDEOCTRL_STARTED' in text, player='CMUEMU_PLAYER_ALIVE' in text,
                  vpu=[line for line in device.splitlines() if 'CMU VPU refused' in line],
                  timeouts=text.count('wait_for_comp_timeout'),
                  shown={name: h264.shown(pictures[name]) for name in PICTURES if pictures.get(name)},
                  # The film's own first 60 pictures are up to 5 of 255 off after coding; the first shot shows one of them.
                  picture={name: video.compare(pictures[name], 8 if name == 'refused' else 4)
                           for name in PICTURES if pictures.get(name)})
    good = {name: value['pass'] for name, value in result['picture'].items()}
    result['pass'] = bool(result['videoctrl'] and result['player'] and result['compositor'] and result['browser'] and
                          not result['stopped'] and not result['vpu'] and not result['timeouts'] and
                          good == {'home': False, 'refused': args.android, 'carplay': True, 'stopped': False, 'again': True} and
                          all(60 < (result['shown'][name] or 0) < 280 for name in ('carplay', 'again')) and
                          result['sent'] == [90, 300, 300, 300] and len(sessions) == 4 and
                          bool(sessions[0][1]) != args.android and sessions[2][1] and not any(sessions[1] + sessions[3]))
    report = {'scope': f'Original {"Android Auto player" if args.android else "AirPlay receive loop, CarPlay player"}, '
                       'video controller and HMI; the phone, its pairing '
                       'and authentication are not there; not a car result',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'lab': json.loads((args.lab / 'manifest.json').read_text()), 'guest': result, 'pass': result['pass']}
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    print(result)
    print('PASS' if result['pass'] else 'FAIL')
    raise SystemExit(0 if result['pass'] else 1)


if __name__ == '__main__':
    main()
