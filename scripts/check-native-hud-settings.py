"""Validate original jcinavi HUD settings and sign-only forwarding over Native MCP.

Requires a locally prepared --lab-hud-settings guest. This is a synthetic
client control, not a Traffic Alert workload or a physical HUD test.
"""
import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]


async def check(args):
    args.out.mkdir(parents=True,exist_ok=False)
    evidence={'scope':'Original ARM jcinavi/VBS/VIM with synthetic VIP equipment and guidance client',
              'traffic_alert_tested':False,'physical_hud_verified':False,'status':'RUNNING',
              'requested_scope':'Windshield color HUD navigation and signs; no vehicle speed/cruise/ADAS',
              'physical_position_controls_verified':False}
    async with AsyncExitStack() as stack:
        streams=await stack.enter_async_context(stdio_client(StdioServerParameters(
            command=sys.executable,args=[str(ROOT/'native_mcp/server.py')],env=dict(os.environ))))
        client=await stack.enter_async_context(ClientSession(*streams,read_timeout_seconds=timedelta(seconds=150)))
        await client.initialize()

        async def call(name,**values):
            result=await client.call_tool(name,values)
            if result.isError:raise RuntimeError(name+': '+str(result.content))
            return json.loads(next(x.text for x in result.content if x.type=='text'))

        async def equipment(present):
            request=await call('native_hud_device',present=present)
            for _ in range(30):
                settings=await call('native_hud_settings')
                probe=await call('native_hud_probe',case='status')
                if settings['installed']==present and f'HUD_CLIENT_OEM_STATUS value={int(present)}' in probe['reply']:
                    return {'request':request,'settings':settings,'vbs_getter':probe}
                await asyncio.sleep(1)
            raise AssertionError('Equipment input did not reach both original getters')

        async def guidance(sync,after_cursor=-1):
            for _ in range(40):
                state=await call('native_hud_status')
                if state['cursor']>after_cursor and (state['guidance'] or {}).get('sync')==sync:return state
                await asyncio.sleep(.5)
            raise AssertionError('No fresh original-wire HUD pair for sync '+str(sync))

        async def picture(label,visible,combined=False):
            from PIL import Image
            result=await client.call_tool('native_hud_screenshot',{'view':'combined' if combined else 'hud'})
            if result.isError:raise RuntimeError(str(result.content))
            meta=json.loads(next(x.text for x in result.content if x.type=='text'))
            path=args.out/(label+'.png');shutil.copyfile(meta['path'],path)
            assert meta['presentation']['visible']==visible
            if not combined:
                with Image.open(path) as image:assert bool(image.getbbox())==visible
            return meta

        async def full_check():
            print('Checking six equipment/settings combinations and blank pixels',flush=True)
            evidence['matrix']=[]
            for label,present,display,navigation,reason in [
                    ('A',True,True,True,'visible'),('B',True,False,True,'hud_off'),
                    ('C',True,True,False,'navigation_off'),('D',False,True,True,'hud_absent'),
                    ('E',False,False,True,'hud_absent'),('F',False,True,False,'hud_absent')]:
                device=await equipment(present)
                await call('native_hud_settings',setting='display',enabled=display)
                await call('native_hud_settings',setting='navigation',enabled=navigation)
                await call('native_hud_probe',case='clear')
                if present:await guidance(3)
                await call('native_hud_probe',case='sign')
                state=await guidance(5) if present else await call('native_hud_status')
                assert state['presentation']['reason']==reason
                shot=await picture('matrix-'+label,reason=='visible')
                evidence['matrix'].append({'case':label,'equipment':device,'state':state,'screenshot':shot})
                print('PASS matrix '+label+': '+reason,flush=True)
            await equipment(True)
            await call('native_hud_settings',setting='display',enabled=True)
            await call('native_hud_settings',setting='navigation',enabled=True)
            back=await call('native_hud_status')
            evidence['reconnect_without_old_guidance']=back
            # The OEM service may replay a complete pair on equipment return,
            # and clear it asynchronously when Navigation changes. A newly
            # serialized pair is not a stale receiver latch. Require its wire
            # cursor to advance beyond the last absent snapshot.
            if back['guidance'] is not None:
                assert back['cursor']>evidence['matrix'][-1]['screenshot']['cursor']
            else:
                assert back['presentation']['reason']=='waiting_for_guidance'
            await call('native_hud_probe',case='clear');await guidance(3)
            await call('native_hud_probe',case='right');right=await guidance(1)
            before=right['cursor']
            await call('native_hud_probe',case='display_only')
            distance=await guidance(1,before)
            assert distance['guidance']['distance']==250 and distance['guidance']['road']=='EMU HUD TEST'
            assert distance['guidance']['speed_limit']==80
            await call('native_hud_probe',case='text_only')
            renamed=await guidance(1,distance['cursor'])
            assert renamed['guidance']['road']=='EMU ROAD UPDATE' and renamed['guidance']['icon']==3
            evidence['independent_updates']={'distance':distance,'text':renamed}
            old=renamed['guidance'];expired=renamed['counters']['expired']
            await call('native_hud_probe',case='partial')
            # The setter callback precedes VIP serialization. Wait for receipt
            # and expiration on the guest clock instead of sleeping after Set.
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                partial=await call('native_hud_status')
                assert partial['guidance']==old, 'An incomplete pair replaced the visible guidance'
                if (partial['cursor']>renamed['cursor'] and not partial['pair_pending']
                        and partial['counters']['expired']>expired):
                    break
                await asyncio.sleep(.5)
            else:
                raise AssertionError(f'No expired original-wire partial pair: {partial}')
            evidence['partial_expiry']=partial
            print('PASS independent display/text updates and partial expiry',flush=True)
            evidence['glyphs']=[]
            cursor=partial['cursor']
            for name,sync,icon in [('uturn_left',2,13),('uturn_right',7,10),
                    ('destination',4,8),('straight',6,1),('roundabout',7,40)]:
                await call('native_hud_probe',case=name)
                state=await guidance(sync,cursor)
                assert state['guidance']['icon']==icon
                cursor=state['cursor']
                evidence['glyphs'].append({'case':name,'state':state,'screenshot':await picture('glyph-'+name,True)})
            evidence['combined_screenshot']=await picture('cmu-and-hud',True,combined=True)
            print('Checking original control readback and unconfirmed position writes',flush=True)
            evidence['controls']=[]
            for setting,value in [('brightness_mode',1),('brightness',5),('calibration',-1),('rotation',1),('height',3)]:
                previous=await call('native_hud_settings')
                reply=await client.call_tool('native_hud_settings',{'setting':setting,'value':value})
                if reply.isError:
                    # A CMU cache cannot confirm these motor controls without HEC
                    # feedback. Preserve the original failure; do not fake an ACK.
                    text=' '.join(x.text for x in reply.content if x.type=='text')
                    kind,raw=(6,value+3) if setting=='rotation' else (1,14-value)
                    expected=f'HUD_SETTING_READBACK type={kind} requested={raw} observed={previous["raw_settings"][str(kind)]} confirmed=0'
                    assert setting in ('rotation','height') and previous['control_allowed']==0 and expected in text,text
                    after=await call('native_hud_settings')
                    assert after['raw_settings'][str(kind)]==previous['raw_settings'][str(kind)]
                    evidence['controls'].append({'setting':setting,'status':'UNCONFIRMED_OEM_READBACK',
                        'error':text,'original_after':after,'physical_control_verified':False})
                    print('PASS fail-closed '+setting+': original readback unchanged',flush=True)
                else:
                    result=json.loads(next(x.text for x in reply.content if x.type=='text'))
                    assert result['controls'][setting]==value
                    evidence['controls'].append(result)
                    print('PASS original control '+setting,flush=True)
            evidence['reset_settings']=await call('native_hud_settings',setting='reset')
            await call('native_hud_settings',setting='display',enabled=True)
            await call('native_hud_settings',setting='navigation',enabled=True)
            await call('native_hud_probe',case='clear')
            state=await guidance(3);assert state['guidance']['clear']
            evidence['blank_clear']=await picture('clear',False)
            if args.reboot:
                print('Checking firmware reboot and fresh HUD generation',flush=True)
                old_generation=state['generation']
                await call('native_firmware_reboot')
                deadline=time.monotonic()+180
                while time.monotonic()<deadline:
                    status=await client.call_tool('native_status',{})
                    if not status.isError:
                        observed=json.loads(next(x.text for x in status.content if x.type=='text'))
                        if observed['boot_count']>1 and observed.get('qemu_reset_count',0)>0:break
                    await asyncio.sleep(1)
                else:raise AssertionError('No original firmware-requested reboot')
                for service in ('jciVBS','jciMMUI','jcinavi'):
                    await call('native_wait',condition='service_started',service=service,timeout=60)
                fresh=await call('native_hud_status')
                assert fresh['generation']!=old_generation and fresh['guidance'] is None
                assert fresh['cursor']==0
                evidence['reboot']={'observed':observed,'hud':fresh}

        try:
            caps=await call('native_capabilities')
            if not caps['prepared'].get('lab_hud_settings_prepared'):
                raise ValueError('Select a --lab-hud-settings prepared profile')
            evidence['start']=await call('native_start',seconds=900)
            print('Waiting for original ARM services',flush=True)
            deadline=time.monotonic()+180
            while True:
                result=await client.call_tool('native_wait',{'condition':'agent_ready','timeout':60})
                if not result.isError:break
                if time.monotonic()>=deadline:raise RuntimeError('Guest agent did not start')
            for service in ('jciVBS','jciUSBMGR','jciLDS','jciTime','jciMMUI','jcinavi'):
                evidence['services']=await call('native_wait',condition='service_started',service=service,timeout=60)
            evidence['cold_settings']=await call('native_hud_settings')
            evidence['selected_variant']=await call('native_hud_settings',setting='variant',value=args.variant)
            evidence['present']=await equipment(True)
            print('Checking original settings OFF/ON readback',flush=True)
            evidence['settings_transitions']=[]
            for setting,enabled in [('display',False),('navigation',False),('display',True),('navigation',True)]:
                result=await call('native_hud_settings',setting=setting,enabled=enabled)
                assert result['enabled'][setting]==enabled
                evidence['settings_transitions'].append(result)
            evidence['clear_probe']=await call('native_hud_probe',case='clear')
            evidence['clear']=await guidance(3)
            assert evidence['clear']['guidance']['clear']
            evidence['sign_probe']=await call('native_hud_probe',case='sign')
            evidence['sign']=await guidance(5,evidence['clear']['cursor'])
            sign=evidence['sign']['guidance']
            assert sign['wire']=={'icon':0,'distance_raw':0,'unit':1,'speed_limit':60,'speed_unit':1,'sync':5}
            assert sign['road']=='EMU SIGN ONLY' and not sign['clear']
            screenshot_result=await client.call_tool('native_hud_screenshot',{})
            assert not screenshot_result.isError and any(x.type=='image' for x in screenshot_result.content)
            meta=json.loads(next(x.text for x in screenshot_result.content if x.type=='text'))
            shutil.copyfile(meta['path'],args.out/'hud-sign.png')
            evidence['screenshot']=meta
            if args.full:await full_check()
            evidence['absent']=await equipment(False)
            evidence['status']='PASS'
            print('PASS original settings/readback, equipment getters and fresh sign-only VIP pair',flush=True)
        except BaseException as error:
            evidence['status']='FAIL';evidence['error']=str(error)
            try:evidence['failure_diagnostics']=await call('native_log',source='hud',limit=65536)
            except Exception as diagnostic_error:evidence['diagnostic_error']=str(diagnostic_error)
            raise
        finally:
            evidence['stop']=await call('native_stop')
            (args.out/'report-private.json').write_text(json.dumps(evidence,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True,help='Fresh private evidence directory')
    parser.add_argument('--full',action='store_true',help='Settings/equipment matrix, latching, optics controls and glyphs; synthetic client only')
    parser.add_argument('--variant',type=int,choices=(0,1,2),default=2,help='Original lab Hud_Type: 0 mono, 1 color combiner, 2 color windshield (default)')
    parser.add_argument('--reboot',action='store_true',help='With --full, verify original firmware reboot/new HUD generation')
    asyncio.run(check(parser.parse_args()))
