"""The add-on lab's ear: the right clip is found, another one, a gap or silence is not."""
from array import array
import importlib.util
from pathlib import Path
import random
import tempfile
import unittest
import wave

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('addon_lab', HERE / 'scripts/addon-lab.py')
addon = importlib.util.module_from_spec(spec)
spec.loader.exec_module(addon)


def noise(seed, count):
    """Smooth noise at 48 kHz."""
    source, value, out = random.Random(seed), 0, array('h')
    for _ in range(count):
        value = .9 * value + source.uniform(-3000, 3000)
        out.append(int(value))
    return out


class Sound(unittest.TestCase):
    def hear(self, played, clip, cut=0, quiet=1):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('played.wav', 'clip.wav')]
            side = array('h', [0] * 30000) + played[:20000] + array('h', [0] * cut) + played[20000:] + array('h', [0] * 9000)
            stereo = array('h', [0]) * (2 * len(side))
            stereo[::2] = array('h', [int(value * .28 * quiet) for value in side])
            for path, channels, data in zip(paths, (2, 1), (stereo, clip)):
                with wave.open(str(path), 'wb') as out:
                    out.setparams((channels, 2, 48000, 0, 'NONE', ''))
                    out.writeframes(data.tobytes())
            return addon.heard(*paths)

    def test_sound(self):
        clip, other = noise(1, 40000), noise(2, 40000)
        good = self.hear(clip, clip)
        self.assertEqual((good['found'], good['moved'], good['loudest'][1]), (1, 0, 0))
        self.assertAlmostEqual(good['level'][0], .28, 2)
        self.assertLess(self.hear(clip, clip, cut=2400)['found'], .7)
        self.assertLess(self.hear(other, clip)['found'], .2)
        self.assertEqual(self.hear(clip, clip, quiet=0)['found'], 0)


if __name__ == '__main__':
    unittest.main()
