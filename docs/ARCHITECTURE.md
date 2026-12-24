# Architecture and fidelity

The diagram/table below describe the original **user-mode workload**. The newer
[software-system guest](SOFTWARE-SYSTEM.md) runs original Winston, NativeGUI,
C MMUI, VBS and audio services in one ARM Linux guest, with declared software
peripherals and an optional firmware intro correction. Its guest `/proc` RSS
can be measured per process. It still uses a different kernel and CPU renderer;
it is separate from both this bridge and the original-kernel hardware probe.

```text
Host HTTP fixture ── JS/CSS + replay packets ──► Original ARM Opera / Presto
                                                      │
                                             QEMU Cortex-A9 user-mode
                                                      │
                                        Mesa EGL / GLES llvmpipe (ARM)
                                                      │
                                       Wayland shared-memory buffers
                                                      │
                                      Host legacy IVI bridge (C)
                                                      │
                                            800×480 frame capture
```

| Layer | Fidelity / differences |
| --- | --- |
| Browser engine | Exact original ARM executable, Opera 12.10 / Presto 2.12.362; unchanged |
| CPU | ARM Cortex-A9 instruction model, not cycle-accurate execution |
| Firmware resources | Original Opera resources, fonts and available JCI libraries loaded locally; not complete native service execution |
| libc | glibc 2.31 replaces firmware 2.11.1 to run modern software graphics |
| Fonts | Same firmware Tipperary file via webfont; differs from native font discovery |
| GPU | Mesa 20.3.5 llvmpipe by default; softpipe diagnostic option, not Vivante hardware or galcore |
| Window system | Minimal wl_compositor/wl_output/wl_seat + legacy wl_ivi interfaces; 17 ms callback timer |
| IVI shell | Object creation and selected geometry notification only; no full shell/input/animation semantics |
| Framework | Minimal mocked current app/context and feed; no complete native MMUI or DBus |
| CarPlay | Mocked context string only; no real video/audio/USB/decoder |
| Kernel | Host kernel, QEMU user-mode; firmware kernel 3.0.35 and galcore module are not running |
| Resource limits | No CMU memory/cgroup/watchdog reproduction |

## Loader arrangement

Running ld-2.31.so directly as QEMU's main executable can collide with the original Opera executable's fixed mappings: the loader occupied 0x400000 inside Opera's range roughly 0x8000–0xc20000. Instead, execute Opera normally with QEMU `-L` pointing to the generated runtime root. Its `/lib/ld-linux.so.3` points to the modern ARM loader; other firmware resources remain linked from the original root.

Modern ARM library directories precede `/jci/lib:/usr/lib:/lib` in guest LD_LIBRARY_PATH. Mesa vendor JSON, DRI search path, the selected software renderer and EGL Wayland platform are explicitly selected. The original vendor expects `libwayland-egl.so.0`; a local alias to Mesa's `.so.1` provides the window helpers. All adaptation stays in local runtime/profile files.

## Legacy protocol bridge

Modern Weston IVI exposes `ivi_application`; the firmware Opera expects older `wl_ivi`, `wl_ivi_shell` and `wl_ivi_input_shell`. Metadata was inspected in the original libraries to reproduce interface declarations. The bridge accepts shm buffers produced by Mesa, copies actual buffer pixels to frame.raw and records dimensions/stride/format. It does not synthesize a picture from DOM telemetry.

This is experimental protocol scaffolding. It is not a hardened compositor. Surface/buffer lifetime handling and callbacks need more coverage before interactive or multi-client use. Run locally with trusted firmware/workloads.

## Measurement boundaries

The separate [native daemon workload](DAEMON-MEMORY.md) uses the original kernel, libc and ARM Lua inside the full-system SD guest. Its process RSS comes from the guest `/proc`, so host QEMU/JIT memory is excluded. GPS is synthetic and native GUI/audio/LDS services are absent; these measurements must not be combined with the user-mode Opera RSS as though they came from one complete CMU.

Host `/proc` CPU ticks and RSS belong to the QEMU process, including emulator/JIT, modern libraries and software rendering. They cannot be reported as CMU CPU or Opera RSS on the car. The bridge runs separately, so its CPU and capture I/O are also outside those browser samples. Report fresh-profile vs warm-profile conditions and keep renderer, packet cadence and capture policy identical in comparisons. Short tests cannot establish the absence of an unbounded leak.

## Full firmware completion criteria

There is no defensible percentage of complete CMU emulation from a boot screen
or a count of implemented registers. These are separate validation boundaries:

| Boundary | Current evidence | Needed for hardware fidelity |
| --- | --- | --- |
| Original firmware userspace | Opera/MMUI/VBS/NativeGUI/audio services run in a generic ARM Linux guest | Repeatable interactive startup and lifecycle behavior against a CMU reference |
| Original VIP MCU | Original scheduler, contexts, flash subset, SPI/DMA, CAN register/FIFO/IRQ subset | Remaining CPU/device operations, clock/WAIT/watchdog, reset/power, GPIO wires and real bus protocols |
| Original kernel/init | Kernel boots, adapted SD root runs diagnostics, native VIM starts | Original init and complete services/UI on the modeled i.MX6 devices |
| Vivante | Partial VG/events, legacy MMU, bounded2D/IPU; original driver probe0 with declared controls; original API pixels under an unverified captured-setup preset; [GC2000 3D subset](GPU-3D.md) with original GLES2 pixels | Resolve captured fields, filtering, virtual pixel buffers, the rest of 3D and VG; validate original userspace rendering and display scheduling |
| Display and audio | CPU compositor output and silent HDA/loopback compatibility devices | IPU/display timing, actual audio path, TAU/CarPlay/USB and recovery under load |
| Memory/reboot investigation | Guest RSS and original logs can be observed | Matched vehicle kernel/driver allocation behavior, RAM pressure, watchdog/reset causes and repeated workload traces |

The [original MCU integration](MCU-SYSTEM.md) and [CAN transactions](MCU-CAN.md)
advance individual boundaries. They do not validate physical performance or
prove that a vehicle reboot is caused by a particular process.
