"""The live CAN bridge on the kernel's virtual CAN, in a private network: no adapter, no car."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import can_bridge

INSIDE = r'''
import socket, struct, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import can_bridge
def frame(i, data): return struct.pack('=IB3x8s', i, len(data), data)
def listen():
    s = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW); s.bind(('vcan0',)); s.settimeout(3); return s
for transmit in (False, True):
    bus, bridge = listen(), can_bridge.Bridge({0: 'vcan0'}, transmit)
    peer = subprocess.Popen([sys.argv[2], str(bridge.fd)], pass_fds=(bridge.fd,))
    bus.send(frame(0x100, b'other')); bus.send(frame(0x321, b'\1\2\3'))
    assert peer.wait(20) == 0
    try: answer = bus.recv(16)
    except TimeoutError: answer = None
    assert answer == (frame(0x322, b'\3\2\1') if transmit else None), answer
    time.sleep(.2); bridge.close(); bus.close()
    assert bridge.counts['received'] == 2 and bridge.counts['transmitted'] == transmit, bridge.counts
    assert bridge.counts['not transmitted'] == (not transmit), bridge.counts
try: can_bridge.Bridge({0: 'lo'}, True)
except (ValueError, OSError): pass
else: raise SystemExit('transmission to a foreign interface was allowed')
print('ok')
'''


class BridgeTests(unittest.TestCase):
    def test_interface_names(self):
        self.assertEqual(can_bridge.parse('1=can0'), (1, 'can0'))
        for text in ('can0', '2=can0', '0=', '0=' + 'x' * 16):
            with self.assertRaises(ValueError):
                can_bridge.parse(text)

    def test_virtual_bus(self):
        private = ['unshare', '-rn', 'sh', '-c', 'ip link add vcan0 type vcan && ip link set vcan0 up && exec "$@"', 'sh']
        if not shutil.which('unshare') or subprocess.run([*private, 'true'], capture_output=True).returncode:
            self.skipTest('no private network with a virtual CAN here')
        with tempfile.TemporaryDirectory() as folder:
            peer = Path(folder) / 'peer'
            subprocess.run(['gcc', '-O1', '-w', '-I' + str(ROOT / 'src'), '-o', str(peer), str(ROOT / 'tests/mcu-can-live.c')], check=True)
            done = subprocess.run([*private, sys.executable, '-c', INSIDE, str(ROOT / 'scripts'), str(peer)],
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout), (0, 'ok\n'), done.stderr)


if __name__ == '__main__':
    unittest.main()
