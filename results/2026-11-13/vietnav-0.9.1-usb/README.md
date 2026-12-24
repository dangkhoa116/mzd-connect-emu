# VIETNAV 0.9.1 rebuilt CP installer on the native guest

The **CP-only source rebuild** passes the observed USB installer, selected
persistent-file, installed-version recognition and firmware reboot/removal
checks below. This is not a complete CarPlay navigation or physical-HUD test.

No original 0.9.1 ZIP was found in the searched local kit locations or the
repository's GitHub Releases listing. The tested kit is rebuilt from installer
commit `54d172b9ec0ef6670ce34d289f7800aea0529645` (`VERSION=0.9.1`), using
the tracked `libpatch-blmjcicarplay-splim.so` that this builder selects by
default. Its toolkit commit and exact SHA-256 are pinned in
[identities.json](identities.json). It is a 30,699-byte release library,
not the later 0.9.2 DEBUG library. Installer and launcher scripts remain
byte-identical to that snapshot. AA is not included or tested.

The rebuilt kit has ten files before USB-trigger packaging. Six genuine
TouchTune trigger files from the previously validated Traffic kit are added
explicitly; all ten rebuilt member contents remain unchanged. The FAT32 image
has sixteen files, all read back with exact names/bytes. Its read-only source
hash is unchanged after the COW USB sessions. This does not establish that an
unseen customer/release ZIP has the same payload or behavior.

## Observed checks

| Check | Result |
| --- | --- |
| Actual USB insertion | Original update services launch `VIETNAV HUD 0.9.1`; initial status is not installed |
| CP selection | Original Cairo dialog reports `DA CAI / INSTALLED: CARPLAY` |
| Stopped inventory | CP library matches the tested kit, mode 0644; version hash matches `0.9.1\n`; both preload markers and NaviSupported TRUE are present |
| Persistence | A later boot retains the installation; reinsertion reports `DA CAI CARPLAY / installed 0.9.1` |
| Firmware reboot while installed | Original SafeReboot reply 100, QMP RESET, distinct boot ID, fresh MMUI STARTED and reviewed Home frame |
| Removal on a stopped-state clone | Original confirmation and `DA GO BO / REMOVED: CARPLAY` dialogs |
| Firmware reboot after removal | Original SafeReboot reply 100, QMP RESET, distinct boot ID, fresh MMUI STARTED and reviewed Home frame |
| Shared files | Selected Traffic JS, integration loader and boot hook preserve hashes and modes through install/removal |

The install-menu action and success frame are observed; the intermediate
install-confirmation capture landed between dialogs and is not counted as
visual confirmation evidence. Pointer input still reached the real kit's
confirmation path and the result was checked separately.

![Original 0.9.1 installed-state menu](recognized-installed-0.9.1.png)

There are three sessions. The initial install session observed a firmware
RESET/new boot but stopped before its post-reset GUI finished starting; its
black frame is **not** a successful post-reset UI check. The later installed
session explicitly waits on the new boot and verifies services/frames. Removal
runs on a clone made only after the installed state was stopped and locked.
The installed 0.9.1 state is preserved privately for further work. All three
owned sessions finished and stopped. [Session observations](observations.json)
retain these distinctions and the early transient driver error.

## Removal semantics

After removal, the CP preload markers are absent from both SM configs and the
installed-version/equipment-state records are absent. `sm.conf` and the
equipment XML match baseline byte-for-byte. The only `sm_WCP.conf` difference
is CarPlay `reset_board=yes → no`, as the kit deliberately retains the WCP
setting. The CP library is deliberately retained on disk. Removal disables
preload; it is not a filesystem purge. See [before/after inventories](audits.json).

The Traffic claim is limited to the three checked files and their modes;
it is not a new complete Traffic behavior or memory/audio validation.
[Frame hashes](frames.json) identify the reviewed screenshots.

## How close this is to the car

| Boundary | Current evidence |
| --- | --- |
| HMI, update services and installer | Supplied original ARM Opera/MMUI/JCI binaries and the pinned kit scripts; no Chromium UI recreation |
| USB/storage/reboot | Real QEMU devices and persistent overlays, original firmware request paths, explicit generic-Linux adapters |
| HUD service output | Original VBS/VIM serialization is separately validated in the [native HUD lab](../native-hud/); the receiver/preview is modeled |
| Kernel/GPU/HUD optics | Generic kernel and Mesa software graphics; no proof of original kernel, Vivante silicon, ECU font or projection |
| Installed CP bridge and iPhone route | Not verified: the minimal service subset does not select complete `jciCARPLAY` dependencies |
| Physical CAN/BT, deep sleep and calibrated audio | Not established by these USB checks |

The actual installer log warns that `smctl` cannot restart `jciCARPLAY`.
The running service subset uses its prepared minimal SM configuration, so
installed preload entries in the original SM files do not by themselves prove
the bridge was loaded. No probe was attributed to this installed library and
no synthetic VBS guidance is presented as an iPhone route.

Thus this is useful for native installer compatibility and HUD service tests;
it is not yet a complete reproduction of a stock car or an end-to-end pass
for VIETNAV navigation. The next missing boundary is the actual original
CarPlay service/dependency chain plus app-input/phone guidance.

Firmware, kits, configurations, raw logs, GPS data and backing disks remain
private. The public evidence includes bounded outcomes, hashes, modes, boot
identities and reviewed frames. No emulator source or guest instrumentation
was changed for this version check.
