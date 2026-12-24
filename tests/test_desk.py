"""The control desk without a guest: what it takes, refuses and hands on."""
import argparse
import http.client
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

if sys.platform != 'win32':
    spec = importlib.util.spec_from_file_location('desk', Path(__file__).parents[1] / 'scripts/desk.py')
    desk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(desk)


class Told:
    """In place of the guest."""
    def __init__(self):
        self.lines, self.values = [], []

    def tell(self, line):
        self.lines.append(line)

    def shell(self, line, limit=60):
        self.lines.append(line)
        return 0, ''

    def set(self, name, value):
        self.values.append((name, value))


@unittest.skipIf(sys.platform == 'win32', 'Linux host only')
class Desk(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.desk = desk.Desk(argparse.Namespace(work=self.work, version='test', lab=self.work / 'lab'))

    def ready(self):
        self.desk.car, self.desk.state = Told(), 'ready'
        return self.desk.car

    def test_only_when_running(self):
        for request in ({'do': 'run', 'line': 'ls'}, {'do': 'plug', 'folder': '/tmp'}, {'do': 'radio', 'event': 'weak'}, {'do': 'stop'}):
            self.assertTrue(self.desk.do(request), request)

    def test_drive(self):
        self.assertIsNone(self.desk.do({'do': 'drive', 'kmh': 60, 'gps': False}))
        self.assertEqual((self.desk.driving['kmh'], self.desk.driving['gps']), (60, False))
        for bad in ({'kmh': 300}, {'kmh': True}, {'kmh': '60'}, {'kmh': float('nan')}, {'gps': 1}, {'lab': 1}):
            with self.assertRaises((ValueError, KeyError)):
                self.desk.do({'do': 'drive', **bad})
        self.assertEqual(self.desk.driving['kmh'], 60)

    def test_unknown(self):
        self.ready()
        for bad in ({'do': 'grab'}, {'do': '__init__'}, {'do': 'radio', 'event': 'x'}, {'do': 'run', 'line': 'a\n5 b'}, {'do': 'run', 'line': 'x' * 1001}):
            with self.assertRaises(ValueError):
                self.desk.do(bad)
        for name in ('wifi', 'record'):
            with self.assertRaises(ValueError):
                self.desk.do({'do': name, 'on': 1})
        self.assertTrue(self.desk.do({'do': 'record', 'on': False}))

    def test_input(self):
        car = self.ready()
        self.desk.send('key 103\n')
        self.desk.send('tap 5 6\n')
        self.desk.do({'do': 'radio', 'event': 'weak'})
        self.assertEqual(car.lines[0], '/tmp/lab/agent-input key 103')
        self.assertIn('pointer 5 6 1', car.lines[1])
        self.assertEqual(car.values, [('tuner-event', 'weak')])

    def test_background_line(self):
        """Quotes, comments and separators stay inside the command."""
        out = self.work / 'out'
        line = desk.background("echo 'it is'; echo \"$0\" # )").replace('/tmp/desk.', f'{out}.')
        subprocess.run(['sh', '-c', line + ' wait'], check=True)
        self.assertEqual((self.work / 'out.out').read_text(), 'it is\nsh\n')
        self.assertEqual((self.work / 'out.rc').read_text(), '0\n')

    def test_folder(self):
        (self.work / 'kit').mkdir()
        for bad in (self.work / 'none', self.work / 'kit', 'kit', 'Q:\\none'):
            with self.assertRaises(desk.Refused):
                desk.host_folder(str(bad))
        (self.work / 'kit/a.sh').write_text('x')
        self.assertEqual(desk.host_folder(f' "{self.work}/kit" '), self.work / 'kit')

    def test_route(self):
        track = '<gpx><trk><trkpt lat="10.1" lon="106.2"><ele>3</ele></trkpt>\n<trkpt lon=\'106.3\' lat=\'10.1\'/></trk></gpx>'
        self.assertEqual(desk.route_points(track), [(10.1, 106.2), (10.1, 106.3)])
        self.assertEqual(desk.route_points('lat,lon\n1,2,9\n-3;4\n'), [(1, 2), (-3, 4)])
        for bad in ('', '1,2', '1,2\n3,4\nx', '1,2\n95,4', '1,2\nnan,4', '<trkpt lat="1"/>'):
            with self.assertRaises(desk.Refused, msg=bad):
                desk.route_points(bad)
        file = self.work / 'a.csv'
        file.write_text('1,2\n1,3\n')
        self.assertTrue(self.desk.do({'do': 'route', 'file': str(file)}))       # no car yet
        car = self.desk.receiver = desk.addon.Receiver(self.work, 10, 106, 60, 0)
        self.assertTrue(self.desk.do({'do': 'route', 'file': str(self.work / 'none')}))
        self.assertIsNone(self.desk.do({'do': 'route', 'file': str(file)}))
        self.assertEqual((car.latitude, car.longitude, car.route, self.desk.status()['route']['points_left']), (1, 2, [(1, 3)], 1))
        self.desk.do({'do': 'drive', 'kmh': 40})
        self.assertTrue(car.route)
        self.desk.do({'do': 'drive', 'heading': 0})
        self.assertEqual((car.route, self.desk.status()['route']['file']), ([], ''))

    def test_phone(self):
        self.ready()
        phone = self.desk.phone = desk.Phone(self.work / 'unused')
        phone.write = lambda data: None
        for action in ('play', 'next', 'message'):
            self.assertTrue(self.desk.do({'do': 'phone', 'action': action, **({'text': 'x'} if action == 'message' else {})}))
        phone.gateway, phone.music.media, phone.messages.wanted, phone.reporter = True, object(), True, unittest.mock.Mock()
        self.assertIsNone(self.desk.do({'do': 'phone', 'action': 'play'}))
        self.assertIsNone(self.desk.do({'do': 'phone', 'action': 'previous'}))
        self.assertEqual(self.desk.status()['phone']['music'], {'open': True, 'playing': True, 'song': 'Third Song'})
        self.assertIsNone(self.desk.do({'do': 'phone', 'action': 'message', 'text': ' On my way '}))
        self.assertEqual(phone.messages.kept['inbox'][0]['text'], 'On my way')
        for bad in ('', ' ', 'a\nb', 'x' * 161, 5):
            self.assertTrue(self.desk.do({'do': 'phone', 'action': 'message', 'text': bad}))
        phone.reporter.report.assert_called_once()
        with self.assertRaises(ValueError):
            self.desk.do({'do': 'phone', 'action': 'sing'})

    def test_buttons(self):
        """Every plain button of the page asks for something that the desk knows, without its text's name."""
        page, asked = desk.PAGE.read_text(encoding='utf-8'), []
        self.assertIn('const { t: words, ...request } = b.dataset;', page)
        self.desk.do_phone, self.desk.do_radio = lambda action: asked.append(action), lambda event: asked.append(event)
        self.ready()
        for tag in re.findall(r'<button (data-do=[^>]*)>', page):
            request = dict(re.findall(r'data-(\w+)="([^"]*)"', tag))
            request.pop('t')
            self.assertIsNone(self.desk.do(request))
        self.assertEqual(len(asked), 12)

    def test_two_languages(self):
        """The page has the same words in both languages, uses no others, and knows what the desk says."""
        page, code = desk.PAGE.read_text(encoding='utf-8'), (desk.HERE / 'desk.py').read_text(encoding='utf-8')
        tables = [set(re.findall(r'^    (\w+): "', page.split(f'\n  {name}: {{')[1].split('\n  }')[0], re.M)) for name in ('vi', 'en')]
        self.assertEqual(tables[0], tables[1])
        used = set(re.findall(r'data-(?:t|label|tip|hint)="(\w+)"', page)) | set(re.findall(r"\bt\('(\w+)'\)", page))
        self.assertLessEqual(used, tables[0])
        self.assertTrue(code.isascii())
        known = page.split('const said_vi = [')[1].split('].map(')[0]
        spoken = re.findall(r"(?:Refused\(|return |later\()f?'([A-Z][^']*)'", code.split('def main(')[0]) + ['Not a valid request']
        self.assertGreater(len(spoken), 15)
        for text in spoken:
            self.assertIn('["' + re.sub('{[^}]*}', '{}', text) + '", "', known)

    def test_page(self):
        view = desk.firmware.window.Window(0, self.desk.grab, self.desk.send, idle=None, page=desk.PAGE, desk=self.desk)
        self.addCleanup(view.close)

        def ask(method, path, body=None, **headers):
            link = http.client.HTTPConnection('127.0.0.1', view.port, timeout=5)
            self.addCleanup(link.close)
            link.request(method, path, body, {'Host': f'localhost:{view.port}', **headers})
            answer = link.getresponse()
            return answer.status, answer.read()
        self.assertEqual(ask('GET', '/')[1], desk.PAGE.read_bytes())
        self.assertEqual(json.loads(ask('GET', '/status')[1])['state'], 'off')
        self.assertEqual(ask('GET', '/status', Host='example.com')[0], 403)
        self.assertEqual(ask('POST', '/do', '{"do":"start"}')[0], 403)
        for body in ('{', '[]', '{}', '{"do":"drive","kmh":900}', '{"do":"drive","x":1}'):
            self.assertEqual(ask('POST', '/do', body, **{'X-CMU': '1'})[0], 409, body)
        self.assertEqual(ask('POST', '/do', '{"do":"drive","kmh":50}', **{'X-CMU': '1'})[0], 204)
        self.assertEqual(json.loads(ask('GET', '/status')[1])['driving']['kmh'], 50)
        self.assertEqual(ask('GET', '/sound')[0], 404)
        raw = self.work / 'desk/run/guest/sound.raw'
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b'ab' * 5)      # the last sample is not whole yet
        code, body = ask('GET', '/sound?after=1.5')
        self.assertEqual((code, body[:4], body[44:]), (200, b'RIFF', b'ab' * 4))


if __name__ == '__main__':
    unittest.main()
