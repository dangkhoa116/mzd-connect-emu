"""Opt-in and input boundaries for native lab controls; no firmware claim."""
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_mcp.runtime import NativeSession


class VehicleControls(unittest.IsolatedAsyncioTestCase):
    async def test_opt_in_and_invalid_requests_never_reach_guest(self):
        session = NativeSession()
        session.guest = AsyncMock(return_value=b'QUEUED')
        for request in (session.vehicle_event('parking_brake', 1),
                        session.vip_input('encoder2_cw'),
                        session.display_mode('blank'), session.traffic_sound_test(),
                        session.vip_button('enter'),session.display_setting('auto'),
                        session.suspend_cycle(),session.audio_focus_probe()):
            with self.assertRaises(ValueError): await request
        session.profile = {'lab_vehicle_prepared': True}
        for feature, value in [('parking_brake', 2), ('speed_raw', -1),
                               ('speed_raw', 65536), ('gear_raw', 256),
                               ('reverse', True), ('reverse;reboot', 1)]:
            with self.assertRaises(ValueError): await session.vehicle_event(feature, value)
        for encoder, count in [('encoder2_cw', 0), ('encoder2_cw', 21), ('push', 1)]:
            with self.assertRaises(ValueError): await session.vip_input(encoder, count)
        with self.assertRaises(ValueError): await session.display_mode('suspend')
        with self.assertRaises(ValueError): await session.vip_button('reboot')
        with self.assertRaises(ValueError): await session.display_setting('invalid')
        with self.assertRaises(ValueError): await session.audio_focus_probe('invalid')
        with self.assertRaises(ValueError): await session.audio_focus_probe('stock')
        with self.assertRaises(ValueError): await session.audio_focus_probe('traffic_beep')
        with self.assertRaises(ValueError): await session.audio_focus_probe('beep')
        session.profile['lab_power_prepared']=True
        for mode,seconds in [('freeze',0),('mem',11),('freeze',True),('reboot',5)]:
            with self.assertRaises(ValueError): await session.suspend_cycle(mode,seconds)
        session.guest.assert_not_awaited()

    async def test_stock_audio_requires_endpoint_and_keeps_measurement_unverified(self):
        session=NativeSession()
        session.profile={'lab_vehicle_prepared':True,'lab_audio_mixer_prepared':True}
        session.guest=AsyncMock(return_value=b'ORIGINAL_MIXER_ENDPOINT left=0 right=99')
        reply=await session.audio_focus_probe('stock')
        session.guest.assert_awaited_once_with('audio_focus_probe','stock',timeout=30)
        self.assertFalse(reply['pcm_ducking_verified'])

    async def test_traffic_beep_probe_requires_its_opt_in_and_bounded_deadline(self):
        session=NativeSession()
        session.profile={'lab_vehicle_prepared':True,'lab_traffic_beep_prepared':True}
        session.guest=AsyncMock(return_value=b'TRAFFIC_BEEP_PROBE_FINISHED')
        reply=await session.audio_focus_probe('traffic_beep')
        session.guest.assert_awaited_once_with('audio_focus_probe','traffic_beep',timeout=55)
        self.assertFalse(reply['pcm_ducking_verified'])

    async def test_ack_is_not_consumer_or_ui_verification(self):
        session = NativeSession()
        session.profile = {'lab_vehicle_prepared': True}
        session.guest = AsyncMock(return_value=b'QUEUED sequence=1')
        reply = await session.vehicle_event('speed_raw', 60)
        session.guest.assert_awaited_once_with('vehicle_event', 'speed_raw', 60)
        self.assertFalse(reply['consumer_verified'])
        reply = await session.vip_input('encoder2_ccw', 2)
        self.assertFalse(reply['ui_response_verified'])
        session.guest.assert_awaited_with('vehicle_event', 'encoder2_ccw', 2)
        self.assertFalse((await session.traffic_sound_test())['audio_output_verified'])

    async def test_native_beep_requires_endpoint_and_does_not_claim_acoustics(self):
        session=NativeSession()
        session.profile={'lab_vehicle_prepared':True,'lab_beep_output_prepared':True}
        session.guest=AsyncMock(return_value=b'NATIVE_BEEP_REPLY int32 0')
        result=await session.audio_focus_probe('beep')
        session.guest.assert_awaited_once_with('audio_focus_probe','beep',timeout=120)
        self.assertFalse(result['pcm_ducking_verified'])


if __name__ == '__main__': unittest.main()
