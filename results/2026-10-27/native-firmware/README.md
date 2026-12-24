# Supplied 74.00.333A firmware tested through native MCP

The supplied Google Drive update contains `cmu150_ADR_74.00.333A_mass.up`.
Its original ARM Opera and native services now boot in QEMU and accept input
through the repository's MCP server. The screenshots below are actual Winston
framebuffer captures. The Chromium HMI lab was not used.

![Native HomeScreen, with Communication selected](home.png)

## Observed results

| Observation | Evidence |
|---|---|
| Native Home icons, text and clock render | [Home](home.png) |
| Original startup disclaimer renders | [Disclaimer](disclaimer.png) |
| Commander changes Home focus to Navigation | [Navigation selected](navigation-selected.png) |
| Enter starts the Navigation loading screen | [Loading Navigation](navigation-loading.png); map readiness was not reached/verified |
| Enter on Communication opens the phone connection dialog | [Phone connection](phone-connect.png) |
| A subsequent capture shows the native Bluetooth Settings menu | [Bluetooth Settings](bluetooth-settings.png); no physical pairing tested |
| Opera, SM and compositor remain alive; 14 service states report STARTED | [Sanitized observations](validation.json) |

Two independent MCP sessions were inspected. Their sequences were `cw cw enter
back` and `enter cw cw enter back`, with a 12-second settle and 3-second waits
before post-input captures. The second session already showed Communication at
that point, so its first Enter opened the phone dialog. Fixed timing is not a
guaranteed route: startup/disclaimer state varies and some application changes
finish after a subsequent key. In particular, the final Bluetooth screenshot
does not prove that Back returned to Home. Agents should inspect each image
before choosing the next action.

At final collection, the second guest reported Opera RSS 128156 KiB, compositor
RSS 12988 KiB, SM RSS 7752 KiB and MemAvailable 876496 KiB of MemTotal 1032604 KiB.
These are single guest observations, not a performance benchmark. Its QEMU exit
code was 0 after an explicit stop; it was not an unattended completed boot test.
The MCP transport leaves `home_screen_verified` false; the separate visual
review in validation.json records the inspected Home image.

## Reproduction

Follow [native MCP setup](../../../docs/NATIVE-MCP.md) and
[software-system preparation](../../../docs/SOFTWARE-SYSTEM.md). This run used:

- Original `linux1/e0000000001.dat.gz` and `rootfs1/e0000000001.dat.gz` members
  from the update, retrieved by HTTP Range with their ZIP CRCs checked. The full
  outer update ZIP was not downloaded or verified. No update installer ran.
- One gzip layer removed from the rootfs payload to obtain `rootfs.tar.gz`;
  a safely extracted staging tree and an offline ext2 image. The archive's
  154 absolute symlink targets were represented as relative links on the host
  and restored to their original targets inside the offline image. Original
  uid/gid/mode were restored with `scripts/restore-image-metadata.py`.
- `scripts/unpack-boot.py` and `scripts/prepare-sd.py` for the base initramfs and
  root disk; the original kernel was extracted for those inputs but not booted
  in this software-system experiment.
- Pinned Linux 6.1.176, the repository 2 GiB userspace configuration, matching
  sound modules with `CONFIG_SND_PCM_TIMER=y`, and ARM Mesa/GLVND including
  `libegl1`. Kernel/config/original executable hashes are in validation.json.
- `scripts/prepare-software-system.py --vehicle-services --intro-race-fix
  --agent-control --guest-seconds 600` with the pinned external inputs and a
  fresh Mesa image. The intro fix is an explicit hash-checked disposable library
  patch. The VIP peer is synthetic; the original M16C MCU was not used here.
  No TAU timeout override was selected.

With `CMU_NATIVE_CONFIG` pointing at the generated `guest.json`:

```sh
python scripts/check-native-mcp.py --native --boot-seconds 180 \
  --settle-seconds 12 --keys enter cw cw enter back
```

The validator saves images after every key and attempts diagnostic collection
on failure. Inspect the captures rather than treating successful event writes
as a UI assertion. Raw logs, full images and firmware remain ignored under
`runs/` and `local/`; only selected screenshots and sanitized observations are
committed here.

## Failures fixed and remaining limits

Initial runs had a native Opera exit 139 and ALSA timer errors. The ARM runtime
had `libegl-mesa0` but lacked the `libegl1` front-end, allowing fallback to the
firmware EGL library. The selected kernel modules also lacked PCM timer support.
Both were corrected for the successful profile; they were not independently
varied to establish isolated causality. Preparation now checks EGL/GLES
libraries and the kernel build requires PCM timer support. Agent-enabled runs
also report a premature Opera exit and expose bounded guest-component log
snapshots through `native_log(source="guest")` and `native_collect`.

This remains the generic-kernel, Mesa/software-rendered native-service subset.
Original-kernel UI boot, Vivante GPU, physical audio/Bluetooth/vehicle behavior
and working Navigation maps are unverified. Earlier protocol-only and empty-ARM
QMP evidence remains separately preserved in [native-mcp](../native-mcp/).
