"""Read-only inventory of stopped native state disks using an explicit path spec.

Produces hashes/modes/marker counts, never file contents or credentials.
Requires POSIX flock, debugfs, qemu-img and an existing StateDisks directory.
"""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import zipfile


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def audit(state, spec, kit=None):
    state = state.resolve(strict=True)
    required = ('state.lock','state.json','root.qcow2','persistent.ext2')
    if any(not (state/name).is_file() for name in required):
        raise ValueError('Choose a complete existing installed-state directory')
    entries = json.loads(spec.read_text())
    if not isinstance(entries, list) or not 1 <= len(entries) <= 64:
        raise ValueError('Spec must contain 1..64 explicit file records')
    for row in entries:
        path = row['path']
        if (row['disk'] not in ('root','data') or not re.fullmatch(r'/[A-Za-z0-9_./-]+', path)
                or '..' in PurePosixPath(path).parts):
            raise ValueError('Unsafe disk/path in audit spec')
    with (state/'state.lock').open('rb') as lock, tempfile.TemporaryDirectory(prefix='cmu-usb-audit-') as temp:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        binding = json.loads((state/'state.json').read_text())
        base = Path(binding['base_root'])
        if binding.get('base_format') != 'raw' or sha(base) != binding['base_root_sha256']:
            raise ValueError('Installed state base binding has changed')
        info = json.loads(subprocess.check_output(['qemu-img','info','--output=json',str(state/'root.qcow2')]))
        if info.get('format') != 'qcow2' or info.get('full-backing-filename') != str(base):
            raise ValueError('Unexpected root backing chain')
        temp = Path(temp)
        root = temp/'root.raw'
        if any(row['disk'] == 'root' for row in entries):
            subprocess.run(['qemu-img','convert','-O','raw',str(state/'root.qcow2'),str(root)],check=True)
        result = []
        archive = zipfile.ZipFile(kit) if kit else None
        try:
            for i, entry in enumerate(entries):
                disk = root if entry['disk'] == 'root' else state/'persistent.ext2'
                stat = subprocess.run(['debugfs','-R','stat '+entry['path'],str(disk)],
                                      check=True,capture_output=True).stdout.decode(errors='replace')
                row = {'disk':entry['disk'],'path':entry['path'],'exists':stat.startswith('Inode:')}
                if row['exists']:
                    row['mode'] = re.search(r'Mode:\s+(0[0-7]+)',stat)[1]
                    row['type'] = re.search(r'Type:\s+(.*?)\s+Mode:',stat)[1]
                    if row['type'] == 'regular':
                        size = int(re.search(r'\bSize:\s+(\d+)',stat)[1])
                        row['bytes'] = size
                        if size > 64*1024**2:
                            row['hash_skipped'] = 'File exceeds 64 MiB audit bound'
                        else:
                            target = temp/('file-'+str(i))
                            subprocess.run(['debugfs','-R',f'dump {entry["path"]} {target}',str(disk)],
                                           check=True,capture_output=True)
                            row['sha256'] = sha(target)
                            if 'marker' in entry:
                                row['marker_count'] = target.read_bytes().count(entry['marker'].encode())
                            if 'kit_member' in entry and archive:
                                payload = archive.getinfo(entry['kit_member'])
                                if payload.file_size > 64*1024**2:
                                    raise ValueError('Kit member exceeds audit bound')
                                expected = hashlib.sha256(archive.read(payload)).hexdigest()
                                row['kit_sha256'] = expected
                                row['matches_kit'] = row['sha256'] == expected
                result.append(row)
        finally:
            if archive: archive.close()
        return {'state_directory':str(state),'base_binding_verified':True,'exclusive_state_lock':True,
                'scope':'Stopped-disk file inventory, not UI or reboot proof','files':result}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',type=Path,required=True)
    parser.add_argument('--spec',type=Path,required=True)
    parser.add_argument('--kit',type=Path)
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    if args.out.exists(): parser.error('Choose a fresh audit output')
    report = audit(args.state_dir,args.spec,args.kit)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'report':str(args.out),'files':len(report['files'])}))
