import importlib.util
import math
from pathlib import Path
import unittest
import tempfile
from array import array
import sys
import wave

spec=importlib.util.spec_from_file_location('tones',Path(__file__).resolve().parents[1]/'scripts/check-audio-tones.py')
tones=importlib.util.module_from_spec(spec);spec.loader.exec_module(tones)


class ToneTests(unittest.TestCase):
    def test_measures_independent_tones_without_call_crosstalk(self):
        samples=[round(1200*math.sin(2*math.pi*440*n/44100)+800*math.sin(2*math.pi*880*n/44100)) for n in range(4410)]
        self.assertAlmostEqual(tones.amplitude(samples,44100,440),1200,delta=1)
        self.assertAlmostEqual(tones.amplitude(samples,44100,880),800,delta=1)
        self.assertLess(tones.amplitude(samples,44100,1760),1)
        self.assertEqual(tones.amplitude([0]*4410,44100,440),0)

    def test_driver_side_mute_does_not_hide_the_other_channel(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'stereo.wav'
            samples=array('h')
            for n in range(4410):
                samples.extend((0,round(1200*math.sin(2*math.pi*440*n/44100))))
            if sys.byteorder!='little':samples.byteswap()
            with wave.open(str(path),'wb') as wav:
                wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(44100)
                wav.writeframes(samples.tobytes())
            result=tones.analyze(path)
        levels=result['windows'][0]['channel_amplitude_pcm16']
        self.assertEqual(levels[0]['media'],0)
        self.assertAlmostEqual(levels[1]['media'],1200,delta=1)

    def test_short_beep_is_visible_in_short_windows_over_background_music(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'short.wav';samples=array('h')
            for n in range(4410):
                value=round(1200*math.sin(2*math.pi*440*n/44100))
                if 600<=n<1482:value+=round(4000*math.sin(2*math.pi*3000*n/44100))
                samples.extend((value,value))
            if sys.byteorder!='little':samples.byteswap()
            with wave.open(str(path),'wb') as wav:
                wav.setnchannels(2);wav.setsampwidth(2);wav.setframerate(44100);wav.writeframes(samples.tobytes())
            coarse=tones.analyze(path,threshold=1500)
            fine=tones.analyze(path,threshold=1500,window_ms=10)
            sliced=tones.analyze(path,threshold=1500,window_ms=10,start_frame=441,end_frame=2205)
        self.assertNotIn('beep',coarse['windows'][0]['present'])
        self.assertTrue(any('beep' in w['present'] for w in fine['windows']))
        self.assertEqual(sliced['windows'][0]['start_frame'],441)
        for channel in (0,1):
            self.assertGreater(max(w['channel_amplitude_pcm16'][channel]['beep'] for w in fine['windows']),3500)
            self.assertGreater(max(w['channel_amplitude_pcm16'][channel]['beep'] for w in sliced['windows']),3500)


if __name__=='__main__':unittest.main()
