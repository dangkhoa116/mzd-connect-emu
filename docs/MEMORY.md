# Opera memory investigations

This page records the earlier user-mode workload. The newer
[software-system guest](SOFTWARE-SYSTEM.md) runs original C MMUI, VBS, NativeGUI
and audio services with original Opera and provides separate guest `/proc`
samples. Its working HomeScreen and short startup measurements are in
[the recorded run](../results/2026-10-20/software-system/README.md); they are not
a Traffic Alert leak soak or measurements of a physical CMU.

The measurements below target the unmodified ARM Opera executable running the external widget with mocked framework contexts. They exclude native MMUI, real CarPlay/audio, and Vivante. The failed native MMUI probes record earlier missing dependencies; the newer system guest resolves a selected native service startup chain separately.

For the newer combined live daemon/widget test with real original MMUI and
MCU, use [TRAFFIC-SYSTEM.md](TRAFFIC-SYSTEM.md). It observes guest process RAM,
original contexts, rendered frames and script errors, with a separate HTTP-feed
control. The earlier mocked-context results below remain a different workload.

The integrated [1.3.5/1.3.9 comparison](../results/2026-10-21/traffic-version-comparison/)
uses the same map, route, configuration, diagnostic helpers and native guest.
It records the small RSS difference alongside shared browser/MCU failures;
neither release exhausts memory in this finite run.

## Sampling the actual allocator

Opera exports its own `malloc`, `free` and `mallinfo`. glibc `malloc_info` returned empty allocator statistics in a diagnostic run, so those XML records must not be presented as Opera memory measurements.

The optional `src/heap-sampler.c` calls the named exported `mallinfo` symbol with its 40-byte, ten-integer ARM ABI. The return layout and locking path were checked for the Opera hash documented in SETUP.md. The runner rejects another executable hash when sampling is enabled; the sampler also uses `dladdr` to require the symbol provider to be the `opera` executable. It does not call fixed SDK addresses or replace allocation functions.

The sampler adds one detached thread, one output file and a five-second sampling interval. It changes the workload and is not a timing baseline. Its `allocated`, `free`, `arena` and `mmap` fields describe the process allocator, including graphics/dependency allocations, not an isolated JavaScript heap. `mmap` is virtual allocation accounting, not RSS. The analyzer verifies `allocated + free == arena` before interpreting records.

```sh
ARM_CC=arm-linux-gnueabi-gcc bash scripts/build-heap-sampler.sh
# Set firmware/runtime/widget variables as in SETUP.md; use a fresh profile.
export CMU_HEAP_SAMPLER="$PWD/build/heap-sampler.so"
export DURATION=660 URGENT_AT=30 WARNING_PERIOD=60 WARNING_ON=30 CYCLE_SECONDS=60
export RUN_DIR="$PWD/runs/memory-replay"
python scripts/run.py
python scripts/analyze-memory.py "$RUN_DIR" --warmup 180 --minimum-window 240
```

`WARNING_PERIOD` repeats warning entry/exit; `WARNING_ON` sets its active part. `CYCLE_SECONDS` alternates layouts each cycle and Home/CarPlay contexts every two cycles, replacing the default one-time context transitions. `CMU_HTTP_PORT` selects an isolated HTTP port. `CMU_CSS_OVERRIDE` appends an explicitly named emulator-only stylesheet; `examples/softpipe-no-glow.css` isolates the glow PNG while retaining badge blink. It does not edit the external application. An optional `CMU_GALLIUM_DRIVER` selects a different installed Mesa renderer; `CMU_RENDER_THREADS` controls the llvmpipe thread request. Keep renderer variants separate. `CMU_OPERA_FLAGS` supplies explicit additional Opera command arguments; `CMU_FIXED_CONTEXT=1` disables context cycling for an isolated baseline.

The runner records process PSS, anonymous resident memory, CPU, descriptors and threads, alongside DOM/script counts and telemetry. Host process memory includes QEMU and cannot be reported as physical CMU RSS. PSS also changes when concurrent diagnostic processes begin/end sharing libraries; prioritize allocator and anonymous/private-resident trends in such runs. It checks telemetry gaps and a minimum feed rate, writes an explicit outcome, and captures final pixels even when a health assertion fails. A DOM heartbeat alone does not prove adequate feed throughput or fresh painted frames.

Use the analyzer's post-warmup window, ranges and slope together. Context changes, fonts, shader caches and allocator reuse can shift memory. Compare matching phases, multiple runs and longer windows before assigning a leak. A small positive slope in one run does not establish an unbounded leak; a plateau does not rule out a slow leak on the car.

## Native MMUI probe

The firmware service launcher provides `-s` standalone mode. `scripts/probe-mmui.py` launches original `svcjcimmui.so` with a private legacy Wayland bridge and bounded QEMU debugger capture. It forwards CPU-feature detection signals to the installed handlers and records a real SIGSEGV/abort separately. No readiness is synthesized.

```sh
python scripts/probe-mmui.py --out runs/mmui-modern-runtime
python scripts/probe-mmui.py --native-libc --out runs/mmui-original-runtime
```

The mixed modern runtime fault was localized to `libjcids.so:DS_Reset`, called from `libjcism_service.so:SM_NET_SendMessageOnSocket`. The original firmware libc run without a bus exited with code 1; traces include missing/refused service connections. A separate original-libc run with a private DBus also faulted at the same DS/SM send path. Thus the first fault cannot be assigned specifically to the modern libc. Neither is a working native MMUI baseline. Required DBus/SM/application dependencies are deliberately reported as absent, and these failures do not establish the cause of a vehicle crash.


## Original GUI JavaScript with a mock MMUI backend

`scripts/run-jci-ui.py` serves the supplied original JCI GUI/fonts locally and runs that GUI in the original ARM Opera engine. It injects font declarations and telemetry; it does not apply modern-browser JavaScript/CSS polyfills or replace the firmware framework. The native C MMUI service is replaced by an explicitly external WebSocket backend. HomeScreen/disclaimer initialization and a rendered native-style home menu have been verified.

The external backend tested here is [ScorpAL/mzd-emu](https://github.com/ScorpAL/mzd-emu), MIT licensed. Firmware is not included in either project. Tested backend revision: `5e952fbfb8d0a774fd83ebe454398258a7cf2c21`, with `ws` 8.18.3. A local checkout can be prepared with:

```sh
git clone https://github.com/ScorpAL/mzd-emu.git local/jci-mock
git -C local/jci-mock checkout 5e952fbfb8d0a774fd83ebe454398258a7cf2c21
npm --prefix local/jci-mock install --omit=dev --ignore-scripts
```

Keep its checkout and npm dependencies under ignored `local/`, use its `server/mmui-server.js`, and bind its three WebSocket listeners to `127.0.0.1` for local tests. Backend provenance for published results is recorded separately. Do not inject that project's modern-browser polyfills into the original Opera engine.

```sh
# Prepare a fresh profile with prepare.py first.
NODE_PATH=/absolute/backend/node_modules python scripts/run-jci-ui.py \
 --backend /absolute/backend/server/mmui-server.js \
 --widget "$CMU_HMI_DIR" --feed "$CMU_FEED" \
 --heap-sampler "$CMU_HEAP_SAMPLER" --seconds 360 --out runs/jci-widget
python scripts/analyze-memory.py runs/jci-widget --warmup 90 --minimum-window 240
```

Omit `--widget`, `--feed` and `--heap-sampler` for an uninstrumented GUI startup probe. This is a stronger framework workload than the isolated widget fixture, but is still not native C MMUI, real service-manager behavior, actual CarPlay or vehicle audio.
