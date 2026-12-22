"""Persistent JSON settings stored in the platform's config folder."""
import atexit
import copy
import json
import math
import os
import sys
import threading
from pathlib import Path


def config_dir():
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
        return base / "Turmo Screen"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Turmo Screen"
    return Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "turmoscreen"


def _legacy_settings():
    """Settings file from before the rename to Turmo Screen (the app was called SecScreen)."""
    new = config_dir()
    old = new.parent / ("secscreen" if new.name == "turmoscreen" else "SecScreen")
    return old / "settings.json"


DEFAULTS = {
    "port": "auto",
    "orientation": "reverse_landscape",
    "brightness": 60,
    "mode": "tokens",
    "autoconnect": True,
    "tray": True,
    "tray_hint_shown": False,
    "max_fps": 60,
    "refresh_minutes": 0,
    "skip_invisible": True,
    "dither": True,
    "picture": {},
    "night": {},
    "cycle": {},
    "spotlight": {},
    "alerts": {},
    "transition": "smart",
    "modes": {},
}
LIMITS = {"brightness": (5, 100), "max_fps": (1, 60), "refresh_minutes": (0, 120)}
SAVE_DELAY = 0.5  # seconds; typing and slider drags become one disk write


def coerce(value, default, lo=None, hi=None):
    """`value` if it is the same kind of thing as `default`, else a copy of `default`.
    Protects against hand-edited or damaged settings files."""
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return default
        value = type(default)(value)
        if lo is not None:
            value = max(lo, value)
        if hi is not None:
            value = min(hi, value)
        return value
    if isinstance(default, (str, list, dict)):
        return value if isinstance(value, type(default)) else copy.deepcopy(default)
    return value


def merged(defaults, stored):
    """`defaults` overlaid with the type-checked values of `stored` (a section such as picture or night)."""
    stored = stored if isinstance(stored, dict) else {}
    return {k: coerce(stored.get(k, v), v) for k, v in defaults.items()}


class Settings:
    def __init__(self, path=None):
        self.path = Path(path) if path else config_dir() / "settings.json"
        self.data = copy.deepcopy(DEFAULTS)
        self._lock = threading.Lock()
        self._pending = None
        self._timer = None
        source = self.path
        if path is None and not self.path.exists() and _legacy_settings().exists():
            source = _legacy_settings()  # carry settings, tasks and playlists over from SecScreen
        try:
            with open(source, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data.update(loaded)
        except (OSError, ValueError):
            pass
        self._sanitize()
        if source != self.path:
            self.save()
        atexit.register(self.flush)

    def _sanitize(self):
        from .device import ORIENTATIONS
        for key, default in DEFAULTS.items():
            self.data[key] = coerce(self.data.get(key), default, *LIMITS.get(key, ()))
        if self.data["orientation"] not in ORIENTATIONS:
            self.data["orientation"] = DEFAULTS["orientation"]
        self.data["modes"] = {k: v for k, v in self.data["modes"].items() if isinstance(v, dict)}

    def __getitem__(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def __setitem__(self, key, value):
        self.data[key] = value
        self.save()

    def section(self, name):
        return self.data.setdefault("modes", {}).setdefault(name, {})

    def save(self):
        """Schedule a write. The data is serialized now, on the caller's thread, and written a moment later."""
        payload = None
        for _ in range(3):
            try:
                payload = json.dumps(self.data, indent=2)
                break
            except RuntimeError:  # another thread changed the data mid-way: take a fresh look
                continue
            except (TypeError, ValueError):
                return
        if payload is None:
            return
        with self._lock:
            self._pending = payload
            if self._timer is None:
                self._timer = threading.Timer(SAVE_DELAY, self.flush)
                self._timer.daemon = True
                self._timer.start()

    def flush(self):
        """Write any scheduled save right now."""
        with self._lock:
            payload, self._pending = self._pending, None
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if payload is None:
                return
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(payload)
                os.replace(tmp, self.path)
            except OSError:
                pass
