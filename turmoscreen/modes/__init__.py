from .arena import ArenaMode
from .calendar import CalendarMode
from .clock import ClockMode
from .devices import DevicesMode
from .focus import FocusMode
from .gif import GifMode
from .jobs import JobsMode
from .life import LifeMode
from .message import MessageMode
from .network import NetworkMode
from .opencode import OpenCodeMode
from .orbit import OrbitMode
from .photo import PhotoMode
from .progress import ProgressMode
from .rain import RainMode
from .reef import ReefMode
from .repos import ReposMode
from .system import SystemMode
from .tasks import TasksMode
from .timer import StopwatchMode, TimerMode
from .tokens import TokensMode
from .watch import WatchMode
from .world import WorldMode

GROUPS = ("AI", "Work", "Time", "Ambient", "Media", "Tools")
MODE_CLASSES = [TokensMode, OpenCodeMode, ArenaMode,
                TasksMode, JobsMode, ReposMode, NetworkMode, DevicesMode, WatchMode,
                ClockMode, CalendarMode, FocusMode, TimerMode, StopwatchMode, ProgressMode,
                WorldMode, ReefMode, OrbitMode, RainMode, LifeMode,
                GifMode, PhotoMode,
                SystemMode, MessageMode]


def create_modes(settings):
    """Ordered {id: mode instance}."""
    modes = {cls.id: cls(settings) for cls in MODE_CLASSES}
    for m in modes.values():
        m.peers = modes
    return modes
