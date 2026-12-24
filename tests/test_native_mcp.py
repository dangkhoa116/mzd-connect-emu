"""Native control tests. Socket peer is a labelled double; no firmware claims."""
import asyncio
import base64
import gzip
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import shutil
import subprocess
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_mcp.protocol import Reply, png_from_frame, frame_stats
from native_mcp.runtime import NativeSession, doctor

ROOT = Path(__file__).resolve().parents[1]


class ProtocolTests(unittest.TestCase):
    def test_interleaved_lines_do_not_corrupt_reply(self):
        r = Reply('abc')
        self.assertIsNone(r.feed('kernel unrelated'))
        self.assertIsNone(r.feed('CMUEMU_AGENT other BEGIN'))
        self.assertIsNone(r.feed('CMUEMU_AGENT abc BEGIN'))
        self.assertIsNone(r.feed('noise from SM'))
        r.feed('CMUEMU_AGENT abc DATA ' + base64.b64encode(b'real reply').decode())
        self.assertEqual(r.feed('CMUEMU_AGENT abc END 0'), b'real reply')

    def test_error_and_bad_base64_are_errors(self):
        for encoded, code in [('!!!', 0), (base64.b64encode(b'input failed').decode(), 1)]:
            r = Reply('abc'); r.feed('CMUEMU_AGENT abc BEGIN')
            r.feed('CMUEMU_AGENT abc DATA ' + encoded)
            with self.assertRaises(Exception): r.feed('CMUEMU_AGENT abc END ' + str(code))

    def test_frame_is_exact_and_decompression_is_bounded(self):
        payload = b'P6\n800 480\n255\n' + b'\x20\x30\x40' * (800 * 480)
        png = png_from_frame(gzip.compress(payload))
        from PIL import Image
        self.assertEqual(Image.open(io.BytesIO(png)).size, (800, 480))
        for invalid in (payload[:-1], payload + b'x', b'P6\n1 1\n255\nabc'):
            with self.assertRaises(ValueError): png_from_frame(gzip.compress(invalid))

    def test_frame_observations_distinguish_black_pattern_and_content(self):
        header = b'P6\n800 480\n255\n'
        pattern = (b'\xff\0\0' * 200 + b'\0\xff\0' * 200 +
                   b'\0\0\xff' * 200 + b'\xff\xff\xff' * 200) * 480
        cases = [(b'\0' * (800 * 480 * 3), 0, False),
                 (pattern, 800 * 480, True),
                 (b'\x01\x02\x03' + b'\0' * (800 * 480 * 3 - 3), 1, False)]
        for pixels, count, bars in cases:
            stats = frame_stats(png_from_frame(gzip.compress(header + pixels)))
            self.assertEqual(stats['nonblack_pixels'], count)
            self.assertEqual(stats['exact_colorbars'], bars)
            # Even visible content is not an automatic HomeScreen assertion.
            self.assertFalse(stats['home_screen_verified'])

    def test_guest_helper_linux_event_sequence(self):
        cc = shutil.which('cc')
        if not cc:
            self.skipTest('C compiler unavailable')
        with tempfile.TemporaryDirectory() as directory:
            binary = str(Path(directory) / 'events')
            subprocess.run([cc, '-Wall', '-Wextra', '-Werror', '-O2',
                            str(ROOT / 'tests/agent-input-events.c'), '-o', binary], check=True)
            result = subprocess.run([binary], check=True, capture_output=True, text=True)
            self.assertIn('PASS guest helper Linux event sequence', result.stdout)

    def test_guest_shell_status_uses_the_same_framed_protocol(self):
        busybox = shutil.which('busybox')
        if not busybox:
            self.skipTest('BusyBox unavailable for shell compatibility check')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'busybox').symlink_to(busybox)
            script = (ROOT / 'examples/native-agent.sh').read_text().replace('/tmp/', directory + '/')
            env = dict(os.environ, PATH=directory + os.pathsep + os.environ.get('PATH', ''),
                       CMU_AGENT_OPERA_PID=str(os.getpid()), CMU_AGENT_SM_PID=str(os.getpid()),
                       CMU_AGENT_COMPOSITOR_PID=str(os.getpid()))
            output = subprocess.run([busybox, 'sh', '-c', script], input='abc status\n',
                                    text=True, capture_output=True, check=True, env=env)
            reply, decoded = Reply('abc'), None
            for line in output.stdout.splitlines():
                value = reply.feed(line)
                if value is not None:
                    decoded = value.decode()
            self.assertIn('OPERA_ALIVE=1', decoded)
            self.assertIn('RSS_OPERA_KIB=', decoded)
            self.assertIn('MemTotal:', decoded)

    def test_missing_profile_is_not_a_browser_fallback(self):
        result = doctor('/nonexistent/mzd-guest.json')
        self.assertFalse(result['ready_to_launch'])
        self.assertFalse(result['uses_chromium'])
        self.assertTrue(result['missing'])


class RebootObservationTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_kernel_boot_invalidates_old_services_frames_and_pending_reply(self):
        session = NativeSession()
        reader = asyncio.StreamReader()
        task = asyncio.create_task(session._read_serial(reader))
        first = '11111111-1111-4111-8111-111111111111'
        second = '22222222-2222-4222-8222-222222222222'
        try:
            reader.feed_data(('CMUEMU_AGENT_BOOT '+first+'\nCMUEMU_AGENT_READY 1\n').encode())
            await asyncio.sleep(.01)
            session.services['jciMMUI'] = 'SM_SVC_CMD_STARTED'
            session.latest_frame = b'old frame'
            session.last_guest_status = {'opera_alive': True}
            pending = asyncio.get_running_loop().create_future()
            session.pending = (Reply('old'), pending)
            reader.feed_data(('CMUEMU_AGENT_BOOT '+second+'\n').encode())
            await asyncio.sleep(.01)
            self.assertFalse(session.agent_ready)
            self.assertEqual(session.boot_ids, [first, second])
            self.assertEqual(session.services, {})
            self.assertIsNone(session.latest_frame)
            self.assertIsNone(session.last_guest_status)
            with self.assertRaisesRegex(RuntimeError, 'rebooted'):
                await pending
            reader.feed_data(b'CMUEMU_AGENT_READY 1\n')
            await asyncio.sleep(.01)
            self.assertTrue(session.agent_ready)
        finally:
            reader.feed_eof()
            await task


class OwnedSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        cfg = {'qemu': str(ROOT / 'tests/fixtures/native_qemu_double.py'), 'agent_control': True}
        for name in ('kernel', 'initrd', 'root_image', 'mesa_image'):
            path = root / name; path.write_bytes(b'TEST DOUBLE INPUT NOT FIRMWARE')
            cfg[name] = str(path)
        self.profile = root / 'guest.json'
        self.profile.write_text(json.dumps(cfg))
        self.a, self.b = NativeSession(), NativeSession()
        self.addAsyncCleanup(self.a.stop)
        self.addAsyncCleanup(self.b.stop)

    async def test_two_owned_native_runner_sessions_and_cleanup(self):
        sa, sb = await asyncio.gather(self.a.start(str(self.profile)), self.b.start(str(self.profile)))
        await asyncio.gather(self.a.wait(), self.b.wait())
        self.assertNotEqual(sa['session_id'], sb['session_id'])
        self.assertFalse(sa['uses_chromium'])
        state = await self.a.wait('service_started', service='jciMMUI')
        self.assertTrue(state['guest_status']['opera_alive'])
        self.assertEqual(state['guest_status']['memory_kib']['MemTotal'], 1048576)
        self.assertEqual(state['guest_status']['rss_kib']['opera'], 120000)
        self.assertFalse(state['home_screen_verified'])
        await self.a.pause(True)
        self.assertFalse((await self.a.status())['qemu']['running'])
        with self.assertRaisesRegex(RuntimeError, 'paused'):
            await self.a.key('enter')
        self.assertTrue((await self.b.status())['qemu']['running'])
        await self.a.pause(False)
        reply = await self.a.key('cw')
        self.assertIn('key 50', reply['guest_replies'][0])
        self.assertFalse(reply['ui_response_verified'])
        await self.a.pointer(20, -5, True)
        await self.a.wait('frame')
        data, path = await self.a.screenshot()
        self.assertTrue(data.startswith(b'\x89PNG'))
        self.assertTrue(Path(path).is_file())
        self.assertIn('TEST_DOUBLE_NOT_NATIVE_FIRMWARE', self.a.logs(offset=0)['text'])
        pid = self.a.process.pid
        await self.a.stop()
        self.assertFalse(self.a.running)
        self.assertTrue(self.b.running)
        with self.assertRaises(ProcessLookupError): os.killpg(pid, 0)
        exit_code = json.loads((self.a.output / 'session.json').read_text())['exit_code']
        self.assertIsInstance(exit_code, int)
        await self.a.stop()
        self.assertEqual(json.loads((self.a.output / 'session.json').read_text())['exit_code'], exit_code)

    async def test_unprepared_or_dead_guest_input_fails(self):
        with self.assertRaises(RuntimeError): await self.a.key('cw')
        with self.assertRaises(ValueError): await self.a.firmware_reboot()
        with self.assertRaises(ValueError): await self.a.key('invalid')
        with self.assertRaises(ValueError): await self.a.pointer(999999, 0)
        with self.assertRaises(RuntimeError): await self.a.screenshot()


if __name__ == '__main__':
    unittest.main()
