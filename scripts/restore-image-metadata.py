"""Restore original tar ownership/permissions inside an offline ext2 image."""
import argparse
import stat
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--tar', type=Path, required=True)
parser.add_argument('--image', type=Path, required=True, help='Offline disposable image; never modify a running VM backing image')
parser.add_argument('--debugfs', default='debugfs')
parser.add_argument('--work-dir', type=Path, default=Path('local/metadata'))
args = parser.parse_args()
if not args.image.is_file():
    parser.error('Image must be a regular local file')
args.work_dir.mkdir(parents=True, exist_ok=True)
commands = []
with tarfile.open(args.tar) as archive:
    for member in archive:
        name = member.name
        while name.startswith('./'):
            name = name[2:]
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or any(c in name for c in '\r\n\0'):
            raise ValueError('Unsafe archive member name')
        kind = (stat.S_IFDIR if member.isdir() else stat.S_IFLNK if member.issym() else
                stat.S_IFREG if member.isfile() or member.islnk() else None)
        if kind is None:
            continue
        guest = '/' + name if name not in ('', '.') else '/'
        quoted = '"' + guest.replace('\\', '\\\\').replace('"', '\\"') + '"'
        commands += [f'sif {quoted} uid {member.uid}', f'sif {quoted} gid {member.gid}',
                     f'sif {quoted} mode 0{kind | (member.mode & 0o7777):o}']
batch = args.work_dir / 'debugfs-metadata.txt'
batch.write_text('\n'.join(commands) + '\n')
with (args.work_dir / 'debugfs.log').open('w') as log:
    subprocess.run([args.debugfs, '-w', '-f', str(batch), str(args.image)],
                   check=True, stdout=log, stderr=subprocess.STDOUT)
log_text = (args.work_dir / 'debugfs.log').read_text(errors='replace')
if 'File not found' in log_text or 'Command not found' in log_text:
    raise RuntimeError('Metadata restoration incomplete; inspect debugfs.log')
print('Restored uid/gid/mode for', len(commands) // 3, 'archive entries inside image only')
