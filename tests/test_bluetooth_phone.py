"""The Bluetooth stand-in against a tiny car: pairing, services, calls, phone book, refusals."""
from array import array
import math
from pathlib import Path
import struct
import sys
import unittest
import unittest.mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import bluetooth_music as music                                         # noqa: E402
import bluetooth_phone as bt                                            # noqa: E402


def decode(frames):
    """A plain SBC decoder, for what the phone sends. The sound comes 73 samples late."""
    sound, at = [0.0] * (len(frames) * 128 + 80), 0
    waves = [[math.cos((band + .5) * (k + 4) * math.pi / 8) for k in range(16)] for band in range(8)]
    for frame in frames:
        assert frame[:2] == b'\x9c\x33' and frame[3] == music.check(frame[1:3] + frame[4:8])
        factors = [frame[4 + b // 2] >> (0 if b % 2 else 4) & 15 for b in range(8)]
        bits, left, data = music.allocate(factors, frame[2]), (len(frame) - 8) * 8, int.from_bytes(frame[8:], 'big')
        assert sum(bits) * 16 == left
        for _ in range(16):
            row = []
            for b in range(8):
                left -= bits[b]
                steps = (1 << bits[b]) - 1
                row.append((2 << factors[b]) * ((2 * (data >> left & steps) + 1) / steps - 1) if steps else 0)
            for n, tap in enumerate(music.WINDOW):
                value = 8 * tap * sum(r * w[n % 16] for r, w in zip(row, waves))
                sound[at + n] += value if n // 16 % 2 else -value
            at += 8
    return sound


class Car:
    """The guest's side of the serial port, just enough to use every layer once."""

    def __init__(self):
        self.phone = bt.Phone(Path('unused'))
        self.phone.write = self.take
        self.phone.room = lambda: True
        self.phone.air.put = lambda item: self.take(item[1])        # no radio delay here
        self.events, self.frames = [], []

    def take(self, data):
        while data:
            if data[0] == 4:
                size = 3 + data[2]
                self.events.append((data[1], data[3:size]))
            else:
                size = 5 + struct.unpack_from('<H', data, 3)[0]
                self.frames.append(data[9:size])
            data = data[size:]

    def command(self, opcode, body=b''):
        self.events = []
        self.phone.feed(struct.pack('<BHB', 1, opcode, len(body)) + body)
        return self.events

    def l2cap(self, cid, data):
        self.frames = []
        self.phone.feed(struct.pack('<BHHHH', 2, 0x2001, len(data) + 4, len(data), cid) + data)
        return self.frames

    def open(self, psm, ours):
        answer = self.l2cap(1, struct.pack('<BBHHH', 2, 1, 4, psm, ours))[0]
        theirs, _, result, _ = struct.unpack_from('<HHHH', answer, 4)
        if not result:
            self.l2cap(1, struct.pack('<BBHHH', 4, 2, 4, theirs, 0))
        return theirs, result

    def pair(self):
        self.command(0x0c1a, b'\3')
        self.phone.connect()
        assert self.events[-1][0] == 4
        events = self.command(0x0409, bt.PHONE + b'\0')
        assert [code for code, _ in events] == [0x0f, 3, 0x32, 0x31]
        events = self.command(0x042b, bt.PHONE + b'\1\0\3')
        assert struct.unpack_from('<I', events[-1][1], 6)[0] == bt.NUMBER
        return self.command(0x042c, bt.PHONE)

    # RFCOMM, as the side that opens the multiplexer.
    def frame(self, dlci, control, body=b'', credit=None):
        head = bytes([dlci << 2 | 3, control])
        size = bytes([len(body) << 1 | 1]) if len(body) < 128 else struct.pack('<H', len(body) << 1)
        check = bt.crc(head if control & 0xef == 0xef else head + size)
        self.said = b''
        answers = self.l2cap(self.mux, head + size + (bytes([credit]) if credit is not None else b'') + body + bytes([check]))
        for answer in answers:
            at = 3 if answer[2] & 1 else 4
            length = (answer[2] >> 1) if at == 3 else (answer[2] | answer[3] << 8) >> 1
            if answer[0] >> 2 and answer[1] in (0xef, 0xff):
                at += answer[1] == 0xff
                self.said += answer[at:at + length]
        return answers

    def serial(self, channel, credits=30):
        if not hasattr(self, 'mux'):
            self.mux = self.open(3, 0x50)[0]
            assert self.frame(0, 0x3f)[0][1] == 0x73
        self.frame(0, 0xef, bytes([0x83, 17]) + struct.pack('<BBBBHBB', channel << 1, 0xf0, 0, 0, 600, 0, credits))
        return self.frame(channel << 1, 0x3f)[0][1]

    def at(self, line):
        self.frame(bt.HFP_AG << 1, 0xff, line.encode() + b'\r', credit=5)
        return self.said.decode()


class BluetoothPhone(unittest.TestCase):
    def setUp(self):
        self.car = Car()

    def test_crc(self):
        self.assertEqual(bt.crc(bytes.fromhex('033f01')), 0x1c)          # the known first frame

    def test_controller(self):
        self.assertEqual(self.car.command(0x0c03), [(0x0e, b'\1\3\x0c\0')])
        self.assertEqual(self.car.command(0xff36, bytes(4)), [(0x0e, b'\1\x36\xff\0')])
        self.assertEqual(self.car.command(0x1009)[0][1][4:], bt.CAR)
        # Split and joined packets, and noise before a packet.
        self.car.events = []
        for byte in b'\0\1\3\x0c\0\1\3\x0c\0':
            self.car.phone.feed(bytes([byte]))
        self.assertEqual(len(self.car.events), 2)
        self.assertEqual(self.car.command(0x2005)[0][1][3], 1)          # unknown: refused, and listed
        self.assertIn('HCI command 2005', self.car.phone.refused)

    def test_pairing(self):
        with self.assertRaises(RuntimeError):
            self.car.phone.connect()                                    # the car is not visible
        events = self.car.pair()
        self.assertEqual([code for code, _ in events], [0x0e, 0x36, 0x18, 8])
        self.assertTrue(self.car.phone.paired)
        # Next time the key is enough; a wrong key is not.
        self.car.phone.leave()
        self.car.phone.connect()
        self.assertEqual(self.car.command(0x0409, bt.PHONE + b'\0')[-1][0], 0x17)
        self.assertEqual([c for c, _ in self.car.command(0x040b, bt.PHONE + bytes(16))], [0x0e])
        self.assertEqual([c for c, _ in self.car.command(0x040b, bt.PHONE + bt.KEY)], [0x0e, 8])

    def test_pairing_refused(self):
        self.car.command(0x0c1a, b'\3')
        self.car.phone.connect()
        self.car.command(0x0409, bt.PHONE + b'\0')
        self.car.command(0x042b, bt.PHONE + b'\1\0\3')
        self.assertEqual(self.car.command(0x042d, bt.PHONE)[-1][1][0], 5)
        self.assertFalse(self.car.phone.paired)

    def test_services(self):
        self.car.pair()
        cid, _ = self.car.open(1, 0x40)

        def ask(service, most=500, more=b'\0'):
            body = bt.seq(bt.uuid(service)) + struct.pack('>H', most) + bt.seq(bt.uint(0xffff, 4)) + more
            answer = self.car.l2cap(cid, struct.pack('>BHH', 6, 7, len(body)) + body)[0]
            size = struct.unpack_from('>H', answer, 5)[0]
            return answer[7:7 + size], answer[7 + size:]
        whole, more = ask(0x111f)
        self.assertEqual(more, b'\0')
        record = bt.element(whole)[1][0]
        self.assertEqual(record[record.index(4) + 1], [[0x100], [3, bt.HFP_AG]])
        parts, more = b'', b'\0'
        while True:
            part, more = ask(0x111f, 20, more)
            parts += part
            if more == b'\0':
                break
        self.assertEqual(parts, whole)
        self.assertEqual(bt.element(ask(0x1105)[0])[1], [])             # no file service
        self.assertEqual(self.car.l2cap(cid, b'\6\0\1\0\1\0')[0][0], 1)
        self.assertEqual(self.car.open(0x0f, 0x41)[1], 2)
        self.assertIn('L2CAP service 000f', self.car.phone.refused)

    def test_calls(self):
        car, phone = self.car, self.car.phone
        car.pair()
        self.assertEqual(car.serial(bt.HFP_AG), 0x73)
        with self.assertRaises(RuntimeError):
            phone.ring()                                                # not set up yet
        self.assertIn('+BRSF:', car.at('AT+BRSF=111'))
        self.assertIn('("callsetup",(0-3))', car.at('AT+CIND=?'))
        self.assertIn('+CIND: 1,0,0,0,4,0,3', car.at('AT+CIND?'))
        self.assertEqual(car.at('AT+CMER=3,0,0,1'), '\r\nOK\r\n')
        self.assertEqual(car.at('AT+CLIP=1'), '\r\nOK\r\n')
        self.assertEqual(car.at('ATA'), '\r\nERROR\r\n')                # nothing rings
        self.assertEqual(car.at('ATD0900000002;'), '\r\nOK\r\n\r\n+CIEV: 3,2\r\n')
        self.assertIn(',0,3,0,0,"0900000002"', car.at('AT+CLCC'))
        phone.pick_up()
        self.assertIn('+CIND: 1,1,0', car.at('AT+CIND?'))
        self.assertEqual(car.command(0x0429, bt.PHONE + bytes(15))[-1][0], 0x2c)
        car.events = []
        self.assertIn('+CIEV: 2,0', car.at('AT+CHUP'))
        self.assertIn((5, struct.pack('<BHB', 0, bt.SCO, 0x13)), car.events)
        self.assertEqual(car.at('AT+XYZ'), '\r\nERROR\r\n')
        self.assertIn('AT command AT+XYZ', phone.refused)

    def test_phone_book(self):
        car = self.car
        car.pair()
        self.assertEqual(car.serial(bt.PBAP_PSE), 0x73)

        def ask(code, body):
            car.frame(bt.PBAP_PSE << 1, 0xff, struct.pack('>BH', code, 3 + len(body)) + body, credit=9)
            return car.said
        target = bytes.fromhex('796135f0f0c511d809660800200c9a66')
        self.assertEqual(ask(0x80, b'\x10\0\1\0\x46\0\x13' + bytes(16))[0], 0xc4)
        self.assertEqual(ask(0x80, b'\x10\0\1\0\x46\0\x13' + target)[0], 0xa0)

        def get(name, extra=b''):
            title = (name + '\0').encode('utf-16-be')
            kind = b'x-bt/phonebook\0'
            head = (b'\xcb\0\0\0\1\1' + struct.pack('>H', 3 + len(title)) + title + b'\x42' +
                    struct.pack('>H', 3 + len(kind)) + kind + extra)
            answer, book = ask(0x83, head), b''
            while True:
                at = 3
                while at < len(answer):
                    size = struct.unpack_from('>H', answer, at + 1)[0]
                    if answer[at] in (0x48, 0x49):
                        book += answer[at + 3:at + size]
                    at += size
                if answer[0] != 0x90:
                    return answer, book.decode()
                answer = ask(0x83, b'\xcb\0\0\0\1')
        self.assertIn(b'\x08\2\0\4', get('telecom/pb.vcf', b'\x4c\0\7\4\2\0\0')[0])    # only the count
        book = get('telecom/pb.vcf')[1]
        self.assertEqual(book.count('BEGIN:VCARD'), 4)
        self.assertIn('TEL;CELL:0900000002', book)
        self.assertIn('MISSED', get('telecom/mch.vcf')[1])
        self.assertEqual(get('telecom/other.vcf')[0][0], 0xc4)


    # --- music -------------------------------------------------------------------------------
    def test_sound(self):
        wanted = music.tune(music.SONGS[0][5])[:2900]
        sound = decode(music.song(0)[:24])
        wrong = sum((sound[i + 73] - wanted[i]) ** 2 for i in range(100, 2900))
        self.assertGreater(10 * math.log10(sum(v * v for v in wanted[100:]) / wrong), 40)
        noise = array('h', (hash((i, 7)) % 60000 - 30000 for i in range(1280)))         # no value leaves its place
        self.assertEqual({len(frame) for frame in music.encode(noise, 53)}, {114})
        self.assertEqual({len(frame) for frame in music.encode(array('h', bytes(512)))}, {64})

    def stream(self):
        """The car opens the stream's two channels and the remote control."""
        car = self.car
        car.pair()
        signal, _ = car.open(0x19, 0x60)
        self.assertEqual(car.l2cap(signal, b'\x10\1'), [b'\x12\1\4\0'])
        self.assertIn(b'\7\6\0\0\x88\x16', car.l2cap(signal, b'\x20\2\4')[0])
        self.assertEqual(car.l2cap(signal, b'\x30\3\4\4\1\0\7\6\0\0\x11\x15\2\x35')[0], b'\x33\3\7\xc1')   # 48 kHz: no
        self.assertEqual(car.l2cap(signal, b'\x30\3\4\4\1\0\7\6\0\0\x88\x16\2\x20'), [b'\x32\3'])
        self.assertEqual(car.l2cap(signal, b'\x40\6\4'), [b'\x42\6'])
        car.open(0x19, 0x61)
        return signal, car.open(0x17, 0x62)[0]

    def test_music(self):
        car, phone = self.car, self.car.phone
        started = []
        phone.music.sender = started.append
        with self.assertRaises(RuntimeError):
            phone.play()                                                # no music link
        signal, remote = self.stream()

        def press(key):
            return car.l2cap(remote, b'\x00\x11\x0e\0\x48\x7c' + bytes([key, 0]))

        def ask(number, value, kind=1, label=0):
            head = bytes([label << 4, 0x11, 0x0e, kind, 0x48, 0, 0, 0x19, 0x58, number, 0]) + struct.pack('>H', len(value))
            return car.l2cap(remote, head + value)
        self.assertIn(b'First Song', ask(0x20, bytes(9))[0])
        self.assertEqual(ask(0x31, b'\1\0\0\0\0', 3, 5)[0][-2:], b'\1\2')          # paused now, tell me later
        ask(0x31, b'\2\0\0\0\0', 3, 6)
        frames = press(0x44)
        self.assertEqual(frames[0][3], 9)
        self.assertEqual((frames[1][0] >> 4, frames[1][3], frames[1][-2:]), (5, 0x0d, b'\1\1'))      # later: playing
        self.assertEqual(frames[2][1:], b'\7\4')                        # the phone asks to start the stream
        car.l2cap(signal, bytes([frames[2][0] | 2, 7]))
        self.assertTrue(phone.music.streaming)
        self.assertEqual(press(0xc4)[0][3], 9)                          # the key is let go: nothing more
        self.assertEqual(press(0x4b)[1][3], 0x0d)
        self.assertIn(b'Second Song', ask(0x20, bytes(9))[0])
        self.assertEqual(press(0x46)[-1][1:], b'\x09\4')
        car.l2cap(signal, b'\x22\x09')
        self.assertFalse(phone.music.streaming)
        self.assertEqual(press(0x05)[0][3], 8)
        self.assertEqual(ask(0x99, b'\0')[0][3], 8)
        self.assertEqual(ask(0x14, b'\1\3\2', 0)[0][3], 9)
        self.assertEqual(phone.music.settings[3], 2)
        self.assertIn(b'Shuffle', ask(0x15, b'\1\3')[0])
        self.assertIn(b'Off', ask(0x16, b'\2\2\1\2')[0])

    def test_late_car(self):
        """Music waits for a car that does not answer the echoes, and goes on when it does."""
        self.stream()
        phone, player, sent, now = self.car.phone, self.car.phone.music, [], [0]
        phone.clock = lambda: now[0]

        def rounds(count, answers):
            before = len(sent)

            def sleep(_):
                asked = [f for f in self.car.frames if f[:1] == b'\x08']
                sent.extend(f for f in self.car.frames if f[:2] == b'\x80\x60')
                # Just longer than a packet (byte 12: its frames), so one wait for each.
                now[0] += (sent[-1][12] if sent else 1) * 128 / music.RATE + 1e-6
                self.car.frames = []
                for _ in asked if answers else ():
                    self.car.l2cap(1, b'\x09\x50\0\0')
                rounds.left -= 1
                player.streaming = rounds.left > 0
            rounds.left, player.streaming = count, True
            with unittest.mock.patch.object(music.time, 'sleep', sleep):
                player.sender(player.media)
            return len(sent) - before
        self.assertEqual(rounds(5, True), 0)            # nothing is played
        player.playing = True
        self.assertEqual(rounds(40, True), 40)
        self.assertLessEqual(rounds(40, False), 12)
        self.assertEqual(rounds(10, False), 0)
        self.car.l2cap(1, b'\x09\x50\0\0')
        self.assertGreater(rounds(10, True), 0)
        phone.room = lambda: False
        self.assertEqual(rounds(10, True), 0)
        said = [text for _, text in phone.events if text.startswith('the car ')]
        self.assertEqual(said[-3:], ['the car does not keep up', 'the car listens again', 'the car does not keep up'])

    # --- messages ----------------------------------------------------------------------------
    def test_car_clock(self):
        phone = bt.Phone(Path('unused'))
        with unittest.mock.patch.object(bt.time, 'monotonic') as ours:
            ours.return_value = 100.0
            self.assertEqual(phone.clock(), 100)            # no guest has told its time: our own
            for ours.return_value, uptime in ((100.0, 50.0), (102.0, 51.0), (104.0, 52.0)):
                phone.second(uptime)
            self.assertEqual(phone.clock(), 52)
            ours.return_value = 105.0
            self.assertEqual(phone.clock(), 52.5)           # half speed
            ours.return_value = 160.0
            self.assertEqual(phone.clock(), 54)             # a silent guest: it stands still

    def test_messages(self):
        car, phone = self.car, self.car.phone
        car.pair()
        self.assertEqual(car.serial(bt.MAP_MSE), 0x73)

        def ask(code, body):
            car.frame(bt.MAP_MSE << 1, 0xff, struct.pack('>BH', code, 3 + len(body)) + body, credit=9)
            return car.said

        def get(kind, name='', extra=b'', code=0x83, body=b''):
            title = (name + '\0').encode('utf-16-be') if name else b''
            answer = ask(code, b'\xcb\0\0\0\1' + bt.header(1, title) + bt.header(0x42, kind.encode() + b'\0') +
                         (bt.header(0x4c, extra) if extra else b'') + body)
            text = bt.headers(answer[3:]).get(0x48, b'') + bt.headers(answer[3:]).get(0x49, b'')
            while answer[0] == 0x90:
                answer = ask(0x83, b'')
                text += bt.headers(answer[3:]).get(0x48, b'') + bt.headers(answer[3:]).get(0x49, b'')
            return answer[0], text.decode()
        self.assertEqual(ask(0x80, b'\x10\0\1\0' + bt.header(0x46, bt.NEWS))[0], 0xc4)
        self.assertEqual(ask(0x80, b'\x10\0\1\0' + bt.header(0x46, bt.SERVER))[0], 0xa0)
        for name in ('telecom', 'msg'):
            self.assertEqual(ask(0x85, b'\2\0' + bt.header(1, (name + '\0').encode('utf-16-be')))[0], 0xa0)
        self.assertEqual(ask(0x85, b'\2\0' + bt.header(1, b'\0x\0\0'))[0], 0xc4)
        self.assertIn('<folder name="inbox"/>', get('x-obex/folder-listing')[1])
        code, listing = get('x-bt/MAP-msg-listing', 'inbox')
        self.assertEqual((code, listing.count('<msg ')), (0xa0, 2))
        self.assertEqual(get('x-bt/MAP-msg-listing', 'inbox', b'\6\1\1')[1].count('<msg '), 1)       # unread only
        handle = listing.partition('handle="')[2][:16]
        text = get('x-bt/message', handle)[1]
        body = text.partition('LENGTH:')[2]
        size, _, body = body.partition('\r\n')
        self.assertEqual(int(size), len(body.partition('END:BBODY')[0].encode()))
        self.assertEqual(get('x-bt/message', 'FFFF')[0], 0xc4)
        self.assertIn('messages request x-bt/message', phone.refused)
        # Read, deleted, and one from the car.
        self.assertEqual(get('x-bt/messageStatus', handle, b'\x17\1\0\x18\1\1', 0x82, bt.header(0x49, b'0'))[0], 0xa0)
        self.assertTrue(phone.messages.find(handle)['read'])
        self.assertEqual(get('x-bt/messageStatus', handle, b'\x17\1\1\x18\1\1', 0x82, bt.header(0x49, b'0'))[0], 0xa0)
        self.assertEqual(len(phone.messages.kept['inbox']), 1)
        said = ('BEGIN:BMSG\r\nBEGIN:BENV\r\nBEGIN:VCARD\r\nTEL:0900000003\r\nEND:VCARD\r\nBEGIN:BBODY\r\nBEGIN:MSG\r\n'
                'On my way\r\nEND:MSG\r\nEND:BBODY\r\nEND:BENV\r\nEND:BMSG\r\n').encode()
        self.assertEqual(get('x-bt/message', 'outbox', b'\x14\1\1', 0x82, bt.header(0x49, said))[0], 0xa0)
        self.assertEqual(phone.messages.kept['sent'][0]['text'], 'On my way')
        self.assertEqual(phone.messages.kept['sent'][0]['contact'], bt.CONTACTS[2])

    def test_news(self):
        """The car asks for news: the phone looks up its service, opens it on the same link and reports."""
        car, phone = self.car, self.car.phone
        car.pair()
        car.serial(bt.MAP_MSE)
        car.frames = []
        self.assertEqual(phone.messages.put('x-bt/MAP-NotificationRegistration', '', {0x0e: b'\1'}, b''), '')
        ours = struct.unpack_from('<H', car.frames[-1], 6)[0]
        asked = car.l2cap(1, struct.pack('<BBHHHHH', 3, 0x60 + ours % 15, 8, 0x77, ours, 0, 0))
        car.l2cap(1, struct.pack('<BBHHHBBH', 4, 9, 8, ours, 0, 1, 2, 672))
        self.assertEqual(car.frames[-1][0], 6)                          # a search for the service
        self.assertTrue(asked)
        record = bt.seq(bt.seq(bt.uint(4), bt.seq(bt.seq(bt.uuid(0x100)), bt.seq(bt.uuid(3), bt.uint(17, 1)), bt.seq(bt.uuid(8)))))
        car.l2cap(ours, struct.pack('>BHHH', 7, 0x77, 3 + len(record), len(record)) + record + b'\0')
        dlci = 17 << 1 | 1
        self.assertEqual(car.frames[-1][3:6], bytes([0x83, 17, dlci]))
        answers = car.frame(0, 0xef, bytes([0x81, 17]) + struct.pack('<BBBBHBB', dlci, 0xe0, 0, 0, 600, 0, 7))
        self.assertEqual((answers[-1][0] >> 2, answers[-1][1]), (dlci, 0x3f))
        car.frame(dlci, 0x73)
        self.assertEqual((car.said[0], car.said[-16:]), (0x80, bt.NEWS))
        phone.message('Hello')                                          # waits for the car's answer
        car.frame(dlci, 0xef, b'\xa0\0\x0c\x10\0\4\0\xcb\0\0\0\5')
        self.assertIn(b'\xcb\0\0\0\5', car.said)
        self.assertIn(b'type="NewMessage"', car.said)
        self.assertIn(phone.messages.kept['inbox'][0]['handle'].encode(), car.said)
        phone.leave()
        self.assertIsNone(phone.reporter)


if __name__ == '__main__':
    unittest.main()
