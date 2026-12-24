# Original HomeScreen in a full-system software guest

Input firmware: ADR 74.00.333A. QEMU ARM `virt`, Cortex-A15, two CPUs, 1 GiB RAM,
Linux 6.1.176-cmu-soft with 2 GiB userspace, original Winston/NativeGUI/Opera/MMUI
and selected original services. The pinned external CPU output/GPIO/VIP/display
adapters are identified in [home.json](home.json). Reproduction:
[SOFTWARE-SYSTEM.md](../../../docs/SOFTWARE-SYSTEM.md).

![Original HomeScreen](home.png)

The actual composite contains the original five-icon HomeScreen, Communication
selected, and clock 00:00. Original NativeGUI logs `Showing JCI_OPERA_PRIMARY
surface`; no manual alpha/visibility override is used. The system enters
`SYSTEM_NormalState`, the original intro decodes 120 frames, and MMUI/GUI
transition from Disclaimer to HomeScreen at about 48 guest seconds. Fourteen
service entries report STARTED, including VBS and all seven audio startup
services. The permitted-exit intro player completes and stops normally.
Nine GUI/MMUI health responses are observed. Opera remains alive at the final
sample and the guest powers off after its bounded diagnostic.

An independent rerun through the committed preparation/launch/analyzer scripts
verified all eight cached Debian packages again, extracted fresh dependencies
and created a fresh Mesa runtime disk. It reached the same HomeScreen, passed
all nine health responses and produced **identical final PPM pixels**. See
[reproduction.json](reproduction.json). No temporary hand-edited guest script or
preexisting Mesa disk was used for that rerun.

The preceding color-bar check matches **all 384,000 pixels** and receives the
original compositor's Wayland frame callback. Its raw PPM SHA-256 is
`187ad82d76c34f5cd795e2a6c994ceadc2b42cf1381b5c67cf84d20843b5a64f`.

The full guest selects the hash-checked external intro completion correction,
records its original/patched hashes, and supplies software VP8, stateful
GPIO/thermal signals, synthetic VIP/TAU, HDA and ALSA loopbacks. The supplied
ADR Websockets.js is not patched. Stock firmware files on the host and the
SD backing image are preserved; guest writes use snapshots.

Observed guest process samples:

| Process | RSS KiB | Threads | Sampling point |
| --- | ---: | ---: | --- |
| Opera through modern ARM loader | 121160 | 7 | End of 100-second GUI observation |
| Original C MMUI | 26348 | 154 | End of observation |
| Original VBS | 15604 | 54 | End of observation |
| Original Winston | 6272 | 1 | Initial pattern, before GUI startup |

RSS includes shared mappings; do not sum these rows as unique physical memory.
These are short startup samples with **no Traffic Alert workload loaded**, not
a leak soak, a comparison with vehicle RAM, or evidence that the vehicle's
CarPlay/audio reboot issue is resolved. QEMU's audio backend is silent;
physical speaker/microphone behavior and real CarPlay are unvalidated. Time
services are not selected, so the displayed clock remains 00:00.

[failed-cases.json](failed-cases.json) retains four preceding failures: no
Wayland seat, missing audio/VBS dependencies, an intro correction without
Normal state, and a HomeScreen event without a visible primary surface.
The final run adds NativeGUI and ALSA procfs to that last case; the original
NativeGUI log confirms that it displays the primary surface. A HomeScreen
message alone was never counted as a visible pass.

[original-kernel-components.json](original-kernel-components.json) records the
separate original-kernel Vivante crash and component/storage progress. This
working software guest does not complete original `init_cmu`, NAND/FlashFX,
Vivante execution, full MCU firmware, navigation or radio reception. Raw logs,
accounts, generated kernels/modules, firmware and runtime disks stay local.
