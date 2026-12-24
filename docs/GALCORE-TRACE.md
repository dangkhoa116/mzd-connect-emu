# Original galcore failure tracing

The original driver's final `probe ... -22` hides its earlier status. A bounded
original-kernel trace now locates two separate startup barriers without changing
the module bytes, CPU return values, or firmware control flow:

| Scenario | Core 2D type | First localized failure | Final probe | insmod |
| --- | --- | --- | --- | --- |
| Default diagnostic model, identity zero | 1 | `gckGALDEVICE_Construct`: -1 after requiring type 2 | -22 | 0 |
| Explicit synthetic 2D model 0x320 | 2 | VG `RestartCommand`: -13 during command-info initialization | -22 | 0 |

These are new original-kernel observations, not an inference from the old boot
log. Each scenario was repeated. The default model is retained; 0x320 is only a
classification control, not a recovered physical-CMU identity or an implemented
GC320. Neither scenario binds a working GPU or renders pixels.

See [retained results](../results/2026-11-10/galcore-probe/README.md).

## What the tracer observes

`scripts/trace-galcore.py` boots the supplied original kernel in QEMU SABRE Lite
with one Cortex-A9 CPU, a legacy machine-ID shim, instruction-count timing and
the existing bounded FE diagnostic. A minimal augmented original initramfs
provides original BusyBox/JCI modules and explicit deferred-init/galcore helpers;
it needs no SD root image and launches no native GUI.

The GDB connection uses a private local Unix socket. At the kernel's
`do_one_initcall`, the tracer identifies the module init function, reads its
relocated platform-driver pointer and resolves the actual ARM BL to the device
constructor. It derives module section bases and verifies instruction hashes
before placing section-relative breakpoints. It records register statuses and
selected identity fields, removing/stepping/reinserting each breakpoint. It does
not issue GDB register/PC/memory writes or force successful firmware statuses.

The profile pins the original kernel and galcore hashes and individual trace
instructions. Before launching QEMU, the tracer also verifies the complete
embedded `emu-galcore.ko` payload against that same driver hash; selected
instruction fingerprints alone are not treated as whole-module identity.
A negative run with a wrong instruction fingerprint stopped with
zero events and an incomplete result. Use a separately verified profile for a
different firmware; do not reuse these offsets blindly.

## Reproduce with local firmware

Use Linux/WSL, Python 3, and the pinned patched QEMU build. Keep firmware and
generated images under ignored `local/`. All preparation/run output paths must
be fresh. No firmware installation script is executed on the host.

```sh
python3 scripts/unpack-boot.py "$CMU_FW_UP" --out local/gpu-boot
python3 scripts/prepare-galcore-trace.py \
  --firmware-root "$CMU_FIRMWARE_ROOT" \
  --initramfs local/gpu-boot/initramfs --out local/gpu-diagnostic
python3 scripts/trace-galcore.py \
  --qemu local/qemu-build/qemu-system-arm \
  --kernel local/gpu-boot/zImage --initrd local/gpu-diagnostic/initramfs.gz \
  --driver "$CMU_FIRMWARE_ROOT/lib/modules/3.0.35/kernel/drivers/mxc/gpu-viv/galcore.ko" \
  --profile config/galcore-4.6.9.9754.json --out runs/galcore-default
python3 scripts/analyze-galcore-trace.py runs/galcore-default/trace.json \
  --out runs/galcore-default/analysis.json
```

The preparer validates inputs before writing, preserves all original CPIO entries
byte-for-byte, and rejects existing output paths or colliding diagnostic names.
Its manifest records hashes, added files and the declared guest adaptations.

For the classification control, add `--synthetic-2d-model 0x320` to the trace
command and choose another run directory. This needs QEMU patch `0008`; its
`cmu-gpu-2d-model-probe` property defaults to zero. It changes only core 2D's
read-only model register. Revision/features, 3D/VG identity and completion IRQs
are not added. The synthetic input is retained in every report.

The tracer's exit 0 means the trace reached the original probe return and the
guest's actual insmod exit marker. Read `driver_probe_status` independently.
`insmod_exit_code: 0` does not mean the platform probe succeeded. The analyzer
does not classify an isolated -22, incomplete trace, duplicate return, or a run
that claims status overrides as a proven root cause.

## Historical next barrier: VG restart support

The [11 November implementation](GRAPHICS-CONTROL.md) adds a separate opt-in
partial VG FE2.0 interpreter, legacy MMU, bounded 2D and diagnostic IPU pixels.
With `--synthetic-2d-model 0x320 --vg-control-probe`, the original driver now
returns probe0. Runtime evidence exposed a later EVENT30 PowerStall wait;
delivering that real interrupt lets the original waiter continue. RESTART
execution and the full advertised feature remain incomplete, so bit28 is
exposed only in the explicitly named partial diagnostic mode. The default
and synthetic2D-only failures below remain intact controls.

In the synthetic-2D run, original VG hardware and interrupt constructors return
0. `gckVGCOMMAND_InitializeInfo` then calls `gckVGCOMMAND_RestartCommand` even for
a command-size query. Its command support field is zero; the original conditional
instruction returns -13, propagated through InitializeInfo, VGCOMMAND, VGKERNEL,
GALDEVICE and finally flattened to -22 by `gpu_probe`.

Static inspection relates this field to VG hardware features at MMIO offset
0x1c bit 28. This does not justify enabling that feature: the bounded FE does
not implement VG restart command execution, memory effects, synchronization or
completion. Implement and verify those semantics before advertising support.
Physical chip identity/revision/features, GPU MMU, drawing and IPU remain open.

## Checks

```sh
python3 -m unittest discover -s tests -p 'test_*galcore*.py' -v
python3 scripts/check-device-models.py --qemu local/qemu-build/qemu-system-arm \
  --check-gpu-reset --check-vip --out runs/gpu-default-qtest.json
python3 scripts/check-device-models.py --qemu local/qemu-build/qemu-system-arm \
  --check-gpu-reset --check-vip --gpu-2d-model 0x320 \
  --out runs/gpu-synthetic-qtest.json
```

The 17 firmware-free checks cover protocol/address decoding, conservative result
classification, complete embedded-module identity, CPIO preservation, malformed/colliding inputs and output
retention. Both qtest modes pass read-only/per-core identity and absent-feature/
completion checks. They do not establish graphics execution or vehicle timing.

The patch installer accepts LF-normalized text from Windows checkouts while
still rejecting unknown source/header edits and requiring the pinned upstream
commit. Raw firmware, initramfs files and serial logs remain local; only sanitized
measurements and fingerprints are retained in Git.
