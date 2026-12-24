"""Owned fixture and offline-operation contracts; labelled doubles, not firmware."""
import json
import math
from array import array
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
import wave

from native_mcp.runtime import NativeSession
from native_mcp.workbench import NativeWorkbench


class SessionDouble:
    def __init__(self, root, fail=False):
        self.root=root;self.running=False;self.profile=None;self.output=None;self.starts=0;self.fail=fail
    async def start(self, profile, seconds):
        self.profile=json.loads(Path(profile).read_text());self.profile['_profile']=profile
        self.seconds=seconds;self.starts+=1
        self.output=self.root/str(self.starts);self.output.mkdir()
        if self.fail:raise RuntimeError('TEST DOUBLE start failed')
        self.running=True
        return {'running':True,'session_id':'TEST_DOUBLE_'+str(self.starts)}
    async def stop(self):
        self.running=False
        return {'running':False}


class FixtureDouble:
    def __init__(self, directory, requests_path):
        self.directory=directory;self.requests_path=requests_path;self.mode='ok';self.version=7;self.running=False
    async def start(self):self.running=True;return 32123
    async def close(self):self.running=False
    def select(self, mode, version=None):
        self.mode=mode
        if version is not None:self.version=version
    def summary(self):return {'running':self.running,'mode':self.mode,'server_version':self.version,'requests_total':0}


class WorkbenchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.profile=self.root/'guest.json'
        self.cfg={name:name+'.private' for name in ('kernel','initrd','root_image','mesa_image')}
        self.cfg.update(lab_network_prepared=True,mcu_image='private/mcu.mot')
        self.profile.write_text(json.dumps(self.cfg))
        self.original=self.profile.read_bytes()
        self.session=SessionDouble(self.root/'runs');self.session.root.mkdir()
        self.factory=Mock(side_effect=FixtureDouble)
        self.workbench=NativeWorkbench(self.session,self.factory)
        self.addAsyncCleanup(self.workbench.stop)

    async def test_owned_profile_and_fixture_reset_preserve_inputs_and_selection(self):
        state=await self.workbench.start(str(self.profile),60,str(self.root/'fixture'))
        self.assertTrue(state['fixture']['owned'])
        first=self.workbench.fixture;generated=Path(self.session.profile['_profile'])
        self.assertEqual(self.session.profile['lab_server_port'],32123)
        self.assertEqual(self.session.profile['mcu_image'],str(self.root/'private/mcu.mot'))
        self.workbench.fixture_select('bad_hash',8)
        await self.workbench.reset()
        self.assertFalse(first.running);self.assertFalse(generated.exists())
        self.assertEqual(self.workbench.fixture_status()['mode'],'bad_hash')
        self.assertEqual(self.workbench.fixture_status()['server_version'],8)
        self.assertEqual(self.profile.read_bytes(),self.original)
        self.assertEqual(self.factory.call_count,2)
        await self.workbench.stop()
        self.assertFalse(self.workbench.fixture_status()['owned'])
        self.assertIsNone(self.workbench.temporary)

    async def test_busy_start_does_not_release_existing_fixture(self):
        await self.workbench.start(str(self.profile),60,'fixture')
        first=self.workbench.fixture
        with self.assertRaisesRegex(ValueError,'already running'):
            await self.workbench.start(str(self.profile),60,'another-fixture')
        self.assertIs(first,self.workbench.fixture);self.assertTrue(first.running)
        self.assertEqual(self.factory.call_count,1)

    async def test_missing_network_opt_in_and_external_port_are_rejected_before_fixture_start(self):
        for changes in ({'lab_network_prepared':False},{'lab_server_port':12345}):
            self.profile.write_text(json.dumps({**self.cfg,**changes}))
            with self.assertRaises(ValueError):await self.workbench.start(str(self.profile),60,'fixture')
        self.factory.assert_not_called();self.assertEqual(self.session.starts,0)

    async def test_failed_guest_start_releases_fixture_and_private_profile(self):
        self.session.fail=True
        with self.assertRaisesRegex(RuntimeError,'TEST DOUBLE'):
            await self.workbench.start(str(self.profile),60,'fixture')
        self.assertFalse(self.workbench.fixture_status()['running'])
        self.assertIsNone(self.workbench.temporary)
        self.assertFalse(Path(self.session.profile['_profile']).exists())
        self.assertEqual(self.profile.read_bytes(),self.original)


class OfflineOperationTests(unittest.IsolatedAsyncioTestCase):
    async def test_sync_requires_actual_ack_and_does_not_claim_installation(self):
        session=NativeSession();session.guest=AsyncMock(return_value=b'CMUEMU_SYNC_COMPLETED\n')
        result=await session.sync()
        self.assertTrue(result['guest_sync_completed']);self.assertFalse(result['installation_verified'])
        session.guest.return_value=b'not an acknowledgement'
        with self.assertRaises(RuntimeError):await session.sync()

    async def test_stopped_tone_analysis_is_bounded_and_detects_both_channels(self):
        with tempfile.TemporaryDirectory() as tmp:
            session=NativeSession();session.profile={'audio_capture':True};session.output=Path(tmp)
            guest=Path(tmp)/'guest';guest.mkdir()
            data=array('h')
            for n in range(4410):
                v=round(4000*math.sin(2*math.pi*3000*n/44100)) if 600<=n<1482 else 0
                data.extend((v,v))
            with wave.open(str(guest/'audio0.wav'),'wb') as wav:
                wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(44100);wav.writeframes(data.tobytes())
            result=await session.audio_tones()
            self.assertEqual(result['beep_burst_count'],1)
            self.assertGreater(result['bands']['beep']['both_windows'],0)
            self.assertFalse(result['physical_audio_verified'])
            self.assertTrue(Path(result['report']).is_file())
            self.assertNotIn('windows',result)
            with self.assertRaises(ValueError):await session.audio_tones(card=2)

    async def test_live_guest_rejects_offline_operations_before_file_or_process_work(self):
        session=NativeSession();session.process=Mock(returncode=None)
        with patch('native_mcp.runtime.asyncio.create_subprocess_exec',new_callable=AsyncMock) as spawn:
            with self.assertRaises(ValueError):await session.installed_audit('/missing.zip')
            with self.assertRaises(ValueError):await session.audio_tones()
            spawn.assert_not_awaited()

    def test_capabilities_do_not_promote_profile_flags_to_verification(self):
        session=NativeSession();session.profile={'agent_control':True,'lab_beep_output_prepared':True}
        result=session.capabilities()
        self.assertTrue(result['prepared']['lab_beep_output_prepared'])
        self.assertFalse(result['prepared']['lab_power_prepared'])
        self.assertNotIn('audio_verified',result)


if __name__=='__main__':unittest.main()
