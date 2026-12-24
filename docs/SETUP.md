# Setup and running

## Host prerequisites

Tested on Linux x86_64 with Python 3.11, QEMU ARM user emulation 10.0.13, a C compiler and host libwayland-server. Debian/Ubuntu packages normally needed:

```sh
sudo apt-get install build-essential pkg-config libwayland-dev qemu-user python3-venv binutils ca-certificates debian-archive-keyring
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
bash scripts/build.sh
bash scripts/fetch-runtime.sh
```

The package downloader uses the Debian Bullseye archive for ARM **armel / soft-float**, not armhf. It extracts packages into `local/mesa-root` without running maintainer scripts. Snapshot packages include Mesa 20.3.5 and glibc 2.31; exact availability may vary as archive metadata changes. TLS and repository signature verification remain enabled. `Check-Valid-Until=false` is for archived metadata expiration only. See `local/debian/archives` for downloaded package versions. An existing matching runtime may instead be selected with CMU_MESA_ROOT.

If host Wayland development headers were extracted rootlessly, build with `WAYLAND_INCLUDE=/absolute/path/to/usr/include bash scripts/build.sh`. The host must still have libwayland-server.so.0 available to the linker/loader.

## Supply local inputs

Provide a safely extracted firmware root containing at least:

```text
jci/opera/opera
jci/opera/opera_dir/
jci/opera/opera_home/opera.ini
jci/fonts/
jci/lib/
usr/lib/
lib/
etc/
```

Preserve guest-root symlinks safely; do not let archive paths escape the extraction directory. Do not execute firmware installation scripts on the host. Some Windows-produced archives lost executable permissions; restore the Opera execute bit in your local copy if needed.

The original experiment used a 74.00.333A ADR runtime. Its Opera binary and six compared JCI libraries matched the previously supplied tree byte-for-byte. This does not prove the complete runtime matches a vehicle on 74.00.331A. Known Opera SHA256:

```text
0807ab186b322f6b1c3f745ca0d438e838d40fa0fc068dfc0f5aa5cc2202b724
```

Provide an external widget HMI directory containing `speedmap.js` and `speedmap.css`. The recorded experiment used Traffic Alert 1.3.9, which is not included. This fixture expects that application's `SPEEDMAP_FEED` and `SPEEDMAP_SAVED` callbacks. Adapting another workload requires changing the fixture, not the Opera binary.

```sh
mkdir -p local
cp examples/env.sh local/env.sh
# Edit local/env.sh to use your absolute input paths.
. local/env.sh
python scripts/prepare.py
python scripts/run.py
python scripts/verify.py
```

`prepare.py` refuses to overwrite an existing profile. Select a new CMU_PROFILE for a fresh run. The loader prefix links to your firmware tree and modern ARM loader; firmware files are not changed. Only the isolated profile enables webfonts so the fixture can load firmware Tipperary through @font-face. No preload hook or executable patch is used.

## Replay controls

The current default renderer is **llvmpipe**, with one requested render worker. It passed an 11-minute QL13 synthetic-route replay with warning and layout/context cycling. `CMU_GALLIUM_DRIVER=softpipe` preserves the earlier diagnostic path, which still fails the continuous workload. Native Vivante is not used. See [memory measurements and original GUI](MEMORY.md).


| Variable | Default / purpose |
| --- | --- |
| CMU_FIRMWARE_ROOT | Required: absolute extracted guest root |
| CMU_MESA_ROOT | Required: absolute Debian ARM runtime root |
| CMU_HMI_DIR | Required: external widget JS/CSS |
| QEMU_ARM | `qemu-arm`; absolute executable also supported |
| CMU_RUNTIME_ROOT | Repository `local/runtime-root` |
| CMU_PROFILE | Repository `local/opera-home` |
| CMU_FEED | `examples/synthetic-feed.json`; optional external QL13 feed |
| RUN_DIR | Repository `runs/latest`; use a fresh directory per run |
| CMU_GALLIUM_DRIVER | `llvmpipe`; `softpipe` remains available for diagnostics |
| CMU_RENDER_THREADS | `1` requested worker; Mesa also creates supporting threads |
| CMU_HEAP_SAMPLER | Optional checked ARM allocator sampler shared library |
| DURATION | 185 seconds |
| URGENT_AT | 150 seconds; controlled 85 km/h / 60 limit urgent warning |
| DISABLE_ANIM | `1` appends a test-only CSS override disabling animation |

Default fixture starts in HomeScreen/Halo, clicks to Full at 60 seconds, switches mocked context to CarPlay at 120 seconds, and applies the controlled warning at 150 seconds. It captures at approximately 40, 85, 140 and 175 seconds. Runs shorter than these times will not produce all four images and cannot pass the full visual verifier.

The included feed is a small synthetic example, **not QL13 data**. The original QL13 experiment used map-derived route packets with synthetic GPS at 60 km/h; the map database and full route are external local inputs. Each packet contains `gps`, `road`, `ahead` and `say`; see the example. Packets are selected from index `(200 + elapsed_seconds) % packet_count`; seq/cfg are supplied by the fixture.

HTTP port 8899 must be free. Only run one fixture per port. Local TCP and Unix sockets must be permitted. Output includes screenshots, frame.raw/frame.json, results.json, Opera/bridge logs and host process samples. `run.py` exits nonzero on a ≥10 second telemetry gap, insufficient updates, an exception or browser exit; a rendered screenshot alone is not a passing run.

`verify.py` checks engine identity, context transitions and nonempty captures, then writes verification.json with telemetry gap status. Always inspect the status and process exit/logs. Do not treat the existence of JSON as proof the workload passed.

## Launch another local page

With the same firmware/runtime/profile variables, use `python scripts/launch.py http://127.0.0.1:8080/` for a page served separately. This launcher does not require CMU_HMI_DIR or create a mocked framework. It keeps Opera and the bridge running until exit/Ctrl+C and writes raw frames/logs under RUN_DIR. Pages needing text may need the same explicit firmware webfont workaround. Launching the original full Mazda UI also requires native MMUI/DBus services which this repository does not supply.

## Published-source validation

The portable scripts were syntax-checked, the bridge was rebuilt, and a new loader prefix/profile was generated. A 30-second smoke run using these repository scripts, external firmware/runtime/widget and the included synthetic feed served 19 updates, produced nonempty pixels and exited successfully on the original ARM engine. The runtime downloader was syntax-checked; a complete clean-host rebuild/download has not been repeated. The generic URL launcher is provided separately and has not yet had a full page smoke run.

## Known failed approaches

| Attempt | Finding |
| --- | --- |
| Original Winston and vendor EGL without a GPU model | Need `/dev/galcore`; software flags do not remove it |
| Modern Weston with Pixman | Starts, but Opera expects the old IVI globals; hence `src/bridge.c` |
| Original `libwayland-egl.so.0` with Mesa | Lacks window helper symbols; alias to a modern ARM `libwayland-egl.so.1` |
| QEMU main program set to the new `ld.so` | Mapping collision; run Opera through a redirected PT_INTERP prefix |
| `--noHWAccel`, or forcing hardware acceleration | EGL still starts, text stays invisible |
| Matching `OPERA_FONTS` and `FREETYPE_FONT_SET` | Not enough; the fixture loads the firmware font as a webfont |
| Disabling all animations | The first warning still stalls with softpipe |
