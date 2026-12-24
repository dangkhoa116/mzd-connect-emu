"""Build an offline MBR/FAT32 USB disk from an existing kit ZIP, without running it."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import struct
import subprocess
import tempfile
import zipfile


def build(source, output, size_mib=256):
    source, output = Path(source).resolve(strict=True), Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise ValueError('Choose a new USB image; existing media is never overwritten')
    if not 64 <= size_mib <= 4096:
        raise ValueError('USB size must be 64..4096 MiB')
    with zipfile.ZipFile(source) as archive, tempfile.TemporaryDirectory(prefix='cmu-usb-kit-') as temporary:
        stage = Path(temporary)
        seen, members, total = set(), [], 0
        for entry in archive.infolist():
            name = entry.filename
            path = PurePosixPath(name)
            if (path.is_absolute() or '..' in path.parts or '\\' in name or
                any(c in name for c in '\r\n\0') or not path.parts or
                stat.S_ISLNK(entry.external_attr >> 16)):
                raise ValueError('Unsafe kit ZIP entry')
            key = str(path).casefold()
            if key in seen:
                raise ValueError('Duplicate case-insensitive FAT32 path')
            seen.add(key)
            if entry.is_dir():
                (stage / str(path)).mkdir(parents=True, exist_ok=True)
                continue
            total += entry.file_size
            if entry.file_size > 256*1024**2 or total > (size_mib-16)*1024**2:
                raise ValueError('Kit exceeds bounded USB capacity')
            data = archive.read(entry)  # Includes ZIP CRC validation.
            dest = stage / str(path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            members.append({'path': str(path), 'bytes': len(data),
                            'sha256': hashlib.sha256(data).hexdigest()})
        if not members:
            raise ValueError('Kit ZIP has no files')
        output.parent.mkdir(parents=True, exist_ok=True)
        sectors = size_mib*2048
        with output.open('xb') as stream:
            stream.truncate(size_mib*1024**2)
            mbr = bytearray(512)
            # One FAT32 LBA partition beginning at1MiB: guest sees sda1.
            mbr[446:462] = struct.pack('<B3sB3sII', 0, b'\xfe\xff\xff', 0x0c,
                                       b'\xfe\xff\xff', 2048, sectors-2048)
            mbr[510:512] = b'\x55\xaa'
            stream.write(mbr)
        subprocess.run(['mkfs.fat', '-F', '32', '-n', 'MZD', '--offset', '2048',
                        str(output), str((sectors-2048)//2)], check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        disk = str(output) + '@@1048576'
        for path in sorted(stage.rglob('*'), key=lambda p: (len(p.parts), str(p))):
            relative = path.relative_to(stage).as_posix()
            if path.is_dir():
                subprocess.run(['mmd', '-i', disk, '::/' + relative], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            else:
                subprocess.run(['mcopy', '-i', disk, str(path), '::/' + relative], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        # Read every copied file back through FAT, including TouchTune's
        # special filename. No shell interpretation or installer execution.
        with tempfile.TemporaryDirectory(prefix='cmu-usb-readback-') as verify:
            # mtools treats brackets in TouchTune's literal filename as glob
            # syntax. Copy the complete filesystem out, then use literal host
            # paths for verification; never evaluate any filename as shell.
            subprocess.run(['mcopy', '-s', '-i', disk, '::/*', verify + '/'], check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            actual_files = {p.relative_to(verify).as_posix() for p in Path(verify).rglob('*') if p.is_file()}
            if actual_files != {row['path'] for row in members}:
                raise ValueError('FAT32 filenames differ from source kit')
            for row in members:
                data = (Path(verify) / row['path']).read_bytes()
                if hashlib.sha256(data).hexdigest() != row['sha256']:
                    raise ValueError('FAT32 readback differs from source kit')
    with source.open('rb') as stream:
        kit_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    with output.open('rb') as stream:
        image_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    report = {'kit_sha256': kit_hash, 'image_sha256': image_hash, 'size_mib': size_mib,
              'partition_start_sector': 2048, 'partition_type': 'FAT32 LBA',
              'label': 'MZD', 'file_count': len(members), 'files': members,
              'all_files_read_back_exactly': True, 'installer_executed': False}
    output.with_suffix(output.suffix + '.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--size-mib', type=int, default=256)
    args = parser.parse_args()
    try:
        result = build(args.kit, args.out, args.size_mib)
    except (ValueError, OSError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    print(json.dumps({k: v for k, v in result.items() if k != 'files'}, indent=2))
