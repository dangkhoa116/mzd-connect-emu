"""Capture initialized original-libGAL filter requests; success is capture validation, never rendering."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_filter_geometry(case, request, geometry):
    """Match the requested case to the original emitter's first pass, not its queued tail."""
    rectangles = {
        'h-up': ([0, 0, 8, 4], [0, 0, 12, 4]),
        'v-up': ([0, 0, 8, 4], [0, 0, 8, 6]),
        'h-down': ([0, 0, 12, 4], [0, 0, 8, 4]),
        'v-down': ([0, 0, 8, 6], [0, 0, 8, 4]),
        'mixed': ([0, 0, 8, 4], [0, 0, 12, 6]),
        'identity': ([0, 0, 8, 4], [0, 0, 8, 4]),
        'unit-offset': ([2, 1, 10, 5], [3, 2, 11, 6]),
        'unit-crop': ([2, 1, 10, 5], [3, 2, 11, 6]),
        'subrect': ([2, 1, 10, 5], [3, 1, 15, 7]),
    }
    sr, dr = rectangles[case]
    if request['source_rect'] != sr or request['target_rect'] != dr:
        return False
    crop = case == 'unit-crop'
    if crop and request.get('target_subrect') != [1, 1, 7, 3]:
        return False
    if not crop and request.get('target_subrect') is not None:
        return False
    axis = 'horizontal' if case in ('h-up', 'h-down', 'identity', 'unit-offset', 'unit-crop') else 'vertical'
    dim = 0 if axis == 'horizontal' else 1
    expected_scale = ((sr[dim+2]-sr[dim]-1) << 16) // (dr[dim+2]-dr[dim]-1)
    target = [sr[0], 0, sr[2], dr[3]-dr[1]] if case in ('mixed', 'subrect') else dr
    origin = [sr[0]+int(crop), sr[1]+int(crop)]
    if crop:
        target = [4, 3, 10, 5]
    actual = geometry['source_bbox_tl'], geometry['source_bbox_br']
    window = geometry['target_window_tl'], geometry['target_window_br']
    return (geometry['kick_axis'] == axis and not geometry['start_masked'] and
            [actual[0]['x'], actual[0]['y'], actual[1]['x'], actual[1]['y']] == sr and
            [window[0]['x'], window[0]['y'], window[1]['x'], window[1]['y']] == target and
            geometry['source_origin_16_16_raw'] ==
                {'x': f'0x{(origin[0]<<16)+0x8000:08x}', 'y': f'0x{(origin[1]<<16)+0x8000:08x}'} and
            geometry['stretch_15_16_raw']['x' if dim == 0 else 'y'] == f'0x{expected_scale:08x}')


def trace_matches(report, case, kernel, pattern, input_hashes, tracer_sha):
    """A partial or incompatible attempt must never suppress a fresh capture."""
    if not isinstance(report, dict) or not isinstance(report.get('inputs'), dict):
        return False
    if any(not isinstance(report['inputs'].get(name), dict) for name in input_hashes):
        return False
    return (isinstance(report, dict) and report.get('status') == 'trace-complete' and
            report.get('error') is None and report.get('tracer_sha256') == tracer_sha and
            all(report.get('inputs', {}).get(name, {}).get('sha256') == value
                for name, value in input_hashes.items()) and
            (report.get('filter_case'), report.get('filter_kernel'), report.get('filter_pattern')) ==
                (case, kernel, pattern) and report.get('libgal_direct') is True and
            report.get('libgal_stage') == 'filter' and
            report.get('vr_unit_copy_probe', False) is False and
            report.get('synthetic_2d_model') == 0x320 and report.get('synthetic_2d_features') == 0x200 and
            all(report.get(name) is True for name in ('vg_control_probe', 'gpu_2d_draw_probe',
                                                      'legacy_2d_probe', 'generic_event_control_probe')))


def completed_trace(candidates, case, kernel, pattern, input_hashes, tracer_sha):
    for path in reversed(candidates):
        try:
            report = json.loads((path / 'trace.json').read_text())
        except (OSError, ValueError):
            continue
        if trace_matches(report, case, kernel, pattern, input_hashes, tracer_sha):
            return path
    return None


def main():
    trace = load('trace-galcore')
    decoder = load('analyze-vr-capture')
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('qemu', 'kernel', 'initrd', 'driver', 'profile', 'libgal-manifest', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--cases', choices=trace.FILTER_CASES, nargs='+', default=list(trace.FILTER_CASES))
    parser.add_argument('--kernels', type=int, choices=(1, 3, 5, 7, 9), nargs='+', default=[1, 3, 5, 7, 9])
    parser.add_argument('--pattern', choices=('ramp', 'zero', 'impulse'), default='ramp')
    parser.add_argument('--jobs', type=int, choices=(1, 2, 3), default=1)
    parser.add_argument('--resume', action='store_true',
                        help='Reuse completed traces only after hashes/options match; retain partial attempts')
    parser.add_argument('--coefficient-manifest', type=Path,
                        help='Optional passing check-libgal-kernels manifest; binds original.jsonl by hash')
    args = parser.parse_args()
    if args.out.exists() and (not args.resume or not args.out.is_dir()):
        parser.error('Select a fresh output directory')
    if len(set(args.cases)) != len(args.cases) or len(set(args.kernels)) != len(args.kernels):
        parser.error('Duplicate cases/kernels would overwrite evidence')
    reference, reference_sha = None, None
    if args.coefficient_manifest:
        manifest = json.loads(args.coefficient_manifest.read_text())
        reference_path = args.coefficient_manifest.with_name('original.jsonl')
        reference_blob = reference_path.read_bytes()
        reference_sha = hashlib.sha256(reference_blob).hexdigest()
        if not manifest.get('pass') or reference_sha != manifest['outputs']['original.jsonl']['sha256']:
            parser.error('Coefficient reference is not a passing hash-bound original run')
        reference = {(row['kernel'], row['src'], row['dst']): row['rows']
                     for row in map(json.loads, reference_blob.splitlines())}
    args.out.mkdir(parents=True, exist_ok=args.resume)
    input_hashes = {name: hashlib.sha256(getattr(args, name).read_bytes()).hexdigest()
                    for name in ('qemu', 'kernel', 'initrd', 'driver', 'profile')}
    tracer_sha = hashlib.sha256(Path(__file__).with_name('trace-galcore.py').read_bytes()).hexdigest()
    common = [sys.executable, str(Path(__file__).with_name('trace-galcore.py'))]
    for name in ('qemu', 'kernel', 'initrd', 'driver', 'profile', 'libgal-manifest'):
        common += ['--' + name, str(getattr(args, name.replace('-', '_')).resolve())]
    common += ['--seconds', '60', '--synthetic-2d-model', '0x320', '--synthetic-2d-features', '0x200',
               '--vg-control-probe', '--gpu-2d-draw-probe', '--legacy-2d-probe',
               '--generic-event-control-probe', '--libgal-direct', '--libgal-stage', 'filter']

    def capture(case, kernel):
        path = args.out / f'{case}-k{kernel}'
        if args.resume:
            retries = [candidate for candidate in args.out.glob(path.name + '-retry*')
                       if re.fullmatch(re.escape(path.name) + r'-retry[0-9]+', candidate.name)]
            retries.sort(key=lambda candidate: int(candidate.name.rsplit('retry', 1)[1]))
            previous = completed_trace([path, *retries], case, kernel, args.pattern, input_hashes, tracer_sha)
        else:
            previous = None
        cached = previous is not None
        if cached:
            path = previous
        exit_code = None
        if not cached:
            attempt = 0
            while path.exists():
                attempt += 1
                path = args.out / f'{case}-k{kernel}-retry{attempt}'
            command = common + ['--filter-case', case, '--filter-kernel', str(kernel),
                                '--filter-pattern', args.pattern, '--out', str(path.resolve())]
            run = subprocess.run(command, capture_output=True, timeout=80)
            exit_code = run.returncode
            (args.out / (path.name + '.trace.stdout')).write_bytes(run.stdout)
            (args.out / (path.name + '.trace.stderr')).write_bytes(run.stderr)
        result = {'case': case, 'kernel': kernel, 'pattern': args.pattern,
                  'trace_exit': exit_code, 'reused_trace': cached,
                  'run_directory': path.name, 'capture_validated': False}
        if (path / 'trace.json').is_file():
            report = json.loads((path / 'trace.json').read_text())
            if not trace_matches(report, case, kernel, args.pattern, input_hashes, tracer_sha):
                raise ValueError('Trace hashes/options differ; use a fresh output directory')
            result.update(workload_status=report.get('workload_status'),
                          gpu_filters=report.get('gpu_filters', []),
                          filter_memory=report.get('filter_memory'),
                          error=report.get('error'))
            decoded = decoder.analyze_capture(report) if report.get('gpu_stop') else None
            if decoded:
                decoded_path = path / 'vr.json'
                if decoded_path.exists():
                    if json.loads(decoded_path.read_text()) != decoded:
                        raise ValueError('Existing decoded evidence differs; preserve it and use a fresh directory')
                else:
                    decoded_path.write_text(json.dumps(decoded, indent=2) + '\n')
                result.update(prefix_decode_complete=decoded['prefix_decode_complete'],
                              geometry=decoded['geometry'],
                              coefficient_table_sha256=decoded['active_kernel']['first_306_bytes_sha256'],
                              padding_halfword=decoded['active_kernel']['padding_halfword_raw'])
                if result.get('filter_memory'):
                    result['geometry_matches_request'] = validate_filter_geometry(
                        case, result['filter_memory']['request'], decoded['geometry'])
                if reference is not None and result.get('filter_memory'):
                    request = result['filter_memory']['request']
                    axis = decoded['geometry']['kick_axis']
                    if axis in ('horizontal', 'vertical'):
                        dim = 0 if axis == 'horizontal' else 1
                        src, dst = request['source_rect'], request['target_rect']
                        key = (kernel, src[dim+2]-src[dim], dst[dim+2]-dst[dim])
                        result['coefficients_match_reference'] = (key in reference and
                            reference[key] == decoded['active_kernel']['rows'])
            result['capture_validated'] = ((exit_code == 0 or cached and report.get('status') == 'trace-complete') and
                report.get('workload_status') == 'unsupported-command' and
                report.get('filter_memory', {}).get('inputs_validated') is True and
                bool(report.get('gpu_filters')) and
                all(row['execution'] == 'unsupported' and row['pixels'] == 0
                    for row in report['gpu_filters']) and not report.get('gpu_draws') and
                decoded is not None and decoded['prefix_decode_complete'] and
                bool(decoded['vr_writes']) and
                result.get('geometry_matches_request') is True and
                (reference is None or result.get('coefficients_match_reference') is True))
        return result

    results = []
    def save():
        results.sort(key=lambda row: (row['case'], row['kernel']))
        complete = len(results) == len(args.cases) * len(args.kernels)
        summary = {'pass': complete and all(row['capture_validated'] for row in results),
                   'complete': complete,
                   'scope': 'Initialized input/target capture and unsupported filter stop only; no GPU pixel execution',
                   'cases': results, 'pattern': args.pattern,
                   'coefficient_reference_sha256': reference_sha,
                   'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        temporary = args.out / 'checks.json.tmp'
        temporary.write_text(json.dumps(summary, indent=2) + '\n')
        temporary.replace(args.out / 'checks.json')
        return summary
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(capture, case, kernel): (case, kernel)
                   for case in args.cases for kernel in args.kernels}
        for future in as_completed(futures):
            case, kernel = futures[future]
            try:
                result = future.result()
            except Exception as error:
                result = {'case': case, 'kernel': kernel, 'capture_validated': False,
                          'error': f'{type(error).__name__}: {error}'}
            results.append(result)
            save()
            print(json.dumps({key: result.get(key) for key in
                              ('case', 'kernel', 'capture_validated', 'workload_status', 'error')}), flush=True)
    summary = save()
    return 0 if summary['pass'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
