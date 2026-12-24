# VG, legacy MMU, bounded 2D and diagnostic IPU scanout

11 November 2026: the original CMU kernel's `gpu_probe` returns **0** in the
explicit synthetic-2D + partial-VG diagnostic mode. Separate firmware-free
QEMU checks execute **MMU command fetch → 2D BLIT → guest RAM → IPU scanout**
and compare every output pixel. These are distinct results: original Opera /
Winston rendering through the vendor GPU stack and complete native CMU boot
have not been demonstrated.

Retained reports, source hashes and two tiny generated PPM frames are in
[graphics-control results](../results/2026-11-11/graphics-control/).

The subsequent [original libGAL workload](LIBGAL-WORKLOAD.md) verifies actual
API CLEAR/BLIT pixels and process cleanup. [Newer register evidence](FILTER-BLIT.md)
removes its former captured-preset requirement and adds decode-only VR plans;
filter execution remains unsupported. The synthetic results below retain
their original scope and hashes.

## Original kernel: from constructor failure to probe success

The unchanged original galcore is SHA256
`5cde9e54baf449d144f13bc9e2d412826c79b74a3de94593c9bc18ec99817822`.
The tracer verifies the complete module embedded in the initramfs, resolves
relocated module sections and checks instruction fingerprints before stopping.
It does not replace firmware statuses, registers or code. The minimal
initramfs, one CPU, synthetic GPU controls and icount timing are declared
adaptations; this does not run original `init_cmu`.

| Diagnostic input | Device construct | Device start | Original probe |
| --- | ---: | ---: | ---: |
| Default identity/FE control | -1, 2D type mismatch | Not reached | -22 |
| Synthetic 2D model `0x320` | -13, VG command-size query | Not reached | -22 |
| Above + partial VG before PowerStall fix | 0 | -15 | -22 |
| Above + actual EVENT30 IRQ delivery | 0 | 0 | **0** |

Every run separately records insmod's real exit0. That value alone never
establishes successful platform probe. The final default controls still fail
at their earlier causes; partial VG is opt-in.

The new failure was not a guessed idle value. Original `.text+0x1b5b8..1b5d0`
registers interrupt30 with `_EventHandler_PowerStall`; the handler at
`.text+0x1a9ec` signals `command+0x604`. Power management at
`.text+0x1def0..1df24` emits EVENT30 and waits on that same signal. Runtime
read-only capture observed these four generated words:

```text
30010e01 0000005e 0000000d 00000000
STATE EVENT, FROM_PE + id30; END id13
```

The earlier callback rejected id30. Patch0012 delivers its real status bit30
through the VG GIC input; the original ISR/worker wakes the waiter and the
original probe returns0. Neither bus-error31 nor tessellation-overflow0 is
synthesized as normal completion. The earlier -15 counterexample is retained
with its own QEMU hash.

## Implemented semantics and limits

| Layer | Implemented | Deliberately rejected / unvalidated |
| --- | --- | --- |
| VG FE2.0 | High-nibble STATE/FETCH/CALL/RETURN/END; bounded return stack; count windows; event state; mask/read-to-clear ACK; GIC delivery including PowerStall30 | RESTART, drawing state, tessellation, overflow replay, unknown instructions, hardware stack depth/timing |
| Legacy MMU | VG low-bit `00` physical / `10` virtual; generic FE bit31 virtual; live raw4KiB PTEs; bounded tables and cross-page reads | MMUv2, invented PTE flags/TLB behavior, fault IRQs |
| Generic 2D | PIPE_2D; LOAD_STATE whitelist; DRAW_2D count1..255; exclusive bottom/right; clip; PE20 ARGB8888 CLEAR; opaque unscaled same-format RGB565/XRGB8888/ARGB8888 BLIT | PE10 CLEAR, tiled/rotated/scaled/alpha/format-converting draws, extra inline data, overlapping blits, virtual pixel buffers, all 3D drawing |
| IPU1 diagnostic | Channel23 CPMEM, explicit IDMAC-enable + buffer-ready trigger, RGB32/RGB565, stride, separately selected buffer0/1, QEMU console pixels | Original CMU register matching, DI/DC/DMFC, vblank/EOF IRQs, automatic current-buffer switching, clock/reset/migration fidelity |

VG STATE's address is a **word** address; generic 2D register addresses in the
helper are byte offsets. VG trigger0x500/0x504 is different from the generic
FE0x654/0x658 interface. The VG legacy table has8192 entries; generic FE has
524288. Page-table edits are visible immediately; no hardware TLB is claimed.

RESTART's encoding is known, but its Begin target points at the Begin marker
itself and its count includes the remainder of the buffer, including the
static tail. Treating it as FETCH would create a false self-loop. The
interpreter stops without completion instead of guessing replay semantics.
The opt-in `cmu-gpu-vg-control-probe` exposes bit28 only to select the partially
implemented FE2.0 path; it is **not a complete implementation of that feature**
and must not become a default advertised capability.

2D prevalidates every destination and reads all sources before committing any
pixel. The QEMU adapter pins writable DRAM references under the BQL. It rejects
virtual pixel buffers before access, so unhandled MMU aliases cannot silently
corrupt an overlapping BLIT. Command buffers themselves can use the legacy MMU.
The 65536-pixel command bound and VG stack depth8 are implementation limits.
These are CPU interpreters, with no GPU shaders or physical timing model.

The IPU decoder's field layout comes from
[Linux v4.19 IPUv3 CPMEM](https://github.com/torvalds/linux/blob/v4.19/drivers/gpu/ipu-v3/ipu-cpmem.c),
and its diagnostic register offsets from
[IPUv3 common definitions](https://github.com/torvalds/linux/blob/v4.19/drivers/gpu/ipu-v3/ipu-prv.h).
This source has not yet been matched to the original CMU kernel. The
ready-triggered adapter consumes a bit only after a complete supported frame
has been read. Unsupported formats and DMA faults preserve the previous frame
and the pending bit. This is not an IPU hardware scheduling implementation.

2D field/command references are
[Etnaviv state_2d.xml](https://github.com/etnaviv/etna_viv/blob/master/rnndb/state_2d.xml)
and [cmdstream.xml](https://github.com/etnaviv/etna_viv/blob/master/rnndb/cmdstream.xml).
Original `libGAL-wl.so` (SHA256
`bd293e649a4fd093f8c5244e7c31cd0fa3e694203a2b2128c3021900ddf585a3`)
emits DRAW header0x20000100 at `.text+0x6bde4..0x6bdf0` and packs the exclusive
rectangle bounds at `.text+0x6bdf8..0x6be14`; this is static emitter evidence,
not a captured original userspace draw workload.

## Reproduce

Build the pinned QEMU with `scripts/build-qemu.sh`. Pixman is explicitly
enabled for a real graphical console and QMP screenshot readback; no firmware
is needed for the checks below. Numbered patches0009..0012 and shared model
headers are installed by the guarded patch installer.

```sh
python3 scripts/check-graphics.py --out runs/graphics-host.json
python3 scripts/check-vg-control.py \
  --qemu local/qemu-build/qemu-system-arm --out runs/vg-control
python3 scripts/check-ipu-scanout.py --with-2d \
  --qemu local/qemu-build/qemu-system-arm --out runs/draw-ipu
```

Checks passed: five strict C11 host suites with ASan/UBSan;12 VG QEMU checks;
12 combined 2D/IPU QEMU checks;17 tracer/preparer/analyzer unit tests; existing
sensor/CAAM/VIP/default-GPU checks. The QEMU tests supply only a synthetic ARM
branch loop to advance timers, never firmware. Pixel assertions use literal
expected colors, including stride padding and buffer changes. Late draw
faults and unsupported modes produce neither writes nor a later event.

Pinned QEMU's PPM writer includes Pixman row padding for widths not divisible
by4. The checker retains the raw `.qemu.ppm` file and separately writes a
canonical `.ppm` after removing that documented row padding. Exact RGB pixel
assertions operate on the canonical bytes.

For the original kernel, first prepare the checked diagnostic initramfs using
[GALCORE-TRACE.md](GALCORE-TRACE.md), then add these options to its trace command:

```text
--synthetic-2d-model 0x320 --vg-control-probe
```

Both are required for the reported probe-success control. The 2D-draw and
IPU-scanout properties were **off** in that original-kernel run. Their direct
QEMU names are `cmu-gpu-2d-draw-probe` and `cmu-ipu-scanout-probe`, defaultfalse.
All added graphics diagnostics require fresh VM starts; migration and device
reset coverage remain incomplete.

Next work is to establish VG RESTART/tessellation semantics, translate pixel
buffers without alias ambiguity, match original IPU programming, and replay
real vendor userspace submissions with exact pixels. A successful probe does
not remove those requirements or establish full CMU boot.
