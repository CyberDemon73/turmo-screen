"""Base class for display modes.

A mode renders a 480x320 PIL image (render) on the engine thread and builds a Qt
settings panel (build_settings) on the GUI thread. Simple attribute writes from the
GUI are picked up by the next rendered frame.
"""
import copy
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLabel, QListWidgetItem, QVBoxLayout, QWidget

from ..device import CMD_MS, PACKET_MS
from ..settings import coerce


class Mode:
    id = "base"
    name = "Base"
    description = ""
    DEFAULTS = {}
    group = "Tools"          # section in the app's sidebar
    panel_share = 0.4        # how much of the window's height its settings start with
    tracks_agent = False     # follows an AI agent: has watch(), busy() and take_finished()
    shows_agents = False     # already shows agents at work, so the spotlight leaves it alone
    link = (CMD_MS, PACKET_MS)  # what a command and a packet cost on the connected screen, in ms
    peers = {}               # all modes by id, for the ones that show what others know
    # Logical canvas size, set by the engine before each render: (480, 320) or (320, 480).
    size = (480, 320)

    @property
    def portrait(self):
        return self.size[1] > self.size[0]

    def __init__(self, settings):
        self.settings = settings
        self.cfg = settings.section(self.id)
        for k, v in self.DEFAULTS.items():
            self.cfg[k] = coerce(self.cfg[k], v) if k in self.cfg else copy.deepcopy(v)

    def set(self, key, value):
        self.cfg[key] = value
        self.settings.save()

    def fps(self):
        return 2.0

    def activate(self):
        pass

    def deactivate(self):
        pass

    def render(self, now):
        raise NotImplementedError

    def agents(self):
        """The two AI agents for the modes that show both: [(tracker mode, its stats, name, colour)]."""
        from ..draw import CLAWD_COLOR, MINT
        return [(self.peers[i], self.peers[i].watcher.stats, name, color)
                for i, name, color in (("tokens", "Claude", CLAWD_COLOR), ("opencode", "opencode", MINT))]

    def take_transition(self):
        """A transition this mode wants for the frame it just drew (see device.TRANSITIONS), or None."""
        return None

    def take_notices(self, now):
        """Asked once a second, whatever is on the screen: [(title, text, color)] to show as banners."""
        return []

    def commands(self, go):
        """Extra entries for the command palette: [(label, words to find it by, function)]. go(mode id) opens a mode."""
        return []

    def shutdown(self):
        """The app is closing."""

    # --- modes with tracks_agent
    def watch(self):
        """Start following the agent in the background, even while another mode is on the screen."""

    def busy(self, now):
        return False

    def take_finished(self):
        """Runs that ended since the last call: [(seconds, title, text, color)]."""
        return []

    def build_settings(self):
        w, _ = panel(self)
        return w


def panel(mode):
    """A settings panel with a title and description; returns (widget, form layout)."""
    w = QWidget()
    outer = QVBoxLayout(w)
    outer.setContentsMargins(4, 4, 12, 4)
    title = QLabel(mode.name)
    title.setObjectName("title")
    outer.addWidget(title)
    if mode.description:
        desc = QLabel(mode.description)
        desc.setWordWrap(True)
        desc.setObjectName("hint")
        outer.addWidget(desc)
    holder = QWidget()
    holder.setMaximumWidth(720)  # long rows are hard to follow on a wide window
    form = QFormLayout(holder)
    form.setContentsMargins(0, 8, 0, 0)
    form.setVerticalSpacing(9)
    outer.addWidget(holder)
    outer.addStretch(1)
    return w, form


def fill_path_list(list_widget, paths):
    """Show file paths in a QListWidget by name; the full path is the tooltip and the item's user data."""
    list_widget.clear()
    for p in paths:
        item = QListWidgetItem(Path(p).name)
        item.setToolTip(p)
        item.setData(Qt.ItemDataRole.UserRole, p)
        list_widget.addItem(item)


def selected_paths(list_widget):
    return {i.data(Qt.ItemDataRole.UserRole) for i in list_widget.selectedItems()}
