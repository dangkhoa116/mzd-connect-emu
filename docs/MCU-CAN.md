# MCU CAN register and interrupt model

`src/mcu-can.h` adds a bounded classical-CAN peripheral subset to the original
M16C firmware path. It is based on section 25 of Renesas
[R01UH0099EJ0110, M16C/5M hardware manual](https://www.renesas.com/en/document/mah/m16c5m-group-m16c57-group-users-manual-hardware).
This replaces the previous control/status-only CAN model. It is not a TAU
application model or a physical CAN controller timing model.

## Implemented transactions

| Block | Behavior |
| --- | --- |
| CAN0 / CAN1 | Register banks at `0xD500` / `0xD200`, control at `0xD7C0` / `0xD4C0` |
| Mailboxes | 32 normal-mode slots, 24 in FIFO mode; standard/extended IDs, RTR, DLC, payload and timestamp |
| Acceptance | Eight masks, mask-invalid selection, ID format, lowest matching receive mailbox, one-shot and overwrite/overrun |
| FIFO | Four receive and four transmit entries; RX window mailbox 28, TX window mailbox 24; pointer writes, counts, warning/full/empty/lost flags |
| Status | Read-only controller status, write-zero-clear mailbox flags, message-search and channel-search encoder |
| AFSR | Standard-ID row/one-hot-column conversion on the high-byte write |
| Interrupts | Normal RX/TX and FIFO RX/TX, MIER selection, CAN1 shared-vector IFSR selection, existing IPL/tie-order arbiter |
| Transmission | Explicit virtual ACK peer, ID or mailbox priority, actual queued payload emitted before success status/IRQ |

CAN0 IRQ vectors are 53/54/55/56; CAN1 uses 43/44/45/46 with the documented
shared-source selection. Undefined mailbox RAM starts at zero in this diagnostic
scenario. Register transactions are atomic. Timestamps use the low 16 bits of
the instruction counter. With an explicit ACK peer, a pending transmission can
complete once per 32 instruction ticks; neither value is a physical CAN clock.
Without a peer, the model leaves TX pending and reports no successful completion.

Physical arbitration timing, error counters, retry/error frames, bus-off and
recovery, all reset/power cases, LIN and the TAU/CD application protocols remain
unimplemented. Some control registers still retain diagnostic latches. Tests
cover the listed subset, not all legal controller operations.

## Explicit input

Each line is `instruction bus hex-id flags hex-data`. Bus 0/1 selects CAN0/1;
flags bit 0 selects extended ID, bit 1 RTR. Data is up to eight bytes, or `-`
for zero bytes. With RTR the byte count supplies DLC; data is not delivered.
Steps must be sorted and within 0..1,000,000,000. The runner accepts at most
32 KiB and the board accepts at most 256 events. There is no implicit vehicle
feed or automatically inferred TAU-connected reply.

For example, this is an arbitrary **synthetic register exercise**, not a
recorded vehicle message or a validated TAU response:

```sh
printf '2000000 0 390 0 0101010101010101\n' > local/can-example.txt
python3 scripts/run-mcu-probe.py \
  --simulator local/mcu-sim/build/sim/m32c/run \
  --image local/vip-image/vip.mot --can-modes --gpio-input 255 \
  --timer0-instruction-ticks --can-input local/can-example.txt \
  --can-ack-peers 1 --steps 3000000 --out runs/can-example
```

For a live original-VIM guest, add `--mcu-can-input local/can-example.txt` and
optionally `--mcu-can-ack-peers 1` to `run-software-system.py`. Bit 0/1 of the
ACK mask selects an external virtual peer on CAN0/1. Keep captures containing
vehicle identifiers private. Input hashes and peer masks are recorded.

`examples/mcu-can-id-scan.txt` preserves the 24-ID experiment with eight `01`
bytes per frame. It is synthetic test input and has not established valid
application payloads for those IDs. It is intended only for the emulator.

Standalone `--trace-can` records a bounded private CPU trace after the first
accepted event, omitting this firmware's known idle loop. Do not publish that
trace: it contains original firmware instructions and memory. A received CAN
frame is evidence of peripheral delivery; it does not prove Linux received
an application-level status or that TAU is connected.

## Checks and continuation

`build-mcu-sim.py` runs the existing GNU CPU and board suites plus the independent
CAN suite with AddressSanitizer and UndefinedBehaviorSanitizer. Tests exercise
mask rejection, standard/extended/RTR selection, timestamps, one-shot rearming,
read-only/write-zero-clear status, search/AFSR, FIFO boundaries and pointer
protection, retained/overwritten payloads, IRQ thresholds, no-peer pending TX,
explicit ACK transmission and ID/mailbox priority. Build metadata records the
board, header and all test-source hashes.

The unchanged original firmware has received injected CAN0 frames through its
FIFO ISR, copied payloads into its software queue and processed them later in
its RTOS. The tested input scan has not established a TAU-connected response.
Normal-state and HomeScreen observations also vary with startup event ordering;
do not attribute them to CAN injection without a matched repeat/control.

Next useful bus work is a known-good private-bus trace or a documented TAU
transaction: replay it through these registers, verify the original firmware's
outgoing SPI status, and compare the original VBS result. Complete physical
controller/reset semantics and public-bus scenarios separately.

## SocketCAN capture

On a Linux host with an already configured CAN adapter, the receive-only
`scripts/capture-can-input.py` creates up to 256 classical frames in a fresh
private directory. Select the interface, MCU bus, capture duration and an
explicit diagnostic instruction rate. It does not configure the interface or
transmit frames, and does not establish the adapter's listen-only/ACK state.

```sh
python scripts/capture-can-input.py --interface can0 --bus 0 --seconds 10 \
  --instructions-per-second 1000000 --start-instruction 2000000 \
  --out /private/fresh-can-capture
```

Pass `can-input-private.txt` to the existing standalone `--can-input` or native
`--mcu-can-input` route. Capture arrival times are mapped to instruction slots;
that rate is not a physical CAN clock. Standard/extended IDs, RTR DLC and up to
eight data bytes are preserved. Error frames, CAN FD and invalid frames are
rejected. Hardware captures and vehicle identifiers remain private.

## Live bus

`--can-interface BUS=NAME` (`--mcu-can-interface` for the live guest) connects a SocketCAN
interface to CAN0 or CAN1 while the original VIP firmware runs, with no limit on the number
of frames:

```sh
python3 scripts/run-mcu-probe.py --simulator RUN --image vip.mot --can-modes --gpio-input 255 \
  --timer0-instruction-ticks --can-interface 0=can0 --steps 1000000000 --seconds 60 --out runs/live
```

- **Receive-only.** The firmware's own frames are counted, not sent. Put the adapter itself in
  listen-only mode (`ip link set can0 type can bitrate 500000 listen-only on`): its controller
  would otherwise acknowledge frames.
- `--can-transmit` works only with the kernel's virtual interfaces (`vcan`). Any other driver is refused:
  frames of an emulated unit have no place on a real car's bus.
- The firmware runs slower than the real chip. Frames it cannot take in time are dropped and
  counted (`can_live` in `probe.json`).

`tests/test_can_bridge.py` sends real frames over a `vcan` in a private network to the
controller model, and checks the answer and that receive-only stays silent.

`check-can-live.py --simulator RUN --image vip.mot --out DIR` puts the original firmware behind
the bridge, on two `vcan`s, in a few seconds. Firmware 74.00.333A takes made-up frames 0x390 on CAN0
with one more interrupt for each. Its own frames, on CAN1, reach the other bus only with
`--can-transmit` and a peer that acknowledges.

### The whole chain

`check-can-system.py` runs three complete guests side by side (about two minutes, 3 GB of memory): a silent bus,
receive-only, and both ways. Made-up frames on CAN1 go through the original VIP firmware and the SPI link to the
original Linux VIM and VBS. `GUEST` is made by `prepare-software-system.py` with `--mcu-bridge`
([how](MCU-SYSTEM.md)); its `guest.json` names the kernel and the images.

```sh
python3 scripts/check-can-system.py --qemu qemu-system-arm --kernel VMLINUZ --initrd GUEST/initramfs-N.gz \
  --root-image rootfs.ext2 --mesa-image mesa.ext2 --simulator RUN --image vip.mot --out runs/can-system
```

Result of 24 December 2026 (VIP firmware and Linux services 74.00.333A):

| | Silent | Receive-only | Both ways |
| --- | --- | --- | --- |
| Frames put on the bus | 0 | 21,161 | 21,098 |
| Taken by the firmware | 0 | 18,667 | 18,629 |
| Kinds of SPI message to Linux that the silent bus never gives | 0 | 29 | 29 |
| Vehicle-setting answers VBS passed on | 0 | 19 | 22 |
| Firmware frames that reached the bus | 0 | 0 | 69 |

The SPI link stayed free of errors. Nearly all frames not taken were dropped by the bridge, which counts
them. The data was made up, so the settings service rejected many values as out of range: this
shows the path, not the meaning of any frame. In one run with frames on CAN0 the firmware took
them too, but gave Linux no new message.

Not done yet: real frames, a physical adapter and a car.

The ABI/unit fixtures validate decoding and bounded replay formatting. A real
adapter capture and original-MCU/VBS consumer result must be recorded separately
before claiming physical-bus behavior.
