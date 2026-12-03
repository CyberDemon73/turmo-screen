from .calendar import CalendarMode
from .clock import ClockMode
from .focus import FocusMode
from .gif import GifMode
from .life import LifeMode
from .message import MessageMode
from .orbit import OrbitMode
from .photo import PhotoMode
from .progress import ProgressMode
from .system import SystemMode
from .tasks import TasksMode
from .timer import StopwatchMode, TimerMode
from .tokens import TokensMode

MODE_CLASSES = [TokensMode, ClockMode, CalendarMode, TasksMode, FocusMode, TimerMode, StopwatchMode, ProgressMode,
                PhotoMode, GifMode, SystemMode, MessageMode, LifeMode, OrbitMode]


def create_modes(settings):
    """Ordered {id: mode instance}."""
    return {cls.id: cls(settings) for cls in MODE_CLASSES}
