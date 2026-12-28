# mzd-connect-emu

Runs the **original Mazda Connect (CMU150) software** on a PC: the firmware's own
kernel, GPU driver, compositor, Opera 12, MMUI and services, in a QEMU ARM guest
with models of the i.MX6 GPU, display and video decoder. Made for testing add-ons
without a car.

You supply the firmware. **No Mazda firmware, fonts, maps or keys are included.**

![Original Home screen in the emulator](results/2026-10-21/mcu-can-startup/home-can.png)

## Quick start

Linux or WSL, about 1.3 GB on a Linux file system, and your own `.up` update file
(only 74.00.333A was tried):

```sh
sudo apt-get install build-essential git python3-venv ninja-build pkg-config \
    libglib2.0-dev libpixman-1-dev libslirp-dev zlib1g-dev e2fsprogs gcc-arm-linux-gnueabi
bash scripts/build-qemu.sh
python3 scripts/run-firmware.py --up FIRMWARE.up --out ~/cmu --window
```

This reads the update, builds a disk image and opens the live screen in a browser
window with buttons, keys and touch. Home takes two to three minutes. Details:
[start from an update file](docs/GPU-COMPOSITOR.md#from-an-update-file).

To drive, plug in a USB stick, install an add-on and read the head-up display from one page, use the
[control desk](docs/DESK.md): `python3 scripts/desk.py --out ~/cmu`, or `desk.cmd` on Windows.
For the optional [ARM translation optimizations](docs/GPU-3D.md#speed), use
`desk-fast.cmd` on Windows or set `CMU_TCG_LAZY=1 CMU_TCG_IO=1 CMU_TCG_LOOKUP=1` on Linux or WSL.
The fast launcher also enables `CMU_FAST_DISK=1`. For repeatable FM tests,
[`desk-home.cmd`](docs/DESK.md#repeatable-fm-tests) starts from a separate Home
checkpoint and **discards session changes at the next start**.

## What works

| Area | State | More |
| --- | --- | --- |
| Home, menus, Settings | Original compositor, Opera and MMUI on the modelled GPU, no Mesa | [Compositor](docs/GPU-COMPOSITOR.md), [GPU](docs/GPU-3D.md) |
| CarPlay and Android Auto picture | Original players and H.264 path with a synthetic stream; no phone | [Players](docs/GPU-COMPOSITOR.md#the-original-carplay-player-23-december-2026) |
| Add-ons | Install from a USB stick, restart, drive with a made-up GPS or along a route file, update a map over WiFi, hear the voice over music, read the head-up display, also while a phone's navigation uses it, remove | [Add-on lab](docs/ADDON-LAB.md) |
| Radio | Original FM and AM screens with a stand-in tuner: seek, scan, station list, AF, TA; no sound | [Radio](docs/RADIO.md) |
| Bluetooth phone | Original pairing, call, contacts, music and message screens with a made-up phone; its music is heard, calls have no sound | [Phone](docs/PHONE.md) |
| Navigation | Original service and NNG program start and judge the card; no maps, so no routes | [Navigation](docs/NAVIGATION.md) |
| Reverse camera | Original driver, video controller and reverse view with a made-up camera | [Camera](docs/CAMERA.md) |
| Head-up display | Turns and signs through the original services, drawn by a model | [HUD lab](docs/HUD-LAB.md) |
| Network | A USB network card as `wlan0` with the PC's Internet, on request; the WiFi chip and its screens are not emulated | [Control desk](docs/DESK.md#network-and-sound) |
| Sound, buttons, sleep | Original audio services on a virtual card, encoder, RTC wake | [Device lab](docs/DEVICE-LAB.md) |
| VIP controller | Original M16C firmware linked to the original Linux driver | [MCU](docs/MCU-SYSTEM.md) |
| CAN buses | Frames on a virtual bus go through the original VIP firmware to the original Linux services; receive-only by default; made-up data, no adapter or car yet | [CAN](docs/MCU-CAN.md) |
| Automation | 41 MCP tools for the guest | [MCP tools](docs/NATIVE-MCP.md) |
| Control desk | One page for a person, 21 MCP tools for an agent, the same car | [Control desk](docs/DESK.md) |
| Fast UI tests | HMI in Chromium with a mock backend, 16 MCP tools | [HMI lab](hmi_lab/README.md) |

**Not emulated:** a phone session (CarPlay needs Apple's authentication chip, Android Auto needs
Google's certificates), maps and routes, the WiFi chip, sound of the radio and of calls. The guest is much slower
than the car. A pass here is not a car result: test on a car, with a way back.

All documents: [docs/](docs/README.md). Recorded evidence: [results/](results/README.md).

## Test

```sh
pip install -r requirements.txt
bash scripts/run-tests.sh
```

Needs no firmware. The `scripts/check-*.py` checks run the guest and need yours.

## Contributing and licence

See [CONTRIBUTING.md](CONTRIBUTING.md). Original sources are under the
[MIT licence](LICENSE), except files with their own SPDX line; QEMU and GNU
simulator parts are GPL. Details: [THIRD-PARTY.md](THIRD-PARTY.md).

Not affiliated with or endorsed by Mazda, Johnson Controls, Visteon, Apple or
Google. Names and screenshots only identify the software being tested.
