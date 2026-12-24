# Original MCU / original VIM integration

The SHA-pinned clean GNU build and independent CPU/peripheral checks passed.
The original M16C firmware was connected to original ARM VIM/VBS/MMUI in the
software-system QEMU guest. No application responses were supplied by the
forwarding adapter. See [reproduction](../../../docs/MCU-SYSTEM.md).

| Observation | Result |
| --- | --- |
| Guest observation / host wall time | 60 s / 74.94 s |
| SPI frames | 524 each direction, no partial or invalid-checksum frames |
| Hello | Original hello and ACK observed in both directions |
| Original MCU instructions | 58,603,603 |
| Context loads / stores | 9,675 / 9,674 |
| Delivered MCU peripheral interrupts | 2,858 |
| VBS and MMUI | STARTED; five original GUI health responses |
| Original Opera | Alive at final sample, RSS 110,736 KiB, seven threads |
| C MMUI | RSS 26,376 KiB, 154 threads |
| VBS | RSS 15,740 KiB, 55 threads |
| Link errors in selected guest logs | No checksum, unexpected ACK/NAK or bridge timeout observed |
| Shutdown | Guest completed, QEMU exit 0; MCU reported socket closure and diagnostic exit 2 |
| Final UI | **Black**; IntroAnimation observed; HomeScreen not verified |

[Link evidence](link.json) contains complete byte-stream frame checks, ID
counts and MCU counters. [Service evidence](services.json) contains original
service events, health counters and guest `/proc` memory samples.
[Build/run provenance](reproduction.json) records hashes and explicit adapters.
[Failed cases](failed-cases.json) retain the ungated/slow-clock failures.

The test pattern rendered all 384,000 pixels, verifying the CPU output path.
The actual UI capture below is separately preserved: a functioning transport,
STARTED services and health checks are insufficient evidence of visible Home.

![Actual final UI: black](black-ui.png)

The all-high GPIO/no-CAN/LIN/TAU scenario logs TAU disconnected. The GUI remains
at IntroAnimation; the precise transition/display blocker is unresolved. No
forced visibility or synthetic TAU-connected response is applied to this run.
The earlier HomeScreen image belongs to the separate synthetic-peer baseline.

The live master waits for armed SS0/DMA buffers; a synthetic 100 ms guest slot
does not model the physical GPIO request wire. CPU/peripheral time uses
instruction ticks and pauses while awaiting master data. Generic ARM Linux,
1 GiB RAM, Mesa and CPU output differ from CMU hardware. These snapshots do
not establish a leak rate, physical performance, watchdog correctness or the
cause of a vehicle reboot. Full CAN/LIN/TAU, power/reset, watchdog, clock/ECC
semantics and Vivante rendering remain incomplete.

Raw logs, instructions, firmware bytes/settings, binaries and filesystem
images are excluded. Both CPU images remain unchanged; the software guest
retains its documented external kernel/device adapters and hash-checked
MMUI intro-race correction.
