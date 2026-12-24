# Original-consumer vehicle and audio checks

[Reproduction](../../../docs/VEHICLE-LAB.md) ·
[Metadata](metadata.json) · [Consumer observations](observations.json) ·
[Audio measurements](audio.json) · [Frame inventory](frames.json) ·
[Stopped-state audit](installed-audit.json).

The original ARM Opera/MMUI, VIM and VBS modules ran in the software-system
guest, using a separate clone of the installed Traffic Alert state. No app
program was patched. These observations extend the earlier USB/GPS/HTTPS
tests; this run did not reinstall the kit or repeat firmware reboot checks.

| Case | Actual observation |
| --- | --- |
| Wheel input | Four synthetic raw wheel values 60 → original BCM `GetCarSpeed=60`; restored to 0 |
| Parking brake | Original BCM and settings parking readback 0 → 1; original settings type-1 signals agree |
| Foot brake / gear | Original BCM getters 1 / 2 → 0 / 0; numbers are raw firmware fields |
| Reverse | Original settings `GetRevLampResp` and `RevLampResp` signal 1 → 0 |
| Ignition byte | Original BCM `GetIgnitionStatus` 1 → 0 → 1; no physical ACC/suspend assertion |
| Protocol delivery | All 16 requested VIP events sent and ACKed; consumer checks recorded independently |
| Rotary encoder 2 | VIP 0x86 moved original Home Communication → Navigation; 0x87 restored Communication |
| Display | LVDS blank/status report blank; actual framebuffer has zero nonblack pixels; normal restores the exact original Home image hash |
| Traffic sound test | Two original `/say?test` requests each produce new nonzero PCM through the supported app aplay route; earlier control is silent |
| Installed app | Eight program/runtime files, including `speedmap-say.sh`, match the supplied ZIP byte-for-byte; no disabled/installing marker |
| Map retention | The previous fixture map SHA `8e9fed5082799645e38db3f6a8a9b8e93d7a64aa4740c29e41b567c1ab2d7f26` remains unchanged |
| Illumination probe | Raw HEC input is ACKed, but no settings type-2 illumination signal or valid getter readback is established; **unverified** |

![Home after VIP encoder 2 clockwise](vip-cw-navigation.png)

![Home after VIP encoder 2 counterclockwise](vip-ccw-communication.png)

The final session is `67f3cb3aabc34b79b1f6c4bbc87b8d09`, boot
`5f9b20e6-5d53-4fed-a034-13fe3b55bf73`. Original VBS/MMUI/USB/update/audio
service STARTED events and final live Opera/compositor/SM observations are
retained. The lab uses the pinned external protocol engine, generic
`6.1.176-cmu-soft` kernel, virtual HDA and software compositor. Firmware,
kernel, initramfs, QEMU, helper and source baseline hashes are in metadata.
The vehicle path uses the synthetic peer rather than the original MCU bridge.
Traffic Alert's visible 60 comes from the separate LDS GPS fixture. The wheel
test establishes the original BCM getter, rather than a widget speed source.

Sound uses a separately supplied private 7680-frame mono 22050 Hz clip
(SHA `f2240a0d1b9bf638d10f90014af773187c7de47f06ae325c646e23e2d38d4a9f`)
and the app's explicit `aplay` backend on `plughw:0,0`. No vendor clip or WAV
capture is published. The control has 5109 stereo 44100 Hz frames, all zero.
The two live output windows each have 14336 frames, peak 15572, and respectively
27774 / 28666 nonzero samples. RMS is 7893.93 / 8040.42. The live headers were
unfinished, and shutdown finalized 34432 total frames. Live windows therefore
do not establish complete cue length or waveform fidelity. The second virtual
card never opened an output stream. No automatic camera announcement, speech,
audioPlayer backend, priority/ducking or physical audio validation is claimed.

An early screenshot during startup was black despite agent readiness. Final
Home frames were reviewed after original service startup and settling; agent
readiness alone was not counted as Home. Initial HEC probes also used the
wrong method signature, then found selectors 2/3 leave output values unset.
The final checks use the dedicated reverse getter and actual original signals.
The original dbus-monitor rejects `--address=...`; the final profile uses its
supported separate address argument and checks monitor liveness. Those failed
development observations are not passes in the final run.

Validation: 22 native protocol/storage/USB/audio/control tests, 3 isolated
Traffic fixture tests, MCP stdio protocol (24 tools), labelled lifecycle
fixture, original BusyBox shell syntax/LF checks, and skill validation pass.
These host checks are separate from the native observations above.

Physical CAN timing/nodes, Commander push/Back/Home delivery, encoder-1 UI
behavior, reverse-camera video, illumination/theme, ACC/deep sleep/watchdog,
Bluetooth/CarPlay and Vivante graphics remain outside this verified subset.
Raw logs, credentials, GPS coordinates, firmware and disk overlays stay private.
