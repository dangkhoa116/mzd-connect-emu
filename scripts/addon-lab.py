"""An add-on lab around the guest of run-firmware.py: used by check-traffic-alert.py.

A card that keeps its changes, a USB stick, a GPS receiver's serial output, shell
lines for the guest, the sound at the end of its card and the frames for the head-up display. Linux host only; needs mke2fs, mkfs.vfat and mcopy.
"""
from array import array
import functools
import importlib.util
import math
from operator import mul
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import threading
import time
import wave


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from native_mcp.hud import HudReceiver  # noqa: E402

firmware = module('run-firmware')
compositor, Refused = firmware.compositor, firmware.Refused
MIB = 1 << 20
STICK = '/tmp/mnt/sda1'         # where the car has it
METRE = 1 / 111320              # degrees of latitude
RECORDER = '10.0.2.100', 7777   # QEMU's own network: what is sent here ends in sound.raw
RATE = 48000 * 4                # its bytes a second


def partitions(target, size, parts):
    """A disk of SIZE MiB with PARTS (type, file) one after the other from 1 MiB on."""
    with target.open('xb') as disk:
        disk.truncate(size * MIB)
        table, start = bytearray(512), 1
        empty = bytes(MIB)
        for index, (kind, source) in enumerate(parts):
            length = source.stat().st_size // MIB
            struct.pack_into('<B3sB3sII', table, 446 + index * 16, 0, b'\xfe\xff\xff', kind, b'\xfe\xff\xff',
                             start * 2048, length * 2048)
            with source.open('rb') as part:
                disk.seek(start * MIB)
                while block := part.read(MIB):      # holes stay holes
                    if block == empty:
                        disk.seek(MIB, 1)
                    else:
                        disk.write(block)
            start += length
        if start > size:
            raise ValueError('The partitions do not fit')
        table[510:] = b'\x55\xaa'
        disk.seek(0)
        disk.write(table)


def card(lab, folder):
    """The lab's root file system with an empty /data_persist and /data, for this guest to change."""
    parts = [(0x83, lab / 'rootfs.ext2')]
    for name, size in ('data_persist', 512), ('data', 64):
        image = folder / (name + '.ext2')
        with image.open('xb') as handle:
            handle.truncate(size * MIB)
        firmware.tool('mke2fs', '-q', '-F', '-t', 'ext2', '-b', '4096', '-I', '128', '-O',
                      'filetype,sparse_super,large_file', image)
        parts.append((0x83, image))
    target = folder / 'card.img'
    partitions(target, 2048, parts)     # an SD card's size must be a power of two
    for _, image in parts[1:]:
        image.unlink()
    return target


def stick(content, folder):
    """A FAT32 stick with the files of the folder CONTENT."""
    size = 64 + 2 * sum(path.stat().st_size for path in content.rglob('*') if path.is_file()) // MIB
    image, target = folder / 'stick.vfat', folder / 'stick.img'
    with image.open('xb') as handle:
        handle.truncate(size * MIB)
    firmware.tool('mkfs.vfat', '-F', '32', '-n', 'STICK', image)
    firmware.tool('mcopy', '-s', '-m', '-i', image, *sorted(content.iterdir()), '::/')
    partitions(target, size + 1, [(0x0c, image)])
    image.unlink()
    return target


def kept(card, name, target):
    """Copy the file NAME of a stopped guest's /data_persist from its CARD."""
    part = target.with_suffix('.ext2')
    with card.open('rb') as disk, part.open('xb') as out:
        disk.seek(446 + 16 + 8)
        start, count = struct.unpack('<II', disk.read(8))
        disk.seek(start * 512)
        for _ in range(count // 2048):
            block = disk.read(MIB)
            out.seek(MIB, 1) if not any(block) else out.write(block)
        out.truncate(count * 512)
    firmware.tool('debugfs', '-R', f'dump /{name} {target}', part)
    part.unlink()
    return target


def sides(recording):
    """Left and right of a 48 kHz stereo recording, also of one that was cut off."""
    raw = recording.read_bytes()[44:]
    data = array('h', raw[:len(raw) // 4 * 4])
    return data[::2], data[1::2]


def heard(recording, clip):
    """Is CLIP (mono) in RECORDING (48 kHz stereo)? Every loud tenth of a second is looked for near its place.

    It must start after a tenth of a second of silence on the left. Returns the loudest value of
    each side, and for the left side the share of the clip's pieces found (correlation above .97),
    their level against the clip, how far apart in seconds they were moved (a gap or a dropped
    piece shows there), and from when to when the clip was heard.
    """
    left, right = sides(recording)
    result = {'loudest': [max(map(abs, side), default=0) for side in (left, right)], 'found': 0}
    if result['loudest'][0] < 100:
        return result
    with wave.open(str(clip)) as handle:
        rate, source = handle.getframerate(), array('h', handle.readframes(handle.getnframes()))
    sound = []
    for i in range((len(source) - 1) * 48000 // rate):
        whole, part = divmod(i * rate, 48000)
        sound.append(source[whole] + (source[whole + 1] - source[whole]) * part / 48000)
    size = 4800

    def match(piece, power, at):
        there = left[at:at + size]
        if at < 0 or len(there) < size:
            return 0, 0
        both = sum(map(mul, there, piece))
        return both / math.sqrt((sum(map(mul, there, there)) or 1) * power), both / power
    onsets, quiet = [], 0
    for i, value in enumerate(left):
        if abs(value) > 60:
            if quiet >= size:
                onsets.append(i)
            quiet = 0
        else:
            quiet += 1
    ahead = next(i for i, value in enumerate(sound) if abs(value) > 200)
    lag, moved, levels, pieces = None, [], [], 0
    for first in range(0, len(sound) - size, size):
        piece = sound[first:first + size]
        power = sum(map(mul, piece, piece))
        if power < size * 500 ** 2:
            continue
        pieces += 1
        near = lag
        if lag is None:     # the first loud piece: coarse, then fine
            if pieces > 1 or not onsets:
                break
            near = max((x for start in onsets for x in range(start - ahead - 2400, start - ahead + 2400, 4)),
                       key=lambda x: match(piece, power, x + first)[0])
        best = max(range(near - 24, near + 25), key=lambda x: match(piece, power, x + first)[0])
        same, level = match(piece, power, best + first)
        if same > .97:
            lag = best
            moved.append(best)
            levels.append(level)
    if moved:
        result.update(found=round(len(moved) / pieces, 2), level=[round(min(levels), 3), round(max(levels), 3)],
                      moved=round((max(moved) - min(moved)) / 48000, 4),
                      at=[round(moved[0] / 48000, 2), round((moved[-1] + len(sound)) / 48000, 2)])
    return result


def sentence(body):
    value = 0
    for char in body.encode():
        value ^= char
    return f'${body}*{value:02X}\r\n'


def degrees(value, width, signs):
    minutes = round(abs(value) * 60, 4)
    return f'{int(minutes // 60):0{width}d}{minutes % 60:07.4f},{signs[value < 0]}'


class Receiver(threading.Thread):
    """NMEA sentences for a car on a straight road, to the east at first, one fix for each guest second.

    With a ROUTE, a list of (latitude, longitude), it drives from point to point and stops at the last."""

    def __init__(self, folder, latitude, longitude, kmh, epoch, phone=None):
        super().__init__(daemon=True)
        self.paths = folder / 'gps', folder / 'tick'
        self.latitude, self.longitude, self.kmh, self.epoch = latitude, longitude, kmh, epoch
        self.heading, self.route = 90.0, []
        self.sending, self.sent, self.last = True, 0, None
        self.phone = phone      # a bluetooth_phone.Phone
        self.asked = b''        # what the guest wrote to the chip

    def options(self):
        """UART 3 is the receiver's port, UART 4 is the Bluetooth chip's, UART 5 carries the guest's seconds."""
        gps, tick = self.paths
        return ['-chardev', f'socket,id=gps,path={gps},server=on,wait=off', '-serial', 'chardev:gps',
                *(self.phone.options() if self.phone else ['-serial', 'null']),
                '-chardev', f'socket,id=tick,path={tick},server=on,wait=off', '-serial', 'chardev:tick']

    def fix(self, uptime):
        clock = time.gmtime(self.epoch + int(uptime))
        now, day = time.strftime('%H%M%S.000', clock), time.strftime('%d%m%y', clock)
        place = degrees(self.latitude, 2, 'NS') + ',' + degrees(self.longitude, 3, 'EW')
        return (sentence(f'GPRMC,{now},A,{place},{self.kmh / 1.852:.2f},{self.heading:.1f},{day},,,A') +
                sentence(f'GPGGA,{now},{place},1,09,0.9,12.0,M,0.0,M,,') +
                sentence('GPGSA,A,3,02,05,07,09,12,15,18,21,24,,,,1.6,0.9,1.3'))

    def run(self):
        if self.phone:
            self.phone.start()
        links = []
        for path in self.paths:
            while not path.exists():
                time.sleep(.1)
            links.append(socket.socket(socket.AF_UNIX))
            links[-1].connect(str(path))
        gps, tick = links
        gps.setblocking(False)
        text = b''
        while True:
            # QEMU stops as a whole while a port's reader is behind, so read both at once.
            ready, _, _ = select.select(links, [], [])
            try:
                asked, ticks = (link.recv(4096) if link in ready else None for link in links)
            except ConnectionResetError:    # QEMU was stopped with something unread
                return
            if gps in ready:
                data = asked
                if not data:
                    return
                self.asked = (self.asked + data)[-4096:]
            if tick in ready:
                data = ticks
                if not data:
                    return
                *lines, text = (text + data).split(b'\n')
                for line in lines:
                    self.second(gps, line)

    def move(self, metres):
        route, narrow = self.route, math.cos(math.radians(self.latitude))
        while route and metres > 0:
            north, east = route[0][0] - self.latitude, (route[0][1] - self.longitude) * narrow
            left = math.hypot(north, east) / METRE
            if left > .01:
                self.heading = math.degrees(math.atan2(east, north)) % 360
            if left > metres:
                break
            self.latitude, self.longitude = route.pop(0)
            metres -= left
            if not route:
                self.kmh = metres = 0.0
        way = math.radians(self.heading)
        self.longitude += math.sin(way) * metres * METRE / narrow
        if self.heading % 180 != 90:
            self.latitude += math.cos(way) * metres * METRE

    def second(self, gps, line):
        try:
            uptime = float(line)
        except ValueError:
            return
        if self.last is not None:
            self.move(max(0, uptime - self.last) * self.kmh / 3.6)
        self.last = uptime
        if self.phone:
            self.phone.second(uptime)
        if self.sending:
            try:
                gps.sendall(self.fix(uptime).encode())
                self.sent += 1
            except BlockingIOError:     # nobody reads the port yet
                pass


class Lab:
    """One guest with shell lines. ARGS as for run-firmware.py, with args.card."""

    def __init__(self, args, folder, words='', stick=None, receiver=None, extra=()):
        folder.mkdir()
        extra = [*extra, *(receiver.options() if receiver else [])]
        if stick:
            extra += ['-drive', f'file={stick},format=raw,if=none,id=stick']
        self.guest = firmware.Guest(args, folder, ' cmuemu.addon cmuemu.shell' + words, extra)
        self.count, self.cards, self.folder = 0, 0, folder
        self.guest.connect()
        if receiver:
            receiver.start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.guest.close()

    def home(self, limit=300):
        if self.guest.wait(['CMUEMU_LAB_SHOT', 'CMUEMU_CONTEXT_MISSING'], limit) != 'CMUEMU_LAB_SHOT':
            raise Refused(f'Home did not appear. See {self.folder}')
        self.guest.console.sendall(b'\n')

    def picture(self, name):
        """The screen now as 800x480 RGB, also kept as NAME.png."""
        raw = self.folder / 'grab.ppm'
        compositor.screendump(self.folder / 'qmp', raw)
        self.pixels = compositor.picture(raw)
        if not self.pixels:
            raise Refused(f'No picture {name}. See {self.folder}')
        (self.folder / (name + '.png')).write_bytes(firmware.png(raw))
        return self.pixels

    def steady(self, name='steady', limit=40, gap=1):
        """Wait until the screen stands still: two equal pictures GAP seconds apart."""
        end, last = time.monotonic() + limit, None
        while time.monotonic() < end:
            pixels = self.picture(name)
            if pixels == last:
                return pixels
            last = pixels
            time.sleep(gap)
        raise Refused(f'The screen never stood still. See {self.folder}')

    def shell(self, line, limit=60):
        """(exit code, output) of one line in the guest."""
        self.count += 1
        end = f'CMUEMU_END {self.count} '
        self.guest.console.sendall(f'{self.count} {line}\n'.encode())
        if not self.guest.wait([end], limit):
            raise Refused(f'No answer to: {line}. See {self.folder}')
        time.sleep(.1)
        text = self.guest.text().replace('\r', '')
        body, _, code = text.partition(f'CMUEMU_BEGIN {self.count}\n')[2].partition(end)
        return int(code.split()[0]), body

    def keys(self, *codes):
        code, text = self.shell('for k in ' + ' '.join(map(str, codes)) + '; do /tmp/lab/agent-input key $k || exit 1; sleep 1; done')
        if code:
            raise Refused(text)

    def until(self, line, seconds=60):
        """Wait for the car's own programs: LINE is a shell test that must become true."""
        code, _ = self.shell(f'n=0; until {line}; do n=$((n+1)); [ $n -gt {seconds} ] && exit 1; sleep 1; done', 4 * seconds)
        if code:
            self.picture('refused')
            (self.folder / 'refused.log').write_text(self.shell('grep -vE "SYSTEM,|VideoSignalEventWatcher" /tmp/syslog.log | tail -2000', 60)[1])
            raise Refused(f'Never true: {line}. See {self.folder}')

    def shown(self, name):
        """Wait until NAME is the newest screen in the original page's log."""
        # After the first look only what is new in the log: searching all of it each second starves the car.
        log = '/tmp/syslog.log'
        self.until(f"e=$(wc -c < {log}); [ $e -ge ${{s:-0}} ] || s=0; "
                   f"q=$(tail -c +$((${{s:-0}}+1)) {log} | grep -oE '>>> [A-Za-z.]*' | tail -1); [ -z \"$q\" ] || p=$q; "
                   f"s=$((e-300)); [ $s -gt 0 ] || s=0; [ \"${{p##*.}}\" = {name} ]")

    def hud(self):
        """What the head-up display shows now, from the frames the original services sent (cmu.vip-stub.hud)."""
        receiver = HudReceiver()
        for number, (ms, data) in self.hud_frames().items():
            receiver.feed({'sequence': number, 'ms': ms, 'id': 0x145, 'payload': list(data)})
        return receiver.current

    def hud_frames(self):
        """The last 128 frames for the head-up display: {number: (guest ms, bytes)}."""
        text = compositor.monitor(self.folder / 'qmp', 'qom-get', path='/machine/soc', property='hud-log')
        return {int(number): (int(ms), bytes.fromhex(data)) for number, ms, data in map(str.split, text.splitlines())}

    def guide(self, *words, limit=120):
        """A second sender for the HUD: src/lab-hud-guide.c with WORDS. Returns all frames from its start to 4 s after its end."""
        first, frames = max(self.hud_frames(), default=0) + 1, {}
        self.shell('rm -f /tmp/guide.log; (LD_LIBRARY_PATH=/jci/lib:/usr/lib:/lib DBUS_SYSTEM_BUS_ADDRESS='
                   f'unix:path=/tmp/dbus_service_socket /tmp/lab/hud-guide {" ".join(map(str, words))}; echo end $?) > /tmp/guide.log 2>&1 &')
        end, done = time.monotonic() + limit, 0
        while not done or time.monotonic() < done + 4:
            if time.monotonic() > end:
                raise Refused(f'The second sender did not end. See {self.folder}')
            time.sleep(1.5)
            frames.update(self.hud_frames())
            if not done and 'end ' in self.shell('tail -n 1 /tmp/guide.log')[1]:
                done = time.monotonic()
        if 'end 0' not in self.shell('cat /tmp/guide.log')[1]:
            raise Refused(f'The second sender failed. See {self.folder}')
        numbers = sorted(number for number in frames if number >= first)
        if numbers and numbers != list(range(first, numbers[-1] + 1)):
            raise Refused('Frames for the HUD were lost between two readings')
        return [frames[number] for number in numbers]

    def network(self, internet=False):
        """A network card for the guest: wlan0 with this computer's own access, or lab0, which reaches only the recorder."""
        monitor, sound = functools.partial(compositor.monitor, self.folder / 'qmp'), self.folder / 'sound.raw'
        self.no_network()
        self.cards += 1         # QEMU keeps the last card's way to the file, so each one gets its own
        monitor('chardev-add', id=f'sound{self.cards}', backend={'type': 'file', 'data': {'out': str(sound), 'append': True}})
        monitor('netdev_add', type='user', id='net', restrict=not internet, guestfwd=[{'str': f'tcp:{RECORDER[0]}:{RECORDER[1]}-chardev:sound{self.cards}'}])
        monitor('device_add', driver='usb-net', netdev='net', bus='usb-bus.1', id='netcard', mac='02:00:00:00:00:01')
        name, modules = 'wlan0' if internet else 'lab0', '/lib/modules/3.0.35/kernel/drivers/net/usb'
        code, text = self.shell(f'for m in usbnet cdc_ether; do grep -q "^$m " /proc/modules || insmod {modules}/$m.ko; done; '
                                'n=0; until [ -e /sys/class/net/usb0 ]; do n=$((n+1)); [ $n -gt 15 ] && exit 1; sleep 1; done; '
                                f'ip link set usb0 name {name} && ' +
                                (f'udhcpc -i {name} -n -q -t 5 && echo nameserver 10.0.2.3 > /tmp/resolv.conf' if internet else
                                 f'ifconfig {name} 10.0.2.15 netmask 255.255.255.0'), 120)
        if code:
            raise Refused(f'The car did not take the network card. See {self.folder}')
        return text

    def no_network(self):
        try:
            compositor.monitor(self.folder / 'qmp', 'device_del', id='netcard')
        except RuntimeError:
            return      # none in
        self.shell('n=0; while [ -e /sys/class/net/wlan0 -o -e /sys/class/net/lab0 ] && [ $n -lt 15 ]; do n=$((n+1)); sleep 1; done')
        compositor.monitor(self.folder / 'qmp', 'netdev_del', id='net')

    def record(self, seconds):
        """Record what leaves the car's sound card into sound.raw (RATE bytes a second), from now on. Needs a network card."""
        (self.folder / 'sound.raw').write_bytes(b'')
        code, text = self.shell(f'{{ arecord -q -D hw:0,1 -t raw -f S16_LE -r 48000 -c 2 -d {seconds} 2> /tmp/sound.log & echo $! > /tmp/sound.pid; wait; }} '
                                f'| nc {RECORDER[0]} {RECORDER[1]} > /dev/null 2>&1 & sleep 1; cat /tmp/sound.log; kill -0 $(cat /tmp/sound.pid)')
        if code:
            raise Refused(f'The sound card gave nothing to record: {text.strip()[-200:]}')

    def plug(self):
        """Put the stick in, as a driver does. The car's own USB manager mounts it, read-only."""
        compositor.monitor(self.folder / 'qmp', 'device_add', driver='usb-storage', drive='stick', bus='usb-bus.0', id='plug')
        code, text = self.shell(f'n=0; until grep {STICK} /proc/mounts; do n=$((n+1)); [ $n -gt 40 ] && exit 1; sleep 1; done', 120)
        if code:
            raise Refused(f"The car's USB manager did not mount the stick. See {self.folder}")
        return text
