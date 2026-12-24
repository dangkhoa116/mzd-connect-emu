"""Simulator workbench state; no dependency on the proprietary HMI files."""
import hashlib
import json
import math
import os
import threading


class Workbench:
    LIMITS = {"speed": (0, 300), "rpm": (0, 9000), "fuel": (0, 100),
              "latitude": (-90, 90), "longitude": (-180, 180)}

    def __init__(self, here):
        self.here = here
        self.lock = threading.Lock()
        self.addons = {}             # session-only overrides; never edit addon.json
        self.vehicle = dict(speed=0, rpm=800, fuel=70, latitude=10.7769, longitude=106.7009)

    def enabled(self, folder, default=True):
        with self.lock:
            return self.addons.get(folder, default)

    def catalog(self):
        entries = []
        folder = os.path.join(self.here, "addons")
        if not os.path.isdir(folder):
            return entries
        for name in sorted(os.listdir(folder)):
            path = os.path.join(folder, name, "addon.json")
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    cfg = json.load(f)
                if not isinstance(cfg, dict):
                    raise ValueError("manifest must be an object")
                entries.append({"id": name, "name": str(cfg.get("name", name)),
                                "enabled": self.enabled(name, cfg.get("enabled") is not False)})
            except (ValueError, OSError) as exc:
                entries.append({"id": name, "name": name, "enabled": False, "error": str(exc)})
        return entries

    def toggle(self, body):
        name, enabled = body.get("id"), body.get("enabled")
        if not isinstance(name, str) or type(enabled) is not bool:
            raise ValueError("id and boolean enabled are required")
        if not any(a["id"] == name and "error" not in a for a in self.catalog()):
            raise ValueError("unknown or invalid add-on")
        with self.lock:
            self.addons[name] = enabled

    def update_vehicle(self, body):
        if not body or set(body) - self.LIMITS.keys():
            raise ValueError("expected speed, rpm, fuel, latitude or longitude")
        values = {}
        for key, value in body.items():
            lo, hi = self.LIMITS[key]
            if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
                raise ValueError("%s must be a number in %s..%s" % (key, lo, hi))
            values[key] = value
        with self.lock:
            self.vehicle.update(values)
            return dict(self.vehicle)

    def revision(self):
        """Hash content, not timestamps: detect edits/deletions without reload loops."""
        h = hashlib.sha256()
        roots = [os.path.join(self.here, "addons"), os.path.join(self.here, "overlay")]
        if os.environ.get("CMU_TPMS_ROOT"):
            roots += [os.path.join(os.environ["CMU_TPMS_ROOT"], "hmi"),
                      os.path.join(os.environ["CMU_TPMS_ROOT"], "install", "tpms-loader.js")]
        for root in roots:
            paths = [root] if os.path.isfile(root) else (
                os.path.join(base, name) for base, dirs, files in os.walk(root)
                for name in sorted(files) if name.endswith((".js", ".css", ".json", ".html")))
            for path in sorted(paths):
                try:
                    h.update(path.encode())
                    with open(path, "rb") as f:
                        h.update(f.read())
                except OSError:
                    pass            # an editor may replace a file during the scan
        with self.lock:
            h.update(json.dumps(self.addons, sort_keys=True).encode())
        return h.hexdigest()

    def snapshot(self):
        with self.lock:
            return dict(self.vehicle)
