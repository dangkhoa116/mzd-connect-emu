# Lighting, buttons, suspend and audio priority

This extends the [vehicle lab](VEHICLE-LAB.md) for native app development.
Keep the successful USB install and use a stopped, locked clone. App program
bytes remain unchanged. New peripherals and test clients are explicit lab
inputs; their fidelity limits remain part of the result.

## Lighting

The original VIM handles VIP `0xe0`, one byte: 0 writes `CAN_Day_Mode=0`, 1
writes 1. Original BLM settings watches the GPIO and, in Auto, chooses night
(3) or day (2). `native_vehicle_event('illumination', 0|1)` now uses this
path. The earlier HEC-field experiment is retained in historical results;
HEC ACK was not proof of day/night handling.

The generic guest needs the lighting preference that firmware normally reads
from NVRAM. The lab-only `cmu_lab_nvram` module provides
`/sys/class/nvram/nv-config/keys/lvds_bright_mode`, initially `auto`. Original
`libjcinvram` reads it unchanged. The guest supervisor retains this one key in
the clone's `/data_persist/cmu-lab/lighting`. It does not implement full NVRAM
blocks, flash transactions or manufacturing settings.

The original watcher expects EPOLLIN edge notifications and reads a separate
value descriptor. Modern Linux GPIO sysfs uses EPOLLPRI and requires a read on
the watched descriptor to acknowledge each edge. `--lab-lighting-compat` is an
explicit, narrowly scoped preload adapter for that one pin. It translates the
epoll registration and acknowledges delivered edges. The original watcher,
NVRAM read, pin interpretation and settings notifications remain original.
It does not write the consumer global or emit replacement settings signals.
Retain the adapter selection and delivered-event count with each run.
For this original infinite watcher only, the adapter retries `epoll_wait`
after EINTR. A real kernel suspend/resume produces that interruption in the
tested guest; allowing it to reach the original callback ends the watcher.
The log retains interrupted count and the last error even after successful
delivery resumes. Other descriptors and finite timeouts keep their behavior.
The same option adapts only the private build copy of the pinned GPL GPIO
module: VIP changes to the input Day_Mode line notify its value attribute
without requiring an edge setting the original watcher never requests. The
pinned upstream checkout remains unchanged; the build-source hash is recorded.

`vehicle_status` reports the pin, original settings replies, and a bounded
read-only observation of `BLM_SETTINGS_global_DisplayDayNight` in the original
settings process. The latter has no arbitrary address/PID arguments and is
bound to the exact firmware hash and symbol offset. Compare pin 0/1 against
consumer 3/2; the injector's own state is insufficient. Physical backlight
luminance requires separate calibration.

Generic settings is on the HMI D-Bus. The namespace is
`com/jci/blm/settings`, group `Display`. Its `Get_Settings_S16` signature is
`sssuu` (three strings and two uint32s),
and replies are int16 value, uint32 user data, uint32 status. Status 100 is
success. Action bits and the high-word key ID select different callbacks;
zero/default replies must not be mistaken for the effective day/night state.
`native_display_setting` is an experimental original settings request, and
fails if the original service rejects it. It does not bypass failed range or
registry validation. Auto pin behavior and forced preference changes are
separate assertions.

## Original VIM switch buttons

`native_vip_button('enter'|'back'|'home')` queues a press and release with a
bounded hold interval through original VIM SW3/SW4 handlers. Raw groups are
`0xab`, `0xb3`, `0xb2`; state byte 1 presses, 0 releases. Default production
handlers emit Enter 28, Backspace 14 and Home 102. The tool does not call the
host keyboard helper. Physical Commander wire attribution and exact debounce/
long-press timing still need a controller trace.

Inspect the original UI before and after each action. Enter can open the
stock no-phone dialog from Communication; Back closes it. Home must also be
tested from another screen. A queue/ACK alone does not verify those outcomes.
The retained native run opens/closes the dialog with Enter/Back. Its Home
request leaves that dialog visible. The later native keyboard routing control
below diagnoses that earlier result; historical frames remain unchanged.

### Bind MMUI to the VIM device

`--lab-vip-keyboard` selects the original VIM-created `Virtual Keyboard` for
MMUI's native TUI reader. After the VIP handshake the guest finds exactly one
matching Linux input device and creates `/dev/input/cmu-vip-keyboard`. Missing
or ambiguous devices fail boot preparation. The generated MMUI service args
select this alias. The host lab keyboard remains separate. The native control now
observes VIM Home press/release at MMUI and a return from the no-phone dialog
to the original HomeScreen. The same route also returns from Applications
after a real generic-kernel RTC s2idle cycle. One Back from the stock Vehicle
Status Monitor detail returns exactly one level to Applications, preserving
the selected row. After original firmware SafeReboot, the alias is rediscovered
and Enter/Home work again with a new kernel boot ID and fresh services.
See the [matched controls and reviewed frames](../results/2026-11-13/native-input/).

Earlier profiles gave MMUI the host `CMU emulator keyboard`. Winston's udev
plugin also discovered VIM's actual keyboard, so VIP Enter/Back reached the
browser while VIP Home missed the native MMUI reader. A matched control
observes Home from the host keyboard at the original reader and a return from
the no-phone dialog, whereas VIP Home produces no reader event.

`--lab-input-trace` is optional read-only instrumentation of the original TUI
reader. It records opener/start status, only Enter/Back/Home key pairs, selected
read/select errors and Linux process IDs. Source 1 denotes the VIM alias;
source 2 denotes the host keyboard. Trace output is bounded to 256 records per
process, and retained raw logs stay private. It does not translate/inject keys,
change callbacks, or declare UI success. The builder checks original reader,
UI manager and MMUI identities, resolves locally loaded reader exports from
the existing library, and requires a fully resolved old-libc shared object.

## Kernel suspend and RTC wake

Build the generic kernel with `scripts/build-software-kernel.py
--power-management`, then prepare the matching guest/module tree with
`--lab-vehicle --lab-power`. This adds PM/suspend and PL031 RTC class, sysfs and
character-device interfaces. The default kernel profile is unchanged.

`native_suspend_cycle(mode='freeze', seconds=5)` blanks through LVDS, arms a
3..10-second RTC alarm, writes the real kernel suspend state, then restores
the display. It does not pause QEMU. It refuses to replace an existing RTC
alarm. Verify `suspend_stats/success`, kernel entry/exit logs, unchanged boot
ID, live services and a fresh original framebuffer. Guest clock deltas alone
are not a suspend assertion.

Without patch `0021` the ARM virt platform advertises only `s2idle`, and
`mode='mem'` is rejected; it never silently substitutes s2idle. With `0021`,
QEMU implements PSCI SYSTEM_SUSPEND and the kernel selects `[deep]`: the second
CPU is unplugged, the first is powered off, QMP reports `suspended`, and the
PL031 alarm (or QMP `system_wakeup`) restarts it at the resume entry point.

```sh
python scripts/check-deep-sleep.py --qemu /path/to/qemu-system-arm \
  --kernel /path/to/power-management/vmlinuz
```

This check needs no firmware. The original userspace slept and woke 16 of 16
times in two guests with `--steady-rtc`, on the same boot [pc]. After startup the
Home screen before and after the sleep is byte for byte the same, and keys still
work. Prepared `--lab-power` guests use that option: WSL steps its wall
clock by about 6 s, and an alarm already in the past never fires. One earlier
run on the host clock did not wake; this is the likely cause, not a proven one.

Original
i.MX6 power domains, DRAM retention, MCU wake pins, ACC shutdown/save ordering
and physical current draw are not established by this generic-kernel cycle.

## Original audio priority and virtual PCM

`native_audio_focus_probe` uses the original Lua D-Bus libraries and original
AudioManager. Three owned clients register `Media/permanent`,
`InfoMix/transient`, and `Telephony/transient`. It retains actual focus
callbacks, declares synthetic app activity, releases/closes sessions, and
restores the manager's original enabled state if it changed it. The source
matrix/control logic is hash-checked; a different similarly named matrix in
the firmware is not interchangeable with the one SM actually starts.

Use `--lab-audio-pcm` plus `--audio-capture` for acoustic evidence. The test
clients generate owned 440/880/1760 Hz clips and play through a separate named
ALSA plug/dmix route on virtual HDA. Original manager callbacks start/stop
those players. Existing app PCM names are unchanged. The lab has a 20-second
watchdog and each clip lasts at most 10 seconds.

After stopping QEMU, measure the private WAV with:

```sh
python scripts/check-audio-tones.py /private/run/guest/audio0.wav \
  --out /private/tone-measurement.json
```

Require Media alone, simultaneous Media+InfoMix, suppression during Telephony,
and Media recovery, alongside the matching original focus callbacks. Allow
for buffers at transitions. This establishes virtual mixing and focus-driven
preemption. Exact DSP/Bose gain, fractional ducking curves, hardware latency
and physical speakers remain separate. A focus callback without PCM evidence
does not prove acoustic behavior.

The unchanged Traffic Alert `/say?test` / `aplay` path remains independently
testable. Its current sound script does not request AudioManager focus. Do not
claim that this fixture gives the installed app automatic music ducking or
changes its program bytes.

### Original driver-side mixer endpoint

Add `--lab-audio-mixer` to a `--lab-vehicle --lab-audio-pcm` profile to expose
the fixed ALSA `driversideMute` stereo element expected by original AudioControl.
Supply ALSA development headers under the dependency root's `usr/include/alsa`;
the helper links to the supplied firmware's original `libasound`, with an
additional audio ABI hash gate. Boot creates the owned software-volume element
before SM starts, verifies two integer channels with range 0..99 and initial
99/99, and fails on incompatible control identity or gain.

`native_audio_focus_probe(mode='stock')` registers `USB/Media`, `Navi/InfoMix`
and `BTHF/Telephony` using the original manager. The original named-source
control logic changes `Generic_Mixer`, whose original AudioControl callback
writes ALSA gain. The fixture media passes through `cmu_lab_media`; alert/call
tones use the independent `cmu_lab_mix`. An outer plug converts mono to stereo
before the per-channel software volume. The helper's `status` is read-only;
neither the probe nor its focus callback assigns mixer gain.

Compare `mode='generic'` on the same profile as a control: arbitrary lab client
names exercise priority without the named Navi mixer hook. Require original
focus callbacks, independent ALSA readback, then finalized PCM measurements
of **both** channels (`channel_amplitude_pcm16` in `check-audio-tones.py`).
The supplied logic requests driver-side mute 0 and restore 99; it does not
establish a fractional ducking curve or a complete physical speaker layout.
The explicit software endpoint maps 0 to -51 dB and 99 to unity. Its lowest
setting is attenuation, not digital silence, and that curve is a lab model
rather than a measured Mazda DSP transfer function. Report measured amplitudes
alongside the original integer request, without equating the two units.
Default profiles and the installed app's PCM names/program bytes remain as
before. The endpoint affects only the owned media fixture, and does not add
AudioManager participation to Traffic Alert's existing raw `aplay` backend.
See the [measured generic/named-source, RTC and reboot controls](../results/2026-11-13/audio-mixer/).

### Traffic's actual HMI beep route

The supplied Traffic 1.5.2 G01 release leaves `VOICE_UI` disabled and forces `voice=off`;
automatic beep/spoken alerts are disabled. Its status notices omit `beepTiming`,
whose stock SbnCtrl default is silent. Touching its widget still calls the stock
`framework.common.beep("Short", "Touch")`, sending `PlayAudioBeep` to MMUI.
The `/say?test` operation instead exercises the optional WAV player backend.
Use `--lab-traffic-beep` with `--lab-audio-mixer` and
`native_audio_focus_probe(mode='traffic_beep')` to test these distinct boundaries.

The probe requires the exact installed 1.5.2 HMI hash, a complete release
configuration with `voice=off`, and `SAY=none`. Save complete settings through
the original UI; a lone `voice` line is not a valid saved configuration. On a
stopped-state clone, disable the optional WAV fixture in supported `say.cfg`.
Enable Notifications through the original Traffic UI, wait for valid GPS, then
visually verify Home before running.
The original daemon is paused while its normal JSON/JSONP feed receives
controlled camera/counter inputs. Two stable updates per phase reach the
original notification logic while idle, during music, during a call, and after
the call. The duplicate control repeats the same camera key. No JavaScript
beep is injected and the release's test flag stays off.
Original AudioManager USB/BTHF clients supply owned background tones. Feed
bytes are restored and the original daemon resumed on success or failure.
Run this feed-pause test without `--startup-diagnostics`: that mode attaches
strace to SM descendants, and a transient tracing stop can make the producer
preflight conservatively refuse the probe. A refusal is not a completed
automatic-warning test. The explicit native beep fixture does not pause that
producer and can run with diagnostics enabled.

The optional preload only records the original
`AUDIOSETTINGS_BLM_BeepPlay_Async` call/result, without changing parameters,
callback or result. A queued client request does not establish service-side
policy or audible output. Verify that the original `jciaudiosettings` service
and its output path actually run before claiming beep mixing, call suppression
or latency. The minimal software-system service subset does not include it.
Zero counter-triggered requests in this release do not establish enabled-beep
deduplication; that feature is switched off. The tests do not establish
GPS/camera detection or real speakers.
See the [exact G01 release observations and remaining service gap](../results/2026-11-13/traffic-automatic-beep/).

### Original beep service and modeled MCU output

`--lab-beep-output` additionally starts the supplied `jciaudiosettings`
service. It requires `--lab-traffic-beep`. The lab replaces its unavailable
`stage_3` startup dependency with the already-running original audio manager,
amplifier, BLM settings and VBS services. The service binary and its priority
configuration stay unchanged.

`native_audio_focus_probe(mode='beep')` issues explicit short-beep requests to
that original service during a stock USB/BTHF focus sequence. This is
a service fixture, separate from Traffic's disabled automatic warning branch.
The lab VIP peer observes new checksum-accepted `0x188` messages with the
`a0 27` BeepControl prefix after the original VBS and VIM have serialized them.
Transport retransmissions do not retrigger output.

The optional virtual transducer accepts only the observed short tuple
`03 00 01 02 00`, then plays through `cmu_lab_mix`. It deliberately has no
audio-focus or call policy. The 3 kHz, 20 ms, amplitude-4000 waveform is an
explicit lab mapping: physical MCU units, timbre, gain and speaker placement
are not calibrated. Unsupported tuples are reported without sound. Inspect
native replies, MCU commands and captured PCM separately before claiming a
particular condition was audible or suppressed.
The endpoint writes 8192 silent guard frames after each 882-frame tone so
dmix shutdown on an otherwise-idle HDA device cannot truncate the short beep.
Measure the modeled 3 kHz component with `check-audio-tones.py --window-ms 10
--threshold 1500`; the default 100 ms windows dilute a 20 ms pulse. Inspect
both channels and correlate bursts with accepted MCU commands.
See the [measured lifecycle, HMI and installed-release results](../results/2026-11-13/native-beep/).

## Physical CAN input boundary

See [CAN capture and original MCU replay](MCU-CAN.md#socketcan-capture).
`capture-can-input.py` receives bounded classical SocketCAN frames on a named
Linux interface and emits the existing MCU input format. It never transmits
or configures the adapter. Controller ACK/listen-only configuration is outside
this receiving program. Capture output stays private.

Its explicit instruction-rate mapping is a replay clock, not CAN bit timing.
Physical adapter validation, a known-good CMU bus trace, TAU application
semantics, error/bus-off recovery and electrical behavior need their own
evidence. Decoder fixture tests do not prove a physical connection.

The USB skill's interactive driver also exposes `vip_button`,
`display_setting`, `suspend_cycle`, and `audio_focus_probe`. Keep raw logs and
WAV private and publish selected consumer values, counters, tone metrics,
reviewed screenshots and input/artifact hashes with each result.
See [measured results and remaining gaps](../results/2026-11-13/device-lab/).
