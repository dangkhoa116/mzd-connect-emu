#!/usr/bin/env python3
"""Install Traffic Alert from a USB stick, drive with it, show it over CarPlay and remove it.

Linux host only. --kit is the plain stick folder made by build_kit.py of mzd-traffic-alert
(no map, no car key); the road is made here. The add-on, its installer and the car's
programs are unchanged. Four guests: install; then, each from a copy of that card, the
drive, and the removal with one more start.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import shutil
import struct
import time

spec = importlib.util.spec_from_file_location('addon_lab', Path(__file__).with_name('addon-lab.py'))
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)
Refused, STICK = addon.Refused, addon.STICK

LATITUDE = 11.1
CAMERA = 106.615                # a speed camera on the 60 road
SLOWER = 106.63                 # 50 from here on
EPOCH = 1798000000              # December 2026
FILES = '/jci/scripts/stage_wifi.sh /data/integration/developer_mode_GuiConfig.js'
DATA = '/tmp/traffic-alert/data.json'
HOME, OVERLAY = (655, 66, 785, 194), (640, 320, 800, 480)    # where the dial is


def road_map(latitude, first, last, limits, cameras, version=20261224):
    """An SPDMAP1 file (docs/FORMAT.md there): one straight two-way road to the east.

    LIMITS: (longitude it starts at, km/h). CAMERAS: (longitude, type, limit). All in micro-degrees.
    """
    def i24(value):
        return struct.pack('<i', value)[:3]
    row, name, cells = latitude // 10000, 'ĐƯỜNG THỬ'.encode(), {}
    for column in range(first // 10000, last // 10000 + 1):
        west, segments = column * 10000, []
        for x in range(max(first, west - 2000), min(last, west + 12000), 2000):
            limit = [value for start, value in limits if start <= x][-1]
            segments.append(struct.pack('BBB', limit, limit, len(name)) + name + b'\2' + i24(x - west) +
                            i24(latitude - row * 10000) + struct.pack('<hh', 2000, 0))
        points = [i24(x - west) + i24(latitude - row * 10000) + struct.pack('<BBH', kind, limit, 90)
                  for x, kind, limit in cameras if x // 10000 == column]
        cells[row * 65536 + column] = struct.pack('<HH', len(segments), len(points)) + b''.join(segments + points)
    offset, index = 32 + 12 * len(cells), b''
    for key in sorted(cells):
        index += struct.pack('<III', key, offset, len(cells[key]))
        offset += len(cells[key])
    return (b'SPDMAP1\0' + struct.pack('<5I', version, len(cells), 32, 10000, 0) + bytes(4) + index +
            b''.join(cells[key] for key in sorted(cells)))


def dial(pixels, box):
    """(light, red) pixels of a box: the dial's face, and its warning colour."""
    left, top, right, bottom = box
    points = [pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3] for y in range(top, bottom) for x in range(left, right)]
    return sum(min(p) > 215 for p in points), sum(p[0] > 190 and max(p[1:]) < 100 for p in points)


def ahead(receiver):
    return (CAMERA - receiver.longitude) * math.cos(math.radians(LATITUDE)) / addon.METRE


def until(lab, good, seconds=40):
    """The add-on's data when GOOD(data) holds, else the last one."""
    data, end = None, time.monotonic() + seconds
    while time.monotonic() < end:
        code, text = lab.shell(f'cat {DATA}')
        data = json.loads(text) if not code and text.strip() else None
        if data and good(data):
            return data, True
        time.sleep(1)
    return data, False


def lab(args, name, card, words='', stick=None, kmh=54):
    receiver = addon.Receiver(args.out / name, LATITUDE, 106.6, kmh, EPOCH)
    return addon.Lab(args_with(args, card), args.out / name, words, stick, receiver), receiver


def args_with(args, card):
    return argparse.Namespace(**{**vars(args), 'card': card})


def install(args, stick, card):
    guest, _ = lab(args, 'install', card, stick=stick)
    with guest:
        guest.home()
        before, start = guest.shell('md5sum ' + FILES)[1], guest.picture('before')
        mounted = guest.plug()
        dry, dry_text = guest.shell(f'sh {STICK}/traffic-alert-install.sh', 120)
        same = guest.shell('md5sum ' + FILES)[1] == before
        code, text = guest.shell(f'sh {STICK}/traffic-alert-install.sh --yes', 120)
        after = guest.shell('md5sum ' + FILES)[1]
        root = guest.shell('grep " / ext2" /proc/mounts; sync')[1]
    lines = list(zip(before.splitlines(), after.splitlines()))
    return {'stick': mounted.strip(), 'files': before, 'dial': dial(start, HOME), 'output': text,
            'pass': bool(dry == 0 and 'nothing changed' in dry_text and same and code == 0 and 'Done.' in text and
                         len(lines) == 2 and all(a != b for a, b in lines) and ' ro,' in root)}


def drive(args, card):
    result, checks = {}, {}
    guest, car = lab(args, 'drive', card, ' cmuemu.video cmuemu.carplay')
    with guest:
        guest.home()
        result['first'], checks['gps'] = until(guest, lambda d: d['gps'].get('ok') and d['gps'].get('src') == 'gps', 90)
        car.longitude = CAMERA - .0045
        result['camera'], checks['camera'] = until(guest, lambda d: d.get('cam', {}).get('type') == 10 and
                                                   abs(d['cam']['dist'] - ahead(car)) < 60 and d['road']['limit'] == 60)
        time.sleep(1)
        result['dials'] = {'camera': dial(guest.picture('camera'), HOME)}
        car.kmh = 72
        result['over'], checks['over'] = until(guest, lambda d: d.get('over') and d['gps'].get('kmh') == 72)
        time.sleep(1)
        result['dials']['over'] = dial(guest.picture('over'), HOME)
        car.sending = False
        result['lost'], checks['lost'] = until(guest, lambda d: not d['gps'].get('ok'))
        time.sleep(1)
        result['dials']['lost'] = dial(guest.picture('lost'), HOME)
        car.sending, car.kmh, car.longitude = True, 45, SLOWER + .002
        result['slower'], checks['slower'] = until(guest, lambda d: d.get('road', {}).get('limit') == 50 and
                                                   not d.get('over'))
        # On to carplay-run.sh: one picture before the film is allowed, one of the film.
        guest.guest.console.sendall(b'0\n')
        for number, name in enumerate(('refused', 'carplay'), 2):
            if guest.guest.wait(['CMUEMU_LAB_SHOT'], 240, number) is None:
                raise Refused(f'No picture {name}. See {guest.folder}')
            result['dials'][name] = dial(guest.picture(name), OVERLAY)
            if name == 'carplay':
                pixels = guest.pixels
            guest.guest.console.sendall(b'\n')
    result['film'] = film(pixels)
    red = {name: value[1] for name, value in result['dials'].items()}
    checks['pictures'] = red['over'] > 3 * max(red['camera'], 1) and red['lost'] < 50 and result['dials']['carplay'][0] > 2000
    result.update(checks=checks, **{'pass': bool(all(checks.values()) and result['film']['pass'])})
    return result


def film(pixels):
    video = addon.module('check-video')
    video.BOX = (-9, -9, -9, -9)
    return video.compare(pixels)


def remove(args, stick, card, stock):
    guest, _ = lab(args, 'remove', card, stick=stick)
    with guest:
        guest.home()
        running = until(guest, lambda d: d['gps'].get('ok'), 90)[1]
        guest.plug()
        code, text = guest.shell(f'sh {STICK}/traffic-alert-rollback.sh --purge', 120)
        files = guest.shell('md5sum ' + FILES)[1]
        left = guest.shell('ps | grep traffic-alert | grep -v grep; ls -d /data_persist/traffic-alert; sync')[1]
    guest, _ = lab(args, 'after', card)
    with guest:
        guest.home()
        time.sleep(3)
        again = guest.shell('md5sum ' + FILES)[1]
        started = guest.shell(f'ps | grep traffic-alert | grep -v grep; ls {DATA}')[1]
        face = dial(guest.picture('after'), HOME)
    return {'output': text, 'files': files, 'left': left, 'after': started, 'dial': face,
            'pass': bool(running and code == 0 and files == again == stock and
                         '/traffic-alert-' not in left + started and 'No such file' in left and 'No such file' in started)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out', 'kit'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    addon.compositor.prepare(args)
    kit = args.out / 'kit'
    shutil.copytree(args.kit, kit)
    (kit / 'traffic-alert-kit/traffic-alert.bin').write_bytes(road_map(
        round(LATITUDE * 1e6), 106500000, 106800000, [(0, 60), (round(SLOWER * 1e6), 50)], [(round(CAMERA * 1e6), 10, 60)]))
    stick, card = addon.stick(kit, args.out), addon.card(args.lab, args.out)
    report = {'scope': 'Original firmware, unchanged add-on and installer, made-up road and receiver; not a car result',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'lab': json.loads((args.lab / 'manifest.json').read_text()), 'install': install(args, stick, card)}
    if report['install']['pass']:
        copies = [args.out / name for name in ('drive.img', 'remove.img', 'remove-stick.img')]
        for source, target in zip((card, card, stick), copies):
            shutil.copyfile(source, target)
        with ThreadPoolExecutor(2) as pool:
            driving = pool.submit(drive, args, copies[0])
            removing = pool.submit(remove, args, copies[2], copies[1], report['install']['files'])
            report['drive'], report['remove'] = driving.result(), removing.result()
        faces = [report['install']['dial'][0], report['remove']['dial'][0]]
        report['no_dial_without_it'] = max(faces) * 5 < report['drive']['dials']['camera'][0]
    report['pass'] = bool(report.get('drive', {}).get('pass') and report['remove']['pass'] and report['no_dial_without_it'])
    (args.out / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    for path in args.out.glob('*.img'):
        path.unlink()
    print(json.dumps({name: value for name, value in report.items() if name != 'lab'}, indent=1, ensure_ascii=False))
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
