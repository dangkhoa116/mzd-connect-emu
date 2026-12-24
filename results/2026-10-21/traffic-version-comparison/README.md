# Traffic Alert 1.3.5 versus 1.3.9

These observations **do not establish a consistent RAM improvement** in 1.3.9.
In the matched 11-minute default-feed runs, its median Opera RSS is 1.37 MiB
lower (1.07%). In the separate matched 150-second HTTP controls it is 1.72 MiB
higher (1.37%). Daemon memory is essentially unchanged. The change removes
progress-bar nodes and transitions; these runs do not measure a CPU/FPS gain or
establish a statistically significant memory improvement.

Both default-feed runs finish in Linux and keep Opera, the daemon and native
MMUI alive. **Neither passes all checks:** both record JavaScript file-load
errors and an early original-MCU simulator stop. This comparison does not
reproduce the vehicle reboot, audio loss, SIGSEGV or memory exhaustion.

## Matched workload

The external complete `hmi/` and `daemon/` trees come from 1.3.5 `d55c997` and
1.3.9 `f0c50be`. They run unmodified with the original ARM Opera/Presto, C MMUI,
VBS and NativeGUI. Both guests use the same kernel/initrd, MCU simulator/image,
2 CPUs, 1 GiB RAM and software Mesa rendering. Runs are sequential. The earlier
1.3.9 run is reused; no second 1.3.9 repeat or randomized ordering was performed.

Map, QL13 synthetic route, interpolated trace, saved configuration, injected
GUI index and all diagnostic helpers match by hash. Reported speed steps from
60 to 85 km/h; synthetic taps alternate Halo/Full every 90 seconds. Voice is
off, light theme, `beat=0`. Thus the optional 1.3.5 heartbeat is disabled in
this matched configuration; its distance-bar transitions remain intact.

[Provenance](reproduction.json) records source/build/staging hashes. The
[reproduction guide](../../../docs/TRAFFIC-SYSTEM.md#compare-releases) describes
the method. See [1.3.5 measurements](v135-auto-660.json),
[1.3.9 measurements](../traffic-system/auto-660.json) and
[computed comparison](comparison.json). The actual post-warmup windows are
535.41 and 535.55 seconds, with 53 process samples each after excluding the
first 120 seconds. Host wall durations are 686.59 and 683.22 seconds.

## Memory and retained work

| Measurement after warmup | 1.3.5 | 1.3.9 |
| --- | --- | --- |
| Opera median RSS | 127.33 MiB | 125.96 MiB |
| Opera RSS range | 126.79–129.15 MiB | 125.35–127.65 MiB |
| Opera RSS end minus first | +1.06 MiB | +0.89 MiB |
| Opera fitted RSS slope | +132.28 KiB/min | +81.17 KiB/min |
| Daemon median RSS | 8.668 MiB | 8.652 MiB |
| Daemon RSS peak | 9.44 MiB | 9.44 MiB |
| C MMUI RSS, constant in window | 25.74 MiB | 25.95 MiB |
| VBS median RSS | 15.54 MiB | 15.53 MiB |
| Opera FD / threads | 17–18 / 7 | 17–18 / 7 |
| C MMUI FD / threads | 329 / 154 | 329 / 154 |
| Maximum sampled zombies | 0 | 0 |
| Final drive log | 60,933 bytes | 61,019 bytes |
| Final health log | 1,143 bytes | 1,143 bytes |
| Final HMI log | 522 bytes | 729 bytes |
| Maximum gap between post-warmup browser telemetry | 7.335 s | 7.466 s |

![Post-warmup guest RSS comparison](memory-comparison.png)

The daemon curves nearly overlap and fall after visiting new map regions.
Only its version string and a diagnostic FD-reporting command differ between
these releases. There is no sampled FD/thread/process accumulation or zombie
growth; publication files remain below 500 bytes. The drive-log rotation limit
is not reached. Neither the small RSS band nor this finite duration proves
absence of a slower leak. PSS is unavailable; do not sum process RSS as physical
memory usage.

1.3.5 initially has 38/39 Halo descendants and retains 86/87 after both lazy
layouts are built. 1.3.9 initially has 36/37 and typically retains 80/81
(one Full observation has 82). Removing one Halo bar and two Full bars removes
six normal nodes from the retained layouts, with dynamic content accounting for
other count changes. No new layout tree is added on every toggle. Telemetry gap
measures diagnostic delivery, not animation FPS or exact polling latency.

## Shared failures

| Default-feed observation | 1.3.5 | 1.3.9 |
| --- | --- | --- |
| Observed JS error events (collector cap 16) | 6 | 11 |
| Distinct JS error messages | 5 | 7 |
| MCU stop | `unsupported-sfr-read` | `unsupported-sfr-read` |
| Instructions at stop | 163,594,900 | 163,594,897 |
| Valid SPI frames each direction | 1,373 | 1,378 |
| Observed bridge timeouts | 1 | 1 |

Both versions produce `SPEEDMAP_FEED is not a function`, EOF/syntax errors and
unexpected NUL errors while loading `file://localhost/tmp/speedmap/data.js`.
Their `viaScript()` function has the identical SHA-256
`24808908a8a92b6d2d05ad2ccf0dedae3f2fe2d802ab6ce1c147c6782364d3a2`.
The earlier [controlled late-callback reproduction](../traffic-system/callback-reproduction.json)
therefore applies to the unchanged timeout/cleanup code in both versions.
The syntax/file-loader failures remain unresolved. The daemon already uses
temporary-file/rename publication; these observations do not prove truncated
producer writes. Different error counts in one run each do not establish a
release regression or reliability ranking.

Both MCU stops report the same reserved address **0x01DF** and instruction PC
**0xD42AB**, differing by only three executed instructions. Preserve this
model/firmware-path failure; do not fabricate a register value. See
[1.3.5 link evidence](link-v135-auto-660.json) and the earlier
[1.3.9 failure analysis](../traffic-system/mcu-failure.json). Most later RSS
samples are taken after the MCU exits. They remain process measurements, not
evidence of a completed full-system workload.

## Matched HTTP controls

The existing supported `SPEEDMAP_FEEDS=["xhr-http"]` setting selects HTTP JSON
without changing either release's application files. Each control runs for
150 seconds with the same short initrd. Both pass all Traffic checks, render
both layouts on native Home, have no observed JS errors, and close the original
MCU link normally with no observed protocol errors.

| HTTP control | 1.3.5 | 1.3.9 |
| --- | --- | --- |
| JS errors observed | 0 | 0 |
| MCU instructions | 158,251,130 | 157,067,197 |
| Valid SPI frames each direction | 1,332 | 1,327 |
| Opera median RSS after 30-second warmup | 125.23 MiB | 126.95 MiB |
| Daemon median RSS after 30-second warmup | 6.793 MiB | 6.797 MiB |
| Sampled post-warmup window | 118.80 s | 118.76 s |

See [1.3.5 HTTP measurements](v135-http-control.json),
[1.3.9 HTTP measurements](../traffic-system/http-control.json),
[computed HTTP comparison](http-comparison.json),
[1.3.5 HTTP link](link-v135-http.json) and [case records](cases.json).
The sign of the Opera difference reverses in this shorter workload. Its
30-second warmup includes more initial GUI loading than the long-run window;
do not combine the two windows or interpret slopes across them as comparable
leak rates. Small RSS differences can depend on startup/allocator timing, so
neither direction alone demonstrates an animation-related memory saving.
The controls are too short to reach the longer MCU stop. No 660-second HTTP
soak or physical CMU/CarPlay/audio test was performed.

## Rendered comparison

Both 60-second captures show the same camera, 240 m distance, 60 km/h limit
and synthetic 85 km/h on the real HomeScreen. 1.3.5 retains the distance bar;
1.3.9 displays numeric distance with darker text. Actual animation performance
cannot be inferred from a static capture.

1.3.5:

![1.3.5 camera warning and distance bar](v135-frame-60.png)

1.3.9:

![1.3.9 numeric camera distance](../traffic-system/auto-660-frame-60.png)

Original-kernel, Vivante GPU allocations, physical TAU/CarPlay audio and CMU
watchdog/pressure behavior remain outside this generic ARM/Mesa experiment.
