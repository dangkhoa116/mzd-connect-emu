"""Made-up update files for run-firmware.py: no firmware needed. Linux only."""
import contextlib
import gzip
import hashlib
import importlib.util
import io
from pathlib import Path
import struct
import sys
import tarfile
import tempfile
import threading
import unittest
import zipfile
from unittest import mock

SCRIPT = Path(__file__).parents[1] / 'scripts/run-firmware.py'
spec = importlib.util.spec_from_file_location('run_firmware', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
FILE, LINK, HARD, DEVICE = tarfile.REGTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE
VERSION = ('./jci/version.ini', FILE, b'JCI_SW_VER="MAZ_TEST"\nJCI_SW_VER_PATCH="A"\n')


class LiveFrame(unittest.TestCase):
    def test_reuse_only_unchanged_complete_frames_at_the_same_level(self):
        guest = module.Guest.__new__(module.Guest)
        guest.monitor = threading.Lock()
        guest.last_frame = None
        pixels = bytes(800 * 480 * 3)
        changed = pixels[:-1] + b'\x01'
        compressed = module.encode_png(changed, 6)
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(module.compositor, 'screendump'), \
                mock.patch.object(module.compositor, 'picture', side_effect=[pixels, pixels, None, changed, changed]), \
                mock.patch.object(module, 'encode_png', wraps=module.encode_png) as encode:
            guest.folder = Path(folder)
            first = guest.grab(1)
            self.assertEqual(guest.grab(1), first)
            self.assertIsNone(guest.grab(1))
            self.assertNotEqual(guest.grab(1), first)
            self.assertEqual(guest.grab(6), compressed)
            self.assertEqual(encode.call_count, 3)


class SerialWakeup(unittest.TestCase):
    def test_data_wakes_desk(self):
        guest = module.Guest.__new__(module.Guest)
        guest.serial_ready = threading.Event()
        guest.console = mock.Mock()
        guest.console.recv.side_effect = [b'CMUEMU_END 3 0\n', b'']
        guest.drain()
        self.assertTrue(guest.serial_ready.is_set())


def boot_image():
    kernel = bytearray(64)
    kernel[0x24:0x28] = struct.pack('<I', 0x016f2818)
    head = (b'TOOB' + struct.pack('<I', 1)).ljust(0x44, b'\0') + struct.pack('<5I', 20, 64, 1, 1, 2)
    return head.ljust(512, b'\0') + kernel


@unittest.skipUnless(sys.platform == 'linux', 'Linux file permissions')
class UpdateFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.up, self.out = self.folder / 'test.up', self.folder / 'out'

    def make(self, *entries, sums=None, cut=False, leave_out=None):
        raw, listed = io.BytesIO(), ''
        with tarfile.open(fileobj=raw, mode='w:gz') as tar:
            for name, kind, data in entries:
                member = tarfile.TarInfo(name)
                member.type, member.mode = kind, 0o750
                if kind == FILE:
                    member.size = len(data)
                    listed += f'{hashlib.md5(data).hexdigest()}  /tmp/rootfs/{name.removeprefix("./")}\n'
                    tar.addfile(member, io.BytesIO(data))
                else:
                    member.linkname = data
                    tar.addfile(member)
        body = raw.getvalue()
        parts = {module.BOOT: boot_image(), module.ROOT: body[:len(body) // 2] if cut else body,
                 module.SUMS: (listed if sums is None else sums).encode()}
        with zipfile.ZipFile(self.up, 'w') as archive:
            for name, data in parts.items():
                if name != leave_out:
                    archive.writestr(name, gzip.compress(data))

    def stopped(self, reason):
        text = io.StringIO()
        with mock.patch.object(sys, 'argv', ['run', '--up', str(self.up), '--out', str(self.out), '--prepare-only']), \
                mock.patch.object(module.shutil, 'which', return_value='/bin/true'), contextlib.redirect_stdout(text):
            self.assertEqual(module.main(), 1)
        self.assertIn('STOPPED: ', text.getvalue())
        self.assertIn(reason, text.getvalue())
        self.assertEqual(list(self.out.glob('*')) if self.out.exists() else [], [])
        self.assertEqual([path for path in self.folder.rglob('evil')], [])

    def test_good(self):
        self.make(VERSION, ('./bin/tool', FILE, b'x'), ('./lib', LINK, '/nowhere'))
        self.out.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            target, state = module.unpack(self.up, self.out)
            self.assertEqual(module.unpack(self.up, self.out), (target, state))
        self.assertEqual((state['version'], state['files_checked']), ('MAZ_TESTA', 2))
        self.assertEqual((target / 'rootfs/bin/tool').stat().st_mode & 0o777, 0o750)
        self.assertEqual((target / 'rootfs/lib').readlink(), Path('/nowhere'))
        self.make(VERSION)
        with self.assertRaisesRegex(module.Refused, 'another update'):
            module.unpack(self.up, self.out)

    def test_names_outside(self):
        for name in ('../evil', '/evil', './a/../../evil'):
            with self.subTest(name):
                self.make(VERSION, (name, FILE, b'x'))
                self.stopped('Unsafe name')

    def test_write_through_link(self):
        (self.folder / 'outside').mkdir()
        self.make(VERSION, ('./a', LINK, str(self.folder / 'outside')), ('./a/evil', FILE, b'x'))
        self.stopped('exists')

    def test_other_kinds(self):
        for kind, link in ((HARD, '/etc/passwd'), (DEVICE, '')):
            with self.subTest(kind):
                self.make(VERSION, ('./n', kind, link))
                self.stopped('Unexpected kind')

    def test_damaged(self):
        self.make(VERSION, sums='0' * 32 + '  /tmp/rootfs/jci/version.ini\n')
        self.stopped('does not match')
        good = hashlib.md5(VERSION[2]).hexdigest() + '  /tmp/rootfs/jci/version.ini\n'
        self.make(VERSION, sums=good + '0' * 32 + '  /tmp/rootfs/gone\n')
        self.stopped('missing')
        self.make(VERSION, ('./b', FILE, bytes(range(256)) * 99), cut=True)
        self.stopped('ended')

    def test_not_a_system_update(self):
        self.make(VERSION, leave_out=module.ROOT)
        self.stopped('Not a full CMU system update')
        self.up.write_bytes(b'text')
        self.stopped('not a firmware update')

    def test_password(self):
        self.make(VERSION)
        data = bytearray(self.up.read_bytes())
        data[data.index(b'PK\x01\x02') + 8] |= 1    # the flag in the first entry of the list
        self.up.write_bytes(data)
        self.stopped('password')


if __name__ == '__main__':
    unittest.main()
