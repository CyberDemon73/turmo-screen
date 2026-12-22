"""The "Screen" page: picture, updates, auto-rotate, night schedule, device and app options."""
from PySide6.QtCore import QTime, QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSlider, QSpinBox, QTimeEdit,
                               QVBoxLayout, QWidget)

from . import autostart, integrations
from .device import TRANSITIONS
from .engine import CYCLE_MIN_SECONDS, PICTURE_DEFAULTS, alerts, cycle, night, picture, spotlight
from .settings import config_dir


def _slider(lo, hi, value, on_change, suffix=""):
    row = QHBoxLayout()
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(lo, hi)
    s.setValue(int(value))
    lbl = QLabel()
    lbl.setMinimumWidth(44)

    def changed(v):
        lbl.setText(f"{v}{suffix}")
        on_change(v)

    s.valueChanged.connect(changed)
    lbl.setText(f"{int(value)}{suffix}")
    row.addWidget(s, 1)
    row.addWidget(lbl)
    return row, s


class ScreenPanel(QWidget):
    def __init__(self, engine, settings):
        super().__init__()
        self.engine = engine
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 12, 4)
        title = QLabel("Screen")
        title.setObjectName("title")
        outer.addWidget(title)
        hint = QLabel("Deeper control of the display. Brightness, orientation and power are in the top bar.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        outer.addWidget(hint)

        cols = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        outer.addLayout(cols)
        left.addWidget(self._picture_box())
        left.addWidget(self._updates_box())
        left.addWidget(self._rotate_box())
        left.addStretch(1)
        right.addWidget(self._agents_box())
        right.addWidget(self._links_box())
        right.addWidget(self._night_box())
        right.addWidget(self._device_box())
        right.addWidget(self._app_box())
        right.addStretch(1)
        outer.addStretch(1)
        engine.statsChanged.connect(self._on_stats)

    # ------------------------------------------------------------ picture
    def _set_picture(self, key, value):
        p = self.settings.data.setdefault("picture", {})
        p[key] = value
        self.settings.save()

    def _picture_box(self):
        box = QGroupBox("Picture")
        form = QFormLayout(box)
        p = picture(self.settings)
        self._pic_widgets = {}
        for key, label, lo, hi, suffix in (("warmth", "Warmth", -100, 100, ""),
                                           ("contrast", "Contrast", 50, 150, "%"),
                                           ("saturation", "Saturation", 0, 200, "%")):
            row, s = _slider(lo, hi, p[key], lambda v, k=key: self._set_picture(k, v), suffix)
            self._pic_widgets[key] = s
            form.addRow(label + ":", row)
        for key, label in (("grayscale", "Black && white"), ("invert", "Invert colors"),
                           ("mirror", "Mirror image")):
            cb = QCheckBox(label)
            cb.setChecked(bool(p[key]))
            cb.toggled.connect(lambda v, k=key: self._set_picture(k, v))
            self._pic_widgets[key] = cb
            form.addRow("", cb)
        dither = QCheckBox("Smooth gradients (dithering)")
        dither.setToolTip("The panel shows 32-64 levels per colour, so smooth gradients can show bands.\n"
                          "Dithering mixes neighbouring shades in a fine fixed pattern to hide them.")
        dither.setChecked(bool(self.settings["dither"]))
        dither.toggled.connect(lambda v: self.settings.__setitem__("dither", v))
        form.addRow("", dither)
        reset = QPushButton("Reset picture")
        reset.clicked.connect(self._reset_picture)
        form.addRow("", reset)
        return box

    def _reset_picture(self):
        for key, default in PICTURE_DEFAULTS.items():
            w = self._pic_widgets[key]
            if isinstance(w, QCheckBox):
                w.setChecked(default)
            else:
                w.setValue(default)

    # ------------------------------------------------------------ updates
    def _updates_box(self):
        box = QGroupBox("Updates")
        form = QFormLayout(box)
        fps = QSpinBox()
        fps.setRange(1, 60)
        fps.setSuffix(" fps")
        fps.setValue(int(self.settings["max_fps"] or 60))
        fps.valueChanged.connect(lambda v: self.settings.__setitem__("max_fps", v))
        form.addRow("Max frame rate:", fps)

        refresh = QSpinBox()
        refresh.setRange(0, 120)
        refresh.setSpecialValueText("Never")
        refresh.setSuffix(" min")
        refresh.setValue(int(self.settings["refresh_minutes"] or 0))
        refresh.valueChanged.connect(lambda v: self.settings.__setitem__("refresh_minutes", v))
        refresh.setToolTip("Resend the whole picture regularly; clears any leftover glitches.")
        form.addRow("Full refresh every:", refresh)

        skip = QCheckBox("Skip invisible colour changes (smoother GIFs)")
        skip.setToolTip("Ignores ±1-step colour changes the panel can't show (e.g. GIF dithering noise).\n"
                        "Sends less data, so large animations play up to ~60% faster.")
        skip.setChecked(bool(self.settings["skip_invisible"]))
        skip.toggled.connect(lambda v: self.settings.__setitem__("skip_invisible", v))
        form.addRow("", skip)

        effect = QComboBox()
        for k, label in TRANSITIONS.items():
            effect.addItem(label, k)
        effect.setCurrentIndex(max(0, effect.findData(self.settings["transition"])))
        effect.currentIndexChanged.connect(lambda: self.settings.__setitem__("transition", effect.currentData()))
        form.addRow("Changing modes:", effect)

        self.pause = QCheckBox("Freeze screen (stop sending updates)")
        self.pause.toggled.connect(self.engine.set_paused)
        form.addRow("", self.pause)

        row = QHBoxLayout()
        redraw = QPushButton("Redraw now")
        redraw.setToolTip("Resend the whole picture")
        redraw.clicked.connect(self.engine.redraw)
        black = QPushButton("Black screen")
        black.setToolTip("Show black (combine with Freeze to keep it black)")
        black.clicked.connect(lambda: (self.pause.setChecked(True), self.engine.show_black()))
        row.addWidget(redraw)
        row.addWidget(black)
        form.addRow("", row)
        return box

    # ------------------------------------------------------------ auto-rotate
    def _set_cycle(self, key, value):
        self.settings.data.setdefault("cycle", {})[key] = value
        self.settings.save()

    def _rotate_box(self):
        box = QGroupBox("Auto-rotate")
        form = QFormLayout(box)
        c = cycle(self.settings)
        on = QCheckBox("Switch between modes by itself")
        on.setChecked(c["enabled"])
        on.toggled.connect(lambda v: self._set_cycle("enabled", v))
        form.addRow("", on)
        every = QSpinBox()
        every.setRange(CYCLE_MIN_SECONDS, 3600)
        every.setSuffix(" s")
        every.setValue(max(CYCLE_MIN_SECONDS, c["seconds"]))
        every.valueChanged.connect(lambda v: self._set_cycle("seconds", v))
        form.addRow("Every:", every)
        modes = QListWidget()
        modes.setMaximumHeight(130)
        modes.setToolTip("Tick the modes to rotate through. With none ticked, all of them take turns.")
        for m in self.engine.modes.values():
            item = QListWidgetItem(m.name)
            item.setData(Qt.ItemDataRole.UserRole, m.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if m.id in c["modes"] else Qt.CheckState.Unchecked)
            modes.addItem(item)
        modes.itemChanged.connect(lambda _: self._set_cycle("modes", [
            modes.item(i).data(Qt.ItemDataRole.UserRole) for i in range(modes.count())
            if modes.item(i).checkState() == Qt.CheckState.Checked]))
        form.addRow("Modes:", modes)
        return box

    # ------------------------------------------------------------ AI agents
    def _set_in(self, section, key, value):
        self.settings.data.setdefault(section, {})[key] = value
        self.settings.save()

    def _agents_box(self):
        box = QGroupBox("AI agents")
        form = QFormLayout(box)
        a, s = alerts(self.settings), spotlight(self.settings)
        tell = QCheckBox("Banner when Claude or opencode finishes")
        tell.setChecked(bool(a["enabled"]))
        tell.toggled.connect(lambda v: self._set_in("alerts", "enabled", v))
        form.addRow("", tell)
        least = QSpinBox()
        least.setRange(0, 3600)
        least.setSuffix(" s")
        least.setValue(int(a["min_seconds"]))
        least.valueChanged.connect(lambda v: self._set_in("alerts", "min_seconds", v))
        form.addRow("Only if it took over:", least)
        wait = QCheckBox("Fill the screen when one waits for me")
        wait.setChecked(bool(a["waiting"]))
        wait.setToolTip("Needs the connection to Claude Code or opencode below")
        wait.toggled.connect(lambda v: self._set_in("alerts", "waiting", v))
        form.addRow("", wait)
        big = QSpinBox()
        big.setRange(0, 3600)
        big.setSuffix(" s")
        big.setSpecialValueText("Only a mark in the corner")
        big.setValue(int(a["takeover"]))
        big.valueChanged.connect(lambda v: self._set_in("alerts", "takeover", v))
        form.addRow("Shrink to a mark after:", big)
        spot = QCheckBox("Spotlight: switch to the one at work")
        spot.setChecked(bool(s["enabled"]))
        spot.toggled.connect(lambda v: self._set_in("spotlight", "enabled", v))
        form.addRow("", spot)
        hold = QSpinBox()
        hold.setRange(5, 600)
        hold.setSuffix(" s")
        hold.setValue(int(s["hold"]))
        hold.valueChanged.connect(lambda v: self._set_in("spotlight", "hold", v))
        form.addRow("Go back after quiet for:", hold)
        return box

    # ------------------------------------------------------------ connections
    def _links_box(self):
        box = QGroupBox("Connections")
        form = QFormLayout(box)
        for link in integrations.all_links():
            state, button = QLabel(), QPushButton()
            state.setObjectName("hint")
            row = QHBoxLayout()
            row.addWidget(state, 1)
            row.addWidget(button)
            form.addRow(link.name + ":", row)

            def show(link=link, state=state, button=button):
                on = link.installed()
                state.setText("connected" if on else "off" if link.available() else "not found")
                button.setText("Remove…" if on else "Set up…")
                button.setEnabled(on or link.available())
            button.clicked.connect(lambda _=False, link=link, show=show: self._change_link(link, show))
            show()
        return box

    def _change_link(self, link, show):
        on = link.installed()
        text = f"Take the {link.name} connection out again?\n\nOnly what this app added is removed." if on else link.plan()
        ask = QMessageBox(QMessageBox.Icon.Question, link.name, text, QMessageBox.StandardButton.Cancel, self)
        yes = ask.addButton("Remove" if on else "Set up", QMessageBox.ButtonRole.AcceptRole)
        ask.exec()
        if ask.clickedButton() is yes:
            try:
                (link.remove if on else link.install)()
            except (integrations.Refused, OSError) as e:
                QMessageBox.warning(self, link.name, str(e))
        show()

    # ------------------------------------------------------------ night
    def _set_night(self, key, value):
        n = self.settings.data.setdefault("night", {})
        n[key] = value
        self.settings.save()

    def _night_box(self):
        box = QGroupBox("Night schedule")
        form = QFormLayout(box)
        n = night(self.settings)
        on = QCheckBox("Enabled")
        on.setChecked(bool(n["enabled"]))
        on.toggled.connect(lambda v: self._set_night("enabled", v))
        form.addRow("", on)
        times = QHBoxLayout()
        for key in ("start", "end"):
            te = QTimeEdit(QTime.fromString(n[key], "HH:mm"))
            te.setDisplayFormat("HH:mm")
            te.timeChanged.connect(lambda t, k=key: self._set_night(k, t.toString("HH:mm")))
            times.addWidget(QLabel("from" if key == "start" else "to"))
            times.addWidget(te)
        form.addRow("Time:", times)
        action = QComboBox()
        action.addItem("Dim the screen", "dim")
        action.addItem("Turn the screen off", "off")
        action.setCurrentIndex(max(0, action.findData(n["action"])))
        action.currentIndexChanged.connect(lambda: self._set_night("action", action.currentData()))
        form.addRow("Action:", action)
        row, _ = _slider(1, 100, n["brightness"], lambda v: self._set_night("brightness", v), "%")
        form.addRow("Dim to:", row)
        return box

    # ------------------------------------------------------------ device
    def _device_box(self):
        box = QGroupBox("Device")
        form = QFormLayout(box)
        self.model = QLabel("—")
        self.port = QLabel("—")
        self.rate = QLabel("—")
        self.state = QLabel("—")
        form.addRow("Model:", self.model)
        form.addRow("Port:", self.port)
        form.addRow("Data rate:", self.rate)
        form.addRow("State:", self.state)
        reboot = QPushButton("Reboot screen")
        reboot.setToolTip("Restarts the screen's firmware. Use it if the picture gets stuck or garbled.")
        reboot.clicked.connect(self._reboot)
        form.addRow("", reboot)
        return box

    def _reboot(self):
        if QMessageBox.question(self, "Reboot screen",
                                "Restart the screen? It disconnects for a few seconds and then reconnects.") \
                == QMessageBox.StandardButton.Yes:
            self.engine.reboot_screen()

    def _on_stats(self, s):
        self.model.setText(s["model"] or "—")
        self.port.setText(s["port"] or "—")
        self.rate.setText(f"{s['kbps']:.0f} KB/s · {s['updates']:.0f} updates/s · {s['frames']:.0f} complete frames/s"
                          if s["port"] else "—")
        parts = []
        if not s["power"]:
            parts.append("off (night)" if s["night"] else "off")
        elif s["night"]:
            parts.append("night dimming")
        if s["paused"]:
            parts.append("frozen")
        self.state.setText(", ".join(parts) if parts else ("showing live" if s["port"] else "—"))

    # ------------------------------------------------------------ app
    def _app_box(self):
        box = QGroupBox("App")
        form = QFormLayout(box)
        login = QCheckBox("Start at login (in the tray)")
        try:
            login.setChecked(autostart.is_enabled())
        except Exception:
            login.setEnabled(False)

        def set_login(v):
            try:
                autostart.set_enabled(v)
            except Exception as e:
                QMessageBox.warning(self, "Start at login", f"Couldn't change it: {e}")

        login.toggled.connect(set_login)
        form.addRow("", login)
        for key, label in (("tray", "Keep running in the tray when the window is closed"),
                           ("autoconnect", "Connect to the screen when the app starts")):
            cb = QCheckBox(label)
            cb.setChecked(bool(self.settings[key]))
            cb.toggled.connect(lambda v, k=key: self.settings.__setitem__(k, v))
            form.addRow("", cb)
        folder = QPushButton("Open settings and log folder")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(config_dir()))))
        form.addRow("", folder)
        return box
