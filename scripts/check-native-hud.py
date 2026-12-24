"""Actual Native MCP HUD validation; supplied original ARM guest required."""
import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
import time
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]


async def check(args):
    async with AsyncExitStack() as stack:
        streams=await stack.enter_async_context(stdio_client(StdioServerParameters(
            command=sys.executable,args=[str(ROOT/'native_mcp/server.py')],env=dict(os.environ))))
        client=await stack.enter_async_context(ClientSession(*streams,read_timeout_seconds=timedelta(seconds=150)))
        await client.initialize()
        async def call(name,**values):
            result=await client.call_tool(name,values)
            if result.isError:raise RuntimeError(name+': '+str(result.content))
            return json.loads(next(x.text for x in result.content if x.type=='text'))
        async def ready():
            deadline=time.monotonic()+180
            while True:
                result=await client.call_tool('native_wait',{'condition':'agent_ready','timeout':60})
                if not result.isError:break
                if time.monotonic()>deadline:raise RuntimeError('HUD guest did not become ready')
            for service in ('jciVBS','jciMMUI'):
                await call('native_wait',condition='service_started',service=service,timeout=60)
        async def device(value):
            request=await call('native_hud_device',present=value)
            for _ in range(30):
                probe=await call('native_hud_probe',case='status')
                if f'HUD_CLIENT_OEM_STATUS value={int(value)}' in probe['reply']:
                    return {'request':request,'oem_readback':probe}
                await asyncio.sleep(1)
            raise AssertionError('HUD equipment status did not reach the OEM getter')
        caps=await call('native_capabilities')
        assert caps['prepared']['lab_hud_prepared']
        values={'seconds':min(3600,900+args.soak_seconds)}
        if args.lab_fixture:values['lab_fixture']=str(args.lab_fixture)
        started=await call('native_start',**values)
        out=Path(started['artifacts']);evidence={'session_id':started['session_id'],'tool_count':len((await client.list_tools()).tools)}
        try:
            await ready()
            evidence['initial']=await call('native_hud_status')
            assert evidence['initial']['guidance'] is None
            evidence['present']=await device(True)
            previous=None
            for case,sync in [('right',1),('left',2),('long',4),('unicode',6),('roundabout',7),('sign',5),('mismatch',None),('clear',3)]:
                probe=await call('native_hud_probe',case=case)
                for _ in range(40):
                    status=await call('native_hud_status');g=status['guidance'] or {}
                    if (case=='mismatch' and status['counters']['mismatch']>0) or (sync and g.get('sync')==sync):break
                    await asyncio.sleep(1)
                else:raise AssertionError('Missing expected HUD output for '+case)
                if case=='mismatch':assert status['guidance']==previous
                else:
                    image=await client.call_tool('native_hud_screenshot',{})
                    assert not image.isError and any(x.type=='image' for x in image.content)
                    meta=json.loads(next(x.text for x in image.content if x.type=='text'))
                    (out/('hud-'+case+'.png')).write_bytes(Path(meta['path']).read_bytes())
                if case=='right':assert g['icon']==3 and g['wire']['distance_raw']==1500 and g['distance']==150
                if case=='left':assert g['icon']==2
                if case=='long':assert len(g['road'])<=21 and g['distance']==1.5
                if case=='unicode':assert g['road']=='Đường "A" \\ B'
                if case=='roundabout':assert g['icon']==40
                if case=='sign':assert g['icon']==0 and not g['clear'] and g['speed_limit']==60 and g['road']=='EMU SIGN ONLY'
                if case=='clear':assert g['clear']
                evidence[case]={'probe':probe,'status':status};previous=status['guidance']
            rejected=await client.call_tool('native_hud_probe',{'case':'invalid_sync'})
            assert rejected.isError and 'HUD_CLIENT_OEM_REPLY' in str(rejected.content)
            # Msg1 is valid; the rejected Msg2 must not replace the previous complete pair.
            after_rejection=await call('native_hud_status')
            assert after_rejection['guidance']==previous
            evidence['invalid_sync']={'error':str(rejected.content),'status':after_rejection}
            evidence['events']=await call('native_hud_events',since=0,limit=128)
            if args.soak_seconds:
                began=time.monotonic();index=0;samples=[];last_sample=began-30
                while time.monotonic()-began<args.soak_seconds:
                    case='left' if index%2 else 'right';expected=2 if case=='left' else 1
                    await call('native_hud_probe',case=case)
                    for _ in range(40):
                        hud=await call('native_hud_status')
                        if (hud['guidance'] or {}).get('sync')==expected:break
                        await asyncio.sleep(1)
                    else:raise AssertionError('Soak output failed to advance')
                    assert hud['retained_events']<=128 and hud['counters']['wire_gap']==0
                    index+=1
                    if time.monotonic()-last_sample>=30:
                        sample=await call('native_status')
                        samples.append({'seconds':round(time.monotonic()-began,1),'updates':index,
                                        'hud':hud,'guest_status':sample.get('guest_status')})
                        last_sample=time.monotonic()
                    progress={'elapsed_seconds':round(time.monotonic()-began,1),'requested_seconds':args.soak_seconds,
                              'updates':index,'retained_events':hud['retained_events'],'cursor':hud['cursor']}
                    (out/'hud-soak-progress-private.json').write_text(json.dumps(progress)+'\n')
                    await asyncio.sleep(1)
                evidence['soak']={'elapsed_seconds':time.monotonic()-began,'updates':index,'samples':samples,'final':hud}
            evidence['absent']=await device(False)
            if args.reboot:
                old=(await call('native_status'))['boot_count']
                evidence['reboot_request']=await call('native_firmware_reboot')
                deadline=time.monotonic()+180
                evidence['reboot_transient_status_errors']=0
                while time.monotonic()<deadline:
                    result=await client.call_tool('native_status',{})
                    if result.isError:
                        # The old agent can disappear before the next BOOT marker.
                        # No failed status response is used as reboot evidence.
                        evidence['reboot_transient_status_errors']+=1
                        await asyncio.sleep(1);continue
                    state=json.loads(next(x.text for x in result.content if x.type=='text'))
                    if state['boot_count']>old and state['qemu_reset_count']>0:break
                    await asyncio.sleep(1)
                else:raise AssertionError('No firmware-requested RESET/new boot')
                await ready()
                fresh=await call('native_hud_status')
                assert fresh['generation']!=evidence['clear']['status']['generation'] and fresh['guidance'] is None and fresh['cursor']==0
                cursor=await call('native_hud_events',since=evidence['clear']['status']['cursor'])
                assert cursor['cursor_reset_required'] and cursor['next_cursor']==0
                evidence['after_reboot']={'state':state,'hud':fresh,'cursor':cursor}
            evidence['collect']=await call('native_collect')
            evidence['check_completed']=True
            report=out/'hud-mcp-check-private.json';report.write_text(json.dumps(evidence,indent=2)+'\n')
            print(json.dumps({'report':str(report),'session_id':started['session_id'],'tool_count':evidence['tool_count'],
                              'original_oem_wire_verified':True,'physical_hud_verified':False}),flush=True)
        finally:
            (out/'hud-mcp-check-private.json').write_text(json.dumps(evidence,indent=2)+'\n')
            await call('native_stop')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab-fixture',type=Path)
    parser.add_argument('--reboot',action='store_true')
    parser.add_argument('--soak-seconds',type=int,choices=range(0,1801),default=0,metavar='0..1800')
    asyncio.run(check(parser.parse_args()))
