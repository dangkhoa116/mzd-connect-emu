#!/usr/bin/env python3
"""A Bluetooth controller and one made-up phone behind the car's Bluetooth serial port.

The car's own daemon (bds) talks H4 HCI to the socket. Everything on the other side is
here: controller answers, pairing by number, L2CAP, SDP, RFCOMM, a hands-free gateway, a
phone book, music (bluetooth_music.py) and messages (bluetooth_messages.py). There is no radio,
no cryptography (the link key is made up) and no voice in a call.
What is not understood is refused and listed in `refused`; payloads are never logged.
"""
import queue
import select
import socket
import struct
import threading
import time

from bluetooth_messages import NEWS, SERVER, Messages, fields
from bluetooth_music import Music

CAR, PHONE = bytes.fromhex('0a0b0c0d0e0f'), bytes.fromhex('112233445566')      # little-endian
NAME, NUMBER, KEY = 'LAB PHONE', 246810, bytes(range(16))
HANDLE, SCO = 0x01, 0x02
CONTACTS = [('Lab', 'Alice', '0900000001'), ('Lab', 'Binh', '0900000002'), ('Test', 'Garage', '0900000003')]
FEATURES = bytes.fromhex('fffe2dfe9bff7983')     # classic only, with secure simple pairing
HFP_AG, PBAP_PSE, MAP_MSE = 1, 2, 3              # RFCOMM channels
PHONE_BOOK = bytes.fromhex('796135f0f0c511d809660800200c9a66')      # OBEX target
MTU = 672
AIR = .25                                        # seconds; the guest runs at about half the car's speed


def crc(data):
    """RFCOMM's frame check."""
    value = 0xff
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ (0xe0 if value & 1 else 0)
    return 0xff - value


# SDP data elements.
def uint(value, size=2):
    return bytes([0x08 + {1: 0, 2: 1, 4: 2}[size]]) + value.to_bytes(size, 'big')


def uuid(value):
    return b'\x19' + value.to_bytes(2, 'big')


def text(value):
    return bytes([0x25, len(value)]) + value.encode()


def seq(*items):
    body = b''.join(items)
    return (bytes([0x35, len(body)]) if len(body) < 256 else b'\x36' + len(body).to_bytes(2, 'big')) + body


def element(data, at=0):
    """(kind, value, next) of one data element; a sequence's value is its list."""
    kind, size = data[at] >> 3, data[at] & 7
    at += 1
    if size < 5:
        length = 0 if kind == 0 else 1 << size
    else:
        wide = 1 << (size - 5)
        length = int.from_bytes(data[at:at + wide], 'big')
        at += wide
    body = data[at:at + length]
    if len(body) != length:
        raise ValueError('short SDP element')
    if kind in (6, 7):
        value, inner = [], 0
        while inner < length:
            _, item, inner = element(body, inner)
            value.append(item)
    elif kind == 3 and length == 16 and body[4:] == bytes.fromhex('00001000800000805f9b34fb'):
        value = int.from_bytes(body[:4], 'big')
    elif kind in (1, 3) and length <= 4:
        value = int.from_bytes(body, 'big')
        if kind == 1 and length == 4:
            value = (value >> 16, value & 0xffff)       # an attribute range
    else:
        value = body
    return kind, value, at + length


def service(handle, classes, channel, profile, version, name, extra=None, obex=False, protocols=None):
    protocols = protocols or [seq(uuid(0x0100)), seq(uuid(3), uint(channel, 1))] + ([seq(uuid(8))] if obex else [])
    return {0: uint(handle, 4), 1: seq(*map(uuid, classes)), 4: seq(*protocols), 5: seq(uuid(0x1002)),
            9: seq(seq(uuid(profile), uint(version))), 0x100: text(name), **(extra or {})}


RECORDS = [
    service(0x10001, [0x111f, 0x1203], HFP_AG, 0x111e, 0x0106, 'Voice Gateway', {0x301: uint(1, 1), 0x311: uint(0x21)}),
    service(0x10002, [0x112f], PBAP_PSE, 0x1130, 0x0101, 'Phonebook', {0x314: uint(1, 1)}, obex=True),
    service(0x10003, [0x110a], 0, 0x110d, 0x0102, 'Music', {0x311: uint(1)},
            protocols=[seq(uuid(0x0100), uint(0x19)), seq(uuid(0x19), uint(0x0102))]),
    service(0x10004, [0x110c], 0, 0x110e, 0x0103, 'Remote Control', {0x311: uint(1)},
            protocols=[seq(uuid(0x0100), uint(0x17)), seq(uuid(0x17), uint(0x0102))]),
    service(0x10005, [0x1132], MAP_MSE, 0x1134, 0x0100, 'SMS', {0x315: uint(0, 1), 0x316: uint(2, 1)}, obex=True),
]


def uuids(record):
    found = set()

    def walk(value):
        for item in value if isinstance(value, list) else [value]:
            walk(item) if isinstance(item, list) else found.add(item)
    for number in (1, 4, 5, 9):
        walk(element(record[number])[1])
    return found


def vcard(last, first, number, call=None):
    return (f'BEGIN:VCARD\r\nVERSION:2.1\r\nN:{last};{first}\r\nFN:{first} {last}\r\nTEL;CELL:{number}\r\n' +
            (f'X-IRMC-CALL-DATETIME;{call}:20261224T080000\r\n' if call else '') + 'END:VCARD\r\n')


class Channel:
    """One L2CAP channel. `data` takes a whole packet from the car."""

    def __init__(self, phone, psm, ours, theirs):
        self.phone, self.psm, self.ours, self.theirs, self.mtu = phone, psm, ours, theirs, MTU
        self.ready, self.asks = False, b''      # ASKS: the phone opened it, to send this

    def send(self, data):
        self.phone.l2cap(self.theirs, data)


class PhoneBook:
    """What the car reads over OBEX. `get` gives (body, application parameters), or None to refuse."""

    def __init__(self, phone):
        self.phone = phone

    def path(self, up, name):
        return True

    def put(self, kind, name, values, body):
        return None

    @staticmethod
    def folder(name):
        name = name.strip('/').removesuffix('.vcf')
        if name in ('telecom/pb', 'pb'):
            return [vcard('', 'Lab phone', '0900000000')] + [vcard(*c) for c in CONTACTS]
        kinds = {'ich': 'RECEIVED', 'och': 'DIALED', 'mch': 'MISSED', 'cch': 'RECEIVED'}
        kind = kinds.get(name.removeprefix('telecom/'))
        return [vcard(*CONTACTS[0], kind)] if kind else None

    def get(self, kind, name, values):
        cards = self.folder(name) if kind == 'x-bt/phonebook' else None
        if cards is None:
            return None
        count, start = (int.from_bytes(values.get(tag, usual), 'big') for tag, usual in ((4, b'\xff\xff'), (5, b'\0')))
        extra = b'\x09\1\0' if name.removesuffix('.vcf').endswith('mch') else b''       # no new missed calls
        if not count:
            return b'', b'\x08\2' + struct.pack('>H', len(cards)) + extra
        self.phone.note('phone book', name, 'sent')
        return ''.join(cards[start:start + count]).encode(), extra


def header(kind, value):
    return bytes([kind]) + struct.pack('>H', 3 + len(value)) + value


def headers(body):
    """{kind: value} of an OBEX packet."""
    found, at = {}, 0
    while at < len(body):
        kind = body[at]
        length = {2: 2, 3: 5}.get(kind >> 6) or struct.unpack_from('>H', body, at + 1)[0]
        if length < 2:
            break
        found[kind] = body[at + (3 if kind < 0x80 else 1):at + length]
        at += length
    return found


class Obex:
    """The server's end of one OBEX link. SHELF answers get, put and path."""
    ROOM = 1024

    def __init__(self, phone, dlci, target, shelf, name):
        self.phone, self.dlci, self.target, self.shelf, self.name = phone, dlci, target, shelf, name
        self.buffer = self.rest = self.body = b''
        self.size, self.asked = self.ROOM, {}
        self.getting = False

    def feed(self, data):
        self.buffer += data
        while len(self.buffer) >= 3 and len(self.buffer) >= struct.unpack_from('>H', self.buffer, 1)[0]:
            size = max(3, struct.unpack_from('>H', self.buffer, 1)[0])
            packet, self.buffer = self.buffer[:size], self.buffer[size:]
            self.request(packet[0], packet[3:])

    def answer(self, reply, extra=b''):
        self.phone.send(self.dlci, struct.pack('>BH', reply, 3 + len(extra)) + extra)

    def refuse(self, code, *words):
        self.phone.refuse(self.name, *words)
        self.asked, self.body = {}, b''
        self.answer(code)

    def request(self, code, body):
        flags = 0
        if code == 0x80:
            self.size, body = max(255, struct.unpack_from('>H', body, 2)[0]), body[4:]
        elif code == 0x85:
            flags, body = body[0], body[2:]
        given = headers(body)
        name = given.get(1, b'').decode('utf-16-be', 'replace').rstrip('\0')
        if code == 0x80:
            if given.get(0x46) != self.target:
                self.phone.refuse('OBEX target')
                return self.answer(0xc4, b'\x10\0' + struct.pack('>H', self.ROOM))
            self.phone.note(self.name, 'open')
            self.answer(0xa0, b'\x10\0' + struct.pack('>H', self.ROOM) + b'\xcb\0\0\0\1' + header(0x4a, self.target))
        elif code in (0x81, 0xff):
            self.asked, self.body, self.rest = {}, b'', b''
            self.answer(0xa0)
        elif code == 0x85:
            self.answer(0xa0 if self.shelf.path(bool(flags & 1), name) else 0xc4)
        elif code in (2, 0x82, 3, 0x83):
            self.asked.update(given)
            self.body += given.get(0x48, b'') + given.get(0x49, b'')
            if code in (3, 0x83) and self.getting:
                return self.part()
            if not code & 0x80:
                return self.answer(0x90)            # the request itself goes on
            asked, put, self.asked, self.body = self.asked, self.body, {}, b''
            kind = asked.get(0x42, b'').rstrip(b'\0').decode(errors='replace')
            name = asked.get(1, b'').decode('utf-16-be', 'replace').rstrip('\0')
            values = fields(asked.get(0x4c, b''))
            if code == 0x82:
                done = self.shelf.put(kind, name, values, put)
                if done is None:
                    return self.refuse(0xc4, 'put', kind)
                return self.answer(0xa0, header(1, (done + '\0').encode('utf-16-be')) if done else b'')
            found = self.shelf.get(kind, name, values)
            if found is None:
                return self.refuse(0xc4, 'request', kind)
            self.rest, extra = found
            self.part(header(0x4c, extra) if extra else b'')
        else:
            self.refuse(0xc6, f'operation {code:02x}')

    def part(self, extra=b''):
        room = min(self.size, self.ROOM) - 16 - len(extra)
        part, self.rest = self.rest[:room], self.rest[room:]
        self.getting = bool(self.rest)
        self.answer(0x90 if self.rest else 0xa0, extra + header(0x48 if self.rest else 0x49, part))


class News:
    """The phone's own link to the car's message notification service: ask where it is, open it, report."""

    def __init__(self, phone):
        self.phone, self.dlci, self.ready, self.buffer, self.queue = phone, None, False, b'', []

    def found(self, channel):
        if self.dlci is None:
            self.dlci = channel << 1 | 1
            self.phone.serve[self.dlci] = self
            self.phone.dial(self.dlci)

    def opened(self):
        self.phone.send(self.dlci, b'\x80' + struct.pack('>H', 26) + b'\x10\0' + struct.pack('>H', 1024) + header(0x46, NEWS))

    def feed(self, data):
        self.buffer += data
        while len(self.buffer) >= 3 and len(self.buffer) >= struct.unpack_from('>H', self.buffer, 1)[0]:
            size = max(3, struct.unpack_from('>H', self.buffer, 1)[0])
            packet, self.buffer = self.buffer[:size], self.buffer[size:]
            if packet[0] != 0xa0:
                self.phone.refuse(f'the car answered news with {packet[0]:02x}')
            elif not self.ready:
                self.ready, self.link = True, headers(packet[7:]).get(0xcb, b'\0\0\0\1')
                self.phone.note('message news open')
                self.flush()

    def report(self, body):
        self.queue.append(body)
        self.flush()

    def flush(self):
        while self.ready and self.queue:
            packet = (b'\xcb' + self.link + header(0x42, b'x-bt/MAP-event-report\0') + header(0x4c, b'\x0f\1\0') +
                      header(0x49, self.queue.pop(0)))
            self.phone.send(self.dlci, b'\x82' + struct.pack('>H', 3 + len(packet)) + packet)


class Phone(threading.Thread):
    """Connects to the socket PATH. `events` holds (seconds, words) of what happened."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path, self.link, self.buffer = path, None, b''
        self.lock = threading.RLock()
        self.start_time, self.events, self.refused = time.monotonic(), [], []
        self.ticks = []         # (our time, the guest's)
        self.car, self.connected, self.encrypted, self.paired = CAR, False, False, False
        self.scan, self.inquiry_mode, self.voice = 0, 0, False
        self.air = queue.Queue()    # (when, packet) on its way to the car
        self.car_name = ''
        self.partial, self.channels, self.next_cid = b'', {}, 0x40
        self.dlc = {}               # RFCOMM: dlci -> {'credit', 'queue', 'buffer'}
        self.mux = None
        self.call = None            # None, 'incoming', 'outgoing', 'active'
        self.other = ''
        self.gateway = False        # the car finished the hands-free set-up
        self.clip = False
        self.confirm = None         # the number shown while pairing
        self.serve = {}             # RFCOMM dlci -> what takes its bytes
        self.music, self.messages = Music(self), Messages(self, CONTACTS)
        self.reporter = None

    # --- log ---------------------------------------------------------------------------------
    def second(self, uptime):
        """The guest tells its clock, about once a second."""
        self.ticks = [*self.ticks[-3:], (time.monotonic(), uptime)]

    def clock(self):
        """Seconds in the car's time, which runs slower than ours. It stands still when the guest is silent."""
        ticks = self.ticks
        if len(ticks) < 2:
            return time.monotonic()
        (first, begin), (last, end) = ticks[0], ticks[-1]
        return end + min(2, (time.monotonic() - last) * (end - begin) / max(last - first, .001))

    def note(self, *words):
        self.events.append((round(time.monotonic() - self.start_time, 1), ' '.join(map(str, words))))

    def refuse(self, *words):
        line = ' '.join(map(str, words))
        if line not in self.refused:
            self.refused.append(line)

    def happened(self, word):
        return any(word in line for _, line in self.events)

    # --- H4 ----------------------------------------------------------------------------------
    def options(self):
        return ['-chardev', f'socket,id=bluetooth,path={self.path},server=on,wait=off', '-serial', 'chardev:bluetooth']

    def run(self):
        while not self.path.exists():
            time.sleep(.1)
        self.link = socket.socket(socket.AF_UNIX)
        self.link.connect(str(self.path))
        threading.Thread(target=self.fly, daemon=True).start()
        while True:
            try:
                data = self.link.recv(4096)
            except OSError:
                return
            if not data:
                return
            with self.lock:
                self.feed(data)

    def write(self, data):
        self.link.sendall(data)

    def room(self):
        """False while the car does not take what was sent."""
        return bool(select.select([], [self.link], [], 0)[1])

    def fly(self):
        """What the phone itself says arrives AIR seconds later, in order. The car's bds loses track of
        a refused service, or crashes on a dialled call, when the answer comes at once."""
        while True:
            when, packet = self.air.get()
            time.sleep(max(0, when - time.monotonic()))
            with self.lock:
                if self.connected:
                    self.write(packet)

    def feed(self, data):
        self.buffer += data
        while self.buffer:
            kind = self.buffer[0]
            if kind == 1 and len(self.buffer) >= 4:
                size = 4 + self.buffer[3]
            elif kind == 2 and len(self.buffer) >= 5:
                size = 5 + struct.unpack_from('<H', self.buffer, 3)[0]
            elif kind == 3 and len(self.buffer) >= 4:
                size = 4 + self.buffer[3]
            elif kind in (1, 2, 3):
                return
            else:               # a reset in the middle of a packet
                self.refuse(f'H4 type {kind:02x}')
                self.buffer = self.buffer[1:]
                continue
            if len(self.buffer) < size:
                return
            packet, self.buffer = self.buffer[:size], self.buffer[size:]
            if kind == 1:
                self.command(struct.unpack_from('<H', packet, 1)[0], packet[4:])
            elif kind == 2:
                self.acl(packet)

    def event(self, code, body):
        self.write(bytes([4, code, len(body)]) + body)

    steps = 0           # when the last of them arrives

    def later(self, code, body):
        """An event that comes AIR seconds after the one before it."""
        self.steps = max(self.steps, time.monotonic()) + AIR
        self.air.put((self.steps, bytes([4, code, len(body)]) + body))

    def complete(self, opcode, body=b'\0'):
        self.event(0x0e, struct.pack('<BH', 1, opcode) + body)

    def status(self, opcode, code=0):
        self.event(0x0f, struct.pack('<BBH', code, 1, opcode))

    # --- controller --------------------------------------------------------------------------
    READS = {0x0c14: 248, 0x0c23: 3, 0x0c25: 2, 0x0c1b: 4, 0x0c1d: 4, 0x0c39: 1, 0x0c55: 1, 0x0c57: 32, 0x0c58: 1,
             0x0c15: 2, 0x0c17: 2, 0x0c19: 1, 0x0c1f: 1, 0x0c21: 1, 0x0c44: 1, 0x0c46: 1, 0x0c42: 1, 0x080e: 2}

    def command(self, opcode, body):
        done, address = self.complete, body[:6]
        if opcode == 0x0c03:
            self.voice = False
            self.unlinked()
            done(opcode)
        elif opcode >> 10 == 0x3f:              # the chip's own commands: speed, patches, address
            if opcode == 0xfc06 and len(body) == 6:
                self.car = body[::-1]
            done(opcode)
        elif opcode == 0x1001:
            done(opcode, struct.pack('<BBHBHH', 0, 6, 0, 6, 13, 0))
        elif opcode == 0x1002:
            done(opcode, b'\0' + b'\xff' * 24 + bytes(40))
        elif opcode == 0x1003:
            done(opcode, b'\0' + FEATURES)
        elif opcode == 0x1004:
            done(opcode, bytes([0, body[0], 1]) + (FEATURES if not body[0] else b'\1' + bytes(7)))
        elif opcode == 0x1005:
            done(opcode, struct.pack('<BHBHH', 0, 1021, 180, 4, 4))
        elif opcode == 0x1009:
            done(opcode, b'\0' + self.car)
        elif opcode in self.READS:
            done(opcode, bytes(1 + self.READS[opcode]))
        elif opcode == 0x0c1a:
            if body[0] != self.scan:
                self.note('scan', body[0])
            self.scan = body[0]
            done(opcode)
        elif opcode == 0x0c13:
            self.car_name = body.split(b'\0')[0].decode(errors='replace')
            done(opcode)
        elif opcode == 0x0c45:
            self.inquiry_mode = body[0]
            done(opcode)
        elif opcode == 0x0401:
            self.status(opcode)
            self.found()
            self.event(0x01, b'\0')
        elif opcode in (0x0405, 0x0407, 0x0409):        # call the phone, or take its call
            self.status(opcode)
            if opcode != 0x0407 and address != PHONE:
                self.event(0x03, struct.pack('<BH6sBB', 4, 0, address, 1, 0))
            elif self.connected:                # an older voice channel
                self.voice = True
                self.note('voice channel open')
                self.event(0x03, struct.pack('<BH6sBB', 0, SCO, PHONE, 0, 0))
            else:
                self.connected = True
                self.note('link up, by the', 'car' if opcode == 0x0405 else 'phone')
                self.event(0x03, struct.pack('<BH6sBB', 0, HANDLE, PHONE, 1, 0))
                if opcode == 0x0409:
                    self.secure()
        elif opcode == 0x0406:
            self.status(opcode)
            self.dropped(struct.unpack_from('<H', body)[0] & 0xfff, 0x16)
        elif opcode == 0x0411:
            self.status(opcode)
            self.asked = True
            self.event(0x17, PHONE)             # link key?
        elif opcode == 0x040b:
            done(opcode, b'\0' + PHONE)
            good = body[6:22] == KEY
            self.event(0x06, struct.pack('<BH', 0 if good else 6, HANDLE)) if self.asked else None
            self.note('known key' if good else 'wrong key')
            if good and not self.asked:
                self.encrypt()
        elif opcode == 0x040c:
            done(opcode, b'\0' + PHONE)
            self.event(0x31, PHONE)             # the car's abilities?
        elif opcode == 0x042b:
            done(opcode, b'\0' + PHONE)
            if self.asked:
                self.event(0x32, PHONE + b'\1\0\3')
            self.confirm = NUMBER
            self.note('pairing number', f'{NUMBER:06d}')
            self.event(0x33, PHONE + struct.pack('<I', NUMBER))
        elif opcode == 0x042c:
            done(opcode, b'\0' + PHONE)
            self.paired, self.confirm = True, None
            self.note('paired')
            # One step after the other, as over the air. When all came at once, the car's bds could
            # call the pairing done before it had the phone in its list, and never connected a service.
            self.later(0x36, b'\0' + PHONE)
            self.later(0x18, PHONE + KEY + b'\5')
            if self.asked:
                self.later(0x06, struct.pack('<BH', 0, HANDLE))
            else:
                self.encrypted = True
                self.later(0x08, struct.pack('<BHB', 0, HANDLE, 1))
        elif opcode == 0x042d:
            done(opcode, b'\0' + PHONE)
            self.confirm = None
            self.note('pairing refused by the car')
            self.event(0x36, b'\5' + PHONE)
            if self.asked:
                self.event(0x06, struct.pack('<BH', 5, HANDLE))
        elif opcode == 0x0413:
            self.status(opcode)
            self.encrypted = bool(body[2])
            self.event(0x08, struct.pack('<BHB', 0, HANDLE, body[2]))
        elif opcode == 0x0419:
            self.status(opcode)
            known = address == PHONE
            self.event(0x07, bytes([0 if known else 4]) + address + (NAME.encode() if known else b'').ljust(248, b'\0'))
        elif opcode == 0x041b:
            self.status(opcode)
            self.event(0x0b, struct.pack('<BH', 0, HANDLE) + FEATURES)
        elif opcode == 0x041c:
            self.status(opcode)
            page = body[2]
            self.event(0x23, struct.pack('<BHBB', 0, HANDLE, page, 1) + (b'\1' + bytes(7) if page else FEATURES))
        elif opcode == 0x041d:
            self.status(opcode)
            self.event(0x0c, struct.pack('<BHBHH', 0, HANDLE, 6, 15, 0))
        elif opcode == 0x041f:
            self.status(opcode)
            self.event(0x1c, struct.pack('<BHH', 0, HANDLE, 0))
        elif opcode == 0x040f:
            self.status(opcode)
            self.event(0x1d, struct.pack('<BH', 0, HANDLE) + body[2:4])
        elif opcode in (0x0428, 0x0429):        # voice channel; no samples are sent
            self.status(opcode)
            self.voice = True
            self.note('voice channel open')
            self.event(0x2c, struct.pack('<BH6sBBBHHB', 0, SCO, PHONE, 2, 12, 2, 60, 60, 2))
        elif opcode in (0x0803, 0x0804):
            self.status(opcode)
            mode = 2 if opcode == 0x0803 else 0
            self.event(0x14, struct.pack('<BHBH', 0, HANDLE, mode, 0x320 if mode else 0))
        elif opcode == 0x080b:
            self.status(opcode)
            self.event(0x12, b'\0' + address + body[6:7])
        elif opcode in (0x0c28, 0x0c37, 0x080d, 0x080c, 0x0c36, 0x0811, 0x1403, 0x1405, 0x1406, 0x0c2d, 0x0c08, 0x0809):
            handle = body[:2]
            done(opcode, b'\0' + handle + {0x1405: b'\0', 0x1403: b'\xff', 0x0c2d: b'\0', 0x0c36: b'\0\x7d', 0x080c: b'\0\0',
                                           0x0809: b'\0\0', 0x1406: b'\1' + bytes(10)}.get(opcode, b''))
        elif opcode in (0x0c0d, 0x0c12):
            done(opcode, b'\0' + (struct.pack('<HH', 10, 0) if opcode == 0x0c0d else b'\0\0'))
        elif opcode == 0x0c11:
            done(opcode, b'\0\0')
        elif opcode in (0x0402, 0x0403, 0x0404, 0x0408, 0x041a) or opcode >> 10 == 3 or opcode in (0x080f, 0x0805):
            done(opcode, b'\0' + (address if opcode in (0x0408, 0x041a) else b''))
        else:
            self.refuse(f'HCI command {opcode:04x}')
            done(opcode, b'\1')

    asked = False       # the car, not the phone, asked for the authentication

    def found(self):
        self.note('the car searched')
        if self.inquiry_mode == 2:
            name = NAME.encode()
            self.event(0x2f, b'\1' + PHONE + b'\1\0' + b'\x0c\x02\x5a' + b'\0\0' + b'\xc8' +
                       (bytes([len(name) + 1, 9]) + name).ljust(240, b'\0'))
        elif self.inquiry_mode == 1:
            self.event(0x22, b'\1' + PHONE + b'\1\0' + b'\x0c\x02\x5a' + b'\0\0' + b'\xc8')
        else:
            self.event(0x02, b'\1' + PHONE + b'\1\0\0' + b'\x0c\x02\x5a' + b'\0\0')

    def secure(self):
        """The phone starts the authentication."""
        self.asked = False
        if self.paired:
            self.event(0x17, PHONE)
        else:
            self.event(0x32, PHONE + b'\1\0\3')         # the phone's abilities, then: the car's?
            self.event(0x31, PHONE)

    def encrypt(self):
        self.encrypted = True
        self.event(0x08, struct.pack('<BHB', 0, HANDLE, 1))

    def unlinked(self):
        self.connected = self.encrypted = self.gateway = False
        self.channels, self.dlc, self.mux, self.serve, self.reporter = {}, {}, None, {}, None
        self.music.reset()

    def dropped(self, handle, reason):
        if handle == SCO:
            self.voice = False
            self.note('voice channel closed')
        elif handle == HANDLE:
            self.unlinked()
            self.note('link down')
        self.event(0x05, struct.pack('<BHB', 0, handle, reason))

    # --- L2CAP -------------------------------------------------------------------------------
    def acl(self, packet):
        handle, length = struct.unpack_from('<HH', packet, 1)
        self.event(0x13, struct.pack('<BHH', 1, handle & 0xfff, 1))
        self.partial = packet[5:] if handle >> 12 & 3 != 1 else self.partial + packet[5:]
        if len(self.partial) < 4:
            return
        size, cid = struct.unpack_from('<HH', self.partial)
        if len(self.partial) < 4 + size:
            return
        data, self.partial = self.partial[4:4 + size], b''
        if cid == 1:
            self.signal(data)
        elif cid in self.channels:
            channel = self.channels[cid]
            self.SERVICES[channel.psm](self, channel, data)
        else:
            self.refuse(f'L2CAP channel {cid:04x}')

    def l2cap(self, cid, data):
        frame, first = struct.pack('<HH', len(data), cid) + data, True
        while frame:
            part, frame = frame[:1021], frame[1021:]
            self.air.put((time.monotonic() + AIR,
                          struct.pack('<BHH', 2, HANDLE | (0x2000 if first else 0x1000), len(part)) + part))
            first = False

    def signal(self, data):
        while len(data) >= 4:
            code, number, size = struct.unpack_from('<BBH', data)
            body, data = data[4:4 + size], data[4 + size:]

            def answer(kind, reply):
                self.l2cap(1, struct.pack('<BBH', kind, number, len(reply)) + reply)
            if code == 2:
                psm, theirs = struct.unpack_from('<HH', body)
                if psm not in self.SERVICES:
                    self.refuse(f'L2CAP service {psm:04x}')
                    answer(3, struct.pack('<HHHH', 0, theirs, 2, 0))
                    continue
                ours, self.next_cid = self.next_cid, self.next_cid + 1
                channel = self.channels[ours] = Channel(self, psm, ours, theirs)
                answer(3, struct.pack('<HHHH', ours, theirs, 0, 0))
                self.configure(channel)
            elif code == 4:
                ours = struct.unpack_from('<H', body)[0]
                channel = self.channels.get(ours)
                if not channel:
                    answer(1, struct.pack('<HHH', 2, ours, 0))
                    continue
                at = 4
                while at + 2 <= len(body):
                    if body[at] & 0x7f == 1:
                        channel.mtu = struct.unpack_from('<H', body, at + 2)[0]
                    at += 2 + body[at + 1]
                answer(5, struct.pack('<HHH', channel.theirs, 0, 0))
                if not channel.ready:
                    channel.ready = True
                    if channel.psm in (0x17, 0x19):
                        self.music.opened(channel)
                    elif channel.asks:
                        channel.send(channel.asks)
            elif code == 3:                     # the car's answer to our own request
                theirs, ours, result = struct.unpack_from('<HHH', body)
                channel = self.channels.get(ours)
                if channel and result == 0:
                    channel.theirs = theirs
                    self.configure(channel)
                elif channel and result != 1:
                    del self.channels[ours]
                    self.refuse(f'the car refused L2CAP service {channel.psm:04x}')
            elif code == 6:
                ours, theirs = struct.unpack_from('<HH', body)
                channel = self.channels.pop(ours, None)
                answer(7, struct.pack('<HH', ours, theirs))
                if channel and channel is self.mux:
                    self.mux, self.dlc, self.gateway, self.serve, self.reporter = None, {}, False, {}, None
                elif channel and channel.psm in (0x17, 0x19):
                    self.music.closed(channel)
            elif code == 8:
                answer(9, body)
            elif code == 9:
                self.music.unheard = max(0, self.music.unheard - 1)
            elif code == 10:
                kind = struct.unpack_from('<H', body)[0]
                answer(11, struct.pack('<HH', kind, 0) + bytes(4) if kind == 2 else
                       struct.pack('<HH', kind, 0) + b'\2' + bytes(7) if kind == 3 else struct.pack('<HH', kind, 1))
            elif code not in (1, 5, 7, 11):
                self.refuse(f'L2CAP command {code:02x}')
                answer(1, b'\0\0')

    def echo(self):
        """Ask the car for a sign of life. It answers when it has taken what came before."""
        self.l2cap(1, struct.pack('<BBH', 8, 0x50, 0))

    def configure(self, channel):
        self.l2cap(1, struct.pack('<BBHHHBBH', 4, 0x70 + channel.ours % 15, 8, channel.theirs, 0, 1, 2, MTU))

    def call_service(self, psm, asks):
        """Open an L2CAP channel to the car and send ASKS on it."""
        ours, self.next_cid = self.next_cid, self.next_cid + 1
        channel = self.channels[ours] = Channel(self, psm, ours, 0)
        channel.asks = asks
        self.l2cap(1, struct.pack('<BBHHH', 2, 0x60 + ours % 15, 4, psm, ours))

    # --- SDP ---------------------------------------------------------------------------------
    def news(self, wanted):
        """The car wants news of messages, so look for its service. Told once a link."""
        if wanted and not self.reporter:
            self.reporter = News(self)
            body = seq(uuid(0x1133)) + struct.pack('>H', 500) + seq(uint(4)) + b'\0'
            self.call_service(1, struct.pack('>BHH', 6, 0x77, len(body)) + body)

    def car_service(self, channel, data):
        """The car's record of its notification service: the RFCOMM channel in it."""
        self.l2cap(1, struct.pack('<BBHHH', 6, 0x55, 4, channel.theirs, channel.ours))
        size = struct.unpack_from('>H', data, 5)[0]
        try:
            for record in element(data[7:7 + size])[1]:
                for protocol in record[record.index(4) + 1]:
                    if protocol[0] == 3 and self.reporter:
                        return self.reporter.found(protocol[1])
        except (ValueError, IndexError, TypeError):
            pass
        self.refuse('no message notification service in the car')

    def sdp(self, channel, data):
        kind, number, _ = struct.unpack_from('>BHH', data)
        body = data[5:]
        if kind == 7 and channel.asks:
            return self.car_service(channel, data)
        try:
            if kind in (2, 6):
                _, wanted, at = element(body)
                found = [r for r in RECORDS if set(wanted) <= uuids(r)]
            else:
                handle, at = int.from_bytes(body[:4], 'big'), 4
                found = [r for r in RECORDS if element(r[0])[1] == (handle >> 16, handle & 0xffff)]
            most = struct.unpack_from('>H', body, at)[0]
            at += 2
            if kind in (4, 6):
                _, attributes, at = element(body, at)
            offset = int.from_bytes(body[at + 1:at + 1 + body[at]], 'big')
        except (ValueError, IndexError, struct.error):
            channel.send(struct.pack('>BHHH', 1, number, 2, 3))
            return
        if kind == 2:
            handles = b''.join(r[0][1:] for r in found[:most])
            count = len(handles) // 4
            channel.send(struct.pack('>BHHHH', 3, number, 5 + len(handles), count, count) + handles + b'\0')
            return
        lists = []
        for record in found:
            chosen = [i for i in sorted(record) if any(a[0] <= i <= a[1] if isinstance(a, tuple) else a == i for a in attributes)]
            lists.append(seq(*(uint(i) + record[i] for i in chosen)))
        whole = seq(*lists) if kind == 6 else (lists or [seq()])[0]
        part = whole[offset:offset + min(most, channel.mtu - 16)]
        rest = offset + len(part)
        more = b'\2' + rest.to_bytes(2, 'big') if rest < len(whole) else b'\0'
        channel.send(struct.pack('>BHHH', kind + 1, number, 2 + len(part) + len(more), len(part)) + part + more)

    # --- RFCOMM ------------------------------------------------------------------------------
    def frame(self, dlci, control, body=b'', command=False, credit=None):
        """COMMAND: the car opened the multiplexer, so our commands carry C/R 0 and our answers 1."""
        address = dlci << 2 | 1 | (0 if command else 2)
        head = bytes([address, control])
        size = bytes([len(body) << 1 | 1]) if len(body) < 128 else struct.pack('<H', len(body) << 1)
        check = crc(head if control & 0xef == 0xef else head + size)
        self.mux.send(head + size + (bytes([credit]) if credit is not None else b'') + body + bytes([check]))

    def rfcomm(self, channel, data):
        self.mux = channel
        dlci, control = data[0] >> 2, data[1]
        wide = not data[2] & 1
        size = (data[2] | data[3] << 8) >> 1 if wide else data[2] >> 1
        body = data[4 if wide else 3:]
        if control == 0x3f:                     # open
            if dlci == 0 or dlci in self.dlc and dlci >> 1 in (HFP_AG, PBAP_PSE, MAP_MSE):
                self.frame(dlci, 0x73)
                if dlci >> 1 == PBAP_PSE:
                    self.serve[dlci] = Obex(self, dlci, PHONE_BOOK, PhoneBook(self), 'phone book')
                elif dlci >> 1 == MAP_MSE:
                    self.messages.place = ''
                    self.serve[dlci] = Obex(self, dlci, SERVER, self.messages, 'messages')
                if dlci:
                    self.note('RFCOMM channel', dlci >> 1, 'open')
                    self.frame(0, 0xef, bytes([0xe3, 5, dlci << 2 | 3, 0x8d]), command=True)
            else:
                self.refuse(f'RFCOMM channel {dlci >> 1}')
                self.frame(dlci, 0x1f)
        elif control == 0x73:                   # the car took a channel that we opened
            if dlci in self.serve:
                self.frame(0, 0xef, bytes([0xe3, 5, dlci << 2 | 3, 0x8d]), command=True)
                self.serve[dlci].opened()
        elif control == 0x1f:
            self.refuse(f'the car refused RFCOMM channel {dlci >> 1}')
        elif control == 0x53:                   # close
            self.frame(dlci, 0x73)
            self.dlc.pop(dlci, None)
            if self.reporter and self.serve.pop(dlci, None) is self.reporter:
                self.reporter = None
            if dlci >> 1 == HFP_AG:
                self.gateway = False
                self.note('hands-free closed')
        elif control in (0xef, 0xff) and dlci == 0:
            self.control(body[:size])
        elif control in (0xef, 0xff) and dlci in self.dlc:
            state = self.dlc[dlci]
            if control == 0xff:
                state['credit'] += body[0]
                body = body[1:]
                self.flush(dlci)
            if size:
                self.frame(dlci, 0xff, command=True, credit=1)
                self.serve[dlci].feed(body[:size]) if dlci in self.serve else self.at(dlci, body[:size])

    def control(self, body):
        kind, value = body[0], body[2:2 + (body[1] >> 1)]
        if kind == 0x81:                        # the car's settings for a channel that we open
            dlci, flow, _, _, mtu, _, credit = struct.unpack('<BBBBHBB', value)
            if dlci in self.serve:
                self.dlc[dlci].update(credit=credit if flow >> 4 == 0xe else 1 << 30, mtu=min(mtu, MTU - 8))
                self.frame(dlci, 0x3f, command=True)
        if not kind & 2:                        # an answer
            return
        if kind == 0x83:                        # channel settings
            dlci, flow, _, _, mtu, _, credit = struct.unpack('<BBBBHBB', value)
            state = self.dlc.setdefault(dlci, {'credit': 0, 'queue': b'', 'buffer': b'', 'mtu': 127})
            state['credit'], state['mtu'] = credit if flow >> 4 == 0xf else 1 << 30, min(mtu, MTU - 8)
            value = struct.pack('<BBBBHBB', dlci, 0xe0 if flow >> 4 == 0xf else 0, 0, 0, state['mtu'], 0, 7)
        elif kind not in (0xe3, 0x93, 0x53, 0x23, 0xa3, 0x63):
            self.refuse(f'RFCOMM command {kind:02x}')
            value, kind = bytes([kind]), 0x13
        self.frame(0, 0xef, bytes([kind & ~2, len(value) << 1 | 1]) + value, command=True)

    def dial(self, dlci):
        """Open an RFCOMM channel to a service of the car."""
        self.dlc[dlci] = {'credit': 0, 'queue': b'', 'buffer': b'', 'mtu': 127}
        self.frame(0, 0xef, bytes([0x83, 17]) + struct.pack('<BBBBHBB', dlci, 0xf0, 0, 0, MTU - 8, 0, 7), command=True)

    def send(self, dlci, data):
        if dlci in self.dlc:
            self.dlc[dlci]['queue'] += data
            self.flush(dlci)

    def flush(self, dlci):
        state = self.dlc[dlci]
        while state['queue'] and state['credit'] > 0:
            part, state['queue'] = state['queue'][:state['mtu']], state['queue'][state['mtu']:]
            state['credit'] -= 1
            self.frame(dlci, 0xef, part, command=True)

    # --- hands-free gateway ------------------------------------------------------------------
    INDICATORS = (('service', '0,1', 1), ('call', '0,1', 0), ('callsetup', '0-3', 0), ('callheld', '0-2', 0),
                  ('signal', '0-5', 4), ('roam', '0,1', 0), ('battchg', '0-5', 3))

    def tell(self, *lines):
        for line in lines:
            self.send(HFP_AG << 1, f'\r\n{line}\r\n'.encode())

    def indicators(self):
        state = {'call': int(self.call == 'active'), 'callsetup': {'incoming': 1, 'outgoing': 2}.get(self.call, 0)}
        return [state.get(name, value) for name, _, value in self.INDICATORS]

    def move(self, call):
        """Change the call and report the indicators that changed."""
        before, self.call = self.indicators(), call
        self.note('call', call or 'over')
        for number, (old, new) in enumerate(zip(before, self.indicators()), 1):
            if old != new:
                self.tell(f'+CIEV: {number},{new}')

    def at(self, dlci, data):
        state = self.dlc[dlci]
        state['buffer'] += data
        *lines, state['buffer'] = state['buffer'].split(b'\r')
        for line in lines:
            line = line.strip().decode(errors='replace')
            if line:
                self.word(line)

    def word(self, line):
        name, _, value = line.partition('=')
        name = name.upper()
        ok, listed = True, None
        if name == 'AT+BRSF':
            listed = '+BRSF: 352'               # reject a call, call list, error codes
        elif line == 'AT+CIND=?':
            listed = '+CIND: ' + ','.join(f'("{n}",({r}))' for n, r, _ in self.INDICATORS)
        elif name == 'AT+CIND?':
            listed = '+CIND: ' + ','.join(map(str, self.indicators()))
        elif line == 'AT+CHLD=?':
            listed = '+CHLD: (0,1,2,3)'
        elif name == 'AT+COPS?':
            listed = '+COPS: 0,0,"LAB NET"'
        elif name == 'AT+CNUM':
            listed = '+CNUM: ,"0900000000",129,,4'
        elif name == 'AT+CLCC':
            if self.call:
                way, step = int(self.call == 'incoming' or self.answered), {'active': 0, 'outgoing': 3, 'incoming': 4}[self.call]
                listed = f'+CLCC: 1,{way},{step},0,0,"{self.other}",129'
        elif name == 'AT+CLIP':
            self.clip = value == '1'
        elif name == 'ATA':
            ok = self.call == 'incoming'
        elif name == 'AT+CHUP':
            ok = self.call is not None
        elif name.startswith('ATD') or name == 'AT+BLDN':
            ok = self.call is None
        elif name not in ('AT+CMER', 'AT+BIA', 'AT+CCWA', 'AT+CMEE', 'AT+NREC', 'AT+VGS', 'AT+VGM', 'AT+COPS', 'AT+VTS',
                          'AT+BAC', 'AT+CSCS'):
            ok = False
            self.refuse('AT command', name if name.startswith('AT') else '?')
        if listed:
            self.tell(listed)
        self.tell('OK' if ok else 'ERROR')
        if not ok:
            return
        if name == 'AT+CMER':
            self.gateway = True
            self.note('hands-free ready')
        elif name == 'ATA':
            self.answered = True
            self.move('active')
            self.voice_channel()
        elif name == 'AT+CHUP':
            self.move(None)
            self.end_voice()
        elif name.startswith('ATD') or name == 'AT+BLDN':
            self.other = line[3:].rstrip(';') if name.startswith('ATD') else CONTACTS[0][2]
            self.answered = False
            self.note('the car dialled', self.other)
            self.move('outgoing')
            self.voice_channel()

    answered = False

    def voice_channel(self):
        if not self.voice:
            self.air.put((time.monotonic() + AIR, b'\4\4\x0a' + PHONE + b'\x0c\x02\x5a\2'))    # eSCO request; the car accepts it

    def end_voice(self):
        if self.voice:
            self.dropped(SCO, 0x13)

    SERVICES = {1: sdp, 3: rfcomm, 0x17: lambda self, *what: self.music.control(*what),
                0x19: lambda self, *what: self.music.transport(*what)}

    # --- what the phone's owner does ---------------------------------------------------------
    def connect(self):
        """Choose the car in the phone's list: pairs the first time."""
        with self.lock:
            if not self.scan & 2:
                raise RuntimeError('the car takes no connection')
            if not self.connected:
                self.event(0x04, PHONE + b'\x0c\x02\x5a\1')

    def ring(self, number=CONTACTS[0][2]):
        with self.lock:
            if not self.gateway or self.call:
                raise RuntimeError('no hands-free link, or a call is on')
            self.other, self.answered = number, True
            self.move('incoming')
        while True:
            with self.lock:
                if self.call != 'incoming':
                    return
                self.tell('RING', *([f'+CLIP: "{self.other}",129'] if self.clip else []))
            time.sleep(3)

    def pick_up(self):
        """The called person answers."""
        with self.lock:
            if self.call == 'outgoing':
                self.move('active')

    def hang_up(self):
        with self.lock:
            if self.call:
                self.move(None)
                self.end_voice()

    def leave(self):
        with self.lock:
            if self.connected:
                self.dropped(HANDLE, 0x13)

    def play(self, playing=True):
        with self.lock:
            if not self.music.media:
                raise RuntimeError('no music link')
            self.music.play(playing)

    def skip(self, step=1):
        with self.lock:
            self.music.skip(step)

    def message(self, text, contact=CONTACTS[0]):
        """Somebody writes to the phone."""
        with self.lock:
            message = self.messages.add('inbox', contact, text)
            self.note('new message', message['handle'][-4:])
            if self.reporter and self.messages.wanted:
                self.reporter.report(self.messages.report(message))
            return message
