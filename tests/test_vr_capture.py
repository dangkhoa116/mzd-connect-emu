"""Snapshot recognition must never become an executed-rendering claim."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/analyze-vr-capture.py'
spec = importlib.util.spec_from_file_location('vr_capture', SCRIPT)
vr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vr)
BASE = 0x16ca0000


def load_state(address, values):
    packet = [0x08000000 | len(values) << 16 | address//4, *values]
    if len(packet) % 2:
        packet.append(0xdeadbeef)
    return packet


def report(words, stopped_word=0):
    return {'gpu_stop': {'command_page_base': hex(BASE),
                         'command_page_words': [hex(word) for word in words],
                         'pc': hex(BASE+stopped_word*4),
                         'header': hex(words[stopped_word]), 'result': 4}}


def coefficients(padding=0xcafe):
    row = [-1, 1, 0, 0, 16384, 0, 0, 0, 0]
    packed = struct.pack('<153hH', *(row*17), padding)
    return list(struct.unpack('<77I', packed)), packed


class CaptureTests(unittest.TestCase):
    def test_signed_kernel_arbitrary_padding_and_stop_bounded(self):
        kernel, packed = coefficients()
        words = load_state(0x1800, kernel)
        words += load_state(0x1224, [0x7bde])
        words += load_state(0x1298, [0, 0x00100040, 0x8000, 0x8000, 0, 0x00200040])
        stopped = len(words)
        words += load_state(0x1294, [1])
        # A queued second upload/horizontal kick is not reached or attributed.
        words += load_state(0x1800, [0]*77) + load_state(0x1294, [0])
        result = vr.analyze_capture(report(words, stopped))
        self.assertTrue(result['stop_reached'])
        self.assertTrue(result['prefix_decode_complete'])
        self.assertIsNone(result['partial_reason'])
        self.assertEqual(len(result['kernel_snapshots']), 1)
        self.assertEqual(len(result['vr_writes']), 1)
        table = result['vr_writes'][0]['active_kernel']
        self.assertTrue(table['complete'])
        self.assertEqual(table['rows'][0], [-1, 1, 0, 0, 16384, 0, 0, 0, 0])
        self.assertEqual(table['row_sums'], [16384]*17)
        self.assertEqual(table['padding_halfword_raw'], 0xcafe)
        self.assertEqual(table['first_306_bytes_sha256'], hashlib.sha256(packed[:306]).hexdigest())
        geometry = result['geometry']
        self.assertEqual(geometry['kick_axis'], 'vertical')
        self.assertEqual(geometry['source_bbox_br']['x'], 64)
        self.assertEqual(geometry['source_bbox_br']['y'], 16)
        self.assertEqual(geometry['source_origin_16_16_raw']['x'], '0x00008000')
        self.assertEqual(geometry['stretch_15_16_raw']['y'], '0x00007bde')
        self.assertEqual(result['state_by_byte_address']['0x1294'], '0x00000001')
        self.assertFalse(result['execution_supported'])
        self.assertFalse(result['execution_proven'])
        self.assertFalse(result['rendering_validated'])
        self.assertFalse(result['prefix_execution_proven'])
        self.assertFalse(result['predecessor_state_known'])
        self.assertNotIn('command_page_words', result)

    def test_kernel_at_stop_and_missing_words(self):
        kernel, _ = coefficients(0xffff)
        result = vr.analyze_capture(report(load_state(0x1800, kernel)))
        self.assertTrue(result['kernel_snapshots'][0]['at_stop'])
        self.assertFalse(result['kernel_snapshots'][0]['table']['execution_proven'])
        self.assertEqual(result['active_kernel']['padding_halfword_raw'], 0xffff)
        words = load_state(0x1800, kernel[:76])
        stopped = len(words)
        words += load_state(0x1294, [0])
        table = vr.analyze_capture(report(words, stopped))['active_kernel']
        self.assertFalse(table['complete'])
        self.assertEqual(table['missing_word_indices'], [76])
        self.assertIsNone(table['rows'])
        self.assertIsNone(table['first_306_bytes_sha256'])

    def test_kernel_normalization_is_reported_not_required(self):
        kernel, _ = coefficients()
        kernel[0] = 0x7fff8000  # -32768 +32767: normalized row becomes16383.
        table = vr.analyze_capture(report(load_state(0x1800, kernel)))['active_kernel']
        self.assertEqual(table['rows'][0][:2], [-32768, 32767])
        self.assertEqual(table['row_sums'][0], 16383)
        self.assertFalse(table['all_rows_normalized_16384'])

    def test_nop_stall_and_load_padding(self):
        words = [0x18000000, 0xffffffff, 0x48000000, 0x701]
        words += load_state(0x1298, [0, 0x00100040])
        stopped = len(words)
        words += load_state(0x1294, [8])
        result = vr.analyze_capture(report(words, stopped))
        self.assertEqual([packet['kind'] for packet in result['packets']],
                         ['NOP', 'STALL', 'LOAD_STATE', 'LOAD_STATE'])
        self.assertEqual(result['packets'][1]['argument'], '0x00000701')
        self.assertTrue(result['geometry']['start_masked'])
        self.assertIsNone(result['geometry']['kick_axis'])
        self.assertNotIn('0x12a0', result['state_by_byte_address'])

    def test_control_boundaries_not_followed(self):
        for header, reason in ((0x40000000, 'link-boundary'),
                               (0x38000000, 'wait-boundary'),
                               (0x10000000, 'end-boundary'),
                               (0xf8000000, 'unknown-boundary')):
            with self.subTest(reason=reason):
                words = [header, BASE+8] + load_state(0x1294, [1])
                result = vr.analyze_capture(report(words, 2))
                self.assertEqual(result['partial_reason'], reason)
                self.assertFalse(result['stop_reached'])
                self.assertFalse(result['prefix_decode_complete'])
                self.assertEqual(len(result['packets']), 1)
                self.assertEqual(result['state_by_byte_address'], {})
                self.assertEqual(result['vr_writes'], [])
                at_stop = vr.analyze_capture(report(words))
                self.assertTrue(at_stop['stop_reached'])
                self.assertFalse(at_stop['prefix_decode_complete'])

    def test_short_packet_is_explicit_partial(self):
        for words, reason in (([0x080204a5, 1], 'truncated-load_state'),
                              ([0x18000000], 'truncated-nop'),
                              ([0x48000000], 'truncated-stall')):
            with self.subTest(reason=reason):
                result = vr.analyze_capture(report(words))
                self.assertEqual(result['partial_reason'], reason)
                self.assertTrue(result['stop_reached'])
                self.assertFalse(result['prefix_decode_complete'])
                self.assertEqual(result['state_by_byte_address'], {})

    def test_malformed_inputs(self):
        good = report(load_state(0x1294, [1]))
        changes = [
            {'pc': hex(BASE+4)}, {'pc': hex(BASE+4096)},
            {'pc': hex(BASE-8)}, {'pc': hex(BASE+8)},
            {'command_page_base': hex(BASE+8)},
            {'command_page_base': '0x100000000'},
            {'header': 0}, {'header': -1}, {'result': True},
            {'command_page_words': []}, {'command_page_words': [0]*1025},
            {'command_page_words': [0x080104a5, 0x100000000]},
            {'command_page_words': [0x080104a5, 'not-integer']},
            {'command_page_words': 'not-a-list'},
        ]
        for change in changes:
            with self.subTest(change=change):
                value = copy.deepcopy(good)
                value['gpu_stop'].update(change)
                with self.assertRaises(ValueError):
                    vr.analyze_capture(value)
        for value in (None, {}, {'gpu_stop': []}):
            with self.assertRaises(ValueError):
                vr.analyze_capture(value)
        missing = copy.deepcopy(good)
        del missing['gpu_stop']['result']
        with self.assertRaises(ValueError):
            vr.analyze_capture(missing)

    def test_bad_packet_counts_ranges_and_stop_inside_payload(self):
        for words in ([0x080004a5, 0], [0x0802ffff, 0, 0, 0],
                      [0x18000001, 0], [0x48000001, 0]):
            with self.assertRaises(ValueError):
                vr.analyze_capture(report(words))
        words = load_state(0x1200, [0, 0x18000000, 0])
        with self.assertRaisesRegex(ValueError, 'inside an earlier packet'):
            vr.analyze_capture(report(words, 2))

    def test_maximum_page_and_uint32_endpoint(self):
        words = [0x18000000, 0]*512
        value = report(words, 1022)
        value['gpu_stop']['command_page_base'] = '0xfffff000'
        value['gpu_stop']['pc'] = '0xfffffff8'
        result = vr.analyze_capture(value)
        self.assertTrue(result['prefix_decode_complete'])
        self.assertEqual(result['decoded_packet_count'], 512)

    def test_cli_fresh_output_only(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory)/'trace.json'
            out = Path(directory)/'analysis.json'
            trace.write_text(json.dumps(report(load_state(0x1294, [1]))))
            command = [sys.executable, str(SCRIPT), '--trace', str(trace), '--out', str(out)]
            first = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            before = out.read_bytes()
            self.assertFalse(json.loads(before)['execution_supported'])
            second = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(out.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
