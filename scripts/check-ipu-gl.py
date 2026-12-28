#!/usr/bin/env python3
"""Require hardware scanout and compare all RGB565 values and a full XRGB frame."""
import ctypes as ct
from pathlib import Path
import sys

gl = ct.CDLL(str(Path(sys.argv[1]).resolve())).cmu_gl_convert
gl.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_size_t, ct.c_uint]
gl.restype = ct.c_bool
for count, width in ((65536, 2), (800 * 480, 4), (800 * 480, 2)):
    source = ((ct.c_uint16 if width == 2 else ct.c_uint32) * count)()
    result = (ct.c_uint32 * count)()
    for i in range(count):
        source[i] = i if width == 2 else i * 2654435761
    if not gl(source, result, count, width):
        sys.exit('Hardware conversion unavailable')
    for i, value in enumerate(source):
        if width == 2:
            r, g, b = value >> 11, value >> 5 & 63, value & 31
            value = (r << 3 | r >> 2) << 16 | (g << 2 | g >> 4) << 8 | b << 3 | b >> 2
        if result[i] != (value | 0xff000000):
            sys.exit(f'Wrong pixel at {i} for {width} bytes/pixel')
    print(f'{count} pixels at {width * 8} bits matched')
