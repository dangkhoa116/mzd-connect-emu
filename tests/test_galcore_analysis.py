"""A loaded module and an isolated -22 must not become a successful GPU claim."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('galcore_analysis', ROOT / 'scripts/analyze-galcore-trace.py')
analysis = importlib.util.module_from_spec(spec)
spec.loader.exec_module(analysis)


class AnalysisTests(unittest.TestCase):
    def baseline(self):
        return {'status': 'trace-complete', 'firmware_status_overrides': False,
                'insmod_exit_code': 0, 'synthetic_2d_model': None,
                'events': [{'site': '2d-type-check', 'type': 1},
                           {'site': 'device-construct-return', 'r0_signed': -1},
                           {'site': 'probe-return', 'r0_signed': -22}]}

    def test_insmod_zero_does_not_hide_probe_failure(self):
        result = analysis.analyze(self.baseline())
        self.assertTrue(result['trace_complete'])
        self.assertFalse(result['driver_probe_succeeded'])
        self.assertEqual(result['observed_blocker'], '2d-type-mismatch')

    def test_missing_cause_is_unclassified(self):
        report = self.baseline()
        report['events'] = report['events'][2:]
        self.assertEqual(analysis.analyze(report)['observed_blocker'], 'unclassified')

    def test_incomplete_and_overridden_traces_do_not_prove_cause(self):
        for change in ({'status': 'incomplete'}, {'firmware_status_overrides': True},
                       {'error': 'debugger disconnected'}):
            report = self.baseline()
            report.update(change)
            result = analysis.analyze(report)
            self.assertFalse(result['trace_complete'])
            self.assertEqual(result['observed_blocker'], 'unclassified')

    def test_vg_requires_entire_error_chain(self):
        report = self.baseline()
        report['synthetic_2d_model'] = 0x320
        report['events'][0]['type'] = 2
        report['events'][1]['r0_signed'] = -13
        report['events'] += [
            {'site': 'vg-restart-feature-check', 'r0': 0},
            {'site': 'vg-restart-command-return', 'r0_signed': -13},
            {'site': 'vg-initialize-info-return', 'r0_signed': -13},
            {'site': 'vg-command-construct-return', 'r0_signed': -13}]
        self.assertEqual(analysis.analyze(report)['observed_blocker'], 'vg-restart-unavailable')
        report['events'].pop()
        self.assertEqual(analysis.analyze(report)['observed_blocker'], 'unclassified')

    def test_duplicate_returns_are_ambiguous(self):
        report = self.baseline()
        report['events'].append(copy.deepcopy(report['events'][-1]))
        self.assertFalse(analysis.analyze(report)['trace_complete'])

    def test_probe_success_still_does_not_validate_rendering(self):
        report = self.baseline()
        report['events'][-1]['r0_signed'] = 0
        report['vg_control_probe'] = True
        report['events'] += [{'site': 'device-start-return', 'r0_signed': 0},
                             {'site': 'vg-power-on-return', 'r0_signed': 0}]
        result = analysis.analyze(report)
        self.assertTrue(result['driver_probe_succeeded'])
        self.assertTrue(result['vg_control_probe'])
        self.assertEqual(result['device_start_status'], 0)
        self.assertEqual(result['vg_power_transition_status'], 0)
        self.assertFalse(result['vivante_rendering_validated'])
        self.assertFalse(result['full_cmu_boot'])


if __name__ == '__main__':
    unittest.main()
