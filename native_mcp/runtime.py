"""Owned QEMU software-system sessions, real QMP and guest serial controls."""
import asyncio
from collections import deque
from contextlib import suppress
import json
import importlib.util
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import tempfile
import time
import uuid

from native_mcp.protocol import Reply, SERVICE, png_from_frame, frame_stats
from native_mcp.usb import UsbStorage

REPO = Path(__file__).resolve().parents[1]
KEYS = {'cw': 50, 'ccw': 49, 'up': 103, 'down': 108, 'left': 105, 'right': 106,
        'enter': 28, 'back': 14, 'home_key': 102}


def load_profile(path=None):
    value = path or os.environ.get('CMU_NATIVE_CONFIG')
    if not value:
        raise ValueError('Set CMU_NATIVE_CONFIG to a prepared native guest.json; see docs/NATIVE-MCP.md')
    source = Path(value).expanduser().resolve()
    cfg = json.loads(source.read_text())
    if not isinstance(cfg, dict):
        raise ValueError('Native guest profile must be a JSON object')
    if cfg.get('lab_server_port') is not None:
        if cfg.get('lab_network_prepared') is not True or type(cfg['lab_server_port']) is not int or not 1 <= cfg['lab_server_port'] <= 65535:
            raise ValueError('Fixture port requires --lab-network preparation and an integer port 1..65535')
    for name in ('kernel', 'initrd', 'root_image', 'mesa_image'):
        p = Path(cfg[name]).expanduser()
        cfg[name] = str((source.parent / p).resolve() if not p.is_absolute() else p.resolve())
    cfg['_profile'] = str(source)
    for name in ('state_dir', 'qemu_img'):
        if name in cfg and (name == 'state_dir' or '/' in cfg[name]):
            p = Path(cfg[name]).expanduser()
            cfg[name] = str((source.parent / p).resolve() if not p.is_absolute() else p.resolve())
    return cfg


def doctor(path=None):
    result = {'mode': 'native-qemu-software-system', 'uses_chromium': False,
              'supported_host': os.name == 'posix', 'ready_to_launch': False,
              'setup': 'docs/NATIVE-MCP.md', 'missing': []}
    try:
        cfg = load_profile(path)
        result['profile'] = cfg['_profile']
        for name in ('kernel', 'initrd', 'root_image', 'mesa_image'):
            if not Path(cfg[name]).is_file():
                result['missing'].append({'input': name, 'path': cfg[name]})
        qemu = cfg.get('qemu') or os.environ.get('QEMU_SYSTEM_ARM', 'qemu-system-arm')
        result['qemu'] = shutil.which(qemu)
        if not result['qemu']:
            result['missing'].append({'input': 'qemu', 'path': qemu})
        result['live_control_prepared'] = cfg.get('agent_control') is True
        result['guest_seconds'] = cfg.get('guest_seconds')
        result['persistent_state_selected'] = bool(cfg.get('state_dir'))
        if cfg.get('state_dir') and cfg.get('persistent_storage_prepared') is not True:
            result['missing'].append({'input': 'persistent_storage', 'error': 'Reprepare guest with persistent-storage support'})
        result['usb_storage_selected'] = cfg.get('usb_storage') is True
        if cfg.get('audio_capture') is True and not cfg.get('audio_devices',cfg.get('vehicle_services_selected',False)):
            result['missing'].append({'input':'audio_capture','error':'Audio capture requires audio_devices or vehicle_services_selected'})
        if cfg.get('state_dir') or cfg.get('usb_storage'):
            if not shutil.which(cfg.get('qemu_img', os.environ.get('QEMU_IMG', 'qemu-img'))):
                result['missing'].append({'input': 'qemu-img', 'error': 'qemu-img executable is required'})
        result['ready_to_launch'] = result['supported_host'] and not result['missing']
    except (ValueError, KeyError, OSError, TypeError) as exc:
        result['missing'].append({'input': 'profile', 'error': str(exc)})
    return result


class Qmp:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.lock = asyncio.Lock()
        self.number = 0
        self.events = deque(maxlen=256)
        self.event_sequence = 0
        self.reset_count = 0

    @classmethod
    async def connect(cls, path):
        reader, writer = await asyncio.open_unix_connection(path)
        try:
            hello = json.loads(await asyncio.wait_for(reader.readline(), 3))
            if 'QMP' not in hello:
                raise ValueError('Not a QMP greeting')
            client = cls(reader, writer)
            await client.command('qmp_capabilities')
            return client
        except BaseException:
            writer.close()
            raise

    async def command(self, name, arguments=None):
        async with self.lock:
            self.number += 1
            ident = self.number
            request = {'execute': name, 'id': ident}
            if arguments is not None:
                request['arguments'] = arguments
            self.writer.write((json.dumps(request) + '\n').encode())
            await self.writer.drain()
            async with asyncio.timeout(5):
                while True:
                    raw = await self.reader.readline()
                    if not raw:
                        raise RuntimeError('Native QMP connection closed')
                    row = json.loads(raw)
                    if 'event' in row:
                        self.event_sequence += 1
                        self.events.append((self.event_sequence, row))
                        if row['event'] == 'RESET':
                            self.reset_count += 1
                        continue
                    if row.get('id') != ident:
                        continue
                    if 'error' in row:
                        raise RuntimeError(str(row['error']))
                    return row['return']

    async def wait_event(self, name, device=None, timeout=5, since=0):
        deadline = time.monotonic() + timeout
        while True:
            for sequence, event in self.events:
                if sequence > since and event.get('event') == name and (
                    device is None or event.get('data', {}).get('device') == device):
                    return event
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('QMP event not observed: ' + name)
            # A real QMP roundtrip receives interleaved events without a second
            # concurrent reader racing command responses on the same socket.
            await asyncio.wait_for(self.command('query-status'), remaining)
            await asyncio.sleep(min(.05, max(0, deadline-time.monotonic())))

    async def close(self):
        self.writer.close()
        with suppress(Exception):
            await self.writer.wait_closed()


class NativeSession:
    def __init__(self):
        self.process = self.qmp = self.serial_writer = None
        self.reader_task = self.watcher = None
        self.socket_dir = self.output = self.logfile = None
        self.session_id = None
        self.profile = None
        self.agent_ready = False
        self.pending = None
        self.latest_frame = None
        self.latest_frame_stats = None
        self.services = {}
        self.markers = set()
        self.started_at = None
        self.last_guest_status = None
        self.legacy = None
        self.usb = None
        self.boot_ids = []

    @property
    def running(self):
        return bool(self.process and self.process.returncode is None)

    async def start(self, profile=None, seconds=900):
        if self.running:
            raise ValueError('A native session is already running; stop/reset it first')
        if not 10 <= seconds <= 3600:
            raise ValueError('Host limit must be 10..3600 seconds')
        report = doctor(profile)
        if not report['ready_to_launch']:
            raise ValueError(json.dumps(report))
        await self.stop()
        self.profile = load_profile(profile)
        self.session_id = uuid.uuid4().hex
        self.output = Path(os.environ.get('CMU_NATIVE_RUNS', str(REPO / 'runs' / 'native-agent'))) / self.session_id
        self.output.mkdir(parents=True)
        self.socket_dir = tempfile.TemporaryDirectory(prefix='mzd-native-')
        serial = Path(self.socket_dir.name) / 'console.sock'
        qmp = Path(self.socket_dir.name) / 'qmp.sock'
        self.agent_ready = False
        self.boot_ids = []
        self.latest_frame = self.last_guest_status = self.legacy = None
        self.latest_frame_stats = None
        self.services, self.markers = {}, set()
        self.seconds = seconds
        self.started_at = time.monotonic()
        cfg = self.profile
        command = [sys.executable, str(REPO / 'scripts/run-software-system.py'),
                   '--qemu', report['qemu'], '--kernel', cfg['kernel'], '--initrd', cfg['initrd'],
                   '--root-image', cfg['root_image'], '--mesa-image', cfg['mesa_image'],
                   '--seconds', str(seconds), '--owner-pid', str(os.getpid()), '--out', str(self.output / 'guest'),
                   '--agent-serial', str(serial), '--qmp', str(qmp)]
        if cfg.get('usb_storage') is True:
            command.append('--usb-storage')
        if cfg.get('agent_transport') == 'virtio-serial':
            command.append('--agent-virtio')
        if cfg.get('update_flash') is True:
            command.append('--update-flash')
        if cfg.get('lab_power_prepared') is True:
            command.append('--steady-rtc')
        if cfg.get('firmware_reboot') is True:
            command.append('--firmware-reboot')
        if cfg.get('lab_server_port') is not None:
            command += ['--lab-server-port', str(cfg['lab_server_port'])]
        if cfg.get('state_dir'):
            command += ['--state-dir', cfg['state_dir'], '--qemu-img',
                        cfg.get('qemu_img', os.environ.get('QEMU_IMG', 'qemu-img'))]
        if cfg.get('audio_devices', cfg.get('vehicle_services_selected', False)):
            command.append('--audio-devices')
        if cfg.get('audio_capture') is True:
            command.append('--audio-capture')
        for field, flag in (('mcu_simulator', '--mcu-simulator'), ('mcu_image', '--mcu-image'),
                            ('mcu_steps', '--mcu-steps'), ('mcu_can_input', '--mcu-can-input'),
                            ('mcu_can_ack_peers', '--mcu-can-ack-peers')):
            if field in cfg:
                value = cfg[field]
                if field in ('mcu_simulator', 'mcu_image', 'mcu_can_input'):
                    p = Path(value)
                    value = str((Path(cfg['_profile']).parent / p).resolve())
                command += [flag, str(value)]
        self.logfile = (self.output / 'launcher.log').open('wb')
        try:
            self.process = await asyncio.create_subprocess_exec(
                *command, cwd=REPO, start_new_session=True,
                stdout=self.logfile, stderr=asyncio.subprocess.STDOUT)
            self.watcher = asyncio.create_task(self._watch(self.process))
            deadline = time.monotonic() + 12
            while True:
                if not self.running:
                    raise RuntimeError('Native launcher exited; inspect ' + str(self.output / 'launcher.log'))
                try:
                    self.qmp = await Qmp.connect(qmp)
                    reader, self.serial_writer = await asyncio.open_unix_connection(serial, limit=8 * 1024 * 1024)
                    self.reader_task = asyncio.create_task(self._read_serial(reader))
                    self.usb = (UsbStorage(self.qmp, self.output / 'usb',
                                cfg.get('qemu_img', os.environ.get('QEMU_IMG', 'qemu-img')))
                                if cfg.get('usb_storage') is True else None)
                    break
                except (OSError, asyncio.TimeoutError):
                    if self.qmp:
                        await self.qmp.close()
                        self.qmp = None
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Native QMP/serial sockets did not become available')
                    await asyncio.sleep(.1)
            self._save({'command': command, 'profile': cfg['_profile'],
                        'snapshots': not bool(cfg.get('state_dir')), 'mesa_snapshot': True})
            return await self.status()
        except BaseException:
            await self.stop()
            raise

    async def _watch(self, process):
        await process.wait()
        if self.process is process and self.usb:
            self.usb.stopped()
        # Kill any remaining child in this newly-owned process group immediately.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)

    async def _read_serial(self, reader):
        try:
            while raw := await reader.readline():
                line = raw.decode('utf-8', 'replace').strip()
                if line.startswith('CMUEMU_AGENT_BOOT '):
                    value = line.removeprefix('CMUEMU_AGENT_BOOT ')
                    try:
                        boot_id = str(uuid.UUID(value))
                    except ValueError:
                        continue
                    if not self.boot_ids or self.boot_ids[-1] != boot_id:
                        self.boot_ids.append(boot_id)
                        self.agent_ready = False
                        self.services.clear()
                        self.latest_frame = self.latest_frame_stats = self.last_guest_status = None
                        if self.pending and not self.pending[1].done():
                            self.pending[1].set_exception(RuntimeError('Native guest rebooted during operation'))
                        self._save({'boot_ids': list(self.boot_ids), 'boot_count': len(self.boot_ids)})
                if line == 'CMUEMU_AGENT_READY 1':
                    self.agent_ready = True
                if line.startswith('Kernel panic') or line == 'CMUEMU_VIRT_SERVICES_DONE':
                    self.agent_ready = False
                if line.startswith(('CMUEMU_', 'SOFTWARE_OUTPUT_READY', 'Kernel panic')):
                    if not line.startswith('CMUEMU_AGENT '):
                        self.markers.add(line[:250])
                match = SERVICE.fullmatch(line)
                if match:
                    self.services[match[1]] = match[2]
                if self.pending:
                    reply, future = self.pending
                    if not future.done():
                        try:
                            data = reply.feed(line)
                            if data is not None:
                                future.set_result(data)
                        except Exception as exc:
                            future.set_exception(exc)
                if line == 'CMUEMU_UI_FRAME_BEGIN':
                    self.legacy = []
                    self.legacy_size = 0
                elif self.legacy is not None:
                    if line == 'CMUEMU_UI_FRAME_END':
                        import base64
                        with suppress(Exception):
                            self.latest_frame = png_from_frame(base64.b64decode(''.join(self.legacy), validate=True))
                            self.latest_frame_stats = frame_stats(self.latest_frame)
                        self.legacy = None
                    elif len(line) <= 100 and all(c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=' for c in line):
                        self.legacy.append(line)
                        self.legacy_size += len(line)
                        if self.legacy_size > 2 * 1024 * 1024:
                            self.legacy = None
        finally:
            self.agent_ready = False
            if self.pending and not self.pending[1].done():
                self.pending[1].set_exception(RuntimeError('Native guest serial disconnected'))

    async def guest(self, operation, *arguments, timeout=15):
        if not self.running or not self.agent_ready or not self.serial_writer:
            raise RuntimeError('Native guest control is not ready; prepare with --agent-control and wait for agent_ready')
        if self.qmp and not (await self.qmp.command('query-status')).get('running'):
            raise RuntimeError('Native CPUs are paused; resume with native_pause(paused=false) first')
        if self.pending:
            raise RuntimeError('Another native guest operation is pending')
        ident = uuid.uuid4().hex[:24]
        future = asyncio.get_running_loop().create_future()
        self.pending = (Reply(ident), future)
        try:
            line = ' '.join([ident, operation, *map(str, arguments)]) + '\n'
            self.serial_writer.write(line.encode('ascii'))
            await self.serial_writer.drain()
            return await asyncio.wait_for(future, timeout)
        finally:
            self.pending = None

    async def status(self, refresh=True):
        result = {'mode': 'native-qemu-software-system', 'uses_chromium': False,
                  'running': self.running, 'session_id': self.session_id,
                  'artifacts': str(self.output) if self.output else None,
                  'agent_ready': self.agent_ready, 'service_last_events': dict(self.services),
                  'boot_id': self.boot_ids[-1] if self.boot_ids else None,
                  'boot_count': len(self.boot_ids),
                  'markers': sorted(self.markers), 'home_screen_verified': False,
                  'full_cmu_boot': False, 'original_kernel': False, 'vivante_emulated': False,
                  'frame': self.latest_frame_stats,
                  'guest_status': self.last_guest_status, 'guest_status_fresh': False}
        result['usb'] = self.usb.status() if self.usb else {'enabled': False}
        result['reset_retains_state'] = bool(self.profile and self.profile.get('state_dir'))
        if self.process:
            result['exit_code'] = self.process.returncode
            result['launcher_pid'] = self.process.pid
        if self.qmp and self.running:
            with suppress(Exception):
                result['qemu'] = await self.qmp.command('query-status')
            result['qemu_reset_count'] = self.qmp.reset_count
        if refresh and self.agent_ready and self.running and result.get('qemu', {}).get('running'):
            text = (await self.guest('status')).decode('utf-8', 'replace')
            values = dict(re.findall(r'^(OPERA_ALIVE|COMPOSITOR_ALIVE|SM_ALIVE)=([01])$', text, re.M))
            for line in text.splitlines():
                match = SERVICE.fullmatch(line)
                if match:
                    self.services[match[1]] = match[2]
            self.last_guest_status = {k.lower(): v == '1' for k, v in values.items()}
            self.last_guest_status['memory_kib'] = {k: int(v) for k, v in re.findall(r'^(MemTotal|MemAvailable|MemFree):\s*(\d+) kB', text, re.M)}
            self.last_guest_status['rss_kib'] = {k.lower(): int(v) for k, v in re.findall(r'^RSS_(OPERA|COMPOSITOR|SM)_KIB=(\d+)$', text, re.M)}
            result['guest_status'] = self.last_guest_status
            result['guest_status_fresh'] = True
            result['service_last_events'] = dict(self.services)
        return result

    async def wait(self, condition='agent_ready', service=None, text=None, timeout=30):
        deadline = time.monotonic() + timeout
        while True:
            state = await self.status()
            if condition=='hud_guidance' and self.agent_ready:
                state['hud']=await self.hud_status()
            if condition in ('frame', 'frame_nonblack') and self.agent_ready and (self.latest_frame is None or condition == 'frame_nonblack'):
                with suppress(RuntimeError, ValueError, OSError):
                    self.latest_frame = png_from_frame(await self.guest('frame', timeout=min(60, max(.1, deadline-time.monotonic()))))
                    self.latest_frame_stats = frame_stats(self.latest_frame)
                    state['frame'] = self.latest_frame_stats
            matched = ((condition == 'agent_ready' and state['agent_ready']) or
                       (condition=='hud_guidance' and state.get('hud',{}).get('guidance') is not None) or
                       (condition == 'service_started' and state['running'] and state['service_last_events'].get(service) == 'SM_SVC_CMD_STARTED') or
                       (condition == 'stopped' and not state['running']) or
                       (condition == 'serial_text' and text and text in self.logs(limit=65536)['text']) or
                       (condition == 'frame' and self.latest_frame is not None) or
                       (condition == 'frame_nonblack' and self.latest_frame_stats and
                        self.latest_frame_stats['nonblack_pixels'] > 0 and not self.latest_frame_stats['exact_colorbars']))
            if matched:
                return state
            if not state['running'] and condition != 'stopped':
                raise RuntimeError('Native guest stopped before the requested condition')
            if time.monotonic() >= deadline:
                raise TimeoutError('Native wait timed out: ' + condition)
            await asyncio.sleep(1 if condition in ('frame', 'frame_nonblack') else .25)

    async def screenshot(self, label='screen'):
        if self.agent_ready and self.running:
            self.latest_frame = png_from_frame(await self.guest('frame', timeout=60))
            self.latest_frame_stats = frame_stats(self.latest_frame)
        if not self.latest_frame:
            raise RuntimeError('No native framebuffer available yet; no image is fabricated')
        safe = ''.join(c for c in label if c.isalnum() or c in '-_')[:40] or 'screen'
        path = self.output / (str(time.time_ns()) + '-' + safe + '.png')
        path.write_bytes(self.latest_frame)
        return self.latest_frame, str(path)

    def logs(self, source='serial', offset=None, limit=16000):
        if not self.output:
            raise RuntimeError('Call native_start first')
        names = {'serial': self.output / 'guest/serial.log', 'qemu': self.output / 'guest/qemu.log',
                 'launcher': self.output / 'launcher.log', 'mcu': self.output / 'guest/mcu.log'}
        if source not in names:
            raise ValueError('Unknown native log source')
        path = names[source]
        if not path.exists():
            return {'source': source, 'text': '', 'next': 0, 'available': False}
        total = path.stat().st_size
        start = max(0, total - limit) if offset is None else min(offset, total)
        with path.open('rb') as stream:
            stream.seek(start)
            data = stream.read(limit)
        return {'source': source, 'text': data.decode('utf-8', 'replace'),
                'next': start + len(data), 'total': total, 'available': True}

    async def key(self, action, steps=1):
        if action not in KEYS or not 1 <= steps <= 20:
            raise ValueError('Unknown native key or steps outside 1..20')
        replies = []
        for _ in range(steps):
            replies.append((await self.guest('key', KEYS[action])).decode('utf-8', 'replace'))
            await asyncio.sleep(.15)
        return {'events_written': True, 'guest_replies': replies,
                'ui_response_verified': False, 'state': await self.status()}

    async def pointer(self, dx, dy, click=False):
        if type(dx) is not int or type(dy) is not int or not (-32767 <= dx <= 32767 and -32767 <= dy <= 32767):
            raise ValueError('Pointer deltas must be integers in -32767..32767')
        reply = await self.guest('pointer', dx, dy, int(click))
        return {'guest_reply': reply.decode('utf-8', 'replace'), 'ui_response_verified': False}

    async def pause(self, paused):
        if not self.qmp or not self.running:
            raise RuntimeError('Native QEMU is stopped')
        await self.qmp.command('stop' if paused else 'cont')
        return await self.status(refresh=False)

    async def gps_mode(self, mode):
        if not self.profile or self.profile.get('lab_location_epoch') is None:
            raise ValueError('Synthetic LDS is not enabled in this profile')
        modes = {'normal':0, 'fast':1, 'lost':2, 'frozen':3}
        if mode not in modes: raise ValueError('Unknown GPS mode')
        return {'mode':mode, 'reply':(await self.guest('gps_mode', modes[mode])).decode(), 'app_response_verified':False}

    async def vehicle_event(self, feature, value):
        if not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('Prepare with --lab-vehicle before sending synthetic VIP events')
        allowed = {'speed_raw':(0,65535), 'parking_brake':(0,1), 'reverse':(0,1), 'illumination':(0,1),
                   'ignition_raw':(0,255), 'gear_raw':(0,255), 'brake_pedal':(0,1)}
        if feature not in allowed or type(value) is not int or not allowed[feature][0] <= value <= allowed[feature][1]:
            raise ValueError('Unsupported vehicle feature/value')
        reply = await self.guest('vehicle_event', feature, value)
        return {'source':'synthetic VIP through original VIM/VBS', 'reply':reply.decode(), 'consumer_verified':False}

    async def vip_button(self, button):
        if button not in ('enter','back','home') or not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('VIP switch buttons require --lab-vehicle and enter/back/home')
        return {'reply':(await self.guest('vip_button',button)).decode(), 'ui_response_verified':False,
                'source':'Original VIM SW3/SW4 press/release; physical Commander attribution unverified'}

    async def audio_focus_probe(self, mode='generic'):
        if mode not in ('generic','stock','traffic_beep','beep'):
            raise ValueError('Audio focus mode must be generic, stock, traffic_beep or beep')
        if not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('Original audio focus probe requires --lab-vehicle')
        if mode=='stock' and self.profile.get('lab_audio_mixer_prepared') is not True:
            raise ValueError('Stock audio probe requires --lab-audio-mixer')
        if mode=='traffic_beep' and self.profile.get('lab_traffic_beep_prepared') is not True:
            raise ValueError('Traffic beep probe requires --lab-traffic-beep')
        if mode=='beep' and self.profile.get('lab_beep_output_prepared') is not True:
            raise ValueError('Native beep probe requires --lab-beep-output')
        arguments=(mode,) if mode!='generic' else ()
        return {'reply':(await self.guest('audio_focus_probe',*arguments,timeout=120 if mode=='beep' else 55 if mode=='traffic_beep' else 30)).decode(),
                'mode':mode,
                'scope':('Unchanged Traffic release HMI with controlled camera/counter feed; original beep client trace, not simulated beep PCM'
                         if mode=='traffic_beep' else 'Original AudioSettings/VBS/VIM beep policy with modeled MCU short-beep PCM'
                         if mode=='beep' else 'Original manager with synthetic Media/InfoMix/Telephony clients; verify callbacks separately'),
                'pcm_ducking_verified':False}

    async def display_setting(self, mode):
        if mode not in ('auto','day','night') or not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('Original display setting requires --lab-vehicle and auto/day/night')
        return {'reply':(await self.guest('display_setting',mode)).decode(), 'setting_verified':False}

    async def suspend_cycle(self, mode='freeze', seconds=5):
        if mode not in ('freeze','mem') or type(seconds) is not int or not 3 <= seconds <= 10:
            raise ValueError('Suspend requires freeze/mem and integer 3..10 seconds')
        if not self.profile or self.profile.get('lab_power_prepared') is not True:
            raise ValueError('Prepare an explicit --lab-power profile first')
        return {'reply':(await self.guest('suspend_cycle',mode,seconds,timeout=45)).decode(),
                'scope':'Actual generic-kernel suspend request; verify counters, same boot and restored UI',
                'imx6_deep_sleep_verified':False, 'resume_verified':False}

    async def vip_input(self, encoder, steps=1):
        if not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('Prepare with --lab-vehicle before sending VIP input')
        if encoder not in ('encoder1_cw','encoder1_ccw','encoder2_cw','encoder2_ccw') or type(steps) is not int or not 1 <= steps <= 20:
            raise ValueError('Unsupported VIP encoder/count')
        return {'source':'synthetic VIP through original VIM input handler',
                'reply':(await self.guest('vehicle_event',encoder,steps)).decode(), 'ui_response_verified':False}

    async def display_mode(self, mode):
        if mode not in ('normal','blank','status') or not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('Display control requires a --lab-vehicle profile and normal/blank/status')
        return {'reply':(await self.guest('display_mode',mode)).decode(), 'deep_sleep_emulated':False,
                'framebuffer_verified':False}

    async def audio_summary(self, start_frame=0):
        if type(start_frame) is not int or start_frame < 0:
            raise ValueError('start_frame must be a nonnegative integer')
        if not self.profile or self.profile.get('audio_capture') is not True or not self.output:
            raise ValueError('Start an explicitly audio_capture-enabled native profile')
        from native_mcp.audio import analyze_wav
        paths = sorted((self.output/'guest').glob('audio[01].wav'))
        async def card(path):
            if path.stat().st_size == 0:
                return {'file':path.name,'audio_header_ready':False,'scope':'No virtual output stream opened'}
            result = await asyncio.to_thread(analyze_wav,path,start_frame)
            result['audio_header_ready'] = True
            return result
        return {'running':self.running, 'cards':await asyncio.gather(*[card(path) for path in paths]),
            'scope':'Virtual PCM output only; identify its trigger and inspect sound separately'}

    async def audioplayer_probe(self, device='telephonyPromptBt', file='fixture', media=False):
        if not self.profile or self.profile.get('lab_audio_player_selected') is not True:
            raise ValueError('Prepare with --lab-audio-player first')
        if device not in ('BTHF','BTHFALERT','NAVIVR','SYSVR','telephonyPrompt',
                          'telephonyPromptBt','vrGeneric','informationNavi','alertGeneric'):
            raise ValueError('Unsupported audio player device')
        if not isinstance(file,str) or (file!='fixture' and
                (len(file)>200 or '..' in file or not re.fullmatch(r'/jci/(?:bthf|bteca)/prompts/[\w/-]+\.wav',file,re.ASCII))):
            raise ValueError('Use fixture or an original prompt WAV')
        if type(media) is not bool or (media and (file!='fixture' or self.profile.get('lab_audio_mixer_prepared') is not True)):
            raise ValueError('Media comparison requires --lab-audio-mixer and fixture WAV')
        before=await self.audio_summary() if self.profile.get('audio_capture') is True else None
        starts={c['file']:c.get('frames',0) for c in before['cards']} if before else {}
        arguments=(device,file,'media') if media else (device,file)
        reply=(await self.guest('audioplayer_probe',*arguments,timeout=40)).decode()
        await asyncio.sleep(0.5)
        pcm=await self.audio_summary(starts.get('audio0.wav',0)) if before else None
        parsed=re.search(r'AUDIOPLAYER_RESULT client_id=(\d+) open_result=(-?\d+) play_result=(-?\d+) close_result=(-?\d+)',reply)
        results=dict(zip(('client_id','open_result','play_result','close_result'),map(int,parsed.groups()))) if parsed else None
        return {'reply':reply,'device':device,'file':file,'media':media,'pcm':pcm,
                'dbus_results':results,
                'scope':'Original WAV player and ALSA PCM name; virtual HDA, physical DSP/Bose unverified'}

    async def traffic_sound_test(self):
        if not self.profile or self.profile.get('lab_vehicle_prepared') is not True:
            raise ValueError('Traffic sound check requires an explicit lab vehicle profile')
        return {'reply':(await self.guest('traffic_sound_test')).decode(), 'audio_output_verified':False}

    def capabilities(self, profile=None):
        cfg = load_profile(profile) if profile else self.profile
        if cfg is None and os.environ.get('CMU_NATIVE_CONFIG'):
            cfg = load_profile()
        cfg = cfg or {}
        flags = {key: cfg.get(key) is True for key in (
            'agent_control','usb_storage','persistent_storage_prepared','firmware_reboot',
            'lab_network_prepared','lab_vehicle_prepared','lab_power_prepared',
            'lab_audio_pcm_prepared','lab_audio_mixer_prepared','lab_traffic_beep_prepared',
            'lab_audio_player_selected','lab_audio_car_pcm_prepared',
            'lab_beep_output_prepared','lab_hud_prepared','lab_hud_settings_prepared','audio_capture')}
        return {'profile_selected':bool(cfg), 'prepared':flags,
                'synthetic_gps_prepared':cfg.get('lab_location_epoch') is not None,
                'persistent_state_selected':bool(cfg.get('state_dir')),
                'recommended_client_timeout_seconds':150,
                'coverage_resource':'native://coverage',
                'scope':'Prepared profile options, not guest liveness, UI, audio or physical-hardware verification'}

    async def hud_status(self):
        if not self.profile or self.profile.get('lab_hud_prepared') is not True:
            raise ValueError('Prepare a --lab-hud guest first')
        from native_mcp.hud import HudReceiver
        from native_mcp.hud_display import presentation
        generation=str(self.session_id)+':'+(self.boot_ids[-1] if self.boot_ids else 'boot-unknown')
        raw=await self.guest('hud')
        document=json.loads(raw)
        if not isinstance(document,dict):raise ValueError('Invalid HUD snapshot document')
        snapshot=document.get('snapshot',document)
        if not isinstance(snapshot,dict):raise ValueError('Invalid HUD snapshot')
        clock_ms=document.get('clock_ms')
        if 'clock_ms' in document and (type(clock_ms) is not int or clock_ms<0):
            raise ValueError('Invalid guest HUD clock')
        epoch=snapshot.get('epoch')
        if epoch is not None:
            if not isinstance(epoch,str) or not re.fullmatch(r'[0-9]{1,12}:[0-9]{1,16}',epoch):
                raise ValueError('Invalid HUD capture epoch')
            generation+=':'+epoch
        if not hasattr(self,'hud_receiver') or self.hud_receiver.generation!=generation:
            self.hud_receiver=HudReceiver(generation)
        self.hud_receiver.ingest(snapshot)
        if clock_ms is not None:
            self.hud_receiver.advance(max(clock_ms,self.hud_receiver.last_ms or 0))
        settings=None
        if self.profile.get('lab_hud_settings_prepared'):
            settings=await self.hud_settings()
            if not settings['installed']:self.hud_receiver.disconnect()
        (self.output/'hud-wire-private.json').write_bytes(raw)
        result=self.hud_receiver.status()
        result['settings']=settings
        result['presentation']=presentation(result['guidance'],settings)
        return result

    async def hud_device(self,present):
        if type(present) is not bool or not self.profile or self.profile.get('lab_hud_prepared') is not True:
            raise ValueError('HUD device selection requires --lab-hud and boolean presence')
        return {'reply':(await self.guest('vehicle_event','hud_present',int(present))).decode(),
                'source':'synthetic VIP 0x124 full display-control record; sibling fields zero',
                'requested_present':present,'consumer_verified':False,'physical_hud_verified':False}

    async def hud_probe(self, case):
        if case not in ('right','left','long','clear','mismatch','status','unicode','roundabout','invalid_sync','sign',
                        'display_only','text_only','partial','destination','uturn_left','uturn_right','straight'):
            raise ValueError('Unknown HUD probe case')
        if not self.profile or self.profile.get('lab_hud_prepared') is not True:
            raise ValueError('Prepare a --lab-hud guest first')
        return {'case':case,'reply':(await self.guest('hud_probe '+case,timeout=15)).decode(),
                'source':'synthetic ARM client through OEM libraries', 'delivery_verified':False}

    async def hud_settings(self, setting='status', enabled=None, value=None):
        if not self.profile or self.profile.get('lab_hud_settings_prepared') is not True:
            raise ValueError('Prepare a --lab-hud-settings guest first')
        from native_mcp.hud_settings import request,parse
        command=request(setting,enabled,value)
        reply=(await self.guest(command,timeout=50)).decode()
        return parse(reply,setting,enabled,value)

    async def hud_screenshot(self, view='hud'):
        if view not in ('hud','combined'):raise ValueError('Unknown HUD screenshot view')
        status=await self.hud_status()
        module_spec=importlib.util.spec_from_file_location('cmu_hud_renderer',REPO/'scripts/hud-render.py')
        renderer=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(renderer)
        fonts={name:renderer.load_font(None,size) for name,size in [('big',54),('small',28),('limit',30)]}
        event=status['presentation']['guidance'] or {'clear':True}
        theme='color' if (status.get('settings') or {}).get('variant',0) else 'mono'
        frame=renderer.render(event,720,180,fonts,theme=theme)
        if view=='combined':
            import io
            from PIL import Image
            cmu=Image.open(io.BytesIO(png_from_frame(await self.guest('frame',timeout=60)))).convert('RGB')
            combined=Image.new('RGB',(800,660),'black');combined.paste(cmu,(0,0));combined.paste(frame,(40,480));frame=combined
        path=self.output/('hud-combined.png' if view=='combined' else 'hud-latest.png');frame.save(path)
        return path,status

    async def sync(self):
        reply = (await self.guest('sync',timeout=10)).decode('utf-8','replace')
        if reply.strip() != 'CMUEMU_SYNC_COMPLETED':
            raise RuntimeError('Guest sync acknowledgement was not observed')
        return {'reply':reply,'guest_sync_completed':True,'installation_verified':False,
                'physical_flash_durability_verified':False}

    async def audio_tones(self, card=0, start_frame=0, end_frame=None, window_ms=10, threshold=1500):
        if self.running:
            raise ValueError('Stop the native session before analyzing a finalized capture')
        if not self.profile or self.profile.get('audio_capture') is not True or not self.output:
            raise ValueError('An explicitly audio_capture-enabled native run is required')
        if type(card) is not int or card not in (0,1):raise ValueError('Select virtual card 0 or 1')
        if type(threshold) is not int or not 1<=threshold<=32768:raise ValueError('Invalid PCM threshold')
        if type(start_frame) is not int or start_frame<0:raise ValueError('Invalid start frame')
        path=self.output/'guest'/('audio%d.wav'%card)
        from native_mcp.audio import analyze_wav
        def measure():
            header=analyze_wav(path,start_frame)
            if not header['header_finalized']:raise ValueError('Capture WAV header is not finalized')
            spec=importlib.util.spec_from_file_location('cmu_tones',REPO/'scripts/check-audio-tones.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            report=module.analyze(path,threshold,end_frame,window_ms,start_frame)
            bands={name:{'left_windows':0,'right_windows':0,'both_windows':0,'peak_pcm16':[0,0]}
                   for name in ('media','alert','call','beep')}
            bursts=[];current=None
            for window in report['windows']:
                levels=window['channel_amplitude_pcm16']
                for name,stats in bands.items():
                    present=[channel[name]>=threshold for channel in levels]
                    stats['left_windows']+=present[0]
                    stats['right_windows']+=len(present)>1 and present[1]
                    stats['both_windows']+=len(present)==2 and all(present)
                    for i,channel in enumerate(levels):stats['peak_pcm16'][i]=max(stats['peak_pcm16'][i],channel[name])
                if all(channel['beep']>=threshold for channel in levels):
                    if current is None:current={'first_frame':window['start_frame'],'last_frame':window['end_frame']}
                    current['last_frame']=window['end_frame']
                elif current is not None:bursts.append(current);current=None
            if current is not None:bursts.append(current)
            destination=self.output/('audio-tones-'+uuid.uuid4().hex+'.json')
            destination.write_text(json.dumps(report,indent=2)+'\n')
            return {'report':str(destination),'card':card,'rate':report['rate'],'channels':report['channels'],
                    'start_frame':report['start_frame'],'end_frame':report['end_frame'],
                    'window_ms':window_ms,'threshold_pcm16':threshold,'bands':bands,
                    'beep_burst_count':len(bursts),'beep_bursts':bursts[:256],
                    'bursts_truncated':len(bursts)>256,'physical_audio_verified':False,
                    'scope':'Known synthetic virtual tones; correlate with original request/MCU logs, not speech or physical-speaker proof'}
        return await asyncio.to_thread(measure)

    async def installed_audit(self, kit, spec='traffic_lab', profile=None):
        if self.running:raise ValueError('Stop the native session before inspecting installed disks')
        cfg=load_profile(profile) if profile else (self.profile or load_profile())
        if not cfg.get('state_dir') or cfg.get('persistent_storage_prepared') is not True:
            raise ValueError('A persistent installed-state profile is required')
        specs={'traffic':'traffic-audit.json','traffic_lab':'traffic-lab-audit.json',
               'vietnav_cp':'vietnav-cp-audit.json'}
        if spec not in specs:raise ValueError('Unknown installed audit specification')
        kit=Path(kit).expanduser().resolve(strict=True)
        if not kit.is_file():raise ValueError('Select an existing kit ZIP file')
        output=(self.output if self.output else Path(os.environ.get('CMU_NATIVE_RUNS',str(REPO/'runs/native-agent')))) / ('audit-'+uuid.uuid4().hex)
        output.mkdir(parents=True)
        report=output/'installed-audit.json'
        command=[sys.executable,str(REPO/'skills/mzd-usb-install-test/scripts/audit-state.py'),
                 '--state-dir',cfg['state_dir'],'--kit',str(kit),'--spec',
                 str(REPO/'skills/mzd-usb-install-test/references'/specs[spec]),'--out',str(report)]
        with (output/'audit-private.log').open('wb') as log:
            process=await asyncio.create_subprocess_exec(*command,cwd=REPO,start_new_session=True,
                                                        stdout=log,stderr=asyncio.subprocess.STDOUT)
            try:
                code=await asyncio.wait_for(process.wait(),120)
            finally:
                if process.returncode is None:
                    with suppress(ProcessLookupError):os.killpg(process.pid,signal.SIGTERM)
                    try:await asyncio.wait_for(process.wait(),5)
                    except asyncio.TimeoutError:
                        with suppress(ProcessLookupError):os.killpg(process.pid,signal.SIGKILL)
                        await process.wait()
        if code:raise RuntimeError('Stopped audit failed; inspect '+str(output/'audit-private.log'))
        result=json.loads(report.read_text());result.pop('state_directory',None)
        return {'report':str(report),**result,'installation_ui_verified':False}

    async def network_link(self, up):
        if type(up) is not bool or not self.profile or not self.profile.get('lab_server_port'):
            raise ValueError('A live fixture network and boolean link state are required')
        if not self.running or not self.qmp:
            raise RuntimeError('Native QEMU is stopped')
        await self.qmp.command('set_link', {'name':'labnic', 'up':up})
        return {'link_up':up, 'app_response_verified':False}

    async def ota_check(self):
        if not self.profile or not self.profile.get('lab_server_port'):
            raise ValueError('Fixture network is not enabled')
        return {'reply':(await self.guest('ota_check')).decode(), 'update_verified':False}

    async def usb_insert(self, image, image_format='raw'):
        if not self.running or not self.qmp or not self.usb:
            raise RuntimeError('Start a live native session with usb_storage=true first')
        return await self.usb.insert(image, image_format)

    async def firmware_reboot(self):
        if not self.profile or self.profile.get('firmware_reboot') is not True:
            raise ValueError('Prepare with --firmware-reboot before requesting native SafeReboot')
        previous = self.boot_ids[-1] if self.boot_ids else None
        reply = (await self.guest('safe_reboot')).decode('utf-8', 'replace')
        return {'method_call_completed': True, 'firmware_reply': reply,
                'previous_boot_id': previous, 'reset_verified': False,
                'next': 'Observe QMP RESET, a new boot_id and fresh guest UI; a method reply alone is not a reboot'}

    async def usb_remove(self, timeout=5):
        if not self.running or not self.qmp or not self.usb:
            raise RuntimeError('Start a live native session with usb_storage=true first')
        return await self.usb.remove(timeout)

    def _save(self, extra):
        if self.output:
            path = self.output / 'session.json'
            old = json.loads(path.read_text()) if path.exists() else {}
            old.update(extra)
            old['session_id'] = self.session_id
            path.write_text(json.dumps(old, indent=2) + '\n')

    async def stop(self):
        process = self.process
        if self.profile and self.profile.get('state_dir') and self.agent_ready and self.running and not self.pending:
            synced = False
            try:
                synced = (await self.guest('sync', timeout=10)).strip() == b'CMUEMU_SYNC_COMPLETED'
            except Exception:
                pass
            self._save({'guest_sync_completed': synced})
        if process and process.returncode is None:
            # Let the launcher reap QEMU/MCU; only hard-kill the owned group
            # when that bounded cleanup fails.
            with suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 15)
            except asyncio.TimeoutError:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                await process.wait()
        if self.usb:
            self.usb.stopped()
        for task in (self.reader_task, self.watcher):
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError, Exception):
                    await task
        self.reader_task = self.watcher = None
        if self.qmp:
            self._save({'qemu_reset_count': self.qmp.reset_count})
            await self.qmp.close()
            self.qmp = None
        if self.serial_writer:
            self.serial_writer.close()
            with suppress(Exception):
                await self.serial_writer.wait_closed()
            self.serial_writer = None
        if self.socket_dir:
            self.socket_dir.cleanup()
            self.socket_dir = None
        if self.logfile:
            self.logfile.close()
            self.logfile = None
        # MCP teardown may stop an already stopped session. Preserve the actual
        # launcher exit code recorded by the first cleanup.
        self._save({'stopped': True, **({'exit_code': process.returncode} if process else {})})
        self.process = None
        self.agent_ready = False
        return await self.status(refresh=False)
