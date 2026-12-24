# Independent Traffic memory recorder under native pressure

Traffic Alert **1.3.10**, external commit `9b51563`, adds a bounded independent
recorder. Its release source is tested with the original ARM Opera/MMUI and
actual firmware BusyBox `fsync`. An isolated lab worker raises real anonymous
memory usage until the native gauge exceeds 90%, then releases it. No pressure
worker is included in the car kit.

**All 14 independent recorder checks pass. The complete MCU/system test still
fails** on the known reserved-SFR access. Successful recording is not evidence
of complete CMU emulation, physical flash durability or a physical reboot fix.

| Final observation | Result |
| --- | --- |
| Recorder samples | 39 |
| Native gauge maximum without cache | 91% |
| Lab allocation | 760 MiB anonymous blocks |
| Pressure / critical / normal recovery | Observed |
| Recorder maximum RSS | 1,924 KiB = 1.88 MiB |
| Recorder descriptors / threads | 4 / 1 |
| Final pending bytes / dropped records / write errors | 0 / 0 / 0 |
| Final targeted fsync / recorder stop | Successful / clean |
| Opera / daemon / MMUI survive | Yes |
| Browser JS errors | 0 (supported HTTP JSON feed selected) |
| Original MCU | Stops after 163,594,900 instructions at reserved 0x01DF |

[Independent checks](validation.json), [samples](samples.jsonl),
[process analysis](summary.json), [Traffic checks](traffic.json),
[link failure evidence](mcu-link.json), [exploratory cases](cases.json) and
[pinned reproduction inputs](reproduction.json) keep these boundaries separate.
The recorder source hash matches the exact release file staged in this final
guest. Its own role and process/start identity are observed throughout.

![Native gauge and recorder RSS during anonymous-memory pressure](pressure.png)

Without-cache pressure begins at uptime 120.36 s, the >90% alarm at 130.54 s,
then critical→pressure at 148.73 s and pressure→normal at 150.81 s. The final
checkpoint at 165.87 s reports successful sync and zero pending bytes. Large
Lua process PID 194/start 1415 is the declared lab allocator, not Traffic.
The early `start_audio.sh` exit is normal startup-helper completion; an exit
record alone is not a crash diagnosis. Role labels are heuristic and top RSS
processes are also recorded independently of recognized roles.

The recorder plus reaped helpers uses 3.58% of aggregate two-core guest CPU
capacity in this finite startup/pressure window. FD/tmp directory details are
sampled every 30 seconds normally, with pressure samples when already under
pressure. This is not a physical CMU performance benchmark or a quiet-drive
baseline. Earlier 1.3.5/1.3.9 memory results cannot be compared directly with
this deliberately different pressure workload.

## Reproduce

Use the [native Traffic guest](../../../docs/TRAFFIC-SYSTEM.md) and the same
kernel/initrd/MCU/Mesa dependencies. Supply the external Traffic checkout at
`9b51563a5869007d01ab7d9f506555383990dd05`, its real private map and QL13 route.
Prepare a fresh image:

```sh
python3 scripts/prepare-traffic-system.py \
  --base-image local/rootfs-metadata.ext2 \
  --traffic-root "$TRAFFIC_ROOT" --map "$SPEEDMAP" --route "$QL13_JSON" \
  --feed xhr-http --memory-recorder --memory-pressure \
  --out local/traffic-memory
```

Run with the existing 150-second native-service initrd, original MCU peer,
250,000,000 MCU instruction ceiling and sufficient host timeout. Native LDS,
TAU and physical CarPlay/audio are still not exercised. Both HTTP JSON and
pressure are explicit **lab** selections; the production widget's default
feed order is unchanged. The recorder writes into `/data_persist/speedmap`
inside the disposable guest. The helper disables/stops it cleanly before
export and restores the console log level afterward.

```sh
python3 scripts/analyze-memory-recorder.py \
  --run runs/traffic-memory --inputs local/traffic-memory/input.json \
  --analyzer "$TRAFFIC_ROOT/tools/analyze_memory.py" \
  --out runs/traffic-memory/recorder
MPLCONFIGDIR=/tmp/cmu-matplotlib python3 scripts/plot-memory-recorder.py \
  --samples runs/traffic-memory/recorder/memory.jsonl \
  --out runs/traffic-memory/recorder/pressure
```

The independent analyzer's exit 0 applies to its recorder checks. The generic
runner and Traffic analyzer still fail the incomplete MCU link. Keep the
MCU log and kernel ring: an exploratory UART frame was corrupted by repeated
SPI warning prints after the peer stopped. Temporarily suppressing console
warnings during encoded export fixes the transport framing; it does not alter
the ring buffer, return a fabricated SFR value or conceal MCU failure status.
Raw firmware/kernel logs and disposable images remain private. Two earlier
root-image copies were removed to reclaim workspace capacity; their private
stage inputs, logs and metadata remain available.

## Car collection and limitations

The external release includes persistent journals/previous-boot retention,
an incident anchor, bounded kernel snapshots, write-error/drop accounting,
an independent supervisor, USB copy-error checks and a freshness/fsync status
in the touch menu.
Eight controlled recorder tests and the installation/boot/restart, touch and
incident suites pass. Forced recorder kill and boot-ID retention tests use
real local fsync in a host fixture; they are not physical CMU power-cycle tests.

Native guest storage is a QEMU snapshot that is discarded after shutdown.
Guest fsync validates the firmware API path within that environment. It does
not demonstrate NAND/controller survival after power loss. Normal resets can
lose up to approximately 30 seconds of uncheckpointed samples, pressure can
rise between two-second samples, and the recorder itself can be killed. No
kernel OOM kill was observed in the sampled generic-guest counters. Physical
audio loss, SIGSEGV stacks, the reported vehicle reboot and original-kernel/
Vivante allocations remain unvalidated.
