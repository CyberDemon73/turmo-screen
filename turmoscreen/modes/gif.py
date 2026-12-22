"""GIF mode: plays animated GIF / WebP / APNG files as fluidly as the panel allows (see video.py)."""
import threading
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                               QPushButton, QSpinBox)

from ..draw import message_image
from ..video import MOTION, Clip, load_clip
from .base import Mode, fill_path_list, panel, selected_paths

GIF_EXTS = {".gif", ".webp", ".png", ".apng"}
MAX_CLIPS = 2  # prepared clips kept in memory
FITS = {"smart": "Smart: biggest fluid size", "fit": "Fit the screen", "original": "Original size",
        "fill": "Fill the screen (crop)"}


def is_animated(path):
    try:
        with Image.open(path) as im:
            return bool(getattr(im, "is_animated", False))
    except Exception:
        return False


class GifMode(Mode):
    id = "gif"
    name = "GIF"
    group = "Media"
    description = ("Animated GIF, WebP and PNG files. \"Smart\" cleans up the flicker GIFs have, measures how much "
                   "changes from frame to frame, and picks the biggest size your screen can play fluidly.")
    DEFAULTS = {"paths": [], "fit": "smart", "motion": "fluid", "backdrop": False, "speed": 1.0, "switch": 30}

    def __init__(self, settings):
        super().__init__(settings)
        if self.cfg["fit"] not in FITS:  # "smooth" was the name of the automatic size before 2.0
            self.cfg["fit"] = "smart"
        if self.cfg["motion"] not in MOTION:
            self.cfg["motion"] = "fluid"
        self._clips = {}
        self._loading = {}  # key -> share done
        self._lock = threading.Lock()
        self._list_widget = None
        self._planned = self.link
        self._last_now = 0
        self._shown = None
        self._wish = None

    def set_gifs(self, paths, append=False):
        paths = [str(p) for p in paths if Path(p).suffix.lower() in GIF_EXTS]
        new = (list(self.cfg["paths"]) + paths) if append else paths
        self.set("paths", list(dict.fromkeys(new)))
        with self._lock:
            self._clips.clear()
        if self._list_widget is not None:
            self._refresh_list()

    def _current(self, now):
        paths = [p for p in self.cfg["paths"] if isinstance(p, str) and Path(p).exists()]
        if not paths:
            return None
        return paths[int(now // max(1, self.cfg["switch"])) % len(paths)]

    def _key(self, path):
        smart = self.cfg["fit"] == "smart"
        slot = lambda link: 3 * link[0] + 40 * link[1]  # noqa: E731 - time of a typical slot
        if abs(slot(self.link) / slot(self._planned) - 1) > 0.12:
            self._planned = self.link  # this screen is faster or slower than assumed: choose the size again
        return (path, self.cfg["fit"], self.size, bool(self.cfg["backdrop"]),
                (self.cfg["motion"], float(self.cfg["speed"]), self._planned) if smart else None)

    def info(self):
        """What is playing, for the settings panel."""
        path = self._current(self._last_now)
        if not path:
            return ""
        key = self._key(path)
        clip = self._clips.get(key)
        if isinstance(clip, Clip):
            return clip.info
        if key in self._loading:
            return f"Preparing… {self._loading[key] * 100:.0f}%"
        return ""

    def _clip(self, path):
        key = self._key(path)
        with self._lock:
            clip = self._clips.get(key)
            if clip is not None or key in self._loading:
                return clip
            self._loading[key] = 0.0

        def progress(share):
            self._loading[key] = share

        def work():
            try:
                c = load_clip(path, key[1], key[2], float(self.cfg["speed"]), self.cfg["motion"], self._planned,
                              key[3], progress)
            except Exception as e:
                c = e
            with self._lock:
                while len(self._clips) >= MAX_CLIPS:  # dicts keep insertion order: drop the oldest
                    del self._clips[next(iter(self._clips))]
                self._clips[key] = c
                self._loading.pop(key, None)

        threading.Thread(target=work, name="gif-loader", daemon=True).start()
        return None

    def fps(self):
        path = self._current(self._last_now)
        clip = self._clips.get(self._key(path)) if path else None
        if isinstance(clip, Clip):
            return max(1.0, min(60.0, 1000.0 / clip.min_duration * float(self.cfg["speed"])))
        return 8.0

    def take_transition(self):
        wish, self._wish = self._wish, None
        return wish

    def render(self, now):
        self._last_now = now
        path = self._current(now)
        if path is None:
            return message_image("No GIF selected", "Add GIFs in the app or drop them on the preview",
                                 size=self.size)
        clip = self._clip(path)
        if clip is None:
            share = self._loading.get(self._key(path), 0.0)
            return message_image("Preparing GIF" + (f"  {share * 100:.0f}%" if share else "…"), Path(path).name,
                                 size=self.size)
        if isinstance(clip, Exception):
            return message_image("Can't play GIF", f"{Path(path).name}: {clip}"[:80], size=self.size)
        if clip is not self._shown:
            self._wish = "iris" if self._shown is not None else None
            self._shown = clip
        return clip.frame_at(now * 1000 * float(self.cfg["speed"]))

    def _refresh_list(self):
        fill_path_list(self._list_widget, self.cfg["paths"])

    def build_settings(self):
        w, form = panel(self)
        lw = QListWidget()
        lw.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        lw.setMinimumHeight(100)
        self._list_widget = lw
        self._refresh_list()
        form.addRow(lw)

        buttons = QHBoxLayout()
        add = QPushButton("Add GIFs…")
        remove = QPushButton("Remove")
        clear = QPushButton("Clear")
        for b in (add, remove, clear):
            buttons.addWidget(b)
        form.addRow(buttons)

        def on_add():
            files, _ = QFileDialog.getOpenFileNames(w, "Choose animated images", str(Path.home()),
                                                    "Animated images (*.gif *.webp *.png *.apng)")
            if files:
                self.set_gifs(files, append=True)

        def on_remove():
            gone = selected_paths(lw)
            self.set_gifs([p for p in self.cfg["paths"] if p not in gone])

        add.clicked.connect(on_add)
        remove.clicked.connect(on_remove)
        clear.clicked.connect(lambda: self.set_gifs([]))

        fit = QComboBox()
        for k, label in FITS.items():
            fit.addItem(label, k)
        fit.setCurrentIndex(max(0, fit.findData(self.cfg["fit"])))
        form.addRow("Size:", fit)
        motion = QComboBox()
        for k, label in MOTION.items():
            motion.addItem(label, k)
        motion.setCurrentIndex(max(0, motion.findData(self.cfg["motion"])))
        motion.setToolTip("Fluid: computes the frames in between, so a 10 fps GIF can move at up to 60 fps.\n"
                          "Balanced: the file's own frame rate, as big as still arrives complete.\n"
                          "Big picture: larger; moving parts are refreshed first, the rest catches up.")
        motion.currentIndexChanged.connect(lambda: self.set("motion", motion.currentData()))
        form.addRow("Motion:", motion)

        def fit_changed():
            self.set("fit", fit.currentData())
            motion.setEnabled(fit.currentData() == "smart")

        fit.currentIndexChanged.connect(fit_changed)
        motion.setEnabled(self.cfg["fit"] == "smart")
        backdrop = QCheckBox("Blurred backdrop around the picture")
        backdrop.setChecked(bool(self.cfg["backdrop"]))
        backdrop.toggled.connect(lambda v: self.set("backdrop", v))
        form.addRow("", backdrop)
        info = QLabel()
        info.setObjectName("hint")
        form.addRow("Playing:", info)
        timer = QTimer(w)
        timer.timeout.connect(lambda: info.setText(self.info()))
        timer.start(400)

        speed = QDoubleSpinBox()
        speed.setRange(0.25, 4.0)
        speed.setSingleStep(0.25)
        speed.setSuffix("×")
        speed.setValue(float(self.cfg["speed"]))
        speed.valueChanged.connect(lambda v: self.set("speed", v))
        form.addRow("Speed:", speed)

        switch = QSpinBox()
        switch.setRange(3, 3600)
        switch.setSuffix(" s")
        switch.setValue(int(self.cfg["switch"]))
        switch.valueChanged.connect(lambda v: self.set("switch", v))
        form.addRow("Next GIF every:", switch)
        return w
