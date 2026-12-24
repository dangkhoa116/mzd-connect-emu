#!/usr/bin/env python3
"""Install Traffic Alert from a USB stick, drive with it, hear it, read the HUD, show it over CarPlay, update its map, remove it.

Linux host only. --kit is the plain stick folder made by build_kit.py of mzd-traffic-alert
(no map, no car key); the road is made here. The add-on, its installer and the car's
programs are unchanged. Six guests: install; then, each from a copy of that card, the
drive, the HUD shared with another sender, the map update from a server on this computer,
and the removal with one more start.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import functools
import hashlib
import http.server
import importlib.util
import json
import math
from pathlib import Path
import re
import shutil
import struct
import threading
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
SETTINGS = 'http://127.0.0.1:8767/cfg?layout=halo&over=3&beat=1&reach=1&cp=1&lang=vi&voice=say&hud=1&show=4.10.11'
VOICE = '/data_persist/traffic-alert/voice/vi/'
HUD_FITTED = ('dbus-send --address=unix:path=/tmp/dbus_service_socket --print-reply --dest=com.jci.vbs.navi '
              '/com/jci/vbs/navi com.jci.vbs.navi.GetHUDStatus | grep byte')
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


def lab(args, name, card, words='', stick=None, kmh=54, vip=()):
    receiver = addon.Receiver(args.out / name, LATITUDE, 106.6, kmh, EPOCH)
    return addon.Lab(args_with(args, card, vip), args.out / name, words, stick, receiver), receiver


def args_with(args, card, vip):
    return argparse.Namespace(**{**vars(args), 'card': card, 'vip': vip})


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


def hud(guest, good, seconds=20):
    """The HUD's content when GOOD(content) holds, else the last one."""
    end = time.monotonic() + seconds
    while True:
        now = guest.hud()
        if (now and good(now)) or time.monotonic() > end:
            return now and {'limit': now['speed_limit'], 'text': now['road'].strip(), 'arrow': now['icon']}, bool(now and good(now))
        time.sleep(1)


def record(guest, name):
    """Start recording what comes out of the car's sound card (the other end of the loopback)."""
    file = f'/data_persist/{name}.wav'
    code, _ = guest.shell(f'arecord -q -D hw:0,1 -f S16_LE -r 48000 -c 2 {file} > /tmp/{name}.log 2>&1 & echo $! > /tmp/{name}.pid; '
                          f'n=0; until [ "$(wc -c < {file})" -gt 40000 ]; do n=$((n+1)); [ $n -gt 30 ] && exit 1; sleep 1; done', 120)
    if code:
        raise Refused(f'The sound card gave nothing to record. See {guest.folder}')


def music(guest):
    """A steady tone where the car's media players end: past their own inputs, before the driver's side mute."""
    guest.shell('''lua -e "local t = {} for i = 0, 95 do local v = math.floor(3000 * math.sin(i * math.pi / 48)) % 65536 '''
                '''local c = string.char(v % 256, math.floor(v / 256)) t[#t + 1] = c .. c end '''
                '''local s = string.rep(table.concat(t), 500) for i = 1, 90 do io.write(s) end" > /tmp/music''')
    guest.shell('aplay -q -t raw -f S16_LE -r 48000 -c 2 -D plug:genericLRCrossover /tmp/music > /tmp/music.log 2>&1 & echo $! > /tmp/music.pid')


def ducked(recording, start):
    """The music's loudness (3000) in tenths of a second: gone on the left under the clip only, there on the right."""
    left, right = ([max(map(abs, side[i:i + 4800])) for i in range(0, len(side) - 4800, 4800)] for side in addon.sides(recording))
    start = int(start * 10)
    before = next((i for i, value in enumerate(left) if value == 3000), start)
    return {'left before': left[before + 2:before + 5], 'left after': left[-5:],
            'right': [min(right[before + 2:-1]), max(right)], 'silent before the clip': min(left[max(0, start - 10):start], default=-1)}


def stop(guest, name):
    guest.shell(f'sleep 3; kill -INT $(cat /tmp/{name}.pid); sleep 1; sync')


def drive(args, card):
    result, checks = {}, {}
    guest, car = lab(args, 'drive', card, ' cmuemu.video cmuemu.carplay', vip=('hud',), kmh=0)     # standing until the card was tried
    with guest:
        guest.home()
        result['first'], checks['gps'] = until(guest, lambda d: d['gps'].get('ok') and d['gps'].get('src') == 'gps', 90)
        checks['settings'] = guest.shell(f"wget -q -O - '{SETTINGS}'")[1].strip() == 'ok'
        result['hud'] = {'fitted': guest.shell(HUD_FITTED)[1].strip()}
        # Control: the same clip past the car's audio manager, which keeps this input shut.
        record(guest, 'past')
        guest.shell(f'aplay -q -D informationNavi {VOICE}cam10.wav')
        stop(guest, 'past')
        record(guest, 'voice')
        music(guest)
        car.kmh, car.longitude = 54, CAMERA - .0045
        result['camera'], checks['camera'] = until(guest, lambda d: d.get('cam', {}).get('type') == 10 and
                                                   abs(d['cam']['dist'] - ahead(car)) < 60 and d['road']['limit'] == 60)
        time.sleep(1)
        result['dials'] = {'camera': dial(guest.picture('camera'), HOME)}
        result['hud']['camera'], checks['hud camera'] = hud(guest, lambda h: h['speed_limit'] == 60 and near(h['road'], car))
        guest.shell('n=0; until grep -q SAY_AM /tmp/traffic-alert/say.log; do n=$((n+1)); [ $n -gt 30 ] && exit 1; sleep 1; done', 120)
        stop(guest, 'voice')
        guest.shell('kill $(cat /tmp/music.pid)')
        result['said'] = guest.shell('cat /tmp/traffic-alert/say.log')[1].split()
        car.kmh = 72
        result['over'], checks['over'] = until(guest, lambda d: d.get('over') and d['gps'].get('kmh') == 72)
        time.sleep(1)
        result['dials']['over'] = dial(guest.picture('over'), HOME)
        car.sending = False
        result['lost'], checks['lost'] = until(guest, lambda d: not d['gps'].get('ok'))
        time.sleep(1)
        result['dials']['lost'] = dial(guest.picture('lost'), HOME)
        result['hud']['lost'], checks['hud lost'] = hud(guest, lambda h: h['clear'])
        car.sending, car.kmh, car.longitude = True, 45, SLOWER + .002
        result['slower'], checks['slower'] = until(guest, lambda d: d.get('road', {}).get('limit') == 50 and
                                                   not d.get('over'))
        result['hud']['slower'], checks['hud slower'] = hud(guest, lambda h: h['speed_limit'] == 50)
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
    clips = args.kit / 'traffic-alert-kit/voice/vi'
    past, voice = (addon.kept(card, name + '.wav', guest.folder / (name + '.wav')) for name in ('past', 'voice'))
    result['sound'] = {'past the audio manager': addon.heard(past, clips / 'cam10.wav'),
                       'camera': addon.heard(voice, clips / result['said'][2])}
    checks['said'] = result['said'][2] == 'cam10.wav' and result['said'][3:5] == ['SAY_AM', 'ok']
    checks['heard'] = result['sound']['camera']['found'] >= .95 and result['sound']['camera']['moved'] < .01
    if checks['heard']:
        duck = result['sound']['music'] = ducked(voice, result['sound']['camera']['at'][0])
        checks['music'] = (min(duck['left before']) > 2900 and min(duck['left after']) > 2900 and duck['right'] == [3000, 3000] and
                           duck['silent before the clip'] == 0)
    checks['shut without the manager'] = result['sound']['past the audio manager']['loudest'][0] < 100
    red = {name: value[1] for name, value in result['dials'].items()}
    checks['pictures'] = red['over'] > 3 * max(red['camera'], 1) and red['lost'] < 50 and result['dials']['carplay'][0] > 2000
    result.update(checks=checks, **{'pass': bool(all(checks.values()) and result['film']['pass'])})
    return result


def told(frames):
    """[ms, arrow, distance, limit, sync] of each display frame; the road's text pieces are counted in the last place."""
    rows = []
    for ms, data in frames:
        if data[1] == 0x5e:
            rows.append([ms, data[2], int.from_bytes(data[3:5], 'little'), int.from_bytes(data[6:8], 'little'), data[9], 0])
        elif rows:
            rows[-1][5] += 1
    return rows


def shared(rows, limit):
    """What the HUD is told while a phone sends arrows without a limit and the add-on answers with its LIMIT."""
    theirs = [i for i, row in enumerate(rows) if row[1] and not row[3]]
    answered = [i for i in theirs if i + 1 < len(rows) and rows[i + 1][1:5] == [*rows[i][1:3], limit, rows[i][4]]]
    waits = sorted(rows[i + 1][0] - rows[i][0] for i in answered)
    arrowless = [row for row in rows[theirs[0]:theirs[-1]] if not row[1]] if theirs else []
    return {'theirs': len(theirs), 'answered': len(answered), 'without the limit for ms': waits and [waits[0], waits[len(waits) // 2], waits[-1]],
            'arrow gone in their pause': bool(arrowless), 'limit in their pause': sorted({row[3] for row in arrowless}),
            'last': rows[-1][1:4] if rows else None}


def share(args, card):
    """A phone's navigation on the same HUD: src/lab-hud-guide.c, at the pace seen on a car with Android Auto."""
    result, checks = {}, {}
    guest, _ = lab(args, 'share', card, vip=('hud',), kmh=0)
    with guest:
        guest.home()
        _, checks['gps'] = until(guest, lambda d: d['gps'].get('ok') and d.get('road', {}).get('limit') == 60, 90)
        quiet = SETTINGS.replace('voice=say', 'voice=off')
        guest.shell(f"wget -q -O - '{quiet.replace('hud=1', 'hud=0')}'")
        time.sleep(3)
        alone = result['alone'] = told(guest.guide(441, 12))        # control: the add-on's HUD switched off
        checks['alone'] = len(alone) == 12 and all(row[1] == 3 and row[3] == 0 and row[5] == 3 for row in alone)
        guest.shell(f"wget -q -O - '{quiet}'")
        checks['own sign'] = hud(guest, lambda h: h['speed_limit'] == 60 and not h['icon'], 40)[1]
        result['together'] = told(guest.guide(441, 40, 20, 2500, 'clear'))
        both = result['summary'] = shared(result['together'], 60)
        checks['every arrow answered'] = both['theirs'] == both['answered'] == 40
        checks['no queue'] = both['without the limit for ms'][-1:] < [200]
        checks['sign stays in their pause'] = both['arrow gone in their pause'] and both['limit in their pause'] == [60]
        checks['own sign after their end'] = both['last'][0] == 0 and both['last'][2] == 60
        result['state'] = guest.shell('cat /tmp/traffic-alert/hud.state')[1]
    return {**result, 'checks': checks, 'pass': all(checks.values())}


def update(args, card):
    """A newer map from a server on this computer, through the guest's network card and the add-on's own updater."""
    site = args.out / 'site'
    site.mkdir()
    fresh = road_map(round(LATITUDE * 1e6), 106500000, 106800000, [(0, 40)], [], 20261225)
    (site / 'map.bin').write_bytes(fresh)
    asked = []

    class Site(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *what):
            asked.append(self.path)
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Site, directory=site))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://10.0.2.2:{server.server_port}/'
    result, checks = {}, {}

    def offer(digest):
        (site / 'manifest.json').write_text(json.dumps({'version': 20261225, 'date': '2026-12-25', 'size': len(fresh), 'sha256': digest,
                                                        'url': base + 'map.bin'}))

    def check(name):
        code, _ = guest.shell('sh /data_persist/traffic-alert/traffic-alert-update.sh --once', 180)
        result[name] = {'exit': code, **json.loads(guest.shell('cat /tmp/traffic-alert/update.json')[1])}
        return code
    guest, _ = lab(args, 'update', card, kmh=0)
    with guest:
        guest.home()
        guest.shell(f'echo "BASE={base}manifest.json" > /data_persist/traffic-alert/update.cfg; echo RESERVE_K=1000 >> /data_persist/traffic-alert/update.cfg')
        checks['old map'] = until(guest, lambda d: d.get('road', {}).get('limit') == 60, 90)[1]
        offer(hashlib.sha256(fresh).hexdigest())
        checks['no network'] = check('no network') == 2 and not asked
        guest.network(internet=True)
        offer('0' * 64)
        checks['wrong checksum'] = check('wrong checksum') == 1 and until(guest, lambda d: d.get('road', {}).get('limit') == 60)[1]
        offer(hashlib.sha256(fresh).hexdigest())
        checks['updated'] = check('updated') == 0 and result['updated']['state'] == 'updated'
        checks['new map'] = until(guest, lambda d: d.get('road', {}).get('limit') == 40, 60)[1]
        checks['nothing newer'] = check('again') == 0 and result['again']['state'] == 'uptodate'
        result['log'] = guest.shell('cat /tmp/traffic-alert/update.log')[1]
    server.shutdown()
    return {**result, 'asked': asked, 'checks': checks, 'pass': all(checks.values())}


def near(text, car):
    """The HUD's line names the camera's limit and its distance, in steps of 50 m."""
    found = re.match(r'CAMERA 60 (\d+)M', text)
    return bool(found) and abs(int(found[1]) - ahead(car)) < 100


def film(pixels):
    video = addon.module('check-video')
    video.BOX = (-9, -9, -9, -9)
    return video.compare(pixels)


def remove(args, stick, card, stock):
    guest, _ = lab(args, 'remove', card, stick=stick)
    with guest:
        guest.home()
        no_hud = guest.shell(HUD_FITTED)[1].strip()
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
    return {'output': text, 'files': files, 'left': left, 'after': started, 'dial': face, 'hud fitted': no_hud,
            'pass': bool(running and no_hud == 'byte 0' and code == 0 and files == again == stock and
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
        copies = [args.out / name for name in ('drive.img', 'remove.img', 'share.img', 'remove-stick.img', 'update.img')]
        for source, target in zip((card, card, card, stick, card), copies):
            shutil.copyfile(source, target)
        with ThreadPoolExecutor(3) as pool:
            driving = pool.submit(drive, args, copies[0])
            removing = pool.submit(remove, args, copies[3], copies[1], report['install']['files'])
            sharing = pool.submit(share, args, copies[2])
            updating = pool.submit(update, args, copies[4])
            report['drive'], report['remove'] = driving.result(), removing.result()
            report['share'], report['update'] = sharing.result(), updating.result()
        faces = [report['install']['dial'][0], report['remove']['dial'][0]]
        report['no_dial_without_it'] = max(faces) * 5 < report['drive']['dials']['camera'][0]
    report['pass'] = bool(report.get('drive', {}).get('pass') and report['remove']['pass'] and report['share']['pass'] and
                          report['update']['pass'] and report['no_dial_without_it'])
    (args.out / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n')
    for path in args.out.glob('*.img'):
        path.unlink()
    print(json.dumps({name: value for name, value in report.items() if name != 'lab'}, indent=1, ensure_ascii=False))
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
