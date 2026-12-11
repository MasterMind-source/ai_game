"""Platform window adapters, serialized transitions, and HUD API contracts."""

import json
import subprocess
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sl2_arena.deck import DeckRelicDiffTracker
from sl2_arena.runner import RunOrchestrator
from sl2_arena.server import create_app
from sl2_arena.server.manager import ArenaService
from sl2_arena.window.base import WindowAdapter, WindowError
from sl2_arena.window.base import (
    WindowGeometryState,
    WindowHandle,
    create_window_adapter,
)
from sl2_arena.window.layout import LayoutController, LayoutError
from sl2_arena.window.niri import NiriWindowAdapter
from sl2_arena.window.win32 import Win32WindowAdapter


def test_niri_position_readback_and_rebuilt_window(monkeypatch):
    def window(pid, id, app_id):
        return {
            "id": id,
            "pid": pid,
            "app_id": app_id,
            "title": app_id,
            "workspace_id": 6,
            "is_focused": pid != 42,
            "is_floating": False,
            "layout": {"window_size": [900, 600], "tile_pos_in_workspace_view": None},
        }

    target = window(42, 17, "game")
    windows = [window(4, 9, "game"), window(42, 18, "other"), target]
    actions = []

    def run(args, **kwargs):
        assert args[:2] == ["niri", "msg"]
        if args[2:] == ["--json", "windows"]:
            return SimpleNamespace(stdout=json.dumps(windows))
        if args[2:] == ["--json", "workspaces"]:
            return SimpleNamespace(stdout=json.dumps([{"id": 6, "output": "DP-1"}]))
        if args[2:] == ["--json", "outputs"]:
            return SimpleNamespace(
                stdout=json.dumps(
                    {"DP-1": {"logical": {"width": 1920, "height": 1080}}}
                )
            )
        action, flag, id, *values = args[3:]
        assert flag == "--id" and int(id) == target["id"]
        assert kwargs["check"]
        actions.append((action, values))
        if action == "move-window-to-floating":
            target["is_floating"] = True
        elif action == "set-window-width":
            target["layout"]["window_size"][0] = int(values[0])
        elif action == "set-window-height":
            target["layout"]["window_size"][1] = int(values[0])
        elif action == "move-floating-window":
            target["layout"]["tile_pos_in_workspace_view"] = [0.0, 0.0]
        elif action == "focus-window":
            target["is_focused"] = True
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(WindowError, match="Multiple"):
        NiriWindowAdapter().locate(42)
    adapter = NiriWindowAdapter(app_id="game")
    handle = adapter.locate(42)
    assert handle == WindowHandle(42, 17, "game", "game")
    state = adapter.apply_split(handle)
    assert actions == [
        ("move-window-to-floating", []),
        ("set-window-width", ["1472"]),
        ("set-window-height", ["828"]),
        ("move-floating-window", ["-x", "0", "-y", "0"]),
    ]
    assert state == WindowGeometryState(handle, 1472, 828, 0, 0, True, False)
    assert not adapter.fullscreen_matches(adapter.read_fullscreen(handle))
    target["layout"]["window_size"] = [1920, 1080]
    assert not adapter.fullscreen_matches(adapter.read_fullscreen(handle))
    adapter.activate_fullscreen(handle)
    assert actions[-1] == ("focus-window", [])
    assert adapter.fullscreen_matches(adapter.read_fullscreen(handle))
    target["id"] = 20
    assert adapter.read_state(handle).handle.id == 20
    windows.remove(target)
    assert adapter.read_state(handle) is None


class FakeUser32:
    def __init__(self):
        # hwnd, pid, visible, owner, extended style
        self.windows = [
            (1, 8, True, 0, 0),
            (2, 42, False, 0, 0),
            (3, 42, True, 0, 128),
            (4, 42, True, 5, 0),
            (5, 42, True, 0, 0),
        ]
        self.rect = (30, 40, 1000, 700)
        self.client = (0, 0, 950, 620)
        self.position = None
        self.dpi = None

    def EnumWindows(self, visit, param):
        return all(visit(hwnd, param) for hwnd, *_ in self.windows)

    def GetWindowThreadProcessId(self, hwnd, owner):
        for candidate, pid, *_ in self.windows:
            if hwnd == candidate:
                owner._obj.value = pid
                return 1
        return 0

    def IsWindowVisible(self, hwnd):
        return self.windows[hwnd - 1][2]

    def GetWindow(self, hwnd, command):
        assert command == 4
        return self.windows[hwnd - 1][3]

    def GetWindowLongW(self, hwnd, flag):
        return self.windows[hwnd - 1][4] if flag == -20 else 0xCF0000

    def GetMenu(self, hwnd):
        return 0

    def GetDpiForWindow(self, hwnd):
        return 144

    @staticmethod
    def _fill(ptr, rect):
        ptr._obj.left, ptr._obj.top, ptr._obj.right, ptr._obj.bottom = rect
        return True

    def AdjustWindowRectExForDpi(self, rect, style, has_menu, exstyle, dpi):
        assert style == 0xCF0000 and has_menu is False and exstyle == 0
        self.dpi = dpi
        return self._fill(rect, (-12, -46, 1484, 840))

    def AdjustWindowRectEx(self, rect, style, has_menu, exstyle):
        return self._fill(rect, (-12, -46, 1484, 840))

    def SetWindowPos(self, hwnd, after, x, y, width, height, flags):
        self.position = (hwnd, after, x, y, width, height, flags)
        self.rect, self.client = (
            (x, y, x + width, y + height),
            (0, 0, width - 24, height - 58),
        )
        return True

    def GetWindowRect(self, hwnd, ptr):
        return self._fill(ptr, self.rect)

    def GetClientRect(self, hwnd, ptr):
        return self._fill(ptr, self.client)

    def GetForegroundWindow(self):
        return 1


@pytest.mark.parametrize("per_monitor", [True, False])
def test_win32_pid_and_frame_math(per_monitor):
    api = FakeUser32()
    if not per_monitor:
        api.AdjustWindowRectExForDpi = None
    adapter = Win32WindowAdapter(api)
    handle = adapter.locate(42)
    assert handle == WindowHandle(42, 5)
    assert adapter.locate(77) is None
    assert adapter.read_state(WindowHandle(42, 1)).handle == handle
    state = adapter.apply_split(handle)
    assert api.dpi == (144 if per_monitor else None)
    assert api.position == (5, None, 0, 0, 1496, 886, 20)
    assert state.outer_rect == (0, 0, 1496, 886)
    assert (state.width, state.height, state.focused) == (1472, 828, False)


def test_win32_uses_game_monitor_work_area():
    api = FakeUser32()
    api.MonitorFromWindow = lambda hwnd, flags: 66

    def monitor_info(handle, ptr):
        assert handle == 66
        info = ptr._obj
        info.monitor.left, info.monitor.top = -1920, -100
        info.monitor.right, info.monitor.bottom = 0, 980
        info.work.left, info.work.top = -1920, -70
        return True

    api.GetMonitorInfoW = monitor_info
    adapter = Win32WindowAdapter(api)
    state = adapter.apply_split(adapter.locate(42))
    assert api.position[2:4] == (-1920, -70)
    assert adapter.split_matches(state)
    assert state.output_size == (1920, 1080)
    assert not adapter.fullscreen_matches(state)


class FakeClient:
    def __init__(self):
        self.ready = SimpleNamespace(pid=42)
        self.mode = "windowed"
        self.calls = []
        self.fail = Counter()

    def window_mode(self, mode, **kwargs):
        self.calls.append(mode)
        if mode == "windowed":
            assert kwargs == {"width": 1472, "height": 828}
        if self.fail[mode]:
            self.fail[mode] -= 1
            raise WindowError("refused")
        self.mode = mode

    def info(self):
        return {"windowMode": self.mode}


class FakeAdapter(WindowAdapter):
    name = "test"

    def __init__(self, client):
        self.client = client

    def locate(self, pid):
        return WindowHandle(pid, 123)

    def read_state(self, handle):
        if self.client.mode == "fullscreen":
            return WindowGeometryState(handle, 1920, 1080)
        return WindowGeometryState(handle, 1472, 828, 0, 0)

    def apply_split(self, handle):
        assert self.client.mode == "windowed"
        return self.read_state(handle)


def test_layout_serialization_dedup_and_recovery():
    client = FakeClient()
    events = []
    controller = LayoutController(
        FakeAdapter(client), lambda kind, event: events.append(event)
    )
    assert controller.attach(client)["layout_version"] == 1
    client.fail["fullscreen"] = 1
    with pytest.raises(LayoutError, match="Explicit split recovery succeeded"):
        controller.request("fullscreen")
    assert controller.snapshot()["layout_mode"] == "split"
    assert controller.snapshot()["layout_version"] == 1
    assert client.calls[-2:] == ["fullscreen", "windowed"]

    both_ready = Barrier(2)
    switched = Event()
    original = client.window_mode

    def window_mode(mode, **kwargs):
        original(mode, **kwargs)
        if mode == "fullscreen":
            switched.set()
            time.sleep(0.1)

    client.window_mode = window_mode
    ui_event = {"seq": 5, "type": "layout.request", "mode": "split"}

    def full():
        both_ready.wait(timeout=2)
        return controller.request("fullscreen")

    def hotkey():
        both_ready.wait(timeout=2)
        assert switched.wait(timeout=2)
        controller.handle_ui_events([ui_event, ui_event, {**ui_event, "seq": 4}])

    with ThreadPoolExecutor(2) as pool:
        full_result, hotkey_result = pool.submit(full), pool.submit(hotkey)
        fullscreen = full_result.result(timeout=3)
        hotkey_result.result(timeout=3)
    split = controller.snapshot()
    assert client.calls[-2:] == ["fullscreen", "windowed"]
    assert split["layout_version"] == fullscreen["layout_version"] + 1
    assert events[-1]["source"] == "mod_hotkey"

    controller.request("fullscreen")
    client.fail["windowed"] = 1
    recovered = controller.system_hotkey()
    assert recovered["layout_mode"] == "split"
    assert "Explicit split recovery succeeded" in recovered["diagnostic"]
    assert client.calls[-2:] == ["windowed", "windowed"]
    assert events[-1]["source"] == "system_hotkey"

    fullscreen = controller.request("fullscreen")
    client.fail["windowed"] = 2
    with pytest.raises(LayoutError, match="Split recovery failed"):
        controller.request("split")
    assert controller.snapshot()["layout_mode"] == "fullscreen"
    assert controller.snapshot()["layout_version"] == fullscreen["layout_version"]


def test_layout_with_no_native_adapter(monkeypatch):
    monkeypatch.delenv("NIRI_SOCKET", raising=False)
    adapter = create_window_adapter("linux")
    controller = LayoutController(adapter, lambda *_: None)
    client = FakeClient()
    initial = controller.attach(client)
    assert initial["window"] is None
    assert "adjust the window manually" in initial["diagnostic"]
    assert controller.request("fullscreen")["layout_mode"] == "fullscreen"
    assert client.calls == ["windowed", "fullscreen"]


def test_native_hud_live_window_starts_fullscreen():
    rpc = FakeClient()
    rpc.identity = {"capabilities": ["hud_push"]}
    arena = ArenaService(adapter=FakeAdapter(rpc))
    arena._live_client("native", rpc)
    assert arena.layout.snapshot()["layout_mode"] == "fullscreen"
    arena.layout.handle_ui_events(
        [{"seq": 1, "type": "layout.request", "mode": "split"}]
    )
    assert arena.layout.snapshot()["layout_mode"] == "split"


def test_embedded_live_window_leaves_layout_with_godot():
    rpc = FakeClient()
    rpc.identity = {
        "capabilities": ["hud_push"],
        "embedMode": True,
        "layoutState": "split",
    }
    arena = ArenaService(adapter=FakeAdapter(rpc))
    arena._live_client("arena", rpc)
    assert arena.layout.snapshot()["layout_mode"] == "split"
    with pytest.raises(LayoutError, match="Arena hotkey"):
        arena.layout.request("fullscreen")
    arena.layout.handle_ui_events(
        [{"seq": 1, "type": "layout.request", "mode": "fullscreen"}]
    )
    assert rpc.calls == []
    arena._live_client("arena", None)
    assert arena.layout.snapshot()["diagnostic"] is None


def test_deck_relic_diff_with_duplicates():
    tracker = DeckRelicDiffTracker()

    def observe(cards, relics):
        return tracker.observe(
            {
                "player": {
                    "masterDeck": [
                        {"id": name, "upgrade": upgrade} for name, upgrade in cards
                    ],
                    "relics": [
                        {"id": name, "counter": count} for name, count in relics
                    ],
                }
            }
        )

    assert (
        observe([("A", 0), ("A", 0), ("A", 1), ("B", 0)], [("R1", 1), ("R2", 0)])
        is None
    )
    assert observe(
        [("A", 0), ("A", 1), ("A", 2), ("C", 1)], [("R1", 2), ("R3", 0)]
    ) == {
        "added_cards": [{"id": "C", "upgrade": 1}],
        "removed_cards": [{"id": "B", "upgrade": 0}],
        "upgraded_cards": [{"id": "A", "from_upgrade": 0, "to_upgrade": 2}],
        "added_relics": ["R3"],
        "removed_relics": ["R2"],
    }
    assert (
        observe([("A", 0), ("A", 1), ("A", 2), ("C", 1)], [("R1", 3), ("R3", 0)])
        is None
    )


def test_rest_and_websocket_sync_and_live_events(monkeypatch, tmp_path):
    started = Event()
    rpc = FakeClient()
    arena = ArenaService(adapter=FakeAdapter(rpc), trace_dir=tmp_path)

    def run(runner, *, max_decisions):
        assert max_decisions == 20
        callbacks = runner.callbacks
        callbacks.on_client_changed(rpc)
        callbacks.on_run_meta({"engine_run_id": "game", "pid": 42})
        callbacks.on_state_snapshot({"decisionSeq": 1})
        callbacks.on_thinking({"delta": "think"})
        callbacks.on_call_log({"tokens": {"total_tokens": 3}})
        callbacks.on_decision_committed({"action_seq": 1})
        callbacks.on_deck_relic_diff({"added_relics": ["R"]})
        started.set()
        with runner._control:
            assert runner._control.wait_for(lambda: runner._aborted, timeout=5)
        callbacks.on_client_changed(None)
        callbacks.on_run_finished({"status": "aborted"})

    monkeypatch.setattr(RunOrchestrator, "run", run)
    with (
        TestClient(create_app(arena)) as client,
        client.websocket_connect("/ws/hud") as ws,
    ):
        assert client.get("/api/health").json()["window_adapter"]["name"] == "test"
        cors = client.options(
            "/api/runs",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert cors.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
        assert client.get("/api/runs").json() == []
        assert client.get("/api/runs/missing").status_code == 404
        assert (
            client.post("/api/ui/layout", json={"mode": "fullscreen"}).status_code
            == 409
        )
        assert client.post("/api/runs", json={"mode": "replay"}).status_code == 422
        assert (
            client.post(
                "/api/runs", json={"mode": "headless", "speed": 2.5}
            ).status_code
            == 422
        )
        for mode in ("headless", "replay"):
            rejected = client.post(
                "/api/runs", json={"mode": mode, "allow_human_takeover": True}
            )
            assert rejected.status_code == 422
            assert "takeover" in rejected.json()["detail"]
        assert ws.receive_json()["layout_version"] == 0
        response = client.post(
            "/api/runs", json={"mode": "live", "seed": "seed", "max_decisions": 20}
        )
        assert response.status_code == 201
        run_id = response.json()["run_id"]
        url = f"/api/runs/{run_id}/control"
        assert started.wait(timeout=3)
        assert client.get(f"/api/runs/{run_id}").json()["state"] == {"decisionSeq": 1}
        assert client.post("/api/runs", json={"mode": "headless"}).status_code == 409
        assert client.post(url, json={"action": "pause"}).json()["status"] == "paused"
        assert (
            client.post(url, json={"action": "speed", "speed": 1.5}).json()["speed"]
            == 1.5
        )
        pacing = client.post(url, json={"action": "set_pacing", "pacing": "brisk"})
        assert pacing.status_code == 200
        assert pacing.json()["pacing"] == "brisk"
        assert client.post(url, json={"action": "resume"}).json()["status"] == "running"

        response = client.post("/api/ui/layout", json={"mode": "fullscreen"})
        assert response.status_code == 200 and response.json()["layout_version"] == 2

        def receive(kind, count):
            for _ in range(count):
                event = ws.receive_json()
                if event["type"] == kind:
                    yield event

        streamed = [ws.receive_json() for _ in range(13)]
        assert [event["seq"] for event in streamed] == sorted(
            event["seq"] for event in streamed
        )
        assert [
            event["layout_mode"]
            for event in streamed
            if event["type"] == "layout_changed"
        ] == ["split", "fullscreen"]
        assert any(
            event["type"] == "run_meta" and event["pacing"] == "brisk"
            for event in streamed
        )
        assert {
            "thinking_delta",
            "call_log_append",
            "decision_committed",
            "deck_relic_diff",
        } <= {event["type"] for event in streamed}
        with client.websocket_connect(
            "/ws/hud", headers={"origin": "http://localhost:5173"}
        ) as reconnected:
            events = {
                item["type"]: item
                for item in (reconnected.receive_json() for _ in range(3))
            }
            assert events["layout_changed"]["layout_version"] == 2
            assert events["state_snapshot"]["state"] == {"decisionSeq": 1}
            assert events["run_meta"]["run_id"] == run_id

        arena.hub.broadcast("leaderboard_update", {"leaders": []})
        assert ws.receive_json()["type"] == "leaderboard_update"
        assert client.post(url, json={"action": "abort"}).json()["status"] == "aborting"
        results = list(receive("run_finished", 3))
        assert results[0]["status"] == "aborted"
        assert client.get("/api/runs").json()[0]["status"] == "aborted"


def test_lobby_model_credentials_stay_out_of_responses(monkeypatch, tmp_path):
    monkeypatch.setenv("SL2_ARENA_LLM_MODEL", "lobby-model")
    monkeypatch.setenv("SL2_ARENA_LLM_BASE_URL", "http://127.0.0.1:1/v1")
    arena = ArenaService(trace_dir=tmp_path)
    received_keys = []

    def run(runner, *, max_decisions):
        received_keys.append(runner.agent.transport.api_key)
        runner.callbacks.on_run_finished({"status": "stopped"})

    monkeypatch.setattr(RunOrchestrator, "run", run)
    key = "test-request-only"
    with TestClient(create_app(arena)) as client:
        request = {"mode": "headless", "agent_config": {"type": "llm", "api_key": key}}
        invalid = client.post("/api/runs", json={**request, "ascension": 11})
        assert invalid.status_code == 422
        assert key not in invalid.text
        invalid_agent = client.post(
            "/api/runs", json={**request, "agent_config": {"api_key": {"value": key}}}
        )
        assert invalid_agent.status_code == 422
        assert key not in invalid_agent.text

        with client.websocket_connect("/ws/hud") as ws:
            assert ws.receive_json()["type"] == "layout_changed"
            response = client.post("/api/runs", json=request)
            assert response.status_code == 201
            assert response.json()["model"] == "lobby-model"
            assert key not in response.text
            meta, finished = ws.receive_json(), ws.receive_json()
            assert meta["model"] == "lobby-model" and key not in json.dumps(meta)
            assert finished["status"] == "stopped"
        assert key not in client.get("/api/runs").text
    assert received_keys == [key]


def test_llm_persona_api_configuration():
    def config_response(config):
        agent = config.build()
        return {
            "system_prompt": agent.system_prompt,
            "step_timeout": agent.step_timeout,
        }

    arena = SimpleNamespace(
        native_desktop=True,
        start_run=lambda request: config_response(request.agent_config),
        tournaments=SimpleNamespace(
            create=lambda request: config_response(request.agents[0])
        ),
        shutdown=lambda: None,
    )
    with TestClient(create_app(arena)) as client:
        catalog = client.get("/api/llm/personas").json()
        assert 4 <= len(catalog) <= 5 and len({item["id"] for item in catalog}) == len(
            catalog
        )
        persona = next(item for item in catalog if item["id"] == "defensive")
        assert persona.keys() == {"id", "name", "description", "prompt"}

        config = {
            "type": "llm",
            "model": "mock",
            "base_url": "http://localhost:1234/v1",
            "persona": persona["id"],
            "system_prompt": "战报用短句",
            "step_timeout": 22,
        }
        run = client.post(
            "/api/runs", json={"mode": "headless", "agent_config": config}
        )
        tournament = client.post(
            "/api/tournaments",
            json={
                "seed": "PERSONA_TEST",
                "agents": [
                    config | {"name": "甲"},
                    {"name": "乙", "type": "heuristic"},
                ],
            },
        )
        assert (run.status_code, tournament.status_code) == (201, 202)
        for response in (run, tournament):
            body = response.json()
            assert body["step_timeout"] == 22
            assert persona["prompt"] in body["system_prompt"]
            assert "战报用短句" in body["system_prompt"]
