# Traffic Alert 1.3.9 / original Opera and native services

The widget displays real daemon publications on the original HomeScreen:
speed, limit, camera/sign distance, overspeed styling and Halo/Full layouts.
Original Traffic Alert JS/CSS, Lua daemon and CGI match the supplied 1.3.9 USB
kit byte-for-byte. The [reproduction](../../../docs/TRAFFIC-SYSTEM.md) uses the
supplied QL13 map with synthetic GPS, not recorded driving.

**The default-feed test does not pass.** The 11-minute run records JavaScript
file-load errors and an early original-MCU simulator stop. The separate
150-second HTTP JSON control passes its workload/link checks. The application
checkout and default feed order are unchanged.

| Case | Duration | JS errors observed | Original MCU | Overall checks |
| --- | --- | --- | --- | --- |
| Default feed smoke | 150 s | 1 callback error | Socket closed normally | Fail |
| Default feed soak | 660 s | 11 events, 7 distinct messages | Reserved-SFR stop | Fail |
| HTTP JSON control | 150 s | 0 | Socket closed normally | Pass |

[Case records](cases.json), [long-run measurements](auto-660.json),
[HTTP control](http-control.json) and [input/build provenance](reproduction.json)
retain the boundaries. Host wall time for the long run was 683.22 seconds.
Both its Linux guest and Opera survived to final collection, with 65 observed
GUI health counters, but the MCU peer did **not** survive the complete run.

## Memory and temporary state

After the first 120 seconds, the long run sampled 535.55 seconds:

| Process | RSS range | End minus first sample in window | FD / threads |
| --- | --- | --- | --- |
| Opera | 125.35–127.65 MiB | +0.89 MiB | 17–18 / 7 |
| C MMUI | 25.95 MiB | 0 | 329 / 154 |
| VBS | 15.53 MiB | 0 | 82 / 55 |
| Traffic daemon | 7.04–9.44 MiB | +1.38 MiB; falls after its peak | 4–5 / 1 |

The fitted Opera RSS slope is +81.17 KiB/minute over this finite window. Its
curve remains within a small band after the initial load; this does not prove
the absence of a slower leak. The daemon also visits new map regions, and RSS
alone does not identify retained Lua objects. PSS is unavailable on this kernel.
Most of this observation occurs after the MCU peer stopped, limiting conclusions
about the complete running system or continued vehicle-bus workload.

No sampled zombie accumulation was observed. The final `drive.log` is 61,019
bytes, `health.log` 1,143 bytes, `hmi.log` 729 bytes and publication files are
under 500 bytes each. This run does not reach the drive-log rotation limit.
Both lazy layouts remain in the DOM after their first use; widget counts then
vary around 80/81 with content, without adding a new layout tree on each tap.
The original daemon's sequence advances and the widget keeps rendering. The
largest browser-telemetry gap after warmup was 7.466 seconds; this measures
diagnostic callback delivery, not rendering FPS or exact daemon-poll latency.

![Guest RSS, with MCU failure explicitly identified](memory.png)

## Failures to carry forward

The original script-file-first selection produces
`SPEEDMAP_FEED is not a function` and file-load syntax errors, including EOF
and unexpected-character messages. The original `viaScript()` clears its
global callback to null on completion/timeout. A controlled late-response test
of that unchanged function reproduces the TypeError after its 800 ms timeout;
see [the independent timing observation](callback-reproduction.json).

The syntax errors remain a separate file-loading investigation. The daemon
already publishes with temporary-file/rename operations; this test does not
establish that the daemon writes truncated data or that this causes the vehicle
reboot. Selecting the existing `xhr-http` JSON feed in the lab avoids both
classes of browser error in one 150-second control. That control is shorter
than the soak and is not a complete production fix or physical-car validation.

The original MCU stops after **163,594,897 instructions** on an unsupported
read at **0x01DF**, instruction PC **0xD42AB**, after 1,378 valid SPI frames each
way. A subsequent bridge timeout is observed. Renesas table 4.8 marks 0x01DF
reserved and prohibits access. Investigate the CPU/effective-address path;
do not return a fabricated register value to claim continued firmware execution.
See [MCU failure](mcu-failure.json) and [link evidence](link-auto-660.json).
The HTTP control completes 1,327 SPI frames each way with no observed link
errors; it does not reach the longer-run stop.

## Actual rendered output and scope

![Default feed: camera distance, 60 limit and synthetic 85 km/h](auto-660-frame-60.png)

![Default feed: Full layout on native Home](auto-660-frame-120.png)

![HTTP JSON control with unchanged application files](http-control-frame-60.png)

The host image copies, raw coordinates, firmware, profiles, original HTML and
logs stay private. Only selected rendered pixels, hashes and sanitized
measurements are included. GPS uses QL13 geometry with reported-speed steps;
layout clicks and monitoring add declared work. There is no mocked Home or
CarPlay framework context and no forced compositor visibility.

This is generic ARM Linux 6.1, Mesa CPU rendering and adapted silent HDA, with
the explicit 10-second lab TAU wait and existing intro correction. Native LDS,
physical audio/CarPlay, Vivante memory, watchdog/reset and vehicle pressure
are unvalidated. Neither the JS failures nor these RSS snapshots establish
the cause of the reported vehicle audio loss, SIGSEGV or reboot.
