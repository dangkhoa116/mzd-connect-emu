# Original coefficient oracle and initialized filter captures

The filter investigation now has two independent software checks: byte-exact
coefficient generation against the original ARM routine, and initialized
public-API command captures. **Neither executes or validates GPU filtering.**
[Sanitized evidence](../results/2026-11-11/filter-kernels/).
The later [documented unit-copy subset](VR-UNIT-COPY.md) executes only unit-scale
all-phase center-delta copies under a separate opt-in. The coefficient/capture
results below retain their original decode-only scope.

## Coefficient generation:85 cases,13005 matches

`scripts/check-libgal-kernels.py` verifies the complete supplied libGAL SHA256
and32 bytes at virtual address5aec8 before building/running the internal-call
probe. The C probe verifies the loaded entry again. Its caller-owned cache and
312-byte buffer avoid the generator's allocation path. It calls no driver or
GPU APIs. Original library dependencies, source, compiler runtime inputs and
generated artifacts are recorded by hash; no original binary is distributed.

Three separate ARM processes run original instructions, a reconstructed
binary32 algorithm, and their in-process comparison. All85 cases match every
one of153 coefficients:13005 equal values. The reconstruction uses the same
original `sinf` implementation and explicit float operation order, without
fast-math or fused operations. This isolates generator semantics, not the
GPU's multiply/accumulate or channel rounding.

Recovered details include:

- Kernel sizes1/3/5/7/9,17 phase rows,9 signed1.14 slots per row. Kernel1
  puts16384 in the center slot for every row.
- Scale `min(binary32(dst)/binary32(src),1)`, phases from0.5 down by1/32.
  Sinc-window weights are summed left-to-right, normalized, clamped, then
  converted to integer by truncation after multiplication by16384.
- The signed residual is distributed across a contiguous centered run,
  starting at integer `(9-abs(residual))/2`. Every observed row sums16384.
- The cache key uses the integer endpoint stretch factor, not the float
  dimension ratio. Direct-generator calls3→2 then5→3, and4→3 then7→5,
  reproduce key collisions: the cached table is retained while a fresh second
  call differs in all153 slots. This characterizes this internal cache; it
  does not establish an end-to-end public API bug. Emulator rendering should
  consume uploaded coefficients rather than regenerate a presumed default.

The generator leaves both its four-byte leading buffer header and final
padding halfword untouched. Transport uploads77 words from buffer+4:153
coefficient halfwords plus the padding. A caller's `a5a5` padding survives all
original calls. The decoder therefore now ignores this final halfword, instead
of requiring zero. Its missing-coefficient and normalization checks remain.
An actual QEMU check confirms arbitrary padding can be recognized while the
kick still stops without writes/completion.

## Public API:43 initialized captures

The ARM probe adds `filter` using the genuine20-argument
`gco2D_FilterBlitEx` ABI at14e14 and a direct public constructor. It does not
invoke or patch the wrapper's implicit warm-up. Both16x8 ARGB surfaces are
filled across their complete aligned stride/height before cache operations.
The ramp varies alpha/R/G/B and also initializes pixels outside the source
rectangle; zero and single-impulse patterns provide separate controls.

The matrix covers horizontal/vertical enlargement and reduction, two-axis
scaling, identity, and nonzero source/destination origins, each at all five
kernel sizes:35 ramp cases. Eight additional horizontal/vertical cases use
zero/impulse at kernel1/9. All43 verify actual physical source bytes and the
unchanged destination sentinel after stopping at the first VR kick. Their
153 uploaded coefficients match the independent original-function reference.

The decoder compares source bounds/origin, active endpoint scale and first
target window against each request. A two-axis case stops in its vertical
temporary-surface pass; no subsequent horizontal pass is claimed executed.
For example, source `[2,1,10,5)` to destination `[3,1,15,7)` first queues a
vertical target `[2,0,10,6)`, source origin `28000,18000` and scale`9999`.

`analyze-vr-capture.py` parses only the captured page prefix through its stated
stop. It never follows LINK or decodes a queued tail. WAIT/LINK/END/unknown
boundaries produce explicit partial results; malformed addresses/counts and
inconsistent headers fail. All output keeps execution/rendering unvalidated.

The matrix runner records incremental results. `--resume` reuses only complete
traces with matching hashes/options; interrupted or incompatible attempts are
retained and a fresh retry is created. A failed retry cannot hide an earlier
matching completed trace. Capture success means evidence checks passed;
`workload_status` remains `unsupported-command`, not a successful filter job.

## Remaining pixel evidence

The recovered [original GC320 TRM, Rev1.0, July2012](https://web.archive.org/web/20121030091115id_/http://www.vivantecorp.com:80/Vivante_GC320_Technical_Reference_Manual_V1.0_A.pdf)
§2.6 describes separable FIR filtering, subpixel kernel selection,15.16 scale
and memory intermediates. It does not supply exact phase/mirror equations,
boundary extension, MAC precision or final saturation/rounding. The pinned
Etnaviv sample produces a framebuffer dump without an expected-pixel golden;
its origin0 also differs from the original library's half-pixel origin.

No independent matched hardware pixel oracle was obtained. Every VR kick
continues to stop. Collect exact lossless source/destination and command state
for impulse/phase/boundary/rounding/alpha cases before enabling execution.

## Reproduction with supplied firmware

```sh
python3 scripts/check-libgal-kernels.py --firmware-root "$CMU_FIRMWARE_ROOT" \
  --out runs/kernel-oracle
# Build/prepare the updated probe as in LIBGAL-WORKLOAD.md, then:
python3 scripts/check-libgal-filters.py \
  --qemu local/qemu-build/qemu-system-arm --kernel local/gpu-boot/zImage \
  --initrd local/libgal-diagnostic/initramfs.gz \
  --driver "$CMU_FIRMWARE_ROOT/lib/modules/3.0.35/kernel/drivers/mxc/gpu-viv/galcore.ko" \
  --profile config/galcore-4.6.9.9754.json \
  --libgal-manifest local/libgal-diagnostic/manifest.json \
  --coefficient-manifest runs/kernel-oracle/manifest.json --jobs 3 --out runs/filter-matrix
```

Use `--cases h-up v-up --kernels 1 9 --pattern zero` or `impulse` with fresh
output directories for the controls. These tools run supplied ARM code locally
under QEMU; they install nothing on a head unit. Current checks pass six C11
ASan/UBSan suites, nine QEMU filter checks,42 targeted Python tests and the
original CLEAR/BLIT128-pixel regression probes with clean exit0.
