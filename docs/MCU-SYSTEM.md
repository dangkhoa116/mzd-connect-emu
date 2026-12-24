# Original MCU firmware connected to original Linux VIM

This opt-in path connects two instruction simulators: the unchanged VIP
M16C/60 S-record and original ARM VIM/VBS/MMUI userspace in the generic Linux
guest. It replaces the synthetic VIP application peer. The GPU remains Mesa
software rendering; the original CMU kernel and physical MCU timing are not
reproduced. The default [software-system baseline](SOFTWARE-SYSTEM.md) retains
its synthetic peer and established HomeScreen capture.

## Data path

```mermaid
flowchart LR
  VIM[Original ARM VIM] --> SPI[Lab Linux SPI module]
  SPI <--> B[Byte forwarding adapter]
  B <--> V[QEMU virtio serial / local Unix socket]
  V <--> S[SS0 shifter / DMA / interrupt model]
  S <--> M[Original M16C firmware and RTOS]
```

`src/mcu-vip-bridge.c` forwards bytes; it implements no vehicle, TAU or VBS
application responses. The original firmware constructs outgoing payloads,
checksums, ACKs and readiness responses. Its independently supplied program
and separate E2dataFlash snapshot remain private, with no firmware patches.
The existing external kernel module's transport ABI is only a lab interface.

Timing and readiness are explicit adaptations:

- The guest offers a transfer slot every 100 ms. This is synthetic, rather
  than an emulated MCU-to-CMU GPIO edge.
- The host master waits for SS0 RX/TX, a filled shifter and a newly armed
  20-byte receive DMA buffer. It then clocks one byte per eight simulated
  instructions, with at least 65,536 instructions between packets.
- CPU/peripheral time pauses while an armed MCU awaits the next host packet.
  It can continue running to rearm the buffers. There is no wall-clock/cycle
  synchronization between the two processors.
- Timer A0 and flash command completion use diagnostic instruction ticks.
  GPIO inputs are all-high in this scenario. CAN mailbox/FIFO and IRQ modeling
  accepts explicit [input frames and ACK peers](MCU-CAN.md); none is attached
  by default. LIN has no external nodes.
  Flash settings are a volatile snapshot and ECC is incomplete. Watchdog
  expiry, reset/power sequencing and physical SPI edges are not complete.

These choices are required when interpreting protocol, memory and GUI results.
Do not use this run as a vehicle CPU/GPU or reboot performance measurement.

## Reproduce

Follow [GPU-MCU.md](GPU-MCU.md) to build the SHA-pinned GNU simulator and
extract a validated local `vip.mot`. CPU, board and CAN suites must pass.
Follow [SOFTWARE-SYSTEM.md](SOFTWARE-SYSTEM.md) for independently supplied
firmware, the metadata-preserved offline root image, Mesa and pinned external
backend. The current kernel profile includes `CONFIG_VIRTIO_CONSOLE=y`.
Build the kernel and all device modules together; an older kernel without the
virtio console is unsuitable for this bridge.

```sh
python3 scripts/build-software-kernel.py \
  --source-archive local/software-inputs/root/usr/src/linux-source-6.1.tar.xz \
  --out local/mcu-linux
python3 scripts/prepare-software-system.py \
  --firmware-root "$CMU_FIRMWARE_ROOT" \
  --base-initramfs local/base-sd/initramfs-7.gz \
  --root-image local/rootfs-metadata.ext2 --mesa-root "$CMU_MESA_ROOT" \
  --kernel-root local/mcu-linux/package \
  --kernel-release 6.1.176-cmu-soft --kernel-build local/mcu-linux/build \
  --dependency-root local/software-inputs/root --upstream local/software-upstream \
  --vehicle-services --mcu-bridge --intro-race-fix --startup-diagnostics \
  --guest-seconds 90 \
  --out local/mcu-guest
python3 scripts/run-software-system.py \
  --qemu local/qemu-build/qemu-system-arm \
  --kernel local/mcu-linux/package/boot/vmlinuz-6.1.176-cmu-soft \
  --initrd <initrd-from-local/mcu-guest/guest.json> \
  --root-image local/rootfs-metadata.ext2 --mesa-image local/mcu-guest/mesa.ext2 \
  --audio-devices --mcu-simulator local/mcu-sim/build/sim/m32c/run \
  --mcu-image local/vip-image/vip.mot --mcu-steps 200000000 \
  --seconds 240 --out runs/mcu-system
python3 scripts/analyze-software-system.py \
  --serial runs/mcu-system/serial.log --out runs/mcu-system/evidence
python3 scripts/extract-startup-diagnostics.py \
  --serial runs/mcu-system/serial.log --out runs/mcu-system/private
```

Use fresh output directories and a short path for the Unix socket. The guest
has no network device; the socket is local only. Both filesystem disks use
QEMU snapshots. The runner isolates MCU environment variables, validates the
S-record, bounds instruction count and host time, and closes both processes.
`mcu.log`, `serial.log`, `mcu-link.json` and `probe.json` remain local. Only
sanitized measurements and selected images are suitable for publishing.

The guest startup marker `MCU_HELLO_ACKED` requires observed hello frames and
ACKs in both directions. The runner additionally checks complete frame counts,
checksums, selected original VIM errors, original MMUI startup/health context,
process liveness and clean socket closure. It does not assert HomeScreen or a
complete MCU. Inspect the captured UI separately.

`--startup-diagnostics` is optional and read-only. It exports gzip/base64 blocks
of bounded service logs and process maps at the final observation. Winston's
repaint output goes to its own local log so it cannot corrupt these UART
blocks. The extractor checks base64, gzip, duplicate names and decompression
bounds, then publishes its output directory only after every block validates.
Its `summary.json` contains selected startup event times; `normal_state_observed`
does not assert a visible HomeScreen. Raw logs/maps remain private.

Use `--mcu-steps` to select a separate instruction ceiling up to one billion
(default 100 million), in addition to the host wall-time limit. A longer guest
observation can otherwise exhaust the MCU ceiling before the UI capture.
Neither instruction count nor elapsed host time measures CMU performance.

The original system service exposes a TAU wait argument. The builder's optional
`--tau-timeout-ms` changes that argument in the disposable lab configuration
and records the override; it leaves the original 5,000 ms default when omitted.
It is useful for testing event ordering while TAU hardware is absent. It does
not emulate TAU, send a connected response, change system state directly, or
patch the system service executable. Preserve both the default and override
results when assessing startup reliability.

## Evidence and remaining work

[2026-10-21 CAN/startup evidence](../results/2026-10-21/mcu-can-startup/)
records a clean build with all three suites, original firmware CAN FIFO/ISR
delivery and an original-MCU HomeScreen. This does not establish that injected
CAN fixes startup: a no-CAN control also enters Normal in some schedules, and
the default 5-second TAU wait still has a black-screen counterexample after
90 seconds. With `--tau-timeout-ms 10000`, the no-CAN control enters Normal
after Audio Manager is ready and displays the complete HomeScreen. This is an
explicit configuration for the lab while the TAU node is absent.

In the failed default run, boot-finished precedes TAU timeout, which precedes
Audio Manager readiness. The system waits for TAU at boot-finished; its timeout
handler returns while Audio Manager is absent. Inspection of the unchanged
system service corroborates that branch. A successful earlier default run
received boot-finished just after the timeout and entered Normal immediately.
The default is not changed and the override does not claim TAU connectivity.

[Recorded results](../results/2026-10-20/mcu-system/) include a clean build,
original CPU/peripheral checks, a successful bounded live link and earlier
failures. The original application begins at `0xC607E`; its scheduler and DMA
continue while the Linux guest runs. VBS readiness is an actual firmware
response rather than the earlier synthetic service's response.

The remaining hardware work is complete CAN/LIN traffic and TAU nodes, GPIO wire
mapping and edge delivery, MCU clock/WAIT/watchdog/reset/power behavior, full
E2dataFlash semantics, and coverage of untested CPU/peripheral operations.
Vivante remains a separate major gap: identity/features, MMU, command state,
2D/3D/shader execution, completion IRQ and display/IPU. See the bounded GPU
experiment in [GPU-MCU.md](GPU-MCU.md). Neither a successful SPI handshake nor
a running browser closes those gaps.
