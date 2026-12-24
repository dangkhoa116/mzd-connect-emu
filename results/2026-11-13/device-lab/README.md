# Device lab: original consumers, PCM and RTC suspend

The native ARM software-system guest uses unchanged supplied firmware and
installed Traffic Alert 1.5.2 program bytes. This is an explicit generic-kernel
lab, not complete physical CMU/Vivante/CAN/Commander emulation.

The final control, session `4798023d82aa4e89a2f55d96b1dfa409`, fixes the
post-resume watcher interruption and verifies six alternating pin/consumer
pairs, including three after RTC wake. See
[resume-control.json](resume-control.json), its exact 43 packed helper hashes,
[final stopped audit](resume-control-audit.json), and
[reviewed restored Home](resume-fixed.png). The first-run failure below is
retained as a separate control.

The first measured run is session `55e6871bd08c45638fa589fcbfed0fb2`, boot
`3cb8d181-e624-402d-9bfa-0bcd9e364461`. Its exact inputs and 43 independently
checked packed helper hashes are in [metadata.json](metadata.json).
The later read-only common-settings/NVRAM library gates are identified there.

| Boundary | Observed result |
| --- | --- |
| Original Auto lighting | GPIO 0/1/0/1 -> original BLM 3/2/3/2, adapter delivered 1/2/3/4 |
| Original VIM Enter / Back | Enter opens original no-phone dialog; Back returns to Home Communication |
| Original VIM Home request | Same no-phone dialog remains; navigation is **not** a pass |
| Kernel suspend | Real RTC-armed `freeze`: success 0 -> 1, fail 0, s2idle entry/exit, same boot ID, fresh live services and reviewed restored Home |
| Deep suspend | Rejected because ARM virt selects `[s2idle]`; no i.MX6 deep-mode claim |
| Original audio policy | Media gained, InfoMix gained, Telephony preempts both, Media regains; three sessions closed |
| Virtual PCM | Measured Media alone, Media+InfoMix, Call alone, then Media recovery |
| Installed app after wake | Real `/say?test` outputs nonzero PCM; GPS sequence advances 115 -> 272 with valid input; reviewed camera warning on Home |
| Installed program bytes | Eight selected app/runtime files match the supplied ZIP; map hash retained |
| Physical CAN | Capture/format decoder fixtures only; no adapter or CMU trace validated |

Lighting initially required two explicit adaptations. The original watcher
uses EPOLLIN on its GPIO value, while modern Linux sysfs signals EPOLLPRI.
The narrowly scoped preload translates and acknowledges that descriptor.
The private build copy of the pinned GPL GPIO module also notifies VIP changes
to the Day_Mode input without requiring an IRQ edge setting absent from the
original watcher. Original pin interpretation, Auto preference read and BLM
settings notifications remain in the supplied firmware. Neither adaptation
writes the consumer global. Four alternating readbacks establish initial
behavior; injector ACKs alone were not counted as a pass.

The first run also exposes a lifecycle failure: after the audio/suspend part,
new pin changes are acknowledged but the original watcher stays at four
notifications and BLM remains Day. This is retained in
[lighting-power.json](lighting-power.json), including the final pin 0 / BLM 2
mismatch. A later control is recorded separately; this first-run failure is
not overwritten. It does not by itself prove that suspend caused the failure.

The final build records `epoll_wait` returning EINTR (errno 4) during the real
suspend cycle. The adapter retries only that original infinite GPIO wait;
other descriptors and finite timeouts are unchanged. Three pre-suspend
readbacks are 0/3, 1/2, 0/3 with no interruptions. After wake, 1/2, 0/3, 1/2
advance delivered count to six while retaining exactly one handled EINTR.
The kernel success counter is one, failures zero and boot ID unchanged.
Original Media/InfoMix/Telephony callbacks and independent tone measurements
also pass on this final build; see [final callbacks](resume-control-audio.json)
and [final tone windows](resume-control-tone-windows.json).


The initial four-second button captures were too early for settled native
transitions. The retained Enter/Back/Home observations use later 12-second
captures and manual frame review. Home still leaves the dialog visible.
The exposed switch groups are original VIM handlers; their attribution to
physical Commander wires and exact hold/debounce timing remains unproved.

The original generic DisplayDayNight_VBS getter returns status 219; its output
value is discarded. Forced Auto/day/night requests are also rejected by the
original incomplete settings backend (observed status 213 in development).
The one-key NVRAM model provides Auto for the tested GPIO path, not a complete
settings/flash implementation.

The PCM fixture supplies owned 440/880/1760 Hz tones through a separate ALSA
dmix name, driven by original AudioManager callbacks. Median amplitudes are
about 5000 for each active tone. One 100 ms window overlaps Media and Call
at a transition. The capture is audio-stream time, not a continuous wall-clock
recording. See [audio.json](audio.json) and
[tone-windows.json](tone-windows.json). This proves virtual mixing and
focus-driven preemption; fractional ducking curves, physical DSP/Bose gain,
hardware timing and speakers are unverified. Traffic Alert's unchanged sound
script does not request AudioManager focus, so automatic app ducking is not
established by these synthetic clients.

[Installed audit](installed-audit.json), [app after resume](app-after-resume.json)
and [reviewed frames](frames.json) contain selected nonsecret evidence. Raw
firmware, kit, audio, coordinates, credentials, backing disks and logs stay
private. Preparation/controls and reproduction are in
[DEVICE-LAB.md](../../../docs/DEVICE-LAB.md).

Validation: 22 native tests, 2 SocketCAN ABI/format fixtures, 1 independent-tone
measurement test, 3 restricted HTTPS fixture tests, MCP stdio with 28 tools,
the labelled lifecycle double, original BusyBox/Lua syntax, LF/BOM checks,
and USB skill validation passed. The HTTPS fixture requires OpenSSL: the
Windows invocation lacked it; rerunning in the configured WSL environment
passed all three tests. A double/decoder test does not validate physical hardware.
