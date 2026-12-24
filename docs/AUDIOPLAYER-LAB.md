# Original D-Bus WAV player on virtual HDA

Prepare `--vehicle-services --lab-vehicle --lab-audio-pcm --lab-audio-mixer
--lab-audio-player` and the native agent options. `--lab-audio-player` starts
the unchanged firmware service after the original audio services, removes its
absent BT dependencies/connections and adds a bounded, observation-only
`snd_pcm_open` trace. It checks hashes of the player, AAL, original ALSA
configurations and selector script. Player/AAL bytes stay unchanged; firmware
files and generated guest images remain private.

`OpenByName` accepts an **ALSA PCM name**. It does not translate AudioManager
stream names. In 74.00.333A, `BTHF`, `BTHFALERT`, `NAVIVR`, `SYSVR` are not PCM
definitions. OpenByName allocates a client successfully; PCM open is deferred
until PlaySync. ALSA then returns `-ENOENT` (`-2`) and the player returns its own
`-4` for a failed audio-device open. Creating aliases for those names would
invent a guest-only behavior and would not validate that command on the car.

The boot adapter already runs `audioconfigupdate.sh`, keeps the entire selected
LHD/RHD config and appends lab overrides. Missing `/data/asound.conf` was not
the cause in the measured guest. Native PCM controls include
`telephonyPromptBt`, `telephonyPrompt`, `vrGeneric`, `informationNavi`, and
`alertGeneric`. Their original software mixer gains can mute successful
playback; always inspect captured PCM as well as the D-Bus result.

Use the native MCP or the interactive driver's fixed operation:

```json
{"op":"audioplayer_probe","device":"telephonyPromptBt","file":"fixture"}
{"op":"audioplayer_probe","device":"BTHFALERT","file":"fixture"}
{"op":"audioplayer_probe","device":"telephonyPromptBt","file":"/jci/bthf/prompts/IncomingCall_englishADR.wav"}
{"op":"audioplayer_probe","device":"telephonyPromptBt","file":"fixture","media":true}
```

The MCP equivalent is `native_audioplayer_probe` with the same arguments.
`fixture` generates a mono 22050 Hz PCM16 660 Hz tone with a silent tail.
Other inputs are limited to bounded original WAVs under the two phone-prompt
directories, with path traversal and shell characters rejected on both sides.
Each request runs OpenByName, PlaySync and Close, returns the raw replies and
parsed results when all three reply, prints the relevant mixer controls, and
measures only the new captured frames. A successful D-Bus result alone is not
an audible pass. Native stderr and failed service replies remain evidence.

`media=true` uses the existing original AudioManager stock USB/Media focus
fixture and `cmu_lab_media` 440 Hz tone. It runs the D-Bus request while Media
plays, reads the original modeled driversideMute endpoint before/after, and
releases the owned session. It does not request focus on the player's behalf.
Inspect the 440 Hz component during the 660 Hz interval, on both channels;
nonzero mixed audio alone does not establish either component or ducking.

`--lab-audio-car-pcm` is an additional opt-in adapter for sharing the hardware
playback leaves with the Media fixture. It requires `--lab-audio-mixer` and
preserves the upper original named PCM graph. See its measured results before
using it; it is separate from the default profile.

Neither a D-Bus call nor an ALSA PCM name establishes AudioManager ownership.
Do not infer call suppression or ducking from these names. Real DSP/Bose,
Bluetooth and calls are outside this virtual-HDA lab.

Results: [2026-11-20](../results/2026-11-20/audioplayer-dbus/).
