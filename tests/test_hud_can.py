import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('hud_can', Path(__file__).parents[1] / 'scripts/check-hud-can.py')
hud = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hud)


def run(case, limits, **more):
    return {'case': case, 'whole run': True, 'every': [400], 'arrows': [3], 'limits': limits} | more


class HudCan(unittest.TestCase):
    def test_decode(self):
        self.assertEqual(hud.decode('0d19410f27fffa1d'), (3, 9000, 1, 60, 2))
        self.assertEqual(hud.decode('0d19410007fffa1d'), (3, 9000, 1, 0, 0))

    def test_text_goes_before_the_answer(self):
        sent = [m[3:5] + m[8:9] for at, m in hud.plan(True, 0, 30) if hud.START <= at < hud.START + hud.EVERY]
        self.assertEqual([m[:2] for m in sent], [b'\xde\x5e'] + [b'\xde\x5f'] * 3 + [b'\xde\x5e'])

    def test_judge(self):
        good = [run('shared', [60] * 9 + [0]), run('control', [60] * 10)]
        self.assertTrue(all(hud.judge(good).values()))
        for bad in ([run('shared', [60] * 10), good[1]], [good[0], run('control', [60] * 9 + [0])],
                    [run('shared', [0] * 10), good[1]], [good[0] | {'every': [400, 800]}, good[1]],
                    [good[0] | {'whole run': False}, good[1]]):
            self.assertFalse(all(hud.judge(bad).values()))


if __name__ == '__main__':
    unittest.main()
