"""Main window and tray icon."""
import sys

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QPushButton, QScrollArea, QSlider, QSplitter,
                               QStackedWidget, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget)

from . import APP_NAME
from .device import ORIENTATIONS, TRANSITIONS, find_ports
from .draw import app_icon_image
from .icons import icon
from .modes import GROUPS
from .modes.gif import is_animated
from .screen_panel import ScreenPanel
from .widgets import STATUS_COLORS, CommandPalette, Gallery, LinkGraph, PreviewWidget

SCREEN_PAGE, GALLERY_PAGE = "__screen__", "__gallery__"
TRAY_RETRY_MS, TRAY_RETRIES = 1000, 30  # at login the tray can take a while to appear


_icon = None


def app_icon():
    global _icon
    if _icon is None:
        from PySide6.QtGui import QImage
        _icon = QIcon()
        for size in (16, 20, 24, 32, 40, 48, 64, 128, 256, 512):
            img = app_icon_image(size)
            q = QImage(img.tobytes("raw", "RGBA"), size, size, size * 4, QImage.Format.Format_RGBA8888).copy()
            _icon.addPixmap(QPixmap.fromImage(q))
    return _icon


class MainWindow(QMainWindow):
    def __init__(self, engine, modes, settings):
        super().__init__()
        self.engine = engine
        self.modes = modes
        self.settings = settings
        self._quitting = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1160, 780)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._side())

        main = QWidget()
        main.setObjectName("main")
        col = QVBoxLayout(main)
        col.setContentsMargins(16, 14, 16, 12)
        col.setSpacing(8)
        lay.addWidget(main, 1)
        col.addWidget(self._device_bar())

        # ---- pages: the gallery, or the preview above the settings of a mode
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.preview = PreviewWidget()
        self.preview.filesDropped.connect(self._photos_dropped)
        split.addWidget(self.preview)
        self.stack = QStackedWidget()
        self.panels = {}
        for m in modes.values():
            self._add_panel(m.id, m.build_settings())
        self._add_panel(SCREEN_PAGE, ScreenPanel(engine, settings))
        split.addWidget(self.stack)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self.split = split
        self.gallery = Gallery(modes)
        self.gallery.picked.connect(self.select_mode)
        self.pages = QStackedWidget()
        self.pages.addWidget(split)
        self.pages.addWidget(self.gallery)
        col.addWidget(self.pages, 1)

        self.sidebar.currentRowChanged.connect(self._select_row)
        self.sidebar.setCurrentRow(self._rows[engine.mode.id])

        engine.frameReady.connect(self._on_frame)
        engine.thumbReady.connect(self.gallery.set_thumb)
        engine.statusChanged.connect(self._on_status)
        engine.statsChanged.connect(self._on_stats)
        engine.modeChanged.connect(self._engine_changed_mode)
        engine.modeWanted.connect(self.select_mode)

        for m in modes.values():
            if hasattr(m, "notifier"):  # timers announce when they run out
                m.notifier.finished.connect(lambda message, m=m: self._timer_done(m, message))

        for keys, slot in (("Ctrl+K", self.open_palette), ("Ctrl+F", self.search.setFocus),
                           ("Ctrl+G", lambda: self._go(GALLERY_PAGE)),
                           ("Ctrl+Right", lambda: self._step(1)), ("Ctrl+Left", lambda: self._step(-1))):
            QShortcut(QKeySequence(keys), self, activated=slot)
        self._setup_tray()
        self._watching()

    def _add_panel(self, page, widget):
        scroll = QScrollArea()  # one each, so a short page doesn't scroll as far as the longest one
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(widget)
        self.panels[page] = scroll
        self.stack.addWidget(scroll)

    # ------------------------------------------------------------ sidebar
    def _side(self):
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(216)
        col = QVBoxLayout(side)
        col.setContentsMargins(10, 14, 6, 10)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search modes")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._pick_first)
        col.addWidget(self.search)
        self.sidebar = QListWidget()
        self.sidebar.setObjectName("modes")
        self.sidebar.setIconSize(QSize(19, 19))
        self.sidebar.setFrameShape(QFrame.Shape.NoFrame)
        self.sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        col.addWidget(self.sidebar, 1)
        self._rows = {}
        self._add_row(GALLERY_PAGE, "Gallery", "gallery")
        for group in GROUPS:
            members = [m for m in self.modes.values() if m.group == group]
            if members:
                self._add_header(group)
                for m in members:
                    self._add_row(m.id, m.name, m.id)
        self._add_header("Device")
        self._add_row(SCREEN_PAGE, "Screen", "screen")
        more = QPushButton("Commands   " + QKeySequence("Ctrl+K").toString(QKeySequence.SequenceFormat.NativeText))  # ⌘K on a Mac
        more.clicked.connect(self.open_palette)
        col.addWidget(more)
        return side

    def _add_header(self, text):
        header = QListWidgetItem(text)
        header.setFlags(Qt.ItemFlag.NoItemFlags)
        header.setSizeHint(QSize(100, 34))
        self.sidebar.addItem(header)

    def _add_row(self, page, text, icon_name):
        item = QListWidgetItem(icon(icon_name), text)
        item.setSizeHint(QSize(100, 32))
        item.setData(Qt.ItemDataRole.UserRole, page)
        self._rows[page] = self.sidebar.count()
        self.sidebar.addItem(item)

    def _filter(self, text):
        words = text.lower().split()
        header, any_visible = None, False
        for i in range(self.sidebar.count()):
            item = self.sidebar.item(i)
            page = item.data(Qt.ItemDataRole.UserRole)
            if page is None:
                if header is not None:
                    header.setHidden(not any_visible)
                header, any_visible = item, False
                continue
            m = self.modes.get(page)
            about = f"{item.text()} {m.description if m else ''} {m.group if m else ''}".lower()
            show = all(w in about for w in words)
            item.setHidden(not show)
            any_visible = any_visible or show
        if header is not None:
            header.setHidden(not any_visible)

    def _pick_first(self):
        """Enter in the search box: a name that matches wins over a description that does."""
        text = self.search.text().lower().strip()
        hits = [p for p, row in self._rows.items() if not self.sidebar.item(row).isHidden()]
        hits.sort(key=lambda p: text not in self.sidebar.item(self._rows[p]).text().lower())
        if text and hits:
            self.search.clear()
            self._go(hits[0])

    # ------------------------------------------------------------ device bar
    def _device_bar(self):
        bar = QFrame()
        bar.setObjectName("bar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 8, 12, 8)
        h.setSpacing(10)

        self.status_dot = QLabel("●")
        self.status_label = QLabel("Not connected")
        self.status_label.setMinimumWidth(80)
        self.graph = LinkGraph()
        self.fps_label = QLabel("")
        self.fps_label.setObjectName("hint")
        self.fps_label.setMinimumWidth(92)
        h.addWidget(self.status_dot)
        h.addWidget(self.status_label, 1)
        h.addWidget(self.graph)
        h.addWidget(self.fps_label)

        sun = QLabel()
        sun.setPixmap(icon("sun", 18).pixmap(18, 18))
        h.addWidget(sun)
        self.brightness = QSlider(Qt.Orientation.Horizontal)
        self.brightness.setRange(5, 100)
        self.brightness.setFixedWidth(100)
        self.brightness.setToolTip("Brightness")
        self.brightness.setValue(int(self.settings["brightness"]))
        self.brightness.valueChanged.connect(self._brightness_changed)
        h.addWidget(self.brightness)

        self.orient = QComboBox()
        self.orient.setToolTip("Orientation")
        for k, v in ORIENTATIONS.items():
            self.orient.addItem(v, k)
        self.orient.setCurrentIndex(max(0, self.orient.findData(self.settings["orientation"])))
        self.orient.currentIndexChanged.connect(self._orientation_changed)
        h.addWidget(self.orient)

        self.power = QToolButton()
        self.power.setIcon(icon("power", 18))
        self.power.setCheckable(True)
        self.power.setChecked(True)
        self.power.setToolTip("Turn the screen on or off")
        self.power.toggled.connect(self.engine.screen_power)
        h.addWidget(self.power)

        self.port_combo = QComboBox()
        self.port_combo.setMaximumWidth(150)
        self.port_combo.setToolTip("Port")
        h.addWidget(self.port_combo)
        refresh = QToolButton()
        refresh.setIcon(icon("refresh", 16))
        refresh.setToolTip("Look for screens again")
        refresh.clicked.connect(self._fill_ports)
        h.addWidget(refresh)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setCheckable(True)
        self.connect_btn.toggled.connect(self._toggle_connect)
        h.addWidget(self.connect_btn)

        self._fill_ports()
        self._on_status("disconnected", "Not connected")
        return bar

    def _fill_ports(self):
        current = self.port_combo.currentData() or self.settings["port"]
        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        self.port_combo.addItem("Auto-detect", "auto")
        for dev, desc, ok in find_ports():
            label = f"{dev} — {'Smart screen' if ok else desc}"
            self.port_combo.addItem(("✓ " if ok else "") + label, dev)
        idx = self.port_combo.findData(current)
        self.port_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.port_combo.blockSignals(False)

    def _toggle_connect(self, on):
        if on:
            port = self.port_combo.currentData() or "auto"
            self.settings["port"] = port
            self.settings["autoconnect"] = True
            self.engine.connect_port(port)
            self.connect_btn.setText("Disconnect")
        else:
            self.settings["autoconnect"] = False
            self.engine.disconnect()
            self.connect_btn.setText("Connect")

    def set_connected_ui(self, on):
        self.connect_btn.blockSignals(True)
        self.connect_btn.setChecked(on)
        self.connect_btn.setText("Disconnect" if on else "Connect")
        self.connect_btn.blockSignals(False)

    def _on_status(self, state, msg):
        self.status_dot.setStyleSheet(f"color: {STATUS_COLORS.get(state, '#9593A3')}; font-size: 16px;")
        self.status_label.setText("Connected" if state == "connected" else msg)  # the port is in the tooltip
        self.status_label.setToolTip(msg)
        if hasattr(self, "tray"):
            self.tray.setToolTip(f"{APP_NAME} — {msg}")

    def _on_stats(self, s):
        self.graph.add(s)
        self.fps_label.setText(f"{s['updates']:.0f} updates/s" if s["port"] and s["updates"] >= 1 else "")

    def _brightness_changed(self, v):
        self.settings["brightness"] = v
        self.engine.set_brightness(v)

    def _orientation_changed(self):
        o = self.orient.currentData()
        self.settings["orientation"] = o
        self.engine.set_orientation(o)

    # ------------------------------------------------------------ modes
    def _select_row(self, row):
        page = self.sidebar.item(row).data(Qt.ItemDataRole.UserRole) if row >= 0 else None
        if page is None:
            return
        gallery = page == GALLERY_PAGE
        self.pages.setCurrentIndex(1 if gallery else 0)
        self._watching()
        if gallery:
            self.gallery.set_current(self.engine.mode.id)
            return
        self.stack.setCurrentWidget(self.panels[page])
        total = sum(self.split.sizes()) or 600
        if page == SCREEN_PAGE:
            self.split.setSizes([int(total * 0.35), int(total * 0.65)])
            return  # settings page; the screen keeps showing the current mode
        share = self.modes[page].panel_share
        self.split.setSizes([int(total * (1 - share)), int(total * share)])
        self._show_mode(page)

    def _show_mode(self, mode_id):
        self.settings["mode"] = mode_id
        self.engine.set_mode(mode_id)

    def _go(self, page):
        if page in self._rows:
            self.sidebar.setCurrentRow(self._rows[page])

    def select_mode(self, mode_id):
        if mode_id in self.modes:
            self._go(mode_id)
            self._show_mode(mode_id)  # the row may already be current (after auto-rotate)

    def _step(self, by):
        ids = [p for p in self._rows if p in self.modes]
        self.select_mode(ids[(ids.index(self.settings["mode"]) + by) % len(ids)]
                         if self.settings["mode"] in ids else ids[0])

    def _engine_changed_mode(self, mode_id):
        """Auto-rotate or the spotlight moved on: follow it, unless the gallery or the Screen page is open."""
        item = self.sidebar.currentItem()
        page = item.data(Qt.ItemDataRole.UserRole) if item else None
        if page == GALLERY_PAGE:
            self.gallery.set_current(mode_id)
        if mode_id not in self.modes or page in (SCREEN_PAGE, GALLERY_PAGE):
            return
        self.sidebar.blockSignals(True)
        self.sidebar.setCurrentRow(self._rows[mode_id])
        self.sidebar.blockSignals(False)
        self.stack.setCurrentWidget(self.panels[mode_id])

    def _on_frame(self, img):
        if self.pages.currentIndex() == 0:
            self.preview.set_image(img)
        else:
            self._thumb_skip = (getattr(self, "_thumb_skip", 0) + 1) % 4
            if not self._thumb_skip:
                self.gallery.set_thumb(self.engine.mode.id, img)

    def _watching(self):
        """Tell the engine what somebody can see: a hidden window needs no preview and no thumbnails."""
        seen = self.isVisible() and not self.isMinimized()
        self.engine.preview = seen
        self.engine.set_gallery(seen and self.pages.currentIndex() == 1)

    def showEvent(self, event):
        super().showEvent(event)
        self._watching()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._watching()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self._watching()

    # ------------------------------------------------------------ commands
    def _commands(self):
        out = [(icon(m.id), m.name, f"{m.group} mode {m.description}", lambda i=m.id: self.select_mode(i))
               for m in self.modes.values()]
        for m in self.modes.values():
            out += [(icon(m.id), label, words, run) for label, words, run in m.commands(self.select_mode)]
        screen = icon("screen")
        out += [
            (icon("gallery"), "Gallery", "all modes overview", lambda: self._go(GALLERY_PAGE)),
            (screen, "Screen settings", "picture night rotate options", lambda: self._go(SCREEN_PAGE)),
            (icon("power"), "Turn the screen " + ("off" if self.power.isChecked() else "on"), "power",
             self.power.toggle),
            (icon("refresh"), "Redraw the whole picture", "refresh glitch", self.engine.redraw),
            (screen, "Disconnect" if self.connect_btn.isChecked() else "Connect", "port usb", self.connect_btn.toggle),
            (icon("message"), "Test the finish banner", "alert notification",
             lambda: self.engine.banner("Hello from Turmo Screen", "This is what a finished run looks like")),
            (icon("message"), "Test the “needs you” screen", "alert waiting agent claude", self.engine.show_waiting_demo),
            (icon("message"), "Dismiss waiting agents", "alert needs you claude opencode", self.engine.dismiss),
        ]
        out += [(icon("sun"), f"Brightness {v}%", "dim bright light", lambda v=v: self.brightness.setValue(v))
                for v in (10, 25, 50, 75, 100)]
        out += [(screen, f"Orientation: {name}", "rotate turn", lambda k=k: self.orient.setCurrentIndex(
            self.orient.findData(k))) for k, name in ORIENTATIONS.items()]
        out += [(screen, f"Transition: {name}", "effect animation", lambda k=k: self.settings.__setitem__(
            "transition", k)) for k, name in TRANSITIONS.items()]
        return out

    def open_palette(self):
        def capture(text):
            found = self.modes["tasks"].capture(text)
            return found and (icon("tasks"), found[0], "", found[1])
        CommandPalette(self, self._commands(), capture).exec()

    def _photos_dropped(self, paths):
        animated = [p for p in paths if is_animated(p)]
        stills = [p for p in paths if p not in animated]
        if stills:
            self.modes["photo"].set_photos(stills)
        if animated:
            self.modes["gif"].set_gifs(animated)
        self.select_mode("gif" if animated else "photo")

    def _timer_done(self, mode, message):
        if mode.cfg.get("beep", True):
            QApplication.beep()
            if self.tray.isVisible():
                self.tray.showMessage(APP_NAME, message, QSystemTrayIcon.MessageIcon.Information, 5000)

    # ------------------------------------------------------------ tray
    def _setup_tray(self):
        self.tray = QSystemTrayIcon(app_icon(), self)
        menu = QMenu()
        show = QAction("Show window", self)
        show.triggered.connect(self.show_normal)
        menu.addAction(show)
        modes_menu = menu.addMenu("Mode")
        for m in self.modes.values():
            a = QAction(icon(m.id, 16), m.name, self)
            a.triggered.connect(lambda _=False, mid=m.id: self.select_mode(mid))
            modes_menu.addAction(a)
        menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.quit)
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.show_normal() if reason == QSystemTrayIcon.ActivationReason.Trigger
            and sys.platform != "darwin" else None)
        self._tray_menu = menu
        self._tray_tries = 0
        self._show_tray()

    def _show_tray(self):
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
            return
        self._tray_tries += 1
        if self._tray_tries <= TRAY_RETRIES:
            QTimer.singleShot(TRAY_RETRY_MS, self._show_tray)
        elif not self.isVisible() and not self._quitting:
            self.show_normal()  # no tray on this desktop: a hidden start must not leave the app unreachable

    def show_normal(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def quit(self):
        self._quitting = True
        self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event):
        if not self._quitting and self.settings["tray"] and self.tray.isVisible():
            event.ignore()
            self.hide()
            if not self.settings["tray_hint_shown"]:
                self.tray.showMessage(APP_NAME, "Still running in the background. Use the tray icon to quit.",
                                      QSystemTrayIcon.MessageIcon.Information, 4000)
                self.settings["tray_hint_shown"] = True
            return
        self._quitting = True
        event.accept()
        QApplication.quit()
