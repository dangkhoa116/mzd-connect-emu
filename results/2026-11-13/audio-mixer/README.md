# Original named-source policy reaches virtual stereo gain

The earlier generic Media/InfoMix/Telephony clients established priority and
virtual mixing. Their arbitrary stream names did not exercise the supplied
firmware's named Navi mixer hook. This milestone adds an opt-in ALSA endpoint
for that original path, while preserving the original AudioManager,
AudioControl and installed Traffic Alert program bytes.

The original control logic requests `Generic_Mixer` driver-side coefficient
0 when Navi gains focus and 99 when it loses focus. Original AudioControl's
configuration writes the `driversideMute` ALSA element. The new software
endpoint supplies that missing stereo element; its helper creates/validates
it before SM starts and subsequently only reads it. The test clients never
assign gain in their focus callbacks.

The endpoint has an **explicitly modeled -51 dB to 0 dB curve**. Integer 0
therefore attenuates the left media tone to about 14 PCM16 units, rather than
digital silence; integer 99 restores about 5,000. This curve is not a measured
Mazda DSP transfer function. Original policy, ALSA integer readback and virtual
PCM measurements are separate evidence.

| Boundary | Measured result |
| --- | --- |
| Generic-name control, same endpoint/profile | Media + InfoMix remain about 5,000 per tone in both channels |
| Original USB/Navi names | ALSA 99/99 -> 0/99; media about 14 left / 5,000 right while the alert remains about 5,000 in both channels |
| Navi release and repeated request | 99/99 restoration, then 0/99 again; stereo media recovery between the two alert intervals |
| Original BTHF name | Media/alert clients lose focus; measured call tone alone, then stereo media recovery |
| RTC wake | The named-source control and PCM attenuation repeat after a real five-second `freeze`/s2idle cycle |
| Firmware reboot | Fresh ALSA endpoint at 99/99; the same named-source/PCM control passes with a new kernel boot ID and QMP RESET |
| Installed Traffic Alert | Original `/say?test` returns `ok` and produces nonzero virtual PCM through its existing raw `aplay` backend |
| Stopped state audit | Eight selected program/runtime files match the supplied ZIP; map/version hashes and audited marker state match the preceding milestone |

The final native session is `baa9f2a9e5a448199e00312e5e9bbb68`, using the
private `guest50-original-stereo-mixer` profile. The initial kernel boot ID is
`5756f801-d734-4254-acef-a790cc6ea7bb`; after original SafeReboot it is
`d9ee5501-3512-4fe7-af86-2ea28a4b2279`. The RTC counter reaches success 1,
fail 0 with kernel s2idle entry/exit before reboot. The final boot count is 2,
QMP reset count 1, with fresh Opera/compositor/SM status and reviewed Home
frames. One status observation raced the reset and returned “Native guest
rebooted during operation”; later fresh status and the new boot ID establish
recovery. The immediate SafeReboot method reply alone is not treated as reset
verification.

[metadata.json](metadata.json) records 22 original firmware identity gates,
46 independently checked packed artifacts, exact kernel/base/QEMU inputs,
and the isolated ALSA header package identity. Only development headers from
that host package were used; the guest helper links to the supplied firmware's
original `libasound`. [focus-and-lifecycle.json](focus-and-lifecycle.json)
records original callbacks, nine independent ALSA readbacks for each of the
three stock-name runs, RTC counters and reboot observations.

[tone-summary.json](tone-summary.json) separates the generic control, initial
stock-name run, post-wake run and post-reboot run by actual capture frame
cursors. It reports steady-window medians and measured left/right media ratios
near -51 dB. [tone-windows.json](tone-windows.json) preserves both channel
measurements in 100 ms windows, including transitions. Capture time is audio
stream time, not continuous wall time. The separate Traffic Alert slice has
15,256 frames and 30,504 nonzero samples after capture finalization; the earlier
live observation is retained separately. This is output evidence, not speech
quality or automatic app ducking. [installed-audit.json](installed-audit.json)
was collected after stopping QEMU with its state lock held exclusively.
[frames.json](frames.json) identifies four reviewed Home screenshots.

Prepare with `--lab-vehicle --lab-audio-pcm --lab-audio-mixer` and the required
ALSA development headers. Use `native_audio_focus_probe(mode='generic')` and
`mode='stock'`, or the USB skill driver's corresponding JSON operation. The
default mode retains the earlier generic clients. Stock mode waits for actual
gained callbacks, releases/repeats Navi before the call control, then closes
all three sessions. Verify finalized PCM independently; the tool deliberately
continues to return `pcm_ducking_verified: false`.

The outer plug converts mono fixture input to stereo **before** the software
volume so only the selected channel is attenuated. An intermediate bootstrap
profile placed a `channels` field inside softvol's slave definition; this old
ALSA rejected it with `Unknown field channels` and boot failed closed. The
final profile moves the conversion constraint to the outer plug. That failed
development run is not counted as native audio validation.

Validation passed 23 native Python tests, two tone-measurement tests (including
a right-channel-only control), the MCP stdio/schema check with 28 tools,
original BusyBox/Lua syntax and LF checks, and USB skill validation. Firmware,
disk images, raw service/GPS logs, keys and WAV captures remain private.

This is a virtual endpoint for owned tones. It does not model physical
DSP/Bose gain, fade timing, speakers or a full multichannel vehicle layout.
The installed Traffic Alert script still does not request AudioManager focus;
this work does not silently add that behavior or change its PCM configuration.
Physical CAN/Commander wiring and i.MX6 deep sleep remain separate gaps.
See the [device lab](../../../docs/DEVICE-LAB.md) and updated
[USB test skill](../../../skills/mzd-usb-install-test/SKILL.md).
