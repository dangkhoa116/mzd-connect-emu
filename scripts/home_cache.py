"""Disposable Desk sessions from a matched, local idle-Home checkpoint."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time


def fingerprint(args):
    digest = hashlib.sha256()
    for path in (args.qemu, args.kernel, args.lab / 'initramfs.gz'):
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1024 * 1024), b''):
                digest.update(block)
    root = (args.lab / 'rootfs.ext2').stat()
    flags = [os.getenv(k) for k in ('CMU_MTTCG', 'CMU_TCG_LOOKUP', 'CMU_TCG_IO', 'CMU_TCG_LAZY')]
    return json.dumps([1, args.lab.name, root.st_size, root.st_mtime_ns, digest.hexdigest(), flags])


def copy_card(source, dest):
    # Preserve holes on ext4 and never link a writable session to the master.
    result = subprocess.run(['cp', '--reflink=auto', '--sparse=always', '--', source, dest])
    if result.returncode:
        raise RuntimeError('Cannot copy the Home card')


def migrate(car, path, incoming):
    car.ask('migrate-incoming' if incoming else 'migrate', uri='file:' + str(path))
    end = time.monotonic() + 90
    while time.monotonic() < end:
        status = car.ask('query-migrate')
        if status.get('status') == 'completed':
            return
        if status.get('status') in ('failed', 'cancelled'):
            raise RuntimeError(status.get('error-desc', 'Home checkpoint failed'))
        time.sleep(.1)
    raise RuntimeError('Home checkpoint timed out')


class HomeCache:
    def __init__(self, folder, args):
        self.folder = folder
        self.home = folder / 'home'
        self.key = fingerprint(args)

    def prepare(self, card, fresh):
        if self.home.is_dir():
            if (not fresh and (self.home / 'key').is_file() and
                    (self.home / 'key').read_text() == self.key and
                    all((self.home / name).is_file() for name in ('card.img', 'state'))):
                copy_card(self.home / 'card.img', card)
                return True
            shutil.rmtree(self.home)
        return False

    def save(self, car, card):
        if car.shell('sync')[0]:
            raise RuntimeError('Could not sync the Home card')
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            stage = Path(tmp)
            car.ask('stop')
            try:
                migrate(car, stage / 'state', False)
                copy_card(card, stage / 'card.img')
            finally:
                car.ask('cont')
            (stage / 'key').write_text(self.key)
            stage.rename(self.home)

    def restore(self, car):
        try:
            migrate(car, self.home / 'state', True)
            if not car.ask('query-status')['running']:
                car.ask('cont')
            car.shell('true', 10)
        except Exception:
            # An interrupted or incompatible restore must not loop on Start.
            (self.home / 'key').unlink(missing_ok=True)
            raise
