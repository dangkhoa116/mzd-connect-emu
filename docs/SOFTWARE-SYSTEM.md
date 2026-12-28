# Original firmware userspace in a software ARM guest

For agent-driven sessions, see [native MCP setup and controls](NATIVE-MCP.md).

This path runs the original Winston compositor, Opera, C MMUI, D-Bus and selected
JCI services inside one QEMU system guest. It replaces the kernel/platform with
a Linux ARM `virt` environment and uses CPU graphics. It is separate from the
[original-kernel boot investigation](NATIVE-BOOT.md).

The working capture and service evidence are in
[the recorded run](../results/2026-10-20/software-system/README.md). The actual
compositor shows the five-icon HomeScreen with Communication selected. Fourteen
service entries reached STARTED (including the two allowed-exit audio scripts),
the intro player completed and stopped, and nine original GUI/MMUI health
responses were observed. NativeGUI controls primary-surface visibility; no
manual `ivi-shell` alpha/visibility override is used in this run.

## Inputs and provenance

The tested supplied firmware is ADR 74.00.333A. Its Winston and Opera binaries
match the hashes supported by
[PatrikTheDev/MazdaConnect-QEMU](https://github.com/PatrikTheDev/MazdaConnect-QEMU/tree/a7e5a7f3994ccd68bf75bde4d482b1785fec4148).
That project's recovered Winston ABI, CPU output, VP8 player, GPIO/VIP devices
and display-control adapter make this path possible. The checkout is pinned to
`a7e5a7f3994ccd68bf75bde4d482b1785fec4148`; its code remains GPL-2.0-only and
is built locally, without vendoring its files or proprietary outputs here.

`config/software-inputs.json` pins the Debian kernel, headers, build tools and
ARM development packages by URL, length and SHA-256. The optional Linux source
archive is also checked against its separate upstream archive hash before
building. The minimal kernel selects `VMSPLIT_2G`, deriving
`PAGE_OFFSET=0x80000000`: original VBS checks monitor pointers against that
boundary. Stock Debian's 3 GiB userspace layout is unsuitable for that service.
The custom kernel and all its modules are built together; stock modules are
not relabeled or forced into the custom kernel.

## Build and run

The validated host is Linux x86_64 with Python 3.12+, Pillow, Git, GNU make, native GCC/libc headers,
an ARM `arm-linux-gnueabi-gcc` cross-toolchain, flex, bison, bc, tar/xz, dpkg-deb
and e2fsprogs. The recorded host uses GCC 14. QEMU must include ARM `virt`,
VirtIO block and Intel HDA devices. The existing patched ARM QEMU build works;
the i.MX6 patches are not used by this machine.

First prepare the original boot records and a raw ext2 firmware root with its
original archive permissions using [NATIVE-BOOT.md](NATIVE-BOOT.md). Keep the
input image offline and immutable. `prepare-sd.py`'s augmented initramfs provides
original BusyBox/libm; its old MMC modules are present but unused in this path.
Set `CMU_FIRMWARE_ROOT` and `CMU_MESA_ROOT` to independently supplied/extracted
firmware and the ARM Mesa tree from [SETUP.md](SETUP.md).

```sh
git clone --no-checkout https://github.com/PatrikTheDev/MazdaConnect-QEMU.git local/software-upstream
git -C local/software-upstream checkout --detach a7e5a7f3994ccd68bf75bde4d482b1785fec4148
python3 scripts/fetch-software-inputs.py --with-kernel-source --out local/software-inputs
python3 scripts/build-software-kernel.py \
  --source-archive local/software-inputs/root/usr/src/linux-source-6.1.tar.xz \
  --out local/software-kernel
python3 scripts/prepare-software-system.py \
  --firmware-root "$CMU_FIRMWARE_ROOT" \
  --base-initramfs local/base-sd/initramfs-7.gz \
  --root-image local/rootfs-metadata.ext2 --mesa-root "$CMU_MESA_ROOT" \
  --kernel-root local/software-kernel/package \
  --kernel-release 6.1.176-cmu-soft --kernel-build local/software-kernel/build \
  --dependency-root local/software-inputs/root --upstream local/software-upstream \
  --vehicle-services --intro-race-fix --guest-seconds 100 --out local/software-guest
```

The preparation report `local/software-guest/guest.json` gives the generated
`initrd` path. Supply that exact path below; the numbered suffix depends on
which kernel drivers are built in.

```sh
python3 scripts/run-software-system.py \
  --qemu local/qemu-build/qemu-system-arm \
  --kernel local/software-kernel/package/boot/vmlinuz-6.1.176-cmu-soft \
  --initrd <initrd-from-guest.json> --root-image local/rootfs-metadata.ext2 \
  --mesa-image local/software-guest/mesa.ext2 --audio-devices \
  --seconds 240 --out runs/software-system
python3 scripts/analyze-software-system.py \
  --serial runs/software-system/serial.log --out runs/software-system/evidence
```

All output directories must be fresh. `--guest-seconds` controls the guest
observation period; the runner's `--seconds` bounds host time. QEMU writes both
disks through disposable snapshots and has no network device. Filesystems are
found by UUID, because VirtIO discovery can reverse `vda`/`vdb` order.
With `CMU_FAST_DISK=1`, each VirtIO block device gets two queues for the two
vCPUs. With `--state-dir`, the raw data disk also requests unmap and tries
`io_uring`. Rebuild the initramfs to mount this volume with discard when
the guest advertises support. The root overlay and temporary snapshots stay intact.
The runner writes logs and a scope report. The analyzer checks the actual
384,000-pixel pattern, extracts the final rendered image, service lifecycle
events, observed GUI health responses and guest process RSS samples.
An exit after the diagnostic script completes does not establish HomeScreen;
inspect the captured UI and service evidence together.

For the smaller component experiment, omit `--vehicle-services` and
`--audio-devices`. This does not supply the audio/VBS startup chain needed by
the original system state machine. A stock pinned Debian kernel can run that
subset; omit `--kernel-release`/`--kernel-build` and point `--kernel-root` at
the extracted Debian packages. Keep failed/black captures when comparing.

## Explicit adaptations

| Component | Behavior in this guest |
| --- | --- |
| CPU/kernel | Cortex-A15 TCG, two CPUs, 1 GiB RAM, generic ARM Linux; original init is retained but not PID 1 |
| Compositor | Unchanged Winston/IVI/xkb with an external CPU output plugin; original NativeGUI displays the primary surface; no libGAL rendering |
| Input | Actual Linux uinput keyboard/mouse and evdev descriptors; xkb supplies a real Wayland seat |
| Browser | Unchanged original Opera, private copied profile, ARM Mesa llvmpipe and glibc 2.31 |
| Native services | Original firmware libc/libraries, real original D-Bus buses and original SM launching a declared service subset |
| Service supervision | Lab SM profile uses SCHED_OTHER/priority 0 and CPU affinity 1; board reset and the SM server watchdog are disabled. Original MMUI GUI health checks remain active and receive actual browser responses |
| Manufacturing accounts | Firmware backup copied only inside the guest; hashes/content never exported |
| Display/power | Stateful GPIO/thermal kernel device and a D-Bus display subset which confirms applied compositor blanking |
| VIP/TAU | Optional synthetic protocol peer with simulated TAU connected state; original VIM and VBS decode it |
| Audio | Optional original seven-service startup chain; two HDA cards and three ALSA loopback cards, Bluetooth mono adapter and capture-control name mapping |
| Physical audio | QEMU silent backend; acoustic output, microphone quality and CarPlay audio are unvalidated |
| Intro video | Software VP8 decode of original IVF files, original IVI surfaces and actual frame callbacks; original VPU player retained in the snapshot |

`--intro-race-fix` is an explicit firmware behavior change. The upstream builder
requires the exact MMUI library SHA-256 and original hook instructions. It
preserves playback and the original handler, queuing the original disclaimer
event only when playback has completed, context is still IntroAnimation, and
the latest system state is Normal. Reference firmware remains unchanged.
The generated original/patched hashes are recorded in `guest.json`.
Without Normal state this correction does not force the UI to advance.

The supplied ADR `Websockets.js` differs from the upstream queue-patch input
and lacks those patch sites. That JavaScript patch is not applied.

## Interpretation

The optional [original-MCU bridge](MCU-SYSTEM.md) replaces the synthetic VIP
application peer with the actual M16C instruction simulator. It needs the
current virtio-console kernel and matching modules. Its bounded SPI/service
checks pass, but its recorded UI remains black at IntroAnimation; keep that
capture separate from this default peer's established HomeScreen.

This is a functional compatibility path. Linux RSS comes from guest `/proc`,
but CPU rendering, frame-file writes, simulated peripherals, the selected
service set and kernel differ from a physical CMU. These results do not measure
vehicle GPU performance or establish the cause of a vehicle reboot. CarPlay,
navigation, radio reception, full MCU firmware and Vivante execution are not
validated. Do not distribute generated images: they contain separately
supplied firmware, accounts, libraries and resources.
