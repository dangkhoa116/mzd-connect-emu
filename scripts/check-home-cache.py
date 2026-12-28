#!/usr/bin/env python3
"""Boot and restore a disposable Desk car. Check Home, FM and return to Home."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import tempfile
import time


def trip(Desk, args):
    desk = Desk(args)
    try:
        start = time.monotonic()
        desk.set_state('starting')
        desk.begin(False)
        if desk.state != 'ready':
            raise RuntimeError(desk.note)
        elapsed = time.monotonic() - start
        car = desk.car
        threads = {cpu['thread-id'] for cpu in car.ask('query-cpus-fast')}
        if len(threads) != (2 if os.getenv('CMU_MTTCG') == '1' else 1):
            raise RuntimeError('Unexpected CPU thread count')
        if car.shell('cat /proc/uptime', 10)[0]:
            raise RuntimeError('The restored console did not respond')
        frames = []
        for key, delay in ((None, 1), (105, 3), (28, 12), (102, 6)):
            if key:
                desk.send(f'key {key}')
            time.sleep(delay)
            pixels = car.picture(str(key))
            # Skip the status bar and clock. Compare the central station area.
            frames.append(hashlib.sha256(pixels[72 * 800 * 3:380 * 800 * 3]).hexdigest())
        if frames[0] != frames[-1] or frames[2] in frames[:2]:
            raise RuntimeError('Missing entertainment screen or return to Home')
        print(f'Ready in {elapsed:.2f} s, {len(threads)} CPU threads, FM area {frames[2][:12]}', flush=True)
        return frames[0], frames[2]
    finally:
        desk.finish()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu', type=Path, required=True)
    parser.add_argument('--kernel', type=Path, required=True)
    parser.add_argument('--lab', type=Path, required=True)
    args = parser.parse_args()
    args.lab = args.lab.resolve()
    args.kernel = args.kernel.resolve()
    os.environ['CMU_HOME_CACHE'] = '1'
    Desk = runpy.run_path(str(Path(__file__).with_name('desk.py')))['Desk']
    with tempfile.TemporaryDirectory(prefix='cmu-home-') as folder:
        args.work = Path(folder)
        first = trip(Desk, args)
        checkpoint = args.work / 'desk-disposable/home/state'
        before = checkpoint.stat()
        second = trip(Desk, args)
        if first != second or before.st_ino != checkpoint.stat().st_ino:
            raise SystemExit('Home or FM differed, or the checkpoint was recreated')
        print('PASS')


if __name__ == '__main__':
    main()
