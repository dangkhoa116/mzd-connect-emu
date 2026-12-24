# Original beep service and virtual output

The opt-in `--lab-beep-output` profile now runs the supplied
`jciaudiosettings` service and turns its accepted MCU short-beep commands into
virtual PCM. This closes the missing service/output boundary from the
[previous Traffic warning review](../traffic-automatic-beep/).

The path is original HMI/MMUI or an explicit service fixture → original
AudioSettings → original VBS/VIM → checksum-accepted VIP BeepControl → modeled
transducer. The service binary and its priority XML are unchanged. The lab
adapts unavailable startup dependencies and adds the transducer at the MCU
boundary; it does not add a second audio-focus policy.

## Measured behavior

Each service request below produced one MCU command and a stereo 3 kHz burst:

| Request condition | Initial boot | After RTC s2idle | After original SafeReboot |
| --- | --- | --- | --- |
| Idle | 1 | 1 | 1 |
| USB music | 1 | 1 | 1 |
| BTHF focus held | 1 | 1 | 1 |
| USB recovered after BTHF | 1 | 1 | 1 |

These are twelve explicit service requests, separate from the installed
Traffic app. Original AudioManager callbacks suspended and restored the owned
USB fixture around BTHF and both sessions closed each time. The current lab
still permits the short beep during synthetic BTHF focus. **Physical-call
beep suppression is not established.** No additional suppression was invented
in the transducer. See [phase and original consumer observations](observations.json).

A manual touch on the installed Traffic widget supplied a separate end-to-end
control: one original native-client request, one MCU command, and the
thirteenth captured burst. Client result 0 means queued. The original service
is asynchronous, so the first status snapshot after the touch precedes its
later MCU command. The final command timestamp precedes the subsequent
automatic-warning probe; it is not counted as an automatic alert.

The stopped capture contains **13 detectable bursts at full modeled amplitude
on both channels**, including idle, music and BTHF backgrounds. The initial version
closed dmix too soon on an otherwise-idle device and could truncate a short
beep. The endpoint now writes 8192 silent guard frames after the 882-frame
tone. Each successful render reports 9074 total submitted frames. Known-tone
measurements confirm the pulse survives stream shutdown. Raw WAV stays private;
see [audio measurements](audio.json) and the [guard regression and published CLI check](flush-regression.json).
The earlier control enabled diagnostics; the final run disabled them. These
are recorded as different diagnostic configurations, not a hardware timing
comparison.

## Installed Traffic release

On the same final guest, the unchanged **Traffic 1.5.2 G01 touch** app still
has automatic beep/spoken alerts disabled. Controlled camera/counter inputs
ran through idle, USB, duplicate, BTHF and recovery phases. The original
camera SBN displayed 160 m, but there were **zero new HMI beep requests,
MCU commands or rendered beeps**. The earlier manual request/command is
explicitly excluded by its timestamp. Both feed files were restored and the
original producer resumed. See [release observations](traffic-release.json)
and the [reviewed frame inventory](frames.json).

One earlier diagnostic run refused the producer-state preflight before feed
mutation. Strace on SM descendants can create tracing stops, so the final
feed test used a profile without startup diagnostics. That refused attempt
is not counted as a completed warning test. Neither the Traffic voice test
flag nor the optional raw WAV backend was enabled.

## Scope and reproduction

Only the observed short tuple `03 00 01 02 00` is supported. The 3 kHz,
20 ms, amplitude-4000 waveform and shared virtual output placement are
explicit lab choices. Physical MCU timer units, timbre, gain, speaker routing,
DSP behavior and latency are uncalibrated. Unsupported tuples produce a
diagnostic without sound. This is functional output emulation, not original
MCU execution or a physical amplifier model.

RTC freeze completed generic-kernel s2idle entry/exit with success=1, fail=0
and the same boot ID. Original SafeReboot produced one QMP RESET, a new boot
ID, fresh live Opera/compositor/SM and a running AudioSettings service. This
does not establish i.MX6 deep sleep.

Prepare the opt-in profile described in [DEVICE-LAB](../../../docs/DEVICE-LAB.md#original-beep-service-and-modeled-mcu-output),
then use `native_audio_focus_probe(mode='beep')`. Use `traffic_beep` separately
for the installed app's feed boundary. For short-pulse analysis use:

```sh
python scripts/check-audio-tones.py /private/audio0.wav \
  --window-ms 10 --threshold 1500 --end-frame 5292000 --out /private/first.json
python scripts/check-audio-tones.py /private/audio0.wav \
  --window-ms 10 --threshold 1500 --start-frame 5292000 --out /private/tail.json
```

At 44100 Hz these select two bounded slices of this longer capture. The default
100 ms window dilutes a modeled 20 ms beep. Inspect both channels and correlate
bursts with accepted commands; nonzero PCM alone does not identify a beep.

Validation passed: 25 native Python tests, three tone-analysis tests (including
a short beep over music and a selected frame slice), two cleanup/identity
fixture tests using supplied ARM BusyBox, the 28-tool MCP protocol check,
original BusyBox/Lua syntax, 50 packed artifact identities, 27 firmware hash
gates, and USB skill validation. The [stopped audit](installed-audit.json)
checks twelve paths; eight app files still match the kit exactly and the
inventory matches the previous milestone. Five published frames were reviewed.
Firmware, maps, credentials, coordinates, raw logs, backing disks and audio
captures remain private.
