#!/usr/bin/env python3
"""Make the synthetic H.264 streams of tests/fixtures/h264 with ffmpeg and libx264.

The reference hashes in index.txt come from ffmpeg's own decoder, not from the
model. Encoder versions differ, so a new run may give other, equally valid files.
"""
import argparse
import hashlib
from pathlib import Path
import subprocess

# name: lavfi source, pictures, x264 options, what the model must do
MOVING, ZOOM, NOISE = 'testsrc2=s={}:r=30', 'mandelbrot=s={}:r=30', 'nullsrc=s={}:r=30,geq=random(1)*255:128:random(2)*255'
STREAMS = {
    'cavlc': (MOVING, '176x144', 12, '-profile:v baseline -x264-params slices=3:deblock=-2,1', 'decode'),
    'cabac': (ZOOM, '176x144', 12, '-profile:v high -bf 0 -refs 4 -preset slower', 'decode'),
    'cavlc8x8': (ZOOM, '158x126', 8, '-profile:v high -coder 0 -bf 0 -preset slower', 'decode'),
    'weighted': ('testsrc2=s={}:r=30,fade=in:0:10,hue=H=t', '176x144', 12, '-profile:v main -bf 0 -refs 3 -x264-params weightp=2', 'decode'),
    'constrained': (NOISE, '96x80', 6, '-profile:v main -bf 0 -crf 36 -x264-params constrained-intra=1', 'decode'),
    'matrix': (ZOOM, '176x144', 6, '-profile:v high -bf 0 -x264-params cqm=jvt:chroma-qp-offset=-5', 'decode'),
    'pcm': (NOISE, '48x32', 3, '-profile:v main -bf 0 -qp 1', 'decode'),
    'bframes': (MOVING, '96x80', 6, '-profile:v main -bf 2 -x264-params b-adapt=0', 'refuse'),
    'interlaced': (MOVING, '96x80', 3, '-profile:v main -bf 0 -x264-params tff=1', 'refuse'),
    'motion': (MOVING, '400x240', 30, '-profile:v high -bf 0 -crf 27', 'decode'),
}


def bars(pictures):
    """The bars of videotestsrc at 800x480 with a square moving under them, as I420."""
    levels = [(235, 128, 128), (210, 16, 146), (170, 166, 16), (145, 54, 34), (106, 202, 222), (81, 90, 240), (41, 240, 110)]
    planes = []
    for index, (width, height) in enumerate(((800, 480), (400, 240), (400, 240))):
        row = bytes(levels[x * 7 // width][index] for x in range(width))
        planes.append(row * (height * 2 // 3) + bytes([128 if index else 40]) * (width * (height - height * 2 // 3)))
    for number in range(pictures):
        luma, left = bytearray(planes[0]), number * 3 % 740
        for y in range(380, 440):
            luma[y * 800 + left:y * 800 + left + 60] = bytes([200]) * 60
        yield bytes(luma) + planes[1] + planes[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    tail = ['-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-threads', '1']
    # Without the encoder's own message.
    end = ['-bsf:v', 'filter_units=remove_types=6', '-f', 'h264']
    quiet = [args.ffmpeg, '-hide_banner', '-loglevel', 'error', '-y']
    lines = ['# file  pictures  action  md5 of the I420 pictures decoded by ffmpeg; made by scripts/make-h264-fixtures.py']
    for name, (source, size, pictures, options, action) in list(STREAMS.items()) + [('film', (None, '800x480', 400, '-profile:v main -bf 0 -g 60 -crf 20', 'decode'))]:
        path = args.out / (name + '.h264')
        if source:
            subprocess.run(quiet + ['-f', 'lavfi', '-i', source.format(size), '-frames:v', str(pictures)] + tail +
                           options.split() + end + [str(path)], check=True)
        else:
            subprocess.run(quiet + ['-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-s', size, '-r', '30', '-i', '-'] + tail +
                           options.split() + end + [str(path)], check=True, input=b''.join(bars(pictures)))
        raw = subprocess.run(quiet + ['-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'yuv420p', '-'], check=True, capture_output=True).stdout
        width, height = map(int, size.split('x'))
        if len(raw) != width * height * 3 // 2 * pictures:
            raise SystemExit(f'{name}: unexpected decoded size')
        lines.append(f'{name} {pictures} {action} {hashlib.md5(raw).hexdigest()}')
    (args.out / 'index.txt').write_text('\n'.join(lines) + '\n', newline='\n')


if __name__ == '__main__':
    main()
