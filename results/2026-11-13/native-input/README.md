# Native VIM Home routing across RTC wake and firmware reboot

MMUI previously read the host `CMU emulator keyboard`, while original VIM
created a separate `Virtual Keyboard`. Winston independently discovered the
VIM device, allowing Enter/Back to reach browser JavaScript. Home needed the
native MMUI reader and missed that device. The opt-in `--lab-vip-keyboard`
profile now discovers exactly one original VIM keyboard and binds MMUI to it.

The supplied firmware libraries, HMI navigation and installed Traffic Alert
program bytes are unchanged. The adapter selects a device; original VIM emits
the input events and the original reader/UI manager processes Home. This is
a generic ARM software-system guest, with the hardware limits below.

| Control / boundary | Observed result |
| --- | --- |
| Earlier device binding | VIP Enter opens the no-phone dialog; VIP Home leaves it open |
| Host keyboard positive control | Host Home reaches original TUI and returns to Home |
| VIM binding | Original TUI reads Home 102 press/release from source 1; dialog closes to Home |
| RTC wake | Real `freeze`/s2idle success 1, fail 0, kernel entry/exit; subsequent VIP Home returns from Applications |
| Back | One VIP Back returns from original Vehicle Status Monitor detail to Applications, retaining selected row |
| Firmware reboot | Original SafeReboot status 100, QMP reset count 1, boot count 2, new kernel boot ID; Enter/Home work again |
| Application retention | Eight selected program/runtime files still match the supplied ZIP; map/version hashes match the preceding stopped audit |
| Reader health | No read/select errors observed in the retained final-run snapshots |

The old-binding control is session `5112653491004704be653a730d1fa0d1`;
the final run is `3a5208a8cd064b94b4a3ee2f61527185`. Their original firmware,
kernel and base-disk identities match. The optional trace evolved during
diagnosis: the control tracked the last reader, while the final build tracks
up to eight fixed navigation readers and records process/source identity.
Absence in that older trace alone is not a claim about every reader. The
matched host/VIP screenshots and selected MMUI arguments establish the routing
control. No host key injection was used for the final run's Home checks.

The initial boot ID is `c68f06d8-c7c6-4c79-852b-2fc93c14f159`; after original
SafeReboot it is `32e32fc4-54a9-40ca-b82c-685bf1d3574b`. Two observation waits
raced the actual reboot and returned an empty error / “Native guest rebooted
during operation”. They are not counted as UI passes. Later fresh status,
the new boot ID, QMP RESET and reviewed frames establish reboot recovery.
The method reply's `reset_verified: false` is retained as originally returned;
that immediate reply did not itself observe the later reset.

The final initramfs has 45 independently checked generated artifact hashes;
the control has 44. [metadata.json](metadata.json) records exact inputs and
packed identities. [observations.json](observations.json) contains selected
original reader events, RTC counters and the reboot reply, without raw logs.
[frames.json](frames.json) identifies the 12 reviewed screenshots.
[installed-audit.json](installed-audit.json) was collected with QEMU stopped
and its state lock held exclusively. No firmware, disk images, private keys,
raw GPS logs or audio capture are published here.

Prepare an existing compatible lab profile with
`--lab-vehicle --lab-vip-keyboard --lab-input-trace`; include `--lab-power`
and its matching PM/RTC kernel/module tree for the suspend control. Both input
options require `--lab-vehicle`; neither changes default profiles. Discovery
fails on missing or ambiguous original VIM devices. Follow the
[device lab](../../../docs/DEVICE-LAB.md) and
[USB test skill](../../../skills/mzd-usb-install-test/SKILL.md) for setup,
private evidence collection and stopped audits.

Validation also passed 22 native Python tests, the MCP protocol-only check
(28 tools), original BusyBox shell syntax checks and the USB skill validator.
Published frame hashes were checked again after copying the reviewed images.

The trace is bounded observation of Enter/Back/Home and reader status. It
does not translate keys, retry failed reads/selects, change callbacks, or
declare UI success. Early instrumentation attempts failed on local-library
symbol lookup and an unavailable old-libc `__fdelt_chk`; the final preload
resolves the already-loaded reader directly and links with `-z defs` against
the supplied libc. These development failures are separate from the measured
final run. The hypothesized interrupted TUI select was not observed there.

Physical Commander wiring, exact debounce/hold timing, physical CAN,
i.MX6 deep sleep, Vivante hardware and precise DSP ducking remain unverified.
The RTC cycle proves generic-kernel s2idle. The audio and illumination results
remain the separately measured [device-lab milestone](../device-lab/).
