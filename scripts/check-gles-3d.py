#!/usr/bin/env python3
"""Run the original EGL/GLES2 libraries on the GC2000 subset and check pixels.

Expected colours are computed here from the scene geometry, not taken from the
model. Pixels whose centre lies within --edge pixels of a primitive edge or a
colour step are skipped and counted, because the silicon's rules are unknown.
Use the image from prepare-gles-probe.py. Linux host only; no network.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import time

BACK = (51, 102, 153, 255)
TRIANGLE = [(-.75, -.75, 0, 1), (.75, -.75, 0, 1), (-.75, .75, 0, 1)]
COLORS = [(1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1)]
QUAD = [(-1, -1, 0, 1), (1, -1, 0, 1), (-1, 1, 0, 1), (1, 1, 0, 1)]
UNIT = [(0, 0, 0, 1), (1, 0, 0, 1), (0, 1, 0, 1), (1, 1, 0, 1)]
LEFT = [(-.9, -.5, 0, 1), (-.1, -.5, 0, 1), (-.9, .5, 0, 1)]
RIGHT = [(.1, -.5, 0, 1), (.1, .5, 0, 1), (.9, -.5, 0, 1)]
FLOOR = [(-1, -1, -.6, -.5), (1, -1, -.6, -.5), (-4, 0, 3.6, 4), (4, 0, 3.6, 4)]
SKIP = 'skip'
STEPS = [(.25, 0, 0), (.125, .25, 0), (.25, .25, .5), (.125, .25, .25)]
BLOCKS = ['3ca50f2412345678', 'f05a816d9abcdef0', '8245c3920ff0aa55', '7f219cff317205e9']
MODIFIERS = [(2, 8), (5, 17), (9, 29), (13, 42), (18, 60), (24, 80), (33, 106), (47, 183)]


class Mix:
    """Any colour on the line between two others (an edge pixel with several samples)."""
    def __init__(self, a, b):
        self.a, self.b = a, b

    def error(self, got):
        span = [q - p for p, q in zip(self.a, self.b)]
        at = sum(s * (g - p) for s, g, p in zip(span, got, self.a)) / sum(s * s for s in span)
        at = min(1, max(0, at))
        return max(abs(g - p - at * s) for g, p, s in zip(got, self.a, span))


def solve(corners, x, y):
    """Homogeneous weights k with sum(k*(X, Y, W)) = (x, y, 1)."""
    (a, b, c), (d, e, f), (g, h, i) = ([p[n] for p in corners] for n in (0, 1, 3))
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    return [((e * i - f * h) * x + (c * h - b * i) * y + (b * f - c * e)) / det,
            ((f * g - d * i) * x + (a * i - c * g) * y + (c * d - a * f)) / det,
            ((d * h - e * g) * x + (b * g - a * h) * y + (a * e - b * d)) / det]


class Scene:
    def __init__(self, width, height, edge):
        self.width, self.height, self.edge = width, height, edge

    def cover(self, corners, px, py):
        """Weights when covered, None when not, SKIP near an edge."""
        x, y = 2 * (px + .5) / self.width - 1, 2 * (py + .5) / self.height - 1
        dx, dy = 2 / self.width, 2 / self.height
        k = solve(corners, x, y)
        right, up = solve(corners, x + dx, y), solve(corners, x, y + dy)
        distance = [v / math.hypot(r - v, u - v) for v, r, u in zip(k, right, up)]
        z = sum(v * p[2] for v, p in zip(k, corners))
        slope = math.hypot(*(sum((q - v) * p[2] for v, q, p in zip(k, other, corners)) for other in (right, up)))
        if slope:
            distance += [(z + 1) / slope, (1 - z) / slope]
        if min(distance) < -self.edge:
            return None
        return k if min(distance) > self.edge else SKIP

    def strip(self, corners, values, px, py):
        """Interpolated value over a two-triangle strip (inner edge matters not)."""
        x, y = 2 * (px + .5) / self.width - 1, 2 * (py + .5) / self.height - 1
        parts = [(corners[:3], values[:3]), (corners[1:], values[1:])]
        hits = [self.cover(c, px, py) for c, _ in parts]
        for (c, v), hit in zip(parts, hits):
            if hit is not None and hit is not SKIP:
                return [sum(k * q[n] for k, q in zip(hit, v)) / sum(hit) for n in range(4)]
        if SKIP in hits and hits.count(SKIP) == 2 and all(min(solve(c, x, y)) > -1e-6 for c, _ in parts[:1]):
            c, v = parts[0]                     # On the shared diagonal.
            k = solve(c, x, y)
            return [sum(a * q[n] for a, q in zip(k, v)) / sum(k) for n in range(4)]
        return SKIP if SKIP in hits else None


def byte(color):
    return tuple(255 * min(1, max(0, v)) for v in color)


def texel(x, y):
    x, y = min(15, max(0, x)), min(15, max(0, y))
    return x * 17, y * 17, (x ^ y) * 17, 255


def etc1(x, y):
    """OES_compressed_ETC1_RGB8_texture, written from its text."""
    bits = int(BLOCKS[y // 4 * 2 + x // 4], 16)
    x, y = x % 4, y % 4
    flip, second = bits >> 32 & 1, (y if bits >> 32 & 1 else x) > 1
    if bits >> 33 & 1:
        base = []
        for shift in (56, 48, 40):
            value, delta = bits >> (shift + 3) & 31, bits >> shift & 7
            value = value + ((delta ^ 4) - 4) * second & 31
            base.append(value << 3 | value >> 2)
    else:
        base = [(bits >> (shift + (0 if second else 4)) & 15) * 17 for shift in (56, 48, 40)]
    small, large = MODIFIERS[bits >> (34 if second else 37) & 7]
    n = x * 4 + y
    delta = (large if bits >> n & 1 else small) * (-1 if bits >> (16 + n) & 1 else 1)
    return tuple(min(255, max(0, v + delta)) for v in base) + (255,)


def blended(n):
    s, d, k = (.8, .3, .5, .6), (.2, .4, .6, .4), (.1, .7, .9, .25)
    add, one, no = (lambda a, b: a + b), (1,) * 4, (0,) * 4
    rest = lambda v: tuple(1 - x for x in v)
    alpha = lambda v: (v[3],) * 4
    table = [(add, one, one, add, one, no), (lambda a, b: a - b, one, one, add, no, one),
             (lambda a, b: b - a, one, one, add, one, no), (add, d, no, lambda a, b: b - a, one, one),
             (add, rest(d), rest(s), add, one, no), (add, k, rest(k), add, alpha(k), rest(alpha(k))),
             (add, (min(s[3], 1 - d[3]),) * 4, one, add, one, no),
             (add, rest(alpha(d)), alpha(d), add, rest(alpha(s)), alpha(s))]
    eq, a, b, eq_a, a_a, b_a = table[n]
    return byte([eq(s[i] * a[i], d[i] * b[i]) for i in range(3)] + [eq_a(s[3] * a_a[3], d[3] * b_a[3])])


def extra(stage, s, px, py):
    """Stages of the second group."""
    u, v = (px + .5) / s.width, (py + .5) / s.height
    if stage == 'points':
        for x, y, size, blue in ((16, 12, 8, 0), (44, 30, 12, 1)):
            a, b = (px + .5 - x) / size + .5, (py + .5 - y) / size + .5
            if 0 < a < 1 and 0 < b < 1:
                return byte((a, 1 - b, blue, 1))
        return BACK
    if stage == 'lines':
        # The last pixel of a line, and the corners of the loop, are left out.
        x, y = px + .5, py + .5
        ends = [(50.5, 10.5), (3.5, 40.5), (30.5, 36.5), (40.5, 18.5), (55.5, 18.5), (55.5, 33.5), (40.5, 33.5)]
        if min(abs(x - a) + abs(y - b) for a, b in ends) < 1.5 or y in (41.5, 46.5):
            return SKIP
        if 42 < y < 46 and 7 < x < 61:
            return SKIP if x < 9 or x > 59 else (255, 255, 0, 255)
        if y == 10.5 and 5 < x < 50 or x == 3.5 and 5 < y < 40 or y - x == 6 and 10 < x < 30:
            return 255, 0, 0, 255
        if (y in (18.5, 33.5) and 40 < x < 56) or (x in (40.5, 55.5) and 18 < y < 34):
            return 0, 255, 0, 255
        return BACK
    if stage == 'cube':
        if px >= 60:
            return BACK
        face = px // 20 + py // 24 * 3
        a, b = ((px % 20 + .5) / 10 - 1) * .9, ((py % 24 + .5) / 12 - 1) * .9
        way = [0, 0, 0]
        way[face // 2], way[(face // 2 + 1) % 3], way[(face // 2 + 2) % 3] = -1 if face & 1 else 1, a, b
        x, y, z = way
        a, b = ((-z, -y), (z, -y), (x, z), (x, -z), (x, -y), (-x, -y))[face]
        a, b = (a + 1) * 4, (b + 1) * 4
        if min(abs(a - round(a)), abs(b - round(b))) < 1e-3:
            return SKIP
        return int(a) * 36, int(b) * 36, face * 50, 255
    if stage in ('fbo', 'dither', 'nodither'):
        inner = Scene(32, 32, s.edge)
        hit = inner.cover(TRIANGLE, int(u * 32), int(v * 32))
        if hit is SKIP:
            return SKIP
        color = BACK if hit is None else byte(sum(k * q[n] for k, q in zip(hit, COLORS)) for n in range(4))
        if stage == 'nodither':                 # The driver itself cuts the clear colour to 5 and 6 bits.
            keep = math.floor if hit is None else round
            color = tuple(keep(q * top / 255) * 255 / top for q, top in zip(color, (31, 63, 31))) + (255,)
        return color
    if stage == 'formats':
        kind, x, y = px // 8, px % 8 // 2, py // 12
        n = y * 4 + x
        return ((0, 0, 0, n * 17), (n * 17,) * 3 + (255,), (n * 17,) * 3 + (255 - n * 17,),
                (x * 85, y * 85, n * 17, 255 - n * 17),
                (x * 2550 / 31, y * 2550 / 31, n * 510 / 31, n % 2 * 255), (n * 17, 255 - n * 17, x * 85, 255),
                BACK, BACK)[kind]
    if stage == 'wrap':
        x, y = math.floor((u * 3 - 1) * 16) % 16, math.floor((v * 3 - 1) * 16) % 32
        return texel(x, y if y < 16 else 31 - y)
    if stage == 'trilinear':
        return 120, 120, 30, 255
    if stage == 'genmip':
        if px >= 8 or py >= 8:
            return BACK
        return tuple(sum(texel(px * 2 + i, py * 2 + j)[n] for i in (0, 1) for j in (0, 1)) / 4 for n in range(4))
    if stage == 'etc1':
        return etc1(px // 8, py // 6)
    if stage == 'npot':
        x, y = px // 4, py // 8
        return (x * 28, y * 51, (y * 10 + x) * 4, 255) if px < 40 else BACK
    if stage == 'subimage':
        x, y = px // 4, py // 3
        return (255,) * 4 if 3 <= x < 7 and 5 <= y < 9 else BACK if 9 <= x < 13 and 10 <= y < 14 else texel(x, y)
    if stage == 'indices':
        return byte((1 - u, v, 1, 1))
    if stage == 'blendmodes':
        return blended(px // 8)
    if stage == 'mask':
        hit = s.cover(TRIANGLE, px, py)
        return hit if hit is SKIP else BACK if hit is None else (255, BACK[1], 255, 255)
    if stage == 'offset':
        # libGAL sends offset 0 unless the chip is GC2000 r5020 or r5026: equal depth fails LESS.
        return 0, 255, 0, 255
    if stage == 'loops':
        parts = STEPS[:min(int(u * 4), 2 if v > .5 else 3) + 1]
        r, g, b = (sum(p[n] for p in parts) for n in range(3))
        return byte((b, r, g, 1))
    if stage == 'derivative':
        return byte((.5, .25, .75, 1))
    if stage == 'attributes':
        hit = s.cover([(x, y, 0, 1) for x, y in ((-.75, -.75), (.75, -.75), (-.75, .75))], px, py)
        if hit is SKIP or hit is None:
            return hit or BACK
        a, b, c = hit
        return byte((c, a, b, a + .75 * b + .5 * c))
    if stage == 'anisotropic':
        return 255, 0, 0, 255
    if stage == 'border':
        x, y = math.floor((u * 2 - .5) * 16), math.floor((v * 2 - .5) * 16)
        return texel(x, y) if 0 <= x < 16 and 0 <= y < 16 else (0, 0, 0, 0)
    if stage == 'depthtexture':
        return byte((u, 0, 0, 1))
    if stage == 'vertextypes':
        return byte((u, v, 1, 1 - v / 2))
    if stage == 'moreformats':
        n = py // 12 * 4 + px % 16 // 4
        return ((255 - n * 17, 40, n * 17, n % 4 * 85),
                (n * 17340 / 1023, 255 - n * 17340 / 1023, n % 4 * 85, n // 4 * 85),
                (n * 11, n * 5, 255 - n, 255), BACK)[px // 16]
    if stage in ('yv12', 'nv12', 'yuy2', 'uyvy'):       # BT.601, video range
        y, cb, cr = 298.082 * px * 3 / 256, 64 + px // 16 * 32 - 128, 64 + py // 16 * 48 - 128
        return tuple(min(255, max(0, c)) for c in
                     (y + 1.59603 * cr, y - .391762 * cb - .812968 * cr, y + 2.01723 * cb)) + (255,)
    if stage == 'cubemip':
        return (0, 255, 0, 255) if px < 4 and py < 4 else BACK
    if stage == 'fragcoord':
        left, right = s.cover(LEFT, px, py), s.cover(RIGHT, px, py)
        if SKIP in (left, right):
            return SKIP
        return byte(((px + .5) / 64, (py + .5) / 64, 1 if left else .25, .75)) if left or right else BACK
    if stage == 'functions':
        t = min(1, max(0, (u - .2) / .5))
        value = (u ** 2.5, math.exp(-3 * u), math.atan2(u * 2 - 1, .5) / 3.2 + .5, u * 5 % 1.5 / 1.5, t * t * (3 - 2 * t),
                 u / math.sqrt(u * u + .13), math.acos(u * .7) / 1.6, math.log2(1 + u))[int(v * 8)]
        return byte((value, u, 1 / math.sqrt(1 + u), 1))
    if stage == 'vertextexture':
        # Corners black, black, red, green; the two triangles meet on the 1-2 diagonal.
        a, b = (0, 0) if u + v <= 1 else (u + v - 1, 1 - u)
        return byte((v, 0, 0, 1)) if u + v <= 1 else byte((b, a, 0, 1))
    if stage == 'samplers':
        n = int(v * 4) * 4 + int(u * 4)
        return tuple((510 + n * 32) / 4 if k == 0 else (255 + n * 48) / 4 for k in range(3)) + (255,)
    if stage == 'lineindex':
        x, y = px + .5, py + .5
        if min(abs(x - a) + abs(y - b) for a, b in ((50.5, 10.5), (50.5, 40.5))) < 1.5:
            return SKIP
        return (255,) * 4 if y == 10.5 and 10 < x < 51 or x == 50.5 and 10 < y < 41 else BACK
    if stage == 'vgpath':
        x, y, near = px + .5, py + .5, .5
        for left, low, right, high in ((4, 4, 28, 28), (10, 10, 22, 22), (8, 37, 56, 43)):
            if left - near < x < right + near and low - near < y < high + near and (
                    min(abs(x - left), abs(x - right)) < near or min(abs(y - low), abs(y - high)) < near):
                return SKIP
        far = math.hypot(x - 48, y - 16)
        if abs(far - 10) < near:
            return SKIP
        if 8 < x < 56 and 37 < y < 43:
            return 255, 255, 0, 255
        if far < 10:
            return 0, 255, 0, 255
        return (255, 0, 0, 255) if 4 < x < 28 and 4 < y < 28 and not (10 < x < 22 and 10 < y < 22) else BACK
    if stage == 'vggradient':
        return byte((max(0, 1 - 2 * u), 1 - abs(2 * u - 1), max(0, 2 * u - 1), 1))
    if stage == 'vgimage':                              # Source over
        if not (8 <= px < 56 and 8 <= py < 40):
            return BACK
        color = texel((px - 8) // 3, py // 3)
        return tuple(c * 128 / 255 + b * 127 / 255 for c, b in zip(color[:3], BACK)) + (255,)
    if stage == 'gl1color':
        # (x, y) turns to (-y, x); in window units the axes differ, so the corners are turned here.
        hit = s.cover([(-y, x, z, w) for x, y, z, w in TRIANGLE], px, py)
        if hit is SKIP or hit is None:
            return hit or BACK
        a, b, c = hit
        return SKIP if abs(a + b - .5) < .01 else byte((a, b, c, a + b)) if a + b > .5 else BACK
    if stage == 'gl1texture':
        r, g, b, _ = texel(int(u * 16), int(v * 16))    # Fog: (3 - 0) / (3 + 1) of the picture
        return r * .75, g * .375 + 63.75, b * .1875, 255
    if stage in ('msaa', 'multitarget'):
        hit = Scene(s.width, s.height, .75).cover(TRIANGLE, px, py)
        full = byte((1, .5, .25, 1))
        return Mix(BACK, full) if hit is SKIP else BACK if hit is None else full
    raise ValueError(stage)


def turned(rotation, x, y, width, height):
    """Memory position of (x, y) in a rotated surface; the inverse of the original gcsRECT_Rotate."""
    return [(x, y), (y, height - 1 - x), (width - 1 - x, height - 1 - y), (width - 1 - y, x)][rotation]


def raster2d(stage, px, py):
    """Stages of the 2D core; the first line is the top."""
    def inside(left, top, right, bottom):
        return left <= px < right and top <= py < bottom
    if stage == '2dcopy':
        return texel(px - 5, py - 7) if inside(5, 7, 21, 23) else BACK
    if stage == '2dmirror':
        if not inside(0, 8, 64, 24):
            return BACK
        kind, x, y = px // 16, px % 16, py - 8
        return texel(15 - x if kind & 1 else x, 15 - y if kind & 2 else y)
    if stage == '2drotate':
        if py < 24:
            kind, x, y = px // 16, px % 16, py - 4
            return texel(*turned(kind, x + 2, y + 3, 16, 16)) if x < 12 and 0 <= y < 8 else BACK
        for kind, left, top in ((1, 4, 34), (2, 4, 6), (3, 30, 50)):
            for y in range(8):
                for x in range(12):
                    if turned(kind, left + x, top + y, 64, 48) == (px, py):
                        return texel(x + 2, y + 3)
        return BACK
    if stage == '2drop':
        if py % 20 >= 16 or py >= 40:
            return BACK
        rop = (0x66, 0x55, 0x88, 0xee, 0x33, 0x5a, 0xb8, 0xf0)[py // 20 * 4 + px // 16]
        out = []
        for s, d, p in zip(texel(px % 16, py % 20), BACK, (0x0f, 0xf0, 0x5a, 0xff)):
            out.append(sum((rop >> ((p >> i & 1) * 4 + (s >> i & 1) * 2 + (d >> i & 1)) & 1) << i for i in range(8)))
        return tuple(out)
    if stage == '2dkey':
        color = BACK
        if inside(0, 0, 16, 16) and (px, py) != (3, 3):
            color = texel(px, py)
        if inside(20, 0, 36, 16) and px - 20 > 8:
            color = texel(px - 20, py)
        if inside(40, 0, 56, 16):
            color = texel(px - 40, py) if px - 40 > 8 else tuple(255 - c for c in BACK)
        return color
    if stage == '2dstretch':
        step = (15 << 16) // 47                     # the original library's factor: (16 - 1) / (48 - 1)
        return texel((px - 8) * step >> 16, py * step >> 16) if inside(8, 0, 56, 48) else BACK
    if stage == '2dscale':                          # A ramp stays a ramp; the edges depend on the filter.
        if not inside(2, 0, 62, 48):
            return SKIP
        y, cb, cr = 298.082 * px * 31 / 63 * 6 / 256, 90 - 128, 160 - 128
        return tuple(min(255, max(0, c)) for c in
                     (y + 1.59603 * cr, y - .391762 * cb - .812968 * cr, y + 2.01723 * cb)) + (255,)
    return expected('yv12', Scene(64, 48, 0), px, py)          # The YUV pictures


def expected(stage, scene, px, py):
    if stage.startswith('2d'):
        return raster2d(stage, px, py)
    s, near = scene, 1e-3
    if stage == 'clear':
        return BACK
    if stage == 'scissor':
        return (255, 0, 0, 255) if 5 <= px < 35 and 7 <= py < 27 else BACK
    if stage in ('triangle', 'varying', 'blend', 'depth'):
        hit = s.cover(TRIANGLE, px, py)
        if hit is SKIP:
            return SKIP
        if hit is None:
            return (0, 255, 0, 255) if stage == 'depth' else BACK
        if stage == 'triangle':
            return byte((1, .5, .25, 1))
        if stage == 'depth':
            return 255, 0, 0, 255
        if stage == 'blend':                    # The same factors also apply to alpha.
            return tuple(.5 * a + .5 * b for a, b in zip((255, 0, 0, 127.5), BACK))
        return byte(sum(k * c[n] for k, c in zip(hit, COLORS)) for n in range(4))
    if stage in ('cull', 'frontface', 'stencil'):
        left, right = s.cover(LEFT, px, py), s.cover(RIGHT, px, py)
        if SKIP in (left, right):
            return SKIP
        if stage == 'cull':
            return (255, 255, 0, 255) if left else BACK
        if stage == 'frontface':
            return (255, 255, 0, 255) if right else BACK
        return (255, 0, 0, 255) if left else (0, 255, 0, 255) if right else (255,) * 4
    if stage == 'perspective':
        value = s.strip(FLOOR, UNIT, px, py)
        return value if value is SKIP else BACK if value is None else byte(value)
    u, v = (px + .5) / s.width, (py + .5) / s.height
    if stage in ('indexed', 'large'):
        return byte((u, v, 0, 1))
    if stage == 'mipmap':
        return (0, 0, 255, 255) if px < 16 and py < 16 else BACK
    if stage == 'texture':
        return texel(int(u * 16), int(v * 16))
    if stage == 'rgb565':
        x, y = int(u * 16), int(v * 16)
        return x * 2 * 255 / 31, y * 4 * 255 / 63, (31 - x) * 255 / 31, 255
    if stage == 'linear':
        x, y = u * 16 - .5, v * 16 - .5
        i, j = math.floor(x), math.floor(y)
        x, y = x - i, y - j
        return tuple((1 - y) * ((1 - x) * a + x * b) + y * ((1 - x) * c + x * d) for a, b, c, d in
                     zip(texel(i, j), texel(i + 1, j), texel(i, j + 1), texel(i + 1, j + 1)))
    if stage == 'math':
        if abs(u + v - 1.5) < near:
            return SKIP
        if u + v > 1.5:
            return BACK
        return byte((math.sin(u * 6) * .5 + .5, math.sqrt(v), max(u, v) * (u * 4 % 1), 1))
    return extra(stage, s, px, py)


# Tolerance per channel. Bilinear weights and texture coordinates may be
# quantised on silicon; 2 of 255 only allows for rounding of this model.
STAGES = {'clear': 0, 'scissor': 0, 'triangle': 1, 'varying': 2, 'indexed': 2, 'blend': 1, 'depth': 0,
          'texture': 0, 'linear': 2, 'math': 2, 'perspective': 2, 'cull': 0, 'frontface': 0, 'stencil': 0, 'mipmap': 0,
          'rgb565': 1, 'large': 2,
          'points': 1, 'lines': 0, 'cube': 0, 'fbo': 2, 'dither': 9, 'nodither': 5, 'formats': 1, 'wrap': 0, 'trilinear': 4,
          'genmip': 1, 'etc1': 0, 'npot': 0, 'subimage': 0, 'indices': 2, 'blendmodes': 1, 'mask': 0, 'offset': 0,
          'loops': 1, 'derivative': 1, 'attributes': 2, 'msaa': 1,
          'anisotropic': 0, 'border': 0, 'depthtexture': 1, 'fragdepth': 0, 'vertextypes': 2, 'moreformats': 1, 'multitarget': 1,
          'yv12': 3, 'nv12': 3, 'yuy2': 3, 'uyvy': 3, 'cubemip': 0, 'fragcoord': 1, 'functions': 2, 'vertextexture': 2,
          'samplers': 1, 'lineindex': 0, 'vgpath': 0, 'vggradient': 3, 'vgimage': 2, 'gl1color': 2, 'gl1texture': 2,
          '2dcopy': 0, '2dmirror': 0, '2drotate': 0, '2drop': 0, '2dkey': 0, '2dstretch': 0, '2doverlap': 0, '2dtargetkey': 0, '2di420': 3, '2dnv21': 3, '2dscale': 6,
          '2dyv12': 3, '2dyuy2': 3, '2duyvy': 3, '2dnv12': 3}
# Not known well enough to draw: the front end must stop with this reason.
REFUSED = {'fragdepth': '3D stopped: shader depth output', '2doverlap': '2D raster stopped: 2D overlapping copy',
           '2dtargetkey': '2D raster stopped: 2D transparency'}
# Stages that must look alike.
SAME = [{'varying', 'fbo', 'dither', 'nodither'}, {'triangle', 'msaa', 'multitarget'}, {'yv12', 'nv12', 'yuy2', 'uyvy', '2dyv12', '2dnv12', '2dyuy2', '2duyvy', '2di420', '2dnv21'}]


def parse(text):
    begin = re.search(r'GLES BEGIN stage=(\w+) size=(\d+)x(\d+) step=(\d+)', text)
    if not begin:
        raise ValueError('No GLES BEGIN line')
    width, height, step = map(int, begin.groups()[1:])
    rows = {int(y): bytes.fromhex(data) for y, data in re.findall(r'^ROW (\d+) ([0-9a-f]+)\r?$', text, re.M)}
    columns = len(range(0, width, step))
    if sorted(rows) != list(range(0, height, step)) or any(len(r) != columns * 4 for r in rows.values()):
        raise ValueError('Incomplete pixel rows')
    return width, height, step, rows


def compare(stage, image, edge=.05, brief=False):
    """With brief, the first wrong pixel ends the comparison."""
    width, height, step, rows = image
    scene, result = Scene(width, height, edge), {'checked': 0, 'skipped': 0, 'wrong': 0, 'largest': 0, 'first': None}
    for y, row in rows.items():
        for n, x in enumerate(range(0, width, step)):
            want = expected(stage, scene, x, y)
            if want is SKIP:
                result['skipped'] += 1
                continue
            got = tuple(row[n * 4:n * 4 + 4])
            if isinstance(want, Mix):
                result['mixed'] = result.get('mixed', 0) + (want.error(got) <= 1.5 and got not in (want.a, want.b)
                                                            and max(abs(p - q) for p, q in zip(got, want.a)) > 9)
                error = want.error(got)
            else:
                error = max(abs(a - b) for a, b in zip(got, want))
            result['checked'] += 1
            result['largest'] = round(max(result['largest'], error), 3)
            if error > STAGES[stage] + .5:
                result['wrong'] += 1
                if brief:
                    return {'pass': False}
                result['first'] = result['first'] or [x, y, list(got), want.b if isinstance(want, Mix) else [round(v, 1) for v in want]]
    # Skipped pixels must stay a thin line, or the comparison says nothing.
    result['pass'] = not result['wrong'] and result['skipped'] * 10 <= result['checked'] and result.get('mixed', 40) >= 40
    return result


def run(args, stage, folder, enabled=True):
    name = stage if enabled else 'control'
    serial, log = folder / (name + '.serial'), folder / (name + '.device')
    prop = '-global driver=fsl-imx6,property='.split()
    command = [str(args.qemu), '-M', 'sabrelite', '-smp', '1', '-m', '1G', '-display', 'none', '-monitor', 'none',
               '-serial', 'null', '-serial', 'file:' + str(serial), '-nic', 'none', '-kernel', str(args.kernel),
               '-initrd', str(args.initrd), '-icount', 'shift=3,align=off,sleep=off', '-append',
               'console=ttymxc1,115200 loglevel=8 panic=0 rdinit=/emu-gles-init LD_LIBRARY_PATH=/lib:/ '
               'lpj=8495104 cmuemu.stage=' + stage]
    # The 2D stages need the drawing 2D core; the others keep the older control-only one.
    options = ['cmu-gpu-fe-probe,value=on', 'cmu-gpu-event-control-probe,value=on', 'cmu-gpu-vg-control-probe,value=on']
    options += ['cmu-gpu-2d-raster-probe,value=on'] if stage.startswith('2d') else [
        'cmu-gpu-2d-draw-probe,value=on', 'cmu-gpu-2d-model-probe,value=800', 'cmu-gpu-2d-features-probe,value=512',
        'cmu-gpu-2d-pe20-probe,value=off', 'cmu-gpu-vr-filter-approx,value=on']
    options += ['cmu-gpu-3d-probe,value=on'] * enabled
    for item in options:
        command += ['-global', prop[1] + item]
    # Reset stub: r1 = machine type, r2 = ATAGS, jump to the loaded zImage.
    stub = folder / 'boot.bin'
    command += ['-device', f'loader,file={stub},addr=0x10001000,cpu-num=0,force-raw=on']
    done, stopped, started = 'CMUEMU_GLES_DONE rc=', ' stopped: ', time.monotonic()
    with log.open('wb') as errors:
        guest = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=errors, stderr=errors)
        try:
            while guest.poll() is None and time.monotonic() - started < args.timeout:
                text = serial.read_text(errors='replace') if serial.exists() else ''
                device = [line for line in log.read_text(errors='replace').splitlines()
                          if stopped in line and 'CMU VG' not in line]
                if re.search(done + r'\d+\r?\n', text) or device:
                    break
                time.sleep(.2)
        finally:
            guest.terminate()
            guest.wait()
    text = serial.read_text(errors='replace') if serial.exists() else ''
    device = [line for line in log.read_text(errors='replace').splitlines() if stopped in line and 'CMU VG' not in line]
    found = re.search(r'renderer=(.+?) version=(.+?)\r?\n', text)
    return {'text': text, 'stopped': device, 'seconds': round(time.monotonic() - started, 1),
            'renderer': found and found.group(1), 'version': found and found.group(2),
            'passed': f'GLES PASS stage={stage}' in text and done + '0' in text,
            'draws': log.read_text(errors='replace').count('3D draw:')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'initrd', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--stages', nargs='+', choices=['info'] + list(STAGES), default=list(STAGES))
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--timeout', type=float, default=60)
    parser.add_argument('--edge', type=float, default=.05)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    args.out.mkdir(parents=True)
    (args.out / 'boot.bin').write_bytes(struct.pack('<8I', 0xe3a00000, 0xe59f1004, 0xe59f2004, 0xe59ff004,
                                                    0xefd, 0x10000100, 0x10010000, 0)[:28])
    report = {'scope': 'Original EGL/GLES2 libraries on the bounded GC2000 model; not a car or GPU result',
              'qemu_sha256': hashlib.sha256(args.qemu.read_bytes()).hexdigest(),
              'initrd_sha256': hashlib.sha256(args.initrd.read_bytes()).hexdigest(), 'stages': {}}
    images = {}
    with ThreadPoolExecutor(args.jobs) as pool:
        control = pool.submit(run, args, 'clear', args.out, False)
        for stage, result in zip(args.stages, pool.map(lambda s: run(args, s, args.out), args.stages)):
            text = result.pop('text')
            if stage in REFUSED:
                result['pass'] = any(REFUSED[stage] in line for line in result['stopped']) and 'ROW ' not in text
                result['pixels'] = 'refused'
                report['stages'][stage] = result
                continue
            try:
                images[stage] = parse(text)
                result['pixels'] = compare(stage, images[stage], args.edge)
            except ValueError as error:
                result['pixels'] = {'pass': False, 'error': str(error)}
            result['pass'] = bool(result['passed'] and not result['stopped'] and result['pixels']['pass'])
            report['stages'][stage] = result
        control = control.result()
    # The option is off by default, and a wrong picture has to fail.
    text = control.pop('text')
    control['pass'] = control['renderer'] != 'Vivante GC2000' and not control['draws'] and 'ROW ' not in text
    report['control_without_3d'] = control
    small = [s for s in images if images[s][0] == 64]
    report['accepted_wrong_pictures'] = [[a, b] for a in small for b in small
                                         if a != b and not any({a, b} <= group for group in SAME)
                                         and compare(b, images[a], args.edge, brief=True)['pass']]
    report['pass'] = (all(r['pass'] for r in report['stages'].values()) and control['pass']
                      and not report['accepted_wrong_pictures'])
    (args.out / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    for stage, result in report['stages'].items():
        print(stage, 'PASS' if result['pass'] else 'FAIL', result['pixels'], *result['stopped'])
    print('control', control, 'accepted_wrong', report['accepted_wrong_pictures'])
    print('PASS' if report['pass'] else 'FAIL')
    raise SystemExit(0 if report['pass'] else 1)


if __name__ == '__main__':
    main()
