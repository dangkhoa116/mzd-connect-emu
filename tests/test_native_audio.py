"""Captured PCM interpretation, including silence and unfinished QEMU headers."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from native_mcp.audio import analyze_wav


class AudioTests(unittest.TestCase):
    def test_silence_nonzero_cursor_and_live_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'capture.wav'
            values=[0]*40+[1000,-1000,2000,-2000]
            with wave.open(str(p),'wb') as wav:
                wav.setparams((2,2,8000,0,'NONE','not compressed'))
                wav.writeframes(struct.pack('<'+'h'*len(values),*values))
            result=analyze_wav(p)
            self.assertEqual(result['nonzero_samples'],4)
            self.assertEqual(result['peak_pcm16'],2000)
            self.assertTrue(result['header_finalized'])
            result=analyze_wav(p,20)
            self.assertEqual(result['measured_frames'],2)
            self.assertAlmostEqual(result['rms_pcm16'],1581.1388300841897)
            blob=bytearray(p.read_bytes());struct.pack_into('<I',blob,40,0);p.write_bytes(blob)
            result=analyze_wav(p)
            self.assertFalse(result['header_finalized'])
            self.assertEqual(result['nonzero_samples'],4)
            for invalid in (-1, True, 1.5):
                with self.assertRaises(ValueError):analyze_wav(p,invalid)
            broken=bytearray(p.read_bytes());struct.pack_into('<I',broken,40,4096);p.write_bytes(broken)
            with self.assertRaises(ValueError):analyze_wav(p)
            with wave.open(str(p),'wb') as wav:
                wav.setparams((1,2,8000,0,'NONE','not compressed'));wav.writeframes(bytes(320))
            self.assertEqual(analyze_wav(p)['nonzero_samples'],0)
            self.assertEqual(analyze_wav(p)['rms_pcm16'],0)

    def test_rejects_non_audio_and_unsupported_encoding(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'capture.wav';p.write_bytes(b'not a wave')
            with self.assertRaises(ValueError):analyze_wav(p)
            with wave.open(str(p),'wb') as wav:
                wav.setparams((1,1,8000,0,'NONE','not compressed'));wav.writeframes(bytes(40))
            with self.assertRaises(ValueError):analyze_wav(p)


if __name__=='__main__':unittest.main()
