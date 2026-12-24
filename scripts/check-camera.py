#!/usr/bin/env python3
"""The original reverse camera program and view with a made-up camera: see docs/CAMERA.md."""
import argparse
import importlib.util
import json
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('addon', HERE / 'addon-lab.py')
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)
CAMERA = ['-global', 'driver=fsl-imx6,property=cmu-camera-probe,value=on']
SMCTL = 'LD_LIBRARY_PATH=/jci/lib:/usr/lib:/lib /jci/sm/smctl --launch --name jciVideoctrl'
# The middle of the seven colour bars on the 800 pixels wide screen, line 120: red, green, blue on or off.
BARS = ('111', '110', '011', '010', '101', '100', '001')


def pixel(pixels, x, y):
    return tuple(pixels[(y * 800 + x) * 3:][:3])


def bars(pixels):
    return tuple(''.join('1' if c > 110 else '0' for c in pixel(pixels, 57 + i * 114, 120)) for i in range(7)) == BARS


def block(pixels):
    """Left edge of the white block that moves, or None."""
    return next((x for x in range(800) if min(pixel(pixels, x, 216)) > 225), None)


def setting(lab, name, value):
    addon.compositor.monitor(lab.folder / 'qmp', 'qom-set', path='/machine/soc', property=name, value=value)


def picture(lab, name, wanted, limit=40):
    """Wait until the camera view is there (WANTED true) or gone."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if bars(lab.picture(name)) == wanted:
            return True
        time.sleep(1)
    return False


def start(args, name, signal):
    disk = args.out / (name + '-card')
    disk.mkdir()
    args.card = addon.card(args.lab, disk)
    lab = addon.Lab(args, args.out / name, extra=CAMERA)
    lab.home()
    setting(lab, 'camera-signal', signal)
    # In the car something we did not find arms this pin; without it no program notices the gear.
    lab.shell('echo both > /sys/class/gpio/Reverse/edge')
    lab.shell(SMCTL)
    lab.until('[ -s /tmp/buc_installed ]')
    return lab, lab.shell('cat /tmp/buc_installed')[1].strip(' \n\0')


def run(args):
    checks = {}
    # Control: no signal when the program looks for a camera. Reverse gear must change nothing.
    lab, found = start(args, 'without', False)
    with lab:
        checks['no signal: no camera'] = found == '1'
        setting(lab, 'reverse', True)
        time.sleep(12)
        checks['no signal: no view in reverse'] = not bars(lab.picture('reverse')) and bool(lab.steady('home'))
    lab, found = start(args, 'guest', True)
    with lab:
        checks['camera found'] = found == '2'
        checks['no view out of reverse'] = not bars(lab.steady('home'))
        setting(lab, 'reverse', True)
        checks['view in reverse'] = picture(lab, 'reverse', True)
        places = set()
        for _ in range(4):
            places.add(block(lab.picture('moving')))
            time.sleep(1)
        checks['the picture moves'] = len(places - {None}) > 1
        setting(lab, 'camera-signal', False)
        time.sleep(8)
        lab.picture('signal lost')
        setting(lab, 'camera-signal', True)
        checks['view after the signal came back'] = picture(lab, 'signal back', True)
        setting(lab, 'reverse', False)
        checks['view leaves with the gear'] = picture(lab, 'out of reverse', False)
        lab.steady('home again')
    text = ''.join((args.out / name / 'device').read_text(errors='replace') for name in ('without', 'guest'))
    return {'checks': checks, 'refused': [line for line in text.splitlines() if 'CMU IPU' in line]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    addon.compositor.prepare(args)
    result = run(args)
    result['pass'] = all(result['checks'].values())
    (args.out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    print('PASS' if result['pass'] else 'FAIL')
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
