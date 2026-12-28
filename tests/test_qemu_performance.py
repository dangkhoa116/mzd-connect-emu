"""Fast disk and Home checkpoint behaviour without private firmware."""
import argparse
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

scripts = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(scripts))
import home_cache
import qemu_storage

command = runpy.run_path(str(scripts / 'check-compositor.py'))['qemu_command']


class Options(unittest.TestCase):
    def setUp(self):
        self.folder = Path('test,folder')
        self.args = argparse.Namespace(qemu=Path('qemu'), lab=self.folder, kernel='kernel', out=self.folder)
        env = patch.dict(os.environ, CMU_MTTCG='0', CMU_FAST_DISK='0')
        env.start()
        self.addCleanup(env.stop)

    def cmd(self):
        return command(self.args, self.folder, '', [], [])

    def test_default(self):
        cmd = self.cmd()
        self.assertIn('-icount', cmd)
        self.assertNotIn('-accel', cmd)
        self.assertIn('snapshot=on', cmd[cmd.index('-drive') + 1])
        self.assertIn('test,,folder', cmd[cmd.index('-drive') + 1])
        self.assertIn('sd-card,drive=root,bus=/cmu-usdhc3/sd-bus', cmd)

    def test_fast_disk(self):
        os.environ.update(CMU_MTTCG='1', CMU_FAST_DISK='1')
        cmd = self.cmd()
        self.assertNotIn('-icount', cmd)
        self.assertIn('tcg,thread=multi', cmd)
        self.assertNotIn('aio=', cmd[cmd.index('-drive') + 1])
        self.args.card = self.folder / 'card.img'
        for available, aio in ((True, 'io_uring'), (False, 'threads')):
            with patch.object(qemu_storage, 'supports_uring', return_value=available):
                cmd = self.cmd()
                drive = cmd[cmd.index('-drive') + 1]
                self.assertIn('format=raw', drive)
                self.assertIn('discard=unmap,detect-zeroes=unmap,aio=' + aio, drive)
                self.assertNotIn('snapshot=on', drive)


@unittest.skipUnless(sys.platform == 'linux', 'Linux sparse card copies')
class Checkpoint(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for f in ('qemu', 'kernel', 'initramfs.gz', 'rootfs.ext2', 'card.img'):
            (self.folder / f).write_text(f)
        self.card = self.folder / 'card.img'
        self.args = argparse.Namespace(qemu=self.folder / 'qemu', kernel=self.folder / 'kernel', lab=self.folder)
        self.cache = home_cache.HomeCache(self.folder, self.args)
        self.car = Mock()
        self.car.shell.return_value = (0, '')

    def save(self):
        with patch.object(home_cache, 'migrate', side_effect=lambda car, path, incoming: path.write_bytes(b'ram')):
            self.cache.save(self.car, self.card)
        self.assertEqual([c.args[0] for c in self.car.ask.call_args_list], ['stop', 'cont'])

    def test_copy_is_independent_and_bound_to_binary(self):
        self.save()
        self.assertTrue(self.cache.prepare(self.card, False))
        self.card.write_bytes(b'changed')
        self.assertEqual((self.cache.home / 'card.img').read_text(), 'card.img')
        self.args.qemu.write_bytes(b'new build')
        self.assertFalse(home_cache.HomeCache(self.folder, self.args).prepare(self.card, False))

    def test_failed_save_resumes_guest(self):
        with patch.object(home_cache, 'migrate', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.cache.save(self.car, self.card)
        self.car.ask.assert_called_with('cont')
        self.assertFalse(self.cache.home.exists())

    def test_failed_restore_invalidates_snapshot(self):
        self.save()
        with patch.object(home_cache, 'migrate', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.cache.restore(self.car)
        self.assertFalse(self.cache.prepare(self.card, False))

    def test_fresh_always_rebuilds(self):
        self.save()
        self.assertFalse(self.cache.prepare(self.card, True))
