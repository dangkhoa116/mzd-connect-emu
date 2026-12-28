"""Options for writable disks only. Keep QEMU's temporary overlays intact."""
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import sys
import tempfile


@lru_cache(maxsize=8)
def supports_uring(qemu, directory):
    # Check the actual build, kernel and filesystem before opening the car.
    try:
        with tempfile.NamedTemporaryFile(dir=directory) as disk:
            disk.truncate(1024 * 1024)
            drive = (f'file={disk.name.replace(",", ",,")},if=none,format=raw,'
                     'discard=unmap,detect-zeroes=unmap,aio=io_uring')
            result = subprocess.run([str(qemu), '-machine', 'none', '-nodefaults', '-display', 'none',
                                     '-S', '-qmp', 'stdio', '-drive', drive],
                                    input=b'{"execute":"qmp_capabilities"}\n{"execute":"quit"}\n',
                                    capture_output=True, timeout=5)
            if result.returncode == 0 and b'"return"' in result.stdout:
                return True
    except (OSError, subprocess.TimeoutExpired):
        pass
    print('QEMU io_uring unavailable for this disk, using threads', file=sys.stderr)
    return False


def writable_options(qemu, path):
    if os.environ.get('CMU_FAST_DISK') != '1':
        return ''
    aio = 'io_uring' if supports_uring(str(qemu), Path(path).resolve().parent) else 'threads'
    return f',discard=unmap,detect-zeroes=unmap,aio={aio}'
