"""Firmware-free CLI checks for input preservation and fail-before-write behavior."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/prepare-galcore-trace.py'


def cpio(entries):
    archive = bytearray()
    for inode, (name, data) in enumerate([*entries, ('TRAILER!!!', b'')], 1):
        name = name.encode() + b'\0'
        fields = [inode, 0o100644, 123, 456, 1, 123456789, len(data),
                  0, 0, 0, 0, len(name), 0]
        archive.extend(b'070701' + ''.join('%08x' % field for field in fields).encode() + name)
        archive.extend(b'\0' * (-len(archive) % 4))
        archive.extend(data)
        archive.extend(b'\0' * (-len(archive) % 4))
    return bytes(archive)


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fw = self.root / 'fw'
        self.out = self.root / 'out'
        elf = bytearray(52)
        elf[:6] = b'\x7fELF\x01\x01'
        elf[18:20] = b'\x28\0'
        for name in ('bin/busybox', 'lib/libm.so.6',
                     'lib/modules/3.0.35/kernel/drivers/mxc/gpu-viv/galcore.ko'):
            path = self.fw / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(elf)
        self.entries = [('lib/ld-linux.so.3', b'loader'), ('lib/libc.so.6', b'libc'),
                        ('lib/modules/3.0.35/kernel/jci/com_jci.ko', b'jci'),
                        ('lib/modules/3.0.35/kernel/jci/com_jci_cpp_nvram.ko', b'nvram'),
                        ('init', b'original init\x00with bytes\xff')]
        self.archive = self.root / 'initramfs'
        self.archive.write_bytes(cpio(self.entries))

    def run_cli(self):
        return subprocess.run([sys.executable, str(SCRIPT), '--firmware-root', str(self.fw),
                               '--initramfs', str(self.archive), '--out', str(self.out)],
                              capture_output=True, text=True, timeout=10)

    def test_preserves_original_entries_and_source_files(self):
        original = self.archive.read_bytes()
        before = {str(path): path.read_bytes() for path in self.fw.rglob('*') if path.is_file()}
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        augmented = gzip.decompress((self.out / 'initramfs.gz').read_bytes())
        # Exact prefix includes all original headers, payloads and padding.
        trailer = original.index(b'TRAILER!!!') - 110
        self.assertEqual(augmented[:trailer], original[:trailer])
        self.assertEqual(self.archive.read_bytes(), original)
        self.assertEqual(before, {str(path): path.read_bytes() for path in self.fw.rglob('*') if path.is_file()})
        manifest = json.loads((self.out / 'manifest.json').read_text())
        self.assertTrue(manifest['original_entries_byte_preserved'])
        self.assertEqual(manifest['original_entry_count'], len(self.entries))
        self.assertFalse(manifest['auto_load_galcore'])
        self.assertEqual(len(manifest['appended_entries']), 6)

    def test_malformed_archives_fail_without_creating_output(self):
        original = self.archive.read_bytes()
        for bad in (original[:-3], b'not cpio', original + b'UNEXPECTED'):
            with self.subTest(kind=len(bad)):
                self.archive.write_bytes(bad)
                self.assertNotEqual(self.run_cli().returncode, 0)
                self.assertFalse(self.out.exists())

    def test_collisions_and_missing_inputs_fail_before_writes(self):
        for name in ('emu-gpu-init', './emu-gpu-init', '././emu-gpu-init'):
            with self.subTest(name=name):
                self.archive.write_bytes(cpio([*self.entries, (name, b'keep me')]))
                self.assertNotEqual(self.run_cli().returncode, 0)
                self.assertFalse(self.out.exists())
        self.archive.write_bytes(cpio(self.entries))
        (self.fw / 'lib/libm.so.6').unlink()
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertFalse(self.out.exists())

    def test_existing_output_is_not_replaced(self):
        self.out.mkdir()
        sentinel = self.out / 'keep'
        sentinel.write_bytes(b'unrelated existing result')
        self.assertNotEqual(self.run_cli().returncode, 0)
        self.assertEqual(list(self.out.iterdir()), [sentinel])
        self.assertEqual(sentinel.read_bytes(), b'unrelated existing result')


if __name__ == '__main__':
    unittest.main(verbosity=2)
