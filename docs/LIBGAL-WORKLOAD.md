# Original libGAL API workload, 11 November 2026

The original ARM `libGAL-wl.so` now produces correct CLEAR and BLIT pixels in
the original-kernel guest **without the former captured-setup preset**.
Both stages execute an actual generic FE DRAW_2D, verify 128 ARGB
pixels, complete their requested driver waits and exit 0, including process
teardown. This is a functional API milestone, not proof that all hardware
register semantics are correct or that original Winston/Opera can render.

[Current reports and readback images](../results/2026-11-11/graphics-registers/),
[documented fields and filter decoding](FILTER-BLIT.md), and
[unchanged historical captured-preset results](../results/2026-11-11/libgal-workload/).
The newer [filter coefficient/capture investigation](FILTER-KERNELS.md) adds
an initialized direct FilterBlitEx probe, while preserving its unsupported
execution status.
An additional [unit-copy option](VR-UNIT-COPY.md) now completes the documented
K1/1:1 FilterBlit subset; general filtering and the wrapper warm-up still stop
unless the [approximate option](VR-UNIT-COPY.md#approximate-scaling-a-separate-option) is on.
These 16x8 buffers are test surfaces, not Mazda HMI screenshots.

## What actually ran

The guest runs the previously hash-pinned original 3.0.35 kernel and galcore
4.6.9.9754, with declared synthetic GPU controls and one CPU/icount timing.
The new custom ARM executable calls original public APIs via `dlopen`/`dlsym`.
There is no Mesa, substituted GAL implementation, generated GPU packet in the
probe, or firmware status override.

The library SHA256 remains
`bd293e649a4fd093f8c5244e7c31cd0fa3e694203a2b2128c3021900ddf585a3`.
Its complete DT_NEEDED closure, libc 2.11.1 and interpreter are copied from the
supplied firmware root. The probe links directly against original libc/libdl;
its version requirements are GLIBC_2.4, not a modern glibc startup dependency.
Its PT_INTERP is `/ld-linux.so.3`, bound to the copied original loader. The
base initramfs has a different `/lib/ld-linux.so.3`; all original archive
entries, including that loader, are preserved byte-for-byte.

The workload constructs OS/HAL and a public 2D object, allocates real driver
bitmap nodes, locks their CPU/GPU mappings, fills sentinel/source pixels on
the CPU, submits original CLEAR/BLIT and cache/commit calls, reads the result,
then unlocks/destroys its objects. Driver allocation and mmap are real.

| Stage | Requested operation | Observed modeled draw | Independent host check |
| --- | --- | --- | --- |
| CLEAR | ARGB `ff123456`, rectangle `[2,1,6,4)` | command 0,12 pixels, correct destination and bounds | All 128 pixels match, including 116 untouched guards |
| BLIT | Four literal colors, source `[1,1,5,4)` to destination `[3,2,7,5)` | command 2,12 pixels, correct destination and bounds | All 128 pixels match, including guard alpha bytes |

The C probe prints raw pixel rows, not only a success marker. The host checks
every 32-bit pixel independently and writes PPM/PNG previews from those bytes.
Attribution requires the correct GPU core, operation, destination, rectangle,
count and 12 committed pixels. An unrelated constructor draw plus CPU fallback
cannot satisfy this check. The final clean logs retain 49 and 52 observed HAL
ioctl pairs respectively; raw unused ioctl union/stack data stays private.

## Why historical results say `passed-captured-setup`

Original library disassembly establishes that ordinary linear ARGB setup
emits `STATE byte 0x1324 = 0x00030003`, then DEST_CONFIG
`0x80000006` for CLEAR or `0x80002006` for BLIT. Their meanings were unresolved
in the first retained run, which used an explicit compatibility preset.

Patch0018 replaces that preset after primary vendor definitions identify
DEBlockSize and the line/mono walker bit. It retains the raw state, supports
bounded block exponents and both walker-bit values for the existing strict
linear CLEAR/BLIT subset. LINE, mono and overlapping BLITs stay unsupported.
The deprecated property/CLI remains accepted but unused. Fresh runs omit it,
report `compat=0`, `captured_setup_used=false`, `workload_status=passed` and
validate every pixel. Historical files keep their original status and hashes.

Earlier primary register documentation is useful but does not close this gap.
[Vivante's GPL gcreg.h in Android's OMAP kernel](https://android.googlesource.com/kernel/omap/+/glass-omap-xrv49/include/linux/gcreg.h)
defines HiIdle(byte4) with write mask0, supporting the original three dummy
zero writes after DRAW. That older header leaves DEST_CONFIG bit 31 reserved
and has no0x1324 definition. The newer vendor source, its hashes and remaining
scope limits are documented in [FILTER-BLIT.md](FILTER-BLIT.md).

## Other semantics added for the real stream

- LOAD_STATE can program the five legacy MMU table registers. Previously only
  direct MMIO table setup was supported.
- PE10 ARGB CLEAR supports an explicit full eight-byte mask and equal 32-bit
  low/high fill patterns. Unequal patterns and unsupported quantization remain
  rejected. Both public format212 and hardware format6 are used in their
  respective APIs.
- Known active-low masked rotation/transparency/YUV fields store effective
  state rather than interpreting their preservation mask as enabled features.
- Matching legacy/PE20 source format fields and equivalent ROP4(FG=BG) are
  supported. Unsupported ROPs, blending and conversion remain rejected.
- PE2D cache flush and a matching FE1→PE7 semaphore/STALL pair operate against
  synchronous committed RAM writes. VR filter coefficients/geometry can be
  decoded; every executable filter kick still stops without pixels/events.
- Known conversion/tile-status-disabled setup and 3D configuration latches do
  not add3D rendering. The CPU renderer still accepts only its narrow2D subset.
- Separate generic FE **MMU/event-only** control handles the original process
  destructor's3D core EVENT. Unknown3D state/draw commands stop before a later
  event. No shader/rasterizer or successful unsupported job is synthesized.

These are diagnostic models, not GPU cycle/cache timing. Generic event control
and actual2D drawing default off. Existing default GPU reset tests still
observe absent identity/features/completion.

## Controls that still fail

| Control | Observed result |
| --- | --- |
| Historical direct BLIT before patch0018, captured preset off | Stops at header080104c9(byte1324); no validated draw |
| Current direct CLEAR/BLIT, no captured preset | Exact128-pixel match,12 committed pixels, clean exit0 |
| 2D feature word 0 | Original CLEAR returns-13 before drawing |
| Public `gcoHAL_Get2DEngine` path | First VR kick decoded64x16→64x32, then unsupported; zero filter writes |
| Before generic FE event support | Pixel check passes, but process teardown stops at core0 EVENT |
| Unknown3D draw followed by EVENT | No completion IRQ |

ChipFeatures bit 9(`0x200`) is the original library's2D-engine availability gate.
Model0x320 alone does not enable it. With bit 9 clear, original BIT_BLT may run
on the library's CPU fallback; CLEAR is rejected by that fallback. The lab
feature word is explicitly synthetic, not recovered physical identity.

`gcoHAL_Get2DEngine` constructs an engine and, in this profile, additionally
submits a FilterBlit warm-up. For the isolated primitives, the probe instead
calls the genuine public `gco2D_Construct` and later `gco2D_Destroy`. It does not
patch the wrapper, change the revision to evade its condition, write its TLS
engine slot or fake a successful FilterBlit. The default wrapper path is
retained as a failing control and remains necessary work for broader userspace.

## Reproduce with private inputs

First build QEMU and prepare the diagnostic kernel/initramfs described in
[GALCORE-TRACE.md](GALCORE-TRACE.md). Output paths below must be fresh.

```sh
python3 scripts/build-libgal-probe.py --firmware-root "$CMU_FIRMWARE_ROOT" \
  --out local/libgal-build
python3 scripts/prepare-libgal-probe.py --firmware-root "$CMU_FIRMWARE_ROOT" \
  --initrd local/gpu-diagnostic/initramfs.gz \
  --probe local/libgal-build/libgal-probe \
  --tracer local/libgal-build/libgal-trace.so --out local/libgal-diagnostic
python3 scripts/trace-galcore.py \
  --qemu local/qemu-build/qemu-system-arm --kernel local/gpu-boot/zImage \
  --initrd local/libgal-diagnostic/initramfs.gz \
  --driver "$CMU_FIRMWARE_ROOT/lib/modules/3.0.35/kernel/drivers/mxc/gpu-viv/galcore.ko" \
  --profile config/galcore-4.6.9.9754.json --seconds 60 \
  --synthetic-2d-model 0x320 --synthetic-2d-features 0x200 \
  --vg-control-probe --gpu-2d-draw-probe --legacy-2d-probe \
  --generic-event-control-probe --libgal-direct \
  --libgal-manifest local/libgal-diagnostic/manifest.json \
  --libgal-stage clear --out runs/libgal-clear
```

Repeat with `--libgal-stage blit` and another output directory. Stages `init`
and `surface` are also available. Omit `--libgal-direct` for the original
Get2DEngine/warm-up control, and omit synthetic features for the availability
control. The deprecated captured-setup flag is no longer needed or effective.

The observer forwards actual ioctl/mmap syscalls and preserves errno/results.
It safely snapshots pointers using `/proc/self/mem`, with a bounded log count.
UART output and QEMU device diagnostics are separate files to prevent mixed
packets. The host stops at the first unsupported command and may read a
bounded physical command prefix (or one4KiB page with the explicit snapshot
option); it performs no guest register/status writes.
The complete initrd and all declared payloads/interpreter are hash-bound before
boot. As in the original tracer, CLI exit 0 means instrumentation completed;
read `workload_status`, `pixels_validated` and `workload_exit_code` separately.

Before the unit-copy addition, verification passed: six strict C11 ASan/UBSan host suites,15
VG/generic FE QEMU checks,19 combined2D/IPU/block/walker checks,8 filter
fail-stop checks and26 targeted Python tests. Earlier sensor/CAAM/VIP/default
GPU reports retain their original scope. No firmware binaries or raw serial
dumps are included in repository results.

The remaining hardware work includes FilterBlit pixel arithmetic and its
warm-up, virtual pixel buffers/alias handling, original IPU scheduling and
3D/VG rendering. These primitives do not demonstrate complete native init or
original HMI rendering through Vivante.
