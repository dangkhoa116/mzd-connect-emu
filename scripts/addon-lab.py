"""An add-on lab around the guest of run-firmware.py: used by check-traffic-alert.py.

A card that keeps its changes, a USB stick, a GPS receiver's serial output and shell
lines for the guest. Linux host only; needs mke2fs, mkfs.vfat and mcopy.
"""
import importlib.util
import math
from pathlib import Path
import select
import socket
import struct
import subprocess
import threading
import time


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


firmware = module('run-firmware')
compositor, Refused = firmware.compositor, firmware.Refused
MIB = 1 << 20
STICK = '/tmp/mnt/sda1'         # where the car has it
METRE = 1 / 111320              # degrees of latitude


def partitions(target, size, parts):
    """A disk of SIZE MiB with PARTS (type, file) one after the other from 1 MiB on."""
    with target.open('xb') as disk:
        disk.truncate(size * MIB)
        table, start = bytearray(512), 1
        for index, (kind, source) in enumerate(parts):
            length = source.stat().st_size // MIB
            struct.pack_into('<B3sB3sII', table, 446 + index * 16, 0, b'\xfe\xff\xff', kind, b'\xfe\xff\xff',
                             start * 2048, length * 2048)
            with source.open('rb') as part:
                disk.seek(start * MIB)
                while block := part.read(MIB):      # holes stay holes
                    disk.seek(MIB, 1) if not any(block) else disk.write(block)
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


def sentence(body):
    value = 0
    for char in body.encode():
        value ^= char
    return f'${body}*{value:02X}\r\n'


def degrees(value, width, signs):
    minutes = round(abs(value) * 60, 4)
    return f'{int(minutes // 60):0{width}d}{minutes % 60:07.4f},{signs[value < 0]}'


class Receiver(threading.Thread):
    """NMEA sentences for a car on a straight road to the east, one fix for each guest second."""

    def __init__(self, folder, latitude, longitude, kmh, epoch, phone=None):
        super().__init__(daemon=True)
        self.paths = folder / 'gps', folder / 'tick'
        self.latitude, self.longitude, self.kmh, self.epoch = latitude, longitude, kmh, epoch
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
        return (sentence(f'GPRMC,{now},A,{place},{self.kmh / 1.852:.2f},90.0,{day},,,A') +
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
            if gps in ready:
                data = gps.recv(4096)
                if not data:
                    return
                self.asked = (self.asked + data)[-4096:]
            if tick in ready:
                data = tick.recv(4096)
                if not data:
                    return
                *lines, text = (text + data).split(b'\n')
                for line in lines:
                    self.second(gps, line)

    def second(self, gps, line):
        try:
            uptime = float(line)
        except ValueError:
            return
        if self.last is not None:
            metres = max(0, uptime - self.last) * self.kmh / 3.6
            self.longitude += metres * METRE / math.cos(math.radians(self.latitude))
        self.last = uptime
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
        self.count, self.folder = 0, folder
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

    def steady(self, name='steady', limit=40):
        """Wait until the screen stands still: two equal pictures one second apart."""
        end, last = time.monotonic() + limit, None
        while time.monotonic() < end:
            pixels = self.picture(name)
            if pixels == last:
                return pixels
            last = pixels
            time.sleep(1)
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
        self.until(f"grep -oE '>>> [A-Za-z.]*' /tmp/syslog.log | tail -1 | grep -q '[.]{name}$'")

    def plug(self):
        """Put the stick in, as a driver does. The car's own USB manager mounts it, read-only."""
        compositor.monitor(self.folder / 'qmp', 'device_add', driver='usb-storage', drive='stick', bus='usb-bus.0', id='plug')
        code, text = self.shell(f'n=0; until grep {STICK} /proc/mounts; do n=$((n+1)); [ $n -gt 40 ] && exit 1; sleep 1; done', 120)
        if code:
            raise Refused(f"The car's USB manager did not mount the stick. See {self.folder}")
        return text
