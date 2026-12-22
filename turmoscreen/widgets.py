"""The window's own widgets: preview with ambient light, link graph, gallery of live modes, command palette."""
import collections
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QLineEdit, QListView, QListWidget, QListWidgetItem, QSizePolicy,
                               QVBoxLayout, QWidget)

from .modes.photo import IMAGE_EXTS
from .theme import DIM, MINT

GLOW_W, GLOW_H = 48, 32
THUMB = QSize(216, 144)


def _glow_mask():
    """Opacity of the light around the screen: strong in the middle, gone at the edges."""
    m = QImage(GLOW_W, GLOW_H, QImage.Format.Format_ARGB32_Premultiplied)
    for y in range(GLOW_H):
        for x in range(GLOW_W):
            u, v = abs(2 * (x + 0.5) / GLOW_W - 1), abs(2 * (y + 0.5) / GLOW_H - 1)
            a = max(0.0, 1 - u ** 3) * max(0.0, 1 - v ** 3)
            m.setPixelColor(x, y, QColor(0, 0, 0, int(150 * a)))
    return m


class PreviewWidget(QWidget):
    """The current frame inside a screen bezel, lighting up its surroundings. Accepts dropped pictures."""
    filesDropped = Signal(list)

    def __init__(self):
        super().__init__()
        self._img = None
        self._mask = _glow_mask()
        self.setAcceptDrops(True)
        self.setMinimumSize(300, 210)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._drag = False

    def set_image(self, img):
        self._img = img
        self.update()

    def sizeHint(self):
        return QSize(620, 430)

    def _glow(self):
        g = QImage(GLOW_W, GLOW_H, QImage.Format.Format_ARGB32_Premultiplied)
        g.fill(Qt.GlobalColor.transparent)
        small = self._img.scaled(GLOW_W // 4, GLOW_H // 4, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        p = QPainter(g)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, GLOW_W, GLOW_H), small)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.drawImage(0, 0, self._mask)
        p.end()
        return g

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pad, bezel = 26, 12
        iw, ih = (self._img.width(), self._img.height()) if self._img is not None else (480, 320)
        scale = max(0.05, min((self.width() - 2 * (pad + bezel)) / iw, (self.height() - 2 * (pad + bezel)) / ih))
        w, h = iw * scale, ih * scale
        x, y = (self.width() - w) / 2, (self.height() - h) / 2
        outer = QRectF(x - bezel, y - bezel, w + 2 * bezel, h + 2 * bezel)
        if self._img is not None:
            p.drawImage(outer.adjusted(-w * 0.22, -h * 0.22, w * 0.22, h * 0.22), self._glow())
        path = QPainterPath()
        path.addRoundedRect(outer, 16, 16)
        p.fillPath(path, QColor(10, 10, 12))
        p.setPen(QColor(70, 70, 80))
        p.drawPath(path)
        if self._img is not None:
            p.drawImage(QRectF(x, y, w, h), self._img)
        if self._drag:
            p.fillRect(QRectF(x, y, w, h), QColor(217, 119, 87, 150))
            p.setPen(QColor(255, 255, 255))
            f = p.font()
            f.setPointSize(16)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRectF(x, y, w, h), Qt.AlignmentFlag.AlignCenter, "Drop to show on the screen")

    @staticmethod
    def _paths(event):
        md = event.mimeData()
        out = []
        for u in md.urls() if md.hasUrls() else []:
            f = Path(u.toLocalFile())
            if f.is_dir():
                try:
                    out += sorted(str(c) for c in f.iterdir() if c.suffix.lower() in IMAGE_EXTS)
                except OSError:
                    pass
            elif f.suffix.lower() in IMAGE_EXTS:
                out.append(str(f))
        return out

    def _set_drag(self, on):
        self._drag = on
        self.update()

    def dragEnterEvent(self, event):
        if self._paths(event):
            self._set_drag(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, _):
        self._set_drag(False)

    def dropEvent(self, event):
        self._set_drag(False)
        paths = self._paths(event)
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)


class LinkGraph(QWidget):
    """Updates per second over the last minute."""

    def __init__(self):
        super().__init__()
        self._values = collections.deque([0.0] * 60, maxlen=60)
        self.setFixedSize(118, 34)

    def add(self, stats):
        self._values.append(stats["updates"])
        self.setToolTip(f"{stats['updates']:.0f} updates and {stats['frames']:.0f} complete frames per second\n"
                        f"{stats['kbps']:.0f} KB/s, {stats['load'] * 100:.0f}% of what the screen can take"
                        if stats["port"] else "Not connected")
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        pts = [QPointF(i * w / 59, h - 3 - min(1.0, v / 62) * (h - 7)) for i, v in enumerate(self._values)]
        line = QPainterPath(pts[0])
        for q in pts[1:]:
            line.lineTo(q)
        area = QPainterPath(line)
        area.lineTo(w, h)
        area.lineTo(0, h)
        g = QLinearGradient(0, 0, 0, h)
        top = QColor(MINT)
        top.setAlpha(110)
        g.setColorAt(0, top)
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillPath(area, g)
        p.setPen(QPen(QColor(MINT), 1.6))
        p.drawPath(line)


class Gallery(QListWidget):
    """Every mode as a card with a live picture."""
    picked = Signal(str)

    def __init__(self, modes):
        super().__init__()
        self.setObjectName("gallery")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setIconSize(THUMB)
        self._cell = QSize(THUMB.width() + 34, THUMB.height() + 58)
        self.setGridSize(self._cell)
        self.setUniformItemSizes(True)
        self._items = {}
        for m in modes.values():
            item = QListWidgetItem(QIcon(self._card(None)), m.name)
            item.setData(Qt.ItemDataRole.UserRole, m.id)
            item.setToolTip(m.description)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.addItem(item)
            self._items[m.id] = item
        self.itemClicked.connect(lambda i: self.picked.emit(i.data(Qt.ItemDataRole.UserRole)))
        self.itemActivated.connect(lambda i: self.picked.emit(i.data(Qt.ItemDataRole.UserRole)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        room = self.viewport().width() - 4  # share the width evenly between as many columns as fit
        columns = max(1, room // self._cell.width())
        self.setGridSize(QSize(max(self._cell.width(), room // columns), self._cell.height()))

    @staticmethod
    def _card(img):
        pm = QPixmap(THUMB)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, THUMB.width(), THUMB.height()), 10, 10)
        p.setClipPath(path)
        p.fillRect(pm.rect(), QColor(8, 8, 10))
        if img is not None:
            k = min(THUMB.width() / img.width(), THUMB.height() / img.height())
            w, h = img.width() * k, img.height() * k
            p.drawImage(QRectF((THUMB.width() - w) / 2, (THUMB.height() - h) / 2, w, h), img)
        p.end()
        return pm

    def set_thumb(self, mode_id, img):
        if mode_id in self._items:
            icon, pm = QIcon(), self._card(img)
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected, QIcon.Mode.Active):
                icon.addPixmap(pm, mode)  # otherwise Qt tints the picture of the selected card
            self._items[mode_id].setIcon(icon)

    def set_current(self, mode_id):
        if mode_id in self._items:
            self.setCurrentItem(self._items[mode_id])


class CommandPalette(QDialog):
    """Ctrl+K: type a few letters of a mode or an action, press Enter."""

    def __init__(self, parent, commands, capture=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("palette")
        self._commands = commands  # [(icon, label, words to find it by, function)]
        self._capture = capture    # what follows a "+" -> a command, or None
        self._chosen = None
        self.setFixedSize(520, 400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        self.box = QLineEdit()
        self.box.setPlaceholderText("Go to a mode, do something, or  + add a task tomorrow 5pm")
        self.box.installEventFilter(self)
        self.box.textChanged.connect(self._fill)
        self.box.returnPressed.connect(self._run)
        lay.addWidget(self.box)
        self.list = QListWidget()
        self.list.setIconSize(QSize(18, 18))
        self.list.itemClicked.connect(lambda _: self._run())
        lay.addWidget(self.list)
        self._fill("")

    def showEvent(self, event):
        super().showEvent(event)
        top = self.parent().mapToGlobal(self.parent().rect().center())
        self.move(top.x() - self.width() // 2, top.y() - self.height() // 2 - 60)
        self.box.setFocus()

    def _fill(self, text):
        if text.lstrip().startswith("+") and self._capture:
            command = self._capture(text.lstrip()[1:])
            self._shown = [command] if command else []
            self._list()
            return
        words = text.lower().split()
        found = [c for c in self._commands if all(w in (c[1] + " " + c[2]).lower() for w in words)]
        if words:  # names that start with what was typed come first
            found.sort(key=lambda c: not c[1].lower().startswith(words[0]))
        self._shown = found
        self._list()

    def _list(self):
        self.list.clear()
        for c in self._shown:
            self.list.addItem(QListWidgetItem(c[0], c[1]))
        self.list.setCurrentRow(0)

    def _run(self):
        row = self.list.currentRow()
        if 0 <= row < len(self._shown):
            command = self._shown[row][3]
            self.accept()
            command()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            n = self.list.count()
            if n:
                self.list.setCurrentRow((self.list.currentRow() + step) % n)
            return True
        return super().eventFilter(obj, event)


STATUS_COLORS = {"connected": MINT, "connecting": "#FFB340", "error": "#FF5F52", "disconnected": DIM}
