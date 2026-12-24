"""Synthetic fixture contract checks; these do not establish native app behavior."""
import asyncio
import base64
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import ssl
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_mcp.lab import MapFixture, synthetic_map


class FixtureTests(unittest.IsolatedAsyncioTestCase):
    def test_collector_excludes_coordinates_camera_keys_and_raw_log_secrets(self):
        spec = importlib.util.spec_from_file_location('collector',Path(__file__).resolve().parents[1]/'scripts/collect-traffic-lab.py')
        collector = importlib.util.module_from_spec(spec); spec.loader.exec_module(collector)
        with tempfile.TemporaryDirectory() as tmp:
            value = {'db':20261113,'gps':{'lat':11.123456,'lon':106.123456,'ok':True,'kmh':85},
                     'road':{'name':'PRIVATE ROAD NAME','limit':50},'cam':{'key':'PRIVATE_CAMERA_COORDS','dist':220}}
            (Path(tmp)/'1-lab-private.log').write_text('FILE /tmp/speedmap/data.json\n'+json.dumps(value)+
                '\nFILE /tmp/speedmap/update.log\nAUTH=PRIVATE_TOKEN\n'+
                'curl runs on the head unit\nFILE /sys/class/net/eth0/carrier\n1\n')
            result = collector.collect(tmp)
            text = json.dumps(result)
            for secret in ('11.123456','106.123456','PRIVATE ROAD NAME','PRIVATE_CAMERA_COORDS','PRIVATE_TOKEN'):
                self.assertNotIn(secret,text)
            row = result['observations'][0]
            self.assertTrue(row['tls_clock_fix_observed'])
            self.assertEqual(row['data']['gps'],{'ok':True,'kmh':85})

    async def test_verified_tls_auth_resume_and_corrupt_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = 'emu-test:CaseSensitiveAbCD'
            (root/'fixture-private.json').write_text(json.dumps({'auth':auth,'server_version':20261113,'padding':256}))
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost',
                '-keyout',str(root/'key-private.pem'),'-out',str(root/'cert.pem')],
                check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            original_log=root/'requests-sanitized.json';original_log.write_text('EXISTING INPUT LOG')
            owned_log=root/'owned-requests.json'
            fixture = MapFixture(root,requests_path=owned_log)
            port = await fixture.start()
            context = ssl.create_default_context(cafile=str(root/'cert.pem'))
            async def get(path, credentials=auth, extra=''):
                reader,writer = await asyncio.open_connection('127.0.0.1',port,ssl=context,server_hostname='localhost')
                token = base64.b64encode(credentials.encode()).decode()
                writer.write(f'GET {path} HTTP/1.1\r\nHost: localhost\r\nAuthorization: Basic {token}\r\n{extra}\r\n'.encode())
                await writer.drain()
                data = await reader.read()
                writer.close(); await writer.wait_closed()
                return data.split(b'\r\n\r\n',1)
            try:
                header,body = await get('/manifest.json')
                self.assertIn(b'200',header)
                manifest = json.loads(body)
                _,compressed = await get('/speedmap.bin.gz')
                payload = gzip.decompress(compressed)
                self.assertEqual(hashlib.sha256(payload).hexdigest(),manifest['sha256'])
                self.assertEqual(struct.unpack_from('<I',payload,8)[0],20261113)
                header,tail = await get('/speedmap.bin.gz',extra='Range: bytes=17-\r\n')
                self.assertIn(b'206',header); self.assertEqual(tail,compressed[17:])
                header,_ = await get('/manifest.json',credentials=auth.lower())
                self.assertIn(b'401',header)
                fixture.select('bad_hash',20261114)
                _,body = await get('/manifest.json')
                self.assertEqual(json.loads(body)['sha256'],'0'*64)
                self.assertNotIn(auth,owned_log.read_text())
                self.assertEqual(original_log.read_text(),'EXISTING INPUT LOG')
                self.assertNotIn(auth,json.dumps(fixture.summary()))
                self.assertEqual(fixture.summary()['requests_total'],5)
                # Unknown URL/query strings are not exposed by summary.
                await get('/unknown?secret=PRIVATE_QUERY')
                self.assertNotIn('PRIVATE_QUERY',json.dumps(fixture.summary()))
                # Stopping owns active slow TLS handlers as well as the listener.
                fixture.padding=128*1024;fixture.select('slow')
                reader,writer=await asyncio.open_connection('127.0.0.1',port,ssl=context,server_hostname='localhost')
                token=base64.b64encode(auth.encode()).decode()
                writer.write(f'GET /speedmap.bin HTTP/1.1\r\nHost: localhost\r\nAuthorization: Basic {token}\r\n\r\n'.encode())
                await writer.drain();await reader.readuntil(b'\r\n\r\n')
                self.assertTrue(fixture.handlers)
                await asyncio.wait_for(fixture.close(),2)
                self.assertFalse(fixture.handlers);self.assertIsNone(fixture.server)
                await asyncio.wait_for(reader.read(),2)
                writer.close();await writer.wait_closed()
                self.assertEqual(fixture.summary()['requests_total'],7)
            finally: await fixture.close()

    def test_synthetic_map_index_bounds(self):
        data = synthetic_map(20261112)
        magic,version,ncells,index,scale = struct.unpack_from('<8sIIII',data)
        self.assertEqual((magic,version,index,scale),(b'SPDMAP1\0',20261112,32,10000))
        keys = []
        for i in range(ncells):
            key,offset,length = struct.unpack_from('<III',data,index+12*i)
            keys.append(key)
            self.assertGreaterEqual(offset,index+12*ncells)
            self.assertLessEqual(offset+length,len(data))
            self.assertEqual(struct.unpack_from('<H',data,offset)[0],4)
        self.assertEqual(keys,sorted(set(keys)))


if __name__ == '__main__': unittest.main()
