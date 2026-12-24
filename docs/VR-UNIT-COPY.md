# Documented VR unit-copy subset

An explicit opt-in now lets unchanged original libGAL complete a narrow
FilterBlit operation: linear ARGB copy at 1:1 scale with an all-phase center-delta
kernel. Original-API jobs now also support a relative destination subrect:
three new crop jobs each commit 12 pixels, independently match all 128 ARGB
pixels including 116 untouched guards, complete the original driver wait and
exit 0 after cleanup. Ramp, zero and impulse inputs all pass. The preceding
six identity/different-origin jobs each copied 32 pixels with 96 guards;
both geometries also pass again on the cropped-copy build.

[Crop reports and exact generated readbacks](../results/2026-11-11/vr-unit-crop/),
[initial full-window reports](../results/2026-11-11/vr-unit-copy/).
This is a documented logical-copy model, not physical-GPU validation. General
filtered scaling and the wrapper's64x16→128x32 warm-up remain unsupported.

## Why this subset is justified

The [original GC320 TRM](https://web.archive.org/web/20121030091115id_/http://www.vivantecorp.com:80/Vivante_GC320_Technical_Reference_Manual_V1.0_A.pdf),
Rev1.0 §2.6 page11, describes unit-factor FilterBlit as a BitBlit copy.
The original library's K1 identity stream independently supplies unit factor,
half-pixel origin and17 identical kernels with only center16384. Therefore
phase selection or tap reversal cannot change these coefficients; channel
values multiply by exactly1 without fractional rounding or saturation.

The model requires all153 coefficients to have that exact pattern. Unit scale
alone does not admit K9 or arbitrary custom filters. Other observed tables
remain useful [coefficient evidence](FILTER-KERNELS.md), not executable FIR.

Supported state is deliberately bounded:

- PE10 linear A8R8G8B8, matching source/target formats, ordinary copy ROP and
  disabled blending, rotation, transparency, color multiply, dither and YUV.
- Horizontal or vertical kick, active factor`10000`, valid coordinates and
  dimensions at least2, bounded pixel count/stride.
- Origin has fraction`8000` in both16.16 components. Its integer part selects
  the source window, whose width/height equal the emitted target window and
  which must lie wholly inside the full source bbox. Source and target TL
  may differ. Full-window offset capture maps source`[2,1,10,5)` to
  target`[3,2,11,6)` using origin`28000,18000`.
- Nonoverlapping physical buffers. Every full bounding span must be a linear,
  writable view of canonical machine RAM, with the expected physical offset.
  Virtual buffers, alternate aliases, ROM/MMIO, protected/RAM-device mappings,
  incomplete spans and readonly sections are rejected.

The final padding halfword is not a coefficient and remains ignored. Arbitrary
fractional origins, samples outside the bbox, one-pixel dimensions, other formats
and general scaling still stop before later completion events.

## Relative subrect evidence

The unchanged public FilterBlitEx receives source`[2,1,10,5)`, full destination
`[3,2,11,6)` and relative destination subrect`[1,1,7,3)`. The original emitter
retains the8×4 source bbox and unit factor, sets source origin`38000,28000`,
and emits target window`[4,3,10,5)`. Thus the selected source pixels are
`[3,2,9,4)`, a6×2 window. A stopped default-off capture independently records
these registers and confirms both initialized512-byte surface backings.

Original producer disassembly corroborates the capture:5be18..5be8c adds
the relative subrect to destination TL;5c310..5c404 calculates the source
displacement and half-pixel origin;5cbd8/5cbf4 adds source TL.5b714 emits the
full source bbox/origin and5b7f8 emits the target window. These producer
calculations establish coordinate conventions; the TRM's documented unit-copy
behavior and all-phase delta restriction justify the logical pixel copy.

The plan keeps bbox fields and adds separate integer sampling coordinates.
Unit-factor plans validate sample containment directly. They do not recompute
scale from bbox versus cropped-target dimensions: that would misclassify a
copy as scaling. Nonunit plan decoding keeps its previous full-window checks.
Full-bbox pinning, pixel-count limits and conservative bounding-span overlap
rejection remain in effect even when only a smaller source window is sampled.
Pinning does not read the unselected pixels.

## Approximate scaling, a separate option

`cmu-gpu-vr-filter-approx` (patch 0022, `--vr-filter-approx` in
`trace-galcore.py`) executes the scaled plans too. It is off by default and is
not a hardware result.

- From the original coefficient table [fw]: row r holds the taps for a sample
  r/32-1/2 pixel from the center of tap 4, so the second half mirrors the first.
- Assumed: the fraction is cut to 1/32, samples outside the source box repeat
  its edge, the sum is exact, halves round up, channels saturate to 0..255.

With it the unchanged `gcoHAL_Get2DEngine` completes its 64x16 -> 64x32 ->
128x32 warm-up, and the CLEAR that follows matches all 128 pixels and exits 0
[pc]. Without it the same run still stops at the first kick. The warm-up pixels
themselves have no reference, so the probe keeps refusing scaled `filter` cases
(exit 23). Hardware captures of impulse, edge and rounding cases would replace
the assumptions.

## Implementation and completion

`cmu_filter_unit_copy` validates the plan and coefficient table, then reuses
the existing transactional raw-copy mechanics on **local** state. It substitutes
local integer source coordinates and the VR target window; live DRAW/VR state
is unchanged. No guest DRAW packet, CPU fallback or successful HAL status is
manufactured. Source pixels and every target preparation precede all commits.

Patch0020 pins both source and target spans before reading pixels. Reads use
the pinned RAM pointer, not an address-space transaction that could reach MMIO.
Dirty tracking covers actual writes. Existing DRAW_2D source reads and target
preparations receive the same canonical-RAM/readonly hardening.

A successful VR kick continues normal LOAD_STATE processing and advances PC.
It does not assert an IRQ itself: only the guest's later EVENT does that.
The synthetic no-EVENT control copies pixels with no IRQ; mask/unmask and
read-to-clear ACK are checked separately. Rejected work never reaches its later
EVENT. The new property defaults off and requires the draw probe.

Hardware prefetch of zero-weight taps, cache behavior, exact bus transactions,
fault ordering and timing remain unmodeled. Pinning a bounding span is a model
safety rule, not evidence of identical silicon fetch behavior.

## Verification and controls

Eight strict C11 ASan/UBSan suites pass. A36-case QEMU suite checks both
axes, different strides/origins, exact pixels and guards, PC advancement,
EVENT/GIC behavior, arbitrary padding, default-off behavior and atomic rejects.
This includes cropped windows on both axes, bbox containment,
late RAM-span failures and a following ordinary DRAW that proves live origin
and clipping remain unchanged. Host literal-array tests also cover crops that
end exactly at the source right/bottom edges and faults on the last selected
pixel, with no partial writes.
Existing15 VG/generic,19 combined2D/IPU and9 default filter checks also pass.
The targeted Python suites pass47 tests, including spoofed markers, wrong
buffer/rectangle attribution, corrupted guards and nonzero-origin translation.

Original-API results are separate from those synthetic checks:

| Guest case | Result |
| --- | --- |
| Identity +K1, unit-copy enabled; ramp/zero/impulse |32 copied, all128 pixels match, exit0 |
| Different origins +K1, enabled; ramp/zero/impulse |32 copied, all128 pixels match, exit0 |
| Relative subrect +K1, enabled; ramp/zero/impulse |12 copied, all128 pixels match, exit0 |
| Same identity/offset requests, option off | Unsupported, no copy, initialized target unchanged |
| Relative subrect +K1, option off | Unsupported, no copy, initialized target unchanged |
| Identity +K9, option on | Unsupported, zero committed pixels |
| Relative subrect +K9, option on | Unsupported, zero committed pixels |
| Scaled K1, option on | Unsupported, zero committed pixels |
| Original Get2DEngine warm-up, option on | First scaled K9 kick still unsupported |
| Original CLEAR/BLIT regression probes |12 copied/filled, all128 pixels match, exit0 |

These successes exercise the original public FilterBlitEx and unchanged kernel,
driver, loader and library closure with declared synthetic identity/features
and partial VG inputs. The verifier requires the actual VR copy log to match
core, source/target addresses, full bbox, target window and exact committed count,
plus all raw
readback rows and a clean process exit. An unrelated constructor draw or CPU
fallback cannot satisfy that attribution. For cropping the unique request must
also contain the exact relative subrect; the GPU log's`source_rect` continues
to mean full bbox, while the independent pixel oracle uses the sampled window.

## Reproduction

Build/prepare the updated probe as in [LIBGAL-WORKLOAD.md](LIBGAL-WORKLOAD.md).
Use its ordinary trace command, replacing the workload options with:

```sh
--libgal-direct --libgal-stage filter --filter-case unit-crop \
--filter-kernel 1 --filter-pattern ramp --vr-unit-copy-probe
```

Keep `--gpu-2d-draw-probe --legacy-2d-probe` and the declared original-kernel
diagnostic controls. Use a fresh output path. Omit the new flag for the stopped
control; use K9 or a scaled case for unsupported execution controls.

```sh
python3 scripts/check-vr-unit-copy.py \
  --qemu local/qemu-build/qemu-system-arm --out runs/vr-unit
```

All operations are local QEMU diagnostics; no head-unit installation is involved.
