#!/usr/bin/env python3
"""A control desk for the original system: one web page with the car's screen and what is around the car.

  python3 scripts/desk.py --out DIR --up cmu150_..._mass.up     (first time)
  python3 scripts/desk.py --out DIR                             (later)

DIR is the work folder of run-firmware.py. The page starts and stops the guest, turns the
commander, drives the car on a made-up road, puts a USB stick in, runs shell lines, and plays a
phone and a radio station. DIR/desk/card.img keeps /data and /data_persist from one start to the
next. The page is served to this computer only. See docs/DESK.md.
"""
import argparse
import errno
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import threading
import time
import wave

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('addon_lab', HERE / 'addon-lab.py')
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)
sys.path.insert(0, str(HERE))
from bluetooth_phone import Phone  # noqa: E402
from home_cache import HomeCache  # noqa: E402

firmware, compositor, Refused = addon.firmware, addon.compositor, addon.Refused
PAGE = HERE.parent / 'examples/desk.html'
CAMERA = ['-global', 'driver=fsl-imx6,property=cmu-camera-probe,value=on']
PLACE = 10.7769, 106.7009       # Ho Chi Minh City
STICK_LIMIT = 2048              # MiB
LONGEST = 120                   # seconds of one sound recording
OUTPUT = 60000                  # characters of a command's output that the page keeps
USB_HUB = ('dbus-send --address=unix:path=/tmp/dbus_service_socket --type=signal /com/jci/usbmgr '
           'com.jci.usbmgr.USBHubScheme int32:1')
VIDEOCTRL = 'LD_LIBRARY_PATH=/jci/lib:/usr/lib:/lib /jci/sm/smctl --launch --name jciVideoctrl'


def number(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError('number')
    return float(value)


def host_folder(text):
    folder = host_path(text)
    if not folder.is_absolute() or not folder.is_dir():
        raise Refused('There is no such folder on this computer')
    size = sum(path.stat().st_size for path in folder.rglob('*') if path.is_file()) >> 20
    if not any(folder.iterdir()):
        raise Refused('The folder is empty')
    if size > STICK_LIMIT:
        raise Refused(f'The folder has {size} MB, a stick here holds {STICK_LIMIT} MB at most')
    return folder


def route_points(text):
    """The points of a GPX track or route, or of lines 'latitude,longitude'."""
    points = []
    for tag in re.findall(r'<(?:\w+:)?(?:trkpt|rtept)\s[^>]*>', text) or text.splitlines():
        if tag.startswith('<'):
            found = [re.search(name + r'''\s*=\s*["']([^"']+)["']''', tag) for name in ('lat', 'lon')]
            pair = [each[1] for each in found if each]
        else:
            pair = re.split(r'[,;\t]', tag)[:2]
        try:
            latitude, longitude = map(float, pair)
        except ValueError:
            if points or tag.startswith('<'):
                raise Refused('The route has a line that is not a place') from None
            continue        # headings
        if not (abs(latitude) <= 85 and abs(longitude) <= 179):
            raise Refused('The route has a line that is not a place')
        points.append((latitude, longitude))
    if len(points) < 2:
        raise Refused('The file has no route: GPX, or lines latitude,longitude')
    return points


def host_path(text):
    """A path of this computer; C:\\x is /mnt/c/x in WSL."""
    text = text.strip().strip('"')
    drive = re.fullmatch(r'([A-Za-z]):[\\/](.*)', text)
    return Path(f'/mnt/{drive[1].lower()}/' + drive[2].replace('\\', '/') if drive else text)


def background(line):
    """The guest's line that runs LINE by itself, its output in /tmp/desk.out."""
    quoted = "'" + line.replace("'", "'\\''") + "'"
    return (f'rm -f /tmp/desk.rc; : > /tmp/desk.out; (cd /; sh -c {quoted} > /tmp/desk.out 2>&1 < /dev/null & '
            'echo $! > /tmp/desk.pid; wait $!; echo $? > /tmp/desk.rc) &')


class Car(addon.Lab):
    """The add-on lab's guest, for more than one user: one lock, and answers read from where the question was."""

    def __init__(self, *args, **more):
        self.turn = threading.Lock()
        super().__init__(*args, **more)

    def shell(self, line, limit=60):
        with self.turn:
            self.count += 1
            begin, end = f'CMUEMU_BEGIN {self.count}\n', f'CMUEMU_END {self.count} '
            start, stop, text = self.guest.serial.stat().st_size, time.monotonic() + limit, ''
            self.guest.console.sendall(f'{self.count} {line}\n'.encode())
            while not re.search(re.escape(end) + r'\d+\n', text):
                if time.monotonic() > stop or self.guest.process.poll() is not None or self.guest.stop.is_set():
                    raise Refused('The car does not answer')
                # A key or tap shares this serial port. Release the turn as
                # soon as short background queries finish.
                self.guest.serial_ready.wait(.1)
                self.guest.serial_ready.clear()
                with self.guest.serial.open('rb') as log:
                    log.seek(start)
                    text = log.read().decode(errors='replace').replace('\r', '')
        body, _, code = text.partition(begin)[2].partition(end)
        return int(code.split()[0]), body

    def tell(self, line):
        """A line without waiting for its end: keys and touches."""
        with self.turn:
            self.count += 1
            self.guest.console.sendall(f'{self.count} {line} > /dev/null\n'.encode())

    def ask(self, name, /, **arguments):
        with self.guest.monitor:
            return compositor.monitor(self.folder / 'qmp', name, **arguments)

    def set(self, name, value):
        self.ask('qom-set', path='/machine/soc', property=name, value=value)

    def hud(self):
        with self.guest.monitor:
            return super().hud()


class Desk:
    def __init__(self, args):
        self.disposable = os.getenv('CMU_HOME_CACHE') == '1'
        self.args, self.folder = args, args.work / ('desk-disposable' if self.disposable else 'desk')
        self.card = self.folder / 'card.img'
        self.lock = threading.Lock()        # one change of the guest or the stick at a time
        self.car = self.receiver = self.phone = self.view = None
        self.state, self.note = 'off', ''
        self.driving = {'kmh': 0.0, 'heading': 90.0, 'latitude': PLACE[0], 'longitude': PLACE[1], 'gps': True}
        self.clear()

    def clear(self):
        self.busy, self.stick, self.sticks, self.sign, self.route_name = '', '', 0, None, ''
        self.reverse = self.camera = self.wifi = self.recording = self.card_in = False
        self.job = {'line': '', 'running': False, 'code': None, 'text': '', 'read': 0}

    # --- what the page reads -----------------------------------------------------------------
    def status(self):
        car, phone = self.receiver, self.phone
        kept = (self.folder / 'home/key').is_file() if self.disposable else self.card.is_file()
        return {'state': self.state, 'note': self.note, 'busy': self.busy, 'kept': kept, 'disposable': self.disposable,
                'version': self.args.version, 'stick': self.stick, 'reverse': self.reverse,
                'route': {'file': self.route_name, 'points_left': len(car.route) if car else 0},
                'wifi': self.wifi, 'sound': {'recording': self.recording, 'seconds': round(self.recorded() / addon.RATE, 1)},
                'driving': {'kmh': car.kmh, 'heading': car.heading, 'latitude': round(car.latitude, 6),
                            'longitude': round(car.longitude, 6), 'gps': car.sending} if car else self.driving,
                'hud': self.sign, 'job': {key: self.job[key] for key in ('line', 'running', 'code', 'text')},
                'phone': {'linked': phone.gateway, 'call': phone.call, 'number': phone.confirm,
                          'visible': bool(phone.scan & 2), 'events': phone.events[-8:],
                          'music': phone.music.now() if phone.gateway else None,
                          'reply': phone.messages.reply()} if phone else None}

    def recorded(self):
        try:
            return (self.folder / 'run/guest/sound.raw').stat().st_size
        except OSError:
            return 0

    def sound(self):
        """The last recording as a WAV file."""
        size = self.recorded() // 4 * 4
        if not size:
            return None
        out = io.BytesIO()
        with wave.open(out, 'wb') as file, (self.folder / 'run/guest/sound.raw').open('rb') as raw:
            file.setparams((2, 2, 48000, 0, 'NONE', None))
            file.writeframes(raw.read(size))
        return out.getvalue()

    def set_state(self, state, note=''):
        self.state, self.note = state, note
        if self.view:
            self.view.set_state(state)

    def grab(self):
        if self.disposable and self.state != 'ready':
            return None
        car = self.car
        return car.guest.grab(1) if car else None

    def send(self, line):
        """A line of the live window: key CODE or tap X Y."""
        kind, *numbers = line.split()
        tool = '/tmp/lab/agent-input '
        self.car.tell(tool + 'key ' + numbers[0] if kind == 'key' else
                      f'{tool}pointer -2000 -2000 0; {tool}pointer {numbers[0]} {numbers[1]} 1')

    # --- what the page asks ------------------------------------------------------------------
    def do(self, request):
        name = request.pop('do')
        if name not in ('start', 'stop', 'drive', 'reverse', 'radio', 'phone', 'plug', 'unplug', 'run', 'cancel', 'wifi', 'record', 'route'):
            raise ValueError(name)
        if name == 'drive':
            return self.do_drive(**request)
        if name == 'route':
            try:
                return self.do_route(**request)
            except (Refused, OSError) as reason:
                return str(reason)
        if name == 'start' and self.state != 'off':
            return 'The car is on already'
        if name == 'stop' and self.state not in ('starting', 'ready'):
            return 'The car is not on'
        if name not in ('start', 'stop') and self.state != 'ready':
            return 'Wait until Home is on the screen'
        try:
            return getattr(self, 'do_' + name)(**request)
        except (Refused, RuntimeError, OSError) as reason:
            return str(reason)

    def do_drive(self, **change):
        checks = {'kmh': (0, 250), 'heading': (0, 360), 'latitude': (-85, 85), 'longitude': (-179, 179)}
        for name, value in change.items():
            if name == 'gps':
                if type(value) is not bool:
                    raise ValueError(name)
            else:
                change[name] = number(value, *checks[name])
        self.driving.update(change)
        if set(change) & {'heading', 'latitude', 'longitude'}:
            self.no_route()
        if self.receiver:
            for name, value in change.items():
                setattr(self.receiver, 'sending' if name == 'gps' else name, value)

    def no_route(self):
        self.route_name = ''
        if self.receiver:
            self.receiver.route = []

    def do_route(self, file):
        """Put the car at the start of the route in FILE; '' ends the route where the car is."""
        if type(file) is not str:
            raise ValueError('file')
        if not file.strip():
            return self.no_route()
        if not self.receiver:
            return 'Wait until Home is on the screen'
        path = host_path(file)
        if not path.is_absolute() or not path.is_file():
            return 'There is no such file on this computer'
        if path.stat().st_size > 20 << 20:
            return 'The route file is too big'
        points = route_points(path.read_text(encoding='utf-8', errors='replace'))
        self.receiver.route = []
        self.receiver.latitude, self.receiver.longitude = points[0]
        self.receiver.route, self.route_name = points[1:], file.strip()

    def later(self, words, work, *args):
        """WORK in the background; the page shows WORDS, then the reason if it failed."""
        if not self.lock.acquire(blocking=False):
            return 'Busy with something else, wait a moment'

        def go():
            try:
                self.note = ''
                self.busy = words
                work(*args)
            except (Refused, RuntimeError, OSError) as reason:
                self.note = str(reason)
            finally:
                self.busy = ''
                self.lock.release()
        threading.Thread(target=go, daemon=True).start()
        return None

    def do_start(self, fresh=False):
        if type(fresh) is not bool:
            raise ValueError('fresh')
        self.clear()
        self.set_state('starting')
        reason = self.later('Starting', self.begin, fresh)
        if reason:
            self.set_state('off')
        return reason

    def begin(self, fresh):
        try:
            self.folder.mkdir(mode=0o700, exist_ok=True)
            cache = HomeCache(self.folder, self.args) if self.disposable else None
            restore = False
            lab, made = self.args.lab.name, self.folder / 'card.json'
            if cache:
                self.card.unlink(missing_ok=True)
                restore = cache.prepare(self.card, fresh)
                if not restore:
                    addon.card(self.args.lab, self.folder)
            elif fresh or not self.card.is_file():
                self.card.unlink(missing_ok=True)
                addon.card(self.args.lab, self.folder)
                made.write_text(json.dumps({'lab': lab}) + '\n')
            elif json.loads(made.read_text())['lab'] != lab:
                raise Refused('The saved car is from an older version of this emulator. Start a new car.')
            run = self.folder / 'run'
            shutil.rmtree(run, ignore_errors=True)
            args = argparse.Namespace(**vars(self.args), out=run, card=self.card, vip=('tuner', 'hud'))
            compositor.prepare(args)
            guest, now = run / 'guest', self.driving
            self.phone = Phone(guest / 'bluetooth')
            self.receiver = addon.Receiver(guest, now['latitude'], now['longitude'], now['kmh'], int(time.time()), self.phone)
            self.receiver.heading, self.receiver.sending = now['heading'], now['gps']
            extra = [*CAMERA, '-incoming', 'defer'] if restore else CAMERA
            car = Car(args, guest, ' cmuemu.bluetooth', receiver=self.receiver, extra=extra)
            self.car = car
            if restore:
                cache.restore(car)
            else:
                car.home()
                if cache:
                    cache.save(car, self.card)
            if self.car is not car or self.state == 'stopping':
                return
            self.set_state('ready')
            threading.Thread(target=self.follow, args=(car,), daemon=True).start()
        except (Refused, RuntimeError, OSError, ValueError) as reason:
            if self.state == 'starting':        # else it was stopped
                self.end()
                self.set_state('off', str(reason))

    def follow(self, car):
        """While this guest runs: the head-up display, the command's output, and its end."""
        hub = False
        while self.car is car:
            if car.guest.process.poll() is not None:
                if self.state == 'ready':
                    self.end()
                    self.set_state('off', f'The car stopped by itself. See {car.folder}')
                return
            try:
                self.sign = car.hud()
                if self.recording and self.recorded() >= LONGEST * addon.RATE:
                    self.recording = False
                if self.job['running']:
                    self.output(car)
                if not hub and not car.shell("grep -q 'jciBCA,SM_SVC_CMD_STARTED' /tmp/smevents.log")[0]:
                    # The connection manager waits for the USB hub's kind; QEMU has no such hub (docs/PHONE.md).
                    hub = not car.shell(USB_HUB)[0]
            except (Refused, RuntimeError, OSError, ValueError):
                pass        # stopping, or one missed look
            time.sleep(1)

    def output(self, car):
        at = self.job['read']
        _, text = car.shell(f'cat /tmp/desk.rc 2>/dev/null || echo -; wc -c < /tmp/desk.out; tail -c +{at + 1} /tmp/desk.out | head -c 8000')
        code, size, new = text.split('\n', 2)
        self.job['read'] = at + min(8000, int(size) - at)
        self.job['text'] = (self.job['text'] + new)[-OUTPUT:]
        if code != '-' and self.job['read'] >= int(size):
            self.job.update(code=int(code), running=False)

    def do_stop(self):
        if not self.car:
            return 'Still preparing, try again in a few seconds'
        self.set_state('stopping')
        threading.Thread(target=self.finish, daemon=True).start()

    def finish(self):
        car = self.car
        if car:
            try:
                car.shell('sync', 15)
            except (Refused, OSError):
                pass
        self.end()
        self.set_state('off')

    def end(self):
        car, self.car = self.car, None
        self.receiver = self.phone = self.sign = None
        if car:
            car.guest.stop.set()
            car.guest.close()

    def do_reverse(self, on):
        if type(on) is not bool:
            raise ValueError('on')
        if on and not self.camera:
            return self.later('Turning the reverse camera on', self.shift, on)
        self.car.set('reverse', on)
        self.reverse = on

    def shift(self, on):
        """The first time in reverse: the original camera program must find the camera (docs/CAMERA.md)."""
        self.car.set('camera-signal', True)
        self.car.shell('echo both > /sys/class/gpio/Reverse/edge')
        self.car.shell(VIDEOCTRL)
        self.car.until('[ -s /tmp/buc_installed ]')
        self.car.set('reverse', on)
        self.camera, self.reverse = True, on

    def do_radio(self, event):
        if event not in ('weak', 'traffic', 'traffic-end'):
            raise ValueError(event)
        self.car.set('tuner-event', event)

    def do_phone(self, action, text=''):
        if action not in ('connect', 'ring', 'answer', 'hangup', 'leave', 'play', 'pause', 'next', 'previous', 'message'):
            raise ValueError(action)
        phone = self.phone
        if action in ('play', 'pause', 'next', 'previous'):
            if not phone.music.media:
                return 'The car has not opened the music link yet'
            return phone.play(action == 'play') if action in ('play', 'pause') else phone.skip(1 if action == 'next' else -1)
        if action == 'message':
            if type(text) is not str or not 0 < len(text.strip()) <= 160 or not text.isprintable():
                return 'A message is one line of at most 160 characters'
            if not phone.reporter or not phone.messages.wanted:
                return 'The car does not listen for messages yet'
            phone.message(text.strip())
            return None
        if action == 'connect' and not phone.scan & 2:
            return 'First open Communication on the car and choose Add New Device'
        if action == 'ring':
            if not phone.gateway or phone.call:
                return 'The phone is not connected, or a call is on'
            threading.Thread(target=phone.ring, daemon=True).start()
        else:
            {'connect': phone.connect, 'answer': phone.pick_up, 'hangup': phone.hang_up, 'leave': phone.leave}[action]()

    def do_plug(self, folder):
        if self.stick:
            return 'Pull out the stick that is in first'
        return self.later('Putting the stick in', self.plug, host_folder(folder), folder.strip())

    def plug(self, folder, name):
        self.sticks += 1
        place = self.folder / 'run' / f'stick-{self.sticks}'
        place.mkdir()
        image = addon.stick(folder, place)
        self.car.ask('blockdev-add', driver='raw', file={'driver': 'file', 'filename': str(image)}, **{'node-name': place.name})
        self.car.ask('device_add', driver='usb-storage', drive=place.name, bus='usb-bus.0', id='plug')
        self.stick = name
        code, _ = self.car.shell(f'n=0; until grep -q {addon.STICK} /proc/mounts; do n=$((n+1)); [ $n -gt 60 ] && exit 1; sleep 1; done', 240)
        if code:
            raise Refused('The stick is in, but the car did not take it. Pull it out and try again.')

    def do_unplug(self):
        if not self.stick:
            return 'There is no stick in'
        return self.later('Pulling the stick out', self.unplug)

    def unplug(self):
        self.car.ask('device_del', id='plug')
        self.stick = ''
        self.car.shell(f'n=0; while grep -q {addon.STICK} /proc/mounts && [ $n -lt 30 ]; do n=$((n+1)); sleep 1; done', 120)
        name = f'stick-{self.sticks}'
        for _ in range(20):     # the guest lets go of it a moment later
            try:
                self.car.ask('blockdev-del', **{'node-name': name})
                break
            except RuntimeError:
                time.sleep(.5)
        shutil.rmtree(self.folder / 'run' / name, ignore_errors=True)

    def do_wifi(self, on):
        if type(on) is not bool:
            raise ValueError('on')
        if self.recording:
            return 'Stop the recording first'
        return self.later('Changing the network', self.connect, on)

    def connect(self, on):
        self.wifi = self.card_in = False
        self.car.network(internet=True) if on else self.car.no_network()
        self.card_in = self.wifi = on

    def do_record(self, on):
        if type(on) is not bool:
            raise ValueError('on')
        if on == self.recording:
            return 'It is recording already' if on else 'Nothing is being recorded'
        return self.later('Starting the recording' if on else 'Ending the recording', self.record, on)

    def record(self, on):
        if on:
            if not self.card_in:
                self.car.network()
                self.card_in = True
            self.car.record(LONGEST)
        else:
            self.car.shell('kill $(cat /tmp/sound.pid); sleep 1')
        self.recording = on

    def do_run(self, line):
        if type(line) is not str or not line.strip() or not line.isprintable() or len(line.encode()) > 1000:
            raise ValueError('line')
        if self.job['running']:
            return 'The last command is still running'
        code, text = self.car.shell(background(line))
        if code:
            return text or 'It could not be started'
        self.job = {'line': line, 'running': True, 'code': None, 'text': '', 'read': 0}

    def do_cancel(self):
        """End the command and what it started itself."""
        if self.job['running']:
            self.car.shell('p=$(cat /tmp/desk.pid); for s in /proc/[0-9]*/stat; do set -- $(cat $s 2>/dev/null); '
                           '[ "$4" = "$p" ] && kill $1; done; kill $p 2>/dev/null')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True, help='Work folder, as for run-firmware.py; on a Linux file system')
    parser.add_argument('--up', type=Path, help='Firmware update file; only needed the first time')
    parser.add_argument('--qemu', type=Path, default=Path(os.environ.get('CMU_QEMU_BUILD', HERE.parent / 'local/qemu-build')) /
                        'qemu-system-arm')
    parser.add_argument('--port', type=int, default=8796)
    parser.add_argument('--no-browser', action='store_true', help='Only print the address')
    args = parser.parse_args()
    try:
        if not args.qemu.is_file():
            raise Refused(f'No QEMU at {args.qemu}. Run scripts/build-qemu.sh or give --qemu.')
        for name in ('mke2fs', 'debugfs', 'arm-linux-gnueabi-gcc', 'mkfs.vfat', 'mcopy'):
            if not shutil.which(name, path=os.environ['PATH'] + ':/sbin:/usr/sbin'):
                raise Refused(f'{name} is not installed')
        args.work = args.out.resolve()
        state = args.work / 'firmware/firmware.json'
        if args.up:
            args.work.mkdir(parents=True, exist_ok=True)
            unpacked, known = firmware.unpack(args.up, args.work)
        elif state.is_file():
            unpacked, known = state.parent, json.loads(state.read_text())
        else:
            raise Refused(f'No firmware in {args.work} yet. Give --up FILE.up once.')
        args.lab, args.kernel, args.version = firmware.build(unpacked, args.work), unpacked / 'boot/zImage', known['version']
        del args.out
        desk = Desk(args)
        desk.view = firmware.window.Window(args.port, desk.grab, desk.send, idle=None, page=PAGE, desk=desk)
    except (Refused, OSError, ValueError) as reason:
        used = getattr(reason, 'errno', None) == errno.EADDRINUSE
        print(f'STOPPED: {reason}' + f'. The desk may be open already: http://localhost:{args.port}/' * used)
        return 1
    desk.set_state('off')
    opened = not args.no_browser and desk.view.open('1320,900')
    print(('Window opened: ' if opened else 'Open this address in a browser: ') + desk.view.url + '\nCtrl+C here ends it.', flush=True)
    for name in (signal.SIGTERM, signal.SIGHUP):      # its terminal was closed: the card is still written
        signal.signal(name, signal.default_int_handler)
    try:
        while not desk.view.stop.wait(1):
            pass
    except KeyboardInterrupt:
        pass
    if desk.car:
        desk.set_state('stopping')
        desk.finish()
    desk.view.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
