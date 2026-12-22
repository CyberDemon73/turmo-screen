"""Regenerate the README images from demo data (no real usage data, files or devices needed).

    python docs/make_screenshots.py

Writes into docs/images/.
"""
import math
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "images"
TMP = Path(tempfile.mkdtemp(prefix="turmo-screen-docs-"))
# An empty home: nothing real can end up in the pictures
os.environ.update(HOME=str(TMP), USERPROFILE=str(TMP), APPDATA=str(TMP), XDG_CONFIG_HOME=str(TMP / "config"),
                  XDG_DATA_HOME=str(TMP / "data"), CLAUDE_CONFIG_DIR=str(TMP / "claude"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402
from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication(sys.argv)

from turmoscreen import theme  # noqa: E402
from turmoscreen.draw import app_icon_image  # noqa: E402
from turmoscreen.fonts import font  # noqa: E402
from turmoscreen.modes import create_modes  # noqa: E402
from turmoscreen.settings import Settings  # noqa: E402
from turmoscreen.opencode import OpenCodeStats  # noqa: E402
from turmoscreen.usage import Stats  # noqa: E402

theme.apply(app)

BASE = datetime(2026, 11, 22, 10, 9, 32).timestamp()  # a nice time for clock hands


# ---------------------------------------------------------------- demo data
class FakeWatcher:
    def __init__(self, stats):
        self.stats = stats
        self.store = type("S", (), {"roots": [Path("~/.claude/projects")], "entries": [0] * 17311,
                                    "path": Path("~/.local/share/opencode/opencode.db")})()

    def start(self):
        pass

    def take_finished(self):
        return []


def demo_stats(active=True):
    return Stats(t_in=4_210, t_out=1_620_000, t_cw=6_400_000, t_cr=412_000_000, t_msgs=1458,
                 block_tokens=38_400_000, block_end=BASE + 3 * 3600 + 12 * 60, block_active=True,
                 burn_per_min=1_150_000, last_context=96_000, model="claude-opus-5-5",
                 last_time=BASE if active else BASE - 7 * 60,
                 days=[210e6, 168e6, 32e6, 41e6, 12e6, 9e6, 424e6],
                 day_names=["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"], loaded=True, rate_1m=1_240_000,
                 mix_1m=(3e3, 9e3, 2e5, 9e6), models=[("claude-opus-5-5", 330_000_000), ("claude-haiku-4-5", 90_000_000)])


def demo_opencode():
    return OpenCodeStats(loaded=True, t_in=9_800_000, t_out=1_450_000, t_reason=820_000, t_cr=236_000_000, t_cw=2_100_000,
                         t_msgs=812, prompts=96, sessions=4, failed=2, value=41.7, priced=True,
                         models=[("glm-5.2", 148_000_000, 22.4), ("deepseek-v4.1-flash", 71_000_000, 12.1),
                                 ("kimi-k3", 31_170_000, 7.2)],
                         tools=[("shell", 412), ("edit", 188), ("read", 167), ("grep", 74), ("webfetch", 21)],
                         hours=[0, 0, 0, 0, 0, 0, 0, 12e6, 88e6, 104e6, 46e6] + [0] * 13,
                         days=[120e6, 96e6, 188e6, 54e6, 210e6, 160e6, 250e6],
                         day_names=["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"], rate_1m=860_000, out_1m=5200,
                         mix_1m=(3e5, 4e4, 1e5, 8e6), speed=94, first_token=1.8, context=88_000, model="glm-5.2",
                         last_time=BASE, working=True, working_since=BASE - 260, project="turmo-screen")


def demo_photo():
    w, h = 1200, 800
    im = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(im)
    for y in range(h):
        a = y / h
        d.line((0, y, w, y), fill=(int(40 + 215 * a), int(30 + 110 * a), int(90 + 20 * a)))
    d.ellipse((520, 380, 760, 620), fill=(255, 214, 140))
    d.polygon([(0, 640), (260, 430), (480, 600), (700, 400), (960, 620), (1200, 470), (1200, 800), (0, 800)],
              fill=(46, 26, 60))
    d.polygon([(0, 720), (300, 600), (620, 730), (900, 610), (1200, 700), (1200, 800), (0, 800)],
              fill=(24, 14, 34))
    p = TMP / "sunset.jpg"
    im.save(p, quality=92)
    return str(p)


def demo_gif():
    frames = []
    for i in range(24):
        im = Image.new("RGB", (220, 160), (18, 24, 48))
        d = ImageDraw.Draw(im)
        x = 110 + 70 * math.cos(i / 24 * 2 * math.pi)
        y = 80 + 40 * math.sin(i / 24 * 2 * math.pi)
        d.ellipse((x - 22, y - 22, x + 22, y + 22), fill=(255, 150, 80))
        frames.append(im)
    p = TMP / "orbit.gif"
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=50, loop=0)
    return str(p)


def demo_tasks(mode, now=BASE):
    mode.cfg.update(tasks=[], history={}, xp=1240, title="Today", accent="orange")
    book = mode.book
    book.active = None
    day = datetime.fromtimestamp(now).date()
    for i, n in enumerate((3, 5, 2, 6, 4, 0, 3, 7, 1, 4, 5, 2)):
        if n:
            mode.cfg["history"][(day - timedelta(days=i + 1)).isoformat()] = [n, n * 15]
    for line in ("Morning review", "Fix login bug", "Update changelog", "Water plants"):
        book.complete(book.add(line, now), now - 3600)
    for line in ("Ship version 2.1 in 95 min !!! #release ~90m > run the tests > build the app > write the notes",
                 "Reply to client emails in 4 h #mail", "Review pull request #42 tomorrow 10:00 !!", "Call mom tomorrow 18:00 #family",
                 "Renew the domain in 5 days !!", "Read the new driver docs #release ~120m", "Plan the trip in 30 days !",
                 "Clean the desk"):
        book.add(line, now)
    first = book.tasks[4]["id"]
    book.toggle_step(first, 0)
    book.edit(first, spent=2292)
    book.start(first, now)
    book.take_launches()


class NoPoller:
    """Stands in for the background checks, so nothing of this computer gets into the pictures."""
    running = True

    def start(self):
        pass

    stop = poke = start


def demo_work(modes):
    from turmoscreen.modes.jobs import Job
    from turmoscreen.modes.repos import Repo
    for mid in ("jobs", "repos", "network", "watch", "devices"):
        modes[mid].poller = NoPoller()
    tracker = modes["jobs"].tracker
    jobs = []
    for i, (title, minutes, cpu, mem, count, agent) in enumerate((
            ("cargo build", 12.4, 742, 3.4, 9, None), ("python3 train.py", 187, 99, 6.1, 1, None),
            ("pytest", 1.7, 180, 0.4, 4, "claude"), ("ffmpeg", 34, 390, 0.6, 1, None))):
        job = Job(i, BASE - minutes * 60, agent)
        job.title, job.cpu, job.mem, job.count, job.total = title, cpu, mem * 2**30, count, 999
        job.hist.extend(cpu * (0.8 + 0.2 * math.sin(k * 0.7 + i) * math.cos(k * 0.23)) for k in range(60))
        jobs.append(job)
    tracker.jobs, tracker.version = tuple(jobs), 1
    repos = []
    for name, branch, changed, ahead, hours, subject, days in (
            ("turmo-screen", "work-modes", 6, 2, 0.4, "Add the Work modes", (0, 2, 5, 0, 1, 3, 0, 0, 4, 6, 2, 3, 5, 8)),
            ("website", "main", 0, 3, 5, "New pricing page", (1, 0, 0, 0, 2, 0, 0, 1, 0, 0, 3, 0, 0, 3)),
            ("api-server", "fix-timeouts", 2, 0, 26, "Retry on lost connections", (0, 0, 3, 1, 0, 0, 0, 2, 2, 0, 0, 1, 4, 0)),
            ("dotfiles", "main", 0, 0, 80, "Shorter prompt", (0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 2, 0, 0, 0)),
            ("notes", "main", 0, 0, 170, "Weekly notes", (0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0)),
            ("game-jam", "main", 11, 0, 400, "Prototype", (0,) * 14), ("cv", "main", 0, 0, 900, "Update", (0,) * 14),
            ("scripts", "main", 0, 0, 990, "Backup script", (0,) * 14)):
        r = Repo("/code/" + name)
        r.branch, r.changed, r.ahead, r.last, r.subject, r.days = branch, changed, ahead, BASE - hours * 3600, subject, days
        repos.append(r)
    modes["repos"].repos, modes["repos"].loaded = tuple(repos), True
    net = modes["network"]
    net.addresses = (("vpn", "tun0", "10.8.0.14"), ("real", "eth0", "192.168.1.20"), ("virtual", "docker0", "172.17.0.1"))
    net.ports = ((22, "sshd", True), (8000, "python3", True), (3000, "node", False), (5432, "postgres", False))
    net.down, net.up, net.version = 6_400_000, 410_000, 1
    net.hist.extend((6.4e6 * (0.6 + 0.4 * math.sin(k * 0.31)), 5e5 * (1.2 + math.cos(k * 0.5))) for k in range(60))
    from turmoscreen.modes.devices import Device
    seen = modes["devices"].watcher
    phones = []
    for kind, name, model, version, battery, charging, minutes, drops in (
            ("ios", "Work iPhone", "iPhone 15 Pro", "26.2", 82, True, 71, 2), ("android", "Pixel 9", "", "16", 46, False, 12, 0)):
        d = Device(name, kind, "ok", name, BASE - minutes * 60)
        d.model, d.version, d.battery, d.charging, d.drops = model, version, battery, charging, drops
        phones.append(d)
    seen.devices, seen.scanned, seen.version = tuple(phones), True, 1
    watch = modes["watch"]
    watch.cfg.update(command="df -h", every=5)
    watch.lines = ["Filesystem      Size  Used Avail Use% Mounted on", "/dev/nvme0n1p2  468G  291G  154G  66% /",
                   "tmpfs            16G  2.1M   16G   1% /dev/shm", "/dev/nvme0n1p1  511M   37M  475M   8% /boot",
                   "/dev/sda1       3.6T  2.2T  1.3T  64% /data", "backup:/srv     7.2T  5.9T  1.4T  82% /mnt/backup"]
    watch.changed, watch.at, watch.version, watch._for = {1, 4}, BASE - 3, 1, "df -h"


def setup_modes():
    st = Settings(TMP / "settings.json")
    st.data["autoconnect"] = False
    modes = create_modes(st)
    modes["tokens"].watcher = FakeWatcher(demo_stats())
    modes["opencode"].watcher = FakeWatcher(demo_opencode())
    modes["rain"].cfg["words"] = "TURMO SCREEN"
    modes["world"].cfg.update(weather="clear", season="autumn")
    demo_tasks(modes["tasks"])
    demo_work(modes)
    modes["photo"].cfg["paths"] = [demo_photo()]
    modes["gif"].cfg["paths"] = [demo_gif()]
    tm = modes["timer"]
    tm.cfg["duration"] = 25 * 60
    tm.start()
    tm.end = time.monotonic() + 15 * 60 + 42
    sw = modes["stopwatch"]
    sw.acc, sw.laps = 137.06, [75.4, 106.6, 135.5]
    modes["message"].cfg.update(text="In a meeting", theme="claude")
    return st, modes


# ---------------------------------------------------------------- framing
def bezel(img, pad=16, radius=28, shadow=26):
    w, h = img.size
    W, H = w + 2 * pad + 2 * shadow, h + 2 * pad + 2 * shadow
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((shadow, shadow + 8, W - shadow, H - shadow + 8), radius=radius,
                                         fill=(0, 0, 0, 120))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(shadow / 2)))
    d = ImageDraw.Draw(out)
    d.rounded_rectangle((shadow, shadow, W - shadow, H - shadow), radius=radius, fill=(14, 14, 16, 255),
                        outline=(70, 70, 76, 255), width=2)
    out.paste(img, (shadow + pad, shadow + pad))
    return out


def render(mode, size, now=BASE):
    mode.size = size
    if mode.id in ("photo", "gif"):  # these load in the background
        for _ in range(100):
            mode.render(now)
            time.sleep(0.1)
            if mode.id == "photo" or mode.info().endswith(("fps", ")")):
                break
    elif mode.id in ("rain", "reef", "opencode"):  # these build up over time
        for i in range(600, 0, -1):
            mode.render(now - i / 60)
    return mode.render(now).convert("RGB")


def grid(images, cols, bg=(0, 0, 0, 0), gap=8):
    w, h = images[0].size
    rows = math.ceil(len(images) / cols)
    out = Image.new("RGBA", (cols * w + (cols - 1) * gap, rows * h + (rows - 1) * gap), bg)
    for i, im in enumerate(images):
        out.alpha_composite(im, ((i % cols) * (w + gap), (i // cols) * (h + gap)))
    return out


# ---------------------------------------------------------------- outputs
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "modes").mkdir(exist_ok=True)
    st, modes = setup_modes()

    app_icon_image(512).save(OUT / "logo.png")

    landscape = {}
    for mid, m in modes.items():
        landscape[mid] = render(m, (480, 320))
        bezel(landscape[mid]).save(OUT / "modes" / f"{mid}.png")
    clock = modes["clock"]
    clock.cfg["style"] = "digital"
    landscape["clock_digital"] = render(clock, (480, 320))
    bezel(landscape["clock_digital"]).save(OUT / "modes" / "clock_digital.png")
    clock.cfg.update(style="analog", theme="light")
    bezel(render(clock, (480, 320))).save(OUT / "modes" / "clock_light.png")
    clock.cfg["theme"] = "dark"

    m = modes["tasks"]
    views = [landscape["tasks"]]
    task = m.book.get(m.book.active)
    m._launch = (task, 52, BASE)
    views.append(m.render(BASE + 1.9).copy())
    m._launch = None
    for view in ("map", "board"):
        m.cfg["view"] = view
        views.append(m.render(BASE).copy())
    m.cfg["view"] = "mission"
    grid([bezel(v) for v in views], 2).save(OUT / "tasks-views.png")

    from turmoscreen.draw import draw_progress, draw_waiting, draw_waiting_live
    needs = [draw_waiting_live(draw_waiting((480, 320), *who), who[0], 0.7, 42) for who in (
        ("claude", "Claude", "wants to run a command", "turmo-screen", 0), ("opencode", "opencode", "has a question for you", "website", 0))]
    needs.append(draw_progress(landscape["world"], "Rendering the trailer", 62, (217, 119, 87)))
    grid([bezel(v) for v in needs], 3).save(OUT / "needs-you.png")

    order = ["opencode", "arena", "tokens", "tasks", "jobs", "repos", "network", "devices", "watch", "world", "reef", "rain",
             "clock", "focus", "calendar", "clock_digital", "timer", "photo"]
    grid([bezel(landscape[k]) for k in order], 3).save(OUT / "modes-landscape.png")

    portrait = []
    for mid in ("tokens", "tasks", "repos", "world"):
        portrait.append(bezel(render(modes[mid], (320, 480))))
    clock.cfg["style"] = "digital"
    portrait.append(bezel(render(clock, (320, 480))))
    clock.cfg["style"] = "analog"
    grid(portrait, 5).save(OUT / "modes-portrait.png")

    # animated spark (one full turn of the "working" wave = 32 frames at 24 fps)
    tok = modes["tokens"]
    tok.size = (480, 320)
    frames = []
    for k in range(32):
        frames.append(bezel(tok.render(BASE + k / 24)).convert("RGB")
                      .quantize(colors=128, method=Image.Quantize.MEDIANCUT))
    frames[0].save(OUT / "tokens-live.gif", save_all=True, append_images=frames[1:], duration=42, loop=0,
                   optimize=True)

    hero(landscape["arena"], render(modes["world"], (320, 480)))
    window_shots(st, modes)
    print("Images written to", OUT)


def hero(screen_l, screen_p):
    W, H = 1280, 640
    bg = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        a = y / H
        d.line((0, y, W, y), fill=(int(22 + 20 * a), int(20 + 8 * a), int(31 + 14 * a), 255))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((700, 60, 1260, 620), fill=(255, 120, 90, 60))
    bg.alpha_composite(glow.filter(ImageFilter.GaussianBlur(90)))
    bg.alpha_composite(app_icon_image(120), (80, 150))
    d = ImageDraw.Draw(bg)
    size = 76
    while d.textlength("Turmo Screen", font=font(size, "bold")) > 530:
        size -= 2
    d.text((80, 340), "Turmo Screen", font=font(size, "bold"), fill=(255, 255, 255, 255), anchor="ls")
    for i, line in enumerate(("Turn a 3.5″ USB smart screen into a live", "dashboard for your AI agents, a tiny living",
                              "world, a clock, a GIF player and more.")):
        d.text((82, 392 + i * 36), line, font=font(26), fill=(200, 196, 210, 255), anchor="ls")
    d.text((82, 520), "Windows  ·  macOS  ·  Linux", font=font(20, "semibold"), fill=(255, 150, 100, 255),
           anchor="ls")
    bl = bezel(screen_l)
    bg.alpha_composite(bl, (W - bl.width - 30, 60))
    bp = bezel(screen_p.resize((240, 360), Image.LANCZOS), pad=12, radius=22)
    bg.alpha_composite(bp, (W - bl.width - 90, H - bp.height + 10))
    bg.save(OUT / "hero.png")


def window_shots(st, modes):
    from turmoscreen.engine import Engine
    from turmoscreen.gui import GALLERY_PAGE, SCREEN_PAGE, MainWindow

    now = time.time()  # the window runs on the real clock
    modes["tokens"].watcher.stats.last_time = now + 60
    modes["tokens"].watcher.stats.block_end = now + 3 * 3600 + 12 * 60
    demo_tasks(modes["tasks"], now)
    for job in modes["jobs"].tracker.jobs:
        job.started += now - BASE
    for repo in modes["repos"].repos:
        repo.last += now - BASE
    modes["watch"].at = now
    modes["opencode"].watcher.stats.last_time = now
    modes["opencode"].watcher.stats.working_since = now - 260
    engine = Engine(modes, st)
    win = MainWindow(engine, modes, st)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    win.resize(1180, 760)
    win.show()
    engine.start()
    win._on_status("connected", "Connected · COM6")
    win.set_connected_ui(True)
    shots = [("arena", "app-main.png"), ("tasks", "app-tasks.png"), (GALLERY_PAGE, "app-gallery.png"), (SCREEN_PAGE, "app-screen-settings.png")]

    for i in range(60):
        win.graph.add({"updates": 57 + 4 * math.sin(i * 1.7), "port": "", "frames": 0, "kbps": 0, "load": 0})
    engine.statsChanged.disconnect(win._on_stats)

    def step(i=0):
        if i > 0:
            win._on_status("connected", "Connected · COM6")
            win.fps_label.setText("60 updates/s")
            win.grab().save(str(OUT / shots[i - 1][1]))
        if i == len(shots):
            engine.stop()
            win.tray.hide()
            app.quit()
            return
        target = shots[i][0]
        win._go(target)
        QTimer.singleShot(7000 if target == GALLERY_PAGE else 1500, lambda: step(i + 1))

    QTimer.singleShot(800, step)
    app.exec()


if __name__ == "__main__":
    main()
