import functools
import importlib.util
import operator
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('check', Path(__file__).parents[1] / 'scripts/check-traffic-alert.py')
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)
addon = check.addon


class AddonLab(unittest.TestCase):
    def test_partitions(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'a').write_bytes(b'a' * addon.MIB + bytes(addon.MIB))
            (folder / 'b').write_bytes(b'b' * addon.MIB)
            addon.partitions(folder / 'disk', 8, [(0x83, folder / 'a'), (0x0c, folder / 'b')])
            disk = (folder / 'disk').read_bytes()
            self.assertEqual(len(disk), 8 * addon.MIB)
            self.assertEqual(disk[510:512], b'\x55\xaa')
            for index, (kind, start, length, byte) in enumerate([(0x83, 1, 2, b'a'), (0x0c, 3, 1, b'b')]):
                entry = disk[446 + index * 16:462 + index * 16]
                self.assertEqual((entry[4], *struct.unpack('<II', entry[8:])), (kind, start * 2048, length * 2048))
                self.assertEqual(disk[start * addon.MIB:start * addon.MIB + 1], byte)
            with self.assertRaises(ValueError):
                addon.partitions(folder / 'small', 3, [(0x83, folder / 'a'), (0x0c, folder / 'b')])

    def test_receiver_sentences(self):
        car = addon.Receiver(Path('.'), 11.1, 106.99999999, 54, 1798000000)
        lines = car.fix(3.9).split('\r\n')
        self.assertEqual(lines.pop(), '')
        for line in lines:
            body, value = line[1:].split('*')
            self.assertEqual(functools.reduce(operator.xor, body.encode()), int(value, 16))
        # 60 minutes must become a full degree.
        self.assertEqual(lines[0].split(',')[1:9], ['042643.000', 'A', '1106.0000', 'N', '10700.0000', 'E', '29.16', '90.0'])

    def test_receiver_moves(self):
        car = addon.Receiver(Path('.'), 11.1, 106.6, 36, 1798000000)
        car.sending = False
        for line in (b'10.0', b'noise', b'12.0'):
            car.second(None, line)
        self.assertAlmostEqual((car.longitude - 106.6) * 111320 * .98129, 20, places=2)

    def test_receiver_follows_a_route(self):
        car = addon.Receiver(Path('.'), 0, 0, 36, 1798000000)
        north, east = 30 * addon.METRE, 40 * addon.METRE
        car.sending, car.route = False, [(0, 0), (north, 0), (north, east)]
        places = []
        for second in range(9):
            car.second(None, b'%d' % second)
            places.append((round(car.latitude / addon.METRE), round(car.longitude / addon.METRE), round(car.heading), car.kmh))
        self.assertEqual(places[1:5], [(10, 0, 0, 36), (20, 0, 0, 36), (30, 0, 0, 36), (30, 10, 90, 36)])
        self.assertEqual(places[7:], [(30, 40, 90, 0), (30, 40, 90, 0)])

    def test_road_map(self):
        data = check.road_map(11100000, 106618000, 106622000, [(0, 60), (106620000, 50)], [(106621000, 10, 60)])
        magic, _, cells, index, size, _ = struct.unpack_from('<8s5I', data)
        self.assertEqual((magic, cells, index, size), (b'SPDMAP1\0', 2, 32, 10000))
        key, offset, length = struct.unpack_from('<III', data, 32 + 12)
        self.assertEqual((key, offset + length), (1110 * 65536 + 10662, len(data)))
        self.assertEqual(struct.unpack_from('<HH', data, offset)[1], 1)
        self.assertEqual(data[-10:], (1000).to_bytes(3, 'little') + bytes(3) + bytes([10, 60, 90, 0]))
        self.assertEqual(struct.unpack_from('<HH', data, struct.unpack_from('<I', data, 36)[0])[1], 0)


if __name__ == '__main__':
    unittest.main()
