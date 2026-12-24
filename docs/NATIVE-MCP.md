# Agent testing of the native emulator through MCP

This server launches **the actual QEMU software-system guest** through
`scripts/run-software-system.py`. It uses the original ARM Opera/native JCI
services in the supplied images. It has no Chromium, Playwright or mock MMUI
dependency. The separate [HMI lab](../hmi_lab/MCP.md) remains a fast UI test mode.

The generic-kernel, Mesa/software graphics, original-MCU and physical-hardware
limits in [SOFTWARE-SYSTEM.md](SOFTWARE-SYSTEM.md) still apply. Native services
running, an image captured, and HomeScreen visually verified are separate claims.
Tools never mark HomeScreen verified automatically.

The opt-in [vehicle lab](VEHICLE-LAB.md) adds original VIM/VBS input controls,
LVDS blank/restore and private virtual PCM capture. Its five new tools bring
the stdio server to 24 tools; the [device lab](DEVICE-LAB.md) extended it to 28.
The [coverage audit](MCP-COVERAGE.md) brings it to **34 tools**, adding
capabilities, owned update fixtures, sync, stopped kit inventory and tone
measurement. Read `native://coverage` and call `native_capabilities` to
distinguish implemented tools from selected profile flags.
The [HUD lab](HUD-LAB.md) adds six tools; with the D-Bus WAV probe the current total is **41**:
equipment status, OEM probe, received state, bounded events, a HUD preview
and original `jcinavi` HUD settings with readback.
For original VIM Home delivery, use its explicit `--lab-vip-keyboard` routing;
the host lab keyboard and the original VIM device are distinct inputs.
Their ACKs do not mark consumer/UI/audio checks
as passed; collect actual readback and frames or PCM separately.
The optional `--lab-audio-mixer` profile supports
`native_audio_focus_probe(mode="stock")` for original USB/Navi/BTHF names and
driver-side ALSA readback. Default `mode="generic"` keeps the prior lab names;
neither mode automatically verifies PCM ducking.
`mode="traffic_beep"` requires `--lab-traffic-beep` and observes the installed
Traffic release HMI's beep requests with controlled camera/counter inputs
and raw WAV disabled. Its release keeps automatic beep/spoken alerts off.
It is separate from `native_traffic_sound_test` (`/say?test`).
`mode="beep"` requires `--lab-beep-output`; it exercises original AudioSettings
requests under stock focus, with an explicitly modeled MCU short-beep output.
Allow a 150-second client deadline for this bounded probe under TCG; its guest
watchdog is 100 seconds and it waits for each command before changing phase.

To exercise the MZD Store FM toggle, use a native profile prepared with
`--agent-control`, `--lab-vehicle` and `--lab-audio-mixer`. On Linux or WSL,
with an ARM soft-float cross compiler and a Store checkout, run:

```sh
python3 scripts/check-store-fm-native.py \
  --profile /path/to/guest.json \
  --store-root /path/to/mzd-connect-store \
  --out /path/to/new/private/run
```

The probe boots a disposable copy of the profile. It runs the Store checkout's
watcher and HTTP helper under a non-root account and registers synthetic media
clients with the original AudioManager. It records HTTP responses, focus events,
watcher decisions and 440 Hz test-tone measurements from QEMU's WAV output.
The FM case checks silence after OFF and playback after ON and FM reselection.
`report.json` records the exact payload hashes and each source's result. Use
`--sources FM USB` to limit the run to those cases. Physical tuner operation,
RF reception, station data and phone connections are outside this probe's scope.

For current USB installation work, see [USB devices, persistent state and
original update services](USB-INSTALL.md). The added tools are
`native_usb_insert`, `native_usb_status` and `native_usb_remove`; attachment is
separate from a guest popup or successful installation.

The [2026-10-27 firmware validation](../results/2026-10-27/native-firmware/)
boots the supplied 74.00.333A firmware and captures actual Commander-driven
screen changes through this MCP server. It is separate from the earlier
protocol-only and empty-machine QMP checks.

## Inputs and one-time preparation

Use Linux/POSIX, Python 3.11+ (3.12 recommended), QEMU with ARM `virt`, and the
prepared native kernel/initrd/root-image/mesa-image described in
[SOFTWARE-SYSTEM.md](SOFTWARE-SYSTEM.md). Firmware archives with only `/jci` do
not contain that prepared system. `native_doctor` lists missing inputs and never
falls back to a browser simulator.

For live control, add **`--agent-control --guest-seconds 600`** to the existing
`scripts/prepare-software-system.py` build command, using a fresh `--out`.
This compiles `src/agent-input.c` against the supplied firmware libc and adds
`examples/native-agent.sh` to that disposable initramfs. The generated `guest.json`
records `agent_control: true`, the inputs, hashes, scope and guest duration.
Original firmware/images are not edited; QEMU uses disposable disk snapshots.
For the native service chain, keep the previously validated vehicle/audio and
intro options from SOFTWARE-SYSTEM.md. Do not fabricate a `guest.json` by setting
`agent_control` true on an older image; the guest must contain the control files.

Existing prepared images without the flag can still boot and provide QMP/logs
and a complete final frame when the diagnostic script emits it. They do not
support live input/status/frame capture. Rebuild the diagnostic initramfs to
get those features. The guest's own `guest_seconds` auto-shutdown remains active;
the host limit does not extend it.

Use a freshly fetched ARM runtime containing **`libegl1`** as well as
`libegl-mesa0`: the latter alone lacks the GLVND `libEGL.so.1` front-end.
`prepare-software-system.py` checks the required EGL/GLES libraries when building
a new Mesa image. Rebuild old Mesa images if that library is missing; otherwise
Opera can fall back to the incompatible firmware EGL library and exit 139.
The kernel/module build also requires `CONFIG_SND_PCM_TIMER=y` for the selected
ALSA devices. Agent-enabled runs report a premature Opera exit on serial as
`CMUEMU_OPERA_EXIT_CODE`.

```sh
python -m pip install -r native_mcp/requirements.txt
export CMU_NATIVE_CONFIG=/absolute/path/to/prepared/guest.json
export QEMU_SYSTEM_ARM=/absolute/path/to/qemu-system-arm # optional if on PATH
python native_mcp/server.py
```

The server speaks stdio; an interactive shell will wait for MCP messages.
Register it with the MCP client instead of typing into that stdin:

```json
{
  "mcpServers": {
    "mzd-native": {
      "command": "/absolute/python",
      "args": ["/absolute/repo/native_mcp/server.py"],
      "env": {
        "CMU_NATIVE_CONFIG": "/absolute/path/to/guest.json",
        "QEMU_SYSTEM_ARM": "/absolute/path/to/qemu-system-arm"
      }
    }
  }
}
```

Use a client tool timeout of at least 150 seconds. The server starts lazily and
allocates no emulator until `native_start`. Each server process owns a new
launcher/QEMU/optional MCU process group, private Unix sockets, snapshot writes
and `runs/native-agent/<session_id>/` evidence. Default sessions add no guest
network interface or shared TCP control port. The explicit
[installed Traffic Alert lab](TRAFFIC-LAB.md) adds restricted fixture-only
Ethernet and synthetic LDS controls. Use separate checkouts when agents edit source.

## Agent workflow

1. `native_doctor()` — verify executable, kernel/initrd/disks and whether the
   image was prepared for live control.
2. `native_start(seconds=900)` — launch actual QEMU; return when host QMP and
   serial connect. **This is not a successful UI boot assertion.**
3. `native_wait(condition="agent_ready", timeout=60)` — repeat bounded waits
   if the guest's original startup chain takes longer.
4. `native_wait(condition="service_started", service="jciMMUI")` — observe
   original service events. `native_status()` also queries actual guest process
   liveness and RSS for Opera, SM and compositor, plus guest memory counters.
   `guest_status_fresh` distinguishes a new reply from retained observations
   while paused/stopped. Screenshots similarly report `fresh_capture`.
5. `native_wait(condition="frame_nonblack")`, then
   `native_screenshot(label="before")` — inspect the actual compositor image
   to identify the screen. Images are returned as MCP PNG content and saved.
   The wait excludes black and the adapter's exact colorbars; intro/disclaimer
   screens can still match. Wait and capture again until the intended screen
   appears. The original startup disclaimer may consume the first input.
6. `native_key(action="cw")`, `native_key(action="enter")`, or
   `native_pointer(dx=20, dy=0, click=true)` — exercise actual Linux input.
7. Capture another image and verify the UI response. An event-write ACK is not
   proof that the OEM stack consumed it or that the requested screen opened.
8. Read `native_log`, save `native_collect`, finish with `native_stop`.

There is deliberately no mock `goto`/DOM selector interface on this native server.
Commander `cw/ccw` writes Linux M/N key events; arrows, Enter, Backspace and
`home_key` write the corresponding Linux codes. Interpretation is up to native
MMUI/xkb/Opera. Pointer movement is **relative**, matching the current emulated
mouse, not an unverified absolute-coordinate mapping. Current prepared guests
use numbered `input.0`/`.1` entries for keyboard and `/dev/input/emu-pointer`,
with device-number exclusions preventing duplicate udev registration. The raw
MMUI mouse is excluded. Stock xkb/Opera interpret the lab shortcuts; physical MCU
Commander delivery is not established. Reprepare older guests for this path.

The [USB install test skill](../skills/mzd-usb-install-test/SKILL.md) includes
a native interactive driver and stopped-disk inventory helper. For an opt-in
`--firmware-reboot` guest, `native_firmware_reboot` sends original SafeReboot;
verify `qemu_reset_count`, a changed `boot_id`/increased `boot_count` and fresh
UI. `native_reset` instead performs a host stop/start. New kernel boot IDs
invalidate cached frames and service states.

## Tools and observations

| Tool | Actual backend |
|---|---|
| `native_doctor` | Local generated profile and QEMU/kernel/initrd/disk checks |
| `native_capabilities` | Selected preparation flags and fixture ownership; does not assert working hardware |
| `native_start` / `native_reset` / `native_stop` | Owned native runner/process group; opt-in persistent root/data, otherwise fresh snapshots |
| `native_status` | QMP status, serial observations and opt-in guest process/status query |
| `native_wait` | Agent-ready, real service event, serial text, frame/nonblack content or stopped state |
| `native_screenshot` | Native Winston software framebuffer, strict 800×480 PPM decoding to PNG |
| `native_log` | Bounded serial/QEMU/launcher/MCU reads with byte cursors; `source="guest"` returns a fresh snapshot of original service logs/processes without a cursor |
| `native_key` / `native_pointer` | Guest evdev writes into the devices shared with native MMUI/xkb |
| `native_pause` | Real QMP `stop` / `cont` |
| `native_firmware_reboot` | Original SafeReboot D-Bus method; opt-in PID1 Linux reset adapter |
| `native_usb_insert` / `native_usb_remove` | Real QMP mass-storage hotplug with a private USB overlay and matching removal event |
| `native_usb_status` | Host attachment state and fresh guest block/mount/service observations |
| `native_collect` | Session evidence JSON, last image and live guest-component log snapshot; no automatic screen-pass claim |
| `native_fixture_select` / `native_fixture_status` | Owned HTTPS response modes/version and bounded counters without credentials |
| `native_sync` | Exact guest sync acknowledgement, separate from installation or durability proof |
| `native_audio_tones` | Stopped private WAV, known 440/880/1760/3000 Hz bands and stereo beep spans |
| `native_installed_audit` | Stopped persistent disks, exclusive state lock and fixed Traffic/VIETNAV CP inventory specs |

Resources: `native://guide`, `native://status`, `native://coverage`. Prompt: `test_native_home`.
Failures include the current observed state and artifact directory. Missing
images, dead services, no framebuffer and failed input writes remain errors.
Disconnecting the client closes its owned process group. Stopping a run early
is recorded as a stop, not a passing completed guest experiment.

## Owned update fixture and offline checks

On an isolated installed-state clone prepared for the Traffic network lab,
use `native_start(lab_fixture="/private/fixture")`. Supply the existing private
certificate/key/auth fixture directory described in [TRAFFIC-LAB.md](TRAFFIC-LAB.md).
The profile must have `lab_network_prepared: true` and no `lab_server_port`.
The server creates a private temporary profile and request log, preserving the
supplied profile and fixture files. It exposes only loopback HTTPS.

`native_fixture_select(mode="closed")` selects a 403 response. Other modes are
`ok`, `auth`, `limit`, `bad_hash`, `slow` and `truncate`; optional `version`
changes the synthetic map version. Call `native_ota_check`, then inspect
`native_fixture_status` and fresh app state. Selecting a mode or acknowledging
the check does not prove an update. Summary response counts cover the last 512
completed requests, with a separate lifetime total and unknown URLs grouped as
`other`. Slow/incomplete handlers are closed when stopping the owned fixture.

`native_reset` recreates the owned fixture, preserving its selected mode/version
but clearing request history. `native_stop` and disconnect close both the guest
and fixture. An externally managed fixture port remains externally owned.

Before stopping, `native_sync` confirms the exact guest sync ACK. After stopping,
use `native_audio_tones(card=0)` on an audio-capture-enabled run. Select
`start_frame`/`end_frame` to limit a longer capture to at most 120 seconds;
10 ms windows suit the modeled 20 ms short beep. The tool returns bounded
measurements and saves detailed windows privately, without returning raw audio.

`native_installed_audit(kit="/private/KIT.zip", spec="traffic_lab")` compares
the stopped state with the unchanged supplied ZIP. `traffic` selects the base
Traffic spec; `traffic_lab` includes lab runtime files. An explicit prepared
`profile` permits this audit without first booting a guest. This performs file,
mode and marker checks under the existing state lock, without running the kit.
Inventory matches do not establish successful installer UI or reboot behavior.

## Control implementation and verification

`--agent-control` is explicit diagnostic instrumentation in the disposable guest.
It reads a small whitelist of request types from the existing serial console.
Replies are request-tagged, base64-framed and bounded; interleaved boot logs are
not interpreted as replies. There is no arbitrary shell/eval, host command or
filename operation. Snapshot capture stops the compositor only long enough to
copy its framebuffer, then resumes it before compression.

Unit/stdio tests use **labelled test doubles** for lifecycle, protocol framing,
images and isolation. They do not validate original firmware boot/input behavior.
The real-QMP smoke test uses an actual QEMU ARM machine without firmware and
verifies pause/resume/cleanup, not a JCI HomeScreen. Full native validation needs
the original prepared guest images; run `scripts/check-native-mcp.py --native`
with CMU_NATIVE_CONFIG to collect that evidence.

```sh
python -m unittest discover -s tests -p 'test_native_mcp.py' -v
python scripts/check-native-mcp.py --protocol-only
python scripts/check-native-mcp.py --fixture # labelled socket peer, not firmware validation
python scripts/check-native-mcp.py --qmp-only # actual qemu-system-arm, no firmware
python scripts/check-native-mcp.py --native   # original prepared inputs required
python scripts/check-native-mcp.py --native --settle-seconds 12 \
  --keys enter cw cw enter back # save an image after every input; inspect the results
python scripts/check-native-mcp.py --native-lab \
  --lab-fixture /private/fixture --kit /private/KIT.zip # isolated installed clone required
```

The native-lab check validates actual MCP dispatch, original beep/focus requests,
four modeled stereo beep bursts, a guest HTTPS 403, sync, fixture cleanup and
eight kit-byte matches. It selects all fixture modes but only requests the 403
case; it does not repeat installation or enable disabled Traffic auto alerts.
Its report and raw captures stay private. Review and sanitize evidence separately.

The sequence is a reproducible observation, not a guaranteed route: startup
timing and initial focus can differ. `--key-settle-seconds` controls the delay
before each image. The validator checks process liveness and actual MCP
transport/capture; it leaves UI outcome verification to the inspecting agent.
On failure it attempts to collect diagnostics before stopping its owned guest.

Keep generated images, serial logs and raw frames under `local/` or `runs/`,
which are gitignored. Do not commit firmware, accounts, native images or maps.
