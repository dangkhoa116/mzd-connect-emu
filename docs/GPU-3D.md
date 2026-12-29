# GC2000 3D and GC320 2D models

The original EGL, GLESv2, GLSLC, GLESv1, OpenVG, libGAL and galcore 4.6.9.9754
draw test scenes on software models of the 3D and 2D cores. The guest reads the
pixels back; the host compares them with colours computed from the scene. All
evidence here is [pc] or, where marked, [fw]; none is from a car or a real GPU.

Default off: `cmu-gpu-3d-probe` (patch `0023`, header `src/gpu-3d.h`) and
`cmu-gpu-2d-raster-probe` (patch `0024`, header `src/gpu-2d-raster.h`).

## Run

```sh
python3 scripts/prepare-gles-probe.py --firmware-root ROOTFS --initrd GALCORE_INITRAMFS --out IMAGE
python3 scripts/check-gles-3d.py --qemu QEMU --kernel ZIMAGE --initrd IMAGE/initramfs.gz --out RESULT
```

`GALCORE_INITRAMFS` is the image from [the libGAL workload](LIBGAL-WORKLOAD.md).
It holds firmware files: keep the images and results out of Git.

## Result, 23 December 2026

75 of 75 stages pass; `STAGES` in `scripts/check-gles-3d.py` lists them.

- **72 are compared pixel by pixel:** 54 OpenGL ES 2.0 scenes, 3 OpenVG 1.1 and
  2 OpenGL ES 1.1 scenes on the 3D core, 13 scenes on the 2D core.
- **3 must be refused**, with the right reason: `gl_FragDepthEXT`, an
  overlapping 2D copy and a 2D target colour key.

With the 3D option off, the libraries report "Vivante GC0", nothing is drawn and
the front end stops. Each 64x48 picture is also compared with every other
stage's expectation and must fail, except for scenes meant to look the same.

`tests/gpu-3d.c` and `tests/gpu-2d-raster.c` check the models alone, including
their refusals.

## Speed

Large triangles, resolves and 2D rectangles (4096 pixels or more) are split into
blocks for host threads (patch `0029`). `cmu-gpu-threads` sets their number: 0
(default) takes one less than the processors, at most 8; 1 uses none. More than 8
did not help. Host threads change only the speed: the tests compare all memory of
random scenes with and without them. If blocks could share a byte of tile status,
the work stays on one thread.

From key press to the last new frame on a 16-thread PC, 24 December 2026 [pc]
(one run each; times vary between runs, so read this as two to four times faster):

| Screen change | Before | Now |
| --- | --- | --- |
| Home, next icon | 5.5 s | 1.3 s |
| Home to Applications | 28.7 s | 7.3 s |
| Applications to Home | 24.5 s | 7.0 s |
| Applications to Fuel Economy | 10.3 s | 3.9 s |
| Fuel Economy to Applications | 15.0 s | 3.7 s |
| Applications to Home with the Home button | 25.1 s | 13.6 s |

Six settled screens were the same byte for byte in the old and the new build.

Start-up to Home gained less from this: it runs on one emulated processor. Only 16 to
27 % of that thread's time was translated guest code; the rest was QEMU itself. Patches `0036` and
`0037` (card reads, finding translated blocks) and a build with `-O3` and link-time optimisation
take about 40 % off. Old and new build in turn, two runs each, the control desk's guest idle beside them:

| | Before | Now |
| --- | --- | --- |
| Start to Home | 186 s, 214 s | 118 s, 124 s |
| Open the radio from Home | 10.5 s, 12.2 s | 8.6 s, 9.3 s |
| Back to Home | 5.9 s, 5.8 s | 4.9 s, 4.5 s |

`-icount` cannot be removed; without it Home did not appear within 300 seconds. A larger
`shift` (4 or 5) did not reach Home in 310 seconds either. `-march=native` is not used: it may
change the rounding of the modelled shaders.

On 26 December 2026 the rasterizer gained a shortcut for the compositor's
two-instruction texture and colour multiply. It requires a fixed level of
detail and the exact operands. Other shaders use the interpreter. The live
window also reuses its last PNG when every RGB byte and the compression
level match.

On one 16-thread WSL host with 74.00.333A, two trips from Home to FM and
back gave the following times from key press to last changed frame, sampled
about every 100 ms. All seven settled PNGs including initial Home matched
byte for byte. The small sample shows how much times vary between trips.

| Action | Before | After |
| --- | --- | --- |
| Start to Home | 105.7 s | 106.5 s |
| Move left to Entertainment | 1.05 s, 1.63 s | 1.13 s, 1.85 s |
| Enter FM | 8.35 s, 8.64 s | 8.38 s, 7.49 s |
| Home button | 4.64 s, 3.69 s | 4.02 s, 3.64 s |

The next change specializes full-mask, premultiplied source-over blending
on BGRA8 targets and skips unused shader registers for the two-instruction
case. The model test compares 65,536 inputs against the general equation.
On the same host, an 800×480 textured quad took 36.7 ms of CPU per frame
instead of 42.7 ms (medians of three runs of 16 frames, one thread).

Repeating the two FM trips gave 7.74 and 7.47 s to enter FM, then 3.49 and
3.00 s back to Home. All seven settled images matched. Start-up was 108 s,
with no measurable improvement. These short runs include host load and
guest scheduling. The live viewer now requests dumps only while a client
waits for a frame and counts capture time toward its polling interval.

### ARM jump cache

Patch `0041` is off by default. On a 64-bit host, set `CMU_TCG_LAZY=1`
before starting QEMU to try this option alone. The usual
TLB flush still invalidates guest translations. The vCPU changes a tag
instead of clearing all 16,384 jump-cache slots. A block from a previous
generation is only a candidate. Its physical address, second page if
present, execution flags and validity must all match. Tag wrap clears
the entire cache. The guest clock and `-icount` settings stay the same.

Run `python3 scripts/check-tcg-arm.py --qemu local/qemu-build/qemu-system-arm`
after rebuilding. It runs a small ARM program in both modes without firmware,
including a Thumb-2 instruction whose second page changes mapping.

On a Ryzen 7 5800H under WSL the remap test took 202 ms of CPU with
the option off and 73 ms with it on (medians of three runs). This gain
in TLB handling did not consistently translate into a faster UI.

In a first pair of boots with 74.00.333A, guest time to Home differed by
25 s, making the two wall times hard to compare. With no other emulator
running, the same QEMU binary gave these results in launch order. Each
row averages two trips for each menu action.

| Mode | Start to Home | Enter FM | Back to Home |
| --- | ---: | ---: | ---: |
| On | 97.66 s | 6.47 s | 2.92 s |
| Off | 88.83 s | 6.29 s | 3.04 s |
| On again | 87.03 s | 6.05 s | 3.01 s |

The guest reached Home at 78 s in all three runs. Host CPU time up to
that point was 102.31, 93.30 and 91.48 s respectively. All seven settled
images per run matched byte for byte. Keep the option off for a baseline.

### Repeated device I/O

With `-icount`, QEMU runs an I/O instruction at the end of a translated
block. If it encounters a device access earlier, it rewinds and replays
that instruction. Patch `0042` learns where this happens repeatedly.
After eight replays at the same position, it retires the block so that
the next translation can end at that instruction. Each device access
still runs. The hints store block lengths and no device values.

Set `CMU_TCG_IO=1` to try this option alone. [desk-fast.cmd](../desk-fast.cmd)
enables patches `0041` through `0044`. All three switches default to off.
The ARM check above also runs 128 loops writing and reading GPT compare
values and sampling the timer. Replays fell from 385 to 26 with the same
counter signature. This test checks the amount of work independently
of host CPU speed.

On the same Ryzen host running 74.00.333A, we ran two pairs of tests.
Each start time is one boot to the first Home capture.

| Other settings | I/O hints off | I/O hints on |
| --- | ---: | ---: |
| CPU sampling on, jump cache tags off | 91.71 s | 84.68 s |
| Same binary, sampling off, jump cache tags on | 92.04 s | 82.62 s |

In the second pair both guests reported Home at 78 s. Total host CPU
time to the capture fell from 96.66 to 87.20 s. Two trips into FM
averaged 7.29 s off and 6.42 s on. In the first pair they took 6.47 s
and 6.51 s. Menu timings vary across runs. The seven settled pictures
matched byte for byte in all four runs.

### ARM indirect jumps

Set `CMU_TCG_LOOKUP=1` to enable patch `0043`. On the emulated i.MX6,
`helper_lookup_tb_ptr` starts reading the jump cache while it assembles
the ARM translation flags. The fast path checks the PC, generation, ARM
or Thumb state, conditional execution, floating-point state and block
validity. A miss still goes through QEMU's physical-page checks. Debugging,
execution logging and other page sizes use the regular dispatcher.

The ARM check above calls the same address in ARM and Thumb modes, then
makes 10 million indirect jumps. Across seven interleaved runs, median
host CPU time was 129 ms with patch `0042`, 133 ms with `0043` disabled
and 113 ms with it enabled.

With `0041` and `0042` enabled, we compared the previous build with the
new fast mode on 74.00.333A. The first pair sampled QEMU's CPU use up
to the first Home capture.

| Measurement | Through 0042 | Through 0043 |
| --- | ---: | ---: |
| CPU samples in `helper_lookup_tb_ptr` | 16.24% | 14.20% |
| CPU samples in the four lookup functions combined | 28.62% | 24.59% |
| Host CPU time to Home | 103.99 s | 93.87 s |
| Elapsed time to Home | 98.72 s | 88.29 s |

The combined row counts the helper, `cpu_get_tb_cpu_state`,
`tb_lookup_cmp` and `tb_htable_lookup` (inlined into `cmu_lookup_miss`
in the new build). Both guests reported Home at 78 s. All seven captured
frames matched across two trips to FM and back. Entering FM averaged
7.17 s before and 7.11 s after, within normal run-to-run variation.

In a second pair without sampling, the new build ran first and took
91.04 s to Home. The previous build then took 206.99 s, over twice
its first measurement. Guest time was 78 s and 77 s respectively.
The cause of this large variation is unknown. These runs do not
establish a repeatable percentage improvement in boot time.

### Compositor and jump-cache collisions

The single-sample TEX + MUL path now uses the same edge values for
coverage and interpolation. All four lanes still sample before any
output writes. SSE2 builds process four colour channels together,
with a portable fallback. Unscaled copies of matching 32-bit formats
can use four adjacent pixels within one tile row and page. Workers
wake the caller for page requests and completion after a short spin.
These renderer changes apply to both launchers after a rebuild.

Run the synthetic 800×480 textured quad on Linux or WSL without firmware.

```sh
gcc -O3 -ftrivial-auto-var-init=zero tests/gpu-3d.c -pthread -lm -o /tmp/cmu-gpu
/tmp/cmu-gpu --bench
```

On the Ryzen host, one thread took 34.87 ms of CPU per frame before
and 26.52 ms after (median of three runs, 16 frames each). With six
workers, median elapsed time fell from 6.79 to 5.46 ms per frame and
total CPU from 43.87 to 29.54 ms (four runs, 32 frames each).
The output buffers matched byte for byte.

Patch `0044` uses the existing `CMU_TCG_LOOKUP` switch. On a cache
miss it discards a candidate with a different offset within the
target page before reading the block. The normal physical-page checks
still apply. The ARM test calls two functions that share a cache slot.

On firmware 74.00.333A we ran two pairs of boots in fast mode, first
with CPU sampling and then in reverse order without sampling. Each run
included two trips from Home into FM and back. Menu times measure the
last changed frame after each key press, sampled about every 100 ms.
CPU time covers the whole sequence including settling after each key.

| Mean per run or action | Previous build (0043) | Renderer and 0044 |
| --- | ---: | ---: |
| Boot to Home | 77.24 s | 78.05 s |
| Host CPU for both trips | 73.56 s | 64.25 s |
| Enter FM | 5.99 s | 5.94 s |
| Back to Home | 3.02 s | 2.77 s |

All seven settled frames matched byte for byte across the four runs.
The CPU reduction was consistent. The two pairs gave opposite results
for FM entry and boot time. Neither shows a clear speedup. With only
the renderer changed, the sampled run used 64.94 s of CPU for both
trips, so most of the menu CPU savings came from rendering.

### Desk response time

The SSE2 renderer now blends ordinary 32-bit source-over spans up to the
next page or tile boundary. Opaque and fully transparent pixels need no
destination blend. The 3D compositor skips colour interpolation for white
vertices. Rebuild QEMU to pick up the shared headers. The live viewer also
samples at up to 30 Hz for four seconds after input, then returns to 10 Hz.
It skips capture when nobody is waiting.

On 74.00.333A we restored a separate Home checkpoint for each build with
two TCG threads. For each of three restores per build we made three trips
through Desk's HTTP API. After the first Home frame we pressed Left, Enter,
Home and repeated, waiting 550 ms after each target. Each time measures the
input request to the first received PNG matching the target screen. These
means exclude browser paint and later tooltip changes. Earlier measurements
above used the last changed frame and a different clock.

| Action | Previous build | Updated build |
| --- | ---: | ---: |
| First Left after restore | 0.62 s | 0.69 s |
| First FM entry | 3.05 s | 3.04 s |
| Later Left | 0.57 s | 0.40 s |
| Later FM entry | 1.61 s | 1.20 s |
| Return to Home, all trips | 1.56 s | 1.15 s |

All nine trips in each build reached matching frames. First input after
restore was slower in this sample. Each QEMU process starts with a cold
translation cache. The timings include guest scheduling and can vary.

## Implemented

- Front end: LOAD_STATE (also fixed point), DRAW, indexed DRAW, STALL, events.
- Vertex fetch, vertex and pixel shaders (float operations, branches, calls,
  derivatives on 2x2 quads, texture reads), triangles, strips and fans.
- Points, lines, strips and loops; clipping, culling, scissor, 16/24-bit depth,
  stencil, alpha test, polygon offset, blending, colour mask; two pixel pipes
  with split supertiled surfaces; 2x and 4x multisampling.
- Tile status (fast clear) and the resolve engine: copy, fill, tiling, format,
  red/blue swap, vertical flip, 2x downsample, YV12/NV12 to tiled YUY2.
- 2D and cube textures: 8, 16 and 32-bit formats, 2-10-10-10, ETC1, YUY2/UYVY,
  depth; mipmaps, anisotropic filtering, four wrap modes; vertex textures.
- 2D core: clear, copy, stretch, filter blit (one pass per direction), YUV
  sources, clipping, blending, ROP3/ROP4 with a solid brush, source colour key,
  rotation by quarter turns and mirroring.

Anything else stops the front end and logs `CMU GPU0 3D stopped: REASON` or
`CMU GPU1 2D raster stopped: REASON`; no later event completes.

## Left out on purpose

- **Never sent by the original libraries here** [fw]: DXT, occlusion queries,
  hardware dithering in 3D, W depth, integer shaders. They do not announce or
  use these on this chip identity. Compressed tiles never arise, because the
  model never compresses.
- **The VG core** draws nothing; only its control path runs
  ([GRAPHICS-CONTROL.md](GRAPHICS-CONTROL.md)). No firmware program uses it
  [fw]: `libOpenVG.so` draws with the 3D core. Only libGAL and a combined
  library that nothing loads contain the VG functions.
- **2D:** walk order of overlapping copies, target colour keys, patterns, mono
  sources, lines, dithering, RGB to YUV, combined-pass filters and multi-source
  blits. The only
  firmware user of the 2D functions, the compositor's output library, calls none.

## Not proven

- **Chip identity.** Model, revision and features come from a public GC2000
  r5108 table, not from a CMU. The exact i.MX6 variant in the car is unknown.
- **Precision.** Host floats, 1/256-pixel snapping and the top-left rule are
  assumptions. So is depth conversion from -w..w by the hardware itself: the
  test sees depth order, not stored depth values.
- **Assumed rules:** which pixels a line or point covers, sample positions
  inside a pixel, the anisotropic method, transparent black borders, BT.601
  video range, chroma replication, the 2D key range per channel and what a
  raster operation does to alpha.
- **Polygon offset:** the original libGAL sends 0 on this chip revision [fw], so
  only the unit test covers its arithmetic.
- **Time.** Commands finish at once, so races and speed cannot be studied.
- **Original screens.** This probe draws off-screen surfaces only. Opera and the
  compositor on this model: [GPU-COMPOSITOR.md](GPU-COMPOSITOR.md).
- `eglTerminate` is not called. With the default display and no window system,
  the original `gcoOS_DeinitLocalDisplayInfo` reads address 0 and crashes.

## Sources

Registers, commands and shader encoding: etnaviv
[rnndb](https://github.com/etnaviv/etna_viv/tree/master/rnndb) and
[notes](https://github.com/etnaviv/etna_viv/tree/master/doc). Where these left a
choice (two-sided stencil fields, culling direction, stencil-only clear), the
command stream written by the original driver decided it.
