"""Browser HMI lab: original HMI HTML/JS in Chromium with a synthetic MMUI.

This optional fast-test mode is separate from the repository's original ARM
Opera / native-MMUI paths. It does not execute the original Opera binary.

Set CMU_FIRMWARE_ROOT to an owner's firmware root, or extract only its HMI into
hmi_lab/rootfs with setup_gui.py. CMU_TPMS_ROOT optionally supplies an external
TPMS workload (hmi/ and install/tpms-loader.js). No TPMS application is bundled.
The synthetic receiver API works without that workload; UI alerts need it.

Run fake_mmui.py, then open /simulator/ for the workbench. Agent MCP sessions
allocate their own five ports via MZD_SIM_PORT_BASE. Original GUI and workload
files are adapted while serving and never edited on disk.
"""
import asyncio
import functools
import http.server
import json
import os
import re
import sys
import threading
import time
import urllib.parse

from websockets.asyncio.server import serve
from devtools import Workbench

from receiver import Decoder, frame

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get("CMU_FIRMWARE_ROOT", os.path.join(HERE, "rootfs")))
OVERLAY = os.path.join(HERE, "overlay")   # simulator-only files, served in front of rootfs
TPMS_ROOT = os.environ.get("CMU_TPMS_ROOT")
ADDONS = {"/data_persist/tpms/hmi/": os.path.join(TPMS_ROOT, "hmi")} if TPMS_ROOT else {}
LOADER = os.path.join(TPMS_ROOT, "install", "tpms-loader.js") if TPMS_ROOT else None
ADDONS_DIR = os.path.join(HERE, "addons")     # general apps/tweaks, see DEV.md
WORKBENCH = Workbench(HERE)
DEVJS = "/data/integration/developer_mode_GuiConfig.js"
STOCK = "--stock" in sys.argv
# --presto: serve every file byte-for-byte, with no Chromium fixups at all.
# The fixups below exist because Edge is not the car's browser; when the page is
# opened in a real Presto (Opera 12.18, the same engine family as the car's
# Opera 12.10 / Presto 2.12), applying them would test the wrong thing.
PRESTO = "--presto" in sys.argv
HOST = "127.0.0.1"
HTTP_PORT = 8800
CMD_PORT = 8766         # tpms-cmd.lua's port on the car
MMUI_PORT, DBAPI_PORT, APPSDK_PORT = 2700, 2766, 2800
# Agent sessions get five dedicated ports. Default interactive URLs stay the same.
PORT_BASE = int(os.environ.get("MZD_SIM_PORT_BASE", "0"))
if PORT_BASE:
    if not 1024 <= PORT_BASE <= 65531:
        raise ValueError("MZD_SIM_PORT_BASE must be in 1024..65531")
    HTTP_PORT, CMD_PORT, MMUI_PORT, DBAPI_PORT, APPSDK_PORT = range(PORT_BASE, PORT_BASE + 5)


# Opera 12 vs. modern browsers: small text fixes applied while serving, so the
# files in rootfs stay exactly as they are on the car. {url path: [(old, new)]}
COMPAT = {
    # Opera let you index an ArrayBuffer and read .length; Chrome/Edge don't, which
    # blanks every MMUI message. A Uint8Array has both.
    "/jci/gui/framework/js/Websockets.js": [
        ("return c.charCodeAt(0); } ))).buffer;", "return c.charCodeAt(0); } )));"),
    ],
}

# Opera 12 prefixed CSS/DOM names that Chromium only knows unprefixed. Applied to
# every .css and .js under /jci/gui while serving. Opera-only extras such as
# -o-text-overflow are left alone; Chromium ignores them the way Opera ignored
# properties it didn't know.
PREFIX_RULES = [
    (re.compile(r"@-o-keyframes"), "@keyframes"),
    (re.compile(r"-o-(transform|transition|animation|linear-gradient|radial-gradient|user-select)"), r"\1"),
    (re.compile(r"\.style\.OTransformOrigin\b"), ".style.transformOrigin"),
    (re.compile(r"\.style\.OTransform\b"), ".style.transform"),
    (re.compile(r"\.style\.OTransition\b"), ".style.transition"),
]

# What MMUI tells the GUI at boot about the audio sources we simulate: the
# Entertainment list's items start disabled until StatusMenu marks them
# Available (fmradio's Tune screens also key off it).
SOURCE_AVAILABLE = [
    {"msgType": "msg", "uiaId": "system", "msgId": "StatusMenu",
     "params": {"payload": {"statusMenu": {"appName": "fmradio", "appStatus": "Available"}}}},
    {"msgType": "msg", "uiaId": "system", "msgId": "StatusMenu",
     "params": {"payload": {"statusMenu": {"appName": "btaudio", "appStatus": "Available"}}}},
]


# Messages that carry a trailing sequence byte (see Websockets.js _isTargetMsg).
SEQ_TYPES = ("ctxtChg", "focusStack", "transition")


def play_beep():
    """Do on the PC what the audio system does on the car: play the beep the
    screen asked for. --mute turns the sound off (the count at /api/beeps
    keeps working either way). Simulator-side only, by construction."""
    if "--mute" in sys.argv:
        return

    def _beep():
        try:
            import winsound
            winsound.MessageBeep()
        except Exception:
            pass                      # not Windows / no sound: count still works

    threading.Thread(target=_beep, daemon=True).start()


# What MMUI sends when an iPhone's CarPlay session is available: the CarPlay
# button appears in the home screen's status bar.
CARPLAY_VISIBLE = {"msgType": "msg", "uiaId": "system", "msgId": "StatusMenuVisibleCarPlay",
                   "params": {"payload": {"appName": "carplay", "state": "Visible",
                                          "deviceName": "iPhone"}}}


# Events from the GUI that the fake MMUI answers with a screen change.
NAV = {
    "SelectApplications":  ("system", "Applications"),
    "SelectCommunication": ("system", "Communication"),
    "SelectEntertainment": ("system", "Entertainment"),
    "SelectSettings":      ("syssettings", "DisplayTab"),
}

# Events that need a part of the car the simulator doesn't have. The GUI gets a
# short on-screen note instead of silence (see the overlay's SIMTOAST handler).
NOT_SIMULATED = {
    "SelectCarPlay":     "Apple CarPlay: the iPhone's video comes from carplayd, which only runs on the car.",
    "SelectCarPlayWifi": "Apple CarPlay: the iPhone's video comes from carplayd, which only runs on the car.",
    "SelectNavigation":  "Navigation runs as a native program on the car.",
}

# GUI events that need no answer.
IGNORED = {"Global.InitGui", "Global.GetStartupSettings", "Global.GoLeft", "Global.MenuUp",
           "InitializeGuiComplete", "PlayAudioBeep",
           "DisplayOffNotificationEvent"}   # sent with every SBN: wake the screen if it is off


class FakeTpms:
    """The receiver as the daemon would see it, decoded by tpms/decoder.py."""
    DEMO = ["55 AA 97 23 12 20 4B 00",     # limits 1.8-3.2 bar, 75 C
            "55 AA 00 11 16 16 16 16",     # 2.2 bar all round, no alarm
            "55 AA 77 88 19 1A 1C 1B",     # 25 26 28 27 C (the app screenshot)
            "55 AA F9 AC 64 64 64 64"]     # batteries (raw 100)

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self, demo=True):
        with self.lock:
            self.map = ["fl", "fr", "rl", "rr"]     # receiver slot at FL, FR, RL, RR
            self.dec = Decoder()
            self.online = True
            self.block = set()      # feeds made to fail (/api/tpms "block")
            self.last = None        # what tpms.js saved with /last
            self.hmilog = []        # what tpms.js sent to /log
            self.cfg = {"low": None, "high": None, "temp": None, "home": None, "notify": None}
            for f in self.DEMO if demo else []:
                self.dec.feed(frame(f))

    def feed(self, text):
        with self.lock:
            kind = self.dec.feed(frame(text))
            self.online = True
        return kind

    def swap(self, a, b):
        """Like tpms-cmd.lua /swap: swap what is shown at positions a and b."""
        with self.lock:
            i, j = POSITIONS.index(a), POSITIONS.index(b)
            self.map[i], self.map[j] = self.map[j], self.map[i]
            return " ".join(self.map)

    def set_cfg(self, query):
        """Like tpms-cmd.lua /cfg: validate and save the warn-at values
        (and the on/off switches, home widget and notification, if given)."""
        got = {}
        for k, v in re.findall(r"([a-z]+)=([^&]*)", query):
            if k in got:
                return 400, "bad request"
            got[k] = v
        switches = {k: got.pop(k, None) for k in ("home", "notify")}
        for k, v in switches.items():
            if v not in (None, "on", "off"):
                return 400, "bad " + k
        # the screen's preferences (tpms-cmd.lua CHOICES)
        prefs = {k: got.pop(k, None) for k in PREFS}
        for k, v in prefs.items():
            if v is not None and v not in PREFS[k]:
                return 400, "bad " + k
        spots = {k: got.pop(k, None) for k in SPOTS}
        for k, v in spots.items():
            if v is not None and not (v.isdigit() and int(v) <= SPOTS[k]):
                return 400, "bad " + k
        if set(got) != {"low", "high", "temp"}:
            return 400, "bad request"
        out = {}
        for k, lo, hi in (("low", 1.0, 4.0), ("high", 1.0, 4.0), ("temp", 40, 120)):
            s = got[k]
            if s == "-":
                out[k] = None
                continue
            try:
                x = float(s)
            except ValueError:
                return 400, "bad " + k
            if x < lo or x > hi or (k == "temp" and x != int(x)):
                return 400, "bad " + k
            out[k] = int(x) if k == "temp" else round(x, 1)
        for k, v in switches.items():
            out[k] = None if v is None else v == "on"
        for k, v in prefs.items():
            if v is not None:
                out[k] = v
        for k, v in spots.items():
            if v is not None:
                out[k] = int(v)
        with self.lock:
            self.cfg = out
        vals = ["-" if out[k] is None else str(out[k]) for k in ("low", "high", "temp")]
        return 200, "low %s high %s temp %s" % tuple(vals) + "".join(
            " %s %s" % (k, v) for k, v in switches.items() if v is not None)

    def json(self):
        with self.lock:
            if self.online:
                self.dec.last = time.time()     # a live receiver keeps sending
            d = self.dec.to_dict()
            d["tyres"] = {pos: d["tyres"][slot] for pos, slot in zip(POSITIONS, self.map)}
            d["map"] = " ".join(self.map)       # like tpmsd.lua
            d["cfg"] = dict(self.cfg)           # like tpmsd.lua echoing the cfg file
            if self.last:
                d["last"] = dict(self.last)     # like tpmsd.lua echoing the last file
            return json.dumps(d)


POSITIONS = ["fl", "fr", "rl", "rr"]
PREFS = {"lang": ("en", "vi"), "unit": ("bar", "psi", "kPa"), "tunit": ("C", "F"),
         "skin": ("simple", "xray"), "view": ("top", "front"),
         "cp": ("off", "warn", "on")}
SPOTS = {"cpx": 800, "cpy": 480}     # the CarPlay box's corner, screen px
TPMS = FakeTpms()


class FakeRadio:
    """The FM tuner as MMUI would present it to fmradioApp.js: a band of
    synthetic stations (REGION_EU, 87.5-108, 0.1 grid). Tune/seek come from
    the GUI's own Tune screen (HoldTuneUp / ForcedSeek... events) or from the
    control API (/api/radio). Song text travels the way it does on the car:
    MetaDataInformation makes the app ask DBAPI, answered by DBAPI_HANDLERS."""
    STATIONS = [                      # (MHz, station name, song, artist) -- None = static
        (87.6, "VOV GT", "Chao buoi sang", "VOV Giao Thong"),
        (91.1, "VOV3", "Ban nhac moi ngay", "VOV3"),
        (94.3, "H-N", "Rock cuoi tuan", "Hard-N"),
        (99.0, "Hanoi FM", "Giao luu cuoi tuan", "Hanoi FM"),
        (103.7, "NDC", "Tin tuc 12 gio", "Nhan Dan"),
        (106.2, "S Radio", "Vpop Top 10", "S Radio"),
    ]
    BAND = (87.5, 108.0)
    STEP = 0.1

    def __init__(self):
        self.freq = 99.0

    def station(self, freq=None):
        f = self.freq if freq is None else freq
        for s in self.STATIONS:
            if abs(s[0] - f) < 0.05:
                return s
        return None

    def step(self, up):
        d = self.STEP if up else -self.STEP
        self.freq = min(self.BAND[1], max(self.BAND[0], round(self.freq + d, 1)))

    def seek(self, up):
        freqs = [s[0] for s in self.STATIONS]
        if up:
            nxt = [f for f in freqs if f > self.freq + 0.001]
            self.freq = nxt[0] if nxt else self.BAND[0]
        else:
            prv = [f for f in freqs if f < self.freq - 0.001]
            self.freq = max(prv) if prv else self.BAND[1]

    def _msg(self, msg_id, payload):
        return {"msgType": "msg", "uiaId": "fmradio", "msgId": msg_id,
                "params": {"payload": payload}}

    async def push(self, mmui, meta=True):
        """Send the tuner status; with meta=True a station with RDS also asks
        for its song text (which arrives through the DBAPI answer)."""
        st = self.station()
        await mmui.send_all(self._msg("RegionInformation", {"region": "REGION_EU"}))
        await mmui.send_all(self._msg("RadioTunerStatus", {"radioTunerStatus": {
            "freq": self.freq, "stationName": st[1] if st else "",
            "operationMode": "NORMAL_MODE"}}))
        if st and st[2] and meta:
            await mmui.send_all(self._msg("MetaDataInformation",
                                          {"metaDataStatus": "AVAILABLE"}))

    def metadata(self):
        st = self.station()
        if not st or not st[2]:
            return {"eCode": 0}
        return {"eCode": 0, "trackTitle": st[2], "artistName": st[3],
                "albumName": st[1] + " Live", "genre": "Pop",
                "radioText": "%s ~ %s" % (st[1], st[2])}

    async def on_event(self, mmui, msg):
        """Tuning from the GUI itself (the Tune screen's dial)."""
        ev = msg.get("eventId", "")
        if ev == "HoldTuneUp":
            self.step(True)
        elif ev == "HoldTuneDown":
            self.step(False)
        elif ev == "ForcedSeekNextStart":
            self.seek(True)
        elif ev == "ForcedSeekPreviousStart":
            self.seek(False)
        else:
            return False
        await self.push(mmui)
        return True

    async def api(self, mmui, body):
        """POST /api/radio: {"freq": 94.3} | {"step": "up"} | {"seek": "down"}."""
        if "freq" in body:
            self.freq = min(self.BAND[1], max(self.BAND[0], round(float(body["freq"]), 1)))
        elif body.get("step") in ("up", "down"):
            self.step(body["step"] == "up")
        elif body.get("seek") in ("up", "down"):
            self.seek(body["seek"] == "up")
        else:
            raise ValueError("bad radio action (freq | step | seek)")
        await self.push(mmui)
        st = self.station()
        return {"ok": True, "freq": self.freq, "station": st[1] if st else None}


RADIO = FakeRadio()

# The DBAPI service the car runs: registered (api, methodName) requests are
# answered with a methodResponse (same reqId) carrying real-looking data.
# Unknown requests are logged only -- add handlers here as apps need them.
DBAPI_HANDLERS = {
    ("radio", "FmNowPlayingMetadata"): RADIO.metadata,   # FM song text
}


# The Bluetooth audio screen: enough messages for btaudioApp.js's
# NowPlayingA2DP to look like a connected phone (see SelectBTAudio below).
BT_AUDIO_MSGS = [
    {"msgType": "msg", "uiaId": "btaudio", "msgId": "DeviceInfo",
     "params": {"payload": {"connected": True, "deviceName": "Phone (sim)"}}},
    {"msgType": "msg", "uiaId": "btaudio", "msgId": "ObjectInfo",
     "params": {"payload": {"songDetails": {
         "titleInfo": "Bai hat dang phat",
         "artistInfo": "Nghe si B",
         "albumInfo": "Album B",
         "trackDuration": 214}}}},
    {"msgType": "msg", "uiaId": "btaudio", "msgId": "PlayerState",
     "params": {"payload": {"playerState": "PLAYING"}}},
    {"msgType": "msg", "uiaId": "btaudio", "msgId": "ElapsedTime",
     "params": {"payload": {"time": 42}}},
]


def addon_manifest():
    """Every enabled add-on in hmi_lab/addons/, discovered at request time so a new
    folder shows up on the next page load. Each folder needs an addon.json:
        {"name": "Dev Hello", "js": ["main.js"], "css": ["style.css"]}
    ("enabled": false turns one off without deleting it.) The URLs are absolute
    so the injected loader works from the GUI's page."""
    out = []
    if STOCK or not os.path.isdir(ADDONS_DIR):
        return out
    for folder in sorted(os.listdir(ADDONS_DIR)):
        mf = os.path.join(ADDONS_DIR, folder, "addon.json")
        if not os.path.isfile(mf):
            continue
        try:
            with open(mf, encoding="utf-8") as f:
                cfg = json.load(f)
            if not isinstance(cfg, dict):
                raise ValueError("manifest must be an object")
        except (ValueError, OSError) as exc:
            print("addons/%s/addon.json: %s" % (folder, exc), flush=True)
            continue
        if not WORKBENCH.enabled(folder, cfg.get("enabled") is not False):
            continue
        entry = {"name": str(cfg.get("name", folder)), "base": "/addons/%s/" % folder,
                 "js": [], "css": []}
        for key in ("js", "css"):
            for rel in cfg.get(key, []):
                path = os.path.normpath(os.path.join(ADDONS_DIR, folder, rel))
                if path.startswith(ADDONS_DIR + os.sep) and os.path.isfile(path):
                    entry[key].append("/addons/%s/%s" % (folder, str(rel).replace(os.sep, "/")))
                else:
                    print("addons/%s: no such %s file %s" % (folder, key, rel), flush=True)
        if entry["js"] or entry["css"]:
            out.append(entry)
    return out


class CmdHandler(http.server.BaseHTTPRequestHandler):
    """Stands in for tpms-cmd.lua on 127.0.0.1:8766 (tyre rotation)."""
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path = re.sub(r"[?&]_=\d+$", "", self.path)    # image fallback, as in tpms-cmd.lua
        m = re.match(r"^/swap\?a=(fl|fr|rl|rr)&b=(fl|fr|rl|rr)$", path)
        m2 = re.match(r"^/cfg\?(.*)$", path)
        base = path.split("?")[0]
        if base in ("/data", "/data.js") and "http" not in TPMS.block:
            if base == "/data":
                return self._reply(200, TPMS.json(), "application/json")
            return self._reply(200, "TPMS_FEED(%s);\n" % TPMS.json(), "application/javascript")
        if base in ("/data", "/data.js"):
            code, body = 500, "no data"
        elif base in ("/map", "/map.js"):
            pattern = r"^/map\?m=((?:fl|fr|rl|rr)(?:,(?:fl|fr|rl|rr)){3})$"
            if base == "/map.js":
                pattern = r"^/map\.js\?m=((?:fl|fr|rl|rr)(?:,(?:fl|fr|rl|rr)){3})&id=(\d+)$"
            mm = re.match(pattern, path)
            if mm and len(set(mm.group(1).split(","))) == 4:
                TPMS.map = mm.group(1).split(",")
                code, body = 200, " ".join(TPMS.map)
            else:
                code, body = 400, "bad map"
            if base == "/map.js" and mm:
                body = 'if(typeof TPMS_MAP==="function"){TPMS_MAP(%s,%s);}\n' % (mm.group(2), "true" if code == 200 else "false")
                return self._reply(200, body, "application/javascript")
        elif base == "/last":
            q = dict(re.findall(r"([a-z]+)=([^&]*)", self.path.split("?", 1)[-1]))
            try:
                last = {"t": int(q["t"])}
                for k in POSITIONS:
                    p_, c_ = q[k].split(",")
                    last[k] = [None if p_ == "-" else float(p_), None if c_ == "-" else int(c_)]
                TPMS.last = last
                code, body = 200, "ok"
            except (KeyError, ValueError):
                code, body = 400, "bad request"
        elif base == "/log":
            m3 = re.search(r"[?&]m=([^&]*)", self.path)
            TPMS.hmilog.append(urllib.parse.unquote(m3.group(1)) if m3 else "")
            code, body = 200, "ok"
        elif path == "/reset":
            TPMS.map = list(POSITIONS)
            code, body = 200, " ".join(POSITIONS)
        elif m:
            code, body = 200, TPMS.swap(m.group(1), m.group(2))
        elif m2:
            code, body = TPMS.set_cfg(m2.group(1))
        else:
            code, body = 400, "bad request"
        print("tpms-cmd %s -> %d %s" % (self.path, code, body), flush=True)
        self._reply(code, body, "text/plain")

    def _reply(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body.encode())


class Session:
    """One browser window's MMUI connection: its own sequence byte and history."""
    def __init__(self, ws):
        self.ws = ws
        self.seq = 0
        self.history = []       # [(uia, ctxt)], last = on screen


class Mmui:
    def __init__(self):
        self.loop = None
        self.sessions = []      # every connected window (run.bat, shot.py, ...)
        self.socks = {"mmui": [], "dbapi": [], "appsdk": []}   # by socket name
        self.ctxt_seq = 0
        self.events = []        # (time, source, message) from the GUI
        self.beeps = 0          # PlayAudioBeep events from the GUI (alert sounds)
        self.lock = threading.Lock()

    def record(self, source, msg):
        with self.lock:
            self.events.append({"t": round(time.time(), 3), "src": source, "msg": msg})
        print("[%s] %s" % (source, json.dumps(msg)[:300]), flush=True)

    async def send(self, s, msg):
        text = json.dumps(msg)
        if any(t in text for t in SEQ_TYPES):
            text += chr(s.seq)
            s.seq = (s.seq + 1) & 0x7F
        await s.ws.send(text)
        self.record("to-mmui", msg)
        print("[to-gui] %s" % json.dumps(msg)[:300], flush=True)

    async def toast(self, s, text):
        # Not JSON on purpose: the overlay's WebSocket hook shows it and hides it
        # from the GUI, so the HMI never sees a message MMUI wouldn't send.
        await s.ws.send("SIMTOAST:" + text)
        print("[toast] %s" % text, flush=True)

    async def on_event(self, s, msg):
        event = msg.get("eventId", "")
        if event == "PlayAudioBeep":     # counted (GET /api/beeps), still not answered
            self.beeps += 1
            play_beep()
        if event in IGNORED:
            return
        # The radio's own tuning events (from the Tune screen's dial).
        if msg.get("uiaId") == "fmradio" and await RADIO.on_event(self, msg):
            return
        # btaudioApp asks this whenever its screen is ready; on the car MMUI
        # answers with the connection state, so the fake does too (plus the
        # current song, like a phone with AVRCP would).
        if msg.get("uiaId") == "btaudio" and event == "TriggerDisplayReconnecting":
            for m in BT_AUDIO_MSGS:
                await self.send(s, m)
            return
        if event == "Global.IntentHome":
            s.history = []
            await self.goto(s, "system", "HomeScreen")
        elif event == "Global.GoBack":
            if len(s.history) > 1:
                s.history.pop()
                uia, ctxt = s.history.pop()
                await self.goto(s, uia, ctxt)
        elif event in NAV:
            await self.goto(s, *NAV[event])
        elif event == "SelectRadioFM":         # Entertainment list -> FM
            await self.goto(s, "fmradio", "NowPlaying")
            await asyncio.sleep(2)             # let the app's scripts load
            await RADIO.push(self)
        elif event == "SelectBTAudio":         # Entertainment list -> Bluetooth
            # AVRCP13 = the "phone with song info" screen; A2DP shows no text
            await self.goto(s, "btaudio", "NowPlayingAVRCP13")
            await asyncio.sleep(2)
            for m in BT_AUDIO_MSGS:
                await self.send(s, m)
        elif event in NOT_SIMULATED:
            await self.toast(s, NOT_SIMULATED[event])
        else:
            await self.toast(s, "%s / %s: not simulated yet" % (msg.get("uiaId"), event))

    async def goto(self, s, uia, ctxt, params=None):
        if not s.history or s.history[-1] != (uia, ctxt):
            s.history.append((uia, ctxt))
        self.ctxt_seq += 1
        await self.send(s, {"msgType": "transition", "enabled": True})
        await self.send(s, {"msgType": "ctxtChg", "uiaId": uia, "ctxtId": ctxt,
                            "contextSeq": self.ctxt_seq, "params": params or {}})
        await self.send(s, {"msgType": "focusStack", "appIdList": [{"id": uia}]})
        await self.send(s, {"msgType": "transition", "enabled": False})

    # API calls go to every open window.
    async def goto_all(self, uia, ctxt, params=None):
        if not self.sessions:
            raise RuntimeError("no GUI connected")
        for s in list(self.sessions):
            await self.goto(s, uia, ctxt, params)

    async def send_all(self, msg):
        if not self.sessions:
            raise RuntimeError("no GUI connected")
        for s in list(self.sessions):
            await self.send(s, msg)

    async def send_sock(self, sock, msg):
        """Send to one of the three sockets. MMUI goes through send() (sequence
        byte); DBAPI/AppSDK get plain JSON, so apps needing vehicle data can be
        fed by hand: POST /api/send {"sock": "dbapi", ...}."""
        sock = (sock or "mmui").lower()
        if sock == "mmui":
            await self.send_all(msg)
            return
        wss = self.socks.get(sock)
        if not wss:
            raise RuntimeError("no GUI connected to the %s socket" % sock)
        text = json.dumps(msg)
        for ws in list(wss):
            await ws.send(text)
        self.record("to-" + sock, msg)
        print("[to-gui/%s] %s" % (sock, text[:300]), flush=True)

    # -- websocket handlers --------------------------------------------------
    async def on_mmui(self, ws):
        s = Session(ws)
        self.sessions.append(s)
        self.socks["mmui"].append(ws)
        print("GUI connected to MMUI socket (%d open)" % len(self.sessions), flush=True)
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    msg = {"raw": raw}
                self.record("mmui", msg)
                if msg.get("msgType") != "event":
                    continue
                if msg.get("eventId") == "Global.InitGui":
                    await self.goto(s, "system", "HomeScreen")
                    if "--carplay" in sys.argv:
                        await self.send(s, CARPLAY_VISIBLE)
                    for m in SOURCE_AVAILABLE:
                        await self.send(s, m)
                else:
                    await self.on_event(s, msg)
        finally:
            self.sessions.remove(s)
            self.socks["mmui"].remove(ws)

    async def on_other(self, name, ws):
        sock = name.lower()          # "dbapi" / "appsdk"
        print("GUI connected to %s socket" % name, flush=True)
        self.socks[sock].append(ws)
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    msg = {"raw": raw}
                self.record(name, msg)
                if sock == "dbapi" and msg.get("msgType") == "method":
                    await self.answer_dbapi(ws, msg)
        finally:
            self.socks[sock].remove(ws)

    async def answer_dbapi(self, ws, msg):
        """Play the car's DBAPI service: registered (api, method) requests get
        a methodResponse with the same reqId (see DBAPI_HANDLERS)."""
        c = msg.get("msgContent", {})
        fn = DBAPI_HANDLERS.get((c.get("api"), c.get("methodName")))
        if not fn:
            return
        params = fn()
        reply = {"msgType": "methodResponse", "msgContent": {
            "api": c.get("api"), "methodName": c.get("methodName"),
            "reqId": c.get("reqId"), "params": params}}
        await ws.send(json.dumps(reply))
        self.record("to-dbapi", reply)
        print("[to-gui/dbapi] %s.%s -> %s" % (c.get("api"), c.get("methodName"),
                                              json.dumps(params)[:200]), flush=True)

    def call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(5)


MMUI = Mmui()


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def translate_path(self, path):
        real = super().translate_path(path)
        rel = os.path.relpath(real, ROOT)
        over = os.path.join(OVERLAY, rel)
        return over if not rel.startswith("..") and os.path.isfile(over) else real

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _addon_file(self, url):
        for prefix, folder in ADDONS.items():
            if url.startswith(prefix) and not STOCK:
                path = os.path.normpath(os.path.join(folder, url[len(prefix):]))
                if path.startswith(os.path.normpath(folder)) and os.path.isfile(path):
                    return path
        m = re.match(r"^/addons/([A-Za-z0-9_.-]+)/([^/?].*)$", url)
        if m and not STOCK:
            path = os.path.normpath(os.path.join(ADDONS_DIR, m.group(1), m.group(2)))
            if path.startswith(ADDONS_DIR + os.sep) and os.path.isfile(path):
                return path
        return None

    def _send_bytes(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = self.path.split("?")[0]
        if url in ("/simulator", "/simulator/"):
            with open(os.path.join(HERE, "workbench", "index.html"), "rb") as f:
                return self._send_bytes(f.read(), "text/html; charset=utf-8")
        if url in ("/simulator/app.js", "/simulator/style.css"):
            with open(os.path.join(HERE, "workbench", url.rsplit("/", 1)[1]), "rb") as f:
                return self._send_bytes(f.read(), "application/javascript" if url.endswith(".js") else "text/css")
        if url == "/api/dev/state":
            return self._json(200, {"revision": WORKBENCH.revision(),
                "addons": WORKBENCH.catalog(), "stock": STOCK, "presto": PRESTO,
                "hmi": os.path.isfile(os.path.join(ROOT, "jci", "gui", "index.html")),
                "sessions": len(MMUI.sessions), "vehicle": WORKBENCH.snapshot(),
                "session_id": os.environ.get("MZD_SIM_SESSION"),
                "mode": "chromium-hmi-lab", "native_arm_opera": False,
                "tpms_addon": bool(LOADER and os.path.isfile(LOADER))})
        if url == "/api/vehicle":
            return self._json(200, WORKBENCH.snapshot())
        if url == "/addons/manifest.json" and not STOCK:
            return self._json(200, {"addons": addon_manifest()})
        if url == "/tmp/tpms/data.json" and not STOCK:
            if "json" in TPMS.block:      # empty, like the car's file:// read
                return self._send_bytes(b"", "application/json")
            return self._send_bytes(TPMS.json().encode(), "application/json")
        if url == "/tmp/tpms/data.js" and not STOCK:
            if "js" in TPMS.block:
                return self.send_error(404)
            return self._send_bytes(("TPMS_FEED(%s);\n" % TPMS.json()).encode(), "application/javascript")
        if url == "/data_persist/tpms/cfg.js" and not STOCK:
            # like tpmsd.lua: the saved cfg, for tpms.js's start
            if "cfgjs" in TPMS.block:
                return self.send_error(404)
            return self._send_bytes(("TPMS_SAVED(%s);\n" % json.dumps(TPMS.cfg)).encode(), "application/javascript")
        addon = self._addon_file(url)
        if addon:
            ctype = {".js": "application/javascript", ".css": "text/css",
                     ".svg": "image/svg+xml", ".png": "image/png"}.get(os.path.splitext(addon)[1], "application/octet-stream")
            with open(addon, "rb") as f:
                content = f.read()
            if PORT_BASE and TPMS_ROOT and addon == os.path.normpath(os.path.join(TPMS_ROOT, "hmi", "tpms.js")):
                content = content.replace(b"127.0.0.1:8766", ("127.0.0.1:%d" % CMD_PORT).encode())
            return self._send_bytes(content, ctype + ("; charset=utf-8" if ctype.startswith(("app", "text")) else ""))
        if url == DEVJS and not STOCK:
            # Like the car after tpms-install.sh: the developer file holds the loader.
            with open(self.translate_path(url), "rb") as f:
                body = f.read()
            if LOADER and os.path.isfile(LOADER):
                with open(LOADER, "rb") as f:
                    body += b"\n" + f.read()
            # Plus every add-on in hmi_lab/addons/, injected the same way as the TPMS
            # loader (document.write keeps load order and works during parse).
            # addon_manifest() re-reads the folders, so no restart is needed.
            for addon in addon_manifest():
                for css in addon["css"]:
                    body += ("\ndocument.write('<link rel=\"stylesheet\" href=\"%s\">');" % css).encode()
                for js in addon["js"]:
                    body += ("\ndocument.write('<script src=\"%s\"><\\/script>');" % js).encode()
            return self._send_bytes(body, "application/javascript; charset=utf-8")
        patches = COMPAT.get(url)
        if PRESTO:
            patches = None          # real Presto: the car's own bytes, unaltered
        elif patches or (url.startswith("/jci/gui/") and url.endswith((".css", ".js"))):
            with open(self.translate_path(self.path), "rb") as f:
                text = f.read().decode("utf-8", "replace")
            if PORT_BASE and url == "/jci/gui/common/js/GuiConfig.js":
                for old, new in ((2700, MMUI_PORT), (2766, DBAPI_PORT), (2800, APPSDK_PORT)):
                    text = text.replace(":%d" % old, ":%d" % new)
            for rx, repl in PREFIX_RULES:
                text = rx.sub(repl, text)
            for old, new in patches or []:
                if old not in text:
                    print("COMPAT patch did not apply to %s: %r" % (self.path, old), flush=True)
                text = text.replace(old, new)
            body = text.encode("utf-8")
            self.send_response(200)
            ctype = "text/css" if url.endswith(".css") else "application/javascript"
            self.send_header("Content-Type", ctype + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/api/events"):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try:
                since = max(0, int(query.get("since", ["0"])[0]))
            except ValueError:
                return self._json(400, {"error": "since must be an integer"})
            with MMUI.lock:
                # Existing add-ons consume GUI-originated events only. Keep
                # their cursor/history contract; the workbench opts into both
                # directions explicitly so outgoing replies don't bury inputs.
                events = MMUI.events if query.get("direction") == ["all"] else [
                    e for e in MMUI.events if not e["src"].startswith("to-")]
                return self._json(200, {"next": len(events), "events": events[since:]})
        if self.path == "/api/beeps":
            return self._json(200, {"count": MMUI.beeps})
        if self.path.startswith("/api/presto?"):
            # The Presto probe page reports here. A GET with the results in the
            # query string, because that is the one transport a 2012 engine is
            # guaranteed to manage with no preflight and no CORS argument.
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1])
            line = urllib.parse.unquote(q.get("r", [""])[0])
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "out", "presto-report.txt"), "a",
                      encoding="utf-8") as fh:
                fh.write(line + "\n")
            print("PRESTO| " + line, flush=True)
            return self._json(200, {"ok": True})
        return super().do_GET()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(body, dict):
                return self._json(400, {"error": "JSON object required"})
            if self.path == "/api/dev/addons":
                if STOCK:
                    return self._json(409, {"error": "add-ons disabled in stock mode"})
                WORKBENCH.toggle(body)
                return self._json(200, {"ok": True})
            elif self.path == "/api/vehicle":
                vehicle = WORKBENCH.update_vehicle(body)
                MMUI.record("vehicle", vehicle)
                return self._json(200, vehicle)
            elif self.path == "/api/tpms":
                if body.get("reset"):
                    TPMS.reset(demo=body["reset"] != "empty")
                if "block" in body:
                    TPMS.block = set(body["block"])
                if "last" in body:
                    TPMS.last = body["last"]
                if body.get("show"):
                    return self._json(200, {"ok": True, "last": TPMS.last, "cfg": dict(TPMS.cfg)})
                if body.get("hmilog"):
                    return self._json(200, {"ok": True, "log": list(TPMS.hmilog)})
                if "connected" in body:
                    TPMS.online = bool(body["connected"])
                    if not TPMS.online:
                        TPMS.dec.last = time.time() - 3600
                if "frame" in body:
                    return self._json(200, {"ok": True, "kind": TPMS.feed(body["frame"])})
            elif self.path == "/api/radio":
                return self._json(200, MMUI.call(RADIO.api(MMUI, body)))
            elif self.path == "/api/goto":
                MMUI.call(MMUI.goto_all(body["uia"], body["ctxt"], body.get("params")))
            elif self.path == "/api/send":
                MMUI.call(MMUI.send_sock(body.pop("sock", "mmui"), body))
            else:
                return self._json(404, {"error": "unknown endpoint"})
            return self._json(200, {"ok": True})
        except (ValueError, KeyError, TypeError) as exc:
            return self._json(400, {"error": str(exc)})
        except Exception as exc:
            return self._json(500, {"error": str(exc)})


async def main():
    if not os.path.isdir(os.path.join(ROOT, "jci", "gui")) and "--tools-only" not in sys.argv:
        print("hmi_lab/rootfs/jci/gui is missing. Run: python setup_gui.py")
        return 1
    MMUI.loop = asyncio.get_running_loop()
    httpd = http.server.ThreadingHTTPServer(
        (HOST, HTTP_PORT), functools.partial(Handler, directory=ROOT))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    if not STOCK:
        cmd = http.server.ThreadingHTTPServer((HOST, CMD_PORT), CmdHandler)
        threading.Thread(target=cmd.serve_forever, daemon=True).start()

    async with serve(MMUI.on_mmui, HOST, MMUI_PORT, subprotocols=["ihu-guiifm-protocol"]), \
               serve(functools.partial(MMUI.on_other, "dbapi"), HOST, DBAPI_PORT,
                     subprotocols=["ihu-dbapi-protocol"]), \
               serve(functools.partial(MMUI.on_other, "appsdk"), HOST, APPSDK_PORT,
                     subprotocols=["ihu-appsdk-protocol"]):
        print("Tools: http://%s:%d/simulator/" % (HOST, HTTP_PORT), flush=True)
        print("HMI:  http://%s:%d/jci/gui/index.html" % (HOST, HTTP_PORT), flush=True)
        await asyncio.Future()


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        pass
