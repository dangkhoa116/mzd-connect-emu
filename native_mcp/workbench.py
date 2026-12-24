"""MCP-owned loopback fixture lifecycle; no guest or firmware substitutions."""
import json
from pathlib import Path
import tempfile

from native_mcp.lab import MapFixture
from native_mcp.runtime import load_profile


class NativeWorkbench:
    def __init__(self, session, fixture_factory=MapFixture):
        self.session=session;self.fixture_factory=fixture_factory
        self.fixture=self.temporary=None
        self.fixture_output=None
        self.last_fixture=None
        self.original_profile=self.fixture_directory=None

    def fixture_status(self):
        if self.fixture:return {'owned':True,**self.fixture.summary()}
        return {'owned':False,'running':False,'last':self.last_fixture}

    def fixture_select(self, mode='ok', version=None):
        if not self.fixture:raise ValueError('Start with native_start(lab_fixture=...) before selecting a fixture response')
        self.fixture.select(mode,version)
        return self.fixture_status()

    async def start(self, profile=None, seconds=900, lab_fixture=None, selection=None):
        if self.session.running:raise ValueError('A native session is already running; stop/reset it first')
        # Preflight before releasing any existing diagnostic state.
        cfg=load_profile(profile)
        if lab_fixture and cfg.get('lab_network_prepared') is not True:
            raise ValueError('Owned HTTPS fixture requires a --lab-network prepared profile')
        if lab_fixture and cfg.get('lab_server_port') is not None:
            raise ValueError('Choose either an owned lab_fixture or an external lab_server_port')
        original=cfg['_profile']
        await self.stop()
        self.original_profile=original
        self.fixture_directory=str(Path(lab_fixture).expanduser().resolve()) if lab_fixture else None
        try:
            launch_profile=original
            if lab_fixture:
                self.temporary=tempfile.TemporaryDirectory(prefix='mzd-mcp-fixture-')
                directory=Path(self.temporary.name)
                self.fixture=self.fixture_factory(self.fixture_directory,requests_path=directory/'requests-private.json')
                if selection:self.fixture.select(*selection)
                cfg['lab_server_port']=await self.fixture.start()
                cfg.pop('_profile')
                for name in ('mcu_simulator','mcu_image','mcu_can_input'):
                    if name in cfg:
                        path=Path(cfg[name]).expanduser()
                        cfg[name]=str((Path(original).parent/path).resolve())
                launch_profile=directory/'guest.json'
                launch_profile.write_text(json.dumps(cfg,indent=2)+'\n');launch_profile.chmod(0o600)
            result=await self.session.start(str(launch_profile),seconds)
            self.fixture_output=self.session.output
            result['fixture']=self.fixture_status()
            return result
        except BaseException:
            await self.stop()
            raise

    async def reset(self):
        profile=self.original_profile or (self.session.profile or {}).get('_profile')
        directory=self.fixture_directory
        selection=(self.fixture.mode,self.fixture.version) if self.fixture else None
        seconds=getattr(self.session,'seconds',900)
        await self.stop()
        return await self.start(profile,seconds,directory,selection)

    async def stop(self):
        try:
            return await self.session.stop()
        finally:
            try:
                if self.fixture:
                    await self.fixture.close()
                    self.last_fixture=self.fixture.summary()
                    if self.fixture_output:
                        (self.fixture_output/'fixture-summary.json').write_text(json.dumps(self.last_fixture,indent=2)+'\n')
            finally:
                self.fixture=None
                self.fixture_output=None
                if self.temporary:self.temporary.cleanup();self.temporary=None
