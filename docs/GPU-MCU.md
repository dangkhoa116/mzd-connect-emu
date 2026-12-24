# Vivante front-end and original VIP CPU experiments

The Vivante front-end probe remains a separate original-kernel experiment.
The original-MCU CPU can now replace the synthetic VIP peer in an **opt-in**
[software-system guest](MCU-SYSTEM.md). Graphics still uses Mesa on that path.

The [11 November VG/MMU/2D/IPU work](GRAPHICS-CONTROL.md) is a separate opt-in
hardware-model diagnostic: original driver probe0 with declared inputs, plus
exact synthetic draw/scanout pixels. The FE-only results below are historical
controls, not the current extent of implemented semantics.

The 3D core has its own page: [GC2000 3D subset](GPU-3D.md).

## NXP and Renesas findings

[NXP's graphics guide, section 6.2](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/imx-processors/107904/1/i%20MX_6_Graphics_Users_Guide.pdf)
describes vEmulator as desktop libraries translating Khronos GLES/OpenCL API
calls to desktop graphics APIs. It targets Windows application development;
it does not document an i.MX6 MMIO device model for the original ARM galcore
driver. The [GPU Driver and Tools table](https://community.nxp.com/t5/i-MX-Graphics-Knowledge-Base/GPU-Driver-and-Tools/ta-p/1111828)
lists BSP-specific driver/tool releases. The earlier
[profiling discussion](https://community.nxp.com/t5/i-MX-Processors/How-to-use-Vivante-GPU-tool-on-iMX6-platform/td-p/841278)
concerns generating hardware profiling files. None supplies a complete CMU GPU model.

The MCU is a separate Renesas chip. The
[R5F35MCEJFF product page](https://www.renesas.com/en/products/m16c-5m/part-details/r5f35mcejff)
identifies an **M16C/60, 16-bit** CPU, 20 KiB RAM and 256 KiB program memory.
It is not an M32C/80, V850 or another ARM core. GNU names its combined
R8C/M16C/M32C simulator directory `m32c`; select `-m m16c` for this chip.
The [M16C/5M hardware manual](https://www.renesas.com/en/document/mah/m16c5m-group-m16c57-group-users-manual-hardware)
defines the reset values and CAN register subset used here. The
[M16C software manual](https://www.renesas.com/en/document/mah/m16c60-m16c20-m16ctiny-series-software-manual)
defines the CPU corrections and context instructions below.

## GPU: original-driver control flow

QEMU patch `0007` adds opt-in `cmu-gpu-fe-probe` to the existing i.MX6 register
banks. The shared `src/gpu-fe.h` executes a bounded control subset:

- WAIT yields; LINK fetches again from guest RAM, observing subsequent CPU
  patches. NOP advances and event-disabled END stops.
- Aligned fetches obey the prefetch count and guest DRAM bounds. A tick executes
  at most 64 instructions, bounding LINK-only cycles. WAIT polling uses 1 ms
  virtual timers; this is not GPU cycle timing.
- State loads, draws, events, MMU commands and unknown opcodes stop without
  successful completion or IRQ. No chip identity/features are invented.

Build with `scripts/build-qemu.sh`, then add `--gpu-fe-probe` to the original-
kernel probe in [NATIVE-BOOT.md](NATIVE-BOOT.md). `--gpu-reset-probe` retains
its separate inert capture-only behavior.

The original 4.6.9.9754 galcore startup submitted WAIT/LINK, then replaced WAIT
with END during teardown. The new model executed the real memory stream and
stopped after **183 control instructions**, without an IRQ. Native `galcore.0`
still failed to bind with **-22**. This verifies FE control flow, not rendered
pixels or a successful GPU job. The original-init probe reached its 90-second
wall bound without completing boot. Identity/features, MMU, state/2D/3D
execution, completion interrupts and display/IPU remain missing.

The host check exercises a self-loop, a CPU-updated LINK target, NOP/END,
prefetch exhaustion, alignment, integer bounds, inaccessible memory and
rejection of draws, state loads and event-enabled ENDs:

```sh
gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined \
  tests/gpu-fe.c -o /tmp/cmu-gpu-fe-test
ASAN_OPTIONS=detect_leaks=0 /tmp/cmu-gpu-fe-test
```

## MCU: supplied VIP code on GNU M16C

The update's `vip/e0000000002.dat.gz` is a Motorola S-record. Extraction
validates record lengths/checksums, conflicting overlaps, the 20-bit address
bound and the reset target. The tested image contains 253,943 data bytes.
The reset vector at `0xFFFFC` selects user boot code at **0x10000**. The
S-record termination address is not used as the reset PC.

Keep generated firmware under ignored `local/`:

```sh
python3 scripts/prepare-mcu-image.py --firmware-up /path/to/firmware.up \
  --out local/vip-image
curl -fL https://ftp.gnu.org/gnu/gdb/gdb-13.2.tar.xz -o local/gdb-13.2.tar.xz
python3 scripts/build-mcu-sim.py --source-archive local/gdb-13.2.tar.xz \
  --out local/mcu-sim --jobs 3
python3 scripts/run-mcu-probe.py --simulator local/mcu-sim/build/sim/m32c/run \
  --image local/vip-image/vip.mot --can-modes --gpio-input 255 \
  --timer0-instruction-ticks --steps 5000000 --out runs/vip-cpu
```

Build prerequisites: host C/C++ compiler, GNU Make, Python, Git and zlib/zstd
development libraries. The SHA-pinned GDB source is extracted and patched in a
fresh tree. `MAKEINFO=true` skips documentation generation. The builder runs
CPU conformance checks. Runner exit **2** denotes a bounded diagnostic,
including an unsupported register or instruction limit; it never denotes
complete MCU boot. Exit 3 denotes missing evidence or timeout.

Board mode disables GNU's generic UART and host semihosting: `0x400` is RAM on
this MCU, not a host syscall port. RAM ends at `0x53FF`; reserved gaps, unknown
SFR reads and flash writes stop. Most configured SFRs are diagnostic byte
latches rather than complete peripherals. Write protection, PLL locks and
clock transitions are unimplemented; undefined reset bits choose zero. CAN
reset/halt/sleep, mailbox/FIFO, filters, search and interrupt transactions follow
the bounded [CAN model](MCU-CAN.md), with explicitly supplied frames/ACK peers.
GPIO direction selects output latches or an explicit synthetic input byte;
without that scenario, an unconnected input stops.

Optional Timer A0 supplies one source tick per instruction, reload and TA0IR.
The board arbiter delivers enabled peripheral interrupts above IPL, with the
hardware tie order from figure 12.8 of the M16C/5M manual. LDIPL updates FLG
bits 14..12. This is **not a frequency or instruction-cycle model**; WAIT,
watchdog expiry, PLL transitions and most other timer modes remain incomplete.

The CPU/context corrections are enabled only in board mode:

1. Preserve the 20-bit operand address for JMPI/JSRI dsp20[An].
2. Byte ADD/SUB-family sources targeting A0/A1 produce a 16-bit address result,
   with a zero-expanded byte source and 16-bit carry/flags. The previous byte
   truncation changed the real stack pointer calculation `379B-10` into `008B`.
3. An interrupt frame contains PC low16, FLG low8, then **FLG high nibble in
   bits 7..4 and PC high nibble in bits 3..0**. Select the correct stack before
   pushing, and advance it before REIT restores U. An independently constructed
   frame with final byte `6B` restores PC `B1234` and FLG `60C1`.
4. LDCTX/STCTX ROM table byte 0 is the register mask; byte 1 is the SP correction.
   Fixed two-byte slots remain for unselected registers. GNU left these
   instructions unimplemented. The earlier board hooks reversed these table
   bytes and the frame nibbles; those were model errors, not missing devices.

`tests/mcu-core.c` checks actual instruction decoding, independent REIT frame
bytes, INT stack selection, byte arithmetic/carry, LDIPL, high-address jumps,
sparse context slots and ordinary RAM without semihosting. The tests contain
no vendor instructions copied from firmware.

The board now implements a bounded E2dataFlash command engine (read, program,
erase, ready/error bits, IRQ and a separate snapshot bank), buffered SS0 SPI
and SS0-triggered DMA0..3 register subsets. The four-tick flash completion is
synthetic; ECC correction and persistent vehicle settings are not implemented.
Invalid erase/program addresses set error status rather than aliasing memory.
Clock/control writes and unsupported peripherals mostly retain explicit byte
latches; unknown SFR reads still stop. CAN implements the documented subset in
[MCU-CAN.md](MCU-CAN.md); LIN reset latches do not implement LIN frames.

`tests/mcu-peripherals.c` checks flash contents and sticky errors, SPI overrun/
TEND/double buffering, 20-byte DMA boundaries and final TX bytes after DMA
underflow, repeat reload and interrupt priority/masking. The clean builder runs
both suites plus the independent sanitized CAN suite and records source,
patch, hook, CAN model and test hashes.

A standalone explicit SPI master can read a local byte file:

```sh
python3 scripts/run-mcu-probe.py --simulator local/mcu-sim/build/sim/m32c/run \
  --image local/vip-image/vip.mot --can-modes --gpio-input 255 \
  --timer0-instruction-ticks --spi-input /path/to/master-bytes.bin \
  --spi-word-ticks 8 --spi-frame-gap-ticks 65536 \
  --steps 5000000 --out runs/vip-spi
```

This master waits until instruction 1,500,000, then clocks 20-byte bursts.
Intervals are explicit instruction ticks, not recovered vehicle timings. Raw
file input does not wait for firmware DMA readiness. Slow words (32/64 ticks)
can let the firmware disable transmission before the final bytes; too-short
frame gaps can clock unarmed buffers. Those failed cases remain recorded.
The live peer instead waits for firmware SS0 RX/TX and both DMA buffers to be
armed before accepting each master request; this is a diagnostic scheduling
adapter, not the missing physical GPIO wire/edge model.

The earlier [context-stop capture](../results/2026-10-20/hardware/mcu.json)
remains historical evidence. Its unsupported read at `0x008D` resulted from
invalid context construction. After the corrections, unchanged original code
enters the same application at **0xC607E, attempt 681,036**, runs thousands of
context switches and exchanges checksummed frames with original Linux VIM.
See [MCU-system reproduction and results](MCU-SYSTEM.md). Firmware S-records,
CPU traces, binaries and private settings remain under ignored local paths.
