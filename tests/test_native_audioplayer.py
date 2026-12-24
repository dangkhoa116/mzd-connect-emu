"""Fixed audio probe boundaries; these tests do not establish firmware audio."""
import unittest
from unittest.mock import AsyncMock, patch
from native_mcp.runtime import NativeSession


class AudioPlayerProbe(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_unprepared_names_and_shell_paths(self):
        session=NativeSession()
        session.guest=AsyncMock()
        with self.assertRaises(ValueError): await session.audioplayer_probe()
        session.profile={'lab_audio_player_selected':True}
        for name in ('default','BTHF;reboot','BTHF\n'):
            with self.assertRaises(ValueError): await session.audioplayer_probe(name)
        for file in ('/etc/passwd','/jci/bthf/prompts/../../x.wav',
                     '/jci/bthf/prompts/x.wav;reboot','/jci/bthf/prompts/é.wav',None):
            with self.assertRaises(ValueError): await session.audioplayer_probe(file=file)
        with self.assertRaises(ValueError): await session.audioplayer_probe(media=True)
        session.guest.assert_not_awaited()

    async def test_pcm_window_begins_before_dbus_request(self):
        session=NativeSession()
        session.profile={'lab_audio_player_selected':True,'audio_capture':True}
        session.guest=AsyncMock(return_value=b'AUDIOPLAYER_PlaySync int32 -4\nAUDIOPLAYER_RESULT client_id=0 open_result=0 play_result=-4 close_result=0')
        session.audio_summary=AsyncMock(side_effect=[
            {'cards':[{'file':'audio0.wav','frames':123}]},
            {'cards':[{'file':'audio0.wav','nonzero_samples':0}]}])
        with patch('native_mcp.runtime.asyncio.sleep',new_callable=AsyncMock):
            result=await session.audioplayer_probe('BTHFALERT')
        session.guest.assert_awaited_once_with('audioplayer_probe','BTHFALERT','fixture',timeout=40)
        self.assertEqual(session.audio_summary.await_args_list[-1].args,(123,))
        self.assertIn('int32 -4',result['reply'])
        self.assertEqual(result['dbus_results'],{'client_id':0,'open_result':0,'play_result':-4,'close_result':0})
        self.assertEqual(result['pcm']['cards'][0]['nonzero_samples'],0)
