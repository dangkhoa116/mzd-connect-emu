#!/usr/bin/env python3
"""EXPLICIT TEST DOUBLE, NOT QEMU OR ORIGINAL FIRMWARE.

Exercises native MCP/runner sockets and cleanup with tiny dummy image files.
"""
import base64
import gzip
import json
from pathlib import Path
import socketserver
import sys
import threading
import time

args = sys.argv[1:]
chardev = args[args.index('-chardev') + 1]
parts = dict(p.split('=', 1) for p in chardev.split(',') if '=' in p)
serial_path, logfile = parts['path'], Path(parts['logfile'])
qmp_path = args[args.index('-qmp') + 1].split(':', 1)[1].split(',')[0]
logfile.touch()
state = {'running': True}


class QMP(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b'{"QMP":{"version":{"qemu":{"major":0}},"capabilities":[]}}\n')
        for line in self.rfile:
            req = json.loads(line)
            cmd = req['execute']
            if cmd == 'stop': state['running'] = False
            if cmd == 'cont': state['running'] = True
            result = {'status': 'running' if state['running'] else 'paused', 'running': state['running']} if cmd == 'query-status' else {}
            self.wfile.write((json.dumps({'return': result, 'id': req['id']}) + '\n').encode())


class Serial(socketserver.StreamRequestHandler):
    def send(self, text):
        data = (text + '\n').encode()
        self.wfile.write(data)
        with logfile.open('ab') as f: f.write(data)

    def handle(self):
        self.send('TEST_DOUBLE_NOT_NATIVE_FIRMWARE')
        self.send('CMUEMU_AGENT_READY 1')
        for raw in self.rfile:
            fields = raw.decode().split()
            ident, op = fields[:2]
            if op == 'status':
                payload = b'OPERA_ALIVE=1\nCOMPOSITOR_ALIVE=1\nSM_ALIVE=1\n1,jciMMUI,SM_SVC_CMD_STARTED,1.0\nMemTotal: 1048576 kB\nRSS_OPERA_KIB=120000\n'
            elif op == 'frame':
                payload = gzip.compress(b'P6\n800 480\n255\n' + b'\x30\x40\x50' * (800 * 480))
            elif op == 'sync':
                payload = b'CMUEMU_SYNC_COMPLETED'  # Labelled helper acknowledgement only.
            else:
                payload = ('TEST DOUBLE input ' + ' '.join(fields[1:])).encode()
            self.send('CMUEMU_AGENT ' + ident + ' BEGIN')
            self.send('interleaved diagnostic line')
            encoded = base64.b64encode(payload).decode()
            for i in range(0, len(encoded), 76):
                self.send('CMUEMU_AGENT ' + ident + ' DATA ' + encoded[i:i+76])
            self.send('CMUEMU_AGENT ' + ident + ' END 0')


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

for path, handler in ((qmp_path, QMP), (serial_path, Serial)):
    server = Server(path, handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
while True:
    time.sleep(1)
