# Full CMU and Vivante emulation investigation

Original-kernel progress and reproducible commands: [native boot experiments](NATIVE-BOOT.md). The historical probes below describe earlier barriers.

[11 November update](GRAPHICS-CONTROL.md): original driver probe0 in explicit
partial VG mode and separate MMU→2D→IPU pixel checks. Full vendor rendering and
native CMU boot remain unverified; retain the diagnostic/default distinction.

Research and original-kernel probe: 20 October 2026. Full CMU/Vivante emulation is **not implemented**. A separate [software-system guest](SOFTWARE-SYSTEM.md) now renders original HomeScreen with C MMUI, VBS, NativeGUI and audio services, using a generic kernel and declared software peripherals. The historical hardware investigation below remains separate from that result.

## What upstream can provide

[QEMU SABRE Lite documentation](https://www.qemu.org/docs/master/system/arm/sabrelite.html) describes an i.MX6 Quad platform with Cortex-A9 CPU cores and selected controllers. Its supported-device list does not include a Vivante GPU. The current [SoC implementation](https://github.com/qemu/qemu/blob/master/hw/arm/fsl-imx6.c) and [board implementation](https://github.com/qemu/qemu/blob/master/hw/arm/sabrelite.c) were inspected. SABRE Lite is a different board from Mazda's JCI CMU, and its boot setup uses a device tree with no legacy board ID.

The website currently documents a development QEMU version newer than the tested package. Do not assume every device listed there exists in the packaged QEMU 10.0.13. In particular, upstream FlexCAN work is newer than some packaged builds. Neither having CAN support nor having a display controller would supply a Vivante GPU.

The publicly documented [CMU hardware layout](https://github.com/silverchris/mazda-cmu-documentation/blob/gh-pages/hardware.md) includes JCI-specific devices and Datalight FlashFX/Reliance storage. A rootfs update tarball is not a full NAND/eMMC image, and an ext4 SD image cannot transparently stand in for /dev/ffx01p1.

## New local experiment

The firmware update's `linux1/e0000000001.dat.gz` contains a CMU TOOB container. Its uncompressed image is 3986432 bytes, with three records:

| Record | Bytes | Offset in TOOB |
| --- | ---: | ---: |
| ARM zImage | 2404776 | 512 |
| Kernel command line | 125 | 2405376 |
| Initramfs | 1580379 | 2405888 |

The [published TOOB description](https://silverchris.github.io/mazda-cmu-documentation/failsafe-boot.html) identifies these record fields. The local image was checked against that layout and the ARM zImage magic. The initramfs has 55 entries including an ARM ELF init and JCI/Datalight modules. Its contents and all extracted binaries stay local.

Kernel SHA256: `57fe0cda7c1f994a6ca6b3cce7d9cf247f3b5607ebf1ddc12f02598662d5e240`.

Actual QEMU **system-mode** test: Debian QEMU 10.0.13, `-M sabrelite -smp 4 -m 1G`, original zImage and original initramfs, UART2 console, 15-second bounded run. Serial output reached:

```text
Uncompressing Linux... done, booting the kernel.
```

No Linux version banner or init/userspace completion was captured before timeout. A separate monitor snapshot showed PC `0x8000a834`; that suggests execution reached kernel virtual addresses but does not identify the stopped code or prove a particular failure cause. This is **not a completed firmware boot** and does not run Opera/MMUI/Vivante.

A [public historical CMU kernel configuration](https://github.com/rpendleton/mazda-toolchain/blob/main/linux-config-mazda) disables CONFIG_USE_OF, unlike QEMU SABRE Lite's DT-oriented setup. This makes legacy board-ID/ATAG compatibility a concrete investigation target. That config belongs to an older firmware; it is not proof of the exact configuration of the supplied 74.00.333A kernel. UART selection, board setup, early clock/IRQ initialization and memory reservations also need tracing before attributing the lack of output.

## Reproduce the bounded probe

Install QEMU system ARM through the host distribution, or supply a rootlessly extracted executable and its dependencies. This is a separate executable from qemu-arm user-mode:

```sh
python scripts/unpack-boot.py /absolute/path/to/firmware.up --out local/boot
python scripts/probe-system.py --kernel local/boot/zImage --initrd local/boot/initramfs
```

Alternatively, unpack-boot.py accepts a local TOOB image or gzip-wrapped TOOB image. It does not execute update scripts. Existing output payloads are not overwritten.

The probe limits runtime to 1–60 seconds, records serial output and a JSON status under runs/system-probe, and reports `full_cmu_boot: false` and `vivante_emulated: false`. Exit 2 means no kernel version banner was observed. Even exit 0 means only a kernel console was observed, not completed userspace boot. No firmware/boot image is committed.

## Vivante search findings

Searches across upstream QEMU, GitHub repositories and NXP/driver documentation did not locate a ready-to-use open implementation that runs the CMU's vendor Vivante stack without physical Vivante hardware. This is a bounded search result, not proof that no private/commercial model exists.

- [VivanteGPU / etna_viv](https://github.com/prothesman/VivanteGPU) supplies reverse-engineering and driver tools, not a complete software GPU model.
- [nxp-auto-linux/galcore](https://github.com/nxp-auto-linux/galcore) is kernel-driver source, not the device behind the driver. The reviewed version differs from CMU's 4.6.9:9754.
- CMODEL/EMULATOR names and NULL_DRIVER options in driver sources do not constitute an available working GPU implementation. The etna_viv [kernel interface description](https://github.com/laanwj/etna_viv/blob/master/doc/kernel_interface.md) documents MMIO, memory mapping, ioctl submission and command buffers: these are actual interfaces a model would need to implement.
- [MicroEJ's Vivante VGLite simulation](https://docs.microej.com/en/20260312/VEEPortingGuide/vgSimulation.html) simulates a vector-graphics API/limitations for its application framework. It does not implement the CMU's GC-series EGL/GLES stack, galcore ABI, or i.MX6 board and is not a drop-in replacement.
- GitHub i.MX6UL/ULL projects found by broad searches target a different SoC/board configuration; they are not evidence of i.MX6 Quad CMU or Vivante emulation.

## Work required for an actual full emulator

| Milestone | Required implementation | Acceptance evidence |
| --- | --- | --- |
| Original kernel boot | JCI-compatible board initialization/boot parameters, RAM map, clocks, IRQ/timers and required peripheral responses | Original kernel reaches a known init without replacing it with a generic kernel |
| Original storage and init | Bootloader/config/NVRAM layout plus compatible NAND/FlashFX/Reliance behavior, or a documented adaptation | init mounts intended filesystems and starts native services; every substitution labeled |
| Vivante driver initialization | Correct chip identity/revision/features, register/reset/clock/IRQ behavior and GPU MMU | Matched original galcore and libGAL initialize without NULL_DRIVER shortcuts |
| GPU execution | Command front end, memory mappings, tiling/resolve, shader ISA, rasterization/textures/blending and event completion | Vendor EGL/GLES probes produce correct pixels and synchronization with original libraries |
| Native GUI | Original compositor, MMUI/DBus dependencies, JCI events/input and screen composition | Full native GUI runs, not only a mocked widget |
| Audio/CarPlay integration | Audio routing/timing, USB and video/decoder dependencies, device/service behavior | Actual end-to-end audio/video sessions; mocked context is insufficient |
| Resource fidelity | Guest memory accounting/reservations, GPU allocations, service threads, watchdog conditions and fault semantics | Measurements cross-checked against a real CMU; emulator timing still not assumed cycle-accurate |

Replacing EGL with Mesa or stubbing successful ioctls can support useful partial simulations, but cannot be labeled original-driver/Vivante emulation or reproduce hardware-specific failure behavior.

The initial research target was traceable early kernel boot. The follow-up below resolves the machine-ID stop; the next targets are native init dependencies and missing device/storage behavior, while separately specifying the Vivante MMIO/command model. There is no verified installable package that completes both in the research above.

## Follow-up: legacy board ID resolves the first stop

The initial silent stop is now explained by direct inspection of the running kernel. At virtual PC `0x8000a834`, the CPU was executing a branch to itself after the unsupported-machine reporting routine. The machine-descriptor range contained one 60-byte entry at `0x8002a394`: machine ID **0xEFD (3837)**, name `JCI i.MX 6Quad Core CMU Board`. The supplied kernel therefore uses a legacy machine descriptor; this conclusion no longer relies only on the older public config.

QEMU's generated entry stub passed r1=0xFFFFFFFF. A separate 28-byte entry shim now supplies r1=0xEFD while retaining r0=0, QEMU's generated ATAG pointer 0x10000100 and zImage entry 0x10010000. The shim resides at 0x10001000 and is generated by probe-system.py through a generic loader device. **Original zImage and original initramfs are unchanged in this baseline run.** These addresses were checked in QEMU 10.0.13; do not assume arbitrary board/kernel/QEMU configurations use the same layout.

```sh
python scripts/probe-system.py --kernel local/boot/zImage --initrd local/boot/initramfs \
  --machine-id 0xefd --seconds 40 --debug-initcalls --out runs/jci-board
```

Observed progress with the ID shim:

- Original Linux 3.0.35 kernel banner and JCI board identification.
- Both configured CPUs brought online; the kernel clips a four-CPU board to its configured maximum of two.
- Native memory reservations, interrupt/timer initialization and original initramfs unpacking.
- APBH DMA reset/probe errors: that hardware block is not adequately modeled.
- ADV7182 identification warnings and a long delay in adv7180_init. A longer run showed that this initcall eventually returns; it is not the final permanent stop.
- Later kernel initcalls complete, followed by native JCI LVDS messages with failed display communication. No native GUI, mounted main rootfs, working soundcard or Vivante execution has been established.

A 12-second run through the published script independently confirmed the kernel banner and exited with `kernel-console-observed`. A longer 40-second diagnostic run exposed the initcall and LVDS activity. Original boot inputs remain local; only sanitized observations are recorded in Git.

### Optional native init/module trace

`src/inittrace.c` is diagnostic interposition for original ARM init. It logs init_module entry/return, execve attempts, and PID-1 open/write calls, forwarding those ARM syscalls. For diagnosis it also replaces klogctl(CONSOLE_OFF) with CONSOLE_LEVEL=8 so later kernel messages remain visible. This console behavior is deliberately different from the baseline. It adds console I/O and changes timing; it is not part of the uninstrumented baseline or a hardware model. The only external symbol should be __errno_location from the existing guest libc. Integer logging uses shifts rather than division so no compiler arithmetic helper is required.

```sh
arm-linux-gnueabi-gcc -marm -fomit-frame-pointer -fno-builtin -fno-stack-protector \
  -nostdlib -shared -fPIC -Os src/inittrace.c -o local/inittrace.so
readelf -Ws local/inittrace.so
python scripts/add-initramfs-file.py local/boot/initramfs local/inittrace.so \
  --name emu-inittrace.so --out local/initramfs-trace.gz
python scripts/probe-system.py --kernel local/boot/zImage --initrd local/initramfs-trace.gz \
  --machine-id 0xefd --seconds 40 --debug-initcalls --init-preload /emu-inittrace.so \
  --out runs/jci-init-trace
```

The CPIO helper adds one top-level file without replacing original entries and refuses existing output paths. This creates a separately labeled diagnostic initramfs. It does not edit the original /init or kernel. Main-rootfs/native-service execution still depends on the missing device/storage behavior described above.

### Native-init observations and remaining uncertainty

The 50-second syscall-traced run (original /init, augmented initramfs with logging only) confirmed successful loading of:

| Original module | Bytes | init_module result |
| --- | ---: | ---: |
| com_jci.ko | 134904 | 0 |
| com_jci_cpp_nvram.ko | 54537 | 0 |
| com.jci.cpp.drivers.lvds_drv.ko | 8090 | 0 |

Execve attempts for /usr/bin/v4lcapture and /jci/lvds/lvds_service were recorded. These markers prove attempts, not healthy long-lived service operation. PID 1 opened /proc/deferred_init successfully and entered write(fd=3); no matching return was observed before timeout. This locates the current wait before the later Datalight module-loading/main-root mount sequence in original init.

The kernel's recovered legacy kallsyms table contains 28104 symbols. It identifies the original stop as dump_machine_table+0x40, rather than an unexplained address. The deferred-initcall table contains mx6_usb_h1_init, init_squashfs_fs, ehci_hcd_init, anatop_thermal_init and caam_base_init. The later console-retaining instruction-count trial below identifies the last unreturned member. The table alone does not establish a storage or Vivante failure.

A subsequent console-retaining 50-second run stopped earlier at mxcfb_init after registering the ldb display driver, before entering native init. This variation is recorded as an unresolved timing/device-model limitation. An instruction-count timing probe is a separate diagnostic mode, not a performance measurement or a faithful hardware clock model. No driver or deferred initcall has been skipped.

To decode a local memory snapshot, pause QEMU through its monitor and use `pmemsave 0x10008000 0x600000 local/kernel-memory.bin` (select an absolute local output path if needed). Then run:

```sh
python scripts/decode-kallsyms.py local/kernel-memory.bin --base 0x80008000 \
  --out local/kallsyms.json --lookup 0x8000a834
```

This helper validates the legacy ARM32 absolute-address table and token indices; it does not support newer relative/extended formats. Symbol dumps and guest memory remain local. `--icount-shift 3` on probe-system.py selects a separate instruction-timed trial; omit it for the baseline.

### Console-retaining instruction-count trial

A 40-second trial with `--icount-shift 3 --debug-initcalls --machine-id 0xefd --init-preload /emu-inittrace.so` reached original init and the same three successful JCI module loads. The console-retention marker was observed, confirming that the klogctl diagnostic hook executed. Deferred initcalls returned successfully for mx6_usb_h1_init, init_squashfs_fs and ehci_hcd_init. The next entry was anatop_thermal_init at guest timestamp 24.841027; no corresponding return appeared before timeout. The last unreturned deferred initcall is therefore thermal initialization in this particular run.

IPU wait_for_comp_timeout / ipu_disable_ch errors and framebuffer flip-IRQ timeouts also appeared. Neither these messages nor a registered VPU driver establish functional graphics/video acceleration. The next concrete device-model targets are ANATOP temperature-sensor completion behavior and IPU/display interrupts, alongside the already observed APBH DMA reset gap. Storage and Vivante remain later incomplete layers. No thermal initcall or hardware wait has been patched out.

The kernel memory/symbol inspection, board-ID fix and native-init tracing are reproducible progress, not a full CMU boot. GUI, main-root mounting, actual CarPlay/audio and original-driver GPU rendering are still unverified.
