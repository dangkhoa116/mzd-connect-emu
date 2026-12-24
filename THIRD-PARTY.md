# Licences and third-party material

| Part | Licence |
| --- | --- |
| Files without an SPDX line | [MIT](LICENSE) |
| `patches/0001`-`0030` (QEMU 10.0.13) | GPL-2.0-or-later |
| `patches/gdb-13.2-m16c-board-probe.patch`, `src/mcu-probe.c` and GNU-linked MCU tests | GPL-3.0-or-later |
| Files with an SPDX line | that licence |
| `hmi_lab/stock_lab.patch` ([ScorpAL/mzd-emu](https://github.com/ScorpAL/mzd-emu)) | MIT, notice in the file |

Licence texts: [GPL-2.0](LICENSES/GPL-2.0.txt), [GPL-3.0](LICENSES/GPL-3.0.txt).

Fetched by scripts, not included: QEMU, GNU GDB, Debian packages and
[MazdaConnect-QEMU](https://github.com/PatrikTheDev/MazdaConnect-QEMU) (GPL-2.0-only).
GPU registers and chip tables come from the public
[etnaviv](https://github.com/etnaviv/etna_viv) documentation.

`src/legacy-protocol.*` lists the names and signatures of the firmware's Wayland
interfaces, needed to talk to it. It has no firmware code. The videos in
`tests/fixtures/h264` are synthetic.

Screenshots in `results/` show the Mazda Connect interface, whose design belongs to
its owners. They are here only as test evidence.
