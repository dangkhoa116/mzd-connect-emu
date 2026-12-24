# Documented 2D fields and bounded VR filter decoding

Initial register-decoding checkpoint,11 November 2026: original libGAL
CLEAR/BLIT passed without the captured setup preset. VR geometry/kernel
state was decoded, but **every executable filter kick stopped without pixel
writes or completion**.
[Reports and exact readbacks](../results/2026-11-11/graphics-registers/).
The subsequent [original coefficient oracle and initialized captures](FILTER-KERNELS.md)
established byte-exact generator behavior and inert upload padding while
pixel execution was still unsupported.
The later [VR unit-copy option](VR-UNIT-COPY.md) adds documented1:1 copies only;
general FIR execution and these historical stopped controls remain unchanged.

## Closing the block/walker register gap

[Vivante's nano2D generated definitions, pinned source](https://github.com/linux4sam/nano2d/blob/1aee6694e574adccd625e87ebb37314da7f170b9/drv/inc/shared/nano2D_engine.h)
identify byte `0x1324` as DEBlockSize: low16 WIDTH_BIT_CNT and high16
HEIGHT_BIT_CNT. The vendor's [matching emitter](https://github.com/linux4sam/nano2d/blob/1aee6694e574adccd625e87ebb37314da7f170b9/drv/nano2D/nano2D_user_hardware.c)
programs power-of-two block counts. Original
`00030003`, `00030008`, `00040003`, `00040008` therefore describe 8x8,
256x8, 8x16 and 256x16 walking blocks. The helper bounds each exponent to
0..8 before mutation; this is an implementation bound, not a hardware maximum.

The same source identifies DEST_CONFIG bit31 as MONO_LINE_V2_DISABLED.
This is line/mono walker control, not a generic tiled-buffer flag. The model
retains the bit for its existing opaque nonoverlapping linear CLEAR/BLIT
subset, whose result does not depend on block walking order. LINE, monochrome,
extra destination flags, blending and overlapping copies remain unsupported.
This does not model line/mono walker behavior.

Patch0018 removes the captured-pair special case and bit31 normalization.
The old property/CLI name remains accepted for compatibility but has no effect;
new original-library runs omit it and report `captured_setup_used=false`.
Both direct public-API probes commit12 pixels, independently match all128
ARGB pixels including untouched guards, and exit0 after driver cleanup.
Synthetic identity/features and partial VG controls are still explicit inputs.

## What the original wrapper actually queues

Unchanged `gcoHAL_Get2DEngine` at `0x11950..0x11b74` creates two256x256
ARGB bitmap surfaces, then requests FilterBlit from64x16 to128x32. Its wrapper
does not initialize all source pixels to zero. The direct constructor used for
isolated CLEAR/BLIT bypasses this wrapper by calling a different genuine public
API; the wrapper itself is not patched or reported as passing.

Captured command state and original emitter disassembly establish:

| Item | First vertical pass | Queued horizontal pass |
| --- | --- | --- |
| VR_CONFIG byte1294 START | 1 | 0 |
| Source bounds | 64x16 | 64x32 |
| Target window | 64x32 | 128x32 |
| Source / destination stride | 1024 /256 | 256 /1024 |
| Active scale register | 1224=`7bde` | 1220=`7efd` |
| Source origin X/Y | `8000`/`8000` | `8000`/`8000` |

The second pass is present in the queued stream; it is not executed after the
first unsupported kick. The observed scale is endpoint-based:
`floor(((source_extent-1)<<16)/(target_extent-1))`.

The coefficient upload at1800 contains77 words:17 rows of9 signed1.14 taps,
plus one padding halfword. Each captured row sums to16384. Row0 is
`[-206,979,-2719,10138,10138,-2719,979,-206,0]`; row16 has only center16384.
Original coefficient-generation code uses normalized sinc-style weights and
adjusts quantization residuals. This establishes uploaded coefficients, not
the GPU's nonzero pixel arithmetic.

## Implemented behavior and limits

`src/gpu-filter.h` retains bounded VR setup and kernel state and produces a
recognized plan for the narrow captured linear ARGB two-pass layout. A plan
does not read memory, render pixels or complete work. Unsupported effective
VR_CONFIG_EX modes, incomplete/unnormalized kernels, invalid bounds, scale,
stride, format or overlap fail plan decoding; failed output is unchanged.

Patch0019 treats VR_CONFIG bit3 as the active-low START mask. A masked write
does not kick. Every unmasked write stops FE with UNSUPPORTED, even if its
geometry is recognized. A later EVENT/END cannot turn it into success.
The live normal-wrapper run now reports decoded64x16→64x32 at1294,
`execution=unsupported`, zero committed pixels and no workload exit marker.

A separate bounded read-only snapshot of the stopped first source found17
nonzero bytes among4096 logical ARGB bytes, including metadata at the start.
Only the count/hash are retained publicly. Allocated video memory cannot be
assumed zero. Even a zero logical rectangle would not alone establish every
boundary tap: edge extension and phase selection remain unresolved. No
zero-fill shortcut or successful conditional filter model is included.

Remaining evidence needed: boundary sampling, phase/mirror ordering, signed
MAC width, intermediate saturation and final channel rounding against an
independent hardware/reference oracle. Then test initialized nonzero images,
including edges, before enabling filter writes or IRQs. Virtual pixel buffers,
3D/VG rasterization and original IPU scheduling are separate unfinished work.

## Verification

Six C11 host suites pass with strict warnings and ASan/UBSan. QEMU passes15
VG/generic checks,19 combined2D/IPU/block/walker checks and8 filter fail-stop
checks in the retained first-pass results. The latter cover both axes with zero/nonzero sources, preserved start,
one-pass, reserved bits and unsupported format. The targeted Python suites
passed26 tests at that checkpoint. [Newer checks](FILTER-KERNELS.md) include
arbitrary inert padding, initialized command captures and42 Python tests.
These results do not demonstrate full native HMI rendering.

```sh
python3 scripts/check-graphics.py --out runs/host.json
python3 scripts/check-ipu-scanout.py --qemu local/qemu-build/qemu-system-arm \
  --with-2d --walker-fields --out runs/walker
python3 scripts/check-filter-control.py --qemu local/qemu-build/qemu-system-arm \
  --out runs/filter
```

For the original-library probes, use [LIBGAL-WORKLOAD.md](LIBGAL-WORKLOAD.md).
Omit `--libgal-direct` to observe the still-failing wrapper. Optional
`--command-page-snapshot` captures one4KiB physical command page at the first
stop, through bounded256-byte debugger reads. Treat that output as private
firmware evidence; it is not part of the sanitized retained reports.
