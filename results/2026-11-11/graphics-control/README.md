# Bounded graphics control, 11 November 2026

The original driver returns probe0 only with explicit synthetic2D identity
`0x320` and partial VG FE2.0 mode. Default controls retain probe-22. Before the
PowerStall event30 fix, VG startup returns-15; the generated runtime command
words and both trace outcomes are retained. No firmware status override is used.

Firmware-free QEMU checks separately prove12 VG cases and12 combined 2D/IPU
cases, including exact pixels from an MMU-fetched BLIT. Five C host suites pass
strict GCC + ASan/UBSan. `default-device-qtest.json` preserves absent GPU
features/completion in the default mode. `provenance.json` binds source inputs;
individual reports bind the QEMU executables, including the earlier failed one.

The two PPMs are generated 2x2 test frames, not original Mazda UI screenshots.
No firmware/module/initramfs binaries or raw serial logs are included.

[Implementation, exact limitations and reproduction](../../../docs/GRAPHICS-CONTROL.md).
