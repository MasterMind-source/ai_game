"""niri IPC uses compositor logical coordinates and verified game window IDs."""

import json
import subprocess
from dataclasses import replace

from .base import SPLIT_HEIGHT, SPLIT_WIDTH, WindowAdapter, WindowError
from .base import WindowGeometryState, WindowHandle


class NiriWindowAdapter(WindowAdapter):
    name = "niri"

    def __init__(self, *, app_id: str | None = None, title: str | None = None):
        self.app_id = app_id
        self.title = title

    def _msg(self, *args: str) -> str:
        # Inherit NIRI_SOCKET so requests stay in the game's compositor session.
        try:
            return subprocess.run(
                ["niri", "msg", *args],
                check=True,
                capture_output=True,
                encoding="utf-8",
                timeout=2,
            ).stdout
        except (OSError, subprocess.SubprocessError) as error:
            detail = getattr(error, "stderr", None) or str(error)
            raise WindowError(f"niri IPC: {detail.strip()}") from error

    def _query(self, name: str):
        try:
            return json.loads(self._msg("--json", name))
        except ValueError as error:
            raise WindowError(f"Invalid niri {name} response") from error

    def _find(self, pid: int, previous: WindowHandle | None = None) -> dict | None:
        app_id = previous.app_id if previous and previous.app_id else self.app_id
        matches = [
            window
            for window in self._query("windows")
            if window.get("pid") == pid
            and (app_id is None or window.get("app_id") == app_id)
        ]
        for window in matches:
            if previous and window["id"] == previous.id:
                return window
        if self.title:
            matches = [
                window for window in matches if window.get("title") == self.title
            ]
        elif previous and previous.title and len(matches) > 1:
            matches = [
                window for window in matches if window.get("title") == previous.title
            ]
        if len(matches) > 1:
            raise WindowError(f"Multiple niri windows match game PID {pid}")
        return matches[0] if matches else None

    @staticmethod
    def _handle(window: dict) -> WindowHandle:
        return WindowHandle(
            window["pid"], window["id"], window.get("app_id"), window.get("title")
        )

    def locate(self, pid: int) -> WindowHandle | None:
        window = self._find(pid)
        return self._handle(window) if window else None

    def read_state(self, window: WindowHandle) -> WindowGeometryState | None:
        current = self._find(window.pid, window)
        return self._geometry(current) if current is not None else None

    def _geometry(self, current: dict) -> WindowGeometryState:
        layout = current["layout"]
        width, height = layout["window_size"]
        pos = layout.get("tile_pos_in_workspace_view")
        offset_x, offset_y = layout.get("window_offset_in_tile", (0, 0))
        return WindowGeometryState(
            self._handle(current),
            width,
            height,
            x=pos[0] + offset_x if pos else None,
            y=pos[1] + offset_y if pos else None,
            floating=current["is_floating"],
            focused=current["is_focused"],
        )

    def read_fullscreen(self, window: WindowHandle) -> WindowGeometryState | None:
        current = self._find(window.pid, window)
        if current is None:
            return None
        workspace = next(
            (
                item
                for item in self._query("workspaces")
                if item["id"] == current["workspace_id"]
            ),
            None,
        )
        if workspace is None:
            return None
        output = self._query("outputs").get(workspace["output"], {}).get("logical")
        if output is None:
            return None
        return replace(
            self._geometry(current), output_size=(output["width"], output["height"])
        )

    def apply_split(self, window: WindowHandle) -> WindowGeometryState | None:
        current = self.read_state(window)
        if current is None:
            return None
        target = ("--id", str(current.handle.id))
        if not current.floating:
            self._msg("action", "move-window-to-floating", *target)
        self._msg("action", "set-window-width", *target, str(SPLIT_WIDTH))
        self._msg("action", "set-window-height", *target, str(SPLIT_HEIGHT))
        self._msg("action", "move-floating-window", *target, "-x", "0", "-y", "0")
        return self.read_state(current.handle)

    def activate_fullscreen(self, window: WindowHandle) -> None:
        self._msg("action", "focus-window", "--id", str(window.id))

    def fullscreen_matches(self, state: WindowGeometryState) -> bool:
        return state.focused is True and super().fullscreen_matches(state)

    def split_matches(self, state: WindowGeometryState) -> bool:
        # niri may clamp a floating window to the output's reserved work area.
        return (
            super().split_matches(state)
            and state.floating is True
            and state.x is not None
        )
