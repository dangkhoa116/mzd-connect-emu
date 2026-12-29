#!/usr/bin/env python3
"""Start the original Mazda Connect system from a firmware update file (.up).

  python3 scripts/run-firmware.py --up cmu150_..._mass.up --out DIR
  python3 scripts/run-firmware.py --up cmu150_..._mass.up --out DIR --window
  python3 scripts/run-firmware.py --up cmu150_..._mass.up --out DIR --keys

Reads the kernel, start-up image and root file system out of the update, checks every
file against the update's own MD5 list, builds the lab image and starts the guest up to
Home. The picture is DIR/run-N/home.png. --window shows the live screen and takes keys
and clicks in a browser window on this computer. With --keys the guest stays on and takes key
names from the terminal. Nothing in the update is executed on the host, the update is
never changed, and an update with a password is refused.

Linux host only (WSL is fine); DIR must be on a Linux file system and out of Git.
Needs mke2fs, debugfs and arm-linux-gnueabi-gcc, and QEMU from scripts/build-qemu.sh.
"""
import argparse
import contextlib
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import struct
import subprocess
import sys
import tarfile
import threading
import time
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('home', HERE / 'check-home.py')
home = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home)
compositor = home.compositor
spec = importlib.util.spec_from_file_location('window', HERE / 'firmware-window.py')
window = importlib.util.module_from_spec(spec)
spec.loader.exec_module(window)
BOOT, ROOT, SUMS = 'linux1/e0000000001.dat.gz', 'rootfs1/e0000000001.dat.gz', 'rootfs1/e0000000002.dat.gz'
TESTED = 'MAZ_CMU-150_74.00.333A'
LIMIT = 2 << 30         # bytes in the root file system
KEYS = window.KEYS
# What the lab image is made from; a change here builds a new one.
INPUTS = ['scripts/prepare-compositor-lab.py', 'scripts/prepare-galcore-trace.py', 'scripts/prepare-libgal-probe.py',
          'scripts/restore-image-metadata.py', 'src/agent-input.c', 'src/input-devices.c', 'src/carplay-screen.c', 'src/car-limits.c',
          'src/lab-hud-guide.c',
          'examples/compositor-init.sh', 'examples/compositor-run.sh', 'examples/compositor-page.html',
          'examples/home-run.sh', 'examples/home-film.sh', 'examples/video-run.sh', 'examples/carplay-run.sh',
          'examples/video-page.js']


class Refused(Exception):
    pass


def say(text):
    print(text, flush=True)


@contextlib.contextmanager
def undo(*paths):
    """Remove these new folders again if the work on them stops."""
    try:
        yield
    except BaseException:
        for path in paths:
            shutil.rmtree(path, ignore_errors=True)
        raise


def tool(*command):
    done = subprocess.run([str(part) for part in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if done.returncode:
        raise Refused(f'{Path(str(command[1])).name} failed:\n{done.stdout[-2000:]}')


def members(archive):
    """The three members this lab needs, or a reason why not."""
    if any(info.flag_bits & 1 for info in archive.infolist()):
        raise Refused('The parts of this update are protected by a password. This tool does not remove it.')
    try:
        found = [archive.getinfo(name) for name in (BOOT, ROOT, SUMS)]
    except KeyError as missing:
        raise Refused(f'Not a full CMU system update: {missing.args[0]}') from None
    return found


def safe(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or any(c in name for c in '\r\n\0'):
        raise Refused(f'Unsafe name in the root file system: {name!r}')
    return Path(*path.parts)


def extract(tar, sums, root):
    """Files and folders first, links last: nothing is ever written through a link."""
    links, folders, size, count = [], [], 0, 0
    root.mkdir()
    for member in tar:
        target = root / safe(member.name)
        if member.isdir():
            target.mkdir(parents=True, exist_ok=True)
            folders.append((target, member.mode))
        elif member.issym():
            links.append((target, member.linkname))
        elif member.isreg():
            size += member.size
            if size > LIMIT:
                raise Refused('The root file system is larger than expected')
            want = sums.pop('/tmp/rootfs/' + str(PurePosixPath(member.name)), None)
            digest, source = hashlib.md5(), tar.extractfile(member)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as handle:
                while block := source.read(1 << 20):
                    digest.update(block)
                    handle.write(block)
            if digest.hexdigest() != want:
                raise Refused(f'{member.name} does not match the MD5 list of the update')
            target.chmod(member.mode & 0o7777)
            count += 1
        else:
            raise Refused(f'Unexpected kind of entry in the root file system: {member.name}')
    if sums:
        raise Refused(f'{len(sums)} files of the MD5 list are missing, first {next(iter(sums))}')
    for target, name in links:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(name)
    for target, mode in reversed(folders):
        target.chmod(mode & 0o7777)
    return count


def unpack(up, out):
    """OUT/firmware, made once for an update."""
    with zipfile.ZipFile(up) as archive:
        found = members(archive)
        identity = {info.filename: [info.file_size, f'{info.CRC:08x}'] for info in found}
        target, state = out / 'firmware', out / 'firmware' / 'firmware.json'
        if target.exists():
            if not state.is_file() or json.loads(state.read_text())['members'] != identity:
                raise Refused(f'{target} is not complete or is from another update. Choose another --out.')
            return target, json.loads(state.read_text())
        say('Reading the update ...')
        temporary = out / 'firmware.partial'
        if temporary.exists():
            raise Refused(f'{temporary} was left by a run that stopped. Remove it or choose another --out.')
        with undo(temporary):
            temporary.mkdir(parents=True)
            tool(sys.executable, HERE / 'unpack-boot.py', up, '--out', temporary / 'boot')
            # Two gzip layers: the update's and the archive's own, which stays.
            with archive.open(ROOT) as packed, gzip.open(packed) as inner, (temporary / 'rootfs.tar.gz').open('wb') as handle:
                shutil.copyfileobj(inner, handle, 1 << 20)
            with archive.open(SUMS) as packed, gzip.open(packed) as inner:
                lines = inner.read(16 << 20).decode('utf-8').splitlines()
            sums = {str(PurePosixPath(line[34:])): line[:32] for line in lines if line}
            with tarfile.open(temporary / 'rootfs.tar.gz') as tar:
                count = extract(tar, sums, temporary / 'rootfs')
            text = (temporary / 'rootfs/jci/version.ini').read_text(errors='replace')
            label = {key: value for key, value in re.findall(r'^(JCI_SW_\w+)="([^"]*)"', text, re.M)}
            result = {'update': up.name, 'version': label.get('JCI_SW_VER', '?') + label.get('JCI_SW_VER_PATCH', ''),
                      'files_checked': count, 'members': identity}
            (temporary / 'firmware.json').write_text(json.dumps(result, indent=2) + '\n')
    temporary.rename(target)
    return target, result


def build(firmware, out):
    """OUT/lab-DIGEST, made once for a firmware and the lab's own files."""
    digest = hashlib.sha256((firmware / 'firmware.json').read_bytes())
    for name in INPUTS:
        digest.update((HERE.parent / name).read_bytes())
    target = out / f'lab-{digest.hexdigest()[:12]}'
    if (target / 'ready').is_file():
        return target
    if target.exists():
        raise Refused(f'{target} was left by a run that stopped. Remove it or choose another --out.')
    say('Building the lab image ...')
    drivers = out / (target.name + '-drivers')
    if drivers.exists():
        raise Refused(f'{drivers} was left by a run that stopped. Remove it or choose another --out.')
    with undo(target, drivers):
        tool(sys.executable, HERE / 'prepare-galcore-trace.py', '--firmware-root', firmware / 'rootfs',
             '--initramfs', firmware / 'boot/initramfs', '--out', drivers)
        tool(sys.executable, HERE / 'prepare-compositor-lab.py', '--firmware-root', firmware / 'rootfs',
             '--initrd', drivers / 'initramfs.gz', '--out', target)
        # The update's owners in place of the user who unpacked it.
        tool(sys.executable, HERE / 'restore-image-metadata.py', '--tar', firmware / 'rootfs.tar.gz',
             '--image', target / 'rootfs.ext2', '--work-dir', target / 'metadata')
    (target / 'ready').touch()
    return target


def png(source, level=6):
    """The PNG of a screendump, which is removed; None if it is not a whole picture."""
    pixels = read_dump(source)
    return encode_png(pixels, level) if pixels else None


def read_dump(source):
    pixels = compositor.picture(source)
    source.unlink(missing_ok=True)
    return pixels


def encode_png(pixels, level):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\0' + pixels[y * 2400:(y + 1) * 2400] for y in range(480))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>2I5B', 800, 480, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(rows, level)) + chunk(b'IEND', b''))


class Guest:
    def __init__(self, args, folder, words='', extra=()):
        self.folder, self.serial = folder, folder / 'serial'
        link = f'socket,id=console,path={folder / "console"},server=on,wait=off,logfile={self.serial}'
        command = compositor.qemu_command(args, folder, ' cmuemu.home' + words,
                                          ['-chardev', link, '-serial', 'chardev:console', *extra],
                                          compositor.OPTIONS + ['cmu-vpu-probe,value=on'] + compositor.RASTER)
        self.log = (folder / 'device').open('wb')
        env = os.environ.copy()
        if env.get('CMU_GL') == '1':
            env.setdefault('EGL_PLATFORM', 'surfaceless')
            if Path('/dev/dxg').exists():
                env.setdefault('MESA_LOADER_DRIVER_OVERRIDE', 'd3d12')
                env.setdefault('GALLIUM_DRIVER', 'd3d12')
                env.setdefault('MESA_D3D12_DEFAULT_ADAPTER_NAME', 'NVIDIA')
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log, env=env)
        self.console = socket.socket(socket.AF_UNIX)
        self.monitor, self.stop = threading.Lock(), threading.Event()
        self.serial_ready = threading.Event()
        self.last_frame = None

    def text(self):
        return self.serial.read_text(errors='replace') if self.serial.exists() else ''

    def wait(self, marks, limit, count=1):
        """The first of MARKS seen COUNT times; None if the guest ends or the time is over."""
        end = time.monotonic() + limit
        while time.monotonic() < end and self.process.poll() is None and not self.stop.is_set():
            text = self.text()
            for mark in marks:
                if text.count(mark) >= count:
                    return mark
            time.sleep(.2)
        return None

    def connect(self):
        end = time.monotonic() + 10
        while not (self.folder / 'console').exists():
            if self.process.poll() is not None or time.monotonic() > end:
                raise Refused('QEMU did not start:\n' + (self.folder / 'device').read_text(errors='replace')[-1500:])
            time.sleep(.1)
        self.console.connect(str(self.folder / 'console'))
        threading.Thread(target=self.drain, daemon=True).start()

    def drain(self):
        """Empty the console socket until QEMU ends: it stops when some 280 characters wait. The log file keeps the text."""
        try:
            while self.console.recv(65536):
                self.serial_ready.set()
        except OSError:
            pass

    def grab(self, level=6):
        """The screen now as PNG, or None while there is no picture."""
        raw = self.folder / 'grab.ppm'
        with self.monitor:
            try:
                compositor.screendump(self.folder / 'qmp', raw)
            except (OSError, ValueError, RuntimeError):
                return None
            pixels = read_dump(raw)
            if not pixels:
                return None
            # The live view polls even while the compositor is idle. Keep one
            # exact frame per guest and respect the caller's compression level.
            if self.last_frame is not None:
                previous, quality, image = self.last_frame
                if level == quality and pixels == previous:
                    return image
            image = encode_png(pixels, level)
            self.last_frame = pixels, level, image
            return image

    def shot(self, name):
        picture, target = self.grab(), self.folder / (name + '.png')
        if picture:
            target.write_bytes(picture)
        return target if picture else None

    def close(self):
        self.process.terminate()
        self.process.wait()
        self.console.close()
        self.log.close()


def keys(guest):
    say('Keys: ' + ' '.join(KEYS) + '. Also: quit. The newest picture is ' + str(guest.folder / 'screen.png'))
    done = 0
    for line in sys.stdin:
        for word in line.split():
            if word == 'quit':
                return
            if word not in KEYS:
                say(f'Unknown key {word}')
                continue
            done += 1
            guest.console.sendall(f'{KEYS[word]}\n'.encode())
            if not guest.wait(['CMUEMU_KEY_DONE'], 60, done):
                raise Refused('The guest does not answer any more')
            say(f'{word}: ' + re.findall(r'CMUEMU_KEY_DONE (\S*)', guest.text())[-1])
            guest.shot('screen')


def live(guest, view):
    """Until the page asks to stop, the page is closed or the guest ends."""
    say('Ready. Stop with the button on the page or Ctrl+C here.')
    view.set_state('ready')
    while not guest.stop.wait(.2):
        if guest.process.poll() is not None:
            raise Refused(f'The guest ended by itself. See {guest.folder}')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--up', type=Path, required=True, help='Firmware update file')
    parser.add_argument('--out', type=Path, required=True, help='Work folder; used again by later runs')
    parser.add_argument('--qemu', type=Path, default=Path(os.environ.get('CMU_QEMU_BUILD', HERE.parent / 'local/qemu-build')) /
                        'qemu-system-arm')
    how = parser.add_mutually_exclusive_group()
    how.add_argument('--window', action='store_true', help='Show the live screen in a browser window')
    how.add_argument('--keys', action='store_true', help='Keep the guest on and read key names from the terminal')
    parser.add_argument('--port', type=int, default=8795, help='Local port of the window')
    parser.add_argument('--no-browser', action='store_true', help='Only print the address of the window')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--timeout', type=float, default=300, help='Seconds to reach Home')
    args = parser.parse_args()
    try:
        if not zipfile.is_zipfile(args.up):
            raise Refused(f'{args.up} is not a firmware update file')
        if not args.prepare_only and not args.qemu.is_file():
            raise Refused(f'No QEMU at {args.qemu}. Run scripts/build-qemu.sh or give --qemu.')
        for name in ('mke2fs', 'debugfs', 'arm-linux-gnueabi-gcc'):
            if not shutil.which(name, path=os.environ['PATH'] + ':/sbin:/usr/sbin'):
                raise Refused(f'{name} is not installed')
        out = args.out.resolve()
        out.mkdir(parents=True, exist_ok=True)
        probe = out / '.probe'
        probe.touch()
        probe.chmod(0o751)
        kept = probe.stat().st_mode & 0o777 == 0o751
        probe.unlink()
        if not kept:
            raise Refused(f'{out} does not keep file permissions. Choose a folder on a Linux file system.')
        firmware, state = unpack(args.up, out)
        say(f'Firmware {state["version"]}: {state["files_checked"]} files match the MD5 list of the update')
        if state['version'] != TESTED:
            say(f'Warning: the models were only checked with {TESTED}')
        args.lab, args.kernel = build(firmware, out), firmware / 'boot/zImage'
        args.vip = ('tuner',)       # made-up radio stations, docs/RADIO.md
        if args.prepare_only:
            return 0
        number = 1
        while (out / f'run-{number}').exists():
            number += 1
        args.out = out / f'run-{number}'
        compositor.prepare(args)
        say('Starting the guest; Home takes two to three minutes ...')
        words = ' cmuemu.live' if args.window else ' cmuemu.keys' if args.keys else ' cmuemu.first'
        started, guest, view = time.monotonic(), Guest(args, args.out, words), None
        try:
            guest.connect()
            if args.window:
                view = window.Window(args.port, lambda: guest.grab(1), lambda line: guest.console.sendall(line.encode()))
                guest.stop = view.stop
                opened = not args.no_browser and view.open()
                say(('Window opened: ' if opened else 'Open this address in a browser: ') + view.url)
            mark = guest.wait(['CMUEMU_LAB_SHOT', 'CMUEMU_CONTEXT_MISSING'], args.timeout)
            if guest.stop.is_set():
                say('Stopped before Home')
                return 0
            picture = guest.shot('home') if guest.process.poll() is None else None
            if mark != 'CMUEMU_LAB_SHOT' or not picture:
                raise Refused(f'Home did not appear. See {args.out}')
            say(f'Home after {time.monotonic() - started:.0f} s: {picture}')
            guest.console.sendall(b'\n')
            if args.window:
                live(guest, view)
            if args.keys:
                keys(guest)
        finally:
            if view:
                view.close()
            guest.close()
    except (Refused, OSError, EOFError, ValueError, zlib.error, zipfile.BadZipFile, tarfile.TarError) as reason:
        say(f'STOPPED: {reason}')
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
