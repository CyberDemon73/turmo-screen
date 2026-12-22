from .arena import ArenaMode
from .calendar import CalendarMode
from .clock import ClockMode
from .focus import FocusMode
from .gif import GifMode
from .life import LifeMode
from .message import MessageMode
from .opencode import OpenCodeMode
from .orbit import OrbitMode
from .photo import PhotoMode
from .progress import ProgressMode
from .rain import RainMode
from .reef import ReefMode
from .system import SystemMode
from .tasks import TasksMode
from .timer import StopwatchMode, TimerMode
from .tokens import TokensMode
from .world import WorldMode

GROUPS = ("AI", "Time", "Ambient", "Media", "Tools")
MODE_CLASSES = [TokensMode, OpenCodeMode, ArenaMode,
                ClockMode, CalendarMode, FocusMode, TimerMode, StopwatchMode, ProgressMode,
                WorldMode, ReefMode, OrbitMode, RainMode, LifeMode,
                GifMode, PhotoMode,
                TasksMode, SystemMode, MessageMode]


def create_modes(settings):
    """Ordered {id: mode instance}."""
    modes = {cls.id: cls(settings) for cls in MODE_CLASSES}
    for m in modes.values():
        m.peers = modes
    return modes
