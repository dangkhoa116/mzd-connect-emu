# Traffic Alert 1.5.2 G01 TouchTune reference

This reference describes the supplied
`mzd-traffic-alert-1.5.2-G01-touch-20261111.zip`, SHA-256
`84b6b53af6311fea6e7d571190d9c2894961bd133c22d89065e2479d2b1a7edd`.
Do not assume another version has the same menu or preservation rules.
The source is private; paths below are archive-relative.

The [initial native installation](../../../results/2026-11-12/usb-install/)
shows actual dialogs, installed files and app opening after an explicit
stop/start. That initial run did not establish automatic reboot.

## Actions and expected state

| Action | Supplied route and expected behavior |
| --- | --- |
| Open | Original update validation starts shared `USB: Traffic Alert` launcher; select CAI DAT to open `other-touch.sh` |
| Install/reinstall | Inner CAI DAT runs `speedmap-install.sh --yes`; refreshes code/runtime/HMI, reuses one hook and refreshes its marked loader |
| Remove | Inner THEM opens More, then GO BO runs normal rollback and GPS rollback; no extra remove confirmation |
| Successful restart | `other-touch.sh` calls original `com.jci.blmsystem.Interface.SafeReboot`; plain reboot is its failure fallback |

Normal removal sets `disabled`, stops app services, removes map/voice and its
loader/hook. It keeps settings, credentials, application code and backups.
It is not purge. Check the resulting bytes instead of trusting return status:
some shared-loader failures do not reliably propagate through rollback.

This ZIP has no `speedmap.bin`. Reinstall therefore preserves an existing map,
but contains `update.cfg`: supplied BASE/AUTH fields can replace stored ones,
and the installer deletes that config from the writable USB overlay. Do not
assert arbitrary credentials are unchanged or expose their values in evidence.

## Settings and daemon

The canonical preference file is `/data_persist/speedmap/cfg`, echoed by fresh
`/tmp/speedmap/data.json`. The writer/daemon also generates `cfg.js`, but this
exact ZIP's HMI adopts the JSON feed rather than a startup `cfg.js` consumer.
Change `layout` between
`halo`/`full` through the UI and compare file/daemon/UI before and after reset
and reinstall. `speedmap.cfg` localStorage is not the durable proof.

The mapless daemon remains alive, emits advancing `seq`, `nodb:true`,
`ver:"1.5.2"` and current `cfg`. This is healthy mapless startup, not proof
of GPS, matching roads, warnings or WiFi/OTA.

## Static reset provenance

Original SYSTEM service SHA-256:
`3c89ca853adbb8ecfa3fe539fb3a72c478c3ca8ba02f4db010aaf040bda9c40e`.
Original init SHA-256:
`2597a696f7ffae48c53a2252036309f2ea3125f7c5fb2f22a588964c8cea2ecc`.

ELF virtual addresses: SafeReboot `0x9da68` calls StartBoardReset(0,1,0)
at `0x9dcc0`. The reset thread reaches BoardReset(1) at `0x12a9c8` after
saving/stopping services and syncing. BoardReset toggles Reset VIP and calls
`kill(1,15)` at `0x10033c`. Original init handles SIGTERM and calls
`reboot(0x01234567)` at `0xb03c`. A shell PID1 with default signal handling
does not implement that contract. The opt-in generic-kernel adapter supplies
this reset action; it does not emulate original MCU reset circuitry.

## Payload identity checks

| Installed file under `/data_persist/speedmap` | Kit member | SHA-256 |
| --- | --- | --- |
| `hmi/speedmap.js` | `speedmap-kit/hmi/speedmap.js` | `a19c8a689350e8541d3a9443dbf20b30943e5badd0eabc42c8633e20bd5948f9` |
| `speedmapd.lua` | `speedmap-kit/daemon/speedmapd.lua` | `7b960b1d6c8880758bd60b8423fec077731cab719905c581977e89630d040ae5` |
| `speedmap-boot.sh` | `speedmap-kit/install/speedmap-boot.sh` | `f1ce1394882637637b2ed0d937e787a3bd201ef71af001e345dcf3583ae1f671` |

Check `/jci/scripts/stage_wifi.sh` stays executable (0755) with one app hook,
and `/data/integration/developer_mode_GuiConfig.js` has one marked
`speedmap-loader` block. After normal removal, require their absence while
unrelated content and modes are preserved.
