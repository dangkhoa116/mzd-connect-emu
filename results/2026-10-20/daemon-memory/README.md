# Original-kernel ARM Lua memory and clock results

The unchanged external Traffic Alert daemon and CGI ran under the supplied CMU Linux 3.0.35, ARM Lua 5.1.5 and glibc 2.11.1. Map-derived QL13 geometry uses **synthetic GPS**, not a recorded drive. Guest process RSS excludes host QEMU memory. Original MMUI, Opera, LDS DBus/tester, CarPlay and audio are absent from this workload.

| Live main + HTTP case | Guest uptime | HTTP requests / distinct sequences | Largest sequence gap | Post-warmup RSS range / final | Result |
| --- | --- | --- | --- | --- | --- |
| 1.3.5, four CPUs | 3,600.63 s | 2,692 / 2,316 | 198.38 s | 7.37–8.62 / 7.37 MiB | Cadence FAIL |
| 1.3.9, four CPUs | 3,601.02 s | 2,685 / 2,272 | 196.01 s | 7.37–8.66 / 7.37 MiB | Cadence FAIL |
| 1.3.9, one diagnostic CPU | 3,600.74 s | 3,053 / 2,674 | 4.21 s | 7.37–8.63 / 7.37 MiB | Workload checks PASS |

All cases had one initial request before publication, then no new HTTP errors after the five-minute warmup. FDs were 4–6 during sampling, returning to 4; threads stayed at 1, with zero sampled zombies. The one-CPU run saw real road limits 60/70/90, cameras and signs. Its post-warmup RSS ended 832 KiB below its first warm sample. Drive logs rotated once near 200,000 bytes. These observations do not establish the absence of a slow leak on the car.

The one-CPU configuration isolates this single-threaded memory workload. It is not a quad-core stability claim or a physical CMU CPU benchmark. The guest instruction clock uses `icount shift=5,sleep=off`; host wall durations include startup and, for the first two cases, the separate module soak.

## Separate 24-hour synthetic module loop

Both source versions completed **86,401 fixes**, with automatic Lua GC throughout the loop and one explicit full collection only after completion. Their module measurements matched:

| Measurement | Result |
| --- | --- |
| Maximum cached tiles | 16 |
| Tile-cache misses | 4,763 |
| Road fixes / camera fixes | 85,681 / 16,769 |
| Alert clip events | 574; no actual playback |
| Peak observed Lua heap | 8,406.74 KiB |
| Final heap after post-loop collection | 3,064.98 KiB |
| Final module-process RSS | 9,512 KiB |

Module heap/RSS include the preloaded trace and instrumentation. This is a separate fast loop, not 24 wall hours of the live daemon, process spawning, audio or MMUI. The one-CPU live repeat skipped this long module loop.

![Guest RSS, Linux cache, drive-log rotation and separate Lua heap](memory.png)

## Remaining clock fidelity problem

The four-CPU cases each contain two long sampling gaps and failed the original cadence assertions. No threshold was relaxed to label them successful. The kernel reports a 22 MHz, 32-bit clock with a roughly 195.226-second wrap.

A separate diagnostic captured a smaller raw counter after **195.188903309 seconds of forward QEMU virtual time**. Modulo counter arithmetic gives 195.188903318 seconds: this was a normal wrap, not evidence of a backward clock. Later bounded probes recorded past OCR1 compare writes, including with the compare interrupt enabled. Their role in the long waits is not yet established. Further tracing of guest clock-event retry and IRQ delivery is required. The successful finite one-CPU repeat does not prove a causal SMP defect.

Patch `0006` adds optional bounded observation of long counter-read gaps, backsteps and late compares. It does not change timer arithmetic or manufacture an IRQ. The differential qtest checked **8,005 counter reads per case**, plus compare programming and wraps: baseline, probe-disabled and probe-enabled MMIO transcripts matched; intentional late-compare/long-gap diagnostics were emitted and natural wraps did not raise a backstep alarm. Existing sensor/CAAM/VIP/GPU-control checks also passed. The patch updater accepts verified older series prefixes and rejected an unknown source edit without overwriting it.

## Original MEM overlay

Static inspection of the supplied `jci_cpu_gauge` confirms that the second bar measures **system-wide Linux memory**, with a blue cached region and a red foreground based on `100 - trunc(100 * (MemFree + Cached) / MemTotal)`. Red/yellow warning behavior is tied to foreground usage above 90%. Buffers are not subtracted in this formula. See [the gauge interpretation](../../../docs/GAUGE-MEMORY.md).

Each sanitized guest sample includes these gauge-equivalent percentages. The one-CPU run ended at **9% including cache / 7% excluding Cached**, while daemon RSS was 7.37 MiB. The missing native services mean this low VM-wide usage cannot be compared directly with a full vehicle MEM bar. A full red foreground supports investigating system memory pressure; it does not identify which process retains the memory or establish an OOM reset.

Inputs, source versions and hashes are in [runtime.json](runtime.json). Source revisions are 1.3.5 `d55c997` and 1.3.9 `f0c50be`; this does not verify the exact installed file on the vehicle. Per-case JSON preserves failed checks and measurements. [clock-observations.json](clock-observations.json) retains sanitized timer observations. Firmware, maps, coordinates, raw vehicle logs and disassembly are excluded. Reproduction is documented in [DAEMON-MEMORY.md](../../../docs/DAEMON-MEMORY.md).
