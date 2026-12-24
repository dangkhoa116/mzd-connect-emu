# Original FilterBlitEx cropped unit-copy

Three original-API cropped copies pass on the updated QEMU: ramp, zero and
impulse. Each writes12 ARGB pixels, matches all128 raw target pixels including
116 untouched guards, completes the original driver wait and exits0 after
cleanup. The three PPM files are exact16×8 generated test readbacks, not HMI
screenshots. No original firmware binary or raw ioctl/command-page dump is
included.

The API receives source`[2,1,10,5)`, full destination`[3,2,11,6)` and relative
destination subrect`[1,1,7,3)`. A stopped default-off capture confirms the
original emitter retains the source bbox, uses factor`10000`, emits origin
`38000,28000` and target window`[4,3,10,5)`. The sampled source window is
`[3,2,9,4)`. All17 K1 phases are exact center deltas. Native API evidence is
horizontal; vertical crop execution is covered separately by synthetic qtest.

| File | Evidence |
| --- | --- |
| `original-api.json` |3 crop passes,4 unsupported controls,4 passing regressions; hashes, request attribution and complete raw readback pixels |
| `crop-captures.json` | Stopped K1/default-off and K9 geometry, coefficient tables and initialized512-byte source/target backing hashes |
| `host-checks.json` |7 strict C11 ASan/UBSan suites; literal cropped pixels, edge containment and transactional late faults |
| `unit-qtest.json` |32 QEMU cases, including both crop axes, live DRAW-state preservation, EVENT/GIC, default-off and atomic rejects |
| `vg-regression.json` |15 VG/generic control-flow and MMU cases |
| `ipu-regression.json` |19 combined2D/MMU/IPU/block-walker cases |
| `filter-default-regression.json` |9 unchanged default filter-stop cases |
| `provenance.json` | Source/QEMU hashes, original-producer instruction locations and limits |

The four native controls are cropped K1 with the option off, cropped K9 with
it on, scaled K1 with it on and the original Get2DEngine scaled K9 warm-up.
All stop as unsupported with zero copied pixels. Identity, different-origin
unit copy, CLEAR and BLIT regressions pass on the same binary and prepared
initrd. The previous six identity/offset pattern runs remain preserved in
[vr-unit-copy](../vr-unit-copy/).

This models documented logical unit copy under explicit synthetic chip/VG
controls, with unchanged original kernel, galcore, libGAL and dependency
closure. It does not validate physical GPU filtering, prefetch/cache/fault
order, timing or full startup through the vendor GPU stack. Full source bbox
pinning/count limits and conservative bounding-span overlap rejection remain
in force. General FIR/scaling, arbitrary fractions, one-pixel dimensions and
virtual pixel buffers remain unsupported.

See [implementation and reproduction](../../../docs/VR-UNIT-COPY.md).
