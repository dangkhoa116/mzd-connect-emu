"""Interactive native USB test driver; JSON lines in, observations out.

Uses the actual repository NativeSession backend. No installer execution,
arbitrary guest shell, mock navigation, or automatic pass assertions.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import uuid

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
from native_mcp.runtime import NativeSession, load_profile
from native_mcp.lab import MapFixture


async def run(args):
    runs = args.runs.expanduser().resolve()
    driver = runs / ('driver-' + uuid.uuid4().hex)
    driver.mkdir(parents=True)
    cfg = load_profile(args.profile)
    cfg.pop('_profile', None)
    if args.state_dir:
        cfg['state_dir'] = str(args.state_dir.expanduser().resolve())
    if args.qemu:
        cfg['qemu'] = args.qemu
    if args.audio_capture:
        cfg['audio_capture'] = True
    fixture = MapFixture(args.lab_fixture) if args.lab_fixture else None
    if fixture:
        cfg['lab_server_port'] = await fixture.start()
    profile = driver / 'profile.json'
    profile.write_text(json.dumps(cfg, indent=2) + '\n')
    os.environ['CMU_NATIVE_RUNS'] = str(runs)
    session = NativeSession()

    def emit(op, value):
        line = json.dumps({'op': op, 'result': value})
        with (driver/'transcript-private.jsonl').open('a') as stream:
            stream.write(line+'\n')
        print(line, flush=True)

    try:
        emit('start', await session.start(str(profile), args.seconds))
        while line := await asyncio.to_thread(sys.stdin.readline):
            try:
                req = json.loads(line)
                with (driver/'transcript-private.jsonl').open('a') as stream:
                    stream.write(json.dumps({'request':req})+'\n')
                op = req['op']
                if op == 'stop':
                    break
                if op == 'status':
                    value = await session.status()
                elif op == 'wait':
                    condition = req.get('condition', 'agent_ready')
                    if condition not in ('agent_ready', 'service_started', 'frame', 'frame_nonblack', 'stopped'):
                        raise ValueError('Unsupported wait condition')
                    timeout = req.get('timeout', 30)
                    if not 1 <= timeout <= 60:
                        raise ValueError('Wait timeout must be 1..60 seconds')
                    value = await session.wait(condition, service=req.get('service'), timeout=timeout)
                elif op == 'frame':
                    _, path = await session.screenshot(req.get('label', 'usb-test'))
                    value = {'image': path}
                elif op == 'key':
                    value = await session.key(req['action'], req.get('steps', 1))
                elif op == 'pointer':
                    value = await session.pointer(req.get('dx', 0), req.get('dy', 0), req.get('click', False))
                elif op == 'usb_insert':
                    if not args.usb_image:
                        raise ValueError('Start driver with --usb-image before insertion')
                    value = await session.usb_insert(str(args.usb_image.expanduser().resolve()))
                elif op == 'usb_remove':
                    value = await session.usb_remove()
                elif op == 'firmware_reboot':
                    value = await session.firmware_reboot()
                elif op == 'gps_mode':
                    value = await session.gps_mode(req['mode'])
                elif op == 'vehicle_event':
                    value = await session.vehicle_event(req['feature'],req['value'])
                elif op == 'vip_button':
                    value = await session.vip_button(req['button'])
                elif op == 'audio_focus_probe':
                    value = await session.audio_focus_probe(req.get('mode','generic'))
                elif op == 'display_setting':
                    value = await session.display_setting(req['mode'])
                elif op == 'suspend_cycle':
                    value = await session.suspend_cycle(req.get('mode','freeze'),req.get('seconds',5))
                elif op == 'vip_input':
                    value = await session.vip_input(req['encoder'],req.get('steps',1))
                elif op == 'display_mode':
                    value = await session.display_mode(req['mode'])
                elif op == 'audio':
                    value = await session.audio_summary(req.get('start_frame',0))
                elif op == 'traffic_sound_test':
                    value = await session.traffic_sound_test()
                elif op == 'audioplayer_probe':
                    value = await session.audioplayer_probe(req.get('device','telephonyPromptBt'),req.get('file','fixture'),req.get('media',False))
                elif op == 'hud_status':
                    value = await session.hud_status()
                elif op == 'hud_probe':
                    value = await session.hud_probe(req.get('case','right'))
                elif op == 'hud_device':
                    value = await session.hud_device(req['present'])
                elif op == 'hud_settings':
                    value = await session.hud_settings(req.get('setting','status'),req.get('enabled'),req.get('value'))
                elif op == 'hud_events':
                    await session.hud_status()
                    value = session.hud_receiver.read_events(req.get('since',0),req.get('limit',64))
                elif op == 'hud_frame':
                    path,state = await session.hud_screenshot(req.get('view','hud'))
                    value = {'image':str(path),'generation':state['generation'],'cursor':state['cursor'],
                             'source':state['source'],'physical_hud_verified':False}
                elif op == 'network_link':
                    value = await session.network_link(req['up'])
                elif op == 'ota_check':
                    value = await session.ota_check()
                elif op == 'fixture':
                    if not fixture: raise ValueError('Start with --lab-fixture')
                    value = fixture.select(req.get('mode','ok'),req.get('version'))
                elif op == 'log':
                    source = req.get('source', 'lifecycle')
                    if source in ('guest', 'lifecycle', 'usb_status', 'lab', 'vehicle_status','hud'):
                        data = await session.guest('logs' if source == 'guest' else 'hud_diagnostics' if source=='hud' else source,timeout=35 if source=='hud' else 15)
                    elif source in ('serial', 'qemu', 'launcher', 'mcu'):
                        data = session.logs(source, limit=65536)['text'].encode()
                    else:
                        raise ValueError('Unsupported log source')
                    path = session.output / (str(time.time_ns()) + '-' + source + '-private.log')
                    path.write_bytes(data)
                    value = {'private_log': str(path), 'bytes': len(data),
                             'sha256': hashlib.sha256(data).hexdigest()}
                elif op == 'settle':
                    seconds = req.get('seconds', 3)
                    if not 0 <= seconds <= 30:
                        raise ValueError('Settle must be 0..30 seconds')
                    await asyncio.sleep(seconds)
                    value = {'elapsed_seconds': seconds, 'ui_verified': False}
                else:
                    raise ValueError('Unsupported operation')
                emit(op, value)
            except Exception as error:
                emit('error', str(error))
    finally:
        emit('stop', await session.stop())
        if fixture: await fixture.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--usb-image', type=Path)
    parser.add_argument('--state-dir', type=Path)
    parser.add_argument('--qemu')
    parser.add_argument('--audio-capture', action='store_true')
    parser.add_argument('--lab-fixture', type=Path)
    parser.add_argument('--runs', type=Path, required=True)
    parser.add_argument('--seconds', type=int, default=1800)
    asyncio.run(run(parser.parse_args()))
