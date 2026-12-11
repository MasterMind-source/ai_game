import json
import struct
import time
from contextlib import contextmanager
from pathlib import Path
from queue import Queue
from threading import Event, Lock, Thread

import httpx
import pytest
from fastapi.testclient import TestClient

from balatro_arena import runner as runner_module
from balatro_arena.agents import AgentDecision
from balatro_arena.agents.registry import AlgorithmRegistry
from balatro_arena.agents.replay import ReplayAgent
from balatro_arena.desktop import supervise
from balatro_arena.native_hud import LINE_LIMIT, PAYLOAD_LIMIT, build_snapshot
from balatro_arena.rpc import HostConfig, RPCError, launch
from balatro_arena.rpc import launcher as launcher_module
from balatro_arena.rpc.client import RPCClient
from balatro_arena.rpc.config import ROOT
from balatro_arena.runner import RunCancelled, RunOrchestrator
from balatro_arena.server.app import create_app
from balatro_arena.server.manager import ArenaManager
from balatro_arena.tournament import TournamentRequest, rank_results, run_tournament
from test_phase05_runtime import artifacts, check_stopped
from test_phase1_protocol import boundary, start, submit

HEADLESS = HostConfig(no_sleep=True)
pytestmark = pytest.mark.usefixtures(artifacts.__name__)


def instrument(tmp_path, source):
    stage = tmp_path / "fixture-game"
    stage.mkdir()
    for item in (ROOT / "build/arena_src").iterdir():
        if item.name == "main.lua":
            (stage / item.name).write_text(item.read_text() + source)
        else:
            (stage / item.name).symlink_to(item, target_is_directory=item.is_dir())
    return HostConfig(artifact=stage, no_sleep=True)


def test_hud_preview_flood_and_f8_preserve_strict_replay(tmp_path):
    trace = tmp_path / "baseline.jsonl"
    agent = AlgorithmRegistry().create_agent("greedy_score")
    RunOrchestrator(HEADLESS).run(agent, seed="ARENA01", max_actions=6, speed=4, trace_path=trace)
    config = instrument(tmp_path, r"""
local native_hud = require('balatro_arena.protocol')
local native_update = love.update
local toggles, previous = 0, nil
function love.update(dt)
    native_update(dt)
    local payload = native_hud.hud_payload()
    if payload and payload.floodSeq and payload.floodSeq ~= previous then
        previous = payload.floodSeq
        local old = arena.viewport.get_layout().mode
        love.keypressed('f8')
        assert(arena.viewport.get_layout().mode ~= old)
        love.keyreleased('f8')
        toggles = toggles + 1
        love.filesystem.write('f8-count.txt', tostring(toggles))
    end
end
""")

    class FloodRunner(RunOrchestrator):
        sequence = 0

        def _prepared(self, rpc, obs):
            before = rpc.call("observe")["audit"]
            action = AgentDecision({"kind": "select_blind"}, summary="测试" * 240,
                                   metadata={"evaluation": {"text": "x" * 61000}})
            snapshot = build_snapshot(obs, seed="ARENA01", decision=action)
            assert "evaluation" in snapshot
            params = json.dumps(snapshot, separators=(",", ":")).encode()
            line = json.dumps({"id": 123456, "method": "hud.push", "params": snapshot},
                              separators=(",", ":")).encode() + b"\n"
            assert 60 * 1024 < len(params) <= PAYLOAD_LIMIT
            assert len(line) <= LINE_LIMIT
            too_large = AgentDecision(action.action, metadata={"evaluation": "测试" * 20000})
            assert "evaluation" not in build_snapshot(obs, seed="ARENA01", decision=too_large)
            with pytest.raises(RPCError, match="oversized"):
                rpc.call("hud.push", summary="x" * (PAYLOAD_LIMIT + 32))
            for _ in range(12):
                self.sequence += 1
                assert rpc.call("hud.push", **snapshot, floodSeq=self.sequence)["accepted"]
            after = rpc.call("observe")["audit"]
            assert after["canonicalDigest"] == before["canonicalDigest"]
            assert after["rngDigest"] == before["rngDigest"]
            save_dir = Path(rpc.call("info")["saveDir"])
            assert int((save_dir / "f8-count.txt").read_text()) == self.sequence
            return super()._prepared(rpc, obs)

    replay = ReplayAgent(trace)
    runner = FloodRunner(config)
    assert runner.run(replay, **replay.header["run"])["outcome"] == "abandoned"
    assert runner.sequence == 72


def test_viewport_coordinates_input_and_screenshot(tmp_path, monkeypatch):
    monkeypatch.setenv("BALATRO_ARENA_HUD_TOGGLE_KEY", "f9")
    config = instrument(tmp_path, r"""
local update_native = love.update
local viewport = arena.viewport
local ownership = require('balatro_arena.ownership')
local protocol = require('balatro_arena.protocol')
local tested, was_preview
function love.update(dt)
    update_native(dt)
    local payload = protocol.hud_payload()
    if payload and payload.actionPreview then
        was_preview = true
        love.filesystem.write('preview.txt', payload.actionPreview.kind)
    elseif was_preview then
        love.filesystem.write('preview.txt', 'cleared')
        was_preview = false
    end
    if tested or G.STATE ~= G.STATES.MENU or G.screenwipe then return end
    tested = true
    local function near(a, b) assert(math.abs(a - b) < .001, tostring(a) .. ' ~= ' .. tostring(b)) end
    local actual_w, actual_h = love.graphics.getDimensions()
    local layout = viewport.apply_layout(1920, 1080, 'split')
    near(layout.gameRect.w, 1472)
    near(layout.gameRect.h, 828)
    near(layout.rightRect.w, 448)
    near(layout.bottomRect.h, 252)
    assert(love.window.updateMode(320, 600, {resizable = true, vsync = 0}))
    love.resize(love.graphics.getDimensions())
    layout = viewport.get_layout()
    near(layout.window.w, 320)
    assert(layout.gameRect.h < layout.window.h)
    near(layout.gameRect.w / layout.gameRect.h, 16 / 9)
    local w, h = G.CANVAS:getDimensions()
    local dpi = love.graphics.getDPIScale
    love.graphics.getDPIScale = function() return 2 end
    love.resize(320, 600)
    near(G.CANVAS:getPixelHeight(), 2 * h)
    local x, y = viewport.window_to_canvas(layout.gameRect.w / 2, layout.gameRect.h / 2)
    near(x, w / 2)
    near(y, h / 2)
    local wx, wy = viewport.canvas_to_window(x, y)
    near(wx, layout.gameRect.w / 2)
    near(wy, layout.gameRect.h / 2)
    local tx, ty = viewport.canvas_to_tile(x, y)
    local cx, cy = viewport.tile_to_canvas(tx, ty)
    near(cx, x)
    near(cy, y)
    G.video_control = true
    local center = viewport.shader_cursor()
    near(center[1], w / 2)
    near(center[2], h / 2)
    G.video_control = false
    love.graphics.getDPIScale = dpi
    love.resize(320, 600)

    local mouse = love.mouse.getPosition
    love.mouse.getPosition = function() return wx, wy end
    local controller = G.CONTROLLER
    controller:set_HID_flags('mouse')
    controller:set_cursor_position()
    near(controller.cursor_position.x, x)
    near(controller.cursor_position.y, y)

    local calls = 0
    local function unexpected() calls = calls + 1 end
    local press, release = controller.queue_L_cursor_press, controller.L_cursor_release
    local key, pad = controller.key_press, controller.button_press
    controller.queue_L_cursor_press, controller.L_cursor_release = unexpected, unexpected
    controller.key_press, controller.button_press = unexpected, unexpected
    local blocks = ownership.blocks
    ownership.blocks = function() return blocks(false) end
    love.mousepressed(wx, wy, 1)
    love.mousereleased(wx, wy, 1)
    love.keypressed('escape')
    love.gamepadpressed(nil, 'a')
    love.textinput('x')
    assert(calls == 0)
    ownership.blocks = blocks
    controller.queue_L_cursor_press, controller.L_cursor_release = press, release
    controller.key_press, controller.button_press = key, pad

    local drag = {states = {drag = {is = true}}}
    local function arm()
        controller.dragging.target = drag
        controller.is_cursor_down = true
        drag.states.drag.is = true
    end
    local function cancelled()
        assert(not controller.dragging.target and not controller.is_cursor_down and not drag.states.drag.is)
    end
    arm()
    love.mousereleased(layout.rightRect.x + 2, wy, 1)
    cancelled()
    arm()
    love.keypressed('f8')
    assert(viewport.get_layout().mode == 'split')
    love.keypressed('f9')
    assert(viewport.get_layout().mode == 'fullscreen')
    cancelled()
    love.keypressed('f9')
    assert(viewport.get_layout().mode == 'split')
    ownership.reset(true)
    ownership.request(true)
    assert(ownership.update(true))
    arm()
    ownership.request(false)
    cancelled()
    assert(ownership.update(true))
    local button = require('balatro_arena.hud').control_rects(viewport.get_layout())[1]
    love.mousepressed(button.x + 1, button.y + 1, 1)
    assert(protocol.hud_events()[1].command == 'pause')
    love.mousereleased(button.x + 1, button.y + 1, 1)
    love.mouse.getPosition = mouse
    assert(love.window.updateMode(actual_w, actual_h, {resizable = true, vsync = 0}))
    love.resize(love.graphics.getDimensions())
    love.filesystem.write('viewport-tested.txt', 'ok')
end
""")
    with launch(config) as host:
        obs = start(host, allowHumanTakeover=True)
        assert (host.save_dir / "viewport-tested.txt").read_text() == "ok"
        rpc = host.client
        layout = rpc.call("info")["layoutState"]
        assert layout["mode"] == "split"
        full = rpc.call("layout.set", mode="fullscreen")
        assert full["gameRect"] == {"x": 0, "y": 0, **full["window"]}
        assert full["rightRect"]["w"] == full["bottomRect"]["h"] == 0
        rpc.call("layout.set", mode="split")
        with pytest.raises(RPCError, match="invalid screenshot"):
            rpc.call("screenshot", path="../escape.png")
        outside = tmp_path / "outside.png"
        outside.write_bytes(b"outside")
        (host.save_dir / "link.png").symlink_to(outside)
        (host.save_dir / "linkdir").symlink_to(tmp_path, target_is_directory=True)
        for linked in ("link.png", "linkdir/new.png"):
            with pytest.raises(RPCError, match="symlink"):
                rpc.call("screenshot", path=linked)
        assert outside.read_bytes() == b"outside"
        assert not (tmp_path / "new.png").exists()
        png_path = host.save_dir / "tests/frame.png"
        assert rpc.call("screenshot", path=str(png_path))["path"] == str(png_path)
        image = png_path.read_bytes()
        assert image[:8] == b"\x89PNG\r\n\x1a\n"
        assert struct.unpack(">II", image[16:24]) == (layout["window"]["w"], layout["window"]["h"])

        preview = build_snapshot(obs, seed="ARENA01", decision=AgentDecision({"kind": "select_blind"}))
        rpc.call("hud.push", **preview)
        assert rpc.call("screenshot")["path"]
        marker = host.save_dir / "preview.txt"
        assert marker.read_text() == "select_blind"
        submit(rpc, obs, 1, "select_blind")
        assert rpc.call("screenshot")["path"]
        assert marker.read_text() == "cleared"
        obs = boundary(rpc)
        preview = build_snapshot(obs, seed="ARENA01", decision=AgentDecision({
            "kind": "play_hand", "handUids": [obs["hand"][0]["uid"]],
        }))
        rpc.call("hud.push", **preview)
        assert rpc.call("screenshot")["path"]
        assert marker.read_text() == "play_hand"
        rpc.call("takeover.set", enabled=True)
        assert rpc.call("screenshot")["path"]
        assert marker.read_text() == "cleared"
    check_stopped(host)



def test_cancel_during_virtual_display_startup(monkeypatch):
    processes = []
    spawn = launcher_module.subprocess.Popen

    def track(command, **kwargs):
        process = spawn(command, **kwargs)
        processes.append(process)
        return process

    def cancel():
        raise RunCancelled("stopped during display startup")

    monkeypatch.setattr(launcher_module.subprocess, "Popen", track)
    with pytest.raises(RunCancelled, match="display startup"):
        with launch(HEADLESS, check_running=cancel):
            pytest.fail("cancelled host launched")
    assert len(processes) == 1
    assert processes[0].poll() is not None
    assert not Path(f"/proc/{processes[0].pid}").exists()


def test_concurrent_same_seed_report_and_offline_ranking(tmp_path, monkeypatch):
    running = set()
    peak = 0
    hosts = []
    lock = Lock()

    @contextmanager
    def track(config, **kwargs):
        nonlocal peak
        with launch(config, **kwargs) as host:
            hosts.append(host)
            with lock:
                assert host.save_dir not in running
                running.add(host.save_dir)
                peak = max(peak, len(running))
            try:
                yield host
            finally:
                with lock:
                    running.remove(host.save_dir)

    monkeypatch.setattr(runner_module, "launch", track)
    report = run_tournament(TournamentRequest(seed="ARENA01", max_decisions=4), tmp_path)
    assert peak == 2
    assert len(hosts) == 3
    for host in hosts:
        check_stopped(host)
    stored = json.loads((tmp_path / "tournament_report.json").read_text())
    timeline = json.loads((tmp_path / "recording_timeline.json").read_text())
    assert stored["ranking"] == report["ranking"] == rank_results(stored["results"])
    assert {row["rank"] for row in stored["ranking"]} == {1, 2, 3}
    for row in stored["results"]:
        assert row["seed"] == timeline["seed"] == "ARENA01"
        assert row["status"] == "completed"
        assert len(timeline["matches"][row["id"]]) == row["decisions"] == 4
    short = TournamentRequest(seed="ARENA01", agents=("greedy_score",), timeout=.001)
    assert run_tournament(short, tmp_path / "timeout")["ranking"][0]["status"] == "timeout"
    cancel = Event()
    cancel.set()
    assert run_tournament(short, tmp_path / "cancelled", cancel=cancel)["results"][0]["status"] == "cancelled"


def test_ranking_priorities_and_failed_runs():
    base = {"id": "a", "agent": "a", "status": "completed", "victory": False,
            "ante_reached": 1, "round_reached": 1, "chips": 1, "blind_chips": 3,
            "highest_hand_score": 30, "dollars": 0}
    changes = [
        {"status": "crash"}, {"status": "timeout"}, {}, {"dollars": 1},
        {"highest_hand_score": 31}, {"chips": 2}, {"round_reached": 2},
        {"ante_reached": 2}, {"victory": True},
    ]
    rows = [base | {"id": str(i)} | change for i, change in enumerate(changes)]
    ranked = rank_results(rows)
    assert [row["id"] for row in ranked if row["rank"] is not None] == list("8765432")
    assert {row["status"] for row in ranked[-2:]} == {"crash", "timeout"}


def wait_record(client, path, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = client.get(path).json()
        if record["status"] not in {"queued", "running"}:
            return record
        time.sleep(.025)
    pytest.fail(f"job did not finish: {record}")


def test_console_api_websocket_and_restart(tmp_path):
    path = tmp_path / "history.json"
    with TestClient(create_app(ArenaManager(tmp_path, host_config=HEADLESS))) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert "greedy_score" in {row["id"] for row in client.get("/api/agents").json()}
        assert client.post("/api/runs", json={"foreground": True}).status_code == 409
        assert client.post("/api/runs", json={"agent": "missing"}).status_code == 422
        assert client.post("/api/replays", json={"trace": "../outside.jsonl"}).status_code == 422
        response = client.post("/api/runs", json={"seed": "ARENA01", "max_decisions": 1, "speed": 4})
        assert response.status_code == 202
        created = response.json()
        run_url = "/api/runs/" + created["id"]
        for control in ({"command": "pause"}, {"command": "set_speed", "value": 4},
                        {"command": "set_pacing", "value": "brisk"}, {"command": "step"}):
            assert client.post(run_url + "/control", json=control).json()["accepted"]
        with client.websocket_connect("/ws/hud?run_id=" + created["id"]) as websocket:
            snapshot = websocket.receive_json()
            assert snapshot["type"] == "hud.push"
            assert snapshot["run_id"] == created["id"]
            assert snapshot["payload"]["seed"] == "ARENA01"
        finished = wait_record(client, run_url)
        assert finished["status"] == "completed", finished
        assert client.post(run_url + "/control", json={"command": "pause"}).status_code == 409
        replay = client.post("/api/replays", json={"trace": finished["trace"]})
        assert replay.status_code == 202
        assert wait_record(client, "/api/runs/" + replay.json()["id"])["status"] == "completed"
        tournament = client.post("/api/tournaments", json={
            "seed": "ARENA01", "agents": ["greedy_score"], "max_decisions": 0,
        })
        assert tournament.status_code == 202
        tournament_url = "/api/tournaments/" + tournament.json()["id"]
        assert wait_record(client, tournament_url)["status"] == "completed"
        assert len(client.get("/api/leaderboard", params={"seed": "ARENA01"}).json()) == 3

    persisted = json.loads(path.read_text())
    assert persisted["runs"][created["id"]] == finished
    persisted["runs"]["interrupted-job"] = {"id": "interrupted-job", "status": "running"}
    path.write_text(json.dumps(persisted))
    with TestClient(create_app(ArenaManager(tmp_path))) as recovered:
        assert recovered.get(run_url).json() == finished
        assert recovered.get(tournament_url).json()["status"] == "completed"
        assert recovered.get("/api/runs/interrupted-job").json()["status"] == "interrupted"
        assert len(recovered.get("/api/runs").json()) == 3
    assert not list(tmp_path.glob(".history.json.*"))


def test_desktop_lobby_live_lobby_handoff(tmp_path, monkeypatch):
    messages = Queue()
    live_hosts = []
    stop = Event()
    manager = ArenaManager(tmp_path, host_config=HEADLESS, desktop=True)

    @contextmanager
    def track(config, **kwargs):
        with launch(config, **kwargs) as host:
            live_hosts.append(host)
            assert host.client.call("info")["layoutState"]["mode"] == "split"
            yield host

    monkeypatch.setattr(runner_module, "launch", track)
    errors = []

    def run_desktop():
        try:
            supervise(manager, stop=stop, on_event=messages.put)
        except BaseException as exc:
            errors.append(exc)

    thread = Thread(target=run_desktop)
    thread.start()
    try:
        ready = messages.get(timeout=15)
        lobby = messages.get(timeout=30)
        assert (ready["event"], lobby["event"], lobby["focus_run"]) == ("server_ready", "lobby", None)
        assert Path(f"/proc/{lobby['pid']}").exists()
        with httpx.Client(base_url=ready["url"], timeout=5, trust_env=False) as client:
            assert client.get("/api/health").json()["desktop"]
            created = client.post("/api/runs", json={
                "seed": "ARENA01", "max_decisions": 1, "foreground": True, "speed": 4,
            })
            assert created.status_code == 202
            run_id = created.json()["id"]
            assert messages.get(timeout=20) == {"event": "live", "run_id": run_id}
            assert not Path(f"/proc/{lobby['pid']}").exists()
            returned = messages.get(timeout=35)
            assert returned["event"] == "lobby" and returned["focus_run"] == run_id
            assert client.get("/api/runs/" + run_id).json()["status"] == "completed"
            assert Path(f"/proc/{returned['pid']}").exists()
            with RPCClient(returned["port"]) as lobby_rpc:
                assert lobby_rpc.call("info")["hostPhase"] == "lobby"
                assert lobby_rpc.call("quit")["quitting"]
            thread.join(timeout=10)
            assert not thread.is_alive()
    finally:
        stop.set()
        thread.join(timeout=30)
    assert not errors
    assert not thread.is_alive()
    assert not Path(f"/proc/{returned['pid']}").exists()
    assert len(live_hosts) == 1
    check_stopped(live_hosts[0])
