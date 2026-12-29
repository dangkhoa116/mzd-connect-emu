"""A live window on a running guest: a local web page with its picture and keys.

Used by run-firmware.py --window. Serves this computer only (127.0.0.1): requests
with another host name are refused, and input needs a header that other web pages
cannot send. The page is examples/firmware-window.html. scripts/desk.py uses the same
server with its own page and two more addresses: /status and /do.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading
import time

PAGE = Path(__file__).resolve().parent.parent / 'examples/firmware-window.html'
# Linux key codes. M and N are the HMI's own keys for the commander's rotation.
KEYS = {'up': 103, 'down': 108, 'left': 105, 'right': 106, 'enter': 28, 'home': 102, 'back': 14, 'cw': 50, 'ccw': 49}
WIDTH, HEIGHT = 800, 480
EDGE = [Path('/mnt/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'),
        Path('/mnt/c/Program Files/Google/Chrome/Application/chrome.exe')]


def command(request):
    """The guest's input line for one request of the page, or None."""
    if not isinstance(request, dict):
        return None
    if set(request) == {'key'} and isinstance(request['key'], str) and request['key'] in KEYS:
        return f'key {KEYS[request["key"]]}\n'
    if set(request) == {'x', 'y'} and all(type(request[k]) is int for k in 'xy'):
        if 0 <= request['x'] < WIDTH and 0 <= request['y'] < HEIGHT:
            return f'tap {request["x"]} {request["y"]}\n'
    return None


class Window:
    """GRAB() gives the picture as PNG bytes or None; SEND(line) goes to the guest.

    With a DESK, /status answers DESK.status() and /do gives a request to DESK.do(), which
    returns None or a reason why not. IDLE None: go on without a page."""

    def __init__(self, port, grab, send, idle=120, rate=10, page=PAGE, desk=None):
        self.grab, self.send, self.idle, self.pause = grab, send, idle, 1 / rate
        self.changed = threading.Condition()
        self.image, self.number, self.state = b'', 0, 'starting'
        self.waiting, self.sampled = 0, 0.0
        self.active_until = 0.0
        self.active_pause = min(self.pause, 1 / 30)
        self.last_seen, self.stop = None, threading.Event()
        window = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            disable_nagle_algorithm = True

            def log_message(self, *_):
                pass

            def answer(self, status, body=b'', kind='text/plain', **headers):
                self.send_response(status)
                self.send_header('Content-Type', kind)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                for name, value in headers.items():
                    self.send_header(name.replace('_', '-'), str(value))
                self.end_headers()
                self.wfile.write(body)

            def local(self):
                if self.headers.get('Host', '') in (f'127.0.0.1:{window.port}', f'localhost:{window.port}'):
                    window.last_seen = time.monotonic()
                    return True
                self.close_connection = True
                self.answer(403)
                return False

            def do_GET(self):
                if not self.local():
                    return
                path, _, after = self.path.partition('?after=')
                if path == '/':
                    self.answer(200, page.read_bytes(), 'text/html; charset=utf-8')
                elif path == '/sound' and desk:
                    sound = desk.sound()
                    self.answer(200, sound, 'audio/wav') if sound else self.answer(404)
                elif path == '/status' and desk:
                    self.answer(200, json.dumps(desk.status()).encode(), 'application/json')
                elif path == '/frame' and after.isdigit() and len(after) < 12:
                    image, number, state = window.next(int(after))
                    self.answer(200 if image else 204, image, 'image/png', X_Frame=number, X_State=state)
                else:
                    self.answer(404)

            def do_POST(self):
                if not self.local():
                    return
                size = self.headers.get('Content-Length', '')
                if self.headers.get('X-CMU') != '1' or not size.isdigit() or int(size) > (4000 if desk and self.path == '/do' else 200):
                    self.close_connection = True
                    self.answer(403)
                    return
                body = self.rfile.read(int(size))
                if self.path == '/stop':
                    self.answer(204)
                    window.stop.set()
                    return
                if self.path == '/do' and desk:
                    try:
                        reason = desk.do(json.loads(body))
                    except (ValueError, KeyError, TypeError):
                        reason = 'Not a valid request'
                    self.answer(409 if reason else 204, (reason or '').encode(), 'text/plain; charset=utf-8')
                    return
                try:
                    line = command(json.loads(body))
                except ValueError:
                    line = None
                if self.path != '/input' or not line:
                    self.answer(400)
                elif window.state != 'ready':
                    self.answer(409)
                else:
                    window.send(line)
                    window.interact()
                    self.answer(204)

        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.url = f'http://localhost:{self.port}/'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()

    def next(self, after):
        """A picture newer than AFTER, or no picture after ten quiet seconds."""
        with self.changed:
            state = self.state
            # A reconnect or a single MCP screenshot may follow a long pause.
            now = time.monotonic()
            fresh = now - self.period(now)

            def available():
                return self.number != after and self.sampled >= fresh

            self.waiting += 1
            try:
                if self.waiting == 1 and not available():
                    self.changed.notify_all()
                self.changed.wait_for(lambda: available() or self.state != state, 10)
                if available():
                    return self.image, self.number, self.state
                return b'', after, self.state
            finally:
                self.waiting -= 1

    def period(self, now):
        return self.active_pause if now < self.active_until else self.pause

    def interact(self):
        """Wake a waiting viewer and sample faster during a screen change."""
        with self.changed:
            self.active_until = time.monotonic() + 4
            self.changed.notify_all()

    def watch(self):
        start = 0.0
        while not self.stop.is_set():
            with self.changed:
                now = time.monotonic()
                if self.idle and self.last_seen is not None and now - self.last_seen > self.idle:
                    self.stop.set()
                    return
                # No QMP work without a viewer. Include capture and compression
                # in the period and recheck the deadline on input or reconnect.
                delay = start + self.period(now) - now
                if not self.waiting or delay > 0:
                    self.changed.wait(delay if self.waiting else self.pause)
                    continue
                start = now
            image = self.grab()
            if image:
                with self.changed:
                    self.sampled = time.monotonic()
                    if image != self.image:
                        self.image, self.number = image, self.number + 1
                    self.changed.notify_all()

    def set_state(self, state):
        with self.changed:
            self.state = state
            self.changed.notify_all()

    def open(self, size='860,760'):
        """Show the page in its own window on Windows; False if there is no way to."""
        for program in EDGE:
            if program.is_file():
                try:
                    subprocess.Popen([str(program), '--app=' + self.url, '--window-size=' + size], cwd='/mnt/c',
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    pass
        return False

    def close(self):
        self.stop.set()
        self.set_state('stopped')
        time.sleep(.5)      # let the page read the last state
        self.server.shutdown()
        self.server.server_close()
