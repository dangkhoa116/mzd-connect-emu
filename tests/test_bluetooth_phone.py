"""The Bluetooth stand-in against a tiny car: pairing, services, calls, phone book, refusals."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import bluetooth_phone as bt                                            # noqa: E402


class Car:
    """The guest's side of the serial port, just enough to use every layer once."""

    def __init__(self):
        self.phone = bt.Phone(Path('unused'))
        self.phone.write = self.take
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
        self.assertEqual(bt.element(ask(0x110a)[0])[1], [])             # no music service
        self.assertEqual(self.car.l2cap(cid, b'\6\0\1\0\1\0')[0][0], 1)
        self.assertEqual(self.car.open(0x19, 0x41)[1], 2)
        self.assertIn('L2CAP service 0019', self.car.phone.refused)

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


if __name__ == '__main__':
    unittest.main()
