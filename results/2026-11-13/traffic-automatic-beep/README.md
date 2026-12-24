# Traffic Alert automatic warning beep

The exact installed **1.5.2 G01 touch** release does not request an automatic
warning beep. Its camera notification still appears. This is a negative
feature result, not an acoustic pass or a conclusion about another kit on a
physical car.

The release leaves `SPEEDMAP_VOICE_UI` unset, defaults to `voice=off`, and
forces saved voice settings back to off. Its counter-triggered beep requires
`voice=beep`. The separate camera SBN omits `beepTiming`; the supplied stock
SbnCtrl defaults that property to null and Common does not add it. The app
code and test flag were unchanged. See [source contract](source-contract.json)
and [exact kit, firmware and packed artifact hashes](metadata.json).

## Native observations

| Controlled condition | After RTC s2idle | After original SafeReboot |
| --- | --- | --- |
| Idle camera warning | 0 beep requests | 0 beep requests |
| USB music and camera warning | 0 | 0 |
| Repeated camera key/counter | 0 | 0 |
| BTHF call and camera warning | 0 | 0 |
| Camera warning after call | 0 | 0 |

Both probes used the unchanged installed HMI and original MMUI/native beep
client. They paused the exact original producer, published two stable camera
feed updates per phase, restored both feed files, and resumed that producer.
This controls the JSON/JSONP boundary; it does not test GPS camera matching or
overspeed detection. Saved Notifications were enabled through the original
Traffic UI, with valid lab GPS, `voice=off` and the optional raw WAV backend
disabled (`SAY=none`). [Sanitized feed observations](feed-observations.json)
show these settings and resumed sequence progress. The duplicate control cannot establish enabled-beep
deduplication while beep is disabled.

The original AudioManager granted USB focus, preempted it for BTHF, restored
USB after the call, and closed both sessions. Finalized private virtual PCM
contains the owned 440/1760 Hz background tones on both channels. This
establishes the background conditions, not beep mixing, ducking or call
suppression. See [phase/callback/lifecycle observations](observations.json)
and [background tone measurements](tone-summary.json).

RTC freeze recorded a successful generic-kernel s2idle entry/exit and restored
the UI on the same boot. It does not establish i.MX6 deep sleep. That session
later hit its 1800-second limit during reboot, so its incomplete reboot is
not counted. A fresh session on the same saved state completed a new original
SafeReboot, one QMP RESET, two boot IDs and fresh live Opera/compositor/SM.
Its reviewed camera SBN appeared above the original phone connection dialog.
The observations retain the transient reboot-control error and a rejected
uppercase button argument; the corrected lowercase input was accepted.

## Separate observer control and remaining gap

In an earlier native UI run, manually tapping the Traffic widget produced
`AUDIOSETTINGS_BLM_BeepPlay_Async`, type 1, original result 0. The observer
binary hash matches the final test. This confirms that the observer can see
an original-client request. Result 0 means queued by the client, not played.
The virtual PCM cursor did not advance after the manual taps. See
[observer control](observer-control.json).

The minimal software-system service subset does **not** run original
`jciaudiosettings`. Its beep service/output path remains an emulator gap.
An enabled automatic-warning release plus a working original beep service
and output route are required before testing actual beep audio, latency,
mixing or call suppression. `/say?test` tests the separate optional WAV
backend and cannot substitute for this route.

## Evidence and checks

All six [published frames](frames.json) were visually reviewed. Native camera
notices, notification settings, the manual touch control, and the after-wake
and after-reboot states are included. Raw logs, firmware, kit contents, maps,
coordinates, credentials, backing disks and WAV files remain private.

The stopped-state [audit](installed-audit.json) checks twelve paths. Eight
installed app files still exactly match the kit; the entire file inventory
matches the prior audio-mixer milestone. No Traffic application code was
changed.

Validation: 24 native Python tests, two cleanup/identity fixture tests using
the supplied ARM BusyBox, the 28-tool MCP protocol check, original BusyBox/Lua
syntax checks, 49 packed artifact identities, 27 original firmware hash gates,
and USB skill validation passed. Cleanup fixture tests establish restoration
on probe failure and rejection of an unrelated producer PID; they are separate
from the native results.

Reproduction guidance is in [DEVICE-LAB](../../../docs/DEVICE-LAB.md#traffics-actual-hmi-beep-route)
and the [USB test skill](../../../skills/mzd-usb-install-test/SKILL.md).
