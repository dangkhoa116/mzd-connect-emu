"""Measure known lab tones in a stopped private PCM16 capture, not speech quality."""
from array import array
import argparse
import json
import math
from pathlib import Path
import sys
import wave


def amplitude(samples, rate, frequency):
    if not samples: return 0.0
    coefficient=2*math.cos(2*math.pi*frequency/rate)
    first=second=0.0
    for value in samples:
        current=value+coefficient*first-second
        second,first=first,current
    energy=max(0.0,first*first+second*second-coefficient*first*second)
    return 2*math.sqrt(energy)/len(samples)


def analyze(path, threshold=500, end_frame=None, window_ms=100, start_frame=0):
    if type(window_ms) is not int or not 1<=window_ms<=100:
        raise ValueError('Window must be 1..100 milliseconds')
    with wave.open(str(path),'rb') as wav:
        channels=wav.getnchannels();rate=wav.getframerate();frames=wav.getnframes()
        if wav.getsampwidth()!=2 or channels not in (1,2) or not 8000<=rate<=192000:
            raise ValueError('Supply finalized mono/stereo PCM16')
        total_frames=frames
        if type(start_frame) is not int or not 0<=start_frame<=frames:raise ValueError('Invalid start frame')
        if end_frame is not None:
            if type(end_frame) is not int or not start_frame<=end_frame<=frames:raise ValueError('Invalid end frame')
            frames=end_frame
        if frames-start_frame>rate*120:raise ValueError('Select at most 120 seconds with start/end frame')
        wav.setpos(start_frame)
        windows=[];width=rate*window_ms//1000
        for start in range(start_frame,frames-width+1,width):
            data=array('h');data.frombytes(wav.readframes(width))
            if sys.byteorder!='little':data.byteswap()
            channel_levels=[]
            for channel in range(channels):
                samples=data[channel::channels]
                channel_levels.append({name:round(amplitude(samples,rate,freq),2)
                    for name,freq in [('media',440),('alert',880),('call',1760),('beep',3000)]})
            levels=channel_levels[0]
            windows.append({'start_frame':start,'end_frame':start+width,'amplitude_pcm16':levels,
                            'channel_amplitude_pcm16':channel_levels,
                            'present':[name for name,value in levels.items() if value>=threshold]})
    return {'scope':'Known synthetic lab tones at virtual output; not physical DSP gain or speech validation',
            'rate':rate,'channels':channels,'frames':frames-start_frame,'total_frames':total_frames,
            'start_frame':start_frame,'end_frame':frames,'window_ms':window_ms,'threshold_pcm16':threshold,'windows':windows}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wav',type=Path)
    parser.add_argument('--threshold',type=int,default=500)
    parser.add_argument('--end-frame',type=int,help='Optional capture cursor before another sound trigger')
    parser.add_argument('--start-frame',type=int,default=0,help='Select a bounded slice of a longer stopped capture')
    parser.add_argument('--window-ms',type=int,default=100,help='1..100; use 10 for modeled 20 ms short beeps')
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() or not 1<=args.threshold<=32768:parser.error('Choose a fresh output and positive PCM threshold')
    result=analyze(args.wav,args.threshold,args.end_frame,args.window_ms,args.start_frame)
    args.out.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'report':str(args.out),'windows':len(result['windows'])}))
