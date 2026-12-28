# Experimental QEMU device patches

Target: QEMU v10.0.13, commit `98f88efe8f07067667b8d9b1a5ce9551d34036c1`.

These modifications to QEMU are distributed under **GPL-2.0-or-later**, following the modified upstream files. The repository's MIT license does not replace the upstream QEMU license. Obtain full upstream source/license from https://github.com/qemu/qemu/tree/v10.0.13; build-qemu.sh downloads that source. No compiled QEMU binary is included.

- `0001`: ANATOP TEMPMON conversion control, SET/CLR/TOG aliases, read-only result, powerdown invalidation. Returns an immediate **fixed synthetic raw code 1563**. No thermal dynamics, calibrated die temperature, conversion timing or alarm IRQ fidelity is claimed. Register bit definitions were cross-checked against https://github.com/torvalds/linux/blob/master/drivers/thermal/imx_thermal.c.
- `0002`: CAAM control MMIO and two-step flush/reset handshake for job rings. It deliberately advertises **zero available input slots** because cryptographic job execution is unsupported. It does not synthesize successful encryption, randomness or completed descriptors. This is startup/control scaffolding, not a complete CAAM emulator. Reset protocol was compared with the original kernel disassembly and https://github.com/torvalds/linux/blob/v3.4/drivers/crypto/caam/jr.c.

- `0003`: stable USDHC device IDs for explicit SD-card attachment on the CMU-used USDHC3 bus. Storage remains an SD adaptation, not NAND emulation.
- `0004`: optional `cmu.vip-stub` SPI/GPIO protocol probe, disabled by default. Enable with `-global driver=cmu.vip-stub,property=enabled,value=on`. Supplies synthetic initial/ACK/heartbeat framing; no VIP firmware execution, CAN/LIN, watchdog or power-sequencing fidelity. Limited to 64 transmitted-packet log entries.
- `0005`: optional inert 3D/2D/VG GPU reset/idle diagnostic, disabled by default. Enable with `-global driver=fsl-imx6,property=cmu-gpu-reset-probe,value=on`. No chip identity, GPU command execution, memory management, completion IRQs or rendering. Captures up to eight bounded command-stream prefixes per bank from guest DRAM for diagnosis. Control responses are explicit scaffolding for finding the next boot barrier, not successful graphics emulation.
- `0006`: optional GPT counter/virtual-clock and late OCR1 compare logging, disabled by default. Enable with `-global driver=imx6.gpt,property=cmu-clock-probe,value=on` or `probe-system.py --clock-probe`. Records at most eight clock events and eight past-deadline writes with complete-line stop markers. Gaps of at least ten virtual seconds between counter reads are observations; natural wraps after long elapsed time are excluded from the backstep alarm. It changes no counter arithmetic, frequency, IRQ or timeout semantics. Diagnostic state is reset on device reset and is not migrated. A past compare may be intentional guest behavior; this is observation of a remaining live-clock fidelity problem, not a timer fix.

- `0007`: optional `cmu-gpu-fe-probe` executes a bounded WAIT/LINK/NOP/event-disabled-END control subset from guest DRAM. The shared interpreter is copied from MIT `src/gpu-fe.h`; QEMU integration remains GPL-2.0-or-later. Unknown state/draw/MMU/event commands stop with no completion IRQ. No identity/features or graphics output. WAIT polling is diagnostic virtual-time scheduling, not GPU cycle timing. Original galcore executes a loop and teardown END but still fails device probe -22.

The numbered QEMU patches do not implement full Vivante rendering or IPU. None changes the firmware kernel or skips its initcalls. These are boot investigations, not physical-device performance claims. Migration/reset coverage for added diagnostic state is incomplete; use fresh VM starts.

- `0008`: optional `cmu-gpu-2d-model-probe` uint32 property, default zero.
  Supplies only core 2D's read-only chip-model word at offset 0x20 for explicit
  classification experiments. It does not recover a physical chip identity,
  implement the named chip, add revisions/features or produce completion IRQs.
  The 0x320 control passes the original driver's type-2 check and exposes the
  next VG RestartCommand failure; see [original galcore tracing](../docs/GALCORE-TRACE.md).

`gdb-13.2-m16c-board-probe.patch` is separate from the numbered QEMU series and is **GPL-3.0-or-later**, following GNU GDB 13.2. `build-mcu-sim.py` fetches no firmware and applies it to SHA-pinned upstream source. Board hooks and CPU conformance tests carry the same explicit SPDX license. See [MCU execution and limits](../docs/GPU-MCU.md). No GNU simulator binary is distributed.

- `0009`: opt-in `cmu-gpu-vg-control-probe`, defaultfalse. Separate VG FE2.0
  STATE/FETCH/CALL/RETURN/END, event mask/read-to-clear ACK, VG IRQ and legacy
  MMU command reads. Bit28 selects this **partial diagnostic**; RESTART and VG
  drawing still stop without completion. This is not full support for the
  advertised feature. Shared GPL2+ model headers are copied by the installer.
- `0010`: opt-in `cmu-ipu-scanout-probe`, defaultfalse. Linux4.19-derived IPUv3H
  channel23 CPMEM, explicit enable/ready trigger and RGB32/RGB565 console
  pixels. Unsupported frames retain ready/old pixels. No original CMU register
  match, DI/DC timing, EOF interrupt or automatic buffer scheduling claim.
- `0011`: opt-in `cmu-gpu-2d-draw-probe`, defaultfalse. GenericFE2D LOAD_STATE,
  restricted PE20 CLEAR/opaque BLIT, real DRAM writes and event IRQs. Commands
  can use legacy MMU; pixel buffers must be physical. All destination RAM is
  validated/pinned and sources read before commit; faults do not complete.
- `0012`: original VG PowerStall EVENT30 is a valid completion source. Actual
  statusbit30 reaches the original handler/waiter; bus-error31 and TSOverflow0
  are not synthesized. Original driver probe0 is now observed with explicit
  synthetic2D + partial VG mode. Full rendering is still unvalidated.

Exact scope, source evidence, tests and reproduction:
[GRAPHICS-CONTROL.md](../docs/GRAPHICS-CONTROL.md).

- `0013`: original-library command observation, LOAD_STATE legacy MMU setup,
  explicit synthetic2D feature word(default0), selectable PE10/PE20 decoding
  and actual draw counters. Synthetic bit9 admits the original hardware2D API
  route; it does not recover physical features.
- `0014`: PE2D coherent-cache flush and matching FE1→PE7 semaphore/STALL;
  known filter coefficient storage, with filtering still unsupported.
- `0015`: original disabled conversion/tile-status setup, configuration
  latches and destination/op/rectangle attribution for actual draws.
- `0016`: default-off `cmu-gpu-2d-captured-setup-probe`. A strictly bounded
  compatibility interpretation for original0x1324=30003 and DESTbit31. Field
  meanings remain unresolved; matching pixels are not hardware validation.
- `0017`: default-off `cmu-gpu-event-control-probe` for generic FE MMU/event
  control only, including original process teardown. Unsupported3D work stops
  before a later event. Also tightens the preset to exact ARGB CLEAR/BLIT
  configurations80000006/80002006.

[Original API workload, controls and limitations](../docs/LIBGAL-WORKLOAD.md).

- `0018`: replaces the historical0016 preset with documented DEBlockSize and
  line/mono walker state. Retains raw fields for the existing strict linear
  CLEAR/BLIT subset; rejects invalid exponent bounds, LINE/mono and other
  unsupported modes. The deprecated preset property is accepted but unused.
- `0019`: VR setup/kernel/geometry decoding only. Recognized two-pass plans
  are logged; every executable kick still stops before pixels or later events.
  Masked START is a no-kick. No speculative zero-source filtering is enabled.

[Current field evidence, filter boundary and checks](../docs/FILTER-BLIT.md).

- `0020`: separate default-off `cmu-gpu-vr-unit-copy-probe`, requiring the draw
  probe. Documented PE10 linear ARGB unit-factor/all-phase center-delta copies
  use transactional RAM writes; only a later guest EVENT signals completion.
  General FIR and the scaled K9 warm-up remain unsupported. Both spans must
  pin to canonical writable machine RAM with exact offsets; existing2D reads
  and prepares also reject noncanonical/readonly/MMIO mappings.

[Unit-copy evidence, tests and remaining fidelity limits](../docs/VR-UNIT-COPY.md).

- `0021`: PSCI SYSTEM_SUSPEND for TCG guests, with wake-up by the PL031 alarm,
  a pending interrupt or QMP `system_wakeup`. Refused while another CPU is on.
  Generic ARM virt platform only; no i.MX6 power domain is modelled.

[Suspend checks and limits](../docs/DEVICE-LAB.md#kernel-suspend-and-rtc-wake).

- `0022`: default-off `cmu-gpu-vr-filter-approx`, scaled FilterBlit with assumed
  edges and rounding. Lets the original 2D warm-up finish; not a hardware result.

[Approximate scaling](../docs/VR-UNIT-COPY.md#approximate-scaling-a-separate-option).

- `0023`: default-off `cmu-gpu-3d-probe`, a functional GC2000 subset for core 0
  that runs original EGL/GLES2 command streams. Identity from a public table.

[3D subset, checks and limits](../docs/GPU-3D.md).

- `0024`: default-off `cmu-gpu-2d-raster-probe` (GC320 identity, PE2.0 2D engine)
  and `cmu-ipu-refresh-probe` (60 Hz flips and interrupts). Original Winston and
  Opera draw the screen with them. Identity from a public table.

[Compositor and Opera, checks and limits](../docs/GPU-COMPOSITOR.md).

- `0025`: IPU buffer-ready and current-buffer registers follow the driver's
  write-one-to-clear restart. Only with `cmu-ipu-refresh-probe`.

[Home on the modelled GPU](../docs/GPU-COMPOSITOR.md#home-23-december-2026).

- `0026`: default-off `cmu-ipu-overlay-probe`, IPU foreground channel, display
  processor mixing and the image converters. Needs `cmu-ipu-refresh-probe`.
- `0027`: default-off `peer` property of `cmu.vip-stub`: answers the two VIP
  requests that hold back the original VBS and system services.

[Video under the HMI](../docs/GPU-COMPOSITOR.md#video-under-the-hmi-23-december-2026).

- `0028`: default-off `cmu-vpu-probe`, the VPU registers and a bounded H.264
  decoder (I and P pictures) for the original `libvpu` and `vpudec`.

[H.264, checks and limits](../docs/GPU-COMPOSITOR.md#h264-on-the-modelled-vpu-23-december-2026).

- `0029`: `cmu-gpu-threads`, host threads for the 3D and 2D models of `0023` and
  `0024`. 0 (default) chooses up to 8, 1 draws without them; same pixels.

[Speed](../docs/GPU-3D.md#speed).

- `0030`: a serial port keeps host input until there is room, so no byte is lost
  after the 31st; the pin settings (IOMUXC) are stored, and the two USB power
  outputs can be read back as their SION bit asks. Always on.

[Add-on lab](../docs/ADDON-LAB.md).

- `0031`: default-off `tuner` property of `cmu.vip-stub`, a stand-in AM/FM tuner with
  made-up stations (`src/tuner.h`). With `peer`, waiting messages now go out within
  3 ms instead of 50, or the car's own requests arrive half a minute late.

[Radio, checks and limits](../docs/RADIO.md).

- `0032`: `vendorid` and `productid` of `usb-storage`, default 0 (QEMU's own numbers).
  The car's navigation service accepts only the SD card reader of the car's USB hub.

[Navigation](../docs/NAVIGATION.md).

- `0033`: a made-up reverse camera: ADV7182 video decoder on I2C, camera interface,
  deinterlacer of the display unit, gear pin. `cmu-camera-probe`, off by default.

[Reverse camera](../docs/CAMERA.md).

- `0034`: `cmu.vip-stub` property `hud`: the stand-in VIP says that a head-up display is
  fitted and keeps the last 128 frames the original services send to it (`hud-log`).

[Sound and head-up display](../docs/ADDON-LAB.md#reading-sound-and-hud).

- `0035`: with `peer`, the stand-in VIP calls the guest as the original controller program
  does: at once after a frame with content, else every 6 ms (was 3 and 50).

[How it was measured](../docs/ADDON-LAB.md#two-senders-on-one-hud).

- `0036`: the SD card reads 128 KiB from the host at a time. A write to that place, a new
  card or a restored state drops what was read ahead.
- `0037`: blocks of translated code stay findable after a TLB flush. The guest flushes at
  almost every change of process, and QEMU then searched its whole table again. Also a larger
  jump cache, and no wake-up for timer lists that are empty.

Both change the host's speed only. [Speed](../docs/GPU-3D.md#speed).

- `0038`: `usb-net` may be put in a port that only takes high speed, as those of the i.MX6
  model do.

[Network and sound](../docs/DESK.md#network-and-sound).

- `0039`: the serial port asks for more input when its FIFO is empty, not after each byte. A stream
  otherwise kept the guest in its interrupt.

[Bluetooth phone](../docs/PHONE.md).
- `0040`: the kernel reads the GPT counter and writes counter + delay as its next wake-up. Another processor
  can run in between here, so the target is already in the past, and the GPT stays silent until its
  counter wraps (195 s). If the processor that keeps the time sleeps then, `jiffies`, the sound card
  and the whole car stand still for seconds. Now a target that the counter passed between the read and
  the write of one processor interrupts at once, as on the chip. Other targets in the past still do not.
  `scripts/check-gpt-clock.py` tests both.
- `0041` adds opt-in generation tags to the ARM jump cache on 64-bit hosts.
  With `CMU_TCG_LAZY=1`, a full TLB invalidation retires the current generation.
  A stale entry must pass the usual physical-page and CPU-state checks before
  reuse. Page invalidations and code removal still clear pointers. See
  [Speed](../docs/GPU-3D.md#speed) and `scripts/check-tcg-arm.py`.
- `0042` adds optional ARM instruction-counting I/O hints. With
  `CMU_TCG_IO=1`, repeated device accesses can end their translation block
  at the I/O instruction. Device reads and writes still go to the device.
  `scripts/check-tcg-arm.py` compares GPT reads, writes and replay counts.
- `0043` shortens ARM jump cache lookups with `CMU_TCG_LOOKUP=1`. It checks
  the translation state and generation on each hit. The regular dispatcher
  handles breakpoints, single stepping and execution logs. See the ARM and
  Thumb checks in `scripts/check-tcg-arm.py`.
- `0044` skips a stale ARM jump-cache candidate when its offset within
  the page differs from the requested instruction. This runs only on
  misses in the optional `0043` path. Matching candidates still need the
  full physical-page and translation-state checks.
- `0045` saves the local radio, display, GPU, UART and timer state for
  `CMU_HOME_CACHE=1`. Only idle Home checkpoints from the same build are supported.
- `0046` lets `CMU_GL=1` try a host OpenGL converter for IPU scanout.
  The CPU converter handles missing drivers and unsupported frames.
- `0047` preserves both Cortex-A9 coprocessor register banks when loading
  and saving a local Home checkpoint with `CMU_HOME_CACHE=1`.
