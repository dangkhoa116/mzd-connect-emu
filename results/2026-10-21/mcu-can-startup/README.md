# CAN transactions and original-MCU startup ordering

The clean GNU M16C build passes CPU/context, board/peripheral and independent
ASan/UBSan CAN suites. The unchanged original VIP firmware receives CAN0 frames
through the modeled FIFO/IRQ and continues communicating with original Linux
VIM. Two 90-second observations display the complete HomeScreen with an
**explicit lab TAU wait override of 10,000 ms**. The default 5,000 ms wait
still has a black-screen counterexample. The default configuration is retained.

| Observation | Default, no CAN | 10 s wait, no CAN | 10 s wait, CAN scan |
| --- | --- | --- | --- |
| Guest observation | 90 s | 90 s | 90 s |
| Host wall time | 105.51 s | 106.78 s | 107.28 s |
| Original MCU instructions | 90,411,060 | 91,884,818 | 92,971,130 |
| Valid SPI frames, each direction | 783 | 794 | 800 |
| Partial/invalid SPI frames | 0 | 0 | 0 |
| Accepted CAN0/CAN1 frames | 0 / 0 | 0 / 0 | 24 / 0 |
| MCU CAN TX frames | 0 | 0 | 0 |
| Original GUI health counters | 1..8 | 1..8 | 1..8 |
| Opera final RSS / threads | 111,376 KiB / 7 | 117,940 KiB / 7 | 117,780 KiB / 7 |
| C MMUI final RSS / threads | 26,556 KiB / 154 | 26,516 KiB / 154 | 26,512 KiB / 154 |
| Normal state | Absent | 25.632788 s | 25.876404 s |
| Actual final UI | Black | Complete HomeScreen | Complete HomeScreen |

Each guest completed with QEMU exit 0, Opera alive and MMUI/VBS STARTED. The MCU
ended at socket closure with diagnostic exit 2, not a CPU failure. Raw logs
and firmware bytes remain private. [Build](build.json),
[reproduction hashes](reproduction.json), [all observations](observations.json),
[CAN link](can-link.json) and [CAN service evidence](can-services.json) are
sanitized measurements.

## What changes the startup outcome

The controlled no-CAN comparison changes only the system service's existing
TAU wait argument. In the default failure, boot-finished occurs at 20.544469 s,
TAU timeout at 20.811153 s and Audio Manager readiness at 21.554769 s. The boot
event still waits for TAU; the timeout handler returns while Audio Manager is
absent. Inspection of the unchanged system service corroborates that branch.

With the explicit 10-second wait, Audio Manager is ready at 21.121136 s before
TAU timeout at 25.631444 s. The original timeout handler then completes the
Normal transition and the original UI displays HomeScreen. The CAN repeat
reproduces that order. Compare [default](default-startup.json),
[no-CAN override](no-can-startup.json) and [CAN override](can-startup.json).

An earlier 60-second default CAN scan also displayed Home, but its timeout
arrived just before boot-finished. Parallel default control/repeat runs entered
Normal and captured only partial Home graphics. Their diagnostic UART blocks
were corrupted by interleaved compositor repaint messages. Those cases remain
in the observations; they are not treated as complete successful repeats.
Winston now logs to a private file, and both final override captures extract
without repairs. The extractor atomically rejects corrupt evidence.

This evidence does **not** establish that CAN input repairs startup. The scan
uses arbitrary synthetic payloads, and TAU remains disconnected in all these
original-MCU cases. No `0x195` TAU-connected response has been established from
the MCU. The lab override changes a documented timeout argument; it does not
force system state, fake connectivity or patch the system service executable.
The existing separate MMUI intro correction remains enabled and recorded.

![Original MCU, original VIM and complete HomeScreen with the explicit lab timeout and CAN scan](home-can.png)

![Same original MCU with the explicit lab timeout and no CAN injection](home-no-can.png)

![Preserved default-timeout counterexample](default-black.png)

## Reproduce and limits

Follow [MCU-SYSTEM.md](../../../docs/MCU-SYSTEM.md). Prepare with
`--vehicle-services --mcu-bridge --intro-race-fix --startup-diagnostics
--tau-timeout-ms 10000 --guest-seconds 90`, then run with
`--mcu-steps 200000000 --seconds 240`. For the CAN repeat also pass
`--mcu-can-input examples/mcu-can-id-scan.txt --mcu-can-ack-peers 1`.
Omit `--tau-timeout-ms` to reproduce the original 5-second configuration.
Run the serial/image analyzer and private diagnostic extractor separately.

The CAN [model and checks](../../../docs/MCU-CAN.md) cover mailbox/FIFO/filter/
status/interrupt transactions and an explicit virtual ACK peer. No CAN wire
timing, complete error state machine, TAU/CD application node or LIN model is
claimed. Instruction ticks, paused SPI transport, all-high GPIO and synthetic
100 ms host slots differ from physical MCU behavior.

Graphics still uses ARM Mesa llvmpipe and CPU Winston output under generic
Linux 6.1 on QEMU virt. Original-kernel full UI, Vivante identity/MMU/2D/3D/
shaders/completion/IPU, watchdog/reset/power, actual TAU audio and CarPlay remain
open. The original galcore probe still fails -22 on the separate native path.
These finite RSS snapshots compare different UI phases; they establish neither
a leak rate nor a vehicle OOM/reboot cause or physical performance improvement.
