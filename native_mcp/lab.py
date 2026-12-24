"""Loopback-only HTTPS map fixture and deterministic synthetic road data.

No production endpoints or map data. A fixture CA is selected explicitly in
the cloned guest; the installed updater still verifies TLS/size/SHA/magic.
"""
import asyncio
import base64
import gzip
import hashlib
import json
from pathlib import Path
import random
import ssl
import struct

GUEST_BASE = 'https://10.0.2.100:8443'


def synthetic_map(version, limit=60, padding=0):
    """Valid SPDMAP1 cells along an invented east/west road, not a real route."""
    cells = {}
    name = b'EMU TEST ROAD'
    for cy in (1109, 1110):
        for cx in (10659, 10660, 10661):
            def i24(value): return struct.pack('<i',value)[:3]
            # Split the one-kilometre road into 250 m-ish pieces in every cell.
            segments = []
            for x in range(106600000,106608000,2000):
                segments.append(bytes((limit,limit,len(name)))+name+b'\x02'+
                    i24(x-cx*10000)+i24(11100000-cy*10000)+struct.pack('<hh',2000,0))
            cameras = []
            if cx == 10660 and cy == 1110:
                cameras = [i24(3500)+i24(0)+struct.pack('<BBH',10,limit,90),
                           i24(1000)+i24(0)+struct.pack('<BBH',1,limit,90)]
            cells[cy*65536+cx] = struct.pack('<HH',len(segments),len(cameras))+b''.join(segments+cameras)
    offset = 32+len(cells)*12
    index = bytearray()
    for key,blob in sorted(cells.items()):
        index += struct.pack('<III',key,offset,len(blob)); offset += len(blob)
    header = b'SPDMAP1\0'+struct.pack('<IIII',version,len(cells),32,10000)+bytes(8)
    # Ignored tail makes slow/interrupted downloads observable without real maps.
    tail = random.Random(116).randbytes(padding)
    return header+index+b''.join(blob for _,blob in sorted(cells.items()))+tail


class MapFixture:
    MODES = {'ok','auth','closed','limit','bad_hash','slow','truncate'}

    def __init__(self, directory, requests_path=None):
        self.directory = Path(directory)
        cfg = json.loads((self.directory/'fixture-private.json').read_text())
        self.auth = 'Basic '+base64.b64encode(cfg['auth'].encode()).decode()
        self.mode = 'ok'
        self.version = cfg['server_version']
        self.requests = []
        self.request_total = 0
        self.requests_path = Path(requests_path) if requests_path else self.directory/'requests-sanitized.json'
        self.handlers = set()
        self.server = None
        self.padding = cfg.get('padding',1024*1024)

    def select(self, mode='ok', version=None):
        if mode not in self.MODES: raise ValueError('Unknown fixture mode')
        if version is not None:
            if type(version) is not int or not 1 <= version < 2**32: raise ValueError('Invalid map version')
            self.version = version
        self.mode = mode
        return {'mode':mode,'server_version':self.version,'requests':len(self.requests)}

    async def start(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.directory/'cert.pem',self.directory/'key-private.pem')
        self.server = await asyncio.start_server(self._handle,'127.0.0.1',0,ssl=context,limit=16384)
        return self.server.sockets[0].getsockname()[1]

    async def close(self):
        server,self.server=self.server,None
        if server:server.close()
        pending=tuple(self.handlers)
        for task in pending:task.cancel()
        if pending:await asyncio.gather(*pending,return_exceptions=True)
        # Python 3.12 waits for active connections too: release handlers before
        # awaiting listener shutdown, otherwise a slow transfer can deadlock stop.
        if server:await server.wait_closed()

    def summary(self):
        counts={}
        for row in self.requests:
            path=row['path'] if row['path'] in ('/manifest.json','/speedmap.bin','/speedmap.bin.gz') else 'other'
            key=(path,row['status']);counts[key]=counts.get(key,0)+1
        return {'running':self.server is not None,'mode':self.mode,'server_version':self.version,
                'requests_total':self.request_total,'requests_retained':len(self.requests),
                'responses':[{'path':path,'status':status,'count':count} for (path,status),count in sorted(counts.items())],
                'scope':'Owned loopback HTTPS fixture; response counts are not update/install proof'}

    async def _handle(self, reader, writer):
        task=asyncio.current_task();self.handlers.add(task)
        path, status = '?', 400
        try:
            raw = await asyncio.wait_for(reader.readuntil(b'\r\n\r\n'),15)
            lines = raw.decode('iso8859-1').split('\r\n')
            method,path,_ = lines[0].split()
            headers = dict(line.split(':',1) for line in lines[1:] if ':' in line)
            headers = {key.lower():value.strip() for key,value in headers.items()}
            mode, version = self.mode,self.version
            status = {'auth':401,'closed':403,'limit':429}.get(mode,200)
            if headers.get('authorization') != self.auth: status = 401
            body, kind = b'', 'application/octet-stream'
            if status == 200:
                payload = synthetic_map(version,limit=60 if version%2 == 0 else 50,padding=self.padding)
                compressed = gzip.compress(payload,mtime=0)
                digest = hashlib.sha256(payload).hexdigest()
                manifest = {'version':version,'size':len(payload),
                    'sha256':'0'*64 if mode == 'bad_hash' else digest,
                    'url':GUEST_BASE+'/speedmap.bin',
                    'gzip':{'size':len(compressed),'sha256':hashlib.sha256(compressed).hexdigest(),
                            'url':GUEST_BASE+'/speedmap.bin.gz'}}
                if path == '/manifest.json':
                    body = json.dumps(manifest,sort_keys=True,separators=(',',':')).encode(); kind = 'application/json'
                elif path == '/speedmap.bin': body = payload
                elif path == '/speedmap.bin.gz': body = compressed
                else: status = 404
            extra = ''
            start = 0
            if status == 200 and path != '/manifest.json' and 'range' in headers:
                value = headers['range']
                if not value.startswith('bytes=') or not value.endswith('-'): raise ValueError('Unsupported range')
                start = int(value[6:-1])
                if not 0 <= start < len(body): status,body = 416,b''
                else:
                    extra = f'Content-Range: bytes {start}-{len(body)-1}/{len(body)}\r\n'
                    body,status = body[start:],206
            writer.write((f'HTTP/1.1 {status} Fixture\r\nContent-Length: {len(body)}\r\n'
                          f'Content-Type: {kind}\r\n{extra}Connection: close\r\n\r\n').encode())
            if method != 'HEAD':
                if mode == 'truncate' and path != '/manifest.json': body = body[:len(body)//2]
                for i in range(0,len(body),4096):
                    writer.write(body[i:i+4096]); await writer.drain()
                    if mode == 'slow' and path != '/manifest.json': await asyncio.sleep(.05)
        except (OSError,ValueError,asyncio.IncompleteReadError,asyncio.LimitOverrunError,asyncio.TimeoutError):
            pass
        finally:
            self.request_total += 1
            self.requests.append({'path':path,'status':status})
            self.requests = self.requests[-512:]
            try:
                try:self.requests_path.write_text(json.dumps(self.requests,indent=2)+'\n')
                finally:
                    writer.close()
                    try: await asyncio.wait_for(writer.wait_closed(),1)
                    except (OSError,ssl.SSLError,asyncio.TimeoutError): writer.transport.abort()
            finally:self.handlers.discard(task)
