"""Win32 user32 backend. Native symbols are loaded only when instantiated."""

import ctypes
from contextlib import contextmanager
from ctypes import wintypes

from .base import SPLIT_HEIGHT, SPLIT_WIDTH, WindowAdapter, WindowError
from .base import WindowGeometryState, WindowHandle

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
GW_OWNER = 4
SWP_FLAGS = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("monitor", wintypes.RECT),
        ("work", wintypes.RECT),
        ("flags", wintypes.DWORD),
    ]


class Win32WindowAdapter(WindowAdapter):
    name = "win32"

    def __init__(self, user32=None):
        self._enum_proc = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
            wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
        )
        self.api = user32
        if user32 is None:
            self.api = ctypes.WinDLL("user32", use_last_error=True)
            self._bind_signatures()

    def _bind_signatures(self):
        hwnd, uint, boolean = wintypes.HWND, wintypes.UINT, wintypes.BOOL
        integer, handle = ctypes.c_int, wintypes.HANDLE
        rect = ctypes.POINTER(wintypes.RECT)
        dword = wintypes.DWORD
        signatures = {
            "EnumWindows": (boolean, self._enum_proc, wintypes.LPARAM),
            "GetWindowThreadProcessId": (dword, hwnd, ctypes.POINTER(dword)),
            "IsWindowVisible": (boolean, hwnd),
            "GetWindow": (hwnd, hwnd, uint),
            "GetWindowLongW": (wintypes.LONG, hwnd, integer),
            "GetMenu": (wintypes.HMENU, hwnd),
            "GetDpiForWindow": (uint, hwnd),
            "GetWindowRect": (boolean, hwnd, rect),
            "GetClientRect": (boolean, hwnd, rect),
            "GetForegroundWindow": (hwnd,),
            "MonitorFromWindow": (wintypes.HMONITOR, hwnd, dword),
            "GetMonitorInfoW": (
                boolean,
                wintypes.HMONITOR,
                ctypes.POINTER(_MonitorInfo),
            ),
            "AdjustWindowRectExForDpi": (boolean, rect, dword, boolean, dword, uint),
            "AdjustWindowRectEx": (boolean, rect, dword, boolean, dword),
            "SetWindowPos": (
                boolean,
                hwnd,
                hwnd,
                integer,
                integer,
                integer,
                integer,
                uint,
            ),
            "SetThreadDpiAwarenessContext": (handle, handle),
        }
        for name, (restype, *argtypes) in signatures.items():
            function = getattr(self.api, name, None)
            if function is not None:
                function.restype = restype
                function.argtypes = argtypes

    @contextmanager
    def _physical_coordinates(self):
        set_context = getattr(self.api, "SetThreadDpiAwarenessContext", None)
        previous = set_context(-4) if set_context else None  # Per-monitor aware v2.
        try:
            yield
        finally:
            if previous:
                set_context(previous)

    def _matches(self, hwnd: int, pid: int) -> bool:
        owner = wintypes.DWORD()
        return (
            bool(self.api.GetWindowThreadProcessId(hwnd, ctypes.byref(owner)))
            and owner.value == pid
            and self.api.IsWindowVisible(hwnd)
            and not self.api.GetWindow(hwnd, GW_OWNER)
            and not (self.api.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW)
        )

    def _rect(self, function, hwnd: int) -> wintypes.RECT:
        rect = wintypes.RECT()
        if not function(hwnd, ctypes.byref(rect)):
            raise WindowError(
                "Win32 could not read game geometry; check desktop and permissions"
            )
        return rect

    def _monitor(self, hwnd: int) -> _MonitorInfo | None:
        info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
        find = getattr(self.api, "MonitorFromWindow", None)
        read = getattr(self.api, "GetMonitorInfoW", None)
        if find and read:
            monitor = find(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            if monitor and read(monitor, ctypes.byref(info)):
                return info
        return None

    def locate(self, pid: int) -> WindowHandle | None:
        candidates = []

        @self._enum_proc
        def visit(hwnd, _):
            if self._matches(hwnd, pid):
                candidates.append(hwnd)
            return True

        if not self.api.EnumWindows(visit, 0):
            raise WindowError(
                "Win32 window enumeration failed; check desktop and permissions"
            )
        if len(candidates) > 1:
            areas = {}
            for hwnd in candidates:
                try:
                    rect = self._rect(self.api.GetClientRect, hwnd)
                except WindowError:
                    continue
                areas[hwnd] = rect.right * rect.bottom
            if not areas:
                return None
            candidates = [
                hwnd for hwnd, area in areas.items() if area == max(areas.values())
            ]
        if len(candidates) > 1:
            raise WindowError(f"Multiple Win32 windows match game PID {pid}")
        return WindowHandle(pid, candidates[0]) if candidates else None

    def read_state(self, window: WindowHandle) -> WindowGeometryState | None:
        if not self._matches(window.id, window.pid):
            window = self.locate(window.pid)
            if window is None:
                return None
        hwnd = window.id
        with self._physical_coordinates():
            outer = self._rect(self.api.GetWindowRect, hwnd)
            client = self._rect(self.api.GetClientRect, hwnd)
            monitor = self._monitor(hwnd)
        return WindowGeometryState(
            window,
            client.right - client.left,
            client.bottom - client.top,
            x=outer.left,
            y=outer.top,
            focused=self.api.GetForegroundWindow() == hwnd,
            outer_rect=(outer.left, outer.top, outer.right, outer.bottom),
            output_size=(
                monitor.monitor.right - monitor.monitor.left,
                monitor.monitor.bottom - monitor.monitor.top,
            )
            if monitor
            else None,
            work_origin=(monitor.work.left, monitor.work.top) if monitor else None,
        )

    def apply_split(self, window: WindowHandle) -> WindowGeometryState | None:
        current = self.read_state(window)
        if current is None:
            return None
        hwnd = current.handle.id
        x, y = current.work_origin or (0, 0)
        with self._physical_coordinates():
            rect = wintypes.RECT(0, 0, SPLIT_WIDTH, SPLIT_HEIGHT)
            style = self.api.GetWindowLongW(hwnd, GWL_STYLE)
            extended_style = self.api.GetWindowLongW(hwnd, GWL_EXSTYLE)
            has_menu = bool(self.api.GetMenu(hwnd))
            dpi_for_window = getattr(self.api, "GetDpiForWindow", None)
            adjust_for_dpi = getattr(self.api, "AdjustWindowRectExForDpi", None)
            dpi = dpi_for_window(hwnd) if dpi_for_window else 0
            args = (ctypes.byref(rect), style, has_menu, extended_style)
            if adjust_for_dpi and dpi:
                adjusted = adjust_for_dpi(*args, dpi)
            else:
                adjusted = self.api.AdjustWindowRectEx(*args)
            if not adjusted or not self.api.SetWindowPos(
                hwnd,
                None,
                x,
                y,
                rect.right - rect.left,
                rect.bottom - rect.top,
                SWP_FLAGS,
            ):
                raise WindowError(
                    "Win32 could not position the game; check desktop and permissions"
                )
        return self.read_state(current.handle)

    def split_matches(self, state: WindowGeometryState) -> bool:
        return super().split_matches(state) and (state.x, state.y) == (
            state.work_origin or (0, 0)
        )
