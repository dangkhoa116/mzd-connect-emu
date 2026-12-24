"""Clone stopped installed state and optionally seed a private app sound fixture.

No app executable changes. The original Traffic Alert CGI/say script handles
playback using its supported aplay backend on the virtual HDA device.
"""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import wave


def prepare(source,state,fixture,sound=None):
    source,state,fixture=(Path(p).resolve() for p in (source,state,fixture))
    if any(a.is_relative_to(b) for a,b in ((state,source),(fixture,source),(fixture,state),(state,fixture))):
        raise ValueError('Choose separate source, clone and fixture directories')
    if state.exists() or fixture.exists():raise ValueError('Choose fresh output directories')
    if any(c in str(fixture) for c in ('"','\n','\r','\\')):raise ValueError('Unsafe debugfs fixture path')
    if not all((source/name).is_file() for name in ('state.lock','state.json','root.qcow2','persistent.ext2')):
        raise ValueError('Source is not complete installed state')
    payload=None
    if sound:
        sound=Path(sound).resolve(strict=True)
        if not sound.is_file() or sound.stat().st_size>450000:raise ValueError('Sound fixture must be a small PCM WAV')
        with wave.open(str(sound),'rb') as wav:
            if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getcomptype())!=(1,2,22050,'NONE') or not 0<wav.getnframes()<=220500:
                raise ValueError('Supply mono PCM16 22050 Hz, at most 10 seconds')
        payload=sound.read_bytes()
    with (source/'state.lock').open('rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        shutil.copytree(source,state)
    fixture.mkdir(parents=True,mode=0o700)
    report={'scope':'Offline clone; optional synthetic sound inputs only; app code unchanged','sound_fixture':payload is not None}
    if payload is not None:
        image=state/'persistent.ext2'
        existing=subprocess.check_output(['debugfs','-R','cat /data_persist/speedmap/cfg',str(image)],stderr=subprocess.DEVNULL).decode()
        lines=[line for line in existing.splitlines() if not line.startswith('voice=')]
        (fixture/'cfg').write_text('\n'.join(lines+['voice=beep'])+'\n')
        (fixture/'say.cfg').write_text('SAY=aplay\nSAY_DEV=plughw:0,0\nSAY_BUS=service\nSAY_MODE=0\n')
        (fixture/'beep.wav').write_bytes(payload)
        script=fixture/'debugfs-private.commands'
        commands=['mkdir /data_persist/speedmap/voice']
        for src,target in [('beep.wav','voice/beep.wav'),('cfg','cfg'),('say.cfg','say.cfg')]:
            dest='/data_persist/speedmap/'+target
            commands+=['rm '+dest,'write "'+str(fixture/src)+'" '+dest,
                       'set_inode_field '+dest+' mode 0100644']
        script.write_text('\n'.join(commands)+'\n')
        with (fixture/'debugfs-private.log').open('w') as log:
            subprocess.run(['debugfs','-w','-f',str(script),str(image)],check=True,stdout=log,stderr=log)
        for src,target in [('beep.wav','voice/beep.wav'),('cfg','cfg'),('say.cfg','say.cfg')]:
            actual=subprocess.check_output(['debugfs','-R','cat /data_persist/speedmap/'+target,str(image)],stderr=subprocess.DEVNULL)
            if actual!=(fixture/src).read_bytes():raise RuntimeError('Fixture readback failed; preserve clone')
        report.update(clip_sha256=hashlib.sha256(payload).hexdigest(),backend='supported app aplay / virtual plughw:0,0',voice='beep')
    (fixture/'preparation.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-state',type=Path,required=True)
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--fixture',type=Path,required=True)
    parser.add_argument('--sound-fixture',type=Path)
    args=parser.parse_args()
    print(json.dumps(prepare(args.source_state,args.state,args.fixture,args.sound_fixture),indent=2))
