# Add-on lab: a USB stick, a GPS and a card that remembers

Runs an unchanged add-on kit on the original firmware of
[GPU-COMPOSITOR.md](GPU-COMPOSITOR.md): install from a stick, restart, drive, show it
over CarPlay, remove. Checked with Traffic Alert 2.2.2. All results are [pc]: not a
car result.

## Run

Build QEMU with patch `0030`. Linux host with `mke2fs`, `mkfs.vfat` and `mcopy`.

```
python3 scripts/run-firmware.py --up FIRMWARE.up --out DIR --prepare-only
python3 scripts/check-traffic-alert.py --qemu QEMU --kernel DIR/firmware/boot/zImage \
    --lab DIR/lab-ID --kit STICK --out NEW_DIR
```

`STICK` is the plain stick folder from `tools/build_kit.py` of `mzd-traffic-alert`, with
no map and no car key. The check makes its own straight road. Pictures and `report.json`
are in `NEW_DIR`. About eight minutes here, two guests at a time.

## What the car sees

| Part | In the lab |
| --- | --- |
| Storage | One SD card: root (read-only, as in the car), `/data_persist`, `/data`. Changes stay over a restart |
| USB stick | FAT32, plugged in while the car runs. The original `usb-storage`, `udevd` and USB manager mount it read-only on `/tmp/mnt/sda1` |
| GPS | A made-up receiver sends one fix a guest second to `ttymxc2`. The original `jciLDS` reads it and answers `GetPosition` |
| Start | The original `stage_wifi` service runs `/jci/scripts/stage_wifi.sh`, where the installer adds its line |
| Another add-on | A small `developer_mode_GuiConfig.js` is there before the install and must be the same after the removal |

## Result, 24 December 2026

| Step | Outcome |
| --- | --- |
| Dry run | says "nothing changed"; both files the same |
| Install with `--yes` | done; line and block added, `/` read-only again |
| Restart | the add-on starts by itself and reads the car's GPS service |
| Camera ahead on a 60 road | camera and distance within 60 m of the made-up place; dial shows 60 |
| 72 km/h | dial turns red |
| No GPS | dial empties |
| Road changes to 50, then CarPlay | dial over the film, bottom right; film 230,048 pixels checked, 0 wrong |
| Removal with `--purge`, restart | both files as before the install, nothing left or running, no dial |

Before the install and after the removal the same place on Home has no dial (controls).

## What `jciLDS` waits for [fw]

Three things kept it from reading, all found in its code:

1. `DO_OTG_PWR` must read back 1 (USB power on). The kernel sets the SION bit on this
   pin and on `DO_HOST1_PWR` only; QEMU always read 0. Patch `0030`.
2. The USB manager must list no DR unit. After its retries it writes `L` to
   `/data_persist/lds_AntennaType.txt` and takes the built-in GPS; the next start is quicker.
3. The service manager must know the `NNG` service. The lab's short list now has it,
   not started, as in a car without a map card.

## Limits

- Not tested: sound of the warnings, the HUD, WiFi, the update over the air, signed
  customer kits, a map card, other firmware versions.
- The receiver is always exact, with nine satellites. The chip's own commands get no answer.
- The guest is slower than the car: no speed or memory result.
- `/data` and `/data_persist` start empty; sizes are the lab's.
