#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Render the Active Driving Display strip from HUD guidance events.

Reads a JSONL stream of guidance events (one per line) and paints, for each
event, the image the head-up display glass would show: turn arrow, distance
with unit, road name and speed-limit roundel. Icon 0 with a speed limit or a
text line paints that sign and text with no arrow (a preview of the request:
the ECU's own icon-0 layout is not verified); icon 0 with neither, or a
`clear` event without them, paints an empty strip. This renders *what com.jci.vbs.navi was asked to display*; it is not
the HUD ECU's own glyph atlas or the physical projection geometry.

Event shape (producer: scripts/hud-dbus-tap.py inside a guest, or any bridge
that issues VBS_NAVI_SetHUDDisplayMsgReq / VBS_NAVI_TMC_SetHUD_Display_Msg2):

    {"type":"guidance","icon":3,"distance":150,"unit":1,"road":"Quốc Lộ 13",
     "speed_limit":0,"sync":1,"clear":false,"ts":1792681105}

Icon codes are the integers the HUD ECU interprets (recovered from firmware;
informal names below). Units: 1=meters, 2=miles, 3=km, 4=yards, 5=feet.

Usage:
    python3 scripts/hud-render.py events.jsonl --out out/hud
    python3 scripts/hud-dbus-tap.py | python3 scripts/hud-render.py - --out out/hud
Options: --font <ttf> for Vietnamese road names (any system font), --width,
--height, --sheet to also write a contact sheet of every frame.
"""
import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ICON_NAMES = {
    1: "straight", 2: "left", 3: "right", 4: "slight left", 5: "slight right",
    7: "off ramp right", 8: "destination", 9: "sharp right", 10: "u-turn right",
    11: "sharp left", 12: "flag", 13: "u-turn left", 14: "fork right",
    15: "fork left", 16: "merge left", 17: "merge right", 30: "off ramp left",
    33: "destination left", 34: "destination right", 35: "flag left",
    36: "flag right",
}
ICON_NAMES.update({code:'roundabout '+('RHT' if code<49 else 'LHT')+' '+str(code) for code in range(37,61)})
UNIT_LABELS = {1: "m", 2: "mi", 3: "km", 4: "yd", 5: "ft"}
UNIT_SCALE = {2: 0.1, 3: 0.1}  # value is in 100 m / 100 yd steps for km/mi


def load_font(path, size):
    if path:
        return ImageFont.truetype(path, size)
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default()


def text(draw, xy, s, font, fill=(255, 255, 255)):
    draw.text(xy, s, font=font, fill=fill)


def _head(draw, p, angle_deg, size, color):
    """Filled triangle at p pointing along angle_deg (0=right, 90=up)."""
    import math
    back = math.radians(angle_deg + 180)
    base = []
    for da in (-28, 28):
        base.append((p[0] + size * math.cos(back + math.radians(da)),
                     p[1] - size * math.sin(back + math.radians(da))))
    draw.polygon([base[0], p, base[1]], fill=color)


def _bend(draw, p, turn_deg, radius, width, color):
    """Arc starting at p heading UP, bending `turn_deg` (+left / -right).

    Returns (end_point, end_heading_deg).
    """
    import math
    # Circle center sits beside p so that p is on the circle and the tangent
    # there is vertical; +turn (left) puts the center to the left.
    c = (p[0] - radius * (1 if turn_deg>0 else -1), p[1])
    start = 180 if turn_deg < 0 else 0
    span = turn_deg
    steps = max(6, int(abs(span)) // 6)
    prev = None
    for i in range(steps + 1):
        ang = math.radians(start + span * i / steps)
        q = (c[0] + radius * math.cos(ang), c[1] - radius * math.sin(ang))
        if prev:
            draw.line([prev, q], fill=color, width=width)
        prev = q
    end_ang = start + span
    heading = end_ang + 90 * (1 if span > 0 else -1)
    return prev, heading


def arrow_path(draw, box, code, color, width, diagnostic=True):
    """Draw the maneuver glyph for `code` inside `box` (x0,y0,x1,y1)."""
    x0, y0, x1, y1 = box
    cx = (x0 + x1) // 2
    base = y1 - 4
    top = y0 + 10
    w = max(6, width)
    head_size = w * 2.4
    name = ICON_NAMES.get(code)
    if name is None:
        if diagnostic:
            draw.rectangle(box,outline=color,width=2)
            draw.text((x0+8,y0+8),f"? {code}",fill=color)
        return
    if name.startswith('roundabout'):
        import math
        # Sender's sector zero points down; subsequent sectors turn CCW.
        sector=(code-(37 if code<49 else 49));angle=math.radians(-90+sector*30)
        r=min(x1-x0,y1-y0)*.23;cy=(y0+y1)/2
        draw.ellipse((cx-r,cy-r,cx+r,cy+r),outline=color,width=max(3,w-2))
        # Indicate circulation separately from the selected exit sector.
        flow=(cx+r if code<49 else cx-r,cy)
        _head(draw,flow,90,head_size*.45,color)
        draw.line([(cx,base),(cx,cy+r)],fill=color,width=w)
        end=(cx+math.cos(angle)*r*1.9,cy-math.sin(angle)*r*1.9)
        draw.line([(cx+math.cos(angle)*r,cy-math.sin(angle)*r),end],fill=color,width=w)
        _head(draw,end,math.degrees(angle),head_size*.7,color)
        return
    left = "left" in name
    sgn = 1 if left else -1  # +left / -right

    def shaft(y_from, y_to):
        draw.line([(cx, y_from), (cx, y_to)], fill=color, width=w)

    if name == "straight":
        shaft(base, top)
        _head(draw, (cx, top), 90, head_size, color)
    elif name.startswith(("slight", "off ramp")):
        span = 45 if name.startswith("slight") else 55
        r = (base - top) // 2
        stem_to = base - r // 2 if name.startswith("off") else base - (base - top) // 3
        shaft(base, stem_to)
        p, h = _bend(draw, (cx, stem_to), sgn * span, r, w, color)
        _head(draw, p, h, head_size, color)
    elif name.startswith("u-turn"):
        r = min((x1-x0)*.18,(base-top)*.23)
        stem_to = top + r
        shaft(base, stem_to)
        p, h = _bend(draw, (cx, stem_to), sgn * 180, r, w, color)
        end=(p[0],min(base-8,p[1]+r*.8))
        draw.line([p,end],fill=color,width=w);p=end
        _head(draw, p, h, head_size, color)
    elif name.startswith(("sharp", "left", "right")) and "ramp" not in name:
        span = 110 if name.startswith("sharp") else 90
        r = (base - top) // 2
        if name.startswith('sharp'):r=min(r,(x1-x0)*.3)
        stem_to = base - r
        shaft(base, stem_to)
        p, h = _bend(draw, (cx, stem_to), sgn * span, r, w, color)
        _head(draw, p, h, head_size, color)
    elif name.startswith(("fork", "merge")):
        shaft(base, top + head_size)
        _head(draw, (cx, top + head_size), 90, head_size, color)
        import math
        rise = (base - top) // 3
        sx = cx - sgn * ((x1 - x0) // 3)
        sy = top + head_size + rise
        if name.startswith('merge'):
            draw.line([(sx,base-8),(cx,sy)],fill=color,width=max(4,w-2))
        else:
            origin=(cx,base-8)
            draw.line([origin,(sx,sy)],fill=color,width=max(4,w-2))
            ang=math.degrees(math.atan2(origin[1]-sy,sx-cx))
            _head(draw,(sx,sy),ang,head_size*.8,color)
    elif name.startswith("flag"):
        shaft(base, top)
        s2 = -1 if left else 1
        draw.polygon([(cx, top), (cx + s2 * 34, top + 13), (cx, top + 26)],
                     outline=color, width=3)
    elif name.startswith("destination"):
        r = 16
        cy = (top + base) // 2
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=color, width=max(4, w - 2))
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill=color)
    else:
        shaft(base, top)
        _head(draw, (cx, top), 90, head_size, color)


def render(event, width, height, fonts, theme='diagnostic'):
    if theme not in ('diagnostic','mono','color'):raise ValueError('Unknown HUD theme')
    mono=theme=='mono';stock=theme!='diagnostic'
    img = Image.new("RGB", (width, height), (0,0,0) if stock else (8, 10, 12))
    d = ImageDraw.Draw(img)
    icon = event.get("icon", 0)
    road = (event.get("road") or "").strip()
    limit = event.get("speed_limit") or 0
    if event.get("clear") or not (icon or event.get("distance") or road or limit):
        if not stock:text(d, (width // 2 - 40, height // 2 - 12), "—", fonts["big"])
        return img
    if icon:
        arrow_path(d, (16, 14, 16 + int(height * 0.72), 14 + int(height * 0.72)),
                   icon, (255,255,255) if stock else (120, 220, 255), max(7, height // 22),diagnostic=not stock)
    x = 16 + int(height * 0.72) + 22 if icon else 16
    dist = event.get("distance", 0)
    unit = event.get("unit", 1)
    shown = dist if event.get('distance_encoding')=='display' else dist * UNIT_SCALE.get(unit, 1)
    shown = int(shown) if shown == int(shown) else round(shown, 1)
    if icon or dist:
        text(d, (x, 22), f"{shown} {UNIT_LABELS.get(unit, '?')}", fonts["big"])
    if road:
        # Reserve the speed-limit area; preserve the sent text in the event.
        available=width-x-int(height*.38)-65
        display_road=road
        while display_road and d.textlength(display_road,font=fonts['small'])>available:
            display_road=display_road[:-1]
        if display_road!=road:display_road=display_road[:-1]+'…'
        text(d, (x, 22 + fonts["big"].size + 12), display_road, fonts["small"], (200, 200, 200))
    if limit:
        r = int(height * 0.19)
        cx, cy = width - r - 26, height // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255,255,255) if mono else (220, 30, 30))
        d.ellipse([cx - r + 7, cy - r + 7, cx + r - 7, cy + r - 7], fill=(0,0,0) if mono else (250, 250, 250))
        lf = fonts["limit"]
        tw = d.textlength(str(limit), font=lf)
        text(d, (cx - tw / 2, cy - lf.size * 0.65), str(limit), lf, (255,255,255) if mono else (10, 10, 10))
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("events", help="JSONL of guidance events; '-' for stdin")
    ap.add_argument("--out", default="out/hud", help="output directory")
    ap.add_argument("--font", help="TTF able to draw Vietnamese road names")
    ap.add_argument("--width", type=int, default=720)
    ap.add_argument("--height", type=int, default=180)
    ap.add_argument("--sheet", action="store_true", help="also write sheet.png")
    ap.add_argument('--theme',choices=('diagnostic','mono','color'),default='diagnostic')
    ap.add_argument("--max-frames", type=int, choices=range(1,129), default=128,
                    metavar="1..128", help="stop after this many rendered frames (default: 128)")
    args = ap.parse_args()

    fonts = {
        "big": load_font(args.font, int(args.height * 0.30)),
        "small": load_font(args.font, int(args.height * 0.16)),
        "limit": load_font(args.font, int(args.height * 0.17)),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    src = sys.stdin if args.events == "-" else open(args.events, encoding="utf-8")
    frames = []
    n = 0
    for i, line in enumerate(src):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            sys.exit(f"hud-render: bad JSON on line {i + 1}: {line[:80]}")
        if event.get("type") not in (None, "guidance"):
            continue
        img = render(event, args.width, args.height, fonts,theme=args.theme)
        name = f"{n:04d}_{'clear' if event.get('clear') else ('sign' if event.get('icon',0)==0 else ICON_NAMES.get(event.get('icon'), 'x'))}.png"
        n += 1
        img.save(out / name)
        if args.sheet:
            frames.append(img)
        if n >= args.max_frames:
            print(f"hud-render: frame_limit_reached={args.max_frames}; remaining input not consumed")
            break
    if args.sheet and frames:
        cols = 2
        rows = (len(frames) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * args.width, rows * args.height), (0, 0, 0))
        for j, f in enumerate(frames):
            sheet.paste(f, ((j % cols) * args.width, (j // cols) * args.height))
        sheet.save(out / "sheet.png")
    print(f"hud-render: {n} frame(s) -> {out}")


if __name__ == "__main__":
    main()
