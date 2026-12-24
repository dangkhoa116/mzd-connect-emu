# Original-kernel userspace boot experiments

The original Linux 3.0.35 kernel and root filesystem can reach a working diagnostic shell through an explicit SD/ext2 storage adaptation. Original `init_cmu` can then launch `vim_app`. This is not the original NAND/FlashFX boot path, a complete CMU boot, or a Vivante renderer.

## Build

Install a native compiler, Python, Git, Ninja, Meson and the QEMU development dependencies for GLib, Pixman, zlib and libfdt. Run:

```sh
scripts/build-qemu.sh
python3 scripts/check-device-models.py --qemu local/qemu-build/qemu-system-arm --check-vip
```

The build script pins QEMU v10.0.13 and applies the numbered patches. Supply custom configure options as arguments. Firmware is not needed to build or check the models. These QEMU modifications use GPL-2.0-or-later; see [patch licensing and limitations](../patches/README.md).

## Prepare local storage

Supply an extracted firmware root, its original rootfs tar, and boot records unpacked using `scripts/unpack-boot.py`. Keep them under ignored `local/` or outside this repository.

```sh
python3 scripts/prepare-sd.py --firmware-root "$CMU_ROOT" \
  --initramfs local/boot/initramfs --out local/sd
python3 scripts/restore-image-metadata.py --tar "$CMU_ROOTFS_TAR" \
  --image local/sd/rootfs.ext2
```

The second command changes only the offline disposable ext2 image. Never run it against a live VM backing image. It restores original archive uid/gid/mode: restricted host extraction permissions otherwise become incorrect guest permissions. It does not create missing device nodes. The guest bootstrap mounts devtmpfs.

The SD controller is USDHC3, exposed by the patch as `/cmu-usdhc3/sd-bus`. This is a QEMU bus path, not a QOM object path. The root filesystem fills the whole virtual SD device without a partition table. The runner uses a writable temporary snapshot, preserving the supplied base image.

`prepare-sd.py` reports the final augmented initramfs filename in its local `storage.json`. This retains the original initramfs entries and adds a diagnostic bootstrap, original BusyBox/libm and original MMC/ext2 modules. The bootstrap is an intentional adaptation.

```sh
python3 scripts/probe-system.py --qemu local/qemu-build/qemu-system-arm \
  --kernel local/boot/zImage --initrd local/sd/initramfs-7.gz \
  --machine-id 0xefd --sd-image local/sd/rootfs.ext2 --icount-shift 3 \
  --append-extra 'rdinit=/emu-sd-init LD_LIBRARY_PATH=/lib:/' \
  --seconds 60 --out runs/sd-shell
```

Add `--console-commands <trusted-local-file>` to send paced UART commands after the diagnostic shell marker. The executed marker `echo CMUEMU_SHELL_COMMAND_OK`, `/proc/meminfo` and rootfs file listing were verified in the guest. Kernel banners alone are not shell verification.

## Original init and VIP protocol probe

Add `emu_native=1 emu_monitor=1` to the kernel arguments to hand PID 1 to original `/sbin/init_cmu` after loading JCI modules and invoking deferred kernel initialization. This replaces the diagnostic shell. The monitor prints task wait channels and redirects the native stdout/stderr FIFOs to the console; it changes logging and is not a performance baseline.

For syscall tracing, build `src/inittrace.c` as an ARM shared library with `-marm -fomit-frame-pointer -fno-builtin -fno-stack-protector -nostdlib -shared -fPIC -Os`. Supply it to `prepare-sd.py --init-trace-so`, use the reported augmented initramfs, and add `emu_native_trace=1`. The preload retains kernel console logging and forwards operations; threaded log fragments may interleave.

Enable `--vip-stub` for the optional ECSPI2/GPIO2_IO10 protocol probe. The original VIM now accepts communications-established framing and the special transport ACK, sends configuration messages, and responds to heartbeat requests with ID `0x030`. The device checker verifies initial framing, checksum, ACK and return to idle. Transport ACK bytes `c1 03` are special framing, not an ordinary checksummed message.

This is a synthetic protocol peer, not execution of Renesas VIP firmware. It has no vehicle bus, real power sequencing or watchdog fidelity. The initial reference is [Mazda CMU VIP documentation](https://silverchris.github.io/mazda-cmu-documentation/vip.html); framing was checked against the supplied original VIM executable.

## Remaining boot barrier

The [11 November graphics control](GRAPHICS-CONTROL.md) adds opt-in partial VG
execution and actual PowerStall EVENT30 IRQ delivery. The unchanged original
driver now returns probe0 with the explicit synthetic2D identity and partial
VG mode. Separate synthetic 2D/IPU checks produce exact pixels. This diagnostic
does not run native init or validate original GUI rendering; the historical
default failures below remain reproducible controls.

The later [original libGAL workload](LIBGAL-WORKLOAD.md) verifies CLEAR/BLIT
pixels and process cleanup with a separately declared captured-setup preset.
Its unresolved hardware fields and failing FilterBlit warm-up remain explicit;
this is not original HMI rendering or completion of native init.

The [10 November galcore trace](GALCORE-TRACE.md) now localizes the default
failure to the separate 2D core reporting type 1 instead of required type 2.
An explicit synthetic identity control reaches a later VG RestartCommand -13;
both are flattened by the original probe to -22. This is new diagnostic
evidence, not completion of native boot or Vivante rendering. The older probes
below retain their original scope.

Without the optional GPU reset probe, a native-init worker repeatedly waits in `gckOS_Delay` after opening original `galcore.ko` (version 4.6.9.9754). Other init workers wait on futexes while PID 1 waits on epoll. Thus a printed Galcore version and a running VIM do not establish GPU readiness or completed init.

With `--gpu-reset-probe`, separate inert 3D/2D/VG register banks investigate reset/idle control. The native driver passes the 3D/2D reset loops and starts a `WAIT → LINK` self-loop command stream. The diagnostic captures at most eight 64-byte stream prefixes from guest DRAM and does not execute them. Actual probe of `galcore.0` then fails with **-22**: a loaded module listed as `Live` still does not imply a successfully bound GPU device. The model has no chip identity, graphics features, command execution, interrupts, rendering or successful GPU-job completion. Keep this diagnostic separate from graphics validation. The full-system GUI is still unverified.

The newer, separate `--gpu-fe-probe` executes a bounded WAIT/LINK/NOP/END subset against guest RAM. Original galcore's WAIT/LINK loop and CPU-patched teardown END were observed, totaling 183 control instructions in the published run. Unknown state/draw/event commands stop without a completion IRQ; chip identity remains absent and galcore still fails -22. See [GPU and original MCU execution](GPU-MCU.md) for reproduction, tests and the separate M16C CPU experiment. This does not change the capture-only behavior of `--gpu-reset-probe`.

After reset polling progresses, another original-init worker remains runnable in `libpthread`'s `recvmsg` syscall wrapper. Bounded receive samples show repeated `EAGAIN` on the nonblocking startup-notification socket. Original `optActionStartExec` retries nonpositive receives while waiting for a child startup notification. This explains a busy loop in this adapted boot, not a vehicle reboot or RAM-leak diagnosis.

The compositor's exit is now localized by `src/component-fault.c`, which records the fault then delivers its original signal again. Default original Winston exits 139/SIGSEGV in `libGAL-wl.so`, file offset `0x18a40`, `gcoHAL_QuerySeparated3D2D + 0x2c`: `ldr r5, [r3, #228]` dereferences a null HAL context at `0xe4`. The standalone original DBus wrapper initially also fails with `Address family not supported by protocol`; loading the original IPv6 module and supplying the original backup account database allows both original buses to run.

Using the pinned external CPU output plugin, original-kernel Winston renders all 384,000 test pixels exactly and delivers a real Wayland frame callback. With this explicit graphics substitution, original init retains a running compositor and launches `nativeguictrl`; no readiness notification is fabricated. The next captured failure is the original `/dev/ffx01p4` Reliance mount returning ENOENT. `prepare-partitioned-sd.py` creates actual ext2 root/persist/data/account partitions in an offline 2 GiB SD image. The optional `src/sd-storage.c` preload maps only the three exact original non-root mount requests to those real partitions, preserves flags, and propagates actual results. `/data` mounted successfully in that experiment, but original init did not complete the remaining startup chain. This is storage substitution, not FlashFX/Reliance implementation; raw images and backup account contents stay local.

For the working original HomeScreen and native service subset, use the separate [generic-kernel software guest](SOFTWARE-SYSTEM.md). That result must not be described as completion of original `init_cmu` or the original hardware path.

The SD adaptation preloads original MMC modules. Native init subsequently encounters `EEXIST` when loading the same modules. An explicit diagnostic preload option, `CMUEMU_ALLOW_PRELOADED_MODULES=1`, maps only that return code to success, with a console marker for each occurrence. It changes init semantics and must be declared in every result using it. Other errors remain errors. It is not enabled by default and is not appropriate for physical-device or performance validation.

The unadapted original init reaches FlashFX and fails to discover the NAND device (`ffxblk`, -19). A faithful storage implementation still needs the GPMI/APBH/NAND path. Graphics needs substantially more than reset status: matching Vivante identity/features, memory management, command execution/interrupts, and display/IPU behavior. Audio and real-time performance also remain unverified. Instruction-count timing and host RSS must not be presented as measurements of physical CMU performance or proof of the vehicle's reboot cause.
