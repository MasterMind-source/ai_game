"""Platform window identity and logical/client geometry."""

import os
import shutil
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass

SPLIT_WIDTH, SPLIT_HEIGHT = 1472, 828


class WindowError(RuntimeError):
    pass


@dataclass(frozen=True)
class WindowHandle:
    pid: int
    id: int
    app_id: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class WindowGeometryState:
    handle: WindowHandle
    width: int
    height: int
    x: int | float | None = None
    y: int | float | None = None
    floating: bool | None = None
    focused: bool | None = None
    outer_rect: tuple[int, int, int, int] | None = None
    output_size: tuple[int, int] | None = None
    work_origin: tuple[int, int] | None = None

    @property
    def geometry(self) -> tuple:
        return (
            self.handle.id,
            self.width,
            self.height,
            self.x,
            self.y,
            self.floating,
            self.outer_rect,
            self.output_size,
            self.work_origin,
        )


class WindowAdapter(ABC):
    name: str
    available = True

    @abstractmethod
    def locate(self, pid: int) -> WindowHandle | None:
        """Find the window belonging to the verified process ID."""

    @abstractmethod
    def apply_split(self, window: WindowHandle) -> WindowGeometryState | None:
        """Place the identified window and read its actual state."""

    @abstractmethod
    def read_state(self, window: WindowHandle) -> WindowGeometryState | None:
        """Refresh identity and read back the current state."""

    def split_matches(self, state: WindowGeometryState) -> bool:
        return (state.width, state.height) == (SPLIT_WIDTH, SPLIT_HEIGHT)

    def read_fullscreen(self, window: WindowHandle) -> WindowGeometryState | None:
        return self.read_state(window)

    def activate_fullscreen(self, window: WindowHandle) -> None:
        """Raise the fullscreen game when the platform adapter requires it."""

    def fullscreen_matches(self, state: WindowGeometryState) -> bool:
        size = (state.width, state.height)
        return min(size) > 0 and (
            state.output_size is None or size == state.output_size
        )


class NoopWindowAdapter(WindowAdapter):
    name = "noop"
    available = False

    def locate(self, pid: int) -> None:
        return None

    def apply_split(self, window: WindowHandle) -> None:
        return None

    def read_state(self, window: WindowHandle) -> None:
        return None


def create_window_adapter(platform: str | None = None) -> WindowAdapter:
    platform = platform or sys.platform
    if platform == "win32" and sys.platform == "win32":
        from .win32 import Win32WindowAdapter

        try:
            return Win32WindowAdapter()
        except (AttributeError, OSError):
            return NoopWindowAdapter()
    if platform == "linux" and os.environ.get("NIRI_SOCKET") and shutil.which("niri"):
        from .niri import NiriWindowAdapter

        return NiriWindowAdapter()
    return NoopWindowAdapter()
