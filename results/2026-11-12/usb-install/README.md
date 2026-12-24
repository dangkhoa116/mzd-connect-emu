# Traffic Alert installed through the original USB flow

The unchanged Traffic Alert 1.5.2 G01 TouchTune kit was installed in the native
ADR 74.00.333A software-system guest. The original USB manager mounted the
emulated stick, the original update handler launched the kit's shared dialog,
and native pointer input selected the install actions. No host call directly
ran the installer. After USB removal and a stop/start of the same persistent
guest disks, the app appeared in Applications and its settings opened with
native Commander input.

| Step | Actual framebuffer evidence |
| --- | --- |
| USB insertion opens the supplied shared launcher | [USB launcher](usb-launcher.png) |
| Selecting install opens the Traffic Alert installer | [App installer menu](traffic-install-menu.png) |
| App remains installed after restart without USB | [Applications list](applications-after-restart.png) |
| Commander opens the installed app | [Traffic Alert settings](traffic-settings-after-restart.png) |

![Traffic Alert settings after restart without USB](traffic-settings-after-restart.png)

The original installer's process text reported “Installed 1.5.2. Remove the USB.
Restarting...”. Its SafeReboot sequence blanked the display and saved services;
automatic board/MCU reset was **not** established. The restart above was an
explicit guest stop/start, with an acknowledged guest sync before each stop.
The black post-install frame is not presented as a visible success dialog.

[Sanitized validation](validation.json) binds the kit, USB image, kernel,
initramfs and QEMU hashes. Four selected installed payloads match the supplied
kit byte for byte, retain mode 0755, and the shared boot script remains 0755
with one app hook. The developer-mode loader has one marked app block. After
restart, the real boot script, Lua daemon and loopback settings service were
observed running. The USB input image remained unchanged; guest writes used
an owned overlay, and backend removal followed the matching DEVICE_DELETED
event. Raw process/service logs and firmware remain private.
The retained explicit mount snapshot comes from the earlier USB enumeration
control identified in validation.json; a fresh mount snapshot was not retained
in the final install session.

This uses generic ARM Linux, Mesa/software rendering, synthetic VIP, generic
xHCI and CFI NOR, the declared 512 KiB update-state geometry, selected original
services and the intro-race/TAU-timeout adapters. It is not a full hardware CMU
boot. The selected stage_wifi dependency is jciMMUI instead of the unmodeled
stage_3/IR chain. The supplied root staging tree's original archive ownership
was not independently restored for this run. GPS fixes, live traffic, WiFi/OTA
and physical vehicle behavior were not tested.

The separate checks passed: 16 native Python tests, real MCP stdio schemas
for 15 tools, the explicitly labelled lifecycle fixture, and an actual QMP
empty-ARM smoke test. Only the original-firmware run and inspected images
above establish this installation result. Native input acknowledgements alone
do not establish UI changes; captures were allowed to settle between actions.

See [USB setup and scope](../../../docs/USB-INSTALL.md) for reproduction.
Build the updated kernel, prepare with `--vehicle-services --intro-race-fix
--agent-control --agent-virtio --usb-services --tau-timeout-ms 10000`, and use a
fresh FAT32 kit image plus an opt-in `state_dir`. Keep proprietary images and
installed disks outside Git. This run used no preinstalled `/emu/traffic` tree.
