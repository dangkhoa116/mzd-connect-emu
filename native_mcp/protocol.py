"""Bounded native serial reply and framebuffer decoding."""
import base64
import gzip
import io
import re
from PIL import Image

MAX_ENCODED = 2 * 1024 * 1024
HEADER = b'P6\n800 480\n255\n'
PIXEL_SIZE = len(HEADER) + 800 * 480 * 3
SERVICE = re.compile(r'^[^,\r\n]+,([^,\r\n]+),(SM_SVC_[A-Z_]+),([0-9.]+)$')


def png_from_frame(payload):
    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as source:
        pixels = source.read(PIXEL_SIZE + 1)
    if len(pixels) != PIXEL_SIZE or not pixels.startswith(HEADER):
        raise ValueError('Native framebuffer must be an exact 800x480 RGB PPM')
    output = io.BytesIO()
    Image.frombytes('RGB', (800, 480), pixels[len(HEADER):]).save(output, format='PNG')
    return output.getvalue()


class Reply:
    def __init__(self, request_id):
        self.id = request_id
        self.chunks = []
        self.size = 0
        self.started = False

    def feed(self, line):
        prefix = 'CMUEMU_AGENT ' + self.id + ' '
        if not line.startswith(prefix):
            return None
        part = line[len(prefix):]
        if part == 'BEGIN':
            if self.started:
                raise ValueError('Duplicate native reply BEGIN')
            self.started = True
        elif part.startswith('DATA ') and self.started:
            chunk = part[5:]
            self.size += len(chunk)
            if self.size > MAX_ENCODED:
                raise ValueError('Native reply exceeds 2 MiB bound')
            self.chunks.append(chunk)
        elif part.startswith('END ') and self.started:
            code = int(part[4:])
            data = base64.b64decode(''.join(self.chunks), validate=True)
            if code:
                raise RuntimeError('Guest operation failed (%d): %s' % (code, data.decode('utf-8', 'replace')[:2000]))
            return data
        return None


def frame_stats(png):
    with Image.open(io.BytesIO(png)) as image:
        rgb = image.convert('RGB')
        colors = rgb.getcolors(maxcolors=800 * 480)
        pattern = (b'\xff\0\0' * 200 + b'\0\xff\0' * 200 +
                   b'\0\0\xff' * 200 + b'\xff\xff\xff' * 200) * 480
        return {'nonblack_pixels': sum(n for n, color in colors if color != (0, 0, 0)),
                'exact_colorbars': rgb.tobytes() == pattern, 'home_screen_verified': False}
