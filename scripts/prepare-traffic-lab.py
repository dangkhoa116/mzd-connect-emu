"""Clone an OFFLINE installed state and seed private synthetic GPS/HTTPS fixtures.

Never runs an installer, modifies the source state or changes app executables.
Linux only: exclusive state lock, debugfs offline writes, private TLS/auth files.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_mcp.lab import GUEST_BASE, synthetic_map


def prepare(source, destination, fixture):
    source, destination, fixture = (Path(p).resolve() for p in (source,destination,fixture))
    if any(c in str(fixture) for c in ('"','\n','\r','\\')):
        raise ValueError('Fixture path cannot contain debugfs command delimiters')
    if (destination.is_relative_to(source) or fixture.is_relative_to(source) or
            fixture.is_relative_to(destination) or destination.is_relative_to(fixture)):
        raise ValueError('State clone and fixture must be outside the source state and each other')
    if destination.exists() or fixture.exists(): raise ValueError('Choose fresh state and fixture directories')
    if not (source/'state.json').is_file() or not (source/'persistent.ext2').is_file():
        raise ValueError('Source must be a complete installed persistent state')
    with (source/'state.lock').open('a+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        shutil.copytree(source,destination)
    fixture.mkdir(parents=True, mode=0o700)
    auth = 'emu-test:'+uuid.uuid4().hex
    config = {'auth':auth,'server_version':20261113,'padding':1024*1024}
    (fixture/'fixture-private.json').write_text(json.dumps(config)+'\n')
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','3650',
        '-subj','/CN=CMU isolated map fixture','-addext','subjectAltName=IP:10.0.2.100',
        '-keyout',str(fixture/'key-private.pem'),'-out',str(fixture/'cert.pem')],
        check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    payload = synthetic_map(20261112)
    (fixture/'seed.bin').write_bytes(payload)
    (fixture/'update-private.cfg').write_text('BASE='+GUEST_BASE+'/manifest.json\nAUTH='+auth+
        '\nTRIES=1\nRESERVE_K=51200\nCURL_OPTS=--cacert /data_persist/speedmap/lab-ca.pem\n')
    for path in fixture.iterdir(): os.chmod(path,0o600)
    image = destination/'persistent.ext2'
    commands = []
    for src,dst in [('seed.bin','speedmap.bin'),('cert.pem','lab-ca.pem'),('update-private.cfg','update.cfg')]:
        # Paths below are fixed, generated fixture names; quotes protect whitespace.
        target = '/data_persist/speedmap/'+dst
        commands += ['rm '+target, 'write "'+str(fixture/src)+'" '+target]
    commands += ['rm /data_persist/speedmap/version']
    script = fixture/'debugfs-private.commands'
    script.write_text('\n'.join(commands)+'\n')
    with (fixture/'debugfs-private.log').open('w') as log:
        subprocess.run(['debugfs','-w','-f',str(script),str(image)],check=True,stdout=log,stderr=log)
    actual = subprocess.check_output(['debugfs','-R','cat /data_persist/speedmap/speedmap.bin',str(image)],stderr=subprocess.DEVNULL)
    if actual != payload: raise RuntimeError('Offline fixture readback failed; preserve clone for diagnosis')
    report = {'state':str(destination),'fixture':str(fixture),'lab_epoch':int(time.time())+2,
        'seed_version':20261112,'seed_sha256':hashlib.sha256(payload).hexdigest(),
        'scope':'Synthetic map/TLS configuration only; installed app code unchanged'}
    (fixture/'preparation.json').write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-state',required=True,type=Path)
    parser.add_argument('--state',required=True,type=Path)
    parser.add_argument('--fixture',required=True,type=Path)
    args = parser.parse_args()
    print(json.dumps(prepare(args.source_state,args.state,args.fixture),indent=2))
