# Meaning of the original CPU / MEM / VIP overlay

The supplied 74.00.333A ADR firmware includes `/jci/cpugauge/jci_cpu_gauge`. Its symbols identify the system-memory collector, performance calculation, small-window renderer and memory monitor. This is a native program, separate from the Traffic Alert widget and Opera JavaScript.

Static inspection of this exact local binary establishes that **MEM reads system-wide Linux `/proc/meminfo`**, rather than an Opera-only heap counter. The supplied-binary hash and function addresses are recorded with the sanitized experiment results. No executable or disassembly is redistributed here.

## The two memory regions

`getsystemmemory` reads `MemTotal`, `MemFree`, `Committed_AS`, `Cached` and `Buffers`. `calculate_system_performance` computes two integer percentages:

```text
with_cache    = 100 - trunc(100 * MemFree / MemTotal)
without_cache = 100 - trunc(100 * (MemFree + Cached) / MemTotal)
```

The small overlay first draws the `with_cache` width in blue, then overlays the `without_cache` width in red. The exposed blue tail therefore represents the difference attributable to `Cached`, subject to percentage rounding. The foreground color can alternate red/yellow when the memory-over-threshold flag is set; `runMemoryMonitor` sets that flag when `without_cache > 90`.

These formulas **do not subtract Buffers**, although the program collects it. `Committed_AS` is also collected but does not drive these two bar widths. This is not the modern Linux `MemAvailable` calculation. `Cached` may include tmpfs/shared-memory pages; blue must not be equated with entirely reclaimable disk cache.

Thus a nearly full red-plus-blue bar and a nearly full red foreground are different observations. A large red foreground is stronger evidence of system memory pressure. Neither observation alone identifies the retaining process, proves an OOM kill, or distinguishes an OOM-induced reset from a crash/watchdog reset.

The binary also has a cache monitor that inspects `/tmp` and another tmpfs-backed database path before writing `/proc/sys/vm/drop_caches`. Those actions were identified statically, not invoked by this investigation. Do not add cache dropping to a benchmark: it changes the workload and cannot free memory still held by processes or live tmpfs files.

## Use alongside emulator measurements

`analyze-daemon.py` derives the two gauge percentages from each guest memory sample using these formulas. It also retains separate process RSS, file cache, tmpfs/shared memory, descriptor counts and file sizes. A small live-daemon RSS cannot explain a full vehicle gauge by itself; original MMUI, Opera, LDS, bus services, audio and their interactions are absent from this isolated guest workload.

On vehicle logs, correlate gauge progression with process RSS, `/tmp` usage, kernel OOM messages and crash/watchdog records at the same time. Sum-of-RSS also double-counts shared pages, so do not treat it as an exact breakdown of the gauge. The physical-device observation is valuable evidence of when pressure occurs, while the retaining component still requires measurement.

## Reported state before the vehicle reboot

The owner clarified that the MEM foreground was nearly full **red/yellow**
before reboot, rather than predominantly blue. This is a user observation,
without a synchronized `/proc/meminfo` capture at the failure point. It is
consistent with high `without_cache` usage and the firmware's over-90-percent
alarm; it does not establish an exact percentage or a kernel OOM kill.

The retained Archive.zip snapshots do not capture that state. The older reset
report has `MemTotal=764068`, `MemFree=178684`, `Cached=79116` KiB: the original
gauge formula gives 67% without cache and 77% including cache. The early-boot
1.3.6 incident snapshot has `MemFree=175148`, `Cached=203024` with the same
total: 51% without cache and 78% including cache. These reports come from
different captures and cannot be joined into a timeline of the reported reboot.

An older vehicle trace records Opera RSS rising from 75,152 to 110,072 KiB
over 665.02 seconds, including growth after startup. Multiple widgets share
that Opera process; this does not isolate Traffic Alert. Captured `/tmp`
usage is only a few MiB, without a time series at the failure point. Thus
native Opera/MMUI/CarPlay/audio retention remains a priority alongside
kernel/slab and tmpfs measurements, without assigning ownership from color.

The [matched release tests](../results/2026-10-21/traffic-version-comparison/)
do not reproduce the near-full red/yellow vehicle state. They use a generic
kernel and Mesa, omit real CarPlay/audio/GPS activity, and lose the MCU peer
in the longer runs. Their small RSS differences cannot invalidate the vehicle
observation or establish that 1.3.9 fixes it. The next useful capture is a
same-boot time series of the gauge inputs, process RSS/threads/FDs, kernel
memory and `/tmp` usage leading up to audio loss and reset, retained across
reboot; a snapshot taken after reboot cannot replace it.
