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
    libglib2.0-dev libpixman-1-dev zlib1g-dev e2fsprogs gcc-arm-linux-gnueabi
bash scripts/build-qemu.sh
python3 scripts/run-firmware.py --up FIRMWARE.up --out ~/cmu --window
```

This reads the update, builds a disk image and opens the live screen in a browser
window with buttons, keys and touch. Home takes two to three minutes. Details:
[start from an update file](docs/GPU-COMPOSITOR.md#from-an-update-file).

## What works

| Area | State | More |
| --- | --- | --- |
| Home, menus, Settings | Original compositor, Opera and MMUI on the modelled GPU, no Mesa | [Compositor](docs/GPU-COMPOSITOR.md), [GPU](docs/GPU-3D.md) |
| CarPlay picture | Original receiver, player and H.264 path with a synthetic stream; no phone | [CarPlay player](docs/GPU-COMPOSITOR.md#the-original-carplay-player-23-december-2026) |
| Add-ons | Install from a USB stick, restart, drive with a made-up GPS, remove | [Add-on lab](docs/ADDON-LAB.md) |
| Head-up display | Turns and signs through the original services, drawn by a model | [HUD lab](docs/HUD-LAB.md) |
| Sound, buttons, sleep | Original audio services on a virtual card, encoder, RTC wake | [Device lab](docs/DEVICE-LAB.md) |
| VIP controller | Original M16C firmware linked to the original Linux driver | [MCU](docs/MCU-SYSTEM.md) |
| Automation | 41 MCP tools for the guest | [MCP tools](docs/NATIVE-MCP.md) |
| Fast UI tests | HMI in Chromium with a mock backend, 16 MCP tools | [HMI lab](hmi_lab/README.md) |

**Not emulated:** Bluetooth and calls, a phone session (CarPlay, Android Auto), the
radio tuner, native navigation, camera input, real CAN buses. The guest is much
slower than the car. A pass here is not a car result: test on a car, with a way back.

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
