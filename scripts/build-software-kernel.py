"""Build a minimal ARM virt kernel with the original userspace's 2 GiB boundary."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

repo = Path(__file__).resolve().parents[1]
source_hash = '78cb82f50374e337d973c32ebf60d16e162589e45032db30f7a0d5295272de5e'
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--source-archive', type=Path, required=True)
p.add_argument('--source-tree', type=Path, help='Explicit reuse of an already extracted local tree')
p.add_argument('--build-tree', type=Path, help='Explicit reuse of a local build directory')
p.add_argument('--out', type=Path, required=True)
p.add_argument('--cc', default='arm-linux-gnueabi-gcc')
p.add_argument('--jobs', type=int, default=3)
p.add_argument('--power-management', action='store_true', help='Opt-in generic-kernel suspend/freezer and PL031 RTC wake; not original i.MX6 deep sleep')
args = p.parse_args()
if args.out.exists() or not 1 <= args.jobs <= 16:
    p.error('Use a fresh output directory and 1..16 build jobs')
with args.source_archive.open('rb') as stream:
    if hashlib.file_digest(stream, 'sha256').hexdigest() != source_hash:
        p.error('Linux source archive differs from pinned Debian 6.1.176-1')
args.out.mkdir(parents=True)
out = args.out.resolve()
source = args.source_tree.resolve() if args.source_tree else out / 'source'
build = args.build_tree.resolve() if args.build_tree else out / 'build'
if args.source_tree:
    if not (source / 'Makefile').is_file():
        p.error('Missing supplied source tree')
else:
    source.mkdir()
    subprocess.run(['tar', '-xJf', str(args.source_archive.resolve()), '-C', str(source),
                    '--strip-components=1'], check=True)
build.mkdir(parents=True, exist_ok=args.build_tree is not None)
cc = shutil.which(args.cc)
if not cc or not cc.endswith('gcc'):
    p.error('Use an available arm-linux-gnueabi-gcc compiler')
cc = str(Path(cc).absolute())
env = dict(os.environ, KBUILD_BUILD_USER='cmuemu', KBUILD_BUILD_HOST='lab',
           KBUILD_BUILD_TIMESTAMP='2026-10-20 00:00:00 UTC', KBUILD_BUILD_VERSION='1')
env['PATH'] = str(Path(cc).parent) + os.pathsep + env.get('PATH', '')
cmd = ['make', '-C', str(source), 'O=' + str(build), 'ARCH=arm',
       'CROSS_COMPILE=' + cc[:-3], 'CC=' + cc]
def run(extra):
    with (out / 'build.log').open('a') as log:
        subprocess.run(cmd + extra, env=env, check=True, stdout=log, stderr=subprocess.STDOUT)
fragment = repo / 'config/software-kernel.config'
if args.power_management:
    fragment = out / 'kernel-power.config'
    fragment.write_bytes((repo / 'config/software-kernel.config').read_bytes() + b'\n' +
                         (repo / 'config/software-power.config').read_bytes())
run(['KCONFIG_ALLCONFIG=' + str(fragment), 'allnoconfig'])
config = (build / '.config').read_text()
if args.power_management:
    for option in ('PM', 'SUSPEND', 'PM_SLEEP', 'RTC_CLASS', 'RTC_INTF_DEV', 'RTC_INTF_SYSFS', 'RTC_DRV_PL031'):
        if 'CONFIG_' + option + '=y\n' not in config:
            raise ValueError('Required power feature is absent: ' + option)
usb_builtin = ('USB_SUPPORT', 'USB', 'USB_PCI', 'USB_XHCI_HCD', 'USB_XHCI_PCI',
               'SCSI', 'BLK_DEV_SD', 'USB_STORAGE', 'FAT_FS', 'VFAT_FS',
               'NLS', 'NLS_CODEPAGE_437', 'NLS_ISO8859_1', 'NLS_UTF8',
               'PCI', 'PCI_MSI', 'PCI_HOST_GENERIC', 'MSDOS_PARTITION',
               'DEVTMPFS', 'DEVTMPFS_MOUNT')
for option in ('VMSPLIT_2G', 'ARCH_VIRT', 'VIRTIO_MMIO', 'VIRTIO_BLK', 'VIRTIO_CONSOLE', 'FILE_LOCKING',
               'INOTIFY_USER', 'INPUT_UINPUT', 'SND_PCM_TIMER', 'GPIO_SYSFS', 'THERMAL', 'EXT4_FS',
               'SYSVIPC', 'UNIX', 'INET', 'IPV6', 'SERIAL_AMBA_PL011_CONSOLE', 'BINFMT_SCRIPT', 'SPI',
               'MTD', 'MTD_CMDLINE_PARTS', 'MTD_CFI_INTELEXT', 'MTD_PHYSMAP_OF',
               'NET_CORE', 'VIRTIO_NET',
               *usb_builtin):
    if 'CONFIG_' + option + '=y\n' not in config:
        raise ValueError('Required kernel feature is absent: ' + option)
if 'CONFIG_PAGE_OFFSET=0x80000000\n' not in config:
    raise ValueError('Kernel does not have the required userspace boundary')
usb_defaults = {'FAT_DEFAULT_CODEPAGE': '437',
                'FAT_DEFAULT_IOCHARSET': '"iso8859-1"',
                'NLS_DEFAULT': '"iso8859-1"'}
for option, value in usb_defaults.items():
    if 'CONFIG_' + option + '=' + value + '\n' not in config:
        raise ValueError('Required FAT/NLS default is absent: ' + option)
run(['-j' + str(args.jobs), 'zImage', 'modules'])
# Check the completed build's builtin index as well as Kconfig's resolved
# values. USB insertion must work before any userspace module loader runs.
usb_builtin_objects = ('drivers/usb/core/usbcore.ko',
                       'drivers/usb/host/xhci-hcd.ko',
                       'drivers/usb/host/xhci-pci.ko',
                       'drivers/usb/storage/usb-storage.ko',
                       'drivers/scsi/scsi_mod.ko', 'drivers/scsi/sd_mod.ko',
                       'fs/fat/fat.ko', 'fs/fat/vfat.ko',
                       'fs/nls/nls_cp437.ko', 'fs/nls/nls_iso8859-1.ko',
                       'fs/nls/nls_utf8.ko')
builtin_index = {line.removeprefix('kernel/') for line in
                 (build / 'modules.builtin').read_text().splitlines()}
for name in usb_builtin_objects:
    if name not in builtin_index:
        raise ValueError('Required USB/FAT component was not built in: ' + name)
release = (build / 'include/config/kernel.release').read_text().strip()
package = out / 'package'
run(['INSTALL_MOD_PATH=' + str(package), 'DEPMOD=/bin/true', 'modules_install'])
(package / 'boot').mkdir(parents=True)
for source_file, name in ((build / 'arch/arm/boot/zImage', 'vmlinuz-'),
                          (build / '.config', 'config-'), (build / 'System.map', 'System.map-')):
    shutil.copyfile(source_file, package / 'boot' / (name + release))
def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()
report = {'release': release, 'package': str(package), 'build_tree': str(build),
          'source_archive_sha256': source_hash,
          'source_tree_reused': args.source_tree is not None,
          'build_tree_reused': args.build_tree is not None,
          'config_sha256': sha(build / '.config'), 'kernel_sha256': sha(build / 'arch/arm/boot/zImage'),
          'usb_builtin_verified': {option: 'y' for option in usb_builtin},
          'fat_nls_defaults_verified': usb_defaults,
          'usb_builtin_objects_verified': list(usb_builtin_objects),
          'modules_builtin_sha256': sha(build / 'modules.builtin'),
          'config_fragment_sha256': sha(repo / 'config/software-kernel.config'),
          'power_management_selected': args.power_management,
          'effective_fragment_sha256': sha(fragment),
          'scope': 'ARM virt software graphics and device compatibility; not original CMU kernel'}
(out / 'kernel.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
