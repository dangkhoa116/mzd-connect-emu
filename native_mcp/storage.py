"""Opt-in persistent disks for an isolated CMU guest; base images stay untouched."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class StateDisks:
    """Hold an exclusive session lock until QEMU has released these disks."""
    def __init__(self, directory, base, qemu_img='qemu-img', mke2fs='mke2fs'):
        import fcntl
        self.directory = Path(directory).resolve()
        self.base = Path(base).resolve(strict=True)
        if not self.base.is_file():
            raise ValueError('Persistent root backing must be a regular raw image')
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = (self.directory / 'state.lock').open('a+b')
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.root = self.directory / 'root.qcow2'
            self.data = self.directory / 'persistent.ext2'
            manifest = self.directory / 'state.json'
            binding = {'version': 1, 'base_root': str(self.base),
                       'base_root_sha256': sha256(self.base), 'base_format': 'raw'}
            if manifest.exists():
                if json.loads(manifest.read_text()) != binding:
                    raise ValueError('Persistent state belongs to a different base image')
                if not self.root.is_file() or not self.data.is_file():
                    raise ValueError('Persistent state is incomplete; preserve it for recovery')
                info = json.loads(subprocess.check_output(
                    [qemu_img, 'info', '--output=json', str(self.root)], text=True))
                if (info.get('format') != 'qcow2' or
                    info.get('full-backing-filename') != str(self.base) or
                    info.get('backing-filename-format') != 'raw'):
                    raise ValueError('Unexpected persistent root backing chain')
            else:
                if set(p.name for p in self.directory.iterdir()) != {'state.lock'}:
                    raise ValueError('State directory contains unknown or incomplete files')
                subprocess.run([qemu_img, 'create', '-f', 'qcow2', '-F', 'raw',
                                '-b', str(self.base), str(self.root)], check=True,
                               stdout=subprocess.DEVNULL)
                with self.data.open('xb') as stream:
                    stream.truncate(256 * 1024 * 1024)
                with tempfile.TemporaryDirectory(prefix='cmu-state-') as temp:
                    stage = Path(temp)
                    (stage / 'data').mkdir()
                    (stage / 'data_persist').mkdir()
                    subprocess.run([mke2fs, '-q', '-F', '-t', 'ext2', '-b', '4096',
                                    '-L', 'CMUSTATE', '-O', 'filetype,sparse_super,large_file',
                                    '-d', str(stage), str(self.data)], check=True)
                manifest.write_text(json.dumps(binding, indent=2) + '\n')
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.lock and not self.lock.closed:
            self.lock.close()


def update_flash(directory):
    """Blank CFI NOR banks for virt; names/layout are a declared guest adapter."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / 'flash.json'
    expected = {'version': 2, 'banks': [1], 'bank_bytes': 64*1024*1024,
                'layout': '0.flash:64m(boot-reserved)ro,512k(update),256k(boot-select),-(unused)'}
    banks = [directory / 'nor1.raw']
    if manifest.exists():
        if json.loads(manifest.read_text()) != expected:
            raise ValueError('Unexpected update flash layout')
        if any(not p.is_file() or p.is_symlink() or p.stat().st_size != expected['bank_bytes'] for p in banks):
            raise ValueError('Update flash banks are incomplete')
    else:
        if any(directory.iterdir()):
            raise ValueError('Update flash directory has unknown or incomplete files')
        erased = b'\xff' * (1024*1024)
        for path in banks:
            with path.open('xb') as stream:
                for _ in range(64): stream.write(erased)
        manifest.write_text(json.dumps(expected, indent=2)+'\n')
    return banks
