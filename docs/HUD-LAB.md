# Native HUD lab

This opt-in path receives the original firmware's serialized HUD output at the
synthetic VIP peer. It runs the supplied ARM OEM client, navigation VBS module
and VIM. The host renders a modeled receiver as a separate 720×180 preview;
those pixels are not the HUD ECU's glyph atlas or physical projection.

## Preparation and control

Add `--lab-hud --lab-vehicle --vehicle-services --agent-control --agent-virtio`
to the normal [software-system build](SOFTWARE-SYSTEM.md), with a fresh output
directory. The builder hash-checks navigation/VIM/client-library inputs and
records `lab_hud_prepared`. Keep existing graphics/kernel and USB/reboot options
for the workload. No guest Python, browser mock or public network is needed.
If the profile also has `--lab-network`, start its explicit loopback fixture;
do not boot that network-prepared profile without its selected fixture link.

Wait for the agent **and original `jciVBS` / `jciMMUI` STARTED events** before
probing. Agent-ready alone occurs while services are still starting. An early
OEM callback of zero did not establish forwarding in the initial control run;
the probe now requires the observed accepted setter result 100.

| Native MCP tool | Meaning |
| --- | --- |
| `native_hud_device(present=true/false)` | Queue the synthetic equipment input; verify with the OEM getter separately |
| `native_hud_settings(setting="status"/"display"/"navigation", enabled=true/false)` | Original display and Navigation settings/readback; see the settings profile below |
| `native_hud_probe(case="status")` | Original `GetHUDStatus` callback, including zero when absent |
| `native_hud_probe(case="right/left/long/unicode/roundabout/sign/clear/mismatch")` | Whitelisted synthetic ARM client through original OEM libraries |
| `native_hud_probe(case="invalid_sync")` | Negative case: road sync 8 must fail the OEM callback; an MCP error is expected |
| `native_hud_status()` | Fresh bounded wire snapshot and modeled receiver state |
| `native_hud_events(since=0, limit=64)` | Receiver events with generation/cursor and lost-history reporting |
| `native_hud_screenshot(view="hud"/"combined")` | Variant-selected mono/color HUD presentation, or CMU framebuffer plus HUD; absent/off/clear/no-data is black |

Use `native_wait(condition="hud_guidance")` for a complete pair and inspect
its fields. For a particular probe, compare the requested sync/icon to actual
output; waiting for any guidance can match an older pair. `native_collect`
includes current HUD state and retains private raw wire evidence.
Read `native://hud` for this guide through the running MCP server.

The USB test driver's fallback operations are `hud_device`, `hud_probe`,
`hud_status`, `hud_events` and `hud_frame`, using the same NativeSession methods.
For example, after original services start:

```json
{"op":"hud_device","present":true}
{"op":"hud_probe","case":"status"}
{"op":"hud_probe","case":"right"}
{"op":"hud_status"}
{"op":"hud_frame"}
```

These are supported operations, not a fixed-delay success recipe. Equipment
input and guidance both travel asynchronously; poll for actual getter/output
changes. Equipment selection is explicit per boot, not physical detection.

### Original navigation settings

Add `--lab-hud-settings --usb-services` to the HUD build to select original
`jcinavi`, LDS, Time/BLMTime and the stock `stage_2`, `stage_3`, `stage_navi`
dependency chain. The original optional, non-autorun NNG connection is kept;
an NNG process or ready event is not fabricated. This profile excludes
`--lab-location-epoch`, whose synthetic LDS/time service would conflict with
the original services. Additional firmware inputs are hash-checked against
`config/lab-hud-settings-inputs.json`.

Wait for original `jcinavi` **STARTED**, then use:

```json
{"op":"hud_settings"}
{"op":"hud_settings","setting":"variant","value":2}
{"op":"hud_settings","setting":"display","enabled":false}
{"op":"hud_settings","setting":"navigation","enabled":true}
```

The Native MCP equivalent is `native_hud_settings` with the same arguments.
The original UIA uses **navi2IHU setting 0** for display: **0 ON, 1 OFF**.
Navigation uses the separate original settings key
`com/jci/blm/settings / HUD / NavigationSignal`: **1 ON, 2 OFF**. It is not
navi setting 5 (brightness), nor the color-HUD `CHudNavigation` key. The
contract is pinned in `config/hud-oem-contract.json`; the firmware test reads
the actual original ARM call sites independently of the helper's command
double. Navigation uses the original `libjcisettings_client.so` lifecycle:
`BLM_SETTINGS_Client_ExtConnect`, `SETTINGS_Client_ExtGet/ExtSet_NavigationSignal`
callbacks, then `BLM_SETTINGS_Client_ExtDisconnect`. Get callbacks carry the
value; their argument is not an output pointer. At cold boot, the original Settings
queue continues after service STARTED; the helper waits up to 20 seconds for
connection completion. No fake cache or host boolean replaces the original
client path. Native probe IPC is bounded by a 35-second alarm.

**Correction:** commit `867b14e` mislabeled native fields 4/5. Its successful
numerical readbacks did not establish the two GUI switches. The historical
sign-only packet evidence is separate and remains valid.

Both raw getter values, seven native raw settings, normalized `enabled`,
`installed` and `control_allowed` are returned. Display 0 means ON; it must
not be treated as unknown. A write must read back its requested value;
accepted method dispatch alone does not pass.
Readback establishes the original service's setting state, not physical HEC
application. The synthetic full equipment record can leave control-allowed
at 0; no host override changes that result to true.

Additional settings accept `value`, with the original UI slider conversion:
height -13..13 (native 1, `14-value`), brightness mode 0 AUTO / 1 MANUAL
(native 2), calibration -2..2 (native 3, `value+2`), brightness -20..20
(native 5, `value+20`), and rotation -3..3 (native 6, `value+3`). `reset` calls
the original native reset method and reads the resulting values; it does not
silently manufacture reset values or reset the separate Navigation key.
Readback verifies the service's state. Height/rotation requests without HEC
feedback remain unconfirmed errors rather than successful control writes.
Optical positioning/brightness need physical calibration; they are not
invented as ECU measurements.

Reproduce the original ARM/MCP check with a fresh evidence directory:

```sh
CMU_NATIVE_CONFIG=/private/hud-settings-guest/guest.json \
python scripts/check-native-hud-settings.py --out /private/hud-settings-check
```

It verifies original service readiness, both equipment getters, OFF/ON
transitions and a fresh clear-to-sign-only VBS/VIM pair plus screenshot.
Add `--full --reboot` for the six-case navigation-layer presentation matrix,
distance-only/text-only updates, partial-pair expiry, glyphs, control setters
and firmware reboot. This is a synthetic ARM probe matrix, independent of
the owner's Traffic A–F request. See [functional scope](HUD-STOCK.vi.md).
This synthetic client check does not exercise an installed Traffic release
or establish Traffic's A–F settings gating.

`native_hud_device` uses VIP application ID `0x124`, a 16-byte payload with
selector byte 1, a reserved byte, and the display-control record. Payload byte
9 supplies HUD equipment status. All sibling fields are explicitly zero; this
is a full lab record, not preservation of unknown vehicle settings. Original
CAN-module `HEC_DispControl_Group` expands that field to the navigation
consumer's `HUDEquipStat`; the original getter is the readback boundary.
These IDs are **not physical CAN identifiers**.

## Output contract

Only new checksum-accepted VIP output with ID `0x145` and HUD prefixes is
retained. Protocol retransmissions do not create extra receiver updates.

| Prefix / size | Observed OEM serialization |
| --- | --- |
| `DE 5E`, 10 bytes | icon low byte, distance LE u16, distance-unit byte, speed-limit LE u16, speed-unit byte, sync byte |
| `DE 5F`, 14 bytes | `(text_units << 3) | page`, sync byte, five UTF-16LE units per page |

The navigation module limits text to 21 UTF-16 units, with termination/padding
visible on the wire. The ASCII long-name control yielded `Duong Nguyen Van
Linh`. The receiver requires matching sync, ordered pages and a 2-second
message-gap bound. This pairing/expiry policy is modeled; it is not recovered
ECU firmware. A bad pair leaves the previous complete guidance visible and
increments diagnostics. Losing wire history invalidates pairing/current state
until another complete pair arrives.

Wire values are preserved under `guidance.wire`. Schema 2 carries an explicit
`distance_encoding="display"` and profile `cmu150-vn-sender-tenths`: raw 1500
means preview 150 m and raw 15/unit 3 means 1.5 km for that sender profile.
The OEM setter forwards these raw integers; this does not independently prove
physical ECU scaling or speed-unit enums for another market. Keep the speed
unit even when the renderer displays only the roundel.

Unknown icons render a diagnostic box instead of becoming a straight arrow.
Icon **0** is the absence of a maneuver glyph, not an unconditional HUD wipe.
A sign-only pair retains its speed-limit roundel and text; a record is clear
only when icon, distance, speed limit and visible text are all empty. The
`sign` probe sends icon 0, distance 0/unit 1, limit 60/unit 1, text
`EMU SIGN ONLY` and matching sync 5. Host receiver/render/ABI-double tests
cover this case; the original-service validator also checks forwarding from
a freshly prepared settings guest. The separate Traffic settings/equipment
matrix still requires its actual sender build. A previously built guest does
not gain the new probe from updating host Python alone.
Roundabout sectors use the related sender's 37..48 / 49..60 mapping; their
geometry remains a host preview. Long text is clipped to its reserved region.
Firmware font behavior and an app's own Unicode normalization are separate.

## Lifecycle and bounded state

The peer rewrites one atomic snapshot containing at most 128 packets. The
receiver retains at most 128 events. MCP screenshots overwrite `hud-latest.png`;
the validator explicitly copies selected frames for review. Raw session logs
remain ordinary private diagnostic artifacts.
The offline renderer stops at `--max-frames` (default/maximum 128), reports
that remaining input was not consumed, and retains PIL frames only for a
requested contact sheet. Use a fresh output directory for each export; this
limit does not remove files left by previous invocations.

Generation includes native session and kernel boot identity. After a firmware
reboot, the old guidance is not returned as new output. A cursor ahead of the
new generation returns `cursor_reset_required: true` and `next_cursor: 0`.
Check generation whenever resuming an event stream. During reboot, status may
temporarily fail while the old agent disappears; only QMP RESET plus a new
boot identity establishes reboot, not such a failure.

```sh
python -m unittest discover -s tests -p 'test_hud*.py' -v
python -m unittest discover -s tests -p 'test_native*.py' -v
python scripts/check-native-mcp.py --protocol-only
python scripts/check-native-hud.py --lab-fixture /private/fixture --reboot
python scripts/check-native-hud.py --lab-fixture /private/fixture \
  --reboot --soak-seconds 1800
```

Omit `--lab-fixture` for a profile built without network instrumentation. Select
the actual prepared profile through `CMU_NATIVE_CONFIG`, with private
`CMU_NATIVE_RUNS`. Reports contain private road strings and paths: review and
sanitize before publication. Unit tests and socket doubles are separate from
the original ARM/MCP validation.

## Application and hardware boundary

Any installed add-on using the original VBS HUD setters can feed this receiver.
The probe itself is an explicit synthetic client, not the installed VIETNAV
or Traffic app. USB installation, preload/library liveness and app-input replay
need their own evidence. An image of Traffic on the CMU is not HUD output.

The tested minimal guest does not select `jciCARPLAY` and its dependency chain.
A CP kit can install successfully and change the real `/jci/sm/sm.conf`, while
the guest still boots its prepared `/tmp/sm-minimal.conf`. The installer warns
that it cannot restart `jciCARPLAY`. This is not evidence of a loaded bridge
or an iPhone route. A future CarPlay runtime profile must preserve the original
dependencies: `carplayd`/mDNS, device manager/MFi, resource manager/stage 3,
phone app/`stage_bt`/`bds`, settings, VBS and system. Loading the bridge in an
unrelated process or skipping failed dependencies would not establish that path.

For stopped disks, `native_installed_audit(kit="/private/KIT.zip",
spec="vietnav_cp")` checks the CP library, version/equipment records, preload
markers and selected shared Traffic files under the state lock. The tested
0.9.2 rollback deliberately retains payload files and WCP `reset_board`; removal
means disabling its preload, not returning the entire filesystem byte-for-byte.
See the [2026-11-13 evidence](../results/2026-11-13/native-hud/) for checked
installation, removal, reboot and functional/soak boundaries.

Full AA/GAL, CarPlay/iAP2 and BLE controller/phone emulation are separate input
workflows. So are physical CAN, calibrated brightness/day-night, ECU fonts,
deep sleep and projection geometry. Do not infer them from a rendered strip.

**Icon 0 with a limit or text (`sign_only`).** A sender that has no turn to
show (Traffic Alert's speed-limit and camera line) sends icon 0 with a speed
limit and a text line. The receiver keeps `clear` as the wire fact (icon 0)
and adds `sign_only` when a limit or non-blank text came with it; the preview
then draws the roundel, the text and the distance (when non-zero) with no
arrow. Icon 0 with neither stays an empty strip. How the HUD ECU itself lays
out icon 0 with a limit is not known: this preview shows what was requested,
not what the glass shows.
