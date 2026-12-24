#!/usr/bin/env python3
"""Build the SD root image and the initramfs that start the original compositor and browser.

Linux host only (mke2fs 1.43 or later, ARM GCC). All firmware bytes come from
the caller's root and stay in the private output directory.
"""
import argparse
import gzip
import importlib.util
import json
from pathlib import Path
import struct
import subprocess
import xml.etree.ElementTree as ET
import zlib

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('libgal_prepare', HERE / 'prepare-libgal-probe.py')
gal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gal)
MODULES = {'mmc_core': 'drivers/mmc/core', 'sdhci': 'drivers/mmc/host', 'sdhci-platform': 'drivers/mmc/host',
           'mmc_block': 'drivers/mmc/card', 'ext2': 'fs/ext2'}
# The original services kept in the Home lab. The others are left out.
SERVICES = ['settings', 'jciBLMSettings', 'jciDbapi', 'jciAppsdk', 'system_mazda_my14', 'jciVBS', 'jciMMUI',
            'tranlogo', 'quicktranlogo', 'exitlogo', 'audio_config', 'audio_start', 'xsesvc2dbus_service',
            'xsesvc2dbus_tau', 'audio_control', 'audio_amplifier', 'audio_manager',
            'stage_1', 'stage_2', 'stage_3', 'stage_gap2', 'jciaudiosettings', 'jciTime', 'jciBLMTIME', 'jciTds',
            'jciRadio', 'jciauxin', 'jciCD', 'jciVwm', 'jciEem', 'jciDriverid', 'jciblmVdt', 'jciIdm', 'devices',
            'jciNativegui', 'jciBUCPSA', 'devicemanager', 'jciUSBMGR', 'jciUSBMS', 'jciUSBM', 'jciLDS', 'jcinavi',
            'jciRM', 'jciDAB', 'jciVideoctrl']
# Started by hand in the video guest: it opens the camera at once, and none is modelled.
MANUAL = ['jciVideoctrl']
# Phone, hands-free, phone book, music and messages, for a guest with a Bluetooth stand-in.
BLUETOOTH = ['stage_bt', 'dmserver', 'bds', 'dsp', 'jciAudioPlayer', 'jciBTHF', 'jciPA', 'jciBCA', 'natp', 'jciTTSPlayer', 'pbs',
             'jciPB', 'jciBTMUSIC', 'gracenote_server', 'jciMSGS', 'jciMSG']
# Four 16x16 squares; repeated in check-compositor.py.
TILE = [[(0x30, 0x60, 0x90), (0xf0, 0xd0, 0x10)], [(0x10, 0x90, 0x50), (0xa0, 0x20, 0xc0)]]


def background():
    rows = b''.join(b'\0' + b''.join(bytes(TILE[y // 16][x // 16]) for x in range(32)) for y in range(32))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>2I5B', 32, 32, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


def service_profile(stock, more=()):
    """The caller's own sm.conf, reduced to SERVICES. Runs only inside the lab guest."""
    wanted = [*SERVICES, *more]
    tree = ET.fromstring(stock)
    tree.find('sm_server').set('watchdog_enable', 'false')
    tree.remove(tree.find('reports'))
    services = tree.find('services')
    names = [service.get('name') for service in services]
    if set(wanted) - set(names):
        raise ValueError('Services missing from sm.conf: ' + ', '.join(sorted(set(wanted) - set(names))))
    for service in list(services):
        if service.get('name') not in wanted:
            services.remove(service)
            continue
        for child in list(service):
            if child.get('value') not in wanted:
                service.remove(child)
        service.set('reset_board', 'no')
        service.set('retry_count', '0')
        service.set('affinity_mask', '0x01')
        if service.get('name') in MANUAL:
            service.set('autorun', 'no')
        if service.get('name') == 'jciMMUI':
            service.set('start_timeout', '120000')
    return ET.tostring(tree, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--firmware-root', type=Path, required=True, help='Extraction with its symbolic links')
    parser.add_argument('--initrd', type=Path, required=True, help='Prepared galcore diagnostic initramfs')
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cc', default='arm-linux-gnueabi-gcc')
    args = parser.parse_args()
    if args.out.exists():
        parser.error('Select a fresh output directory')
    root = args.firmware_root.resolve(strict=True)
    if not (root / 'usr/lib/libwayland-client.so.0').is_symlink():
        parser.error('The firmware extraction lost its symbolic links')
    args.out.mkdir(parents=True)
    devices, keys, limits, image = (args.out / name for name in ('input-devices', 'agent-input', 'car-limits', 'rootfs.ext2'))
    for target in (devices, keys, limits):
        subprocess.run([args.cc, '-static', '-Wall', '-Wextra', '-Werror', '-O2', '-march=armv7-a',
                        str(HERE.parent / 'src' / (target.name + '.c')), '-o', str(target)], check=True)
    # Against the car's own C library: they load the car's libraries.
    screen, guide = args.out / 'carplay-screen', args.out / 'hud-guide'
    crt = [subprocess.check_output([args.cc, '-print-file-name=' + n], text=True).strip()
           for n in ('crt1.o', 'crti.o', 'crtn.o')]
    for target, source in (screen, 'carplay-screen.c'), (guide, 'lab-hud-guide.c'):
        subprocess.run([args.cc, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O1', '-marm', '-march=armv7-a',
                        '-mfloat-abi=softfp', '-mfpu=vfpv3-d16', '-U_TIME_BITS', '-U_FILE_OFFSET_BITS',
                        '-fno-stack-protector', '-fno-builtin', '-nostdlib', '-rdynamic', '-no-pie', '-fno-pie', '-Wl,--hash-style=both',
                        '-Wl,--dynamic-linker=/lib/ld-linux.so.3', '-Wl,-rpath-link,' + str(root / 'lib'), crt[0], crt[1],
                        str(HERE.parent / 'src' / source),
                        *(str(root / 'lib' / n) for n in ('libdl.so.2', 'libpthread.so.0', 'librt.so.1', 'libc.so.6')),
                        '-lgcc', crt[2], '-o', str(target)], check=True)
    with image.open('wb') as handle:
        handle.truncate(1 << 30)
    # Old ext2 driver: 128-byte inodes and no newer features.
    subprocess.run(['mke2fs', '-q', '-F', '-t', 'ext2', '-b', '4096', '-I', '128', '-O',
                    'filetype,sparse_super,large_file', '-E', 'root_owner=0:0', '-d', str(root), str(image)], check=True)

    def text(name):
        return (HERE.parent / 'examples' / name).read_bytes().replace(b'\r\n', b'\n')
    payloads = {f'emu-{name}.ko': (root / 'lib/modules/3.0.35/kernel' / folder / (name + '.ko')).read_bytes()
                for name, folder in MODULES.items()}
    payloads.update({'emu-comp-init': text('compositor-init.sh'), 'emu-lab-run.sh': text('compositor-run.sh'),
                     'emu-lab-page.html': text('compositor-page.html'), 'emu-lab-background.png': background(),
                     'emu-lab-input-devices': devices.read_bytes(), 'emu-lab-home-run.sh': text('home-run.sh'),
                     'emu-lab-film.sh': text('home-film.sh'), 'emu-lab-video-run.sh': text('video-run.sh'),
                     'emu-lab-video-page.js': text('video-page.js'), 'emu-lab-agent-input': keys.read_bytes(),
                     'emu-lab-car-limits': limits.read_bytes(),
                     'emu-lab-carplay-run.sh': text('carplay-run.sh'), 'emu-lab-carplay-screen': screen.read_bytes(),
                     'emu-lab-hud-guide': guide.read_bytes(),
                     **{f'emu-lab-{name}.h264': (HERE.parent / 'tests/fixtures/h264' / (name + '.h264')).read_bytes()
                        for name in ('film', 'motion')},
                     'emu-lab-sm.conf': service_profile((root / 'jci/sm/sm.conf').read_bytes()),
                     # Add-ons start from the script of this service.
                     'emu-lab-sm-addon.conf': service_profile((root / 'jci/sm/sm.conf').read_bytes(), ['stage_wifi', 'NNG']),
                     'emu-lab-sm-bluetooth.conf': service_profile((root / 'jci/sm/sm.conf').read_bytes(),
                                                                  ['stage_wifi', 'NNG', *BLUETOOTH])})
    raw, original, entries, trailer = gal.prep.load_archive(args.initrd)
    present = {str(r['name']) for r in entries}
    if 'emu-galcore.ko' not in present or present & set(payloads):
        parser.error('Use the prepared galcore diagnostic initramfs, without this lab in it')
    inode = max(r['inode'] for r in entries)
    extra = b''.join(gal.prep.new_entry(name, blob, inode + i, 0o755)
                     for i, (name, blob) in enumerate(payloads.items(), 1))
    ram = gzip.compress(original[:trailer] + extra + original[trailer:], 5, mtime=0)
    (args.out / 'initramfs.gz').write_bytes(ram)
    (args.out / 'manifest.json').write_text(json.dumps(
        {'scope': 'Original root file system, compositor and browser; no replacement driver',
         'base_initrd_sha256': gal.prep.sha(raw), 'initrd_sha256': gal.prep.sha(ram),
         'opera_sha256': gal.prep.sha((root / 'jci/opera/opera').read_bytes()),
         'winston_sha256': gal.prep.sha((root / 'usr/bin/winston').read_bytes()),
         'appended': list(payloads)}, indent=2) + '\n')
    print(args.out)


if __name__ == '__main__':
    main()
