"""Protocol/address checks for the debugger tracer; no firmware required."""
import hashlib
import importlib.util
from pathlib import Path
import socket
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('galcore_trace', ROOT / 'scripts/trace-galcore.py')
trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trace)


class TraceTests(unittest.TestCase):
    def test_unit_copy_requires_attributed_vr_work_and_real_raw_pixels(self):
        observed = ('FILTER_REQUEST case=identity kernel=1 pattern=zero src=0,0,8,4 dst=0,0,8,4\n'
                    'SURFACE source handle=0x1 gpu=0x30000200 cpu=0x40000000 aligned=16x8 stride=64\n'
                    'SURFACE destination handle=0x2 gpu=0x30000000 cpu=0x40000200 aligned=16x8 stride=64\n')
        log = ('CMU GPU1 filter-copy: result=0 pixels=32 pc=0x16ca0208 axis=0'
               ' src=0x30000200 dst=0x30000000 source_rect=0,0,8,4 target_rect=0,0,8,4\n')
        copies = trace.filter_copy_observations(log)
        self.assertTrue(trace.requested_filter_copy(observed, copies, 'identity', 1, 'zero'))
        for change in ({'destination': '0x30080000'}, {'source': '0x30000400'}, {'pixels': 31},
                       {'target_rect': [1, 0, 9, 4]}, {'source_rect': [1, 0, 9, 4]},
                       {'axis': 1}, {'result': 1}, {'core': 2}):
            self.assertFalse(trace.requested_filter_copy(observed, [{**copies[0], **change}], 'identity', 1, 'zero'))
        self.assertFalse(trace.requested_filter_copy(observed, copies, 'identity', 9, 'zero'))
        self.assertFalse(trace.requested_filter_copy(observed + observed, copies, 'identity', 1, 'zero'))
        rows = [[('00000000' if x < 8 and y < 4 else 'a55a9669') for x in range(16)] for y in range(8)]
        pixels = '\n'.join(f'PIXELS stage=filter y={y} values=' + ','.join(row) for y, row in enumerate(rows)) + '\n'
        self.assertTrue(trace.verify_pixel_rows('filter', pixels, 'identity', 'zero')['pass'])
        corrupt = pixels.replace('a55a9669', '00000000', 1) + 'PROBE PASS stage=filter\n'
        self.assertFalse(trace.verify_pixel_rows('filter', corrupt, 'identity', 'zero')['pass'])

    def test_unit_copy_nonzero_origin_maps_relative_to_target(self):
        rows = [['a55a9669'] * 16 for _ in range(8)]
        for y in range(2, 6):
            for x in range(3, 11):
                rows[y][x] = '00000000'
        rows[3][4] = 'ffffffff'  # source(3,2) relative to sourceTL(2,1), targetTL(3,2).
        pixels = '\n'.join(f'PIXELS stage=filter y={y} values=' + ','.join(row) for y, row in enumerate(rows)) + '\n'
        self.assertTrue(trace.verify_pixel_rows('filter', pixels, 'unit-offset', 'impulse')['pass'])
        self.assertFalse(trace.verify_pixel_rows('filter', pixels, 'identity', 'impulse')['pass'])

    def test_cropped_copy_attributes_full_bbox_and_relative_subrect(self):
        observed = ('FILTER_REQUEST case=unit-crop kernel=1 pattern=impulse '
                    'src=2,1,10,5 dst=3,2,11,6 sub=1,1,7,3\n'
                    'SURFACE source handle=0x1 gpu=0x30000200 cpu=0x40000000 aligned=16x8 stride=64\n'
                    'SURFACE destination handle=0x2 gpu=0x30000000 cpu=0x40000200 aligned=16x8 stride=64\n')
        log = ('CMU GPU1 filter-copy: result=0 pixels=12 pc=0x16ca0208 axis=0 '
               'src=0x30000200 dst=0x30000000 source_rect=2,1,10,5 target_rect=4,3,10,5\n')
        copies = trace.filter_copy_observations(log)
        self.assertTrue(trace.requested_filter_copy(observed, copies, 'unit-crop', 1, 'impulse'))
        for wrong in ('sub=1,1,7,3', 'src=2,1,10,5', 'dst=3,2,11,6'):
            self.assertFalse(trace.requested_filter_copy(observed.replace(wrong, ''), copies,
                                                        'unit-crop', 1, 'impulse'))
        extra = 'FILTER_REQUEST case=identity kernel=1 pattern=impulse src=0,0,8,4 dst=0,0,8,4\n'
        self.assertFalse(trace.requested_filter_copy(observed + extra, copies, 'unit-crop', 1, 'impulse'))
        for change in ({'pixels': 32}, {'source_rect': [3, 2, 9, 4]},
                       {'target_rect': [3, 2, 11, 6]}, {'source': '0x30000400'}):
            self.assertFalse(trace.requested_filter_copy(observed, [{**copies[0], **change}],
                                                        'unit-crop', 1, 'impulse'))
        rows = [['a55a9669'] * 16 for _ in range(8)]
        for y in (3, 4):
            for x in range(4, 10):
                rows[y][x] = '00000000'
        rows[3][4] = 'ffffffff'  # The crop begins at source(3,2).
        pixels = '\n'.join(f'PIXELS stage=filter y={y} values=' + ','.join(row)
                           for y, row in enumerate(rows)) + '\n'
        self.assertTrue(trace.verify_pixel_rows('filter', pixels, 'unit-crop', 'impulse')['pass'])
        self.assertFalse(trace.verify_pixel_rows('filter', pixels, 'unit-offset', 'impulse')['pass'])
        self.assertFalse(trace.verify_pixel_rows('filter', pixels.replace('a55a9669', '00000000', 1),
                                                'unit-crop', 'impulse')['pass'])

    def test_cropped_capture_retains_relative_subrect(self):
        observed, _, read = self.filter_fixture()
        observed = observed.replace('case=h-up kernel=9 pattern=zero src=0,0,8,4 dst=0,0,12,4',
                                    'case=unit-crop kernel=1 pattern=zero src=2,1,10,5 '
                                    'dst=3,2,11,6 sub=1,1,7,3')
        result = trace.capture_filter_memory(observed, read, 'unit-crop', 1, 'zero')
        self.assertTrue(result['inputs_validated'])
        self.assertEqual(result['request']['source_rect'], [2, 1, 10, 5])
        self.assertEqual(result['request']['target_rect'], [3, 2, 11, 6])
        self.assertEqual(result['request']['target_subrect'], [1, 1, 7, 3])

    def filter_fixture(self, stride=64):
        observations = ('FILTER_REQUEST case=h-up kernel=9 pattern=zero src=0,0,8,4 dst=0,0,12,4\n'
            f'SURFACE source handle=0x1 gpu=0x30000200 cpu=0x40000000 aligned=16x8 stride={stride}\n'
            f'SURFACE destination handle=0x2 gpu=0x30010000 cpu=0x40010000 aligned=16x8 stride={stride}\n')
        backing = {0x30000200: bytes(stride * 8),
                   0x30010000: bytes.fromhex('69965aa5') * (stride * 2)}
        def read(address, size):
            for base, data in backing.items():
                if base <= address and address + size <= base + len(data):
                    return data[address-base:address-base+size]
            raise AssertionError('Unexpected physical read')
        return observations, backing, read

    def test_filter_backing_includes_padding_and_detects_last_byte_corruption(self):
        observations, backing, read = self.filter_fixture(96)
        result = trace.capture_filter_memory(observations, read, 'h-up', 9, 'zero')
        self.assertTrue(result['inputs_validated'])
        self.assertEqual(result['surfaces']['source']['bytes'], 768)
        self.assertEqual(result['surfaces']['source']['nonzero_bytes'], 0)
        backing[0x30000200] = backing[0x30000200][:-1] + b'\x01'
        self.assertFalse(trace.capture_filter_memory(observations, read, 'h-up', 9, 'zero')['inputs_validated'])
        observations, backing, read = self.filter_fixture()
        backing[0x30010000] = backing[0x30010000][:-1] + b'\x00'
        self.assertFalse(trace.capture_filter_memory(observations, read, 'h-up', 9, 'zero')['inputs_validated'])

    def test_filter_backing_rejects_ambiguous_and_unbounded_evidence(self):
        observations, _, read = self.filter_fixture()
        for changed in (observations + observations.splitlines()[0] + '\n',
                        observations.replace('stride=64', 'stride=4096'),
                        observations.replace('0x30000200', '0x80000000'),
                        observations.replace('pattern=zero', 'pattern=ramp')):
            with self.subTest(observations=changed):
                with self.assertRaises(ValueError):
                    trace.capture_filter_memory(changed, read, 'h-up', 9, 'zero')
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            trace.capture_filter_memory(observations, lambda address, size: b'', 'h-up', 9, 'zero')

    def test_filter_decode_is_never_a_successful_draw(self):
        log = ('CMU GPU1 filter: decoded=1 execute=unsupported pixels=0'
               ' pc=0x16ca0218 axis=1 src=0x30000000 dst=0x30080000'
               ' source=64x16 target=64x32 plan_result=0\n')
        observed = trace.filter_observations(log)
        self.assertEqual(len(observed), 1)
        self.assertTrue(observed[0]['decoded'])
        self.assertEqual(observed[0]['source_size'], [64, 16])
        self.assertEqual(observed[0]['target_size'], [64, 32])
        self.assertEqual(observed[0]['execution'], 'unsupported')
        self.assertEqual(observed[0]['pixels'], 0)
        self.assertFalse(trace.requested_hardware_draw('clear', '', []))

    def test_filter_unknown_geometry_remains_explicit(self):
        log = ('CMU GPU1 filter: decoded=0 execute=unsupported pixels=0'
               ' pc=0x10020000 axis=2 src=0x10060000 dst=0x10070000'
               ' source=0x0 target=0x0 plan_result=1\n')
        self.assertFalse(trace.filter_observations(log)[0]['decoded'])
        self.assertEqual(trace.filter_observations('unrelated log'), [])

    def setUp(self):
        self.client, self.server = socket.socketpair()
        self.addCleanup(self.client.close)
        self.addCleanup(self.server.close)
        self.remote = object.__new__(trace.Remote)
        self.remote.sock = self.client

    def packet(self, payload, checksum=None):
        checksum = sum(payload) & 255 if checksum is None else checksum
        self.server.sendall(b'$' + payload + b'#' + f'{checksum:02x}'.encode())

    def test_register_run_length_encoding(self):
        # '*' followed by space repeats the previous byte three more times.
        self.packet(b'0* ')
        self.assertEqual(self.remote.receive(), '0000')
        self.assertEqual(self.server.recv(1), b'+')

    def test_escaped_packet_and_checksum_failure(self):
        self.packet(b'}\x0a')  # escaped '*', not an RLE operator
        self.assertEqual(self.remote.receive(), '*')
        self.assertEqual(self.server.recv(1), b'+')
        self.packet(b'OK', checksum=0)
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.remote.receive()
        self.assertEqual(self.server.recv(1), b'-')

    def test_arm_relocated_branches(self):
        self.assertEqual(trace.arm_branch_target(0x7f049678, 0xebff8413), 0x7f02a6cc)
        self.assertEqual(trace.arm_branch_target(0x1000, 0xeb000006), 0x1020)
        self.assertEqual(trace.arm_branch_target(0x1000, 0xebfffffe), 0x1000)
        with self.assertRaisesRegex(ValueError, 'direct ARM BL'):
            trace.arm_branch_target(0x1000, 0xe12fff33)

    def test_profile_sites_have_pinned_identity(self):
        import json
        profile = json.loads((ROOT / 'config/galcore-4.6.9.9754.json').read_text())
        self.assertEqual(len(profile['driver_sha256']), 64)
        keys = [(s['section'], s['offset']) for s in profile['sites']]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(offset % 4 == 0 for _, offset in keys))
        self.assertIn('probe-return', [s['name'] for s in profile['sites']])
        self.assertTrue(all(len(s['instruction_sha256']) == 64 for s in profile['sites']))

    def archive(self, entries):
        spec = importlib.util.spec_from_file_location('prep_fixture', ROOT / 'scripts/prepare-galcore-trace.py')
        prep = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(prep)
        data = b''.join(prep.new_entry(name, payload, index, 0o644)
                        for index, (name, payload) in enumerate(entries, 1))
        data += prep.new_entry('TRAILER!!!', b'', len(entries) + 1, 0)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / 'initramfs'
        path.write_bytes(data)
        return path

    def test_embedded_payload_is_bound_to_external_hash(self):
        payload = b'synthetic complete module, including non-fingerprinted bytes'
        expected = hashlib.sha256(payload).hexdigest()
        path = self.archive([('././emu-galcore.ko', payload)])
        self.assertEqual(trace.verify_embedded_driver(path, expected), expected)

    def test_modified_embedded_module_is_rejected(self):
        path = self.archive([('emu-galcore.ko', b'changed outside trace sites')])
        with self.assertRaisesRegex(ValueError, 'Embedded galcore hash differs'):
            trace.verify_embedded_driver(path, hashlib.sha256(b'original module').hexdigest())

    def test_missing_or_aliased_duplicate_modules_are_rejected(self):
        for entries in ([], [('emu-galcore.ko', b'a'), ('./emu-galcore.ko', b'a')]):
            with self.subTest(entries=len(entries)):
                with self.assertRaises(ValueError):
                    trace.verify_embedded_driver(self.archive(entries), '0' * 64)

    def test_constructor_warmup_does_not_validate_requested_draw(self):
        observed = 'SURFACE destination handle=0x100 gpu=0x30000000 cpu=0x1234 aligned=16x8 stride=64\n'
        draw = dict(core=1, result=0, pixels=12, count=1, destination='0x30000000', command=2,
                    rect=['0x20003', '0x50007'])
        self.assertTrue(trace.requested_hardware_draw('blit', observed, [draw]))
        for change in ({'destination': '0x30080000'}, {'command': 0}, {'pixels': 0},
                       {'rect': ['0x0', '0x40004']}, {'result': 1}):
            self.assertFalse(trace.requested_hardware_draw('blit', observed, [{**draw, **change}]))
        self.assertFalse(trace.requested_hardware_draw('blit', observed + observed, [draw]))
        self.assertFalse(trace.requested_hardware_draw('blit', observed, []))

    def test_raw_pixels_catch_corruption_even_with_a_success_marker(self):
        guard, fill = 'a55a9669', 'ff123456'
        outside = [guard] * 16
        inside = [guard, guard, fill, fill, fill, fill] + [guard] * 10
        rows = [outside, inside, inside, inside, outside, outside, outside, outside]
        observed = '\n'.join('PIXELS stage=clear y=%d values=%s' % (y, ','.join(row))
                             for y, row in enumerate(rows)) + '\n'
        self.assertTrue(trace.verify_pixel_rows('clear', observed)['pass'])
        corrupted = observed.replace(fill, 'ff000000', 1) + 'PROBE PASS stage=clear\n'
        result = trace.verify_pixel_rows('clear', corrupted)
        self.assertFalse(result['pass'])
        self.assertEqual(len(result['mismatches']), 1)
        self.assertFalse(trace.verify_pixel_rows('clear', observed + observed.splitlines()[0] + '\n')['pass'])
        self.assertFalse(trace.verify_pixel_rows('clear', observed.split('\n', 1)[1])['pass'])


if __name__ == '__main__':
    unittest.main()
