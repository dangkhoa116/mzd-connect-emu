# USB installation in the native guest

The current priority is an application installer using the same USB kit,
original Mazda update service/dialog, original installer scripts and original
Opera/MMUI as the car. A host-side attachment, a mounted filesystem, an update
dialog and a verified installation after reboot are separate milestones.

The [Traffic Alert 1.5.2 validation](../results/2026-11-12/usb-install/)
completed insertion, native install selection, USB removal and an explicit
guest restart with persistent state. Its Applications entry and settings
screen opened in original Opera/MMUI without USB attached. The kit's automatic
board-reset request remains unverified; see the recorded limitations.

The later [lifecycle validation](../results/2026-11-12/usb-lifecycle/)
establishes actual firmware-requested resets, saved-setting persistence,
reinstall and normal removal using the opt-in PID1 adapter. The reusable
[USB install test skill](../skills/mzd-usb-install-test/SKILL.md) includes
the native driver and read-only stopped-disk inventory workflow.

The [rebuilt VIETNAV 0.9.1 CP check](../results/2026-11-13/vietnav-0.9.1-usb/)
records original installer dialogs, selected disk changes, persistence and
firmware reboot/removal checks. It uses a pinned source rebuild, not a verified
original release ZIP. The minimal guest does not run the complete CarPlay
dependency chain, so these checks do not establish a loaded bridge or phone
navigation. The installed state is preserved separately from the removal clone.

## Device and disk support

The software kernel now includes PCI xHCI, USB storage, SCSI disk, FAT32 and
the required NLS tables. `--usb-storage` adds a real QEMU xHCI controller;
`native_usb_insert` attaches an actual USB mass-storage device through QMP.
The input must be an explicit raw regular-file disk image. It is opened as a
read-only backing image; all guest USB writes go to a fresh session-owned
qcow2 overlay. No host USB device is passed through.

`native_usb_remove` waits for the matching DEVICE_DELETED event before removing
the block backend. An unobserved event/timeout retains the pending backend and
overlay for retry. USB writes should finish before unplugging, as on the car.
The tool reports attachment only; inspect `native_usb_status`, logs and actual
screenshots to determine what the guest did.

Build a FAT32 image without running any kit code:

```sh
python3 scripts/prepare-usb-image.py --kit /path/to/traffic-kit.zip \
  --out local/traffic-usb.img
```

This creates an MBR with a 1 MiB-aligned FAT32 partition, so the guest can see
`sda1`. Every copied path and byte is read back and compared with the source
ZIP. TouchTune's special literal `.up` filename is preserved; neither that
filename nor any installer script is evaluated on the host. Existing images,
unsafe archive paths, case-insensitive duplicate names and oversized kits fail.

## Persistent installed state

Reprepare the guest with the updated builder. In its local `guest.json`, set:

```json
{
  "usb_storage": true,
  "state_dir": "/absolute/private/path/cmu-state"
}
```

Keep the other generated profile fields. `persistent_storage_prepared` must
be true. The runner uses an exclusive lock, a base-hash-bound root qcow2 overlay
and a separate persistent filesystem mounted at `/data` and `/data_persist`.
The original root and Mesa base images stay unchanged. With this opt-in,
`native_reset` retains installed root/data changes. Without it, ordinary
disposable snapshot behavior is retained. A prepared control helper supports
a guest sync before stopping; the session report records whether it completed.
Unknown/incomplete state directories or a changed base image are rejected.

`CMU_NATIVE_RUNS` may select a Linux filesystem for session logs/artifacts when
working from a Windows checkout under WSL. The launcher also retries transient
DrvFS ENODATA reads without advancing its log cursor or killing the guest.

## Original USB/update services

`prepare-software-system.py --usb-services` is experimental and requires
`--vehicle-services` and the updated USB/MTD kernel. It selects original
jciUSBMGR, jciUpdateS and jciUpdatea. A driver-ready adapter checks actual
kernel USB/SCSI/FAT support instead of loading incompatible CMU3.0 modules.
It starts the original udev daemon: USBMGR listens to the processed `udev`
netlink group, not just kernel uevents. The original manager performs mounting;
no host-side mount or installer launch substitutes for that notification path.
For interactive guests the original compositor `udev` plugin discovers the
real virtual input devices; `xkb` alone only supplies keyboard mapping. This
also supplies Wayland pointer input to native Cairo dialogs such as jci-dialog.
Add `--agent-control --agent-virtio` when preparing an interactive USB guest.
The dedicated `cmu.agent` virtio serial port keeps framed control replies
separate from boot/service console output; the profile records this transport.
Current interactive profiles use a dedicated compositor pointer. Original
Winston's numbered `input.0`/`.1` entries register keyboard and pointer once;
`ignore-evdev.0`/`.1`/`.2` exclude those device numbers and the MMUI mouse from
udev's later enumeration. A single comma-separated `input` value is treated
as one pathname by this build. Stock xkb/Opera interpret the lab M/N/Enter
shortcuts. Physical MCU Commander delivery is not established. Reprepare
older guests to obtain this input configuration.
The generic guest mounts its data disks before SM; the original Reliance
emmc_mount dependency is therefore replaced by that earlier storage setup.
The original stage_wifi script runs after jciMMUI starts in this service subset,
preserving the installer-owned boot hook across restarts. The original
stage_3/IR dependencies are outside the selected service subset; this ordering
override is recorded in the generated profile.

`--firmware-reboot` enables the original init's PID1 SIGTERM reboot contract
in the generic boot script. Original SafeReboot still saves/stops services
and signals PID1; the adapter syncs and calls Linux reboot. It does not reset
from an installer success string. The control stream reports a new kernel
boot ID, invalidates old frames/service observations and retains the owned
QEMU session. `native_firmware_reboot` requests that original D-Bus method;
`native_reset` remains an explicit host stop/start. A method reply alone does
not verify reset; require QMP RESET, a changed boot ID and fresh UI.

When slow TCG/instrumented MMUI initialization exceeds the selected SM
45-second startup deadline, `--mmui-start-timeout-ms` can explicitly extend
that deadline (45000..180000). It changes no success events or service code;
the actual initialization still has to finish. Record the override and the
observed failed/default and successful service lifecycle separately.

Original jciUpdateS needs an MTD partition named `update` even when the intended
application kit is not a firmware image. The virt adapter uses QEMU's actual
CFI NOR bank1, Linux MTD and named partitions for update state and boot-select.
Bank0 has no backing firmware image so direct `-kernel` boot remains active.
The first 64 MiB is reserved; two 256 KiB sectors provide the update-state area.
The guest-only reflash configuration uses a 512 KiB state area to match QEMU's
256 KiB erase geometry. Source firmware/configuration remain untouched; generated
hashes and this size override are recorded in the profile. This is a generic
CFI storage adapter, not the original NAND/FlashFX/Reliance flash layout.

With `--startup-diagnostics`, the original strace can observe SM/child signal
operations. Private failure logs distinguish a missing flash resource from a
USB discovery or installer problem. These diagnostics do not turn failed
service initialization into success.

## Trigger fidelity

The selected Traffic Alert TouchTune kit reaches its shared install menu through
the original Mazda update handler. In the observed guest, update-archive
validation evaluates the kit's literal special filename in a shell command
and starts the shared launcher before any native INSTALL selection was made.
This is behavior of the supplied kit and original update code; the emulator
does not directly execute the installer on insertion. Stock firmware's `jci-autorun`
debug execution gate is disabled in the inspected original Updatea binary;
an empty `jci-autoupdate` marker alone is not a script runner. A rooted FMOnOff
autorun profile is a different route. Do not run `tweaks.sh`/install-patches.sh
automatically on insertion and call that stock behavior.

Installation is only established after observing the actual dialog, selecting
the kit action through native input, checking installed files/modes and opening
the application after a real guest restart. USB enumeration and the separate
host/protocol/disk tests do not establish that end-to-end result.
