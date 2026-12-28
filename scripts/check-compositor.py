#!/usr/bin/env python3
"""Run the original compositor and Opera on the modelled GPU and check the screen.

Three guests: the lab page (every pixel outside text is compared with colours
computed here), the original HMI start page, and a control with the strict 2D
subset, which must fail. Use the output of prepare-compositor-lab.py. Linux host only.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qemu_storage import writable_options  # noqa: E402

TILE = [[(0x30, 0x60, 0x90), (0xf0, 0xd0, 0x10)], [(0x10, 0x90, 0x50), (0xa0, 0x20, 0xc0)]]
SOLID = {'solid': (40, 40, 240, 160, (0xe0, 0x30, 0x20), 1), 'half': (300, 40, 500, 160, (0x20, 0xc0, 0x40), .5),
         'fill': (0, 300, 800, 400, (0x20, 0x40, 0x80), 1), 'over': (100, 320, 400, 380, (255, 255, 255), .25)}
FRAME, FADE, TEXT = (560, 40, 748, 168), (500, 310, 700, 390), (30, 195, 420, 250)
OPTIONS = ['cmu-gpu-fe-probe,value=on', 'cmu-gpu-3d-probe,value=on', 'cmu-gpu-event-control-probe,value=on',
           'cmu-gpu-vg-control-probe,value=on', 'cmu-ipu-scanout-probe,value=on', 'cmu-ipu-refresh-probe,value=on',
           'cmu-ipu-overlay-probe,value=on']
RASTER = ['cmu-gpu-2d-raster-probe,value=on']
# The earlier strict 2D subset: Winston starts, its first full-screen copy is refused.
STRICT = ['cmu-gpu-2d-draw-probe,value=on', 'cmu-gpu-2d-model-probe,value=800', 'cmu-gpu-2d-features-probe,value=512',
          'cmu-gpu-2d-pe20-probe,value=off', 'cmu-gpu-vr-filter-approx,value=on']


def inside(box, x, y, grow=0):
    return box[0] - grow <= x < box[2] + grow and box[1] - grow <= y < box[3] + grow


def expected(x, y):
    """Colour of one page pixel, or None for text."""
    if inside(TEXT, x, y):
        return None
    color = TILE[y // 16 % 2][x // 16 % 2]
    if inside(FRAME, x, y) and not inside(FRAME, x, y, -4):
        return 255, 255, 0
    for box in SOLID.values():
        if inside(box, x, y):
            color = tuple(box[5] * new + (1 - box[5]) * old for new, old in zip(box[4], color))
    if inside(FADE, x, y):
        color = (255 * (1 - (y + .5 - FADE[1]) / (FADE[3] - FADE[1])),) * 3
    return color


def compare(pixels, tolerance=2.5):
    result = {'checked': 0, 'wrong': 0, 'largest': 0, 'first': None, 'text_pixels': 0}
    for y in range(480):
        for x in range(800):
            got, want = pixels[(y * 800 + x) * 3:(y * 800 + x) * 3 + 3], expected(x, y)
            if want is None:
                result['text_pixels'] += min(got) > 250
                continue
            error = max(abs(a - b) for a, b in zip(got, want))
            result['checked'] += 1
            result['largest'] = round(max(result['largest'], error), 2)
            if error > tolerance:
                result['wrong'] += 1
                result['first'] = result['first'] or [x, y, list(got), [round(v, 1) for v in want]]
    # No independent reference for glyph shapes: only that text was drawn.
    result['pass'] = not result['wrong'] and result['text_pixels'] > 300
    return result


def monitor(path, name, /, **arguments):
    """One command through the QEMU monitor protocol."""
    with socket.socket(socket.AF_UNIX) as link:
        link.settimeout(10)
        link.connect(str(path))
        stream = link.makefile('rw')
        stream.readline()
        for command in ({'execute': 'qmp_capabilities'}, {'execute': name, 'arguments': arguments}):
            stream.write(json.dumps(command) + '\n')
            stream.flush()
            while True:
                answer = json.loads(stream.readline())
                if 'error' in answer:
                    raise RuntimeError(answer['error'])
                if 'return' in answer:
                    break
    return answer['return']


def screendump(path, target):
    monitor(path, 'screendump', filename=str(target))


def picture(path):
    if not path.exists():
        return None
    magic, size, _, data = path.read_bytes().split(b'\n', 3)
    return data if magic == b'P6' and size == b'800 480' and len(data) == 800 * 480 * 3 else None


def qemu_command(args, folder, words, console, properties):
    multi = os.environ.get('CMU_MTTCG') == '1'
    timing = (['-accel', 'tcg,thread=multi'] if multi else
              ['-icount', 'shift=3,align=off,sleep=off'])
    disk = getattr(args, 'card', None)
    path = str(disk or args.lab / 'rootfs.ext2').replace(',', ',,')
    options = writable_options(args.qemu, disk) if disk else ',snapshot=on'
    return [str(args.qemu), '-M', 'sabrelite', '-smp', '2', '-m', '1G', '-display', 'none', '-monitor', 'none',
            '-qmp', f'unix:{folder / "qmp"},server,nowait', '-serial', 'null', *console,
            '-nic', 'none', '-kernel', str(args.kernel), '-initrd', str(args.lab / 'initramfs.gz'),
            *timing, '-append',
            'console=ttymxc1,115200 loglevel=4 panic=0 rdinit=/emu-comp-init LD_LIBRARY_PATH=/lib:/ '
            'lpj=8495104' + (' nohz=off' if multi else '') + words,
            # snapshot=on: the image is never changed. Only an add-on lab's own card is.
            '-drive', f'file={path},format=raw,if=none,id=root{options}',
            '-device', 'sd-card,drive=root,bus=/cmu-usdhc3/sd-bus',
            '-device', f'loader,file={args.out / "boot.bin"},addr=0x10001000,cpu-num=0,force-raw=on',
            *(part for item in properties for part in ('-global', 'driver=fsl-imx6,property=' + item)),
            *(part for item in ('enabled', 'peer', *getattr(args, 'vip', ())) for part in ('-global', f'driver=cmu.vip-stub,property={item},value=on'))]


def prepare(args):
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    # Reset stub: add an ATAG_REVISION for the i.MX 6Quad, as the kernel's own
    # chip number is 0 without it and the video sink then selects another layer;
    # r1 = machine type, r2 = ATAGS, jump to the loaded zImage.
    (args.out / 'boot.bin').write_bytes(struct.pack(
        '<20I', 0xe59f2040, 0xe5923000, 0xe3530000, 0x10822103, 0x1afffffb, 0xe28f3014, 0xe89301f0, 0xe88201f0,
        0xe3a00000, 0xe59f1018, 0xe59f2018, 0xe59ff018, 3, 0x54410007, 0x63000, 0, 0, 0xefd, 0x10000100, 0x10010000))


def run(args, name):
    folder = args.out / name
    folder.mkdir()
    serial, log, monitor, shot = (folder / n for n in ('serial', 'device', 'qmp', 'screen.ppm'))
    page = {'hmi': ' cmuemu.page=/jci/gui/index.html cmuemu.wait=25'}.get(name, '')
    command = qemu_command(args, folder, page, ['-serial', 'file:' + str(serial)],
                           OPTIONS + (STRICT if name == 'control' else RASTER))
    started = time.monotonic()
    with log.open('wb') as errors:
        guest = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=errors, stderr=errors)
        try:
            while guest.poll() is None and time.monotonic() - started < args.timeout:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                if 'CMUEMU_LAB_SHOT' in text:
                    screendump(monitor, shot)
                    break
                if 'CMUEMU_LAB_DONE' in text:
                    break
                time.sleep(.2)
        finally:
            guest.terminate()
            guest.wait()
    text, device = (p.read_text(errors='replace') if p.exists() else '' for p in (serial, log))
    pixels = picture(shot)
    return {'seconds': round(time.monotonic() - started, 1), 'pixels': pixels,
            'compositor': 'CMUEMU_COMPOSITOR_ALIVE' in text, 'browser': 'CMUEMU_BROWSER_ALIVE' in text,
            'draws_3d': len(re.findall('GPU0 3D draw:', device)), 'draws_2d': len(re.findall('GPU1 2D raster draw:', device)),
            'colors': len({pixels[i:i + 3] for i in range(0, len(pixels), 3)}) if pixels else 0,
            'stopped': [line for line in device.splitlines() if ' stopped: ' in line and 'CMU VG' not in line]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'lab', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=90)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    prepare(args)
    names = ['page', 'hmi', 'control']
    with ThreadPoolExecutor(len(names)) as pool:
        guests = dict(zip(names, pool.map(lambda n: run(args, n), names)))
    pictures = {name: result.pop('pixels') for name, result in guests.items()}
    for name in ('page', 'hmi'):
        result = guests[name]
        result['pass'] = bool(pictures[name] and result['compositor'] and result['browser'] and
                              not result['stopped'] and result['draws_3d'] and result['draws_2d'])
    page, hmi, control = (guests[n] for n in names)
    page['picture'] = compare(pictures['page']) if pictures['page'] else {'pass': False}
    page['pass'] &= page['picture']['pass']
    # The start page has no fixed reference here: a detailed picture was drawn.
    hmi['pass'] &= hmi['colors'] > 50 and not compare(pictures['hmi'])['pass']
    control['pass'] = bool(control['stopped']) and not control['draws_2d'] and not (pictures['control'] and compare(pictures['control'])['pass'])
    report = {'scope': 'Original kernel, galcore, Winston and Opera on bounded GPU models; not a car or GPU result',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'lab': json.loads((args.lab / 'manifest.json').read_text()), 'guests': guests,
              'pass': all(result['pass'] for result in guests.values())}
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    for name, result in guests.items():
        print(name, 'PASS' if result['pass'] else 'FAIL', {k: v for k, v in result.items() if k != 'pass'})
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
