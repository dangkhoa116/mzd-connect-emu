"""Build a private software-rendering guest from independently supplied firmware.

The external GPL backend remains in its pinned checkout. No vendor code is
distributed here. Generated firmware changes are limited to disposable guests.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET

repo = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--firmware-root', type=Path, required=True)
p.add_argument('--base-initramfs', type=Path, required=True, help='prepare-sd.py output with original BusyBox and libm')
p.add_argument('--root-image', type=Path, required=True, help='Offline raw ext2 root with original metadata')
p.add_argument('--mesa-root', type=Path, required=True)
p.add_argument('--kernel-root', type=Path, required=True, help='Extracted pinned kernel package')
p.add_argument('--kernel-release', help='Custom kernel release; default is the pinned Debian release')
p.add_argument('--kernel-build', type=Path, help='Matching custom kernel build tree for external device modules')
p.add_argument('--dependency-root', type=Path, help='Extracted headers, kbuild, ARM VP8 and D-Bus headers; defaults to kernel-root')
p.add_argument('--upstream', type=Path, required=True)
p.add_argument('--cc', default='arm-linux-gnueabi-gcc')
p.add_argument('--mke2fs', default='mke2fs')
p.add_argument('--mesa-image', type=Path, help='Reuse an existing compatible offline runtime image')
p.add_argument('--intro-race-fix', action='store_true', help='Opt in to hash-checked upstream MMUI intro correction')
p.add_argument('--vehicle-services', action='store_true', help='Start original VIM/VBS/audio with synthetic VIP and HDA devices; requires 2 GiB kernel')
p.add_argument('--mcu-bridge', action='store_true', help='Forward VIP bytes to an external original-MCU CPU peer; requires --vehicle-services and virtio console')
p.add_argument('--agent-control', action='store_true', help='Opt in to native MCP serial control and guest evdev input; no mock MMUI')
p.add_argument('--agent-virtio', action='store_true', help='Use a dedicated virtio serial control port; requires --agent-control')
p.add_argument('--usb-services', action='store_true', help='Experimental original USB manager and update services; requires USB-capable kernel and --vehicle-services')
p.add_argument('--firmware-reboot', action='store_true', help='Adapt original init PID1 SIGTERM reboot semantics to generic Linux; requires --vehicle-services')
p.add_argument('--lab-location-epoch', type=int, help='Opt-in synthetic LDS/time D-Bus subset; UTC epoch 2025..2036')
p.add_argument('--lab-network', action='store_true', help='Prepare isolated fixture-only virtio Ethernet, not Wi-Fi hardware')
p.add_argument('--lab-vehicle', action='store_true', help='Opt-in controlled synthetic VIP input through original VIM/VBS; excludes original MCU bridge')
p.add_argument('--lab-power', action='store_true', help='Opt-in real generic guest-kernel suspend with RTC alarm; requires --lab-vehicle and a PM/RTC kernel')
p.add_argument('--lab-audio-pcm', action='store_true', help='Opt-in synthetic tone clients and CPU dmix route controlled by original AudioManager callbacks')
p.add_argument('--lab-audio-mixer', action='store_true', help='Opt-in ALSA driversideMute endpoint for original AudioControl; requires --lab-audio-pcm')
p.add_argument('--lab-traffic-beep', action='store_true', help='Opt-in original HMI beep trace and bounded Traffic counter-input probe; requires --lab-audio-mixer')
p.add_argument('--lab-beep-output', action='store_true', help='Opt-in original AudioSettings service and modeled MCU short-beep PCM endpoint; requires --lab-traffic-beep')
p.add_argument('--lab-audio-player', action='store_true', help='Opt-in original jciAudioPlayer (com.jci.audioPlayer WAV player) after audio services, with read-only PCM-open trace; requires --vehicle-services')
p.add_argument('--lab-audio-car-pcm', action='store_true', help='Keep original car PCM graph, adapt playback dmix leaves to shared virtual HDA; requires --lab-audio-mixer')
p.add_argument('--lab-hud', action='store_true', help='Opt-in original VBS/VIM HUD capture and OEM client probe; requires --lab-vehicle')
p.add_argument('--lab-hud-settings', action='store_true', help='Select original jcinavi, LDS/time and stage dependencies for HUD settings; requires --lab-hud and --usb-services')
p.add_argument('--lab-lighting-compat', action='store_true', help='Adapt original day/night watcher EPOLLIN to Linux sysfs EPOLLPRI readiness')
p.add_argument('--lab-input-trace', action='store_true', help='Read-only trace of the original native TUI keyboard consumer')
p.add_argument('--lab-vip-keyboard', action='store_true', help='Bind original MMUI to the original VIM Virtual Keyboard, separately from host lab input')
p.add_argument('--startup-diagnostics', action='store_true', help='Capture bounded private startup logs and process maps for state/display diagnosis')
p.add_argument('--tau-timeout-ms', type=int, help='Explicit lab override of the original system service TAU wait; 100..60000 ms, requires --vehicle-services')
p.add_argument('--mmui-start-timeout-ms', type=int, help='Explicit TCG/instrumentation startup deadline for original MMUI; 45000..180000 ms')
p.add_argument('--guest-seconds', type=int, default=100)
p.add_argument('--out', type=Path, required=True)
args = p.parse_args()
if args.lab_vehicle and (not args.vehicle_services or args.mcu_bridge):
    p.error('--lab-vehicle requires --vehicle-services and excludes --mcu-bridge')
if args.lab_power and not args.lab_vehicle:
    p.error('--lab-power requires --lab-vehicle')
if args.lab_audio_pcm and not args.lab_vehicle:
    p.error('--lab-audio-pcm requires --lab-vehicle')
if args.lab_audio_mixer and not args.lab_audio_pcm:
    p.error('--lab-audio-mixer requires --lab-audio-pcm')
if args.lab_audio_car_pcm and not args.lab_audio_mixer:
    p.error('--lab-audio-car-pcm requires --lab-audio-mixer')
if args.lab_traffic_beep and not args.lab_audio_mixer:
    p.error('--lab-traffic-beep requires --lab-audio-mixer')
if args.lab_beep_output and not args.lab_traffic_beep:
    p.error('--lab-beep-output requires --lab-traffic-beep')
if args.lab_hud and not args.lab_vehicle:
    p.error('--lab-hud requires --lab-vehicle')
if args.lab_hud_settings and (not args.lab_hud or not args.usb_services):
    p.error('--lab-hud-settings requires --lab-hud and --usb-services')
if args.lab_hud_settings and args.lab_location_epoch is not None:
    p.error('--lab-hud-settings selects original LDS/time and excludes --lab-location-epoch')
if args.lab_lighting_compat and not args.lab_vehicle:
    p.error('--lab-lighting-compat requires --lab-vehicle')
if args.lab_input_trace and not args.lab_vehicle:
    p.error('--lab-input-trace requires --lab-vehicle')
if args.lab_vip_keyboard and not args.lab_vehicle:
    p.error('--lab-vip-keyboard requires --lab-vehicle')
if args.lab_location_epoch is not None and (not args.vehicle_services or not 1735689600 <= args.lab_location_epoch <= 2114380800):
    p.error('--lab-location-epoch requires vehicle services and UTC epoch 2025..2036')
if args.agent_virtio and not args.agent_control:
    p.error('--agent-virtio requires --agent-control')
if args.mcu_bridge and not args.vehicle_services:
    p.error('--mcu-bridge requires --vehicle-services')
if args.usb_services and not args.vehicle_services:
    p.error('--usb-services requires --vehicle-services')
if args.firmware_reboot and not args.vehicle_services:
    p.error('--firmware-reboot requires --vehicle-services')
if args.mmui_start_timeout_ms is not None and not 45000 <= args.mmui_start_timeout_ms <= 180000:
    p.error('--mmui-start-timeout-ms must be 45000..180000')
if args.tau_timeout_ms is not None and (not args.vehicle_services or not 100 <= args.tau_timeout_ms <= 60000):
    p.error('--tau-timeout-ms requires --vehicle-services and 100..60000 ms')
if args.out.exists() or not 30 <= args.guest_seconds <= 3600:
    p.error('Choose a fresh output directory and 30..3600 guest seconds')
fw = args.firmware_root.resolve()
source = args.upstream.resolve()
kernel_root = args.kernel_root.resolve()
deps = (args.dependency_root or args.kernel_root).resolve()
if args.lab_audio_mixer and not (deps/'usr/include/alsa/asoundlib.h').is_file():
    p.error('Audio mixer lab requires ALSA development headers in dependency-root/usr/include')
cfg = json.loads((repo / 'config/software-inputs.json').read_text())
release = args.kernel_release or cfg['kernel_release']
if args.lab_power:
    power_config=(kernel_root / 'boot' / ('config-' + release)).read_text()
    for feature in ('PM','SUSPEND','RTC_CLASS','RTC_INTF_DEV','RTC_INTF_SYSFS','RTC_DRV_PL031'):
        if 'CONFIG_'+feature+'=y\n' not in power_config:
            p.error('Power lab requires built-in '+feature)
if args.lab_network and 'CONFIG_VIRTIO_NET=y\n' not in (kernel_root / 'boot' / ('config-' + release)).read_text():
    p.error('Lab network requires built-in CONFIG_VIRTIO_NET')
if args.usb_services:
    reflash_ini = (fw / 'jci/reflash/um_app.ini').read_text()
    adapted_ini, count = re.subn(r'(?m)^(Size\s*=\s*)0x20000(?=\s)', r'\g<1>0x80000', reflash_ini)
    if count != 1:
        raise ValueError('Unexpected original update-state geometry')
    kernel_config = (kernel_root / 'boot' / ('config-' + release)).read_text()
    for feature in ('USB_XHCI_PCI', 'USB_STORAGE', 'BLK_DEV_SD', 'VFAT_FS', 'MTD_CFI_INTELEXT', 'MTD_PHYSMAP_OF', 'MTD_CMDLINE_PARTS'):
        if 'CONFIG_' + feature + '=y\n' not in kernel_config:
            p.error('USB services require built-in ' + feature)
if args.vehicle_services and 'CONFIG_PAGE_OFFSET=0x80000000\n' not in (kernel_root / 'boot' / ('config-' + release)).read_text():
    p.error('Original VBS requires the 2 GiB userspace kernel profile')
if args.mcu_bridge and 'CONFIG_VIRTIO_CONSOLE=y\n' not in (kernel_root / 'boot' / ('config-' + release)).read_text():
    p.error('MCU bridge requires built-in CONFIG_VIRTIO_CONSOLE')
if args.agent_virtio and 'CONFIG_VIRTIO_CONSOLE=y\n' not in (kernel_root / 'boot' / ('config-' + release)).read_text():
    p.error('Agent virtio control requires built-in CONFIG_VIRTIO_CONSOLE')
def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

expected = {'usr/bin/winston': '43d86d994ae178569bef0324f9f9f25fe238b5d06f19a6114e80ab5b7d7ed2e5',
            'jci/opera/opera': '0807ab186b322f6b1c3f745ca0d438e838d40fa0fc068dfc0f5aa5cc2202b724'}
if args.lab_vehicle:
    expected.update(json.loads((repo / 'config/lab-vehicle-inputs.json').read_text()))
if args.lab_audio_mixer:
    expected.update(json.loads((repo/'config/lab-audio-inputs.json').read_text()))
if args.lab_audio_player or args.lab_audio_car_pcm:
    expected.update(json.loads((repo/'config/lab-audioplayer-inputs.json').read_text()))
if args.lab_traffic_beep:
    expected.update(json.loads((repo/'config/lab-beep-inputs.json').read_text()))
if args.lab_hud:
    expected.update(json.loads((repo/'config/lab-hud-inputs.json').read_text()))
if args.lab_hud_settings:
    expected.update(json.loads((repo/'config/lab-hud-settings-inputs.json').read_text()))
for name, digest in expected.items():
    if sha(fw / name) != digest:
        p.error('Firmware ABI not verified: ' + name)
head = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
if head != cfg['upstream']['commit']:
    p.error('External backend checkout differs from the pinned commit')
subprocess.run(['git', '-C', str(source), 'diff', '--exit-code', head, '--',
                'src/software', 'scripts/software'], check=True, stdout=subprocess.DEVNULL)
args.out.mkdir(parents=True)
out = args.out.resolve()
build = out / 'build'
build.mkdir()
if args.usb_services:
    (build / 'reflash-virt.ini').write_text(adapted_ini)
env = dict(os.environ)
cc = shutil.which(args.cc)
if cc is None:
    p.error('ARM compiler is unavailable')
cc = str(Path(cc).absolute())
env['PATH'] = str(Path(cc).parent) + os.pathsep + env.get('PATH', '')
def run(cmd, cwd=None):
    with (out / 'build.log').open('a') as log:
        subprocess.run([str(a) for a in cmd], cwd=cwd, env=env,
                       stdout=log, stderr=subprocess.STDOUT, check=True)

flags = ['-marm', '-U_TIME_BITS', '-D_TIME_BITS=32', '-U_FILE_OFFSET_BITS', '-D_FILE_OFFSET_BITS=32',
         '-fno-builtin', '-fno-stack-protector', '-O2', '-Wall', '-Wextra', '-Werror']
def shared(src, dest):
    run([cc, *flags, '-nostdlib', '-shared', '-fPIC', src, '-o', dest, '-lgcc'])
def original_executable(src, dest, extra=()):
    def crt(name):
        return subprocess.check_output([cc, '-print-file-name=' + name], env=env, text=True).strip()
    run([cc, *flags, '-nostdlib', '-Wl,--dynamic-linker=/lib/ld-linux.so.3',
         crt('crt1.o'), crt('crti.o'), src, *extra, '-L' + str(fw / 'lib'),
         '-Wl,-rpath-link,' + str(fw / 'lib'), '-l:libc.so.6', '-lgcc', crt('crtn.o'), '-o', dest])

shared(source / 'src/software/winston-software.c', build / 'libwlxs-software.so')
shared(repo / 'src/component-fault.c', build / 'component-fault.so')
if args.lab_hud:
    original_executable(repo/'src/lab-hud-client.c',build/'lab-hud-client',[
        '-march=armv7-a','-L'+str(fw/'lib'),'-Wl,-rpath-link,'+str(fw/'lib'),'-l:libdl.so.2'])
if args.lab_hud_settings:
    original_executable(repo/'src/lab-hud-navigation.c',build/'lab-hud-navigation',[
        '-march=armv7-a','-l:libdl.so.2'])
original_executable(source / 'src/software/shm-pattern.c', build / 'shm-pattern')
original_executable(repo / 'src/input-devices.c', build / 'input-devices')
if args.agent_control:
    original_executable(repo / 'src/agent-input.c', build / 'agent-input')
original_executable(source / 'src/software/display-service.c', build / 'display-service', [
    '-I' + str(deps / 'usr/include/dbus-1.0'),
    '-I' + str(deps / 'usr/lib/arm-linux-gnueabi/dbus-1.0/include'),
    '-L' + str(fw / 'usr/lib'), '-Wl,-rpath-link,' + str(fw / 'usr/lib'), '-l:libdbus-1.so.3'])
if args.lab_location_epoch is not None:
    original_executable(repo / 'src/lab-location.c', build / 'lab-location', [
        '-I' + str(deps / 'usr/include/dbus-1.0'),
        '-I' + str(deps / 'usr/lib/arm-linux-gnueabi/dbus-1.0/include'),
        '-L' + str(fw / 'usr/lib'), '-Wl,-rpath-link,' + str(fw / 'usr/lib'),
        '-l:libdbus-1.so.3', '-l:libm.so.6', '-l:librt.so.1'])
    (build / 'lab-epoch').write_text(str(args.lab_location_epoch) + '\n')
if args.lab_network:
    (build / 'lab-network').write_text('fixture-only\n')
if args.lab_vehicle:
    original_executable(repo / 'src/lab-display.c', build / 'lab-display', [
        '-I' + str(deps / 'usr/include/dbus-1.0'),
        '-I' + str(deps / 'usr/lib/arm-linux-gnueabi/dbus-1.0/include'),
        '-L' + str(fw / 'usr/lib'), '-Wl,-rpath-link,' + str(fw / 'usr/lib'), '-l:libdbus-1.so.3'])
if args.lab_power:
    original_executable(repo / 'src/lab-suspend.c', build / 'lab-suspend', ['-l:librt.so.1'])
if args.lab_audio_mixer:
    original_executable(repo/'src/lab-audio-mixer.c',build/'lab-audio-mixer',[
        '-I'+str(deps/'usr/include'),'-L'+str(fw/'usr/lib'),
        '-Wl,-rpath-link,'+str(fw/'usr/lib'),'-l:libasound.so.2'])
if args.lab_audio_player:
    run([cc,*flags,'-nostdlib','-shared','-fPIC','-Wl,-z,defs',repo/'src/lab-audioplayer-trace.c',
         '-L'+str(fw/'lib'),'-Wl,-rpath-link,'+str(fw/'lib'),'-l:libdl.so.2',
         '-l:librt.so.1','-l:libc.so.6','-lgcc','-o',build/'lab-audioplayer-trace.so'])
if args.lab_vehicle:
    original_executable(repo/'src/lab-lighting-readback.c',build/'lab-lighting-readback')
if args.lab_lighting_compat:
    run([cc,*flags,'-nostdlib','-shared','-fPIC',repo/'src/lab-lighting-compat.c',
         '-L'+str(fw/'lib'),'-Wl,-rpath-link,'+str(fw/'lib'),'-l:libdl.so.2',
         '-l:libpthread.so.0','-l:libc.so.6','-lgcc','-o',build/'lab-lighting-compat.so'])
if args.lab_input_trace:
    run([cc,*flags,'-nostdlib','-shared','-fPIC','-Wl,-z,defs',repo/'src/lab-input-trace.c',
         '-L'+str(fw/'lib'),'-Wl,-rpath-link,'+str(fw/'lib'),'-l:libdl.so.2',
         '-l:libc.so.6','-lgcc','-o',build/'lab-input-trace.so'])
if args.lab_traffic_beep:
    run([cc,*flags,'-nostdlib','-shared','-fPIC','-Wl,-z,defs',repo/'src/lab-beep-trace.c',
         '-L'+str(fw/'lib'),'-Wl,-rpath-link,'+str(fw/'lib'),'-l:libdl.so.2',
         '-l:librt.so.1','-l:libc.so.6','-lgcc','-o',build/'lab-beep-trace.so'])
if args.lab_beep_output:
    original_executable(repo/'src/lab-beep-output.c',build/'lab-beep-output',[
         '-I'+str(deps/'usr/include'),'-L'+str(fw/'usr/lib'),
         '-Wl,-rpath-link,'+str(fw/'usr/lib'),'-l:libasound.so.2','-l:libm.so.6','-l:librt.so.1'])
run([cc, '-static', '-O2', '-Wall', '-Wextra', '-Werror',
     '-I' + str(deps / 'usr/include'), source / 'src/software/splashplayer.c',
     deps / 'usr/lib/arm-linux-gnueabi/libvpx.a', '-lm', '-pthread', '-o', build / 'splashplayer'])

# Relocate the package's one-line include in this private extracted build tree.
if args.kernel_build:
    headers = args.kernel_build.resolve()
    if (headers / 'include/config/kernel.release').read_text().strip() != release:
        p.error('Custom module build tree does not match the kernel package')
    if (headers / '.config').read_bytes() != (kernel_root / 'boot' / ('config-' + release)).read_bytes():
        p.error('Custom module build configuration differs from the kernel package')
else:
    headers = deps / 'usr/src' / ('linux-headers-' + release)
    common = deps / 'usr/src/linux-headers-6.1.0-50-common'
    thin = headers / 'Makefile'
    if not thin.read_text().strip().startswith('include ') or '\n' in thin.read_text().strip():
        raise ValueError('Unexpected kernel-header Makefile layout')
    thin.write_text('include ' + str(common / 'Makefile') + '\n')
gpio = build / 'gpio'
gpio.mkdir()
shutil.copyfile(source / 'src/software/gpio/mazda_gpio.c', gpio / 'mazda_gpio.c')
if args.lab_lighting_compat:
    # Patch only the private build copy. VIP drives DAY as an input; the
    # original watcher does not configure a gpiolib IRQ edge for this line.
    target=gpio/'mazda_gpio.c'
    text=target.read_text()
    before='old != !!value && !READ_ONCE(directions[line]) && line_devices[line]'
    if text.count(before)!=1:raise ValueError('Unverified upstream GPIO notification site')
    target.write_text(text.replace(before,'old != !!value && (line == DAY || !READ_ONCE(directions[line])) && line_devices[line]'))
(gpio / 'Makefile').write_text('obj-m := mazda_gpio.o\n')
if args.vehicle_services:
    for name in ('mazda_vip.c', 'vip-transport.h'):
        shutil.copyfile(source / 'src/software/gpio' / name, gpio / name)
    shutil.copyfile(source / 'src/software/hda-mic-control.c', gpio / 'mazda_hda_mic.c')
    with (gpio / 'Makefile').open('a') as stream:
        stream.write('obj-m += mazda_vip.o mazda_hda_mic.o\n')
    if args.lab_vehicle:
        shutil.copyfile(repo/'src/lab-nvram.c',gpio/'cmu_lab_nvram.c')
        with (gpio/'Makefile').open('a') as stream:stream.write('obj-m += cmu_lab_nvram.o\n')
    peer_sources = [repo / 'src/mcu-vip-bridge.c'] if args.mcu_bridge else [
        repo / 'src/lab-vip-service.c' if args.lab_vehicle else source / 'src/software/vip-service.c',
        source / 'src/software/vip-protocol.c']
    run([cc, '-static', '-O2', '-Wall', '-Wextra', '-Werror',
         '-I' + str(source / 'src/software'),
         *peer_sources, '-o', build / 'vip-service'])
    if args.lab_vehicle:
        (build / 'lab-vehicle').write_text('synthetic VIP controls; original VIM/VBS\n')
if not cc.endswith('gcc'):
    p.error('Use the arm-linux-gnueabi-gcc compiler name for its tool prefix')
prefix = cc[:-3]
run(['make', '-C', headers, 'ARCH=arm', 'CROSS_COMPILE=' + prefix,
     'CC=' + cc, 'M=' + str(gpio), 'modules'])

patches = []
if args.intro_race_fix:
    spec = importlib.util.spec_from_file_location('cmu_intro_builder', source / 'scripts/software/build_intro_fix.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    def remap(value):
        value = Path(value)
        return fw / value.relative_to('/software/sysroot') if value.is_relative_to('/software/sysroot') else value
    module.Path = remap
    previous_dir, previous_path = Path.cwd(), os.environ.get('PATH', '')
    try:
        os.chdir(source)
        os.environ['PATH'] = env['PATH']
        result = module.build(build)
    finally:
        os.chdir(previous_dir)
        os.environ['PATH'] = previous_path
    (build / 'libjciuiasystem-intro-fix.so').write_bytes(result)
    patches.append(json.loads((build / 'intro-race-fix.json').read_text()))

# Runtime packages must include the GLVND front-end, not only the Mesa vendor.
# Otherwise the original firmware libEGL.so.1 can be selected through /usr/lib.
if not args.mesa_image:
    for name in ('libEGL.so.1', 'libEGL_mesa.so.0', 'libGLESv2.so.2'):
        if not (args.mesa_root / 'usr/lib/arm-linux-gnueabi' / name).is_file():
            p.error('Missing ARM Mesa runtime library ' + name + '; rerun scripts/fetch-runtime.sh')

runtime_image = args.mesa_image.resolve() if args.mesa_image else out / 'mesa.ext2'
if args.mesa_image:
    if not runtime_image.is_file():
        p.error('Runtime image is missing')
else:
    stage = out / 'runtime-root'
    stage.mkdir()
    for name in ('lib', 'usr/lib'):
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(args.mesa_root / name, dest, symlinks=True)
    # Original client ABI expects SONAME .0; this alias is a local Mesa adapter.
    alias = stage / 'usr/lib/arm-linux-gnueabi/libwayland-egl.so.0'
    if not alias.exists():
        alias.symlink_to('libwayland-egl.so.1')
    with runtime_image.open('wb') as stream:
        stream.truncate(512 * 1024 * 1024)
    run([args.mke2fs, '-q', '-F', '-t', 'ext2', '-b', '4096', '-I', '128',
         '-O', 'filetype,sparse_super,large_file', '-d', stage, runtime_image])

mods_dir = kernel_root / 'lib/modules' / release
available = {x.stem.replace('-', '_'): x for x in mods_dir.rglob('*.ko')}
builtin = {Path(x).stem.replace('-', '_') for x in (mods_dir / 'modules.builtin').read_text().splitlines()}
ordered = {}
def add_module(name):
    name = name.replace('-', '_')
    if name in ordered or name in builtin:
        return
    path = available[name]
    blob = path.read_bytes()
    version = re.search(rb'(?:^|\0)vermagic=([^\0]*)', blob)
    if not version or version[1].split()[0].decode() != release:
        raise ValueError('Kernel module version mismatch: ' + name)
    deps_match = re.search(rb'(?:^|\0)depends=([^\0]*)', blob)
    for dep in filter(None, deps_match[1].decode().split(',')):
        add_module(dep)
    ordered[name] = path
for name in ('virtio_mmio', 'virtio_blk', 'crc32c_generic', 'ext4', 'evdev', 'uinput', 'ipv6'):
    add_module(name)
if args.vehicle_services:
    for name in ('spidev', 'snd_hda_codec_generic', 'snd_hda_intel', 'snd_aloop'):
        add_module(name)
options = {'snd_hda_intel': ' index=0,1 id=CMU,Bluetooth',
           'snd_aloop': ' index=2,3,4 id=Loopback0,Loopback1,Loopback2 enable=1,1,1'}
(build / 'modules.sh').write_text(''.join('/busybox insmod /emu-mod-' + n + '.ko' + options.get(n, '') + ' || exit 1\n' for n in ordered))

# This is an explicit service subset; original hardware dependencies are absent.
tree = ET.fromstring((source / 'overlays/software/sm.conf').read_text())
services = tree.find('services')
for service in list(services):
    if service.attrib['name'] == 'jciVBS' and not args.vehicle_services:
        services.remove(service)
    if service.attrib['name'] == 'jciMMUI':
        keyboard='cmu-vip-keyboard' if args.lab_vip_keyboard else 'keyboard0'
        service.set('args', 'mouse=emu-mouse, keyboard='+keyboard+', display=emu-mouse')
        if args.mmui_start_timeout_ms is not None:
            service.set('start_timeout', str(args.mmui_start_timeout_ms))
    if service.attrib['name'] == 'system_mazda_my14' and args.tau_timeout_ms is not None:
        arguments, count = re.subn(r'(?<!\S)--tau_timeout=\d+(?=\s|$)',
                                  '--tau_timeout=' + str(args.tau_timeout_ms), service.get('args', ''))
        if count != 1:
            raise ValueError('Expected exactly one system TAU timeout argument')
        service.set('args', arguments)
if args.vehicle_services:
    stock = ET.parse(fw / 'jci/sm/sm.conf')
    for name in ('audio_config', 'audio_start', 'xsesvc2dbus_service', 'xsesvc2dbus_tau',
                 'audio_control', 'audio_amplifier', 'audio_manager'):
        service = stock.find(f'.//service[@name="{name}"]')
        if service is None:
            raise ValueError('Missing original audio service: ' + name)
        service.set('affinity_mask', '0x01')
        service.set('reset_board', 'no')
        services.append(service)
    spec = importlib.util.spec_from_file_location('cmu_audio_adapter', source / 'scripts/software/build_audio.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (build / 'audio-adapter.conf').write_bytes(module.alsa_adapter())
    if args.lab_audio_pcm:
        with (build / 'audio-adapter.conf').open('ab') as stream:
            stream.write(b'\n'+(repo/'examples/lab-audio-pcm.conf').read_bytes())
        (build/'lab-audio-pcm').write_text('Synthetic lab-client PCM route; original AudioManager callbacks\n')
    if args.lab_audio_mixer:
        with (build/'audio-adapter.conf').open('ab') as stream:
            stream.write(b'\n'+(repo/'examples/lab-audio-mixer.conf').read_bytes())
    if args.lab_audio_car_pcm:
        with (build/'audio-adapter.conf').open('ab') as stream:
            stream.write(b'\n'+(repo/'examples/lab-audio-car-pcm.conf').read_bytes())
    if args.lab_beep_output:
        service=stock.find('.//service[@name="jciaudiosettings"]')
        if service is None:raise ValueError('Missing original AudioSettings service')
        for child in list(service):service.remove(child)
        for name in ('audio_manager','audio_amplifier','jciBLMSettings','jciVBS'):
            ET.SubElement(service,'dependency',{'type':'service','value':name})
        service.set('reset_board','no');service.set('retry_count','0');service.set('affinity_mask','0x01')
        services.append(service)
if args.lab_audio_player:
    if not args.vehicle_services:
        raise ValueError('--lab-audio-player requires --vehicle-services (original audio manager)')
    # The stock service waits on stage_bt and connects to jciBTHF/jcibteca (the
    # phone prompts' players). Neither BT stack is in this subset: the player
    # is started after the original audio manager instead. Its own code and
    # D-Bus name are unchanged. OpenByName takes an ALSA PCM, not an AM stream;
    # this does not add a focus session to the original player.
    stock = ET.parse(fw / 'jci/sm/sm.conf')
    service = stock.find('.//service[@name="jciAudioPlayer"]')
    if service is None:
        raise ValueError('Missing original jciAudioPlayer service')
    for child in list(service):
        service.remove(child)
    for name in ('audio_manager', 'audio_amplifier'):
        ET.SubElement(service, 'dependency', {'type': 'service', 'value': name})
    service.set('reset_board', 'no'); service.set('retry_count', '0'); service.set('affinity_mask', '0x01')
    services.append(service)
ET.ElementTree(tree).write(build / 'sm-minimal.conf', encoding='utf-8', xml_declaration=True)
if args.usb_services:
    # Real drivers are built in; original usb_drivers.sh targets3.0 modules.
    driver = ET.SubElement(services, 'service', {
        'type': 'process', 'name': 'usb_drivers', 'path': '/bin/sh',
        'args': '/tmp/usb-ready', 'ready_flag': '/var/run/usb_driver_ready',
        'exit_allowed': 'yes', 'started_after_exit_allowed': 'yes',
        'retry_count': '0', 'reset_board': 'no'})
    ET.SubElement(driver, 'dependency', {'type': 'service', 'value': 'settings'})
    stock = ET.parse(fw / 'jci/sm/sm.conf')
    for name in ('jciUSBMGR', 'jciUpdateS', 'jciUpdatea'):
        service = stock.find(f'.//service[@name="{name}"]')
        if service is None:
            raise ValueError('Missing original USB/update service: ' + name)
        service.set('affinity_mask', '0x01')
        service.set('reset_board', 'no')
        service.set('retry_count', '0')
        # The generic guest has mounted storage before starting SM; original
        # emmc_mount is a Reliance/platform operation absent from this guest.
        for dependency in list(service.findall('dependency')):
            if dependency.get('value') == 'emmc_mount':
                service.remove(dependency)
        services.append(service)
    wifi_stage = stock.find('.//service[@name="stage_wifi"]')
    if wifi_stage is None:
        raise ValueError('Missing original stage_wifi boot hook')
    for dependency in list(wifi_stage.findall('dependency')):
        wifi_stage.remove(dependency)
    ET.SubElement(wifi_stage, 'dependency', {'type': 'service', 'value': 'jciMMUI'})
    services.append(wifi_stage)
    if args.lab_hud_settings:
        # Retain the stock dependency graph and the optional, non-autorun NNG
        # connection. Do not impersonate an NNG process or mark a stage ready.
        for name in ('stage_2', 'stage_3', 'stage_navi', 'jciTime',
                     'jciBLMTIME', 'jciLDS', 'jcinavi', 'NNG'):
            service = stock.find(f'.//service[@name="{name}"]')
            if service is None:
                raise ValueError('Missing original navigation service: ' + name)
            service.set('affinity_mask', '0x01')
            service.set('reset_board', 'no')
            service.set('retry_count', '0')
            services.append(service)
    ET.ElementTree(tree).write(build / 'sm-minimal.conf', encoding='utf-8', xml_declaration=True)
(build / 'seconds').write_text(str(args.guest_seconds) + '\n')
if args.lab_vip_keyboard:
    (build/'lab-vip-keyboard').write_text('Original VIM Virtual Keyboard -> original MMUI TUI reader\n')
def fs_uuid(path):
    with path.open('rb') as stream:
        stream.seek(1024 + 104)
        return str(uuid.UUID(bytes=stream.read(16)))
boot = (repo / 'examples/software-boot.sh').read_text()
boot = boot.replace('@ROOT_UUID@', fs_uuid(args.root_image)).replace('@RUNTIME_UUID@', fs_uuid(runtime_image))
(build / 'boot.sh').write_text(boot)
files = [('emu-mod-' + n + '.ko', path) for n, path in ordered.items()]
files += [('emu-modules', build / 'modules.sh'), ('emu-virt-init', build / 'boot.sh'),
          ('emu-virt-services', repo / 'examples/software-services.sh'),
          ('emu-mazda-gpio.ko', gpio / 'mazda_gpio.ko')]
files += [('emu-' + n, build / n) for n in ('libwlxs-software.so', 'component-fault.so', 'shm-pattern',
           'input-devices', 'display-service', 'splashplayer', 'sm-minimal.conf', 'seconds')]
if args.agent_control:
    files += [('emu-agent-input', build / 'agent-input'), ('emu-agent-control', repo / 'examples/native-agent.sh')]
if args.lab_location_epoch is not None:
    files += [('emu-lab-location', build / 'lab-location'), ('emu-lab-epoch', build / 'lab-epoch')]
if args.lab_network:
    files += [('emu-lab-network', build / 'lab-network')]
if args.lab_vehicle:
    files += [('emu-lab-vehicle', build / 'lab-vehicle'), ('emu-lab-display', build / 'lab-display'),
              ('emu-lab-vbs-query', repo / 'examples/lab-vbs-query.sh'),
              ('emu-lab-audio-focus.lua', repo / 'examples/lab-audio-focus.lua'),
              ('emu-lab-lighting-readback',build/'lab-lighting-readback'),
              ('emu-lab-nvram.ko',gpio/'cmu_lab_nvram.ko'),
              ('emu-lab-nvram-persist',repo/'examples/lab-nvram-persist.sh')]
if args.lab_power:
    files += [('emu-lab-suspend', build / 'lab-suspend')]
if args.lab_audio_pcm:
    files += [('emu-lab-audio-pcm', build/'lab-audio-pcm')]
if args.lab_audio_mixer:
    files += [('emu-lab-audio-mixer',build/'lab-audio-mixer')]
if args.lab_traffic_beep:
    files += [('emu-lab-beep-trace.so',build/'lab-beep-trace.so'),
              ('emu-lab-traffic-beep',repo/'examples/lab-traffic-beep.sh'),
              ('emu-lab-traffic-beep.lua',repo/'examples/lab-traffic-beep.lua')]
if args.lab_beep_output:
    files += [('emu-lab-beep-output',build/'lab-beep-output')]
if args.lab_hud:
    files += [('emu-lab-hud-client',build/'lab-hud-client')]
if args.lab_hud_settings:
    files += [('emu-lab-hud-settings',repo/'examples/lab-hud-settings.sh'),
              ('emu-lab-hud-navigation',build/'lab-hud-navigation')]
if args.lab_audio_player:
    files += [('emu-lab-audioplayer-trace.so',build/'lab-audioplayer-trace.so'),
              ('emu-lab-audioplayer-probe.lua',repo/'examples/lab-audioplayer-probe.lua')]
if args.lab_lighting_compat:
    files += [('emu-lab-lighting-compat.so',build/'lab-lighting-compat.so')]
if args.lab_input_trace:
    files += [('emu-lab-input-trace.so',build/'lab-input-trace.so')]
if args.lab_vip_keyboard:
    files += [('emu-lab-vip-keyboard',build/'lab-vip-keyboard')]
if args.usb_services:
    files += [('emu-usb-ready', repo / 'examples/usb-ready.sh')]
    files += [('emu-reflash-virt.ini', build / 'reflash-virt.ini')]
if args.intro_race_fix:
    files.append(('emu-libjciuiasystem-intro-fix.so', build / 'libjciuiasystem-intro-fix.so'))
if args.startup_diagnostics:
    files.append(('emu-startup-diagnostics', repo / 'examples/startup-diagnostics.sh'))
if args.vehicle_services:
    files += [('emu-mazda-vip.ko', gpio / 'mazda_vip.ko'), ('emu-mazda-hda-mic.ko', gpio / 'mazda_hda_mic.ko'),
              ('emu-vip-service', build / 'vip-service'), ('emu-audio-adapter.conf', build / 'audio-adapter.conf')]
previous = args.base_initramfs.resolve()
for name, path in files:
    if path.suffix == '.sh':
        script = path.read_bytes()
        if b'\r' in script or script.startswith(b'\xef\xbb\xbf'):
            raise ValueError('Guest script must have LF endings without BOM: ' + str(path))
staged=out/'staged-inputs'
staged.mkdir()
snapshots=[]
for name,path in files:
    target=staged/name
    shutil.copyfile(path,target)
    snapshots.append((name,target))
files=snapshots
for index, (name, path) in enumerate(files):
    target = out / ('initramfs-' + str(index) + '.gz')
    run([sys.executable, repo / 'scripts/add-initramfs-file.py', previous, path, '--name', name, '--out', target])
    previous = target
report = {'kernel': str(kernel_root / 'boot' / ('vmlinuz-' + release)),
          'initrd': str(previous), 'root_image': str(args.root_image.resolve()),
          'mesa_image': str(runtime_image), 'guest_seconds': args.guest_seconds,
          'upstream': cfg['upstream'], 'firmware_sha256': expected, 'patches': patches,
          'generated_sha256': {name: sha(path) for name, path in files},
          'kernel_sha256': sha(kernel_root / 'boot' / ('vmlinuz-' + release)),
          'scope': 'Original Opera/MMUI/service subset; generic kernel, software rendering, simulated GPIO/display, software VP8; optional original VIM/VBS/audio with synthetic VIP and HDA',
          'original_kernel': False, 'original_init': False, 'vivante_emulated': False,
          'audio_validated': False, 'vehicle_services_selected': args.vehicle_services,
          'mcu_bridge': args.mcu_bridge,
          'startup_diagnostics': args.startup_diagnostics,
          'agent_control': args.agent_control,
          'agent_transport': 'virtio-serial' if args.agent_virtio else 'console',
          'firmware_reboot': args.firmware_reboot,
          'lab_location_epoch': args.lab_location_epoch,
          'lab_network_prepared': args.lab_network,
          'lab_vehicle_prepared': args.lab_vehicle,
          'lab_power_prepared': args.lab_power,
          'lab_audio_pcm_prepared': args.lab_audio_pcm,
          'lab_audio_mixer_prepared': args.lab_audio_mixer,
          'lab_audio_car_pcm_prepared': args.lab_audio_car_pcm,
          'lab_traffic_beep_prepared': args.lab_traffic_beep,
          'lab_beep_output_prepared': args.lab_beep_output,
          'lab_hud_prepared': args.lab_hud,
          'lab_hud_settings_prepared': args.lab_hud_settings,
          'audio_mixer_headers_sha256': {str(path.relative_to(deps/'usr/include')):sha(path)
              for path in sorted((deps/'usr/include/alsa').glob('*.h'))} if args.lab_audio_mixer else {},
          'lighting_gpio_compat_selected': args.lab_lighting_compat,
          'native_input_trace_selected': args.lab_input_trace,
          'original_vim_keyboard_selected': args.lab_vip_keyboard,
          'gpio_build_source_sha256': sha(gpio/'mazda_gpio.c'),
          'persistent_storage_prepared': True,
          'usb_storage': args.usb_services,
          'usb_services_selected': args.usb_services,
          'update_flash': args.usb_services,
          'update_state_size_override': 0x80000 if args.usb_services else None,
          'original_reflash_config_sha256': sha(fw / 'jci/reflash/um_app.ini') if args.usb_services else None,
          'wifi_stage_dependency_override': 'jciMMUI' if args.usb_services else None,
          'tau_timeout_override_ms': args.tau_timeout_ms,
          'mmui_start_timeout_override_ms': args.mmui_start_timeout_ms,
          'vip': 'External original-MCU CPU peer; synthetic slot/timing adapter' if args.mcu_bridge else
                 'Synthetic protocol peer, not original MCU firmware' if args.vehicle_services else 'Not started',
          'vbs_selected': args.vehicle_services,
          'lab_audio_player_selected': args.lab_audio_player}
(out / 'guest.json').write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
