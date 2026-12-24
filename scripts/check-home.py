#!/usr/bin/env python3
"""Start the original MMUI on the modelled GPU, reach Home and use its menu.

Two guests: Home, Applications, Fuel Economy, Radio, Communication, Navigation
and Settings by key; and a control without
the IPU refresh model, where Home must not appear. Use the output of
prepare-compositor-lab.py. Linux host only.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import socket
import subprocess
import time

spec = importlib.util.spec_from_file_location('compositor', Path(__file__).with_name('check-compositor.py'))
compositor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compositor)

CONTEXTS = ['IntroAnimation', 'Disclaimer', 'HomeScreen', 'Applications', 'NoConnectionNotify', 'Communication']
SCREENS = ['ecoenergy', 'emnavi', 'syssettings', 'fmradio']
PICTURES = ['home', 'step', 'applications', 'ecoenergy', 'phone', 'emnavi', 'syssettings', 'fmradio']
# Where the red focus must be: the middle icon, the next one to its left, the list row.
FOCUS = {'home': (360, 440, 230, 290), 'step': (140, 210, 270, 330), 'applications': (90, 420, 70, 200)}


def focus(pixels):
    """Middle of the saturated red pixels, or None."""
    red = [i // 3 for i in range(0, len(pixels), 3)
           if pixels[i] > 110 and pixels[i] > 2 * max(pixels[i + 1], pixels[i + 2])]
    if len(red) < 1000:
        return None
    return [round(sum(i % 800 for i in red) / len(red)), round(sum(i // 800 for i in red) / len(red))]


def seconds(match):
    return sum(int(v) * unit for v, unit in zip(match.groups(), (3600, 60, 1))) if match else None


def run(args, name, word='', names=PICTURES, options=None):
    folder = args.out / name
    folder.mkdir()
    serial, log = folder / 'serial', folder / 'device'
    link = f'socket,id=console,path={folder / "console"},server=on,wait=off,logfile={serial}'
    words = ' cmuemu.home' + word
    command = compositor.qemu_command(args, folder, words, ['-chardev', link, '-serial', 'chardev:console'],
                                      (options or compositor.OPTIONS) + compositor.RASTER)
    started, shots, text = time.monotonic(), [], ''
    with log.open('wb') as errors, socket.socket(socket.AF_UNIX) as console:
        guest = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=errors, stderr=errors)
        try:
            while not (folder / 'console').exists() and guest.poll() is None and time.monotonic() - started < 10:
                time.sleep(.1)
            console.connect(str(folder / 'console'))
            console.setblocking(False)
            while guest.poll() is None and time.monotonic() - started < args.timeout:
                try:
                    console.recv(65536)     # The log file keeps the text.
                except BlockingIOError:
                    pass
                text = serial.read_text(errors='replace')
                if text.count('CMUEMU_LAB_SHOT') > len(shots) and len(shots) < len(names):
                    shots.append(folder / (names[len(shots)] + '.ppm'))
                    compositor.screendump(folder / 'qmp', shots[-1])
                    console.sendall(b'\n')
                if 'CMUEMU_LAB_END' in text or 'CMUEMU_CONTEXT_MISSING' in text:
                    break
                time.sleep(.2)
        finally:
            guest.terminate()
            guest.wait()
    device = log.read_text(errors='replace')
    pictures = {path.stem: compositor.picture(path) for path in shots}
    return {'seconds': round(time.monotonic() - started, 1), 'contexts': re.findall(r'Recv ctxtChg:(\w+)', text),
            'states': re.findall(r'system_smm_StateEnter \d+, (\w+)', text),
            'missing': re.findall(r'CMUEMU_(?:CONTEXT|SCREEN)_MISSING (\w+)', text),
            'home_at': seconds(re.search(r'CMUEMU_HOME_AT (\d+):(\d+):(\d+)', text)),
            'screens': re.findall(r'CMUEMU_SCREEN (\w+)', text),
            'compositor': 'CMUEMU_COMPOSITOR_ALIVE' in text, 'browser': 'CMUEMU_BROWSER_ALIVE' in text,
            'focus': {key: focus(value) if value else None for key, value in pictures.items()},
            'different_pictures': len({value for value in pictures.values() if value}), 'pictures': pictures, 'text': text,
            'flip_errors': text.count('Error updating SDC buf'), 'modules_failed': text.count('CMUEMU_INSMOD_FAILED'),
            'stopped': [line for line in device.splitlines() if ' stopped: ' in line and 'CMU VG' not in line]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=600)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    compositor.prepare(args)
    names = ['home', 'control']
    still = [item for item in compositor.OPTIONS if 'refresh' not in item and 'overlay' not in item]
    settings = {'home': {}, 'control': {'word': ' cmuemu.first', 'options': still}}
    with ThreadPoolExecutor(len(names)) as pool:
        guests = dict(zip(names, pool.map(lambda n: run(args, n, **settings[n]), names)))
    for result in guests.values():
        del result['pictures'], result['text']
    home, control = (guests[n] for n in names)
    home['pass'] = (list(dict.fromkeys(home['contexts'])) == CONTEXTS and home['screens'] == SCREENS and
                    not home['missing'] and home['different_pictures'] == len(PICTURES) and
                    home['states'][-1:] == ['SYSTEM_NormalState'] and
                    home['compositor'] and home['browser'] and
                    not home['stopped'] and not home['flip_errors'] and not home['modules_failed'] and
                    all(home['focus'].get(key) and box[0] <= home['focus'][key][0] <= box[1] and
                        box[2] <= home['focus'][key][1] <= box[3] for key, box in FOCUS.items()))
    # The guest must get to its first picture or report that Home is missing:
    # a host time-out does not count. No icon may be in focus on the screen.
    control['pass'] = (bool(control['missing'] or 'home' in control['focus']) and not control['focus'].get('home') and
                       not control['modules_failed'])
    report = {'scope': 'Original MMUI on bounded GPU and IPU models; not a car or GPU result',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'lab': json.loads((args.lab / 'manifest.json').read_text()),
              'guests': guests, 'pass': all(result['pass'] for result in guests.values())}
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    for name, result in report['guests'].items():
        print(name, 'PASS' if result['pass'] else 'FAIL', {k: v for k, v in result.items() if k != 'pass'})
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
