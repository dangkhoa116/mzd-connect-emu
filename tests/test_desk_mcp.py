"""The control desk's MCP server over real stdio, with a desk that has no guest."""
import array
import base64
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).parents[1] / 'scripts'


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), SCRIPTS / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


window, server = load('firmware-window'), load('desk-mcp')
PICTURE = b'\x89PNG made up'


class Desk:
    """In place of desk.py: the same answers, no guest."""
    def __init__(self):
        self.asked, self.reason, self.heard = [], None, None
        self.now = {'state': 'ready', 'note': '', 'busy': '', 'kept': True, 'version': 'test', 'stick': '', 'reverse': False,
                    'route': {'file': '', 'points_left': 0}, 'wifi': False, 'sound': {'recording': False, 'seconds': 0},
                    'driving': {'kmh': 0.0}, 'hud': None, 'job': {'line': '', 'running': False, 'code': None, 'text': ''},
                    'phone': {'linked': False, 'call': None, 'number': None, 'visible': False, 'events': []}}

    def status(self):
        return self.now

    def sound(self):
        return self.heard

    def do(self, request):
        self.asked.append(request)
        if request['do'] == 'record':
            self.now['sound']['recording'] = request['on'] and not self.reason
        if request['do'] == 'run' and not self.reason:
            self.now['job'] = {'line': request['line'], 'running': False, 'code': 3, 'text': 'x' * 13000 + 'xe \u0111\u1ecf\n'}
        return self.reason


class Mcp(unittest.TestCase):
    def setUp(self):
        self.desk, self.sent = Desk(), []
        self.view = window.Window(0, lambda: PICTURE, self.sent.append, idle=None, desk=self.desk)
        self.view.set_state('ready')
        self.start(self.view.port)
        self.addCleanup(self.view.close)

    def start(self, port):
        self.process = process = subprocess.Popen([sys.executable, '-B', SCRIPTS / 'desk-mcp.py'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                  env={**os.environ, 'CMU_DESK_PORT': str(port)})
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait, 10)
        self.addCleanup(process.stdin.close)

    def ask(self, method, **params):
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': 7, 'method': method, 'params': params}).encode() + b'\n')
        self.process.stdin.flush()
        answer = json.loads(self.process.stdout.readline())
        self.assertEqual((answer['jsonrpc'], answer['id']), ('2.0', 7))
        return answer.get('result') or answer['error']

    def call(self, tool, good=True, **given):
        result = self.ask('tools/call', name=tool, arguments=given)
        self.assertEqual(result.get('isError', False), not good, result)
        first = result['content'][0]
        return first['text'] if first['type'] == 'text' else first

    def test_protocol(self):
        first = self.ask('initialize', protocolVersion='2025-03-26')
        self.assertEqual(first['protocolVersion'], '2025-03-26')
        self.assertIn(self.ask('initialize', protocolVersion='1999-01-01')['protocolVersion'], server.VERSIONS)
        self.process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\nnot json\n')
        self.process.stdin.flush()
        self.assertEqual(json.loads(self.process.stdout.readline())['error']['code'], -32700)
        self.assertEqual(self.ask('grab')['code'], -32601)
        tools = {tool['name']: tool for tool in self.ask('tools/list')['tools']}
        self.assertEqual(set(tools), set(server.BY_NAME))
        for tool in tools.values():
            self.assertLessEqual(set(tool['inputSchema']['required']), set(tool['inputSchema']['properties']))
        self.assertTrue(tools['car_start_new']['annotations']['destructiveHint'])

    def test_every_request_of_the_desk(self):
        self.call('drive', kmh=50, gps=True)
        self.call('reverse', on=True)
        self.call('usb_plug', folder='C:\\kits\\x')
        self.call('usb_unplug')
        self.call('route', file='C:\\a.gpx')
        self.call('wifi', on=True)
        self.call('phone', action='connect')
        self.call('phone', action='message', text='On my way')
        self.call('radio', event='weak')
        self.call('command_stop')
        self.call('car_start')
        self.call('car_start_new', confirm='erase the saved car')
        self.desk.now['state'] = 'off'
        self.call('car_stop')
        self.assertEqual(self.desk.asked, [
            {'do': 'drive', 'kmh': 50, 'gps': True}, {'do': 'reverse', 'on': True}, {'do': 'plug', 'folder': 'C:\\kits\\x'},
            {'do': 'unplug'}, {'do': 'route', 'file': 'C:\\a.gpx'}, {'do': 'wifi', 'on': True}, {'do': 'phone', 'action': 'connect'},
            {'do': 'phone', 'action': 'message', 'text': 'On my way'}, {'do': 'radio', 'event': 'weak'}, {'do': 'cancel'},
            {'do': 'start'}, {'do': 'start', 'fresh': True}, {'do': 'stop'}])

    def test_run(self):
        answer = json.loads(self.call('run', line='echo "\u0111\u1ecf"'))
        self.assertEqual(self.desk.asked, [{'do': 'run', 'line': 'echo "\u0111\u1ecf"'}])
        self.assertEqual((answer['exit_code'], len(answer['output']), answer['left_out']), (3, server.SHOWN, 13006 - server.SHOWN))
        self.assertTrue(answer['output'].endswith('xe \u0111\u1ecf\n'))

    def test_screen_and_keys(self):
        self.assertEqual(base64.b64decode(self.call('screenshot')['data']), PICTURE)
        self.assertEqual(self.call('press', keys=['cw', 'enter'], look_after=0)['mimeType'], 'image/png')
        self.call('touch', x=5, y=6, look_after=0)
        self.assertEqual(self.sent, ['key 50\n', 'key 28\n', 'tap 5 6\n'])
        self.assertEqual(server.KEYS, sorted(window.KEYS, key=server.KEYS.index))
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'home.png'
            self.call('screenshot', save=str(file))
            self.assertEqual(file.read_bytes(), PICTURE)
            for bad in (file, 'home.png', Path(folder) / 'a.txt', Path(folder) / 'no/a.png'):
                self.call('screenshot', good=False, save=str(bad))

    def test_sound(self):
        quiet, tone = [0, 0] * 24000, [0, 900, 0, -1000] * 12000        # half a second each, the tone on the right only
        self.desk.heard = b'h' * 44 + array.array('h', quiet + tone + quiet).tobytes()
        self.call('sound', action='start')
        self.call('sound', good=False, action='get')
        self.call('sound', action='stop')
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'a.wav'
            answer = json.loads(self.call('sound', action='get', save=str(file)))
            self.assertEqual(file.read_bytes(), self.desk.heard)
        self.assertEqual((answer['seconds'], list(answer.values())[1]), (1.5, [['right', .5, 1.0, 1000]]))
        self.desk.heard = None
        self.call('sound', good=False, action='get')
        self.desk.now['note'] = self.desk.reason = 'no card'
        self.assertEqual(self.call('sound', good=False, action='start'), 'no card')

    def test_refusals(self):
        """Wrong arguments never reach the desk; its reasons reach the agent."""
        for tool, given in (('drive', {}), ('drive', {'kmh': 300}), ('drive', {'kmh': True}), ('drive', {'lab': 1}), ('car_start_new', {}),
                            ('car_start_new', {'confirm': 'yes'}), ('press', {'keys': []}), ('press', {'keys': ['x']}), ('run', {'line': ''}),
                            ('phone', {'action': 'x'}), ('phone', {'action': 'message'}), ('phone', {'action': 'play', 'text': 'x'}), ('car_wait', {'until': 'ready', 'seconds': 600}), ('grab', {})):
            self.call(tool, good=False, **given)
        self.assertEqual((self.desk.asked, self.sent), ([], []))
        self.desk.reason = 'There is no stick in'
        self.assertEqual(self.call('usb_unplug', good=False), 'There is no stick in')
        self.desk.now.update(state='off', kept=False)
        self.assertIn('car_start_new', self.call('car_start', good=False))
        self.call('screenshot', good=False)

    def test_wait_and_hud(self):
        self.assertTrue(json.loads(self.call('car_wait', until='ready'))['reached'])
        self.assertFalse(json.loads(self.call('car_wait', until='phone_linked', seconds=1))['reached'])
        self.desk.now['hud'] = {'icon': 0, 'speed_limit': 60, 'road': 'CAMERA', 'wire': {}}
        self.assertEqual(json.loads(self.call('hud'))['changes'][0]['sent']['speed_limit'], 60)
        self.desk.now['state'] = 'off'      # it stopped by itself while starting
        self.assertFalse(json.loads(self.call('car_wait', until='ready'))['reached'])

    def test_closed_desk(self):
        import socket
        with socket.socket() as free:
            free.bind(('127.0.0.1', 0))
            port = free.getsockname()[1]
        self.start(port)
        self.assertEqual(self.call('desk_status', good=False), server.CLOSED)


if __name__ == '__main__':
    unittest.main()
