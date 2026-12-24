"""One agent's owned backend and headless OEM HMI browser.

No shared default ports, localStorage, daemon state, or browser connection.
Importing this module starts nothing. MCP and Python tests use the same driver.
"""
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import time
import uuid

import httpx
from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
HMI_ROOT = Path(os.environ.get('CMU_FIRMWARE_ROOT', str(HERE / 'rootfs'))).resolve()
KEYS = {'cw': 'm', 'ccw': 'n', 'up': 'ArrowUp', 'down': 'ArrowDown',
        'left': 'ArrowLeft', 'right': 'ArrowRight', 'enter': 'Enter', 'back': 'Backspace'}
OBSERVE = """() => {
    var f = window.framework;
    var uia = f && f.getCurrentApp ? f.getCurrentApp() : '';
    var context = f && f.getCurrCtxtId ? f.getCurrCtxtId() : '';
    return {uia: uia || '', context: context || '',
        ready: !!(uia && context && f.getInputEnabled && f.getInputEnabled()),
        text: (document.body ? document.body.innerText : '').slice(0, 6000),
        viewport: {width: innerWidth, height: innerHeight}};
}"""


def choose_ports():
    """Probe a complete block; start additionally verifies its own session token."""
    for _ in range(100):
        sockets = []
        try:
            first = socket.socket()
            sockets.append(first)
            first.bind(('127.0.0.1', 0))
            base = first.getsockname()[1]
            if base > 65531:
                continue
            for port in range(base + 1, base + 5):
                sock = socket.socket()
                sockets.append(sock)
                sock.bind(('127.0.0.1', port))
            return base
        except OSError:
            continue
        finally:
            for sock in sockets:
                sock.close()
    raise RuntimeError('Could not allocate five local ports; retry sim_start.')


class AgentSimulator:
    def __init__(self):
        self.process = self.playwright = self.browser = self.page = self.http = None
        self.logfile = None
        self.session_id = self.url = self.artifacts = None
        self.errors = []
        self.counter = 0

    @staticmethod
    def doctor():
        explicit = os.environ.get('CHROMIUM_PATH')
        return {'hmi_present': (HMI_ROOT / 'jci/gui/index.html').is_file(),
                'rootfs': str(HMI_ROOT),
                'mode': 'chromium-hmi-lab', 'native_arm_opera': False,
                'tpms_addon_present': (Path(os.environ['CMU_TPMS_ROOT']) / 'install/tpms-loader.js').is_file() if os.environ.get('CMU_TPMS_ROOT') else False,
                'python': sys.executable,
                'browser_override': explicit,
                'system_chromium': shutil.which('chromium') or shutil.which('google-chrome'),
                'setup': 'python -m pip install -r hmi_lab/requirements-mcp.txt; python -m playwright install chromium',
                'extract_hmi': 'python hmi_lab/setup_gui.py /path/to/jci-full.tar',
                'isolation': 'One backend, five ports and fresh browser context per MCP process.'}

    @property
    def running(self):
        return bool(self.process and self.process.returncode is None and self.page and not self.page.is_closed())

    async def request(self, endpoint, body=None):
        if not self.http:
            raise RuntimeError('Simulator is stopped. Call sim_start first.')
        response = await (self.http.get(endpoint) if body is None else self.http.post(endpoint, json=body))
        response.raise_for_status()
        return response.json()

    async def start(self, timeout_ms=45000):
        if self.running:
            return await self.status()
        await self.stop()
        if not self.doctor()['hmi_present']:
            raise RuntimeError('Original HMI missing. Run: python hmi_lab/setup_gui.py /path/to/jci-full.tar')
        self.session_id = uuid.uuid4().hex
        self.artifacts = HERE / 'out' / 'agents' / self.session_id
        self.artifacts.mkdir(parents=True)
        self.errors = []
        self.counter = 0
        base = choose_ports()
        self.url = 'http://127.0.0.1:%d' % base
        env = dict(os.environ, MZD_SIM_PORT_BASE=str(base), MZD_SIM_SESSION=self.session_id)
        self.logfile = (self.artifacts / 'backend.log').open('wb')
        try:
            self.process = await asyncio.create_subprocess_exec(
                sys.executable, '-u', str(HERE / 'fake_mmui.py'), '--carplay', '--mute',
                cwd=HERE, env=env, stdout=self.logfile, stderr=asyncio.subprocess.STDOUT)
            # Only loopback for this owned process; never use a remote URL here.
            self.http = httpx.AsyncClient(base_url=self.url, trust_env=False, timeout=10)
            deadline = time.monotonic() + 10
            while True:
                if self.process.returncode is not None:
                    raise RuntimeError('Backend exited; inspect %s' % (self.artifacts / 'backend.log'))
                try:
                    state = await self.request('/api/dev/state')
                    if state.get('session_id') != self.session_id:
                        raise RuntimeError('Port collision with another session. Retry sim_start.')
                    break
                except httpx.TransportError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Backend did not become ready; see backend.log')
                    await asyncio.sleep(.1)
            self.playwright = await async_playwright().start()
            explicit = os.environ.get('CHROMIUM_PATH')
            installed = shutil.which('chromium') or shutil.which('google-chrome')
            options = {'headless': True}
            if explicit or installed:
                options['executable_path'] = explicit or installed
            try:
                self.browser = await self.playwright.chromium.launch(**options)
            except Exception as exc:
                raise RuntimeError('Browser launch failed. Run python -m playwright install chromium '
                                   'or set CHROMIUM_PATH. Details: %s' % exc) from exc
            context = await self.browser.new_context(viewport={'width': 800, 'height': 480})
            self.page = await context.new_page()
            self.page.set_default_timeout(10000)
            self.page.on('pageerror', lambda error: self._error('pageerror', str(error)))
            self.page.on('console', lambda msg: self._error(msg.type, msg.text)
                         if msg.type in ('warning', 'error') else None)
            await self.page.goto(self.url + '/jci/gui/index.html')
            await self.wait(uia='system', context='HomeScreen', timeout_ms=timeout_ms)
            # Bundled add-ons discover the newly-created system app on 1s polls.
            await self.page.wait_for_timeout(1200)
            return await self.status()
        except BaseException:
            await self.stop()
            raise

    def _error(self, kind, text):
        self.errors.append({'kind': kind, 'text': text[:2000]})
        self.errors = self.errors[-200:]

    async def observe(self):
        if not self.running:
            raise RuntimeError('Simulator is stopped. Call sim_start first.')
        return await self.page.evaluate(OBSERVE)

    async def status(self):
        result = {'running': self.running, 'session_id': self.session_id,
                  'mode': 'chromium-hmi-lab', 'native_arm_opera': False,
                  'url': self.url, 'artifacts': str(self.artifacts) if self.artifacts else None}
        if self.running:
            result.update(await self.observe())
            result['backend'] = await self.request('/api/dev/state')
            result['browser_messages'] = list(self.errors)
        else:
            result['setup'] = self.doctor()
        return result

    async def wait(self, uia=None, context=None, selector=None, text=None, timeout_ms=10000):
        if not self.running:
            raise RuntimeError('Simulator is stopped. Call sim_start first.')
        await self.page.wait_for_function('''([script, uia, context, selector, text]) => {
            var state = (0, eval)('(' + script + ')')();
            if (!state.ready || (uia && state.uia !== uia) || (context && state.context !== context)) return false;
            if (selector) {
                var node = document.querySelector(selector);
                if (!node || !node.getClientRects().length || getComputedStyle(node).visibility === 'hidden') return false;
            }
            return !text || state.text.indexOf(text) !== -1;
        }''', arg=[OBSERVE, uia, context, selector, text], timeout=timeout_ms)
        return await self.observe()

    async def goto(self, uia, context, timeout_ms=15000):
        await self.wait()
        await self.request('/api/goto', {'uia': uia, 'ctxt': context})
        return await self.wait(uia=uia, context=context, timeout_ms=timeout_ms)

    async def commander(self, action, steps=1):
        if action not in (*KEYS, 'home') or not 1 <= steps <= 20:
            raise ValueError('Use cw/ccw/up/down/left/right/enter/back/home and 1..20 steps.')
        for _ in range(steps):
            await self.wait()
            if action == 'home':
                await self.page.evaluate("framework.sendEventToMmui('system', 'Global.IntentHome')")
            else:
                await self.page.keyboard.press(KEYS[action])
            # The OEM updates context asynchronously after keyup, then animates.
            await self.page.wait_for_timeout(650)
            await self.wait(timeout_ms=15000)
        return await self.observe()

    async def click(self, selector=None, text=None):
        if bool(selector) == bool(text):
            raise ValueError('Provide exactly one of selector or text.')
        await self.wait()
        target = self.page.locator(selector) if selector else self.page.get_by_text(text, exact=True)
        target = target.and_(self.page.locator(':visible'))
        await target.wait_for(state='visible', timeout=10000)
        await target.scroll_into_view_if_needed()
        box = await target.bounding_box()
        if not box:
            raise ValueError('Target has no visible bounding box.')
        x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
        if not (0 <= x < 800 and 0 <= y < 480):
            raise ValueError('Target center is outside the 800x480 HMI; scroll with Commander first.')
        # OEM List2Ctrl deliberately overlays text with List2CtrlActiveArea.
        # Real pointer hit-testing must reach that layer, as on the touchscreen.
        await self.page.mouse.click(x, y)
        await self.page.wait_for_timeout(650)
        return await self.wait(timeout_ms=15000)

    async def set_vehicle(self, values):
        result = await self.request('/api/vehicle', values)
        await self.page.evaluate('''vehicle => {
            window.MZD_VEHICLE = vehicle;
            window.dispatchEvent(new CustomEvent('mzd:vehicle', {detail: vehicle}));
        }''', result)
        return result

    async def reload(self):
        await self.page.reload()
        result = await self.wait(timeout_ms=45000)
        await self.page.wait_for_timeout(1200)
        return result

    async def screenshot(self, label='screen'):
        self.counter += 1
        safe = ''.join(c for c in label if c.isalnum() or c in '-_')[:50] or 'screen'
        path = self.artifacts / ('%03d-%s.png' % (self.counter, safe))
        data = await self.page.screenshot(path=str(path))
        return data, str(path)

    async def diagnostic(self, error):
        result = {'error': str(error), 'session_id': self.session_id,
                  'backend_log': str(self.artifacts / 'backend.log') if self.artifacts else None}
        if self.running:
            with suppress(Exception):
                result['observation'] = await self.observe()
                _, result['screenshot'] = await self.screenshot('failure')
        return result

    async def stop(self):
        for obj, method in ((self.browser, 'close'), (self.playwright, 'stop'), (self.http, 'aclose')):
            if obj:
                with suppress(Exception):
                    await getattr(obj, method)()
        self.browser = self.playwright = self.page = self.http = None
        if self.process:
            if self.process.returncode is None:
                with suppress(ProcessLookupError):
                    self.process.terminate()
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=5)
                except asyncio.TimeoutError:
                    with suppress(ProcessLookupError):
                        self.process.kill()
                    await self.process.wait()
            self.process = None
        if self.logfile:
            self.logfile.close()
            self.logfile = None
        return {'running': False, 'artifacts': str(self.artifacts) if self.artifacts else None}
