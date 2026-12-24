"""Suspend-to-RAM of the generic kernel on the patched QEMU: wake by RTC alarm and by QMP.

Needs patches/0021 and a --power-management kernel, no firmware. It shows the
PSCI sleep path, not the power domains or the current draw of the i.MX6.
"""
import argparse
import gzip
import json
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

repo = Path(__file__).resolve().parents[1]


def newc(entries):
    """A cpio archive of (name, mode, data)."""
    out = bytearray()
    for number, (name, mode, data) in enumerate(entries + [('TRAILER!!!', 0, b'')], 1):
        fields = (number, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name) + 1, 0)
        out += b'070701' + b''.join(b'%08X' % field for field in fields) + name.encode() + b'\0'
        out += b'\0' * (-len(out) % 4) + data
        out += b'\0' * (-len(out) % 4)
    return bytes(out)


class Qmp:
    def __init__(self, path, deadline):
        self.sock = socket.socket(socket.AF_UNIX)
        while True:
            try:
                self.sock.connect(path)
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        self.sock.settimeout(5)
        self.stream = self.sock.makefile('rw')
        self.events = []
        json.loads(self.stream.readline())
        self.command('qmp_capabilities')

    def command(self, name):
        self.stream.write(json.dumps({'execute': name}) + '\n')
        self.stream.flush()
        while True:
            message = json.loads(self.stream.readline())
            if 'event' in message:
                self.events.append(message['event'])
            elif 'error' in message:
                raise RuntimeError(message['error'])
            else:
                return message['return']


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu', required=True)
    p.add_argument('--kernel', type=Path, required=True)
    p.add_argument('--cc', default='arm-linux-gnueabi-gcc')
    p.add_argument('--smp', default='2')
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        for name, source in (('init', 'tests/deep-sleep-init.c'), ('suspend', 'src/lab-suspend.c')):
            subprocess.run([args.cc, '-static', '-O2', '-D_GNU_SOURCE', '-o', work / name, repo / source, '-lrt'], check=True)
        (work / 'initrd.gz').write_bytes(gzip.compress(newc(
            [(name, 0o40755, b'') for name in ('proc', 'sys', 'dev')] +
            [(name, 0o100755, (work / name).read_bytes()) for name in ('init', 'suspend')])))
        log = work / 'serial.log'
        process = subprocess.Popen(
            [args.qemu, '-M', 'virt,highmem=off', '-cpu', 'cortex-a15', '-smp', args.smp, '-m', '256',
             # The host's wall clock may be stepped (WSL does it); the alarm needs a steady one.
             '-rtc', 'clock=rt', '-display', 'none', '-monitor', 'none', '-nic', 'none', '-serial', f'file:{log}',
             '-qmp', f'unix:{work}/qmp,server=on,wait=off', '-kernel', args.kernel,
             '-initrd', work / 'initrd.gz', '-append', 'console=ttyAMA0 rdinit=/init panic=-1'])
        deadline = time.monotonic() + 50
        asleep = []
        try:
            qmp = Qmp(str(work / 'qmp'), deadline)
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    status = qmp.command('query-status')['status']
                    if status == 'suspended':
                        cycle = log.read_text(errors='replace').count('START')
                        if cycle not in asleep:
                            asleep.append(cycle)
                        if cycle == 2:
                            time.sleep(1)
                            qmp.command('system_wakeup')
                except (json.JSONDecodeError, BrokenPipeError, ConnectionResetError):
                    break  # QEMU has ended
                time.sleep(0.1)
            process.wait(max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            pass
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        text = log.read_text(errors='replace')
    slept = [float(value) for value in re.findall(r'KERNEL_SUSPEND_RETURNED mode=mem .*suspended_seconds=([\d.]+)', text)]
    checks = {
        'the kernel offers and selects deep': 'MEM_SLEEP=s2idle [deep]' in text,
        'QEMU was suspended in both cycles': asleep == [1, 2],
        'the RTC alarm wakes the first': len(slept) > 0 and 1.5 <= slept[0] <= 4,
        'QMP system_wakeup wakes the second before its alarm': len(slept) > 1 and 0.5 <= slept[1] <= 6,
        'memory is intact': text.count('BAD_WORDS=0\n') + text.count('BAD_WORDS=0\r\n') == 2,
        'same boot, two successes': 'SAME_BOOT=1' in text and 'SUCCESS=2' in text,
        'every CPU is back': f'CPUS={"0" if args.smp == "1" else "0-" + str(int(args.smp) - 1)}' in text,
        'the guest ended by itself': 'DONE' in text,
    }
    for name, passed in checks.items():
        print('PASS' if passed else 'FAIL', name)
    if not all(checks.values()):
        print(text[-3000:])
        raise SystemExit(1)


if __name__ == '__main__':
    main()
