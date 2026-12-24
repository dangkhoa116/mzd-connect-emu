# Adapted original-kernel boot results

`summary.json` contains sanitized bounded-run metadata; `device-model-check.json` records firmware-free QEMU MMIO/SPI checks. Local serial logs, firmware, disk images and generated binaries are excluded.

- The original, unadapted init reaches FlashFX and stops because the NAND device is unavailable.
- SD/ext2 adaptation mounts the supplied root filesystem and executes shell commands, including reading `/proc/meminfo`.
- Original init starts VIM. The corrected optional protocol peer receives configuration requests and native heartbeat responses.
- Without GPU scaffolding, a worker repeatedly waits in `gckOS_Delay`.
- Inert, independent GPU reset banks pass 3D/2D reset polling. The original driver emits an initial WAIT/LINK loop. GPU device probe still fails with -22; graphics commands are not executed.

- A subsequent original-init worker spins in startup-notification `recvmsg`, repeatedly receiving `EAGAIN`. Original `wayland-viv-compositor` execution is attempted, but no running compositor appears in subsequent snapshots. The exact child exit cause is still under investigation.

A kernel banner, module version, module `Live` state, VIM heartbeat or a timeout without panic is not evidence of a completed native GUI boot. No CMU performance measurement or reproduction of the vehicle reboot is claimed here.
