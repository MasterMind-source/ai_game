"""Desktop ownership, replay launch policy, and durable run metadata."""

import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from sl2_arena import desktop as desktop_module
from sl2_arena.desktop import DesktopSupervisor, _desktop_instance
from sl2_arena.agents.base import AgentDecision
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.agents.replay import ReplayAgent
from sl2_arena.native_hud import NativeHud
from sl2_arena.rpc.client import Protocol04Client, ProtocolError
from sl2_arena.rpc.config import PlatformProfile, RunConfig
from sl2_arena.rpc.launcher import ProcessLauncher, Ready
from sl2_arena.rpc.sandbox import SandboxDirManager
from sl2_arena.runner import RunOrchestrator
from sl2_arena.server.app import create_app
from sl2_arena.server.history import RunHistory
from sl2_arena.server.manager import ArenaService
from sl2_arena.trace import TERMINAL_FIELDS, TraceRecorder, read_trace


def wait_until(read, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := read():
            return result
        time.sleep(0.025)
    pytest.fail("Timed out waiting for the Arena")


def terminal(client, run_id):
    run = client.get(f"/api/runs/{run_id}").json()
    return run if "finished_at" in run else None


@pytest.mark.parametrize(("label_length", "log_count"), [(3, 80), (300, 40), (900, 20)])
def test_native_hud_retains_and_trims_decision_history(label_length, log_count):
    def hud_push(payload, *, run_id):
        assert run_id == observation["runId"]
        frames.append(payload)

    frames = []
    observation = {"runId": "decision-logs"}
    hud = NativeHud(SimpleNamespace(hud_push=hud_push), {"isLlm": True}, None)
    hud.thinking = "保留决策依据"
    hud.summary = "保留决策摘要"
    for seq in range(1, 86):
        hud.record_call(
            {
                "decision_seq": seq,
                "action_label": "牌" * label_length,
                "status": "ok",
            },
            observation,
        )

    hud.push(observation, paused=False, speed=1, force=True)

    (payload,) = frames
    assert len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) < 63 * 1024
    assert payload["thinking"] == hud.thinking
    assert payload["summary"]["decision"] == hud.summary
    assert [entry["actionSeq"] for entry in payload["callLogs"]] == list(
        range(85, 85 - log_count, -1)
    )
    assert [entry["actionSeq"] for entry in hud.calls] == list(range(85, 5, -1))


def test_lobby_waits_for_foreground_ready_after_return(tmp_path):
    profile = PlatformProfile()
    script = Path(__file__).with_name("fixtures") / "arena_lobby_foreground.gd"
    with SandboxDirManager(profile, parent=tmp_path) as sandbox:
        env = sandbox.environment()
        for name in (
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "NIRI_SOCKET",
            "SL2_NATIVE_HUD_GUI_TEST",
            "SL2_PERSISTENT_GUI_TEST",
        ):
            env.pop(name, None)
        env.update(NINEFOLD_PERSISTENT_HOST="1", SL2_ARENA_API_URL="")
        result = subprocess.run(
            profile.base_args() + ["--headless", "--script", str(script)],
            cwd=profile.binary.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Arena lobby foreground gate passed" in result.stdout


def test_second_desktop_cannot_open_its_own_foreground(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    with _desktop_instance():
        with pytest.raises(RuntimeError, match="already open"), _desktop_instance():
            pytest.fail("Two desktops acquired the same lock")
    with _desktop_instance():
        pass


def test_history_failure_recovery_and_secret_exclusion(tmp_path, monkeypatch):
    ready, proceed = Event(), Event()
    trace_path = tmp_path / "engine.jsonl"

    def run(runner, *, max_decisions):
        ready.set()
        assert proceed.wait(timeout=5)
        trace_path.touch()
        runner.callbacks.on_run_meta({"pid": 123, "trace_path": str(trace_path)})
        runner.callbacks.on_state_snapshot({"totalFloor": 4})
        raise RuntimeError("test engine failure")

    monkeypatch.setattr(RunOrchestrator, "run", run)
    history = tmp_path / "history.json"
    with TestClient(create_app(ArenaService(trace_dir=tmp_path))) as client:
        response = client.post(
            "/api/runs",
            json={
                "mode": "headless",
                "seed": "RECOVERY",
                "agent_config": {
                    "type": "llm",
                    "model": "offline-test",
                    "base_url": "http://127.0.0.1:1",
                    "api_key": "test-key-not-for-history",
                },
            },
        )
        assert response.status_code == 201
        run_id = response.json()["run_id"]
        assert ready.wait(timeout=5)
        assert json.loads(history.read_text())[run_id]["status"] == "starting"
        proceed.set()
        failed = wait_until(lambda: terminal(client, run_id))
        assert failed["status"] == "failed"
        assert failed["error"] == "test engine failure"
    assert "test-key-not-for-history" not in history.read_text()
    with TestClient(create_app(ArenaService(trace_dir=tmp_path))) as restarted:
        assert restarted.get("/api/health").json()["active_run_id"] is None
        data = restarted.get("/api/runs").json()[0]
        assert data["trace_path"] == str(trace_path)
        assert data["status"] == "failed"
        assert data["floor"] == 4
        assert "state" not in data


def test_history_recovers_interrupted_row(tmp_path):
    path = tmp_path / "history.json"
    history = RunHistory(path)
    history.save({"run": {"run_id": "run", "status": "running", "paused": False}})
    recovered = history.load()["run"]
    assert recovered["status"] == "failed"
    assert recovered["finished_at"]
    assert json.loads(path.read_text())["run"] == recovered
    assert list(tmp_path.iterdir()) == [path]


def test_gui_replay_uses_arena_shell_and_keeps_takeover_locked(tmp_path, monkeypatch):
    with TraceRecorder("source", tmp_path) as trace:
        trace.write(
            "trace_header",
            schema_version=1,
            run_id="source",
            effective_config={
                "rawSeed": "FLOWTEST",
                "character": "IRONCLAD",
                "acts": ["OVERGROWTH"],
                "ascension": 0,
                "startRoomMode": "Unassigned",
            },
            platform=sys.platform,
            template_hashes={},
            mod_version="test",
            fast_mode="fast",
        )
        trace.write(
            "terminal",
            **dict.fromkeys(TERMINAL_FIELDS),
            execution_status="completed",
        )
    launches = []

    def run(runner, *, max_decisions):
        launches.append(
            (
                runner.headless,
                runner.profile.arena_embed,
                runner.allow_human_takeover,
                runner.persistent_host,
                runner._waiting_start,
                runner.hold_on_end,
            )
        )
        runner.callbacks.on_run_finished({"status": "completed"})

    monkeypatch.setattr(RunOrchestrator, "run", run)
    arena = ArenaService(trace_dir=tmp_path, native_desktop=True)
    host = SimpleNamespace(identity={"capabilities": ["run_reset", "ui_view"]})
    sandbox = object()
    arena.attach_host(host, sandbox)
    with TestClient(create_app(arena)) as client:
        request = {"mode": "replay", "trace_path": str(trace.path)}
        assert (
            client.post(
                "/api/runs",
                json={**request, "replay_gui": True, "allow_human_takeover": True},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/runs", json={"mode": "headless", "replay_gui": True}
            ).status_code
            == 422
        )
        response = client.post("/api/runs", json=request)
        first = wait_until(lambda: terminal(client, response.json()["run_id"]))
        response = client.post(
            "/api/replays",
            json={
                "trace_path": str(trace.path),
                "replay_gui": True,
                "start_paused": True,
                "hold_on_end": True,
            },
        )
        assert response.status_code == 201
        second = wait_until(lambda: terminal(client, response.json()["run_id"]))
    assert launches == [
        (True, False, False, None, False, False),
        (False, True, False, (host, sandbox), True, True),
    ]
    assert first["source_trace_path"] == second["source_trace_path"] == str(trace.path)


@pytest.mark.parametrize(
    ("options", "outcome", "release"),
    [
        ({"start_paused": True, "hold_on_end": True}, "defeat", "abort"),
        ({"start_paused": True, "hold_on_end": True}, "victory", "shutdown"),
        ({}, "victory", None),
    ],
)
def test_spectator_start_and_terminal_hold(
    tmp_path, monkeypatch, options, outcome, release
):
    deciding = Event()
    resume = Event()
    reset = Event()
    pushes = []
    views = []
    initial = {
        "runId": "engine",
        "hostPhase": "in_run",
        "terminal": None,
        "decisionReady": True,
        "decisionSeq": 1,
        "observationVersion": 1,
        "awaiting": "none",
        "totalFloor": 1,
        "audit": {"rng": [], "canonicalDigest": "before"},
        "legalActions": [
            {"actionId": 0, "kind": "end_turn", "handle": "end_turn:1", "params": {}}
        ],
        "effectiveConfig": {"character": "IRONCLAD", "fastMode": "normal"},
    }
    ended = initial | {
        "hostPhase": "ended",
        "terminal": {"outcome": outcome, "totalFloor": 1},
        "decisionReady": False,
        "decisionSeq": 2,
        "legalActions": [],
        "audit": {"rng": [], "canonicalDigest": "after"},
    }

    class Host:
        identity = {
            "capabilities": ["run_reset", "ui_view", "hud_push"],
            "launchMode": "rpc",
            "platform": sys.platform,
            "version": "test",
        }
        ready = Ready(1, 1, "fixture", "0.4")
        run_id = None
        phase = "menu_ready"
        submitted = 0
        acked = 0

        def info(self, **_):
            return {"hostPhase": self.phase, "timeScale": 1.0}

        def verify_user_data(self, _):
            pass

        def ui_view(self, view, **_):
            views.append(view)

        def start(self, **_):
            self.run_id = "engine"
            self.phase = "in_run"

        def wait_for_decision_ready(self, *, after_decision_seq=None, **_):
            if after_decision_seq is None:
                return initial
            self.phase = "ended"
            return ended

        def submit(self, observation, sequence, *, action):
            assert observation == initial
            assert sequence == 1
            assert action == initial["legalActions"][0]
            self.submitted += 1

        def wait_for_settlement(self, *_args, **_kwargs):
            return {"status": "committed"}

        def observe(self, *, control_only=False, **_):
            observation = ended if self.phase == "ended" else initial
            if control_only and resume.is_set() and not self.acked:
                return observation | {
                    "hudControlEvents": [
                        {"runId": self.run_id, "seq": 1, "action": "resume"}
                    ]
                }
            return observation

        def hud_ack(self, seq):
            self.acked = seq

        def hud_push(self, payload, *, run_id):
            assert run_id == self.run_id
            pushes.append(payload)

        def run_reset(self, **_):
            self.run_id = None
            self.phase = "menu_ready"
            reset.set()

    def decide(_agent, _view):
        deciding.set()
        return AgentDecision(action_id=0)

    monkeypatch.setattr(HeuristicAgent, "decide", decide)
    arena = ArenaService(trace_dir=tmp_path, native_desktop=True)
    host = Host()
    sandbox = SimpleNamespace(
        path=tmp_path, data_dir=tmp_path, template_path=tmp_path / "template"
    )
    arena.attach_host(host, sandbox)
    with TestClient(create_app(arena)) as client:
        response = client.post("/api/runs", json={"mode": "live", **options})
        assert response.status_code == 201
        run_id = response.json()["run_id"]
        if options:
            waiting = wait_until(
                lambda: next((p for p in pushes if p["runMeta"]["waitingStart"]), None)
            )
            assert waiting["runMeta"]["paused"] is True
            assert waiting["summary"]["steps"] == 0
            assert client.get(f"/api/runs/{run_id}").json()["status"] == "paused"
            assert deciding.wait(3)
            wait_until(lambda: any(p["plannedAction"] == "结束回合" for p in pushes))
            assert host.submitted == 0
            resume.set()

        result = wait_until(lambda: terminal(client, run_id))
        assert deciding.is_set()
        assert host.submitted == 1
        assert host.acked == int(bool(options))
        assert result["status"] == "completed"
        assert result["terminal"]["outcome"] == outcome
        assert (
            read_trace(Path(result["trace_path"]))[-1]["execution_status"]
            == "completed"
        )
        timeline = json.loads(Path(result["timeline_path"]).read_text())
        assert timeline["events"][-1]["terminal"]["outcome"] == outcome
        history_path = tmp_path / "history.json"
        committed = history_path.read_bytes()
        assert json.loads(committed)[run_id]["status"] == "completed"

        if release:
            held = wait_until(
                lambda: next((p for p in pushes if p["awaitingReturn"]), None)
            )
            assert held["runMeta"]["ended"] is True
            assert held["runMeta"]["outcome"] == outcome
            assert not held["runMeta"]["waitingStart"]
            assert not reset.wait(0.3)
            assert views == ["match"]
            assert client.post("/api/runs", json={"mode": "live"}).status_code == 409
            control = f"/api/runs/{run_id}/control"
            assert client.post(control, json={"action": "pause"}).status_code == 409
            if release == "abort":
                returned = client.post(control, json={"action": "abort"})
                assert returned.status_code == 200
                assert returned.json()["status"] == "completed"
            else:
                arena.shutdown()
        assert reset.wait(3)
        wait_until(lambda: views == ["match", "lobby", "lobby"])
        assert history_path.read_bytes() == committed
        assert terminal(client, run_id) == result
        assert any(
            not p["runMeta"]["paused"] and p["summary"]["steps"] == 1 for p in pushes
        )
        if not release:
            assert not any(p["awaitingReturn"] for p in pushes)


@pytest.mark.parametrize(
    "awaiting",
    ["card", "reward", "select", "event", "rest", "shop", "map", "none", "auto"],
)
@pytest.mark.parametrize("hud_enabled", [True, False])
def test_viewer_step_preview_and_first_combat(tmp_path, awaiting, hud_enabled):
    calls, submissions, settlements, frames = [], [], [], []
    deciding, finish_decision = Event(), Event()
    action = {"actionId": 0, "kind": "end_turn", "handle": "end_turn:1", "params": {}}
    map_data = None
    if awaiting == "map":
        action = action | {
            "kind": "map_go",
            "params": {"col": 1, "row": 0, "type": "Monster"},
        }
        map_data = {"nodes": [{"col": 1, "row": 0, "type": "Monster", "children": []}]}
    initial = {
        "runId": "viewer",
        "hostPhase": "in_run",
        "terminal": None,
        "decisionReady": True,
        "decisionSeq": 1,
        "observationVersion": 1,
        "ownershipEpoch": 0,
        "controlMode": "ai",
        "awaiting": "none" if awaiting == "auto" else awaiting,
        "combat": {"inCombat": awaiting == "none"},
        "map": map_data,
        "totalFloor": 1,
        "audit": {"rng": [], "canonicalDigest": "before"},
        "legalActions": [action],
    }
    successor = initial | {
        "decisionSeq": 2,
        "observationVersion": 2,
        "awaiting": "none",
        "combat": {"inCombat": awaiting == "none"},
        "map": None,
    }
    ended = successor | {
        "decisionReady": False,
        "hostPhase": "ended",
        "terminal": {"outcome": "defeat"},
    }

    class Host:
        ready = Ready(1, 1, "fixture", "0.4")
        run_id = "viewer"
        observation = initial

        def observe(self, **_):
            return self.observation

        def submit(self, observation, sequence, **payload):
            assert observation == self.observation
            assert payload["action"] == action
            submissions.append(sequence)
            assert calls.count(observation["decisionSeq"]) == 1

        def wait_for_settlement(self, sequence, **_):
            settlements.append(sequence)
            if hud_enabled and awaiting == "auto" and sequence == 1:
                assert runner.step_once()
            return {"status": "committed"}

        def wait_for_decision_ready(self, *, after_decision_seq, **_):
            self.observation = successor if after_decision_seq == 1 else ended
            return self.observation

        def hud_push(self, frame, **_):
            frames.append(frame)

        def info(self):
            return {"timeScale": 1}

    class Agent:
        def decide(self, view):
            calls.append(view["decisionSeq"])
            if awaiting == "auto" and view["decisionSeq"] == 1:
                deciding.set()
                assert finish_decision.wait(4)
            return AgentDecision(
                action_id=0,
                decision_summary="测试计划",
                thinking="测试思考",
                top_candidates=({"action_id": 0, "score": 12.5},),
            )

    host = Host()
    runner = RunOrchestrator(Agent(), trace_dir=tmp_path)
    if hud_enabled:
        runner._hud = NativeHud(host, {}, None)
    with TraceRecorder("viewer", tmp_path) as trace:
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(
                runner._drive, host, tmp_path, trace, initial, None, None
            )
            try:
                if hud_enabled:
                    if awaiting == "auto":
                        assert deciding.wait(3)
                        assert runner.step_once()
                    finish_decision.set()
                    frame = wait_until(
                        lambda: next((p for p in frames if p["plannedAction"]), None)
                    )
                    assert submissions == []
                    assert calls == [1]
                    assert frame["runMeta"]["paused"]
                    expected_reason = {"none": "first_combat", "auto": "step"}.get(
                        awaiting, "choice"
                    )
                    assert frame["pauseReason"] == expected_reason
                    assert frame["thinking"] == "测试思考"
                    assert frame["summary"]["decision"] == "测试计划"
                    assert frame["summary"]["topCandidates"][0]["score"] == 12.5
                    if awaiting == "map":
                        assert frame["mapPlan"]["chosen"]["score"] == 12.5
                    if awaiting == "shop":
                        runner.toggle_choice_pause()
                    else:
                        assert runner.step_once()
                        if awaiting != "auto":
                            wait_until(
                                lambda: any(
                                    p["summary"]["steps"] == 1 and p["plannedAction"]
                                    for p in frames
                                )
                            )
                            assert submissions == settlements == [1]
                            assert calls == [1, 2]
                            assert frames[-1]["pauseReason"] == "step"
                            runner.resume()
                else:
                    finish_decision.set()
                assert result.result(4).decisions == 2
            finally:
                finish_decision.set()
                runner.abort()
    assert submissions == settlements == [1, 2]
    assert calls == [1, 2]
    assert not runner._first_combat_paused or (hud_enabled and awaiting == "none")


def test_choice_pause_toggle_and_first_combat_pause_are_hud_only():
    observation = {
        "decisionSeq": 1,
        "observationVersion": 1,
        "ownershipEpoch": 0,
        "decisionReady": True,
        "awaiting": "map",
        "combat": {"inCombat": False},
    }
    runner = RunOrchestrator(HeuristicAgent())
    assert runner._pace_window(observation) is False
    assert runner._paused is False
    runner._hud = object()
    assert runner._pace_window(observation) is True
    assert runner._paused is True
    assert runner.toggle_choice_pause() == {"paused": False, "pauseOnChoice": False}
    next_window = {
        **observation,
        "decisionSeq": 2,
        "observationVersion": 2,
        "awaiting": "reward",
    }
    assert runner._pace_window(next_window) is False
    assert runner._paused is False
    combat = {
        **next_window,
        "decisionSeq": 3,
        "observationVersion": 3,
        "awaiting": "none",
        "combat": {"inCombat": True},
    }
    assert runner._pace_window(combat) is True
    runner.resume()
    later_combat = {**combat, "decisionSeq": 4, "observationVersion": 4}
    assert runner._pace_window(later_combat) is False
    assert runner._first_combat_paused


@pytest.mark.parametrize("control", ["step", "resume"])
def test_waiting_start_replay_reuses_preview_once(tmp_path, control):
    action = {"actionId": 0, "kind": "end_turn", "handle": "end_turn:1", "params": {}}
    initial = {
        "runId": "viewer-replay",
        "player": {},
        "hostPhase": "in_run",
        "terminal": None,
        "decisionReady": True,
        "decisionSeq": 1,
        "observationVersion": 1,
        "ownershipEpoch": 0,
        "controlMode": "ai",
        "awaiting": "none",
        "audit": {"rng": [], "canonicalDigest": "before"},
        "legalActions": [action],
    }
    ended = initial | {
        "hostPhase": "ended",
        "terminal": {"outcome": "defeat"},
        "decisionReady": False,
        "decisionSeq": 2,
        "observationVersion": 2,
        "audit": {"rng": [], "canonicalDigest": "after"},
    }

    class Host:
        ready = Ready(1, 1, "fixture", "0.4")
        run_id = initial["runId"]
        observation = initial
        submissions = 0
        settlements = 0

        def observe(self, **_):
            return self.observation

        def submit(self, observation, sequence, **payload):
            assert observation == initial
            assert sequence == 1 and payload["action"] == action
            self.submissions += 1

        def wait_for_settlement(self, sequence, **_):
            assert sequence == 1
            self.settlements += 1
            return {"status": "committed"}

        def wait_for_decision_ready(self, **_):
            self.observation = ended
            return ended

        def info(self):
            return {"timeScale": 1}

        def hud_push(self, frame, **_):
            frames.append(frame)

    class CountingReplay(ReplayAgent):
        decide_calls = 0

        def _decide(self, observation):
            self.decide_calls += 1
            return super()._decide(observation)

    # Record a genuine runner decision/settlement pair for strict replay.
    with TraceRecorder("source", tmp_path) as source:
        source.write(
            "trace_header",
            schema_version=1,
            run_id="source",
            effective_config={},
            platform="offline",
            template_hashes={},
            mod_version="0.4",
            fast_mode="fast",
        )
        RunOrchestrator(HeuristicAgent(), trace_dir=tmp_path)._drive(
            Host(), tmp_path, source, initial, None, None
        )

    frames = []
    host = Host()
    replay = CountingReplay(source.path)
    runner = RunOrchestrator(
        replay,
        config=RunConfig(seed="VIEWER-REPLAY"),
        trace_dir=tmp_path,
        start_paused=True,
    )
    runner._hud = NativeHud(host, {}, None)
    with TraceRecorder("replay", tmp_path) as trace:
        with ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(
                runner._drive, host, tmp_path, trace, initial, None, None
            )
            try:
                frame = wait_until(
                    lambda: next(
                        (frame for frame in frames if frame["plannedAction"]), None
                    )
                )
                assert frame["pauseReason"] == "waiting_start"
                assert frame["runMeta"]["waitingStart"]
                assert host.submissions == host.settlements == replay.position == 0
                assert replay.decide_calls == 1
                runner._apply_control(host, {"action": control})
                assert result.result(4).decisions == 1
                assert replay.decide_calls == replay.position == 1
                assert host.submissions == host.settlements == 1
                assert replay.exhausted
            finally:
                runner.abort()


# Exercise the desktop launcher and real READY exchange with an offline child.
_HOST = r"""
import json, os, socket
from pathlib import Path
import sys

with socket.create_server(("127.0.0.1", 0)) as s:
    payload = dict(ok=True, pid=os.getpid(), port=s.getsockname()[1],
                   launchId=os.environ["NINEFOLD_LAUNCH_ID"], protocol="0.4",
                   capabilities=["run_reset", "ui_view"],
                   launchMode="rpc", hostPhase="menu_ready",
                   userDataDir=str(Path(os.environ["XDG_DATA_HOME"]) / "SlayTheSpire2"))
    assert os.environ["NINEFOLD_PERSISTENT_HOST"] == "1"
    assert os.environ["NINEFOLD_ARENA_EMBED"] == "1"
    print("[ninefold] READY " + json.dumps(payload), flush=True)
    Path(sys.argv[1]).write_text(json.dumps([os.getpid(), os.environ["SL2_ARENA_API_URL"]]))
    while True:
        client, _ = s.accept()
        with client, client.makefile() as stream:
            request = json.loads(stream.readline())
            client.sendall((json.dumps(payload) + "\n").encode())
            if request["cmd"] == "quit":
                break
"""


@pytest.mark.parametrize(
    "trigger", ["faulted", "shutdown-info", "heartbeat-disconnect"]
)
def test_desktop_waits_for_clean_host_exit(tmp_path, monkeypatch, trigger):
    mark = tmp_path / "host.json"
    closing, waiting = Event(), Event()
    launches, exits, forced_closes = [], [], []
    disconnected = "Ninefold closed the connection before a complete response"

    class Profile(PlatformProfile):
        def desktop_args(self):
            launches.append(True)
            return [sys.executable, "-c", _HOST, str(mark)]

    real_info = Protocol04Client.info
    real_close = ProcessLauncher.close
    desktop = DesktopSupervisor(Profile(), tmp_path / "traces")
    wait_for_exit = desktop._wait_for_clean_exit

    def info(client, *, timeout=None):
        if closing.is_set() and trigger == "heartbeat-disconnect":
            raise ConnectionError(disconnected)
        response = real_info(client, timeout=timeout)
        if closing.is_set() and trigger == "shutdown-info":
            response["shuttingDown"] = True
        return response

    def wait(host, timeout):
        assert host.process.poll() is None
        assert timeout == (
            desktop_module.HOST_SHUTDOWN_TIMEOUT
            if trigger == "shutdown-info"
            else desktop_module.HOST_EXIT_GRACE
        )
        waiting.set()
        clean = wait_for_exit(host, timeout)
        exits.append(host.process.returncode)
        return clean

    def close(host, *, grace=0, force=False):
        if force:
            forced_closes.append(host.process.pid)
        return real_close(host, grace=grace, force=force)

    monkeypatch.setattr(Protocol04Client, "info", info)
    monkeypatch.setattr(ProcessLauncher, "close", close)
    monkeypatch.setattr(desktop, "_wait_for_clean_exit", wait)
    monkeypatch.setattr(desktop_module, "HOST_HEARTBEAT_INTERVAL", 0.1)
    monkeypatch.setattr(desktop_module, "HOST_EXIT_GRACE", 1.0)
    thread = Thread(target=desktop.run)
    thread.start()
    try:
        host, _ = wait_until(lambda: desktop.arena._host)
        if trigger == "faulted":
            generation, _, _ = desktop.arena.foreground_state()
            desktop.arena.set_host_state(generation, "resetting")
            desktop.arena.set_host_state(generation, "faulted", disconnected)
        closing.set()
        assert waiting.wait(5)
        host.quit()
        thread.join(timeout=5)
        assert not thread.is_alive()
        assert exits == [0]
        assert not forced_closes
        assert len(launches) == 1
    finally:
        desktop.stopping.set()
        thread.join(timeout=10)


def test_desktop_reuses_host_with_headless_run_active(tmp_path, monkeypatch):
    mark = tmp_path / "host.json"

    class Profile(PlatformProfile):
        def desktop_args(self):
            return [sys.executable, "-c", _HOST, str(mark)]

    desktop = DesktopSupervisor(Profile(), tmp_path / "traces")
    active = Event()
    launches = []

    def run(runner, *, max_decisions):
        if runner.headless:
            assert runner.persistent_host is None
            active.set()
            with runner._control:
                assert runner._control.wait_for(lambda: runner._aborted, timeout=10)
            runner.callbacks.on_run_finished({"status": "aborted"})
        else:
            client, _ = runner.persistent_host
            launches.append(client)
            if len(launches) == 1:
                raise RuntimeError("injected startup failure")
            runner.callbacks.on_run_finished({"status": "completed"})

    monkeypatch.setattr(RunOrchestrator, "run", run)
    errors = []

    def serve():
        try:
            desktop.run()
        except Exception as error:
            errors.append(error)

    thread = Thread(target=serve)
    thread.start()
    try:
        pid, url = wait_until(
            lambda: json.loads(mark.read_text()) if mark.exists() else None
        )
        with httpx.Client(base_url=url, timeout=3, trust_env=False) as client:
            wait_until(lambda: client.get("/api/health").json()["foreground_ready"])
            assert client.get("/").status_code == 404
            background = client.post("/api/runs", json={"mode": "headless"}).json()
            assert active.wait(timeout=3)
            for seed, status in [("FAIL", "failed"), ("RUN2", "completed")]:
                response = client.post("/api/runs", json={"mode": "live", "seed": seed})
                assert response.status_code == 201
                assert (
                    wait_until(lambda: terminal(client, response.json()["run_id"]))[
                        "status"
                    ]
                    == status
                )
                assert client.get("/api/health").json()["game_pid"] == pid
            assert launches[0] is launches[1]
            launches[0].quit()
        thread.join(timeout=12)
        assert not thread.is_alive()
        assert not errors
        assert desktop.arena.get_run(background["run_id"])["status"] == "aborted"
        with pytest.raises(httpx.ConnectError):
            httpx.get(url + "/api/health", timeout=1, trust_env=False)
    finally:
        desktop.stopping.set()
        thread.join(timeout=12)


def follow_match(client, config, mode, allow):
    fields = dict(sessionMode=mode, allowHumanTakeover=allow) if mode else {}
    client.start(**config.start_fields(), **fields)
    snapshot = client.wait_for_decision_ready(include_audit=True)
    assert snapshot["allowHumanTakeover"] is (mode == "live" and allow)
    if mode == "replay":
        with pytest.raises(ProtocolError, match="ERR_TAKEOVER_DISABLED"):
            client.takeover_enter()
    agent = HeuristicAgent()
    decisions = []
    for seq in range(1, 17):
        action = agent.decide(snapshot).resolve(snapshot)
        accepted = client.submit(snapshot, seq, **action)
        settlement = client.wait_for_settlement(seq)
        successor = client.wait_for_decision_ready(
            include_audit=True, after_decision_seq=snapshot["decisionSeq"]
        )
        decisions.append(
            (
                snapshot["audit"],
                action,
                {key: value for key, value in accepted.items() if key != "runId"},
                {key: value for key, value in settlement.items() if key != "runId"},
                successor["audit"],
            )
        )
        snapshot = successor
    return decisions, snapshot


@pytest.mark.skipif(
    not os.environ.get("SL2_PERSISTENT_GUI_TEST") or not shutil.which("niri"),
    reason="requires an isolated niri display workspace",
)
def test_persistent_reset_matches_cold_headless(tmp_path):
    profile = PlatformProfile(display_driver="x11")
    config = RunConfig(seed="FLOWTEST")
    with (
        SandboxDirManager(profile) as sandbox,
        ProcessLauncher(
            sandbox, config, headless=False, desktop_api_url="http://127.0.0.1:1"
        ) as engine,
    ):
        client = Protocol04Client(engine.ready)
        try:
            assert client.info()["view"] == "lobby"
            client.run_reset()
            baseline = {
                p.relative_to(sandbox.data_dir): p.read_bytes()
                for p in sandbox.data_dir.rglob("progress.save")
            }
            assert baseline
            results = []
            for mode in ("live", "replay"):
                assert client.ui_view("match")["view"] == "match"
                decisions, snapshot = follow_match(client, config, mode, True)
                results.append(decisions)
                assert client.ui_view("lobby")["view"] == "lobby"
                client.run_reset()
                view = client.info()
                assert view["hostPhase"] == "menu_ready"
                assert view["timeScale"] == 1
                assert view["ownershipEpoch"] == 0
                assert view["pid"] == engine.ready.pid
                with pytest.raises(ProtocolError):
                    client.request(
                        "action.status", runId=snapshot["runId"], actionSeq=1
                    )
                for name, content in baseline.items():
                    assert (sandbox.data_dir / name).read_bytes() == content
            with (
                SandboxDirManager(profile) as cold_sandbox,
                ProcessLauncher(cold_sandbox, config) as cold,
            ):
                cold_client = Protocol04Client(cold.ready)
                try:
                    results.append(follow_match(cold_client, config, None, False)[0])
                    assert results[0] == results[1] == results[2]
                finally:
                    cold_client.quit()
                    cold.close(grace=3)
                assert cold.process.returncode == 0
        finally:
            client.quit()
            engine.close(grace=5)
        assert engine.process.returncode == 0
        (tmp_path / "determinism.json").write_text(
            json.dumps(
                {
                    "persistent_pid": engine.ready.pid,
                    "cold_pid": cold.ready.pid,
                    "runs": results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


@pytest.mark.parametrize(
    "phase", ["booting", "starting", "in_run", "ended", "run_lost", "start_failed"]
)
def test_foreground_abort_converges_on_same_host(phase, tmp_path, monkeypatch):
    operations = []

    class Host:
        phase = "booting"
        run_id = None

        def info(self):
            return {"hostPhase": self.phase}

        def ui_view(self, view, **fields):
            operations.append((view, fields))

        def run_reset(self, *, timeout):
            operations.append(("reset", self.phase))
            self.phase = "menu_ready"

    with SandboxDirManager(PlatformProfile()) as sandbox:
        host = Host()
        runner = RunOrchestrator(
            HeuristicAgent(),
            headless=False,
            trace_dir=tmp_path,
            persistent_host=(host, sandbox),
            event_context={"run_id": "service-run"},
        )

        def interrupt(*_):
            host.phase = phase
            runner.abort()
            runner._check_abort()

        monkeypatch.setattr(runner, "_play", interrupt)
        with pytest.raises(InterruptedError):
            runner.run()
    assert operations == [
        ("match", {"service_run_id": "service-run"}),
        ("lobby", {"focus_run_id": "service-run", "settling": True}),
        ("reset", phase),
        ("lobby", {"focus_run_id": "service-run"}),
    ]
    assert host.info()["hostPhase"] == "menu_ready"
    assert runner.timeline_path.is_file()


@pytest.mark.parametrize("play_fails", [False, True])
def test_failed_reset_preserves_result_and_quarantines_host(
    play_fails, tmp_path, monkeypatch
):
    from sl2_arena.rpc.launcher import Ready
    from sl2_arena.runner import RunResult
    from sl2_arena.server.manager import RunConflict, RunRequest

    class Host:
        identity = {"capabilities": ["run_reset", "ui_view"]}
        ready = Ready(1, 1, "fixture", "0.4")
        run_id = None

        def info(self):
            return {"hostPhase": "menu_ready"}

        def ui_view(self, view, **fields):
            pass

        def run_reset(self, *, timeout):
            reset_started.set()
            assert reset_release.wait(3)
            raise ProtocolError(
                {"code": "ERR_RESET_FAILED", "message": "injected reset"}
            )

    def play(*_):
        if play_fails:
            raise ValueError("original play error")
        return RunResult(
            Host.ready,
            tmp_path,
            tmp_path / "run.jsonl",
            {"execution_status": "completed", "outcome": "victory"},
            2,
        )

    reset_started, reset_release = Event(), Event()
    monkeypatch.setattr(RunOrchestrator, "_play", play)
    arena = ArenaService(trace_dir=tmp_path, native_desktop=True)
    generation = arena.attach_host(Host(), object())
    try:
        row = arena.start_run(RunRequest(mode="live"))
        assert reset_started.wait(3)
        assert arena.health()["foreground_state"] == "resetting"
        assert not arena.health()["foreground_ready"]
        result = wait_until(
            lambda: (
                current
                if "finished_at" in (current := arena.get_run(row["run_id"]))
                else None
            )
        )
        assert result["status"] == ("failed" if play_fails else "completed")
        if play_fails:
            assert result["error"] == "original play error"
        else:
            assert result["terminal"]["outcome"] == "victory"
        reset_release.set()
        wait_until(lambda: arena.health()["foreground_state"] == "faulted")
        assert not arena.health()["foreground_ready"]
        with pytest.raises(RunConflict, match="injected reset"):
            arena.start_run(RunRequest(mode="live"))
        assert arena.attach_host(Host(), object()) == generation + 1
        arena.set_host_state(generation, "faulted", "late prior callback")
        assert arena.health()["foreground_ready"]
    finally:
        reset_release.set()
        arena.shutdown()


def test_monitor_host_gives_transient_rpc_stalls_time_to_recover(tmp_path, monkeypatch):
    desktop = DesktopSupervisor(PlatformProfile(), tmp_path)
    now = 0.0
    probes = []
    recovered_at = None

    def wait(seconds):
        nonlocal now
        now += seconds
        return False

    def info(*, timeout):
        nonlocal now, recovered_at
        assert timeout == 2.0
        probes.append(now)
        if len(probes) == 4:
            recovered_at = now
            return {}
        now += timeout
        raise TimeoutError("heartbeat timed out")

    def wait_for_exit(*, timeout):
        assert timeout == desktop_module.HOST_EXIT_GRACE
        raise subprocess.TimeoutExpired("host", timeout)

    monkeypatch.setattr(desktop_module, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(desktop.stopping, "wait", wait)
    host = SimpleNamespace(
        process=SimpleNamespace(poll=lambda: None, wait=wait_for_exit)
    )
    with pytest.raises(RuntimeError, match="Persistent Godot RPC is unresponsive"):
        desktop._monitor_host(host, SimpleNamespace(info=info))

    assert probes[0] == pytest.approx(2.0, abs=0.08)
    assert recovered_at is not None
    assert 15.0 <= now - recovered_at < 17.1


@pytest.mark.skipif(sys.platform != "linux", reason="Linux desktop launcher fixture")
@pytest.mark.parametrize("failure", ["process-exit", "rpc-timeout"])
def test_desktop_restarts_failed_host_and_caps_restarts(tmp_path, monkeypatch, failure):
    import signal

    mark = tmp_path / "host.json"
    launches = []

    class Profile(PlatformProfile):
        def desktop_args(self):
            launches.append(True)
            return [sys.executable, "-c", _HOST, str(mark)]

    unresponsive_pid = None
    real_info = Protocol04Client.info

    def info(client, *, timeout=None):
        if client.ready.pid == unresponsive_pid:
            raise TimeoutError("heartbeat timed out")
        return real_info(client, timeout=timeout)

    monkeypatch.setattr(Protocol04Client, "info", info)
    monkeypatch.setattr(desktop_module, "HOST_HEARTBEAT_INTERVAL", 0.1)
    monkeypatch.setattr(desktop_module, "HOST_HEARTBEAT_TIMEOUT", 0.1)
    monkeypatch.setattr(desktop_module, "HOST_UNRESPONSIVE_THRESHOLD", 0.5)
    monkeypatch.setattr(desktop_module, "HOST_EXIT_GRACE", 0.1)

    desktop = DesktopSupervisor(Profile(), tmp_path / "traces")
    thread = Thread(target=desktop.run)
    thread.start()
    try:
        _, url = wait_until(
            lambda: json.loads(mark.read_text()) if mark.exists() else None
        )
        health = wait_until(
            lambda: (
                info if (info := desktop.arena.health())["foreground_ready"] else None
            )
        )
        old_sandbox = desktop.arena._host[1].path
        if failure == "process-exit":
            os.kill(health["game_pid"], signal.SIGKILL)
        else:
            unresponsive_pid = health["game_pid"]
        recovered = wait_until(
            lambda: (
                info
                if (info := desktop.arena.health())["host_generation"]
                == health["host_generation"] + 1
                else None
            )
        )
        assert recovered["game_pid"] != health["game_pid"]
        assert recovered["foreground_ready"]
        assert not old_sandbox.exists()
        with httpx.Client(base_url=url, trust_env=False) as client:
            assert (
                client.get("/api/health").json()["host_generation"]
                == recovered["host_generation"]
            )
        for generation in range(2, 5):
            host, sandbox = wait_until(lambda: desktop.arena._host)
            if failure == "process-exit":
                os.kill(host.ready.pid, signal.SIGKILL)
            else:
                unresponsive_pid = host.ready.pid
            if generation < 4:
                wait_until(lambda: desktop.arena.foreground_state()[0] > generation)
            else:
                wait_until(
                    lambda: (
                        "restart limit" in (desktop.arena.foreground_state()[2] or "")
                    )
                )
            assert not sandbox.path.exists()
        assert len(launches) == 4
        assert desktop.arena.foreground_state()[:2] == (4, "faulted")
    finally:
        desktop.stopping.set()
        thread.join(timeout=10)
    assert not thread.is_alive()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux desktop launcher fixture")
def test_desktop_rejects_wrong_ready_user_data_and_caps_restarts(tmp_path):
    mark = tmp_path / "host.json"
    launches = []

    class Profile(PlatformProfile):
        def desktop_args(self):
            launches.append(True)
            source = _HOST.replace(
                'Path(os.environ["XDG_DATA_HOME"])', 'Path("/wrong")'
            )
            return [sys.executable, "-c", source, str(mark)]

    desktop = DesktopSupervisor(Profile(), tmp_path / "traces")
    thread = Thread(target=desktop.run)
    thread.start()
    try:
        health = wait_until(
            lambda: (
                info
                if "restart limit"
                in ((info := desktop.arena.health())["foreground_error"] or "")
                else None
            )
        )
        assert len(launches) == 4
        assert not health["foreground_ready"]
        assert health["host_generation"] == 0
        assert health["foreground_state"] == "faulted"
        assert "outside its sandbox" in health["foreground_error"]
    finally:
        desktop.stopping.set()
        thread.join(timeout=10)
    assert not thread.is_alive()


def test_native_hud_sends_only_compact_top_win_rates_within_wire_budget():
    entries = [
        {
            "rank": index,
            "display_name": "选手" * 1500,
            "color": "#22aabb",
            "win_rate": 0.25,
            "runs": 100,
            "model_family": "OpenAI",
        }
        for index in range(1, 50)
    ]
    send = SimpleNamespace(hud_push=lambda payload, **_: frames.append(payload))
    frames = []
    hud = NativeHud(send, {}, None, lambda: entries)
    hud.thinking = "实时思考"
    hud.summary = "决策摘要"
    hud.push({"runId": "top"}, paused=False, speed=1, force=True)
    (payload,) = frames
    assert len(json.dumps(payload, ensure_ascii=False).encode("utf-8")) < 63 * 1024
    assert [entry["rank"] for entry in payload["winRates"]] == list(range(1, 6))
    assert all(len(entry["display_name"]) == 80 for entry in payload["winRates"])
    assert all("model_family" not in entry for entry in payload["winRates"])
    assert payload["thinking"] == "实时思考"
    assert payload["summary"]["decision"] == "决策摘要"
