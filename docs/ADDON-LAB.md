# Add-on lab: a USB stick, a GPS, a card that remembers, sound and the HUD

Runs an unchanged add-on kit on the original firmware of
[GPU-COMPOSITOR.md](GPU-COMPOSITOR.md): install from a stick, restart, drive, hear it,
read the head-up display, show it over CarPlay, remove. Checked with Traffic Alert 2.2.2. All results are [pc]: not a
car result.

## Run

Build QEMU with patches up to `0039`. Linux host with `mke2fs`, `mkfs.vfat` and `mcopy`.

```
python3 scripts/run-firmware.py --up FIRMWARE.up --out DIR --prepare-only
python3 scripts/check-traffic-alert.py --qemu QEMU --kernel DIR/firmware/boot/zImage \
    --lab DIR/lab-ID --kit STICK --out NEW_DIR
```

`STICK` is the plain stick folder from `tools/build_kit.py` of `mzd-traffic-alert`, with
no map and no car key, but with its voice clips. The check makes its own straight road. Pictures and `report.json`
are in `NEW_DIR`. About eight minutes here, three guests at a time.

## What the car sees

| Part | In the lab |
| --- | --- |
| Storage | One SD card: root (read-only, as in the car), `/data_persist`, `/data`. Changes stay over a restart |
| USB stick | FAT32, plugged in while the car runs. The original `usb-storage`, `udevd` and USB manager mount it read-only on `/tmp/mnt/sda1` |
| GPS | A made-up receiver sends one fix a guest second to `ttymxc2`. The original `jciLDS` reads it and answers `GetPosition` |
| Start | The original `stage_wifi` service runs `/jci/scripts/stage_wifi.sh`, where the installer adds its line |
| Sound | The car's audio manager, `asound.conf` and ALSA programs. Card 0 is a loopback in place of the codec: what the car plays is recorded at its other end |
| Head-up display | QEMU's stand-in VIP says that one is fitted and keeps the last 128 frames for it (`cmu.vip-stub` property `hud`, off by default) |
| Network | `Lab.network()`: a USB network card as `wlan0`, address and names from QEMU's own router; none until asked for. `Lab.record()` sends the car's sound out through it |
| Another add-on | A small `developer_mode_GuiConfig.js` is there before the install and must be the same after the removal |

## Result, 24 December 2026

| Step | Outcome |
| --- | --- |
| Dry run | says "nothing changed"; both files the same |
| Install with `--yes` | done; line and block added, `/` read-only again |
| Restart | the add-on starts by itself and reads the car's GPS service |
| Camera ahead on a 60 road | camera and distance within 60 m of the made-up place; dial shows 60 |
| The same camera, HUD | `CAMERA 60 500M` and limit 60, the distance in steps of 50 m, sent by the original navigation and VIM services |
| The same camera, voice over music | the whole clip on the left, no gap; music silent there under it, untouched on the right, back on both sides after it |
| 72 km/h | dial turns red |
| No GPS | dial and HUD empty |
| Road changes to 50, then CarPlay | HUD shows 50; dial over the film, bottom right; film 230,048 pixels checked, 0 wrong |
| A phone's navigation on the same HUD | see [below](#two-senders-on-one-hud) |
| Map update, no network (control) | the add-on's updater says offline (exit 2), nothing asked from the server |
| A newer map with a wrong checksum (control) | refused (exit 1), the old map still drives: limit 60 |
| The same map with the right checksum | downloaded, checked, put in; the same road now says 40; a second check says up to date |
| Removal with `--purge`, restart | both files as before the install, nothing left or running, no dial |

Before the install and after the removal the same place on Home has no dial (controls).
Without the `hud` property the car says that no HUD is fitted. The same clip played past the
audio manager is silent: the manager keeps that input shut until it grants the focus.

## Reading sound and HUD

`Lab.hud()` in `scripts/addon-lab.py` gives what the HUD shows now, `heard(recording, clip)` looks for a
clip in a recording. In the guest, `arecord -D hw:0,1 -f S16_LE -r 48000 -c 2 FILE` records the car's
output. The raw frames, one a line (number, guest ms, bytes):

```json
{"execute": "qom-get", "arguments": {"path": "/machine/soc", "property": "hud-log"}}
```

The loopback card has one stream, like the codec: with its usual eight, the original mixer refused every
second program. The music is a made-up tone that enters where the car's players end, not a real player.

## Two senders on one HUD

`src/lab-hud-guide.c` is a made-up phone navigation. It sends an arrow, a distance and a road name through
the car's own client library, never a speed limit, every 441 ms: the pace a car with Android Auto
reported. `Lab.guide()` runs it and returns every frame the HUD gets.

| Step | What the HUD is told |
| --- | --- |
| Phone alone, the add-on's HUD off (control) | arrow, no limit, three pieces of road name |
| Both | each of the 40 arrows comes again with limit 60, same distance and line number |
| From the phone's frame to that answer | no limit for about 30 ms, at most 45: the phone's three pieces of text go first |
| Phone pauses 2.5 s | after 1.5 s the arrow goes, the limit stays |
| Phone clears its route | the add-on's own sign, limit 60 |

So the limit is off for a moment at every frame of the phone.

**What that does on the CAN bus.** `scripts/check-hud-can.py` plays both senders to the original VIP
controller program in the [MCU model](GPU-MCU.md) and reads its CAN frames. The program does not pass
frames on as they come. Every 400 ticks (about 400 ms) it sends CAN `0x3d1` with the arrow, distance
and limit it holds at that moment.

| Messages | CAN frames without the limit |
| --- | --- |
| Phone, then the add-on's answer 30 ticks later | 3 of 50, each one whole period |
| The limit already in the phone's own arrow (control) | 0 of 50 |

So now and then a sample falls in the 30 ms gap, and the limit is gone for about 400 ms: about 7 in 100
frames expected, one every six seconds on average. That is a possible cause of a
blinking sign, not a proven one: the HUD unit is not modelled, and it was not measured in a car.
A run covers 4.9 s; soon after, the program reads register `0x01df`, which the model refuses.

```sh
python3 scripts/check-hud-can.py --simulator <mcu-sim>/build/sim/m32c/run --image <vip-image>/vip.mot --out runs/hud-can
```

**Pace of the link.** The car's VIM sends a frame only when the VIP controller calls [fw]. The
original controller program, run in the [MCU model](GPU-MCU.md), calls again at once after a frame with
content and every 6 ticks of its clock when idle. A tick is about 1 ms, taken from its timer setting and
an assumed 32 MHz clock. Patch `0035` gives the stand-in VIP this pace. Its earlier 50 ms was made up: it stretched the
30 ms above to 212 ms and let frames queue for up to five seconds. The older
[HUD lab](HUD-LAB.md) has an even slower stand-in: use it for the order of frames, not for times.

## What `jciLDS` waits for [fw]

Three things kept it from reading, all found in its code:

1. `DO_OTG_PWR` must read back 1 (USB power on). The kernel sets the SION bit on this
   pin and on `DO_HOST1_PWR` only; QEMU always read 0. Patch `0030`.
2. The USB manager must list no DR unit. After its retries it writes `L` to
   `/data_persist/lds_AntennaType.txt` and takes the built-in GPS; the next start is quicker.
3. The service manager must know the `NNG` service. The lab's short list now has it,
   not started, as in a car without a map card.

## Limits

- Sound ends at the card: no codec, amplifier, volume knob or loudness. The HUD's own picture is not
  modelled, only what it is told.
- Not tested: sound during a call, voice or a real CarPlay session, the real CarPlay and Android Auto
  HUD libraries in this guest, the car's WiFi chip and screens, an update of the add-on's
  program, HTTPS to its server, signed customer kits, a map card, other firmware versions.
- The receiver is always exact, with nine satellites. The chip's own commands get no answer.
- The guest is slower than the car: no speed or memory result.
- `/data` and `/data_persist` start empty; sizes are the lab's.
