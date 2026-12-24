"""Separate debugger trace completion, driver probe success and observed blockers."""
import argparse
import json
from pathlib import Path


def analyze(report):
    events = report.get('events', [])
    complete = (report.get('status') == 'trace-complete' and not report.get('error')
                and report.get('firmware_status_overrides') is False)

    def one(name):
        matches = [event for event in events if event.get('site') == name]
        return matches[0] if len(matches) == 1 else {}

    probe = one('probe-return').get('r0_signed')
    construct = one('device-construct-return').get('r0_signed')
    type_event = one('2d-type-check')
    vg = one('vg-restart-command-return')
    blocker = 'unclassified'
    # Only classify a chain whose original status and final return were both
    # observed. An isolated -22 or an incomplete trace never proves its cause.
    if complete and probe == -22:
        if type_event.get('type') != 2 and 'type' in type_event and construct == -1:
            blocker = '2d-type-mismatch'
        elif (type_event.get('type') == 2 and
              one('vg-restart-feature-check').get('r0') == 0 and
              vg.get('r0_signed') == -13 and
              one('vg-initialize-info-return').get('r0_signed') == -13 and
              one('vg-command-construct-return').get('r0_signed') == -13 and construct == -13):
            blocker = 'vg-restart-unavailable'
    elif complete and probe == 0:
        blocker = None
    return {'trace_complete': complete and probe is not None,
            'driver_probe_status': probe, 'driver_probe_succeeded': complete and probe == 0,
            'device_construct_status': construct, 'core_2d_type': type_event.get('type'),
            'device_start_status': one('device-start-return').get('r0_signed'),
            'vg_power_transition_status': one('vg-power-on-return').get('r0_signed'),
            'insmod_exit_code': report.get('insmod_exit_code'),
            'observed_blocker': blocker, 'synthetic_2d_model': report.get('synthetic_2d_model'),
            'vg_control_probe': report.get('vg_control_probe'),
            'firmware_status_overrides': report.get('firmware_status_overrides'),
            'full_cmu_boot': False, 'vivante_rendering_validated': False,
            'scope': report.get('scope')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('trace', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Output exists; select a fresh path')
    result = analyze(json.loads(args.trace.read_text()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
    return 0 if result['trace_complete'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
