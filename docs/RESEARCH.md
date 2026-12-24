# Related projects and feasibility

| Source | What it provides | Why it does not complete CMU emulation |
| --- | --- | --- |
| [PatrikTheDev/MazdaConnect-QEMU](https://github.com/PatrikTheDev/MazdaConnect-QEMU/tree/a7e5a7f3994ccd68bf75bde4d482b1785fec4148) | Working original Winston CPU output, software video, GPIO/VIP and native-service integration | Generic Linux/software peripherals; no complete Vivante or vehicle model. Its pinned source supports the new [software-system path](SOFTWARE-SYSTEM.md) |
| [prothesman/VivanteGPU](https://github.com/prothesman/VivanteGPU) | Driver/reverse-engineering material and hardware information tools | Requires a real galcore device; no complete GPU emulator |
| [nxp-auto-linux/galcore](https://github.com/nxp-auto-linux/galcore) | Vivante kernel driver source | Reviewed 6.4.0/S32V2xx tree differs from CMU 4.6.9:9754/i.MX6; no included complete GPU model |
| [NXP Vivante profiling discussion](https://community.nxp.com/t5/i-MX-Processors/How-to-use-Vivante-GPU-tool-on-iMX6-platform/td-p/841278) | Profiling tools for real i.MX6 hardware | Hardware profiling rather than emulation |
| [NXP graphics guide, vEmulator section](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/imx-processors/107904/1/i%20MX_6_Graphics_Users_Guide.pdf) | Desktop GLES/OpenCL API translation libraries for Windows | Does not document an ARM galcore/MMIO device model; see [new FE/MCU experiments](GPU-MCU.md) |
| [GNU GDB 13.2 simulator](https://ftp.gnu.org/gnu/gdb/gdb-13.2.tar.xz) | M16C instruction execution through `sim/m32c`, selecting `-m m16c` | With local CPU/board corrections, original VIP runs its RTOS and SPI/DMA with original VIM; full clocks, reset, buses and peripherals remain incomplete |
| [ScorpAL/mzd-emu](https://github.com/ScorpAL/mzd-emu) | UI/framework simulation around Mazda resources | Modern browser/mocked framework, not original ARM Opera or full CMU |
| [etnaviv](https://github.com/etnaviv) | Open driver/reverse engineering ecosystem | Targets actual Vivante hardware; tracing hooks still need a GPU |
| [gl4es](https://github.com/ptitSeb/gl4es) | Desktop OpenGL calls translated to GLES | Translation direction does not directly replace this firmware's EGL/GLES Wayland stack |
| [ANGLE](https://github.com/google/angle), [SwiftShader](https://github.com/google/swiftshader) | Possible alternative graphics translation/software rendering | ARMv7, old ABI and firmware Wayland integration were not established in these experiments |

Reviewed commits: VivanteGPU `c9b3e67107514c4c44eefd608cde879feae6c68f`; nxp-auto-linux/galcore `9f423e2942f5093ff51ef4a78f99dd92a915c595`.

Further references checked on 2026-10-21:

- [NXP's 2025 Sabrelite/QEMU display discussion](https://community.nxp.com/t5/i-MX-Processors/QEMU-emulation-of-display-for-Sabrelite/m-p/2046493)
  does not supply a supported complete GPU model.
- [Graphics User's Guide, January 2015, section 6.4.2](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/imx-processors/60794/1/i.MX_6_Graphics_Users_Guide.pdf)
  includes a GC2000/revision 0x5108 vCompiler configuration example. These are
  reference compiler inputs, not measured CMU identity registers. Using them
  alone would not implement MMU, command side effects, shaders or completion.
- [The 4.6.9.9754 reset/probe thread](https://community.nxp.com/t5/i-MX-Processors/Vivante-GPU-driver-can-t-load-into-kernel/m-p/290726)
  describes zero idle/control reads and kernel/driver/power setup on real i.MX6.
  It supports checking the matched driver and register path; it does not
  establish the cause of this emulator's later probe -22.
- [CMU hardware](https://silverchris.github.io/mazda-cmu-documentation/hardware.html)
  and [VIP reverse engineering](https://silverchris.github.io/mazda-cmu-documentation/vip.html)
  distinguish i.MX6 Dual, the separate Renesas controller, public/private CAN
  and 20-byte mode-3 SPI. CAN IDs from that research are starting points,
  not proof of a particular TAU payload for the supplied firmware.

CMU firmware contains an ARMv7 galcore module for kernel 3.0.35 and vendor version `$VERSION$4.6.9:9754$`. An ARM kernel module cannot be loaded into an x86_64 host kernel, and QEMU user-mode does not run a guest kernel. NULL_DRIVER paths can skip commands; EMULATOR/CModel hooks do not supply a complete model by themselves. The practical working software path is API replacement with Mesa, with the fidelity limits documented here.
