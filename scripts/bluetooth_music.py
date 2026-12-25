"""The music side of the made-up phone: an SBC stream (A2DP) and its remote control (AVRCP).

Three made-up songs, each a short tune over and over. The encoder is the plain textbook one:
16 kHz, one channel, 16 blocks, 8 subbands, SNR allocation. The car's own decoder plays it.
It calculates without the processor's floating point: 44.1 kHz fills a guest processor, the rest of bds
waits, and bytes of the serial port are lost. A real phone also offers 44.1 or 48 kHz.
"""
from array import array
import functools
import math
import struct
import threading
import time

RATE, BITPOOL = 16000, 28
# title, artist, album, genre, seconds, notes in Hz (a quarter of a second each)
SONGS = [('First Song', 'Lab Band', 'Lab Album', 'Test', 200, (523, 659, 784, 1047)),
         ('Second Song', 'Lab Band', 'Lab Album', 'Test', 180, (440, 523, 659, 880)),
         ('Third Song', 'Other Band', 'Other Album', 'Test', 160, (392, 494, 587, 784))]
FRAMES = 125                    # one tune: a second
# The guest takes music slower than the clock while it draws a new page. The kernel then keeps 64 KiB for bds,
# drops the rest, and bds gives up. So the phone asks for an echo each half second and waits for a late car.
BEHIND = 3
_HALF = [0, 1.56575398e-04, 3.43256425e-04, 5.54620202e-04, 8.23919506e-04, 1.13992507e-03, 1.47640169e-03, 1.78371725e-03,
         2.01182542e-03, 2.10371989e-03, 1.99454554e-03, 1.61656283e-03, 9.02154502e-04, -1.78805361e-04, -1.64973098e-03,
         -3.49717454e-03, -5.65949473e-03, -8.02941163e-03, -1.04584443e-02, -1.27472335e-02, -1.46525263e-02, -1.59045603e-02,
         -1.62208471e-02, -1.53184106e-02, -1.29371806e-02, -8.85757540e-03, -2.92408442e-03, 4.91578024e-03, 1.46404076e-02,
         2.61098752e-02, 3.90751381e-02, 5.31873032e-02, 6.79989431e-02, 8.29847578e-02, 9.75753918e-02, 1.11196689e-01,
         1.23264548e-01, 1.33264415e-01, 1.40753505e-01, 1.45389847e-01, 1.46955068e-01]
WINDOW = _HALF + _HALF[39:0:-1]         # the filter of the SBC specification, 80 taps, symmetric
COSINE = [[math.cos((band + .5) * (k - 4) * math.pi / 8) for k in range(16)] for band in range(8)]


def analyse(samples):
    """Sixteen slots of eight subband values for each 128 samples. The samples are taken as a loop."""
    slots, count = [], len(samples)
    for at in range(7, count, 8):
        folded = [0.0] * 16
        for n, tap in enumerate(WINDOW):
            folded[n % 16] += tap * samples[at - n] * (-1 if n // 16 % 2 else 1)
        slots.append([sum(c * y for c, y in zip(row, folded)) for row in COSINE])
    return slots


def allocate(need, pool):
    """Bits of each subband, from their scale factors NEED."""
    level, used, more = max(need) + 1, 0, 0
    while True:
        level -= 1
        used += more
        more = sum(2 if n == level + 1 else level + 1 < n < level + 16 for n in need)
        if used + more >= pool:
            break
    if used + more == pool:
        used, level = pool, level - 1
    bits = [0 if n < level + 2 else min(n - level, 16) for n in need]
    for band, n in enumerate(need):
        if used < pool and 2 <= bits[band] < 16:
            bits[band] += 1
            used += 1
        elif used + 1 < pool and n == level + 1:
            bits[band] = 2
            used += 2
    for band in range(8):
        if used < pool and bits[band] < 16:
            bits[band] += 1
            used += 1
    return bits


def check(data):
    value = 0x0f
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = (value << 1 ^ (0x1d if value & 0x80 else 0)) & 0xff
    return value


def encode(samples, pool=BITPOOL):
    """SBC frames of a loop of 16-bit samples, a multiple of 128."""
    side, frames = analyse(samples), []
    for first in range(0, len(side), 16):
        slots = side[first:first + 16]
        factors = [max(0, math.frexp(max(abs(slot[b]) for slot in slots))[1] - 1) for b in range(8)]
        bits, packed = allocate(factors, pool), 0
        for slot in slots:
            for b in range(8):
                if bits[b]:
                    steps = (1 << bits[b]) - 1
                    value = int((slot[b] / (2 << factors[b]) + 1) * steps / 2)
                    packed = packed << bits[b] | min(max(value, 0), steps - 1)
        scales = bytes(factors[b] << 4 | factors[b + 1] for b in range(0, 8, 2))
        head = bytes([0x33, pool])
        frames.append(b'\x9c' + head + bytes([check(head + scales)]) + scales + packed.to_bytes(2 * pool, 'big'))
    return frames


def tune(notes):
    """One round of a tune; it joins its own start."""
    count = FRAMES * 128
    part, samples = count // len(notes), array('h')
    for note in notes:
        turns = round(note * part / RATE)
        samples.extend(int(9000 * math.sin(2 * math.pi * turns * i / part) * min(1, i / 400, (part - i) / 400)) for i in range(part))
    return samples


@functools.lru_cache(maxsize=None)
def song(number):
    return encode(tune(SONGS[number][5]))


class Music:
    """The phone's player. It answers on the L2CAP services 0x17 (remote control) and 0x19 (stream)."""
    CODEC = b'\0\0\x88\x16\2'           # audio, SBC; 16 kHz mono; 16 blocks, 8 subbands, SNR; bit pool from 2

    def __init__(self, phone):
        self.phone, self.number, self.playing, self.place = phone, 0, False, 0.0
        self.settings = {2: 1, 3: 1}    # repeat and shuffle, both off
        self.reset()

    def reset(self):
        """The link is gone, and with it the player's listeners."""
        self.signal = self.media = self.remote = None
        self.configured, self.streaming, self.asked = None, False, 0
        self.waiting = {}               # AVRCP event -> transaction the car waits on
        self.sent = 0
        self.playing = False

    # --- the player --------------------------------------------------------------------------
    def play(self, playing=True):
        if playing == self.playing:
            return
        self.playing = playing
        self.phone.note('music', 'plays' if playing else 'pauses')
        self.tell(1, bytes([1 if playing else 2]))
        if self.media:
            self.ask(7 if playing else 9)       # start, suspend

    def skip(self, step):
        self.number, self.place = (self.number + step) % len(SONGS), 0.0
        self.phone.note('song', SONGS[self.number][0])
        self.tell(2, self.track())
        self.tell(5, self.position())

    def now(self):
        return {'open': bool(self.media), 'playing': self.playing, 'song': SONGS[self.number][0]}

    def track(self):
        return struct.pack('>Q', self.number + 1 if self.browsing else 0)

    browsing = False

    def position(self):
        return struct.pack('>I', int(self.place * 1000))

    # --- stream (AVDTP) ----------------------------------------------------------------------
    def opened(self, channel):
        if channel.psm == 0x17:
            self.remote = channel
            self.phone.note('remote control open')
        elif self.signal is None:
            self.signal = channel
        else:
            self.media = channel
            self.phone.note('music channel open')

    def closed(self, channel):
        if channel is self.media:
            self.media, self.streaming = None, False
            self.phone.note('music channel closed')
        elif channel is self.signal:
            self.signal = self.media = self.configured = None
            self.streaming = False
        elif channel is self.remote:
            self.remote, self.waiting = None, {}

    def ask(self, signal):
        if self.signal:
            self.asked = self.asked + 1 & 15
            self.signal.send(bytes([self.asked << 4, signal, 1 << 2]))

    def transport(self, channel, data):
        if channel is not self.signal:
            return
        label, kind, signal, body = data[0] & 0xf0, data[0] & 3, data[1] & 0x3f, data[2:]
        if kind:
            if signal in (7, 9) and kind == 2:
                self.stream(signal == 7)
            elif kind != 2:
                self.phone.refuse(f'the car refused stream request {signal:02x}')
            return
        answer, good = b'', True
        if signal == 1:
            answer = b'\4\0'                    # one source, number 1
        elif signal in (2, 12):
            answer = b'\1\0\7\6' + self.CODEC + b'\x35'
        elif signal in (3, 5):
            at, services = 2 if signal == 3 else 1, {}
            while at + 2 <= len(body):
                services[body[at]] = body[at + 2:at + 2 + body[at + 1]]
                at += 2 + body[at + 1]
            codec = services.get(7, b'')
            good = codec[:4] == self.CODEC[:4]
            if good:
                self.configured = body[2 if signal == 3 else 1:]
                self.pool = min(BITPOOL, codec[5])
            else:
                answer = b'\7\xc1'              # this codec configuration is not possible
        elif signal == 4:
            answer = self.configured or b''
        elif signal in (6, 8, 10, 13):
            if signal in (8, 10):
                self.configured, self.streaming = None, False
        elif signal in (7, 9):
            self.stream(signal == 7)
        else:
            self.phone.refuse(f'stream request {signal:02x}')
            channel.send(bytes([label | 1, signal]))
            return
        channel.send(bytes([label | (2 if good else 3), signal]) + answer)

    pool = BITPOOL
    unheard, late = 0, False            # echoes that the car has not answered

    def stream(self, on):
        if on == self.streaming:
            return
        self.streaming, self.unheard, self.late = on, 0, False
        self.phone.note('stream', 'starts' if on else 'stops')
        if on:
            threading.Thread(target=self.sender, args=(self.media,), daemon=True).start()

    def sender(self, channel):
        """Packets at the speed of the car's clock. With ours a slow guest gets more music for each of its
        seconds, which makes it slower still. A phone that is late does not catch up by a burst."""
        song(self.number)
        count, clock, due = 0, 0, self.phone.clock()
        while True:
            with self.phone.lock:
                if not self.streaming or channel is not self.media:
                    return
                frames = song(self.number)
                room = min(15, (channel.mtu - 13) // len(frames[0]))
                part = [frames[(self.sent + i) % len(frames)] for i in range(room)]
                self.sent += room
                late = self.unheard >= BEHIND or not self.phone.room()
                if late != self.late:
                    self.late = late
                    self.phone.note('the car', 'does not keep up' if late else 'listens again')
                if self.playing and not late:       # else this sound is lost, as on a bad link
                    channel.send(struct.pack('>BBHIIB', 0x80, 0x60, count & 0xffff, clock & 0xffffffff, 1, room) + b''.join(part))
                    if not count % 4:
                        self.unheard += 1
                        self.phone.echo()
                before, self.place = self.place, self.place + room * 128 / RATE
                if self.place >= SONGS[self.number][4]:
                    self.skip(1)
                elif int(before) != int(self.place):
                    self.tell(5, self.position())
            count, clock = count + 1, clock + room * 128
            now = self.phone.clock()
            due = min(max(due + room * 128 / RATE, now - .5), now + 1)
            while self.streaming and self.phone.clock() < due:
                time.sleep(.01)

    # --- remote control (AVRCP) --------------------------------------------------------------
    EVENTS = (1, 2, 5, 8)               # playing, song, position, settings
    NAMES = {0x44: 'play', 0x45: 'stop', 0x46: 'pause', 0x4b: 'next', 0x4c: 'previous', 0x48: 'back', 0x49: 'forward'}

    def pdu(self, label, code, number, body, answer=True):
        self.remote.send(bytes([label << 4 | (2 if answer else 0), 0x11, 0x0e, code, 0x48, 0, 0, 0x19, 0x58, number, 0]) +
                         struct.pack('>H', len(body)) + body)

    def tell(self, event, body):
        label = self.waiting.pop(event, None)
        if label is not None and self.remote:
            self.pdu(label, 0x0d, 0x31, bytes([event]) + body)

    def state(self, event):
        return {1: bytes([1 if self.playing else 2]), 2: self.track(), 5: self.position(), 8: self.values()}[event]

    def values(self):
        return bytes([len(self.settings)]) + bytes(x for pair in sorted(self.settings.items()) for x in pair)

    def details(self, wanted):
        title, artist, album, genre, seconds, _ = SONGS[self.number]
        texts = {1: title, 2: artist, 3: album, 4: str(self.number + 1), 5: str(len(SONGS)), 6: genre, 7: str(seconds * 1000)}
        chosen = [i for i in wanted or sorted(texts) if i in texts]
        return bytes([len(chosen)]) + b''.join(struct.pack('>IHH', i, 106, len(texts[i])) + texts[i].encode() for i in chosen)

    @staticmethod
    def named(pairs):
        pairs = list(pairs)
        return bytes([len(pairs)]) + b''.join(bytes([i, 0, 106, len(name)]) + name.encode() for i, name in pairs)

    def control(self, channel, data):
        label, body = data[0] >> 4, data[3:]
        if data[0] & 2:                         # an answer
            return
        kind, opcode = body[0], body[2]

        def answer(code, rest):
            channel.send(bytes([label << 4 | 2]) + data[1:3] + bytes([code]) + body[1:2] + rest)
        if opcode == 0x30:
            return answer(0x0c, b'\x30\7\x48\0\x19\x58')
        if opcode == 0x31:
            return answer(0x0c, b'\x31\7\x48\xff\xff\xff')
        if opcode == 0x7c:
            key = body[3] & 0x7f
            known = key in self.NAMES
            answer(9 if known else 8, body[2:])
            if known and not body[3] & 0x80:
                self.phone.note('the car asks for', self.NAMES[key])
                if key in (0x44, 0x45, 0x46):
                    self.play(key == 0x44)
                elif key in (0x4b, 0x4c):
                    self.skip(1 if key == 0x4b else -1)
            elif not known:
                self.phone.refuse(f'remote control key {key:02x}')
            return
        if opcode or body[3:6] != b'\0\x19\x58':
            self.phone.refuse(f'remote control operation {opcode:02x}')
            return answer(8, body[2:])
        number, value = body[6], body[10:10 + struct.unpack_from('>H', body, 8)[0]]
        code, reply = 0x0c, None
        if number == 0x10:
            if value == b'\2':
                reply = b'\2\1\0\x19\x58'
            elif value == b'\3':
                reply = bytes([3, len(self.EVENTS), *self.EVENTS])
        elif number == 0x11:
            reply = bytes([len(self.settings), *sorted(self.settings)])
        elif number == 0x12:
            reply = {2: b'\3\1\2\3', 3: b'\2\1\2'}.get(value[0])
        elif number == 0x13:
            chosen = [(i, self.settings[i]) for i in value[1:] if i in self.settings]
            reply = bytes([len(chosen)]) + bytes(x for pair in chosen for x in pair)
        elif number == 0x14:
            code, reply = 9, b''
            for i in range(1, len(value) - 1, 2):
                if value[i] in self.settings:
                    self.settings[value[i]] = value[i + 1]
            self.phone.note('repeat', self.settings[2], 'shuffle', self.settings[3])
        elif number == 0x15:                    # names of the settings, then of their values
            names = {2: 'Repeat', 3: 'Shuffle'}
            reply = self.named((i, names[i]) for i in value[1:] if i in names)
        elif number == 0x16:
            names = {2: ('Off', 'One', 'All'), 3: ('Off', 'All')}.get(value[0], ())
            reply = self.named((i, names[i - 1]) for i in value[2:] if 0 < i <= len(names))
        elif number in (0x17, 0x18):            # the car's character sets, its battery
            reply = b''
        elif number == 0x20:
            reply = self.details([int.from_bytes(value[i:i + 4], 'big') for i in range(9, len(value) - 3, 4)])
        elif number == 0x30:
            reply = struct.pack('>IIB', SONGS[self.number][4] * 1000, int(self.place * 1000), 1 if self.playing else 2)
        elif number == 0x31 and value[0] in self.EVENTS:
            self.waiting[value[0]] = label
            code, reply = 0x0f, value[:1] + self.state(value[0])
        if reply is None:
            self.phone.refuse(f'remote control request {number:02x}', value[:1].hex())
            return self.pdu(label, 8 if kind == 1 else 0x0a, number, b'\0' if number > 0x31 else b'\1')
        self.pdu(label, code, number, reply)
        if number == 0x14:
            self.tell(8, self.values())
