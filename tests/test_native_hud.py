"""Native HUD boundaries using explicitly mocked guest replies, not firmware."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock
from native_mcp.runtime import NativeSession

EQUIPMENT=b'HUD_SETTINGS_INSTALLED_VALUE true\nHUD_SETTINGS_CONTROL_VALUE 0\n'

def settings_reply(display=0,navigation=2):
    raw=[display,14,0,2,1,20,3]
    return EQUIPMENT+''.join(f'HUD_SETTINGS_RAW_{i} {v}\n' for i,v in enumerate(raw)).encode()+f'HUD_SETTINGS_DISPLAY {display}\nHUD_SETTINGS_NAVIGATION {navigation}\nHUD_SETTINGS_VARIANT 2\n'.encode()


class NativeHudTests(unittest.IsolatedAsyncioTestCase):
    async def test_settings_use_original_readback_and_reject_missing_or_different_values(self):
        s=NativeSession();s.profile={'lab_hud_settings_prepared':True}
        s.guest=AsyncMock(return_value=settings_reply())
        result=await s.hud_settings('display',True)
        s.guest.assert_awaited_once_with('hud_settings display on',timeout=50)
        self.assertEqual(result['readback'],{'display':0,'navigation':2})
        self.assertEqual(result['enabled'],{'display':True,'navigation':False})
        self.assertTrue(result['installed']);self.assertEqual(result['control_allowed'],0)
        self.assertFalse(result['physical_hud_verified'])
        with self.assertRaises(ValueError):await s.hud_settings('navigation',True)
        s.guest=AsyncMock(return_value=b'QUEUED')
        with self.assertRaises(ValueError):await s.hud_settings()
        s.guest=AsyncMock(return_value=EQUIPMENT+b'HUD_SETTINGS_DISPLAY 0\nHUD_SETTINGS_NAVIGATION 0\n')
        with self.assertRaises(ValueError):await s.hud_settings()

    async def test_settings_reject_unprepared_guests_and_non_boolean_writes(self):
        s=NativeSession();s.guest=AsyncMock()
        with self.assertRaises(ValueError):await s.hud_settings()
        s.profile={'lab_hud_settings_prepared':True}
        for setting,value in (('display',1),('navigation',None),('status',True),('display;reboot',False)):
            with self.assertRaises(ValueError):await s.hud_settings(setting,value)
        s.guest.assert_not_awaited()

    async def test_sign_probe_is_whitelisted_through_the_guest_agent(self):
        s=NativeSession();s.profile={'lab_hud_prepared':True}
        s.guest=AsyncMock(return_value=b'HUD_CLIENT_OEM_REPLY result=100')
        result=await s.hud_probe('sign')
        s.guest.assert_awaited_once_with('hud_probe sign',timeout=15)
        self.assertEqual(result['case'],'sign');self.assertFalse(result['delivery_verified'])
        agent=(Path(__file__).resolve().parents[1]/'examples/native-agent.sh').read_text()
        self.assertIn('invalid_sync|sign|display_only|text_only|partial|',agent)
    async def test_unprepared_and_invalid_input_do_not_reach_guest(self):
        s=NativeSession();s.guest=AsyncMock()
        for operation in (s.hud_status(),s.hud_device(True),s.hud_probe('right')):
            with self.assertRaises(ValueError):await operation
        s.profile={'lab_hud_prepared':True}
        with self.assertRaises(ValueError):await s.hud_device(1)
        with self.assertRaises(ValueError):await s.hud_probe('right;reboot')
        s.guest.assert_not_awaited()

    async def test_device_ack_remains_separate_from_original_getter(self):
        s=NativeSession();s.profile={'lab_hud_prepared':True};s.guest=AsyncMock(return_value=b'QUEUED')
        result=await s.hud_device(True)
        s.guest.assert_awaited_once_with('vehicle_event','hud_present',1)
        self.assertFalse(result['consumer_verified']);self.assertFalse(result['physical_hud_verified'])

    async def test_boot_generation_discards_old_receiver_and_future_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=NativeSession();s.profile={'lab_hud_prepared':True};s.output=Path(tmp);s.session_id='TEST_DOUBLE';s.boot_ids=['boot-A']
            s.guest=AsyncMock(return_value=json.dumps({'schema':1,'source':'original-vim-vip','events':[]}).encode())
            first=await s.hud_status();s.hud_receiver.cursor=20;s.hud_receiver.current={'icon':3}
            s.boot_ids.append('boot-B');second=await s.hud_status()
            self.assertNotEqual(first['generation'],second['generation'])
            self.assertIsNone(second['guidance']);self.assertEqual(second['cursor'],0)
            self.assertTrue(s.hud_receiver.read_events(since=20)['cursor_reset_required'])

    async def test_capture_restart_changes_generation_even_without_linux_reboot(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=NativeSession();s.profile={'lab_hud_prepared':True};s.output=Path(tmp);s.session_id='CAPTURE';s.boot_ids=['same-boot']
            def body(epoch):return json.dumps({'clock_ms':1000,'snapshot':{'schema':1,'source':'original-vim-vip','epoch':epoch,'events':[]}}).encode()
            s.guest=AsyncMock(return_value=body('1:100'))
            first=await s.hud_status();s.hud_receiver.current={'icon':3};s.hud_receiver.cursor=100
            s.guest=AsyncMock(return_value=body('2:900'))
            second=await s.hud_status()
            self.assertNotEqual(first['generation'],second['generation'])
            self.assertIsNone(second['guidance']);self.assertEqual(second['cursor'],0)

    async def test_presentation_uses_oem_readback_and_disconnection_drops_latched_guidance(self):
        from native_mcp.hud import HudReceiver
        with tempfile.TemporaryDirectory() as tmp:
            s=NativeSession();s.profile={'lab_hud_prepared':True,'lab_hud_settings_prepared':True}
            s.output=Path(tmp);s.session_id='GATING';s.boot_ids=['boot']
            s.hud_receiver=HudReceiver('GATING:boot')
            s.hud_receiver.current={'icon':3,'road':'OLD','clear':False}
            empty=json.dumps({'schema':1,'source':'original-vim-vip','events':[]}).encode()
            s.guest=AsyncMock(side_effect=[empty,settings_reply(display=1,navigation=1)])
            off=await s.hud_status()
            self.assertEqual(off['presentation']['reason'],'hud_off')
            self.assertEqual(off['guidance']['road'],'OLD')
            absent=settings_reply().replace(b'INSTALLED_VALUE true',b'INSTALLED_VALUE false')
            s.guest=AsyncMock(side_effect=[empty,absent])
            gone=await s.hud_status()
            self.assertEqual(gone['presentation']['reason'],'hud_absent')
            self.assertIsNone(gone['guidance'])
            s.guest=AsyncMock(side_effect=[empty,settings_reply(navigation=1)])
            back=await s.hud_status()
            self.assertEqual(back['presentation']['reason'],'waiting_for_guidance')

    async def test_numeric_control_is_checked_before_dispatch_and_after_readback(self):
        s=NativeSession();s.profile={'lab_hud_settings_prepared':True}
        s.guest=AsyncMock(return_value=settings_reply())
        out=await s.hud_settings('height',value=0)
        s.guest.assert_awaited_once_with('hud_settings height 0',timeout=50)
        self.assertEqual(out['controls']['height'],0)
        with self.assertRaises(ValueError):await s.hud_settings('height',value=1)
