"""The live window's local server, with a made-up guest."""
import http.client
import importlib.util
import json
from pathlib import Path
import time
import unittest

SCRIPT = Path(__file__).parents[1] / 'scripts/firmware-window.py'
spec = importlib.util.spec_from_file_location('firmware_window', SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Page(unittest.TestCase):
    def setUp(self):
        self.picture, self.lines = b'one', []
        self.window = module.Window(0, lambda: self.picture, self.lines.append, idle=.6)
        self.addCleanup(self.window.close)

    def ask(self, method, path, body=None, host=None, **headers):
        link = http.client.HTTPConnection('127.0.0.1', self.window.port, timeout=5)
        self.addCleanup(link.close)
        headers = {'Host': host or f'localhost:{self.window.port}', **headers}
        link.request(method, path, body, headers)
        answer = link.getresponse()
        return answer.status, answer.read(), answer.headers

    def send(self, value):
        return self.ask('POST', '/input', json.dumps(value), **{'X-CMU': '1'})[0]

    def test_pictures(self):
        self.assertEqual(self.ask('GET', '/')[1], module.PAGE.read_bytes())
        status, body, headers = self.ask('GET', '/frame?after=0')
        self.assertEqual((status, body, headers['X-Frame'], headers['X-State']), (200, b'one', '1', 'starting'))
        self.picture = b'two'
        self.assertEqual(self.ask('GET', '/frame?after=1')[1], b'two')
        # A change of state answers at once, without a picture.
        self.window.set_state('ready')
        self.assertEqual(self.ask('GET', '/frame?after=0')[2]['X-State'], 'ready')

    def test_capture_only_while_requested(self):
        calls = []
        self.window.grab = lambda: calls.append(1) or self.picture
        self.ask('GET', '/')
        time.sleep(.1)
        self.assertFalse(calls)
        self.assertEqual(self.ask('GET', '/frame?after=0')[1], b'one')
        time.sleep(.05)
        count = len(calls)
        self.picture = b'two'
        time.sleep(.1)
        self.assertEqual(len(calls), count)
        # A new screenshot request must not get the old cached picture.
        self.assertEqual(self.ask('GET', '/frame?after=0')[1], b'two')
        self.assertEqual(self.ask('GET', '/frame?after=0')[2]['X-Frame'], '2')

    def test_input(self):
        self.assertEqual(self.send({'key': 'up'}), 409)
        self.assertEqual(self.window.active_until, 0)
        self.assertEqual(self.window.period(time.monotonic()), .1)
        self.window.set_state('ready')
        self.assertEqual(self.send({'key': 'up'}), 204)
        self.assertEqual(self.window.period(time.monotonic()), 1 / 30)
        self.assertEqual(self.window.period(self.window.active_until), .1)
        self.assertEqual(self.send({'x': 799, 'y': 0}), 204)
        for bad in ({'key': '103\nkey 1'}, {'key': 1}, {'x': 800, 'y': 0}, {'x': -1, 'y': 0}, {'x': 1.5, 'y': 0},
                    {'x': True, 'y': 0}, {'x': 1}, {'key': 'up', 'x': 1}, [], None, 'up'):
            with self.subTest(bad):
                self.assertEqual(self.send(bad), 400)
        self.assertEqual(self.ask('POST', '/input', '{', **{'X-CMU': '1'})[0], 400)
        self.assertEqual(self.lines, ['key 103\n', 'tap 799 0\n'])

    def test_other_pages_refused(self):
        self.window.set_state('ready')
        self.assertEqual(self.ask('GET', '/', host='example.com')[0], 403)
        self.assertEqual(self.ask('GET', '/frame?after=0', host=f'example.com:{self.window.port}')[0], 403)
        self.assertEqual(self.ask('POST', '/input', '{"key":"up"}')[0], 403)
        self.assertEqual(self.ask('POST', '/stop', '')[0], 403)
        self.assertEqual(self.ask('POST', '/input', ' ' * 201, **{'X-CMU': '1'})[0], 403)
        self.assertEqual(self.ask('GET', '/../README.md')[0], 404)
        self.assertEqual((self.lines, self.window.stop.is_set()), ([], False))

    def test_stop(self):
        self.assertEqual(self.ask('POST', '/stop', '{}', **{'X-CMU': '1'})[0], 204)
        self.assertTrue(self.window.stop.wait(3))        # set just after the answer

    def test_closed_page(self):
        time.sleep(1)       # never opened: goes on
        self.assertFalse(self.window.stop.is_set())
        self.ask('GET', '/')
        self.assertTrue(self.window.stop.wait(3))


if __name__ == '__main__':
    unittest.main()
