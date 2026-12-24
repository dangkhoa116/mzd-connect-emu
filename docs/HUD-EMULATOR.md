# HUD display emulation

The [native HUD lab](HUD-LAB.md) now implements original VBS/VIM output
capture, a bounded modeled receiver, equipment-status controls and five MCP
tools. This page describes the separate D-Bus **request
preview** and offline renderer.

This renders the **content** of the Active Driving Display strip — the turn
arrow, distance with unit, road name and speed-limit roundel that
`com.jci.vbs.navi` would forward to the physical HUD ECU — from a JSONL
stream of guidance events. It answers the P2 request of the Vietnav kit
(`docs/emu-yeu-cau.md` in `mzd-vietnav-hud`): check maneuver data, long
Vietnamese road names and units as images, without a car.

What this is **not**: it does not emulate the HUD ECU glyph atlas, projection
optics or refresh timing, and it does not verify that the ECU accepted a
command. Arrows are drawn programmatically per icon code; distances keep the
caller's unit scaling.

## Pieces

| Path | Role |
| --- | --- |
| `scripts/hud-dbus-tap.py` | Runs inside a guest with the original services. Shells out to `dbus-monitor` (optional bus address as argv[1]), watches the D-Bus members `SetHUDDisplayMsgReq` on `com.jci.vbs.navi` (icon, distance, unit, limit, sync) and `SetHUD_Display_Msg2` on `com.jci.vbs.navi.tmc` (road, sync), merges the pair and writes guidance JSONL. |
| `scripts/hud-render.py` | Host-side renderer. Reads guidance JSONL, paints one PNG per event plus an optional contact sheet. |

Event shape:

```json
{"type":"guidance","icon":3,"distance":150,"unit":1,"road":"Quốc Lộ 13",
 "speed_limit":60,"sync":1,"clear":false,"ts":1792681105}
```

Icon codes are the integers the HUD ECU interprets (same numbering the
CarPlay bridge in `mzd-vietnav-hud` uses, recovered from firmware):
1 straight, 2 left, 3 right, 4/5 slight, 9/11 sharp, 10/13 u-turn,
14/15 fork, 16/17 merge, 7/30 off-ramp, 12/35/36 flag, 8/33/34 destination.
Legacy JSONL units: 1 m, 2 mi, 3 km, 4 yd, 5 ft. Legacy rendering keeps its
historical km/mi multiplier 0.1. Do not feed raw OEM wire values through that
legacy convention. The revised tap emits schema 2 with raw values under
`wire`, including speed unit/sync, plus an explicit sender-tenths display
profile; see [the output contract](HUD-LAB.md#output-contract).

## Usage

From a live guest (original D-Bus and vbs service running):

```sh
python3 scripts/hud-dbus-tap.py > hud-events.jsonl
python3 scripts/hud-render.py hud-events.jsonl --out out/hud --sheet
```

From a captured JSONL produced by any bridge (e.g. the Vietnav BLE emulator
pipeline, `hud_live_view`-style producers) — skip the tap:

```sh
python3 scripts/hud-render.py hud-events.jsonl --out out/hud --font /path/arial.ttf
```

`--font` is needed for Vietnamese road names unless DejaVuSans is available.
Pillow is already a repository requirement.
Each export stops at `--max-frames` (1..128, default 128) and reports when the
limit is reached; remaining input is not consumed. Use a fresh output directory.

## Verified / not verified

- Renderer verified on the host against real guidance events captured from
  VIETMAP LIVE 3.4.3 through the ESP32-C3 HUD emulator (2026-10-22):
  frames for straight, 90° right (`end_of_road/right`, matched from the
  app's own arrow asset at score 1.0000) and 90° left, with Vietnamese
  diacritics and km/m units. Visual acceptance re-run after each geometry
  fix.
- `hud-dbus-tap.py` wire facts are checked by
  `tests/test_hud_dbus_tap.py` against the introspection XML embedded in the
  original `jci/vbs/modules/libjcimod_navigation.so` (member names without the
  C-only `VBS_NAVI_` prefix, interfaces `com.jci.vbs.navi{,.tmc}`, path
  `/com/jci/vbs/navi`, signatures `(uqyqyy)` / `(sy)`) plus dbus-monitor
  rendering fixtures; that contract test needs a local firmware tree
  (`CMU_FIRMWARE_ROOT`, default the sibling `../../firmware/rootfs`) and
  skips without one. The text parser fails on unexpected shapes. It now
  emits a complete final pair before EOF/another message, isolates sources
  and sync, and retains a prior maneuver on a matching text refresh. A lone
  text update is diagnostic, not a clear. Parser fixtures are not a live
  `dbus-monitor` formatting guarantee; the native lab uses typed serialized
  VIM/VIP packets rather than depending on this text parser.
