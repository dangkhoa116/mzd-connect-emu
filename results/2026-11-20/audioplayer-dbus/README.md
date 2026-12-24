# D-Bus AudioPlayer: native 74.00.333A, virtual HDA

**The original player does produce captured sound. Use the ALSA PCM
`telephonyPromptBt`. `BTHF`, `BTHFALERT`, `NAVIVR`, `SYSVR` are AudioManager
stream names, not PCM names accepted by this API. The bare three-call player
sequence did not duck Media in this lab.**

Reference branch `lab-audio-player`, starting HEAD
`f1a1692910cd87fa3e10ddbf46d59b850626173c` (implementation parent `566d548`).
No player/AAL binary or Traffic Alert code was changed. The existing
`--intro-race-fix` graphics adaptation is retained from the reference profile.
All guest states are
fresh, isolated from `~/ta180-voice/state`. QEMU has been stopped.

## Why PlaySync returned -4

Both static ARM disassembly with `arm-linux-gnueabi-objdump` and the opt-in
runtime ALSA trace agree:

1. `AUDIOPLAYER_OpenByName_svc` (`0x47d8`, string copy at `0x495c..0x4a04`)
   stores the supplied string in its client structure; it allocates the client
   before attempting to open audio.
2. `AP_PlayAudioFile` loads that string from client offset `+32` at `0x77b8` and
   calls `AC_Audio_Open` (`0x77c8`). The latter passes the name as argument r2
   to `AAL_OpenAudioByName` (`0x8f60..0x8f68`).
3. `AAL_OpenAudioByName` (`0x3420`) duplicates the supplied name at `0x3474..0x347c`
   and passes it directly to `snd_pcm_open` at `0x34f8..0x34fc`. There is no
   stream-to-PCM mapping in this path.
4. Trace: `name=BTHFALERT stream=0 mode=0 result=-2 error=No such file or directory`.
   ALSA also logs `Unknown PCM BTHFALERT`. The other three names give the same
   failure. This is ALSA `-ENOENT`, **not ALSA error -4**.
5. The player sees a null audio handle and returns its own `-4` at `0x787c`
   (`mvn r3,#3`). `OpenByName=0` only established client allocation.

REA identified the original ARM ELF and its hash, but its Windows native
decompiler providers were unavailable. The address-level observations above
come from ordinary WSL binutils, not REA pseudocode.

Missing `/data/asound.conf` was ruled out. The guest already runs the original
selector, reads the complete original config and appends its HDA overrides.
Readback: `/etc/asound.conf -> /data/asound.conf -> /tmp/mazda-asound.conf`.
The saved stock config MD5 is `f01f045afb98c0df3fead401635bad4e`, exactly the
supplied RHD file; SHA-256 is retained in the manifest. No aliases were invented
for the four AudioManager names, because that would not validate stock behavior.

## Captured results

All rows below use the final shared-HDA guest. OpenByName returned client 0,
result 0, and Close returned 0 in every row. The fixture is mono 22050 Hz
PCM16, 1 second of a 660 Hz tone followed by 0.25 seconds of silence.
`nonzero_samples` counts individual samples across both captured channels.

| PCM / input | PlaySync | Nonzero samples | Peak PCM16 |
| --- | ---: | ---: | ---: |
| BTHFALERT | -4 | 0 | 0 |
| BTHF | -4 | 0 | 0 |
| NAVIVR | -4 | 0 | 0 |
| SYSVR | -4 | 0 | 0 |
| telephonyPromptBt / fixture | 0 | 88,396 | 12,001 |
| telephonyPrompt / fixture | 0 | 0 | 0 |
| vrGeneric / fixture | 0 | 0 | 0 |
| informationNavi / fixture | 0 | 0 | 0 |
| alertGeneric / fixture | 0 | 0 | 0 |
| telephonyPromptBt / IncomingCall_englishADR.wav | 0 | 242,076 | 22,036 |
| telephonyPromptBt / fixture with USB Media | 0 | 393,174 | 16,531 |

The silent successful rows have their corresponding original mux controls at
`0,0`. `telephonyMuxPromptBtIn` is `99,99`. No gain was forced by this probe.
This distinguishes an opened PCM from audible output.

The baseline guest **without** `--lab-audio-car-pcm` also plays the fixture
through `telephonyPromptBt`: result 0, 88,350 nonzero samples, peak 12,001.
Thus the new shared adapter is needed for the concurrent Media comparison,
not to make that original PCM exist.

## Media comparison

The existing stock focus fixture opens/registers a real original AudioManager
USB/Media session and plays its owned 440 Hz tone via `cmu_lab_media`. While
that session is active, the probe calls the original WAV player with
`telephonyPromptBt`. It creates no extra focus session for that player.

Both captured channels contain both tones. Goertzel measurements over 100 ms
windows give:

| Component | Before player, median | During player, median |
| --- | ---: | ---: |
| Media, 440 Hz | 4,987.11 | 4,987.45 |
| Player, 660 Hz | below threshold | 11,928.44 |

There are 21 Media-only windows before the tone and 10 full simultaneous
windows. `driversideMute` remains `99,99` before and after the D-Bus request.
**No duck was measured for this bare player call.**

A subsequent `audio_focus_probe(mode="stock")` in the same boot is a positive
policy control: original Navi focus changes `driversideMute` from `99,99` to
`0,99`, abandon restores `99,99`, and requesting Navi again repeats it. The
Telephony focus phase is retained as a control transcript; player behavior
during a call was not tested.

This does not support choosing bare D-Bus playback on the assumption that it
automatically requests focus or suppresses itself during calls. A caller-owned
AudioManager session is a separate integration to investigate. `aplay` versus
this player remains a product choice after that policy work; neither bare
playback command establishes the intended priority behavior.

## Implementation and reproduction

See [AudioPlayer lab](../../../docs/AUDIOPLAYER-LAB.md) for the fixed MCP and
interactive-driver operations. Added:

- `audioplayer_probe(device, file="fixture", media=false)` in NativeSession,
  the driver, and native MCP (40 tools). It returns D-Bus replies, parsed
  results, original mixer readback and the newly captured PCM interval.
- An opt-in bounded read-only ALSA open trace under `--lab-audio-player`.
- `--lab-audio-car-pcm`, preserving the complete selected original graph and
  adapting playback leaves to one shared 48 kHz stereo HDA dmix. The modeled
  stereo driversideMute scale stays consistent with the existing mixer lab.
- Hash checks for the player, AAL, LHD/RHD configs and original selector.

The first shared adapter used nested plug/rate converters and exposed a legacy
ALSA assertion (`pcm_params.c:170`, `!snd_interval_empty(i)`); the service exited
without a PlaySync reply. That failed run is recorded separately. The final
adapter preserves a real 48 kHz dmix hardware leaf and passed the full sequence.

The exact build command is in [build-command.txt](build-command.txt). Host
profiles enable audio capture, select the pinned QEMU binary, and use separate
fresh state directories. The prepared network flag requires a guest NIC; the
measurement harness supplied an owned loopback TCP listener solely to create
that NIC, with no external network traffic or map payload.

```json
{"op":"audioplayer_probe","device":"telephonyPromptBt","file":"fixture"}
{"op":"audioplayer_probe","device":"telephonyPromptBt","file":"/jci/bthf/prompts/IncomingCall_englishADR.wav"}
{"op":"audioplayer_probe","device":"telephonyPromptBt","file":"fixture","media":true}
```

## Evidence and limits

- [measurements.json](measurements.json): baseline/final session and boot IDs,
  exact per-call results/PCM intervals, mixer values, trace observations, full
  kernel/initrd/root/runtime/QEMU/firmware/generated-input SHA-256 identities,
  capture hashes, and the stock focus control.
- [media-windows.json](media-windows.json): per-channel 440/660 Hz measurements.
- Private final guest: `~/audioplayer-20261120/final-guest/guest.json`.
  Private run: `~/audioplayer-20261120/runs/8a8378a7ddea4479b68f588a8b2a3ef3/`.
  Captured `guest/audio0.wav` is finalized; `audio1.wav` has no opened stream.
- Verification: 38 native unit tests, MCP protocol/schema check, labelled MCP
  lifecycle fixture, original BusyBox 1.19.2 ash syntax/LF check, and the actual
  native baseline/final runs. The labelled fixture is not firmware evidence.

This is original firmware user space on a **generic kernel and virtual HDA**,
with a modeled AudioControl endpoint. It is not real i.MX DSP/Bose, Bluetooth,
CarPlay, a call, or physical speaker verification. No full Home/UI claim is made.
Raw firmware, disk images, service logs and WAV recordings remain private.
