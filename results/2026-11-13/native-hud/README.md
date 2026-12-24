# Original VBS/VIM HUD output and bounded virtual receiver

The opt-in `--lab-hud` guest runs an explicit synthetic ARM client through the
supplied OEM `libjcidbus` / `libjcivbsnaviclient`, original navigation VBS and
VIM. The VIP peer captures only new checksum-accepted HUD output (`0x145`,
`DE 5E` / `DE 5F`). A bounded host receiver assembles it and produces a separate
720×180 preview. The original OEM binaries are hash-gated and remain private.

This establishes the original serialization path. It does not establish HUD
ECU glyphs, projection, physical CAN, calibrated timing or a phone connection.
The matching/expiry policy and preview geometry are explicitly modeled.
See [setup and tools](../../../docs/HUD-LAB.md).

## Functional validation

The final actual stdio MCP run completed and stopped its owned guest. It
waited for original `jciVBS` and `jciMMUI` STARTED events before probing.

| Case | Observed result |
| --- | --- |
| Equipment present/absent | Synthetic full `0x124` display-control record; original `GetHUDStatus` returns 1 / 0 |
| Right/left | OEM setter callbacks 100; received icon 3 / 2, raw distance 1500 |
| Long name and km | OEM truncation to `Duong Nguyen Van Linh`; raw 15/unit 3 produces 1.5 km under the explicit sender-tenths profile |
| Unicode and escaping | `Đường "A" \ B` survives original UTF-8 → UCS-2 serialization and receiver decoding |
| Roundabout | OEM output icon 40; host preview draws the sender's right-exit sector |
| Mismatched sync | Previous complete maneuver retained; receiver mismatch diagnostic increments |
| Clear | Complete zero-icon pair produces a cleared preview |
| Invalid road sync 8 | Original callback 0, probe/MCP error; previous complete guidance retained |
| Original SafeReboot | Accepted request, one QMP RESET, distinct kernel boot IDs, empty HUD state and cursor reset required |

The distance profile is explicit; OEM forwarding alone does not verify a
physical ECU's scaling. [Observations](observations.json) retain raw wire
fields, callback results and receiver state. [Input identities](identities.json)
pin private runtime hashes and tested working source bytes.

![Unicode preview from original OEM output](hud-unicode.png)

![Roundabout host preview](hud-roundabout.png)

## Thirty-minute bounded-state exercise

The earlier profile completed **1814.9 seconds**, **109 alternating updates**
and **55 status samples** through actual MCP/OEM calls. Final history contains
128 events and reports zero wire gaps / invalid packets. The one mismatch and
one pending-pair expiry include the deliberate mismatch control. The subsequent
original firmware reboot clears state and rejects the previous cursor.

The capture header, receiver, tap and equipment-input source hashes are
identical between this soak and the final profile. The final profile adds
Unicode/roundabout/rejection probes, preserves failed-client diagnostics,
adds the CP audit/resource, and bounds the offline renderer export. It has its
own successful functional/reboot run; the entire final tool surface was not
rerun for another 30 minutes. Both source sets and initrd hashes are retained.

[Soak samples](soak.json) include descriptive guest RSS. A USB-test guest ran
concurrently during part of this interval. There are no matched controls,
independent repeat or MCP-host RSS measurement, so this is **not an Opera RAM
stability result** or a physical timing/performance benchmark.

## USB application lifecycle

The existing **VIETNAV HUD 0.9.2 DEBUG CP** ZIP has no TouchTune trigger. A private
test ZIP preserves all 11 original member contents and adds six genuine trigger
files from the previously validated TouchTune kit. Both ZIP hashes and the FAT
source hash are recorded; this is explicit test packaging, not the unchanged
original ZIP. The FAT image passed exact filename/byte readback and its source
hash remains unchanged after the COW USB runs.

On a stopped clone of the existing Traffic state, actual USB insertion opened
the original Opera installer dialog. Pointer input selected CP and confirmed
installation. After OK/eject, an **explicit original SafeReboot** booted again;
reinsertion recognized `DA CAI CARPLAY`. A second run selected removal and,
after OK/eject and another explicit SafeReboot, returned to the original Home
screen with Traffic visible. These are two sessions, each with two boot IDs
and one QMP RESET, not an assertion that the installer automatically reboots.

Stopped-disk audits confirm the installed CP library matches the kit, preload
markers are present and `NaviSupported` is enabled. After removal, both CP
preload markers are gone; `sm.conf` and the equipment XML match their baseline
hashes. The only `sm_WCP.conf` difference is `reset_board=yes → no`. The tested
rollback deliberately retains that WCP setting and inert CP payload files.
It removes its installed-version/equipment-state files. Selected Traffic JS,
integration loader and boot hook remain byte-identical through both operations.
This is a checked inventory, not a claim that the entire disk was restored.

The final MCP also successfully ran `native_installed_audit(spec="vietnav_cp")`
against the stopped removed state. See [USB provenance/audits](usb.json),
[reviewed frames](frames.json) and the [installed-state menu](usb-recognized-installed.png).

**The minimal guest does not select the complete original CarPlay dependency
chain.** The installer warns it cannot restart `jciCARPLAY`. Installed bytes
and dialogs therefore do not prove a loaded bridge or iPhone navigation.
The same installed guest accepted an explicitly labeled HUD probe separately;
that synthetic probe is not attributed to the installed CP application.

## Checks and remaining work

- 22 HUD tests pass, including the local original-firmware XML contract,
  strict parser/receiver boundaries, bounded renderer and C ASan/UBSan capture.
- 36 Native tests pass, including three mocked HUD lifecycle/opt-in checks.
- Actual stdio advertises 39 Native tools and four resources, including five
  HUD tools and `native://hud`. Protocol checks pass. HMI lab remains unchanged.
- Functional/reboot ARM runs, the 30-minute run and USB install/remove sessions
  all finished and stopped. Raw logs, audio, firmware, kits and disks stay private.

[Tool inventory](mcp-inventory.json) is from actual stdio discovery. This chat
does not directly register those `native_*` tools; the validation launches the
server subprocess. Tool discovery and prepared flags do not establish behavior.

Remaining milestones are the original CarPlay/AA/BLE runtime and phone-input
chain, app-generated guidance after installation, and comparison with real HUD
traces for synchronization, font, scaling, brightness and sleep behavior.
Full CMU boot, original-kernel boot and Vivante hardware emulation are not
established by this software-rendered guest.
