# Native vehicle, encoder, display and audio lab

This opt-in lab sends synthetic VIP application messages to the original ARM
VIM and CAN/BCM/settings modules. It makes app development exercise their real
consumers. It does not model physical CAN nodes, the original MCU, or complete
Commander hardware. The original software graphics path still uses Mesa.

For the newer GPIO lighting path, original VIM switch buttons, kernel RTC
suspend and original AudioManager/PCM checks, follow [the device lab](DEVICE-LAB.md).

## Preparation

Use the [installed Traffic Alert state](TRAFFIC-LAB.md) for app checks. Preserve
the successful USB install and clone only stopped, exclusively locked state.
Never write a mounted image with debugfs. Keep generated images, firmware,
clips, captured WAV and raw logs private.

Add `--lab-vehicle` to `scripts/prepare-software-system.py` with the existing
`--vehicle-services --agent-control --agent-virtio` inputs. It excludes
`--mcu-bridge`. The builder checks the exact firmware consumers listed in
[`config/lab-vehicle-inputs.json`](../config/lab-vehicle-inputs.json). These
contracts apply to those binaries; another firmware needs independent review.
The unchanged pinned external `vip-protocol.c` supplies framing, ACK/retry and
startup. Repo-owned `lab-vip-service.c` supplies a bounded 64-message queue and
fixed local controls. No event is injected implicitly at boot.

For sound checks, optionally prepare a fresh stopped clone and a private clip:

```sh
python scripts/prepare-vehicle-lab.py --source-state /private/installed-state \
  --state /private/vehicle-state --fixture /private/sound-fixture \
  --sound-fixture /private/beep.wav
```

The clip must be mono PCM16 at 22050 Hz, at most 10 seconds. The script preserves
app executable bytes, sets the clone's `voice=beep`, writes `voice/beep.wav`,
and selects the app's supported `SAY=aplay`, `SAY_DEV=plughw:0,0` backend in
`say.cfg`. It verifies all three file contents and sets readable file modes.
Omit `--sound-fixture` for an unmodified clone. This is a lab fixture, not a
claim about the car's default audio route. The app's auto backend is silent in
the supplied version, and original audioPlayer/ducking needs separate testing.

Start the USB skill's interactive driver with the new profile, clone state,
and optional `--audio-capture`. Keep stdin open. An already configured isolated
network fixture can be retained with `--lab-fixture`; this lab does not require
public network access. WAV capture requires `audio_devices` in the profile and
a QEMU build with the `wav` backend. Ordinary runs retain the silent backend.

## Fixed controls and actual readback

The MCP additions are `native_vehicle_event`, `native_vip_input`,
`native_display_mode`, `native_audio_summary`, and `native_traffic_sound_test`.
The driver exposes the corresponding JSON operations:

```json
{"op":"vehicle_event","feature":"speed_raw","value":60}
{"op":"vehicle_event","feature":"parking_brake","value":0}
{"op":"vehicle_event","feature":"brake_pedal","value":1}
{"op":"vehicle_event","feature":"gear_raw","value":2}
{"op":"settle","seconds":3}
{"op":"log","source":"vehicle_status"}
{"op":"vip_input","encoder":"encoder2_cw","steps":1}
{"op":"settle","seconds":10}
{"op":"frame","label":"after-vip"}
{"op":"display_mode","mode":"blank"}
{"op":"frame","label":"blank"}
{"op":"display_mode","mode":"normal"}
{"op":"audio"}
{"op":"traffic_sound_test"}
{"op":"settle","seconds":4}
{"op":"audio","start_frame":12345}
```

Replace the audio cursor with the previous capture's actual frame count.
Inspect each observation; a delay is not a UI assertion. No arbitrary shell
or arbitrary VIP packet operation is exposed.

| Feature | Accepted input | Original contract |
| --- | --- | --- |
| `speed_raw` | 0..65535 | VIP 0x100, mask 1, four identical little-endian u16 wheel values; BCM `GetCarSpeed` returns their average |
| `parking_brake` | 0/1 | VIP 0x118 HEC record, parking field; BCM `GetPrkBrkActv` |
| `reverse` | 0/1 | Same HEC record, reverse field; settings `GetRevLampResp` / `RevLampResp` |
| `illumination` | 0/1 | VIP 0xe0 -> original VIM CAN_Day_Mode: 0 night, 1 day; requires Auto preference |
| `ignition_raw` | 0..255 | Same HEC record, raw ignition field; BCM `GetIgnitionStatus` |
| `brake_pedal` | 0/1 | VIP 0x103, mask 3, brake and gear bytes; BCM getter |
| `gear_raw` | 0..255 | Same 0x103 record; BCM `GetGearPos` |
| `encoder1_cw/ccw` | 1..20 steps | VIP 0x84/0x85, original VIM mouse wheel handler |
| `encoder2_cw/ccw` | 1..20 steps | VIP 0x86/0x87, original VIM key handler |

Wheel values have no asserted km/h conversion. Gear and ignition numbers have
no asserted vehicle enum interpretation. These are VIP IDs, not physical CAN
identifiers. Traffic Alert's displayed speed still comes from the separate LDS
GPS fixture; the BCM getter check does not prove that widget uses wheel speed.
HEC sends a full record and preserves sibling values from earlier
requests in the same peer process. Its explicit lab initial record is parking
brake 1, ignition 1, all other modeled fields 0. Sending any HEC field also
sends those sibling defaults, rather than preserving unknown real-car state.
The combined brake/gear record similarly starts at 0/0. A guest reboot resets
these peer values; they are not persisted app settings.

`QUEUED` establishes admission only. `LAB_VIP_SENT` and `LAB_VIP_ACK` establish
protocol progress. `vehicle_status` separately queries original D-Bus consumers
and retains selected original settings signals. Compare all three where
relevant. This firmware's `GetHECIlluminationStatus(2|3, userInfo)` does not
populate value/type outputs; zero replies there are not proof of light or
reverse state. Use the dedicated reverse getter for reverse. Selected settings
signals confirm parking changes, but no type-2 illumination notification was
observed after the historical raw HEC probe. The newer device lab instead uses
the original VIM GPIO path and original BLM consumer; keep its evidence separate
from the earlier failed HEC probe.

Contracts were recovered with local ARM disassembly and selected original
decoder execution in Unicorn, then checked in the native guest. REA's available
Windows provider did not support these ARM ELF targets; no REA decompilation
result is asserted. Native readback remains the evidence for the tested cases.

For encoder 2, inspect stock Home selection before/after and reverse the
direction. Press/back/home shortcuts in `native_key` remain a separate evdev
path. The VIP steering-button handlers are not established Commander push,
Back or Home mappings. Do not relabel them as such.

`blank`/`normal` call the LVDS adapter and wait for compositor completion.
Require an all-black framebuffer, restored UI and running guest services.
This does not execute physical ACC, suspend, deep sleep or watchdog recovery.

`/say?test` runs the installed original CGI and `speedmap-say.sh`. Its `ok`
reply can occur without a playable clip. Require a silent control followed by
nonzero PCM in a new frame window. `audio_summary` reads at most 120 seconds
per call, returns the next cursor, peak/RMS/sample count/hash, and distinguishes
live/unfinalized headers and unopened streams. QEMU can stop advancing the
file while a virtual card is idle; WAV duration is not elapsed wall time.
PCM output alone does not establish correct speech, priority/ducking, physical
speakers, or automatic camera announcement behavior.

## Evidence and regression

The [2026-11-12 results](../results/2026-11-12/vehicle-lab/) retain sanitized
consumer values, PCM metrics, reviewed frames, input hashes and app-byte audit.
Raw coordinates and audio remain private. The original successful install,
GPS/HTTPS update and firmware reboot results remain separate evidence.

Run `test_native*.py`, MCP protocol/labelled fixture checks, original BusyBox
shell syntax checks and the USB skill validator when changing these controls.
After stopping the guest, run the existing Traffic lab audit spec against its
state and original ZIP. Consumer values and UI/audio observations, rather than
host-unit tests, establish the native behavior.
