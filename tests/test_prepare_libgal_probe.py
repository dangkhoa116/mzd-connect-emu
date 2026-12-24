"""Dependency closure must preserve original CPIO and never substitute host libs."""
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('libgal_prepare', ROOT / 'scripts/prepare-libgal-probe.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def elf(needed=(), interp=None):
    strings = b'\0'
    offsets = []
    for name in needed:
        offsets.append(len(strings))
        strings += name.encode() + b'\0'
    tags = [(5, 0x1200), (10, len(strings)), *[(1, n) for n in offsets], (0, 0)]
    blob = bytearray(0x200 + len(strings))
    blob[:7] = b'\x7fELF\x01\x01\x01'
    struct.pack_into('<H', blob, 18, 40)
    struct.pack_into('<I', blob, 28, 52)
    struct.pack_into('<HH', blob, 42, 32, 3 if interp else 2)
    struct.pack_into('<8I', blob, 52, 1, 0, 0x1000, 0, len(blob), len(blob), 4, 4096)
    struct.pack_into('<8I', blob, 84, 2, 0x100, 0x1100, 0, len(tags) * 8, len(tags) * 8, 4, 4)
    for i, tag in enumerate(tags):
        struct.pack_into('<II', blob, 0x100 + i * 8, *tag)
    if interp:
        raw = interp.encode() + b'\0'
        struct.pack_into('<8I', blob, 116, 3, 0x180, 0, 0, len(raw), len(raw), 4, 1)
        blob[0x180:0x180 + len(raw)] = raw
    blob[0x200:] = strings
    return bytes(blob)


class PrepareTests(unittest.TestCase):
    def test_dependency_offsets_and_rejection(self):
        self.assertEqual(module.dependencies(elf(('libGAL.so', 'libc.so.6'))), ['libGAL.so', 'libc.so.6'])
        for blob in (b'\x7fELF', elf(('../host.so',)), elf()[:100]):
            with self.assertRaises(ValueError):
                module.dependencies(blob)
        blob = bytearray(elf())
        struct.pack_into('<I', blob, 0x104, 0xdeadbeef)
        with self.assertRaises(ValueError):
            module.dependencies(bytes(blob))

    def inputs(self, base):
        root = base / 'root'
        (root / 'usr/lib').mkdir(parents=True)
        (root / 'lib').mkdir()
        (root / 'usr/lib/libGAL.so').write_bytes(elf(('libdep.so',)))
        (root / 'lib/libdep.so').write_bytes(elf())
        probe, tracer, initrd = (base / n for n in ('probe', 'trace.so', 'initrd'))
        probe.write_bytes(elf(interp='/lib/ld-linux.so.3'))
        tracer.write_bytes(elf())
        (root / 'lib/ld-linux.so.3').write_bytes(elf())
        archive = b''.join(module.prep.new_entry(name, b'original', index, 0o755)
                           for index, name in enumerate(('emu-galcore.ko', 'emu-gpu-init', 'emu-gpu-deferred', 'emu-gpu-load'), 1))
        archive += module.prep.new_entry('lib/ld-linux.so.3', elf(), 5, 0o755)
        initrd.write_bytes(archive + module.prep.new_entry('TRAILER!!!', b'', 0, 0))
        return root, initrd, probe, tracer

    def test_closure_and_byte_preservation(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            inputs = self.inputs(base)
            result = module.prepare(*inputs, base / 'out')
            self.assertTrue(result['original_entries_byte_preserved'])
            self.assertEqual(set(result['inputs']), {'emu-libgal-probe', 'emu-libgal-trace.so', 'libGAL.so', 'libdep.so', 'lib/ld-linux.so.3'})
            self.assertEqual(result['interpreter']['path'], '/lib/ld-linux.so.3')
            with self.assertRaises(ValueError):
                module.prepare(*inputs, base / 'out')

    def test_missing_firmware_dependency_fails_before_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            inputs = self.inputs(base)
            (inputs[0] / 'lib/libdep.so').unlink()
            with self.assertRaisesRegex(ValueError, 'Missing original firmware dependency'):
                module.prepare(*inputs, base / 'out')
            self.assertFalse((base / 'out').exists())

    def test_interpreter_mismatch_fails_before_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            inputs = self.inputs(base)
            (inputs[0] / 'lib/ld-linux.so.3').write_bytes(elf(('other.so',)))
            with self.assertRaisesRegex(ValueError, 'interpreter differs'):
                module.prepare(*inputs, base / 'out')
            self.assertFalse((base / 'out').exists())

    def test_copied_original_interpreter_is_bound_and_executable(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            inputs = self.inputs(base)
            inputs[2].write_bytes(elf(interp='/ld-linux.so.3'))
            report = module.prepare(*inputs, base / 'out')
            self.assertEqual(report['interpreter']['resolved_guest_name'], 'ld-linux.so.3')
            self.assertEqual(report['interpreter']['sha256'], module.prep.sha(elf()))
            _, blob, entries, _ = module.prep.load_archive(base / 'out/initramfs.gz')
            loader = next(r for r in entries if r['name'] == 'ld-linux.so.3')
            self.assertEqual(loader['mode'] & 0o777, 0o755)
            self.assertEqual(module.entry_payload(blob, loader), elf())


if __name__ == '__main__':
    unittest.main()
