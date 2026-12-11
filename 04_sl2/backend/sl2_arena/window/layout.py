"""One owner for REST, Mod events and system hotkey layout transitions."""

import time
from dataclasses import asdict
from threading import Lock
from typing import Literal

from ..rpc.client import Protocol04Client, ProtocolError
from .base import SPLIT_HEIGHT, SPLIT_WIDTH, WindowAdapter, WindowError
from .base import WindowGeometryState, WindowHandle

LayoutMode = Literal["split", "fullscreen"]
_LAYOUT_ERRORS = (WindowError, ProtocolError, OSError, ValueError)


class LayoutError(RuntimeError):
    def __init__(self, state: dict, diagnostic: str):
        self.state = state
        self.diagnostic = diagnostic
        super().__init__(diagnostic)


class LayoutController:
    def __init__(self, adapter: WindowAdapter, broadcast, *, settle_timeout: float = 3):
        self.adapter = adapter
        self._broadcast = broadcast
        self._settle_timeout = settle_timeout
        self._lock = Lock()
        self._client: Protocol04Client | None = None
        self._embedded = False
        self._run_id: str | None = None
        self._handle: WindowHandle | None = None
        self._window: WindowGeometryState | None = None
        self._mode: LayoutMode = "split"
        self._version = 0
        self._last_seq = 0
        self._diagnostic: str | None = None

    def _state(self) -> dict:
        return {
            "run_id": self._run_id,
            "layout_mode": self._mode,
            "layout_version": self._version,
            "window": asdict(self._window) if self._window else None,
            "diagnostic": self._diagnostic,
        }

    def snapshot(self) -> dict:
        with self._lock:
            return self._state()

    def attach(
        self,
        client: Protocol04Client,
        *,
        run_id: str | None = None,
        initial_mode: LayoutMode = "split",
    ) -> dict:
        with self._lock:
            self._client = client
            identity = getattr(client, "identity", {})
            self._embedded = identity.get("embedMode") is True
            self._run_id = run_id
            self._handle = None
            self._last_seq = 0
            if self._embedded:
                mode = (
                    "fullscreen" if identity.get("layoutState") == "full" else "split"
                )
                return self._commit(
                    mode,
                    None,
                    "run_start",
                    diagnostic="Use the Arena hotkey to change the embedded layout",
                    force=True,
                )
            return self._request(initial_mode, "run_start", force=True)

    def detach(self) -> None:
        with self._lock:
            self._client = self._handle = self._window = None
            self._embedded = False
            self._run_id = None
            self._commit("split", None, "run_end", force=True)

    def request(self, mode: LayoutMode, *, source: str = "rest") -> dict:
        with self._lock:
            return self._request(mode, source)

    def system_hotkey(self, mode: LayoutMode = "split") -> dict:
        return self.request(mode, source="system_hotkey")

    def handle_ui_events(self, events: list[dict]) -> None:
        with self._lock:
            for event in events:
                seq, mode = event.get("seq"), event.get("mode")
                if (
                    self._client is None
                    or self._embedded
                    or event.get("type") != "layout.request"
                    or type(seq) is not int
                    or seq <= self._last_seq
                    or mode not in ("split", "fullscreen")
                ):
                    continue
                self._last_seq = seq
                try:
                    self._request(mode, "mod_hotkey")
                except LayoutError as error:
                    self._broadcast(
                        "layout_changed", {**error.state, "source": "mod_hotkey"}
                    )

    def _commit(
        self,
        mode: LayoutMode,
        window: WindowGeometryState | None,
        source: str,
        *,
        diagnostic: str | None = None,
        force: bool = False,
    ) -> dict:
        diagnostic = diagnostic or (
            "Native window placement unavailable; adjust the window manually"
            if self._client and not self.adapter.available
            else None
        )
        geometry = window.geometry if window else None
        old_geometry = self._window.geometry if self._window else None
        changed = force or mode != self._mode or geometry != old_geometry
        refresh = changed or window != self._window or diagnostic != self._diagnostic
        self._mode, self._window, self._diagnostic = mode, window, diagnostic
        if changed:
            self._version += 1
        if refresh:
            self._broadcast("layout_changed", {**self._state(), "source": source})
        return self._state()

    def _request(self, mode: LayoutMode, source: str, *, force: bool = False) -> dict:
        if mode not in ("split", "fullscreen"):
            raise ValueError(f"Unknown layout mode: {mode}")
        if self._embedded:
            raise LayoutError(self._state(), self._diagnostic)
        if self._client is None:
            if mode == "split":
                return self._state()
            raise LayoutError(self._state(), "Fullscreen requires an active live run")
        try:
            return self._commit(mode, self._apply(mode), source, force=force)
        except _LAYOUT_ERRORS as first:
            # Both recovery paths explicitly restore split using Godot first.
            try:
                window = self._apply("split")
            except _LAYOUT_ERRORS as recovery:
                self._diagnostic = (
                    f"{mode} failed: {first}. Split recovery failed: {recovery}"
                )
                raise LayoutError(self._state(), self._diagnostic) from recovery
            diagnostic = f"{mode} failed: {first}. Explicit split recovery succeeded"
            state = self._commit(
                "split", window, source, diagnostic=diagnostic, force=force
            )
            if mode == "split":
                return state
            raise LayoutError(state, diagnostic) from first

    def _apply(self, mode: LayoutMode) -> WindowGeometryState | None:
        client = self._client
        expected = "fullscreen" if mode == "fullscreen" else "windowed"
        if mode == "fullscreen":
            client.window_mode(expected)
        else:
            client.window_mode(expected, width=SPLIT_WIDTH, height=SPLIT_HEIGHT)

        deadline = time.monotonic() + self._settle_timeout
        previous = None
        positioned_id = None
        diagnostic = f"Godot has not settled in {expected}"
        while True:
            if client.info().get("windowMode") == expected:
                if not self.adapter.available:
                    return None
                if self._handle is None:
                    self._handle = self.adapter.locate(client.ready.pid)
                read = (
                    self.adapter.read_fullscreen
                    if mode == "fullscreen"
                    else self.adapter.read_state
                )
                state = read(self._handle) if self._handle else None
                if state is not None:
                    self._handle = state.handle
                    if mode == "split" and positioned_id != state.handle.id:
                        state = self.adapter.apply_split(self._handle)
                        if state is not None:
                            self._handle = state.handle
                            positioned_id = state.handle.id
                    elif mode == "fullscreen" and positioned_id != state.handle.id:
                        self.adapter.activate_fullscreen(state.handle)
                        positioned_id = state.handle.id
                    if state is not None and (
                        self.adapter.split_matches(state)
                        if mode == "split"
                        else self.adapter.fullscreen_matches(state)
                    ):
                        if previous == state.geometry:
                            return state
                        previous = state.geometry
                    else:
                        previous = None
                else:
                    previous = None
                diagnostic = (
                    f"{mode} geometry did not settle for game PID {client.ready.pid}"
                )
            else:
                previous = None
            if time.monotonic() >= deadline:
                raise WindowError(diagnostic)
            time.sleep(0.06)
