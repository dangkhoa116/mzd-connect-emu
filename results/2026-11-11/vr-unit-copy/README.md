# Documented VR unit-copy results

[Scope and reproduction](../../../docs/VR-UNIT-COPY.md).

`original-api.json` retains six original-library successes, five unsupported
controls and two CLEAR/BLIT regressions. Each successful unit job commits32
ARGB pixels and matches all128 pixels, including96 guards, before clean exit0.
The source/target offset and ramp/zero/impulse cases are separate runs.

The six PPMs are exact16x8 generated readbacks, not Mazda HMI screenshots.
`unit-qtest.json` contains21 firmware-free checks for pixels, guards, PC,
EVENT/IRQ, fault atomicity, default-off behavior and the draw dependency.
`host-checks.json` covers seven strict C11 ASan/UBSan suites. The separate
regression JSONs retain15 VG/generic,19 combined2D/IPU and9 stopped-filter
checks on the same QEMU binary.

`provenance.json` binds the helper/patch and original vendor manual statement.
Original kernel/driver/library/probe hashes and declared synthetic inputs are
retained per run. UART/ioctl unions, command pages and original binaries are
excluded. General FIR, prefetch/cache/fault ordering, physical GPU behavior,
timing and full native HMI rendering are not validated.
