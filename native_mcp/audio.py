"""Bounded-memory PCM16 WAV measurements, including QEMU's live data chunk.

Nonzero samples establish virtual output, not the correct sound or physical
speaker quality. Raw audio stays in the private native run.
"""
from array import array
import hashlib
from pathlib import Path
import math
import struct
import sys


def analyze_wav(path, start_frame=0):
    if type(start_frame) is not int or start_frame < 0:
        raise ValueError('start_frame must be a nonnegative integer')
    path = Path(path)
    with path.open('rb') as stream:
        total = path.stat().st_size
        if stream.read(4) != b'RIFF': raise ValueError('Expected RIFF WAV')
        stream.read(4)
        if stream.read(4) != b'WAVE': raise ValueError('Expected WAVE form')
        fmt = None
        for _ in range(64):
            header = stream.read(8)
            if len(header) != 8: raise ValueError('Missing WAV data chunk')
            kind,size = struct.unpack('<4sI',header)
            if kind == b'fmt ':
                if size < 16 or size > 4096: raise ValueError('Invalid PCM format chunk')
                fmt = struct.unpack('<HHIIHH',stream.read(16)); stream.seek(size-16+(size%2),1)
            elif kind == b'data':
                offset = stream.tell(); declared = size; break
            else:
                if size > total-stream.tell(): raise ValueError('Truncated WAV chunk')
                stream.seek(size+(size%2),1)
        else: raise ValueError('Too many WAV chunks')
        if not fmt: raise ValueError('Missing PCM format')
        encoding,channels,rate,byte_rate,align,bits = fmt
        if encoding != 1 or bits != 16 or channels not in (1,2) or not 8000 <= rate <= 192000 or align != 2*channels or byte_rate != rate*align:
            raise ValueError('Only valid mono/stereo PCM16 is supported')
        available = total-offset
        if declared > available and declared not in (0x7fffffff,0xffffffff):
            raise ValueError('Truncated WAV data chunk')
        # QEMU reserves a zero/placeholder chunk size until shutdown. The
        # caller sees that distinction; inspect only complete sample frames.
        finalized = 0 < declared <= available
        data_bytes = declared if finalized else available
        frames = data_bytes//align
        begin = min(start_frame,frames)
        end = min(frames,begin+rate*120)
        stream.seek(offset+begin*align)
        remaining = (end-begin)*align
        peak = nonzero = squares = samples = 0
        digest = hashlib.sha256()
        while remaining:
            blob = stream.read(min(1024*1024,remaining))
            if not blob: raise ValueError('WAV changed/truncated while reading')
            digest.update(blob); remaining -= len(blob)
            values = array('h'); values.frombytes(blob)
            if sys.byteorder != 'little': values.byteswap()
            samples += len(values)
            for value in values:
                nonzero += value != 0; peak = max(peak,abs(value)); squares += value*value
        return {'file':path.name,'frames':frames,'start_frame':begin,'end_frame':end,'measured_frames':end-begin,
                'measurement_capped':end<frames,'rate':rate,'channels':channels,'duration_seconds':(end-begin)/rate,
                'nonzero_samples':nonzero,'peak_pcm16':peak,'rms_pcm16':math.sqrt(squares/samples) if samples else 0,
                'pcm_sha256':digest.hexdigest(),'header_finalized':finalized,
                'physical_audio_verified':False}
