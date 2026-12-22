"""Network: your addresses (a VPN first), traffic, and the ports this computer listens on. Nothing is sent anywhere."""
import math
import socket
import time
from collections import deque

from PIL import Image, ImageDraw

from ..background import Poller
from ..draw import BG, MUTED, PANEL, TEXT, blend, ellipsize
from ..fonts import font
from .base import Mode, panel

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

VPN = ("tun", "tap", "wg", "ppp", "utun", "proton", "nordlynx", "tailscale", "zt", "mullvad")
VIRTUAL = ("lo", "veth", "docker", "br-", "virbr", "vmnet", "vboxnet", "podman", "cni", "flannel", "awdl", "llw", "bridge")
GAP = 74             # pixels between two packets on the wire
DOWN, UP, OPEN, GREEN = (96, 208, 128), (104, 176, 248), (248, 180, 72), (96, 208, 128)


def kind_of(name):
    low = name.lower()
    return "vpn" if low.startswith(VPN) or "vpn" in low else "virtual" if low.startswith(VIRTUAL) or "loopback" in low else "real"


def rate(v):
    """Bytes a second in words: "1.2 MB/s"."""
    for unit in ("B", "KB", "MB", "GB"):
        if v < 1000 or unit == "GB":
            return f"{v:.0f} {unit}/s" if unit == "B" or v >= 100 else f"{v:.1f} {unit}/s"
        v /= 1000


def everyone(ip):
    """Whether a listening address takes connections from other computers."""
    return not (ip.startswith("127.") or ip == "::1" or ip.startswith("::ffff:127."))


class NetworkMode(Mode):
    id = "network"
    name = "Network"
    group = "Work"
    description = ("Your IP addresses with the VPN first, live traffic, and which programs listen on which ports. Orange "
                   "ports can be reached from other computers. Nothing is looked up online.")
    DEFAULTS = {"notify": False, "hide_ips": False}

    def __init__(self, settings):
        super().__init__(settings)
        self.addresses, self.ports, self.version = (), (), 0
        self.ports_ok = True
        self.down = self.up = 0.0
        self.hist = deque([(0.0, 0.0)] * 60, maxlen=60)
        self.showing = False
        self._net, self._known, self._new, self._names = None, None, [], {}
        self.poller = Poller(self._scan, lambda: 1.0 if self.showing else 10.0)
        self._ports_at = 0.0
        self._key = self._img = None
        self._phase, self._travel, self._frame = [0.0, 0.0], [0.0, 0.0], 0
        self._last = 0.0

    def fps(self):
        return 60.0 if self.down + self.up > 200 else 4.0

    def activate(self):
        self.showing = True
        self._net = None
        if psutil:
            self.poller.start()
            self.poller.poke()

    def deactivate(self):
        self.showing = False
        if not self.cfg["notify"]:
            self.poller.stop()

    def shutdown(self):
        self.poller.stop()

    def take_notices(self, now):
        if self.cfg["notify"] and psutil:
            self.poller.start()
        elif not self.showing:
            self.poller.stop()
        new, self._new = self._new, []
        return [(f"{name or 'A program'} opened port {port}", "Reachable from other computers", OPEN)
                for port, name in new] if self.cfg["notify"] else []

    # ------------------------------------------------------------ looking
    def _scan(self):
        now = time.time()
        if self.showing:
            stats = psutil.net_if_stats()
            found = []
            for name, addrs in psutil.net_if_addrs().items():
                kind = kind_of(name)
                if name in stats and not stats[name].isup or kind == "virtual" and name.lower().startswith(("lo", "veth")):
                    continue
                found += [(kind, name, a.address) for a in addrs
                          if a.family == socket.AF_INET and not a.address.startswith(("127.", "169.254."))]
            order = {"vpn": 0, "real": 1, "virtual": 2}
            self.addresses = tuple(sorted(found, key=lambda a: order[a[0]]))
            # a VPN's traffic also passes the real card, and containers' passes the bridge: count the real cards only
            got = [c for n, c in psutil.net_io_counters(pernic=True).items() if kind_of(n) == "real"]
            total = sum(c.bytes_recv for c in got), sum(c.bytes_sent for c in got)
            if self._net:
                dt = max(0.1, now - self._net[0])
                self.down, self.up = (max(0, total[i] - self._net[1][i]) / dt for i in (0, 1))
                self.hist.append((self.down, self.up))
            self._net = (now, total)
        if now - self._ports_at >= 4:
            self._ports_at = now
            self._scan_ports()
        self.version += 1

    def _scan_ports(self):
        found = {}
        try:
            for c in psutil.net_connections("tcp"):
                if c.status == psutil.CONN_LISTEN and c.laddr:
                    pid, wide = found.get(c.laddr.port, (None, False))
                    found[c.laddr.port] = (c.pid or pid, wide or everyone(c.laddr.ip))
            self.ports_ok = True
        except (psutil.Error, OSError):  # macOS shows these to administrators only
            self.ports_ok = False
            return
        self._names = {pid: self._names.get(pid) or self._name(pid) for pid, _ in found.values() if pid}
        ports = [(port, self._names.get(pid, ""), wide) for port, (pid, wide) in found.items()]
        self.ports = tuple(sorted(ports, key=lambda p: (not p[2], p[0])))
        wide = {p[0]: p[1] for p in ports if p[2]}
        if self._known is not None:
            self._new += [(p, n) for p, n in wide.items() if p not in self._known]
        self._known = set(wide)

    @staticmethod
    def _name(pid):
        try:
            return psutil.Process(pid).name()
        except psutil.Error:
            return ""

    # ------------------------------------------------------------ picture
    def render(self, now):
        key = (self.version, self.size, self.cfg["hide_ips"])
        if key != self._key:
            self._img, self._key = self._draw(), key
        img = self._img.copy()
        d = ImageDraw.Draw(img)
        dt, self._last = min(0.1, max(0.0, now - self._last)), now
        x0, x1 = 58, self.size[0] - 58
        self._frame += 1
        for i, (v, y, color) in enumerate(((self.up, 58, UP), (self.down, 72, DOWN))):  # packets on the wire
            if v < 200:
                continue
            self._travel[i] += dt * (25 + 22 * math.log10(v / 100))
            if self._frame % 2 == i:  # the two directions take turns, so every picture arrives complete
                self._phase[i] = self._travel[i] % GAP
            x = x0 + self._phase[i]
            while x < x1 - 6:
                px = x if i == 0 else x0 + x1 - x - 6
                d.rounded_rectangle((px, y - 2, px + 6, y + 2), radius=2, fill=color)
                x += GAP
        return img

    def _draw(self):
        w, h = self.size
        img = Image.new("RGB", (w, h), BG)
        d = ImageDraw.Draw(img)
        vpn = any(a[0] == "vpn" for a in self.addresses)
        d.text((14, 30), "Network", font=font(20, "bold"), fill=TEXT, anchor="ls")
        note, color = ("VPN on", GREEN) if vpn else ("no VPN", MUTED)
        d.text((w - 14, 30), note, font=font(14, "semibold"), fill=color, anchor="rs")
        # this computer, the wire, and the world
        d.rounded_rectangle((16, 52, 48, 73), radius=3, outline=TEXT, width=2)
        d.rectangle((24, 77, 40, 79), fill=TEXT)
        cx = w - 32
        d.ellipse((cx - 14, 51, cx + 14, 79), outline=TEXT, width=2)
        d.ellipse((cx - 6, 51, cx + 6, 79), outline=TEXT, width=1)
        d.line((cx - 14, 65, cx + 14, 65), fill=TEXT)
        for y in (58, 72):
            d.line((58, y, w - 58, y), fill=(56, 56, 56))
        f = font(14 if self.portrait else 16, "semibold")
        d.text((58, 99), "↑ " + rate(self.up), font=f, fill=UP, anchor="ls")
        d.text((w - 58, 99), "↓ " + rate(self.down), font=f, fill=DOWN, anchor="rs")
        # the last minute
        gy0, gy1 = 110, 156
        top = max(20_000.0, *(max(v) for v in self.hist))
        d.rounded_rectangle((8, gy0 - 2, w - 8, gy1 + 4), radius=8, fill=PANEL)
        for i, color in ((1, UP), (0, DOWN)):
            pts = [(14 + (w - 28) * k / 59, gy1 - (gy1 - gy0 - 4) * v[i] / top) for k, v in enumerate(self.hist)]
            if i == 0:
                d.polygon([*pts, (w - 14, gy1), (14, gy1)], fill=blend(PANEL, color, 0.22))
            d.line(pts, fill=color, width=2)

        left = (14, 182, w - 14 if self.portrait else 212)
        rows = 4 if self.portrait else 5
        d.text(left[:2], "ADDRESSES", font=font(11, "semibold"), fill=MUTED, anchor="ls")
        f = font(16, "semibold")
        for i, (kind, name, ip) in enumerate(self.addresses[:rows]):
            y = left[1] + 24 + i * 25
            color = GREEN if kind == "vpn" else TEXT if kind == "real" else MUTED
            d.text((14, y), ellipsize(name, font(13), 58), font=font(13), fill=color if kind == "vpn" else MUTED, anchor="ls")
            d.text((76, y), "•••.•••.•••" if self.cfg["hide_ips"] else ip, font=f, fill=color, anchor="ls")
        if not self.addresses:
            d.text((14, left[1] + 24), "not connected" if self.version else "looking…", font=font(15), fill=MUTED, anchor="ls")

        px, py = (14, 310) if self.portrait else (236, 182)
        d.text((px, py), "LISTENING", font=font(11, "semibold"), fill=MUTED, anchor="ls")
        shown = (h - py - 8) // 25
        if not self.ports_ok or not self.ports:
            d.text((px, py + 24), ("only visible to administrators" if not self.ports_ok else "no open ports") if self.version
                   else "looking…", font=font(15), fill=MUTED, anchor="ls")
        d.text((w - 14, py), "orange: from anywhere", font=font(11), fill=OPEN, anchor="rs")
        over = len(self.ports) - shown
        for i, (port, name, wide) in enumerate(self.ports[:shown if over <= 0 else shown - 1]):
            y = py + 24 + i * 25
            d.text((px, y), str(port), font=f, fill=OPEN if wide else TEXT, anchor="ls")
            d.text((px + 64, y), ellipsize(name or "system", font(14), w - 14 - px - 64), font=font(14), fill=MUTED, anchor="ls")
        if over > 0:
            d.text((px, py + 24 + (shown - 1) * 25), f"and {over + 1} more", font=font(14), fill=MUTED, anchor="ls")
        return img

    def build_settings(self):
        from PySide6.QtWidgets import QCheckBox
        w, form = panel(self)
        for key, label in (("notify", "Tell me when a program opens a port that other computers can reach"),
                           ("hide_ips", "Hide the addresses (for calls and recordings)")):
            box = QCheckBox(label)
            box.setChecked(self.cfg[key])
            box.toggled.connect(lambda v, k=key: self.set(k, v))
            form.addRow("", box)
        return w
