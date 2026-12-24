"""check-traffic-alert.py: reading a HUD that two programs send to."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('alert', Path(__file__).parent.parent / 'scripts/check-traffic-alert.py')
alert = importlib.util.module_from_spec(spec)
spec.loader.exec_module(alert)


def frame(ms, arrow, distance, limit, sync=5):
    return ms, bytes([0xde, 0x5e, arrow, *distance.to_bytes(2, 'little'), 1, *limit.to_bytes(2, 'little'), 2, sync])


TEXT = bytes([0xde, 0x5f, 0x79, 5, *10 * [0]])


class Shared(unittest.TestCase):
    def test_answered_with_a_pause(self):
        rows = alert.told([frame(0, 3, 900, 0), (8, TEXT), (16, TEXT), frame(30, 3, 900, 60), frame(1500, 0, 0, 60),
                           frame(2500, 3, 800, 0), frame(2540, 3, 800, 60), frame(3000, 0, 0, 60)])
        self.assertEqual(rows[0], [0, 3, 900, 0, 5, 2])
        found = alert.shared(rows, 60)
        self.assertEqual((found['theirs'], found['answered'], found['without the limit for ms']), (2, 2, [30, 40, 40]))
        self.assertEqual((found['limit in their pause'], found['last']), ([60], [0, 0, 60]))

    def test_wrong_answers_do_not_count(self):
        for answer in (frame(30, 3, 900, 50), frame(30, 2, 900, 60), frame(30, 3, 890, 60), frame(30, 3, 900, 60, 4)):
            self.assertEqual(alert.shared(alert.told([frame(0, 3, 900, 0), answer]), 60)['answered'], 0)

    def test_nothing(self):
        self.assertEqual(alert.shared([], 60)['theirs'], 0)


if __name__ == '__main__':
    unittest.main()
