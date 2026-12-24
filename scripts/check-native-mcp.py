"""Native MCP validation with explicit protocol / fixture / real-QMP / native modes."""
import argparse
import asyncio
from contextlib import AsyncExitStack, suppress
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from native_mcp.runtime import Qmp, KEYS


async def client(stack, profile=None):
    env = dict(os.environ)
    if profile: env['CMU_NATIVE_CONFIG'] = str(profile)
    streams = await stack.enter_async_context(stdio_client(StdioServerParameters(
        command=sys.executable, args=[str(ROOT / 'native_mcp/server.py')], env=env)))
    session = await stack.enter_async_context(ClientSession(*streams, read_timeout_seconds=timedelta(seconds=150)))
    await session.initialize()
    return session


async def call(session, name, **arguments):
    result = await session.call_tool(name, arguments)
    if result.isError:
        raise RuntimeError(str([getattr(b, 'text', b.type) for b in result.content]))
    return result.structuredContent or json.loads(result.content[0].text)


async def protocol_only():
    async with AsyncExitStack() as stack:
        client_a = await client(stack)
        tools = {x.name:x for x in (await client_a.list_tools()).tools}
        names = set(tools)
        assert len(names) == 41 and all(x.startswith('native_') for x in names)
        assert {'native_hud_status','native_hud_events','native_hud_screenshot','native_hud_probe','native_hud_device','native_hud_settings'} <= names
        assert tools['native_hud_screenshot'].inputSchema['properties']['view']['enum']==['hud','combined']
        assert 'variant' in tools['native_hud_settings'].inputSchema['properties']['setting']['enum']
        assert 'display_only' in tools['native_hud_probe'].inputSchema['properties']['case']['enum']
        assert 'hud' in tools['native_log'].inputSchema['properties']['source']['enum']
        assert {'native_capabilities','native_sync','native_audio_tones','native_installed_audit',
                'native_fixture_select','native_fixture_status'} <= names
        assert {'native_vip_button','native_display_setting','native_suspend_cycle','native_audio_focus_probe'} <= names
        mode=tools['native_audio_focus_probe'].inputSchema['properties']['mode']
        assert mode['enum']==['generic','stock','traffic_beep','beep'] and mode['default']=='generic'
        assert 'native_firmware_reboot' in names
        assert (await call(client_a,'native_capabilities'))['recommended_client_timeout_seconds']==150
        assert not (await call(client_a,'native_fixture_status'))['owned']
        assert 'CLI-only' in (await client_a.read_resource('native://coverage')).contents[0].text
        assert 'VBS' in (await client_a.read_resource('native://hud')).contents[0].text
        assert 'vietnav_cp' in tools['native_installed_audit'].inputSchema['properties']['spec']['enum']
        assert 'lab_fixture' in tools['native_start'].inputSchema['properties']
        assert {'native_gps_mode', 'native_network_link', 'native_ota_check'} <= names
        assert {'native_vehicle_event', 'native_vip_input', 'native_display_mode', 'native_audio_summary'} <= names
        assert 'native_traffic_sound_test' in names
        assert 'native_audioplayer_probe' in names
        assert 'telephonyPromptBt' in tools['native_audioplayer_probe'].inputSchema['properties']['device']['enum']
        assert {'native_usb_insert', 'native_usb_remove', 'native_usb_status'} <= names
        assert not (await call(client_a, 'native_status'))['running']
        guide = await client_a.read_resource('native://guide')
        assert 'QEMU' in guide.contents[0].text
        assert (await client_a.get_prompt('test_native_home')).messages
        doctor = await call(client_a, 'native_doctor')
        assert not doctor['uses_chromium']
        error = await client_a.call_tool('native_key', {'action': 'invalid'})
        assert error.isError
        error = await client_a.call_tool('native_usb_insert', {'image': '/dev/null', 'image_format': 'qcow2'})
        assert error.isError
        error = await client_a.call_tool('native_usb_remove', {'timeout': 0})
        assert error.isError
        error = await client_a.call_tool('native_firmware_reboot', {})
        assert error.isError  # No prepared guest: no forced reset/fallback.
        assert (await client_a.call_tool('native_audio_focus_probe',{'mode':'invalid'})).isError
        assert (await client_a.call_tool('native_audio_focus_probe',{'mode':'stock'})).isError
        assert (await client_a.call_tool('native_audioplayer_probe',{'device':'default;reboot'})).isError
        assert (await client_a.call_tool('native_audioplayer_probe',{'device':'telephonyPromptBt'})).isError
        for name,args in [('native_sync',{}),('native_audio_tones',{}),
                          ('native_hud_status',{}),('native_hud_probe',{'case':'right'}),
                          ('native_hud_device',{'present':True}),('native_hud_events',{}),('native_hud_screenshot',{}),
                          ('native_hud_settings',{}),
                          ('native_installed_audit',{'kit':'/missing-test-kit.zip'}),
                          ('native_fixture_select',{'mode':'ok'})]:
            result=await client_a.call_tool(name,args)
            assert result.isError and 'TypeError' not in str(result.content)
        for name,args in [('native_gps_mode',{'mode':'normal'}), ('native_network_link',{'up':True}), ('native_ota_check',{})]:
            assert (await client_a.call_tool(name,args)).isError
    print('PASS native MCP stdio: 41 tools including HUD settings, D-Bus audio player, coverage/status/guide, bounded schemas and lazy startup; no guest launched')


async def fixture():
    """NOT native firmware validation: two labelled test-double socket peers."""
    with tempfile.TemporaryDirectory() as directory:
        profile = Path(directory) / 'guest.json'
        cfg = {'qemu': str(ROOT / 'tests/fixtures/native_qemu_double.py'), 'agent_control': True,
               'lab_vehicle_prepared':True,'lab_audio_mixer_prepared':True,
               'lab_traffic_beep_prepared':True,'lab_beep_output_prepared':True,
               'audio_capture':True,'audio_devices':True}
        for key in ('kernel', 'initrd', 'root_image', 'mesa_image'):
            path = Path(directory) / key; path.write_text('TEST DOUBLE, NOT FIRMWARE')
            cfg[key] = str(path)
        profile.write_text(json.dumps(cfg))
        async with AsyncExitStack() as stack:
            a, b = await client(stack, profile), await client(stack, profile)
            aa, bb = await asyncio.gather(call(a, 'native_start'), call(b, 'native_start'))
            assert aa['session_id'] != bb['session_id']
            await asyncio.gather(call(a, 'native_wait', condition='agent_ready'), call(b, 'native_wait', condition='agent_ready'))
            state = await call(a, 'native_wait', condition='service_started', service='jciMMUI')
            assert not state['home_screen_verified'] and not state['uses_chromium']
            for mode in ('generic','stock','traffic_beep','beep'):
                probe=await call(a,'native_audio_focus_probe',mode=mode)
                assert probe['mode']==mode and not probe['pcm_ducking_verified']
                assert 'TEST DOUBLE input audio_focus_probe' in probe['reply']
                if mode!='generic':assert mode in probe['reply']
            assert (await call(a,'native_sync'))['guest_sync_completed']
            assert (await call(a,'native_capabilities'))['prepared']['lab_beep_output_prepared']
            key = await call(a, 'native_key', action='cw')
            assert 'key 50' in key['guest_replies'][0] and not key['ui_response_verified']
            await call(a, 'native_pointer', dx=12, dy=-4, click=True)
            paused = await call(a, 'native_pause', paused=True)
            assert not paused['qemu']['running']
            assert (await call(b, 'native_status'))['qemu']['running']
            await call(a, 'native_pause', paused=False)
            image = await a.call_tool('native_screenshot', {'label': 'test-double-not-native-ui'})
            assert not image.isError and any(x.type == 'image' for x in image.content)
            log = await call(a, 'native_log', offset=0)
            assert 'TEST_DOUBLE_NOT_NATIVE_FIRMWARE' in log['text']
            assert (await call(a, 'native_log', source='guest'))['snapshot']
            assert (await a.call_tool('native_log', {'source': 'guest', 'offset': 0})).isError
            assert Path((await call(a, 'native_collect'))['report']).is_file()
            reset = await call(a, 'native_reset')
            assert reset['session_id'] != aa['session_id']
            await call(a, 'native_stop')
            await call(a, 'native_stop')
            # A host-generated PCM fixture exercises the actual MCP tool, not audio hardware.
            from array import array
            import math, wave
            path=Path(reset['artifacts'])/'guest/audio0.wav'
            data=array('h')
            for n in range(4410):
                value=round(4000*math.sin(2*math.pi*3000*n/44100)) if 600<=n<1482 else 0
                data.extend((value,value))
            with wave.open(str(path),'wb') as wav:
                wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(44100);wav.writeframes(data.tobytes())
            tones=await call(a,'native_audio_tones')
            assert tones['beep_burst_count']==1 and tones['channels']==2
            assert not tones['physical_audio_verified'] and Path(tones['report']).is_file()
            b_pid = (await call(b, 'native_status'))['launcher_pid']
            # B disconnects without an explicit stop to exercise owned cleanup.
        try:
            os.killpg(b_pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise AssertionError('Owned runner group leaked on MCP disconnect')
        print('PASS labelled test double: real MCP dispatch of all four audio modes, sync, tone analysis, runner/isolation, PNG/logs/reset/cleanup')
        print('SCOPE: protocol/lifecycle only; original firmware and input behavior are not validated')


async def qmp_smoke():
    qemu = shutil.which(os.environ.get('QEMU_SYSTEM_ARM', 'qemu-system-arm'))
    if not qemu: raise RuntimeError('Actual qemu-system-arm missing; set QEMU_SYSTEM_ARM')
    with tempfile.TemporaryDirectory(prefix='mzd-qmp-smoke-') as directory:
        path = Path(directory) / 'qmp.sock'
        serial_path = Path(directory) / 'console.sock'
        # Real ARM machine with no firmware/kernel, held paused from creation.
        proc = await asyncio.create_subprocess_exec(qemu, '-M', 'virt', '-cpu', 'cortex-a15',
            '-m', '64', '-S', '-display', 'none', '-monitor', 'none',
            '-chardev', 'socket,id=console,path=' + str(serial_path) + ',server=on,wait=off,logfile=' + str(Path(directory) / 'serial.log') + ',logappend=on',
            '-serial', 'chardev:console',
            '-nic', 'none', '-qmp', 'unix:' + str(path) + ',server=on,wait=off',
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        qmp = None
        serial_writer = None
        try:
            deadline = time.monotonic() + 10
            while True:
                if proc.returncode is not None:
                    raise RuntimeError((await proc.stderr.read()).decode())
                try:
                    qmp = await Qmp.connect(path); break
                except OSError:
                    if time.monotonic() >= deadline: raise
                    await asyncio.sleep(.1)
            serial_reader, serial_writer = await asyncio.open_unix_connection(serial_path)
            assert serial_writer is not None
            assert not (await qmp.command('query-status'))['running']
            await qmp.command('cont')
            assert (await qmp.command('query-status'))['running']
            await qmp.command('stop')
            assert not (await qmp.command('query-status'))['running']
        finally:
            if serial_writer:
                serial_writer.close()
                await serial_writer.wait_closed()
            if qmp: await qmp.close()
            if proc.returncode is None:
                proc.terminate()
                try: await asyncio.wait_for(proc.wait(), 5)
                except asyncio.TimeoutError:
                    proc.kill(); await proc.wait()
        print('PASS actual QEMU ARM: QMP/serial socket handshakes, CPU resume/pause and cleanup')
        print('SCOPE: no kernel/firmware loaded; this does not validate original Opera or HomeScreen')


async def native(boot_seconds, keys, settle_seconds, key_settle_seconds):
    async with AsyncExitStack() as stack:
        a = await client(stack)
        doctor = await call(a, 'native_doctor')
        if not doctor['ready_to_launch'] or not doctor.get('live_control_prepared'):
            raise RuntimeError('Prepared original native --agent-control inputs required: ' + json.dumps(doctor))
        await call(a, 'native_start', seconds=min(3600, boot_seconds + 180))
        collected = False
        try:
            deadline = time.monotonic() + boot_seconds
            while True:
                result = await a.call_tool('native_wait', {'condition': 'agent_ready', 'timeout': min(60, max(1, int(deadline - time.monotonic())))})
                if not result.isError: break
                if time.monotonic() >= deadline: raise RuntimeError(str(result.content))
            state = await call(a, 'native_wait', condition='service_started', service='jciMMUI', timeout=60)
            if not all(state.get('guest_status', {}).get(key) for key in ('opera_alive', 'compositor_alive', 'sm_alive')):
                raise RuntimeError('Native process liveness failed: ' + json.dumps(state))
            await call(a, 'native_wait', condition='frame_nonblack', timeout=60)
            async def capture(label):
                result = await a.call_tool('native_screenshot', {'label': label})
                if result.isError or not any(x.type == 'image' for x in result.content):
                    raise RuntimeError('No native image: ' + str([getattr(x, 'text', x.type) for x in result.content]))
                metadata = json.loads(next(x.text for x in result.content if x.type == 'text'))
                print(json.dumps({'capture': label, 'path': metadata['path']}), flush=True)
            await capture('before-input')
            if settle_seconds:
                await asyncio.sleep(settle_seconds)
                await capture('settled')
            for index, action in enumerate(keys):
                await call(a, 'native_key', action=action)
                await asyncio.sleep(key_settle_seconds)
                await capture('key-%02d-%s' % (index, action))
            report = await call(a, 'native_collect')
            collected = True
            print(json.dumps({'native_control_evidence': report['report'], 'home_screen_verified': False,
                              'scope': 'Original supplied guest; inspect captured images to verify UI/input behavior'}, indent=2))
        finally:
            if not collected:
                with suppress(Exception):
                    evidence = await call(a, 'native_collect')
                    print('Failed-run native evidence: ' + evidence['report'], flush=True)
            await call(a, 'native_stop')


async def native_lab(boot_seconds, lab_fixture, kit):
    """Explicit supplied native clone; real MCP tools, not a socket double."""
    async with AsyncExitStack() as stack:
        a=await client(stack)
        caps=await call(a,'native_capabilities')
        for flag in ('agent_control','lab_network_prepared','lab_beep_output_prepared','audio_capture'):
            if not caps['prepared'][flag]:raise RuntimeError('Native lab profile missing '+flag)
        if not caps['persistent_state_selected']:raise RuntimeError('Supply an isolated persistent-state clone for the kit audit')
        started=await call(a,'native_start',seconds=min(3600,boot_seconds+400),lab_fixture=str(lab_fixture))
        assert started['fixture']['owned'] and started['fixture']['running']
        output=Path(started['artifacts']);observations={'session_id':started['session_id'],'capabilities':caps}
        try:
            deadline=time.monotonic()+boot_seconds
            while True:
                ready=await a.call_tool('native_wait',{'condition':'agent_ready','timeout':min(60,max(1,int(deadline-time.monotonic())))})
                if not ready.isError:break
                if time.monotonic()>=deadline:raise RuntimeError('Native agent did not start')
            for service in ('jciaudiosettings','jciMMUI'):
                await call(a,'native_wait',condition='service_started',service=service,timeout=60)
            observations['beep']=await call(a,'native_audio_focus_probe',mode='beep')
            assert observations['beep']['mode']=='beep' and 'AUDIO_FOCUS_PROBE_FINISHED' in observations['beep']['reply']
            assert observations['beep']['reply'].count('AUDIO_FOCUS_REPLY closeSession {}')==2
            # Exercise every selectable mode; only 403 is requested from the guest.
            for mode in ('ok','auth','closed','limit','bad_hash','slow','truncate'):
                assert (await call(a,'native_fixture_select',mode=mode))['mode']==mode
            await call(a,'native_fixture_select',mode='closed')
            observations['ota_ack']=await call(a,'native_ota_check')
            for attempt in range(30):
                fixture=await call(a,'native_fixture_status')
                if any(x['status']==403 for x in fixture['responses']):break
                await asyncio.sleep(1)
            else:raise RuntimeError('Guest HTTPS request did not reach the owned 403 fixture')
            observations['fixture']=fixture
            await call(a,'native_fixture_select',mode='ok')
            await call(a,'native_network_link',up=False);await call(a,'native_network_link',up=True)
            observations['sync']=await call(a,'native_sync')
            image=await a.call_tool('native_screenshot',{'label':'mcp-coverage-native'})
            assert not image.isError and any(x.type=='image' for x in image.content)
            observations['frame']=json.loads(next(x.text for x in image.content if x.type=='text'))
            observations['vehicle']=await call(a,'native_log',source='vehicle_status',limit=65536)
            observations['status']=await call(a,'native_status')
            observations['collect']=await call(a,'native_collect')
        finally:
            await call(a,'native_stop')
        observations['fixture_stopped']=await call(a,'native_fixture_status')
        assert not observations['fixture_stopped']['owned'] and not observations['fixture_stopped']['last']['running']
        observations['tones']=await call(a,'native_audio_tones')
        assert observations['tones']['beep_burst_count']==4 and observations['tones']['channels']==2
        assert min(observations['tones']['bands']['beep']['peak_pcm16'])>3500
        observations['audit']=await call(a,'native_installed_audit',kit=str(kit),spec='traffic_lab')
        assert sum(x.get('matches_kit') is True for x in observations['audit']['files'])==8
        report=output/'mcp-lab-check-private.json'
        report.write_text(json.dumps(observations,indent=2)+'\n')
        print(json.dumps({'native_mcp_report':str(report),'session_id':started['session_id'],
              'beep_bursts':4,'kit_matches':8,'guest_https_fixture_403':True,
              'scope':'Actual supplied ARM guest via MCP; inspect the frame, physical fidelity remains limited'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--protocol-only', action='store_true')
    modes.add_argument('--fixture', action='store_true')
    modes.add_argument('--qmp-only', action='store_true')
    modes.add_argument('--native', action='store_true')
    modes.add_argument('--native-lab',action='store_true')
    parser.add_argument('--lab-fixture',type=Path)
    parser.add_argument('--kit',type=Path)
    parser.add_argument('--boot-seconds', type=int, default=180)
    parser.add_argument('--keys', nargs='+', choices=sorted(KEYS), default=['cw'],
                        help='Native mode: input sequence; inspect each saved image to verify behavior')
    parser.add_argument('--settle-seconds', type=int, choices=range(0, 61), default=0, metavar='0..60')
    parser.add_argument('--key-settle-seconds', type=int, choices=range(0, 16), default=3, metavar='0..15')
    args = parser.parse_args()
    if args.native_lab and (not args.lab_fixture or not args.kit):parser.error('--native-lab requires --lab-fixture and --kit')
    asyncio.run(protocol_only() if args.protocol_only else fixture() if args.fixture else
                qmp_smoke() if args.qmp_only else native_lab(args.boot_seconds,args.lab_fixture,args.kit) if args.native_lab else
                native(args.boot_seconds, args.keys, args.settle_seconds, args.key_settle_seconds))
