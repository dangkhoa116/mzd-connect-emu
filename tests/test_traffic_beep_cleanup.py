"""Fixture-only cleanup tests; no HMI, firmware or acoustic behavior claimed."""
import hashlib
import os
from pathlib import Path
import subprocess
import shlex
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name=='posix','Requires POSIX process signals and /proc')
class TrafficBeepCleanup(unittest.TestCase):
    def exercise(self, invalid_identity=False):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);app=root/'app';run=root/'run';work=root/'work';bin=root/'bin'
            (app/'hmi').mkdir(parents=True);run.mkdir();bin.mkdir()
            code=b'TEST FIXTURE, NOT TRAFFIC APP'
            (app/'hmi/speedmap.js').write_bytes(code)
            (app/'cfg').write_text('voice=off\n');(app/'say.cfg').write_text('SAY=none\n')
            original={'data.json':b'{"original":1}\n','data.js':b'original feed\n'}
            for name,value in original.items():(run/name).write_bytes(value)
            busybox=bin/'busybox'
            busybox.write_text('#!/bin/sh\nif [ "$1" = timeout ]; then shift; shift; seconds=$1; shift; exec timeout "$seconds" "$@"; fi\nexec "$@"\n')
            busybox.chmod(0o755)
            firmware=os.environ.get('CMU_TEST_FIRMWARE_ROOT')
            if firmware:
                busybox.write_text('#!/bin/sh\nexec qemu-arm -L '+shlex.quote(firmware)+' '+shlex.quote(firmware+'/bin/busybox')+' "$@"\n')
            lua=bin/'lua'
            lua.write_text('#!/bin/sh\nprintf changed > "'+str(run/'data.json')+'"\nprintf changed > "'+str(run/'data.js')+'"\nexit 9\n')
            lua.chmod(0o755)
            marker=str(app/'speedmapd.lua') if not invalid_identity else 'unrelated-process'
            producer=subprocess.Popen([sys.executable,'-c','import time; time.sleep(40)',marker])
            try:
                (run/'speedmapd.pid').write_text(str(producer.pid))
                script=(Path(__file__).resolve().parents[1]/'examples/lab-traffic-beep.sh').read_text()
                for before,after in [('/data_persist/speedmap',str(app)),('/tmp/speedmap',str(run)),
                                     ('/tmp/cmu-lab-traffic-beep',str(work)),('/usr/bin/lua',str(lua))]:
                    script=script.replace(before,after)
                script=script.replace('a19c8a689350e8541d3a9443dbf20b30943e5badd0eabc42c8633e20bd5948f9',hashlib.sha256(code).hexdigest())
                path=root/'probe.sh';path.write_text(script)
                env=dict(os.environ,PATH=str(bin)+os.pathsep+os.environ['PATH'])
                command=['qemu-arm','-L',firmware,firmware+'/bin/busybox','sh',str(path)] if firmware else ['sh',str(path)]
                result=subprocess.run(command,env=env,capture_output=True,text=True,timeout=8)
                self.assertEqual(result.returncode,1 if invalid_identity else 9)
                self.assertEqual({name:(run/name).read_bytes() for name in original},original)
                self.assertNotIn('T',Path('/proc/'+str(producer.pid)+'/status').read_text().split('State:')[1].splitlines()[0])
                self.assertFalse(work.exists())
                if invalid_identity:self.assertIn('producer_identity',result.stderr)
                else:self.assertIn('TRAFFIC_BEEP_FEED_RESTORED',result.stdout)
            finally:
                producer.terminate();producer.wait(timeout=5)

    def test_failed_player_restores_feed_and_resumes_producer(self):self.exercise()
    def test_unrelated_process_is_rejected_before_mutation(self):self.exercise(True)


if __name__=='__main__':unittest.main()
