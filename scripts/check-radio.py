#!/usr/bin/env python3
"""Use the original radio screens with the stand-in tuner (src/tuner.h).

Two guests: with the tuner, driven by the car's own keys; and a control without it,
where the same screen must stay empty. The programs are the car's own; the stations,
and what happens on the air, are made up. Use the output of prepare-compositor-lab.py.
Linux host only.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import re
import time

spec = importlib.util.spec_from_file_location('addon_lab', Path(__file__).with_name('addon-lab.py'))
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)

UP, DOWN, LEFT, RIGHT, HOME, PRESS = 103, 108, 105, 106, 102, 28
NAME = (70, 80, 420, 130)       # the station's line
ROW = (140, 66, 500, 126)       # the first line of a list, red when chosen
DIALOG = (60, 95, 700, 240)     # the traffic announcement's light grey box


def keys(lab, *codes):
    code, text = lab.shell('for k in ' + ' '.join(map(str, codes)) + '; do /tmp/lab/agent-input key $k || exit 1; sleep 1; done')
    if code:
        raise addon.Refused(text)


def station(lab, app='FMRADIO'):
    """What the original radio service last told the screen: MHz or kHz, and the name."""
    _, text = lab.shell(f"grep -a '{app},.*Values received from BLM' /tmp/syslog.log | tail -1")
    found = re.search(r'freq = ([\d.]+), StationName = (.*?) *picode = (\d+)', text)
    return [float(found[1]), found[2], int(found[3])] if found else None


def until(lab, want, app='FMRADIO', seconds=15):
    end = time.monotonic() + seconds
    while True:
        got = station(lab, app)
        if got and got[:2] == want or time.monotonic() > end:
            return got


def shell_until(lab, line, seconds=30):
    """Wait for the car's own programs to say so."""
    code, _ = lab.shell(f'n=0; until {line}; do n=$((n+1)); [ $n -gt {seconds} ] && exit 1; sleep 1; done', 4 * seconds)
    if code:
        raise addon.Refused(f'Never true: {line}. See {lab.folder}')


def entertainment(lab):
    """From anywhere: Home, one to the left, press. Each only when the screen shows the step before."""
    keys(lab, HOME)
    lab.steady()
    keys(lab, LEFT)
    lab.steady()
    keys(lab, PRESS)


def light(pixels, box, low=150):
    left, top, right, bottom = box
    return sum(min(pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3]) > low for y in range(top, bottom) for x in range(left, right))


def grey(pixels, box):
    left, top, right, bottom = box
    points = [pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3] for y in range(top, bottom, 4) for x in range(left, right, 4)]
    return round(sum(35 < min(p) and max(p) - min(p) < 12 for p in points) / len(points), 2)


def red(pixels, box):
    left, top, right, bottom = box
    points = (pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3] for y in range(top, bottom) for x in range(left, right))
    return sum(p[0] > 60 and p[0] > 2 * max(p[1:]) for p in points)


def event(lab, name):
    addon.compositor.monitor(lab.folder / 'qmp', 'qom-set', path='/machine/soc', property='tuner-event', value=name)


def lab(args, name, vip):
    guest = argparse.Namespace(**{**vars(args), 'vip': vip, 'card': addon.card(args.lab, args.out / name)})
    return addon.Lab(guest, args.out / name / 'guest')


def tuner(args):
    (args.out / 'tuner').mkdir()
    seen, checks = {}, {}
    with lab(args, 'tuner', ('tuner',)) as guest:
        def step(name, want, *codes, app='FMRADIO'):
            if codes:
                keys(guest, *codes)
            seen[name] = until(guest, want, app)
            checks[name] = bool(seen[name]) and seen[name][:2] == want
        guest.home()
        entertainment(guest)
        step('fm', [89.0, 'LAB NEWS'])
        end = time.monotonic() + 20         # the log is ahead of the screen
        while not (line := light(guest.steady('fm'), NAME)) and time.monotonic() < end:
            time.sleep(1)
        seen['name line'] = line
        step('seek', [91.5, 'LAB POP'], *[RIGHT] * 7, PRESS)
        # Weak signal: the same programme on its other frequency, only with AF on.
        event(guest, 'weak')
        time.sleep(3)
        step('weak, AF off', [91.5, 'LAB POP'])
        ask = ('dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --dest=com.jci.vbs.radio '
               '/com/jci/vbs/radio com.jci.vbs.radio.')
        guest.shell(ask + 'RDS_AF_Request byte:2')
        shell_until(guest, ask + 'GetAlternateFreqOnOffStatus | grep -q "byte 1"')
        event(guest, 'weak')
        step('weak, AF on', [97.0, 'LAB POP'])
        # Traffic announcement: only with TA on.
        event(guest, 'traffic')
        time.sleep(3)
        seen['announcement'] = [grey(guest.picture('ta-off'), DIALOG)]
        event(guest, 'traffic-end')
        keys(guest, LEFT, LEFT)
        guest.steady()
        keys(guest, PRESS)
        shell_until(guest, ask + 'GetTAOnOffStatus | grep -q "byte 1"')
        event(guest, 'traffic')
        time.sleep(4)
        seen['announcement'].append(grey(guest.picture('ta-on'), DIALOG))
        event(guest, 'traffic-end')
        checks['announcement'] = seen['announcement'][0] < .3 and seen['announcement'][1] > .7
        time.sleep(3)
        # Source list: AM is one below FM.
        def shown(mark, name, ready=lambda pixels: True):
            shell_until(guest, f"grep -oE '{mark}' /tmp/syslog.log | tail -1 | grep -q '{name}'")
            end = time.monotonic() + 40
            while not ready(guest.steady()):    # the log is ahead of the screen
                if time.monotonic() > end:
                    raise addon.Refused(f'The screen never changed to {name}. See {guest.folder}')
        entertainment(guest)
        shown('Context Change Focused AppId=[0-9]*.[a-z]*', 'fmradio')
        keys(guest, PRESS)
        shown('Recv ctxtChg:[A-Za-z]*', 'Entertainment', lambda pixels: red(pixels, ROW) > 5000)
        step('am', [630.0, ''], DOWN, PRESS, app='AMRADIO')
        guest.picture('am')
    return {'seen': seen, 'checks': checks}


def control(args):
    (args.out / 'control').mkdir()
    with lab(args, 'control', ()) as guest:
        guest.home()
        entertainment(guest)
        time.sleep(15)
        got = station(guest)
        try:
            event(guest, 'traffic')
            refused = False
        except RuntimeError:
            refused = True
        return {'station': got, 'name line': light(guest.picture('fm'), NAME), 'event refused': refused}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    addon.compositor.prepare(args)
    with ThreadPoolExecutor() as pool:
        first, second = pool.submit(tuner, args), pool.submit(control, args)
        result = {'tuner': first.result(), 'control': second.result()}
    checks = result['tuner']['checks']
    checks['name on screen'] = result['tuner']['seen']['name line'] > 300
    checks['control'] = (result['control']['name line'] == 0 and result['control']['event refused'] and
                         (result['control']['station'] or [0])[0] == 0)
    result['pass'] = all(checks.values())
    (args.out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    print('PASS' if result['pass'] else 'FAIL')
    return 0 if result['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
