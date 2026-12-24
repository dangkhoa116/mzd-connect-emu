# Galcore error provenance, original-kernel diagnostic

The [baseline trace](baseline.json) observes identity zero on both ARM-side GPU
cores. Both hardware constructors and InitializeHardware return 0. The separate
2D core reports type 1, failing GALDEVICE's requirement for type 2. The device
constructor returns -1; the original platform probe returns -22. The module
loader still returns 0.

The [explicit synthetic-2D trace](synthetic-2d.json) changes only core 2D's model
register to 0x320. Its type becomes 2 and passes the check. Original VG hardware
and interrupt construction succeed, but RestartCommand's support field is zero
and it returns -13. The trace captures propagation through command-info,
VGCOMMAND, VGKERNEL and GALDEVICE to the same final -22. No successful probe,
driver status, GPU command completion or interrupt is fabricated.

Machine-readable [baseline analysis](baseline-analysis.json) and
[synthetic analysis](synthetic-2d-analysis.json) distinguish completed
instrumentation from failed device initialization. [Repeats](repeats.json) retain
repeated observations of each mode, including the final generic-preparer input;
kernel/driver/QEMU/input hashes are included. The final traces also bind the
complete embedded driver bytes to the profiled external ELF hash. [Prepared input](prepared.json)
preserved all 55 original CPIO entries. [Fingerprint rejection](fingerprint-rejection.json)
is an intentional failed trace with zero events, not a successful GPU result.

The [default qtest](qtest-default.json) and [synthetic qtest](qtest-synthetic.json)
pass sensor/CAAM/VIP/reset and per-core read-only identity checks. Identity has
no revision/features, and unsupported commands produce no completion IRQ.

Scope: original ADR 74.00.333A kernel and galcore 4.6.9.9754, minimal diagnostic
initramfs, legacy board-ID shim, patched QEMU 10.0.13, one CPU, icount shift 3.
The 0x320 input is synthetic and is not a physical CMU identity claim. There is
no SD/NAND, full native-init/GUI, Vivante rendering or physical timing validation.
Raw serial logs and all firmware bytes remain private under local paths.

See [reproduction and next work](../../../docs/GALCORE-TRACE.md).
