"""Integrity checks for externally supplied VIP S-record input."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('mcu_image', Path(__file__).resolve().parents[1] / 'scripts/prepare-mcu-image.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def record(kind, address, payload=b''):
    width = {'0': 2, '1': 2, '2': 3, '3': 4, '9': 2}[kind]
    body = bytes([width + len(payload) + 1]) + address.to_bytes(width, 'big') + payload
    return 'S' + kind + (body + bytes([255 - sum(body) % 256])).hex().upper() + '\n'


def fixture(extra=''):
    return (record('0', 0, b'test') + record('2', 0x10000, b'\x04') +
            record('2', 0xffffc, bytes.fromhex('000001ff')) + extra + record('9', 0)).encode()


class Records(unittest.TestCase):
    def test_reset_uses_vector(self):
        result = module.inspect_srec(fixture())
        self.assertEqual(result['reset_pc'], 0x10000)
        self.assertEqual(result['loaded_bytes'], 5)

    def test_checksum_rejected(self):
        bad = bytearray(fixture())
        offset = bad.index(b'\n') - 1
        bad[offset] = ord('1') if bad[offset] == ord('0') else ord('0')
        with self.assertRaises(ValueError):
            module.inspect_srec(bad)

    def test_conflicting_overlap_rejected(self):
        with self.assertRaises(ValueError):
            module.inspect_srec(fixture(record('2', 0x10000, b'\x05')))

    def test_identical_overlap_allowed(self):
        self.assertEqual(module.inspect_srec(fixture(record('2', 0x10000, b'\x04')))['loaded_bytes'], 5)

    def test_bus_bound_rejected(self):
        with self.assertRaises(ValueError):
            module.inspect_srec(fixture(record('3', 0x100000, b'\x04')))

    def test_missing_reset_rejected(self):
        with self.assertRaises(ValueError):
            module.inspect_srec(record('2', 0x10000, b'\x04').encode())


if __name__ == '__main__':
    unittest.main()
