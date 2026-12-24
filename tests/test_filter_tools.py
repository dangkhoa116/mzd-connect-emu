"""Capture provenance, restart recovery and coefficient-oracle refusal checks."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('filter_matrix', ROOT / 'scripts/check-libgal-filters.py')
matrix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(matrix)


class FilterToolTests(unittest.TestCase):
    def report(self):
        return {'status': 'trace-complete', 'error': None, 'tracer_sha256': 'tracer',
                'inputs': {'qemu': {'sha256': 'qemu'}}, 'filter_case': 'h-up',
                'filter_kernel': 9, 'filter_pattern': 'ramp', 'libgal_direct': True,
                'libgal_stage': 'filter', 'synthetic_2d_model': 0x320,
                'synthetic_2d_features': 0x200, 'vg_control_probe': True,
                'gpu_2d_draw_probe': True, 'legacy_2d_probe': True,
                'generic_event_control_probe': True}

    def matches(self, report):
        return matrix.trace_matches(report, 'h-up', 9, 'ramp', {'qemu': 'qemu'}, 'tracer')

    def test_only_completed_matching_traces_are_reusable(self):
        self.assertTrue(self.matches(self.report()))
        for changed in ({'status': 'workload-incomplete'}, {'status': 'event-limit'},
                        {'error': 'timeout'}, {'tracer_sha256': 'changed'},
                        {'filter_kernel': 3}, {'filter_pattern': 'zero'},
                        {'inputs': {}}, {'inputs': None}, {'inputs': []},
                        {'inputs': {'qemu': None}}, {'libgal_direct': False},
                        {'synthetic_2d_features': 0}, {'gpu_2d_draw_probe': False},
                        {'vr_unit_copy_probe': True}):
            with self.subTest(changed=changed):
                self.assertFalse(self.matches({**self.report(), **changed}))

    def test_failed_retry_cannot_hide_completed_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / name for name in ('initial', 'retry1', 'retry2')]
            for path in paths:
                path.mkdir()
            (paths[0] / 'trace.json').write_text(json.dumps(self.report()))
            (paths[1] / 'trace.json').write_text(json.dumps({**self.report(), 'status': 'workload-incomplete'}))
            (paths[2] / 'trace.json').write_text('{unfinished')
            arguments = ('h-up', 9, 'ramp', {'qemu': 'qemu'}, 'tracer')
            self.assertEqual(matrix.completed_trace(paths, *arguments), paths[0])
            self.assertIsNone(matrix.completed_trace(paths[1:], *arguments))

    def test_wrong_library_is_rejected_before_build_or_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'usr/lib').mkdir(parents=True)
            (root / 'usr/lib/libGAL-wl.so').write_bytes(b'synthetic wrong library')
            out = root / 'output'
            run = subprocess.run([sys.executable, str(ROOT / 'scripts/check-libgal-kernels.py'),
                                  '--firmware-root', str(root), '--out', str(out),
                                  '--cc', 'must-not-execute', '--qemu', 'must-not-execute'],
                                 capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn('whole-library SHA256 mismatch', run.stderr)
            self.assertFalse(out.exists())

    def test_first_pass_geometry_requires_actual_case_bounds_and_scale(self):
        request = {'source_rect': [0, 0, 8, 4], 'target_rect': [0, 0, 12, 4]}
        geometry = {'kick_axis': 'horizontal', 'start_masked': False,
                    'source_bbox_tl': {'x': 0, 'y': 0}, 'source_bbox_br': {'x': 8, 'y': 4},
                    'target_window_tl': {'x': 0, 'y': 0}, 'target_window_br': {'x': 12, 'y': 4},
                    'source_origin_16_16_raw': {'x': '0x00008000', 'y': '0x00008000'},
                    'stretch_15_16_raw': {'x': '0x0000a2e8', 'y': None}}
        self.assertTrue(matrix.validate_filter_geometry('h-up', request, geometry))
        for key, value in (('kick_axis', 'vertical'), ('start_masked', True),
                           ('stretch_15_16_raw', {'x': '0x00008000', 'y': None}),
                           ('source_bbox_br', {'x': 12, 'y': 4})):
            changed = copy.deepcopy(geometry)
            changed[key] = value
            self.assertFalse(matrix.validate_filter_geometry('h-up', request, changed))

    def test_crop_geometry_uses_full_extents_for_factor_and_subrect_for_window(self):
        request = {'source_rect': [2, 1, 10, 5], 'target_rect': [3, 2, 11, 6],
                   'target_subrect': [1, 1, 7, 3]}
        geometry = {'kick_axis': 'horizontal', 'start_masked': False,
                    'source_bbox_tl': {'x': 2, 'y': 1}, 'source_bbox_br': {'x': 10, 'y': 5},
                    'target_window_tl': {'x': 4, 'y': 3}, 'target_window_br': {'x': 10, 'y': 5},
                    'source_origin_16_16_raw': {'x': '0x00038000', 'y': '0x00028000'},
                    'stretch_15_16_raw': {'x': '0x00010000', 'y': None}}
        self.assertTrue(matrix.validate_filter_geometry('unit-crop', request, geometry))
        for key, value in (('target_window_tl', {'x': 3, 'y': 2}),
                           ('source_origin_16_16_raw', {'x': '0x00028000', 'y': '0x00018000'}),
                           ('stretch_15_16_raw', {'x': '0x00016666', 'y': None})):
            changed = {**geometry, key: value}
            self.assertFalse(matrix.validate_filter_geometry('unit-crop', request, changed))
        self.assertFalse(matrix.validate_filter_geometry('unit-crop', {**request, 'target_subrect': None}, geometry))


if __name__ == '__main__':
    unittest.main()
