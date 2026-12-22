"""Devices: the phones on this computer's cables: battery, system version, and when one drops off.

It only looks. Android phones are asked through the adb server if one is already running; iPhones through the
libimobiledevice tools, and only for full details if the phone already trusts this computer, so no phone ever shows a
prompt because of this screen.
"""
import glob
import math
import os
import re
import shutil
import socket
import sys
import time
from collections import deque

from PIL import Image, ImageDraw

from ..background import Poller, run
from ..draw import BG, MUTED, PANEL, TEXT, ellipsize, fmt_span
from ..fonts import font
from ..inbox import words
from .base import Mode, panel

GREEN, AMBER, RED, BLUE = (96, 208, 128), (248, 180, 72), (248, 88, 72), (104, 176, 248)
AWAY = 8.0           # a phone that is back sooner only changed its USB mode: no notice
DETAILS = 30.0       # seconds between two looks at the battery
MODELS = {
    "10,1": "8", "10,4": "8", "10,2": "8 Plus", "10,5": "8 Plus", "10,3": "X", "10,6": "X", "11,2": "XS", "11,4": "XS Max",
    "11,6": "XS Max", "11,8": "XR", "12,1": "11", "12,3": "11 Pro", "12,5": "11 Pro Max", "12,8": "SE (2nd)", "13,1": "12 mini",
    "13,2": "12", "13,3": "12 Pro", "13,4": "12 Pro Max", "14,2": "13 Pro", "14,3": "13 Pro Max", "14,4": "13 mini", "14,5": "13",
    "14,6": "SE (3rd)", "14,7": "14", "14,8": "14 Plus", "15,2": "14 Pro", "15,3": "14 Pro Max", "15,4": "15", "15,5": "15 Plus",
    "16,1": "15 Pro", "16,2": "15 Pro Max", "17,1": "16 Pro", "17,2": "16 Pro Max", "17,3": "16", "17,4": "16 Plus", "17,5": "16e",
}
STATES = {  # what to say about a phone that cannot be read: (text, colour)
    "recovery": ("Recovery mode", AMBER), "dfu": ("DFU mode", AMBER), "fastboot": ("Fastboot", AMBER),
    "unauthorized": ("Allow USB debugging on the phone", AMBER), "offline": ("Not answering", RED),
    "untrusted": ("Does not trust this computer yet", AMBER), "usb": ("On the cable; start adb for details", MUTED),
}


def model_name(product):
    m = re.fullmatch(r"iPhone(\d+,\d+)", product)
    return "iPhone " + MODELS[m.group(1)] if m and m.group(1) in MODELS else product


# ---------------------------------------------------------------- looking
def _text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(300).strip()
    except OSError:
        return ""


def usb_phones(root="/sys/bus/usb/devices"):
    """Phones on the cable, by what Linux says about its USB devices: {key: (kind, state, name, connection number)}."""
    out = {}
    for path in glob.glob(root + "/*"):
        vendor = _text(path + "/idVendor")
        if not vendor:
            continue
        serial, name, number = _text(path + "/serial"), _text(path + "/product"), _text(path + "/devnum")
        if vendor == "05ac":
            product = int(_text(path + "/idProduct") or "0", 16)
            if 0x1290 <= product <= 0x12AF:
                key = f"{serial[:8]}-{serial[8:]}" if re.fullmatch(r"[0-9A-Fa-f]{24}", serial) else serial
                out[key or path] = ("ios", "ok", name or "iPhone", number)
            elif product in (0x1280, 0x1281, 0x1282, 0x1283, 0x1222, 0x1227):
                ecid = re.search(r"ECID:(\w+)", serial)
                out[ecid.group(1) if ecid else path] = ("ios", "dfu" if product in (0x1222, 0x1227) else "recovery", "Apple device", number)
            continue
        for face in glob.glob(path + "/*:*"):
            kind = tuple(_text(f"{face}/bInterface{n}") for n in ("Class", "SubClass", "Protocol"))
            if kind[:2] == ("ff", "42") and kind[2] in ("01", "03"):
                full = " ".join(x for x in (_text(path + "/manufacturer"), name) if x)
                out[serial or path] = ("android", "usb" if kind[2] == "01" else "fastboot", full or "Android phone", number)
    return out


def adb(*requests, timeout=3.0):
    """Ask a running adb server; never starts one. The answer to the last request, or None."""
    try:
        port = int(os.environ.get("ANDROID_ADB_SERVER_PORT") or 5037)
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            f = s.makefile("rb")
            for r in requests:
                s.sendall(b"%04x" % len(r) + r.encode())
                if f.read(4) != b"OKAY":
                    return None
            if requests[-1].startswith("shell:"):
                return f.read(65536).decode("utf-8", "replace")
            return f.read(min(65536, int(f.read(4), 16))).decode("utf-8", "replace")
    except (OSError, ValueError):
        return None


def adb_phones():
    out = {}
    for line in (adb("host:devices-l") or "").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            name = next((p[6:].replace("_", " ") for p in parts if p.startswith("model:")), "Android phone")
            state = {"device": "ok", "recovery": "recovery", "unauthorized": "unauthorized"}.get(parts[1], "offline")
            out[parts[0]] = ("android", state, name, "")
    return out


def tool(*args):
    """What one of the iPhone tools prints, or "" if it fails or is missing."""
    exe = shutil.which(args[0])
    if not exe:
        return ""
    try:
        code, text, note = run([exe, *args[1:]], 6, limit=20000, errors=False)
    except OSError:
        return ""
    return text.strip() if code == 0 and not note else ""


def phones():
    found = usb_phones() if sys.platform.startswith("linux") else {
        u: ("ios", "ok", "iPhone", "") for u in tool("idevice_id", "-l").split()}
    for key, seen in adb_phones().items():
        found[key] = (*seen[:3], found[key][3] if key in found else "")
    return found


class Device:
    def __init__(self, key, kind, state, name, now):
        self.key, self.kind, self.state, self.name = key, kind, state, name
        self.model, self.version, self.battery, self.charging = "", "", None, False
        self.since, self.drops, self.number, self.looked = now, 0, "", 0.0

    @property
    def system(self):
        return ("iOS " if self.kind == "ios" else "Android ") + self.version if self.version else ""

    def look(self):
        """Read name, version and battery from the phone."""
        if self.kind == "android":
            out = adb("host:transport:" + self.key,
                      "shell:getprop ro.product.marketname; getprop ro.product.model; getprop ro.build.version.release; dumpsys battery")
            if not out:
                return
            lines = [x.strip() for x in out.splitlines()]
            if len(lines) > 3:
                self.name, self.version = words(lines[0], 30) or words(lines[1], 30) or self.name, words(lines[2], 12)
            facts = dict(x.split(": ", 1) for x in lines[3:] if ": " in x)
            self._battery(facts.get("level"), facts.get("status") == "2")
            return
        if self.key not in tool("idevicepair", "list").split():
            self.state = "untrusted"
            name = tool("ideviceinfo", "-s", "-u", self.key, "-k", "DeviceName")  # what it tells anyone
            self.name = words(name, 30) or self.name
            return
        self.state = "ok"

        def ask(key, *domain):
            return tool("ideviceinfo", "-u", self.key, *domain, "-k", key)
        self.name = words(ask("DeviceName"), 30) or self.name
        self.model, self.version = model_name(words(ask("ProductType"), 20)), words(ask("ProductVersion"), 12)
        battery = ("-q", "com.apple.mobile.battery")
        self._battery(ask("BatteryCurrentCapacity", *battery), ask("BatteryIsCharging", *battery) == "true")

    def _battery(self, level, charging):
        self.battery = max(0, min(100, int(level))) if level and level.isdigit() else None
        self.charging = charging


class Watcher:
    def __init__(self, find=phones):
        self._find = find
        self.devices = ()          # connected ones, as of the last scan
        self.events = deque(maxlen=8)   # (time, name, connected?)
        self.version, self.scanned = 0, False
        self._all, self._gone, self._news = {}, {}, []

    def scan(self, details=True, now=None):
        now = time.time() if now is None else now
        found = self._find()
        for key, (kind, state, name, number) in found.items():
            d = self._all.get(key)
            back = self._gone.pop(key, None)
            if d is None:
                d = self._all[key] = Device(key, kind, state, name, now)
                if self.scanned:
                    self.events.append((now, d, True))
            elif back is not None:
                d.drops, d.since, d.looked = d.drops + 1, now, 0.0
                self.events.append((now, d, True))
            elif number != d.number:  # dropped off and came back between two looks
                d.drops, d.since, d.looked = d.drops + 1, now, 0.0
                self.events += [(now, d, False), (now, d, True)]
            d.number = number
            if state != "ok" or d.state != "untrusted":
                if state != d.state:
                    d.state, d.looked = state, 0.0
            if d.state in ("ok", "untrusted") and (not d.looked or details and now - d.looked >= DETAILS):
                d.looked = now
                d.look()
        for key, d in self._all.items():
            if key not in found and key not in self._gone:
                self._gone[key] = [now, False]
                self.events.append((now, d, False))
        for key, gone in self._gone.items():
            if not gone[1] and now - gone[0] >= AWAY:
                gone[1] = True
                self._news.append((self._all[key], gone[0]))
        self.devices = tuple(self._all[k] for k in self._all if k in found)
        self.scanned = True
        self.version += 1

    def take_news(self):
        out, self._news = self._news, []
        return out


# ---------------------------------------------------------------- the mode
class DevicesMode(Mode):
    id = "devices"
    name = "Devices"
    group = "Work"
    description = ("The phones on your USB cables: battery, system version, recovery and fastboot modes, and a notice when one "
                   "drops off. It only looks, and never makes a phone show a prompt.")
    DEFAULTS = {"notify": True, "hide_names": False}

    def __init__(self, settings):
        super().__init__(settings)
        self.watcher = Watcher()
        self.showing = False
        self.poller = Poller(lambda: self.watcher.scan(self.showing), lambda: 2.0 if self.showing else 4.0)
        self._key = self._img = None

    def fps(self):
        return 30.0 if any(d.battery is not None for d in self.watcher.devices) else 4.0

    def activate(self):
        self.showing = True
        self.poller.start()
        self.poller.poke()

    def deactivate(self):
        self.showing = False
        if not self.cfg["notify"]:
            self.poller.stop()

    def shutdown(self):
        self.poller.stop()

    def _name(self, d):
        return ("iPhone" if d.kind == "ios" else "Android phone") if self.cfg["hide_names"] else d.name

    def take_notices(self, now):
        if self.cfg["notify"]:
            self.poller.start()
        elif not self.showing:
            self.poller.stop()
        news = self.watcher.take_news()
        return [(f"{self._name(d)} dropped off", f"It was connected for {fmt_span(at - d.since)}", AMBER)
                for d, at in news] if self.cfg["notify"] else []

    # ------------------------------------------------------------ picture
    def _cards(self, n):
        """Where each phone goes: (card box, phone box)."""
        w, h = self.size
        n = min(n, 3 if not self.portrait else 4)
        top, bottom = 46, h - 8 if n > 1 else h - (92 if not self.portrait else 150)
        step = (bottom - top + 6) / n
        out = []
        for i in range(n):
            y0, y1 = round(top + i * step), round(top + (i + 1) * step - 6)
            ph = min(y1 - y0 - 16, 190)
            pw = round(ph * 0.5)
            out.append(((8, y0, w - 8, y1), (20, y0 + 8, 20 + pw, y0 + 8 + ph)))
        return out

    @staticmethod
    def _color(d):
        return RED if d.battery <= 20 and not d.charging else GREEN if d.charging or d.battery > 40 else AMBER

    def render(self, now):
        t = self.watcher
        key = (t.version, self.size, self.cfg["hide_names"], int(now // 30))
        if key != self._key:
            self._img, self._key = self._draw(t.devices, now), key
        img = self._img.copy()
        d = ImageDraw.Draw(img)
        for dev, (_, (x0, y0, x1, y1)) in zip(t.devices, self._cards(len(t.devices) or 1)):
            if dev.battery is None:
                continue
            # the battery is a liquid in the phone; only its surface moves
            x0, y0, x1, y1 = x0 + 5, y0 + 5, x1 - 5, y1 - 5
            level = y1 - (y1 - y0) * dev.battery / 100
            high = min(3.0, (y1 - y0) / 30) * (1.0 if dev.charging else 0.5)
            color = self._color(dev)
            top = max(y0, level - 4)
            d.rectangle((x0, top, x1, min(y1, level + 4)), fill=BG)
            for x in range(int(x0), int(x1) + 1):
                y = level + high * math.sin(x / 9 + now * (3.0 if dev.charging else 1.2))
                if max(y, y0) <= min(y1, level + 4):
                    d.line((x, max(y, y0), x, min(y1, level + 4)), fill=color)
        return img

    def _draw(self, devices, now):
        w, h = self.size
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        d.text((14, 32), "Devices", font=font(22, "bold"), fill=TEXT, anchor="ls")
        n = len(devices)
        d.text((w - 14, 32), f"{n} connected" if n else "watching the cables" if self.watcher.scanned else "looking…",
               font=font(14), fill=MUTED, anchor="rs")
        cards = self._cards(n or 1)
        for dev, (card, phone) in zip(devices, cards):
            d.rounded_rectangle(card, radius=14, fill=PANEL)
            self._phone(d, dev, phone)
            self._facts(d, dev, phone[2] + 16, card, now)
        if not n:
            d.text((w / 2, 118), "No phone connected", font=font(26, "semibold"), fill=TEXT, anchor="ms")
            d.text((w / 2, 144), "Plug in an iPhone or an Android phone", font=font(14), fill=MUTED, anchor="ms")
        if n <= 1:
            y = cards[0][0][3] + 26 if n else 196
            for at, dev, there in list(self.watcher.events)[::-1]:
                if y > h - 6:
                    break
                d.ellipse((18, y - 9, 26, y - 1), fill=GREEN if there else AMBER)
                d.text((36, y), ellipsize(f"{self._name(dev)} {'connected' if there else 'dropped off'}", font(14), w - 110),
                       font=font(14), fill=TEXT, anchor="ls")
                d.text((w - 14, y), time.strftime("%H:%M", time.localtime(at)), font=font(13), fill=MUTED, anchor="rs")
                y += 22
        return img

    def _phone(self, d, dev, box):
        x0, y0, x1, y1 = box
        r = max(6, (x1 - x0) // 7)
        d.rounded_rectangle(box, radius=r, fill=BG, outline=TEXT if dev.state == "ok" else MUTED, width=3)
        if dev.battery is not None:
            level = (y1 - 5) - (y1 - y0 - 10) * dev.battery / 100
            if level + 4 < y1 - 5:
                d.rounded_rectangle((x0 + 5, level + 4, x1 - 5, y1 - 5), radius=min(r - 3, int((y1 - 9 - level) / 2)),
                                    fill=self._color(dev), corners=(False, False, True, True))
        w = x1 - x0
        d.rounded_rectangle((x0 + w * 0.36, y0 + 6, x1 - w * 0.36, y0 + 9), radius=1, fill=MUTED)

    def _facts(self, d, dev, x, card, now):
        _, y0, x1, y1 = card
        room, width = y1 - y0, x1 - 12 - x
        text, color = STATES.get(dev.state, ("", MUTED))
        about = " · ".join(v for v in (dev.model, dev.system) if v)
        up = "connected " + (fmt_span(now - dev.since) if now - dev.since >= 60 else "just now")
        drops = f"{dev.drops} reconnect{'s' if dev.drops != 1 else ''}" if dev.drops else ""
        big = room > 150
        d.text((x, y0 + (38 if big else 28)), ellipsize(self._name(dev), font(22 if big else 18, "semibold"), width),
               font=font(22 if big else 18, "semibold"), fill=TEXT, anchor="ls")
        y = y0 + (62 if big else 48)
        narrow = big and self.portrait
        for line in ((dev.model, dev.system) if narrow else (about,)):
            if line:
                d.text((x, y), ellipsize(line, font(15 if big else 13), width), font=font(15 if big else 13), fill=MUTED, anchor="ls")
                y += 20 if narrow else 0
        if dev.battery is not None:
            label = f"{dev.battery}%"
            f = font(44 if big else 22, "bold")
            if big:
                d.text((x, y + 56), label, font=f, fill=self._color(dev), anchor="ls")
                at = (x, y + 78) if narrow else (x + f.getlength(label) + 12, y + 54)
                d.text(at, "charging" if dev.charging else "on battery", font=font(15), fill=MUTED, anchor="ls")
            else:
                d.text((x1 - 14, y0 + 28), label, font=f, fill=self._color(dev), anchor="rs")
        elif text:
            f, y, line = font(15 if big else 13, "semibold"), y + (34 if big else 0 if not about else 18), ""
            for word in text.split() + [""]:  # over several lines where it is narrow
                if line and (not word or f.getlength(f"{line} {word}") > width):
                    d.text((x, y), line, font=f, fill=color, anchor="ls")
                    line, y = "", y + 20
                line = f"{line} {word}".strip()
        if big or room > 78:
            y = y1 - 14
            if self.portrait and drops:  # no room for the whole sentence
                up = up.replace("connected ", "")
            d.text((x, y), up, font=font(13), fill=MUTED, anchor="ls")
            if drops:
                d.text((x + font(13).getlength(up) + 12, y), drops, font=font(13, "semibold"), fill=AMBER, anchor="ls")

    def build_settings(self):
        from PySide6.QtWidgets import QCheckBox
        w, form = panel(self)
        for key, label in (("notify", "Tell me on the screen when a phone drops off"),
                           ("hide_names", "Hide the names of the phones")):
            box = QCheckBox(label)
            box.setChecked(self.cfg[key])
            box.toggled.connect(lambda v, k=key: self.set(k, v))
            form.addRow("", box)
        return w
