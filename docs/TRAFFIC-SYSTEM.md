# Traffic Alert with original Opera, MMUI and MCU

This opt-in workload stages an independently supplied Traffic Alert checkout,
map and route into a **fresh copy** of the offline firmware root. It uses the
[software-system guest](SOFTWARE-SYSTEM.md) and [original MCU link](MCU-SYSTEM.md).
The original Lua daemon and CGI execute alongside original Opera/C MMUI/VBS/
NativeGUI. Browser framework/context functions are not mocked. The actual
daemon publication is read by the actual widget; there is no precomputed HMI
packet server.

The supplied test source is Traffic Alert 1.3.9 at `f0c50be`. Its JS/CSS and
daemon/CGI hashes match the user's 1.3.9 USB kit. The application sources are
external inputs, not vendored or modified by the test.

## Prepare and run

Supply the same kernel, modules, firmware, Mesa and pinned external backend as
in [MCU-SYSTEM.md](MCU-SYSTEM.md). Use the metadata-preserved offline ext2 base,
not an image currently used by a VM. `debugfs` is required on the host.

```sh
python3 scripts/prepare-traffic-system.py \
  --base-image local/rootfs-metadata.ext2 \
  --traffic-root "$TRAFFIC_ROOT" --map "$SPEEDMAP" --route "$QL13_JSON" \
  --out local/traffic-inputs

python3 scripts/prepare-software-system.py \
  --firmware-root "$CMU_FIRMWARE_ROOT" \
  --base-initramfs local/base-sd/initramfs-7.gz \
  --root-image local/traffic-inputs/rootfs.ext2 --mesa-root "$CMU_MESA_ROOT" \
  --kernel-root local/mcu-linux/package --kernel-release 6.1.176-cmu-soft \
  --kernel-build local/mcu-linux/build --dependency-root local/software-inputs/root \
  --upstream local/software-upstream --vehicle-services --mcu-bridge \
  --intro-race-fix --startup-diagnostics --tau-timeout-ms 10000 \
  --guest-seconds 660 --out local/traffic-guest

python3 scripts/run-software-system.py \
  --qemu local/qemu-build/qemu-system-arm \
  --kernel local/mcu-linux/package/boot/vmlinuz-6.1.176-cmu-soft \
  --initrd <initrd-reported-in-local/traffic-guest/guest.json> \
  --root-image local/traffic-inputs/rootfs.ext2 \
  --mesa-image <mesa-image-reported-in-guest.json> --audio-devices \
  --mcu-simulator local/mcu-sim/build/sim/m32c/run \
  --mcu-image local/vip-image/vip.mot --mcu-steps 1000000000 \
  --seconds 1200 --out runs/traffic-system

python3 scripts/analyze-traffic-system.py \
  --run runs/traffic-system --inputs local/traffic-inputs/input.json \
  --warmup 120 --out runs/traffic-system/traffic-evidence
python3 scripts/analyze-software-system.py \
  --serial runs/traffic-system/serial.log --out runs/traffic-system/services
python3 scripts/extract-startup-diagnostics.py \
  --serial runs/traffic-system/serial.log --out runs/traffic-system/private
MPLCONFIGDIR=/tmp/cmu-matplotlib python3 scripts/plot-traffic-system.py \
  --summary runs/traffic-system/traffic-evidence/summary.json \
  --out runs/traffic-system/traffic-evidence/memory
```

Output directories must be fresh. The generic runner's exit 0 checks guest,
services and link; it does not assert that Traffic Alert passes. The separate
Traffic analyzer returns 2 when a browser error or another workload check fails,
while retaining memory samples and images. Inspect them and preserve failures.

For a transport control, prepare a separate Traffic root with `--feed xhr-http`.
This selects the application's existing HTTP JSON feed through its supported
`SPEEDMAP_FEEDS` option. It leaves its files unchanged. The default `--feed auto`
preserves the original script-file-first selection and fallback behavior.
Never edit either root while its VM is running.

## Explicit adaptations and observations

- GPS is an interpolated forward/reverse QL13 route at one position per second,
  starting at offset 240. Geometry advances at 60 km/h; the reported speed steps
  to 85 km/h for 60 seconds per 180-second cycle to exercise overspeed. This is
  synthetic input, not a recorded drive or a complete motion model.
- The original daemon uses `--cmd 'cat /tmp/traffic/gps' --tester none`. Native
  LDS, its tester/recovery and real MCU vehicle/GPS messages are not exercised.
- Original JS/CSS are loaded by an injected GUI-index link/script. Saved config
  is directed to the lab's `/tmp/speedmap/cfg.js`. The original app's settings
  handler and HTTP CGI remain in use. Voice is off, theme light, original slow
  blink retained. No animation-disabling stylesheet is added.
- A separate ES5 monitor submits DOM/context/error observations every 5 seconds
  to a guest-loopback diagnostic CGI. It dispatches a synthetic widget click
  every 90 seconds to alternate Halo/Full. Native Home context remains real;
  CarPlay context is not fabricated.
- A separate Lua monitor samples guest `/proc` every 10 seconds: Opera, daemon,
  native services, RSS/HWM, threads/FDs, system memory, sequence and file sizes.
  PSS remains null if the kernel does not expose `smaps_rollup`. Process/zombie
  counts are intermittent observations and include diagnostic processes.
- Scheduled screenshots copy the actual composited PPM at 60/120/300/600
  seconds while Winston is briefly stopped. Final UI and original GUI health
  responses are collected separately. Monitor/HTTP output is stopped before
  exporting encoded frames.

The map, route, original HTML, raw UI telemetry, logs and generated root remain
under ignored `local/` or `runs/`. Only sanitized summaries and selected images
are suitable for publishing. The base root and external Traffic checkout are
unchanged; no production installer, boot hook or host firmware script is run.

Measurements belong to the generic ARM Linux/Mesa guest, not physical CMU RAM
or CPU/GPU performance. Firmware audio services run with a silent HDA backend;
actual voice, TAU, CarPlay audio and pressure/reset behavior remain unvalidated.
Finite RSS growth or a plateau does not establish a vehicle leak or its absence.

## Compare releases

The [1.3.5/1.3.9 comparison](../results/2026-10-21/traffic-version-comparison/)
records matched 660-second default-feed observations and short HTTP controls,
including their shared failures and selected actual rendered captures.

Export the complete external release's `hmi/` and `daemon/` trees into a private
directory. Prepare a fresh Traffic root per release and run guests sequentially
with the same kernel, initrd, Mesa image, MCU simulator/firmware, RAM and CPU
options. Match the map, route, staged trace, saved configuration, GUI-index
injection and diagnostic helper hashes. Do not compare an old daemon-only run
with an integrated native-service run.

Analyze both runs with the same warmup, then compare the sanitized reports:

```sh
MPLCONFIGDIR=/tmp/cmu-matplotlib python3 scripts/compare-traffic-system.py \
  --baseline runs/traffic-135/traffic-report/summary.json \
  --candidate runs/traffic-139/traffic-report/summary.json \
  --baseline-label 1.3.5 --candidate-label 1.3.9 \
  --out runs/traffic-comparison
```

The comparator rejects mismatched reported workload/helper fields and records
the sampled windows, median/range/trend RSS, descriptors/threads, errors, DOM
counts and temporary-file sizes. Hardware and additional staging hashes require
separate provenance. A median difference from one run per version is descriptive;
it is neither a statistical performance result nor a CPU/FPS measurement. Keep
MCU/link failures alongside process measurements, including observations made
after a peer exits. The shared `beat=0` configuration also means this comparison
does not exercise 1.3.5's optional heartbeat animation.

## Independent recorder and pressure test

The external 1.3.10 recorder can be staged with `--memory-recorder`.
`--memory-pressure` additionally stages a **lab-only** bounded anonymous
allocator; it requires the recorder and is never part of a production USB kit.
The opt-in start helper runs the recorder separately from Traffic, stops it
cleanly and exports its samples/status. Export-only printk console filtering
prevents kernel SPI warnings from corrupting UART-encoded images; the kernel
ring and host MCU log remain available. Normal guests do not run an allocator.

See [pressure evidence and reproduction](../results/2026-10-21/memory-recorder/).
Use `scripts/analyze-memory-recorder.py` with the pinned external analyzer to
check recorder evidence independently of MCU/link completion. Disposable QEMU
storage and successful guest fsync do not establish physical flash durability.
