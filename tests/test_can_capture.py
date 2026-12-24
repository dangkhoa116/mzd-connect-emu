"""SocketCAN ABI fixtures only; no physical adapter or bus claim."""
import importlib.util
from pathlib import Path
import struct
import unittest

spec=importlib.util.spec_from_file_location('capture_can',Path(__file__).resolve().parents[1]/'scripts/capture-can-input.py')
capture=importlib.util.module_from_spec(spec);spec.loader.exec_module(capture)


class CaptureTests(unittest.TestCase):
    def test_standard_extended_and_remote_dlc(self):
        self.assertEqual(capture.input_line(struct.pack('=IB3x8s',0x321,3,b'\x10\x20\x30'),.5,0,1000,2000),'2500 0 321 0 102030\n')
        self.assertEqual(capture.decode_frame(struct.pack('=IB3x8s',0x80012345,1,b'\x5a')),(0x12345,1,b'\x5a'))
        self.assertEqual(capture.input_line(struct.pack('=IB3x8s',0x40000321,4,b'ignored'),0,1,1000,2000),'2000 1 321 2 00000000\n')

    def test_rejects_error_fd_invalid_dlc_identifier_and_budget(self):
        for packet in (bytes(72),struct.pack('=IB3x8s',0x20000001,0,b''),
                       struct.pack('=IB3x8s',0x123,9,b''),struct.pack('=IB3x8s',0x800,1,b'')):
            with self.assertRaises(ValueError):capture.decode_frame(packet)
        with self.assertRaises(ValueError):capture.input_line(bytes(16),1,0,100,1_000_000_000)


if __name__=='__main__':unittest.main()
