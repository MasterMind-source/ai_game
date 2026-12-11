"""Frozen native HUD protocol, lifecycle, and ownership regressions."""

import json
import os
import runpy
import shutil
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from threading import Event

import pytest

from sl2_arena.agents.base import Agent, AgentDecision
from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.agents.replay import ReplayAgent
from sl2_arena.native_hud import build_overview
from sl2_arena.rpc.client import Protocol04Client, ProtocolError
from sl2_arena.rpc.config import PROJECT_ROOT, PlatformProfile, RunConfig
from sl2_arena.rpc.launcher import ProcessLauncher
from sl2_arena.rpc.sandbox import SandboxDirManager
from sl2_arena.runner import RunCallbacks, RunOrchestrator
from sl2_arena.trace import digest, read_trace


@pytest.fixture(scope="module")
def qa():
    return runpy.run_path(str(PROJECT_ROOT / "ninefold/tools/qa/protocol_0_4.py"))


def test_headless_action_overlay_scene(tmp_path, qa):
    with qa["launch"](tmp_path, "viewer-scene", strict=False, probe=True) as host:
        host.checked("probe.viewer_scene")


def test_flowtest_past_map_21(tmp_path):
    history = read_trace(
        PROJECT_ROOT / "data/traces/67fe12d3a4e44f0daceeb3f55c45aad8.jsonl"
    )
    choices = [
        event["chosen_action"] for event in history if event["type"] == "decision"
    ][:-1]
    fallback = HeuristicAgent()

    class HistoricalPrefix(Agent):
        def _decide(self, observation):
            if observation["decisionSeq"] > len(choices):
                for action in observation["legalActions"]:
                    if action["handle"] == "map_go:1,2":
                        return AgentDecision(action_id=action["actionId"])
                return fallback.decide(observation)
            chosen = choices[observation["decisionSeq"] - 1]
            if "handle" in chosen:
                return AgentDecision(
                    action_id=next(
                        action["actionId"]
                        for action in observation["legalActions"]
                        if action["handle"] == chosen["handle"]
                    )
                )
            if "indices" in chosen:
                return AgentDecision(indices=tuple(chosen["indices"]))
            return AgentDecision(cancel=True)

    result = RunOrchestrator(
        HistoricalPrefix(), config=RunConfig(seed="FLOWTEST"), trace_dir=tmp_path
    ).run(stop_at=lambda obs: obs["totalFloor"] >= 3)
    trace = read_trace(result.trace_path)
    assert trace[-3]["action_seq"] >= 21
    assert trace[-3]["chosen_action"] == {"handle": "map_go:1,2"}
    assert trace[-2]["status"] == "committed"
    assert trace[42]["action_seq"] == 21 and trace[42]["status"] == "committed"
    assert result.terminal["totalFloor"] == 3


@pytest.mark.parametrize("after_accept", [False, True])
def test_cleanup_revokes_exposed_actions_and_settles_ledger(tmp_path, qa, after_accept):
    with qa["launch"](
        tmp_path, f"cleanup-{after_accept}", strict=False, probe=True
    ) as host:
        offered = host.start(startRoomMode="Monster")
        request = host.payload(offered, offered["legalActions"][0])
        host.checked("probe.cleanup", afterAccept=after_accept)
        if after_accept:
            qa["expect"](
                host.send(request)[0], status="accepted", runId=offered["runId"]
            )
            qa["expect"](
                host.settle(request["actionSeq"]),
                status="failed",
                runId=offered["runId"],
                lifecycleReason="engine_cleanup",
            )
            qa["expect"](host.send(request)[0], status="failed", runId=offered["runId"])
            request["actionSeq"] += 1
        qa["expect"](host.send(request)[0], code="ERR_RUN_LOST", status="rejected")
        observation = host.observe(audit=True)
        qa["expect"](
            observation,
            hostPhase="run_lost",
            decisionReady=False,
            legalActions=[],
            terminal=None,
            runId=offered["runId"],
            pendingParentActionSeq=None,
        )
        assert observation["runLoss"]["reason"] == "engine_cleanup"
        assert (
            "ProbeCleanup" in observation["runLoss"]["caller"]
            or "AfterAccepted" in observation["runLoss"]["caller"]
        )


def test_runner_traces_accepted_lifecycle_failure(tmp_path, monkeypatch):
    environment = SandboxDirManager.environment

    def probe_environment(sandbox):
        return environment(sandbox) | {"NINEFOLD_DETERMINISM_PROBE": "1"}

    monkeypatch.setattr(SandboxDirManager, "environment", probe_environment)
    # Exercise runner settlement through the real RPC while keeping production
    # launcher policy intact. Use its test-only environment for this one process.
    popen = subprocess.Popen

    def probe_process(*args, **kwargs):
        if kwargs.get("env", {}).get("NINEFOLD_DETERMINISM_PROBE") == "1":
            kwargs["env"]["NINEFOLD_STRICT_PROTOCOL"] = "0"
        return popen(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", probe_process)
    submit = Protocol04Client.submit

    def submit_then_lose(client, *args, **kwargs):
        client.request("probe.cleanup", afterAccept=True)
        return submit(client, *args, **kwargs)

    monkeypatch.setattr(Protocol04Client, "submit", submit_then_lose)
    result = RunOrchestrator(
        HeuristicAgent(), config=RunConfig(seed="FLOWTEST"), trace_dir=tmp_path
    ).run()
    assert result.terminal["execution_status"] == "failed"
    assert result.terminal["run_loss"]["reason"] == "engine_cleanup"
    settlement = read_trace(result.trace_path)[-2]
    assert settlement["lifecycle_reason"] == "engine_cleanup"
    assert "Run lost" in settlement["error"]


def test_hud_push_is_bounded_and_rule_neutral_and_ack_is_explicit():
    profile = PlatformProfile()
    config = RunConfig(seed="FLOWTEST", start_room_mode="Monster")
    with (
        SandboxDirManager(profile) as sandbox,
        ProcessLauncher(sandbox, config) as host,
    ):
        client = Protocol04Client(host.ready)
        client.start(**config.start_fields())
        baseline = client.wait_for_decision_ready(include_audit=True)
        assert set(client.identity["capabilities"]) == {
            "hud_push",
            "hud_control_ack",
            "human_takeover",
            "spire_bridge",
        }
        assert baseline["allowHumanTakeover"] is False
        with pytest.raises(ProtocolError, match="ERR_TAKEOVER_DISABLED"):
            client.takeover_enter()
        with pytest.raises(ProtocolError, match="ERR_STALE_HUD_RUN"):
            client.hud_push({}, run_id="expired")
        with pytest.raises(ProtocolError, match="ERR_INVALID_HUD_PAYLOAD"):
            client.hud_push({"thinking": "x" * 9000})
        with pytest.raises(ProtocolError, match="ERR_INVALID_ACTION"):
            client.hud_push({"thinking": "x" * 70000})
        payload = {
            "mapPlan": {
                "actIndex": 0,
                "chosen": {"col": 1, "row": 0, "type": "Monster", "score": 12.5},
                "path": [[1, row] for row in range(20)],
                "candidates": [],
            },
            "build": build_overview(
                {
                    "masterDeck": [
                        {"name": f"测试牌{i}", "type": "Skill"} for i in range(25)
                    ]
                },
                set(),
            ),
            "leaderboard": [
                {"rank": i, "agent": "狂战速攻流", "isCurrent": i == 32}
                for i in range(1, 33)
            ],
            "callLogs": [
                {"actionSeq": seq, "action": "结束回合", "status": "完成"}
                for seq in range(80, 0, -1)
            ],
        }
        assert client.hud_push(payload)["received"]
        preview = {"kind": "select", "selectionId": "sel-1", "mode": "take"}
        assert client.hud_push(
            {"actionPreview": preview | {"indices": list(range(16))}}
        )["received"]
        with pytest.raises(ProtocolError, match="ERR_INVALID_HUD_PAYLOAD"):
            client.hud_push({"actionPreview": preview | {"indices": list(range(17))}})
        assert digest(client.observe(include_audit=True)) == digest(baseline)
        with pytest.raises(ProtocolError, match="ERR_INVALID_HUD_PAYLOAD"):
            client.hud_push({"callLogs": payload["callLogs"] + [{"actionSeq": 0}]})
        with pytest.raises(ProtocolError, match="ERR_INVALID_HUD_PAYLOAD"):
            client.hud_push({"other": [0] * 17})

        def spam(worker):
            for index in range(20):
                assert client.hud_push({"thinking": f"思考 {worker}:{index}"})[
                    "received"
                ]

        with ThreadPoolExecutor(max_workers=8) as pool:
            flood = [pool.submit(spam, worker) for worker in range(8)]
            event1 = client.request("hud.control", action="pause")["seq"]
            event2 = client.request("hud.control", action="speed", scale=1.5)["seq"]
            event3 = client.request("hud.control", action="step")["seq"]
            event4 = client.request("hud.control", action="toggle_choice_pause")["seq"]
            event5 = client.request("hud.control", action="set_pacing", pacing="brisk")[
                "seq"
            ]
            with pytest.raises(ProtocolError, match="ERR_INVALID_ACTION"):
                client.request("hud.control", action="set_pacing", pacing="fast")
            for task in flood:
                task.result()
        observed = client.observe(include_audit=True)
        for key in ("audit", "decisionSeq", "observationVersion", "legalActions"):
            assert observed[key] == baseline[key]
        assert client.info()["timeScale"] == 1
        assert [event["seq"] for event in observed["hudControlEvents"]] == [
            event1,
            event2,
            event3,
            event4,
            event5,
        ]
        assert observed["hudControlEvents"][-1]["pacing"] == "brisk"
        assert client.observe()["hudControlEvents"] == observed["hudControlEvents"]
        with pytest.raises(ProtocolError, match="ERR_INVALID_ACTION"):
            client.hud_ack(event5 + 1)
        assert [
            event["seq"]
            for event in client.observe(ack_hud_seq=event1)["hudControlEvents"]
        ] == [event2, event3, event4, event5]
        client.hud_ack(event5)
        assert client.observe()["hudControlEvents"] == []
        client.quit()
        host.close(grace=3)


def wait_for(client, predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        obs = client.observe(include_audit=True)
        if predicate(obs):
            return obs
        time.sleep(0.06)
    raise AssertionError(
        {
            key: obs.get(key)
            for key in (
                "controlMode",
                "ownershipEpoch",
                "decisionSeq",
                "observationVersion",
                "decisionReady",
                "awaiting",
                "hostPhase",
                "hudControlEvents",
            )
        }
    )


@pytest.mark.skipif(
    not os.environ.get("SL2_NATIVE_HUD_GUI_TEST"),
    reason="requires niri, a 1920×1080 logical output and writable /dev/uinput",
)
@pytest.mark.parametrize("embed", [False, True], ids=["legacy", "arena"])
def test_gui_takeover_blocks_strict_input_and_discards_old_decision(
    tmp_path, monkeypatch, embed
):
    assert shutil.which("niri")
    profile = PlatformProfile(
        display_driver="wayland", arena_embed=embed, fullscreen_embed=False
    )
    captured = {}
    deciding, release = Event(), Event()
    start_process = ProcessLauncher.__enter__

    def capture_log(launcher):
        result = start_process(launcher)
        captured.update(log=launcher.log_path, pid=launcher.ready.pid)
        return result

    monkeypatch.setattr(ProcessLauncher, "__enter__", capture_log)
    monkeypatch.delenv("NINEFOLD_HUD_TOGGLE_KEY", raising=False)

    class SlowAgent(HeuristicAgent):
        def _decide(self, observation):
            if not deciding.is_set():
                deciding.set()
                assert release.wait(40)
            return super()._decide(observation)

    def attach(client):
        if client is not None:
            captured["client"] = client

    runner = RunOrchestrator(
        SlowAgent(),
        profile=profile,
        config=RunConfig(seed="FLOWTEST", start_room_mode="Monster"),
        trace_dir=tmp_path,
        headless=False,
        allow_human_takeover=True,
        boundary_timeout=100,
        callbacks=RunCallbacks(on_client_changed=attach),
    )

    def wait_for_hud(message, count=1):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            log = captured["log"].read_text(errors="replace")
            if log.count(message) >= count:
                return
            time.sleep(0.06)
        raise AssertionError(f"Expected {message!r} {count} time(s)")

    outputs = json.loads(subprocess.check_output(["niri", "msg", "--json", "outputs"]))
    displays = {
        name: data["logical"] for name, data in outputs.items() if data["logical"]
    }
    monitor, screen = next(
        (name, screen)
        for name, screen in displays.items()
        if (screen["width"], screen["height"]) == (1920, 1080)
    )
    left = min(display["x"] for display in displays.values())
    top = min(display["y"] for display in displays.values())
    width = max(display["x"] + display["width"] for display in displays.values()) - left
    height = (
        max(display["y"] + display["height"] for display in displays.values()) - top
    )

    with (
        ThreadPoolExecutor(max_workers=1) as pool,
        wayland_input() as keyboard,
        wayland_input(width, height) as mouse,
    ):
        run = pool.submit(runner.run, max_decisions=1)
        try:
            deadline = time.monotonic() + 45
            window = None
            while time.monotonic() < deadline and window is None:
                if "log" in captured:
                    windows = json.loads(
                        subprocess.check_output(["niri", "msg", "--json", "windows"])
                    )
                    window = next(
                        (win for win in windows if win["pid"] == captured["pid"]), None
                    )
                if window is None:
                    time.sleep(0.1)
            assert window is not None
            target = ("--id", str(window["id"]))
            for args in (
                ("move-window-to-monitor", *target, monitor),
                ("focus-window", *target),
            ):
                subprocess.run(["niri", "msg", "action", *args], check=True, timeout=5)
            if embed:
                subprocess.run(
                    ["niri", "msg", "action", "fullscreen-window", *target],
                    check=True,
                    timeout=5,
                )
            assert deciding.wait(100)
            client = captured["client"]
            if not embed:
                client.window_mode("fullscreen")
            time.sleep(0.75)

            def key(code):
                keyboard((1, code, 1))
                keyboard((1, code, 0))

            def move(x, y):
                mouse((3, 0, screen["x"] - left + x), (3, 1, screen["y"] - top + y))

            def move_game(x, y):
                scale = 23 / 30 if embed else 1
                move(round(x * scale), round(y * scale))

            def drag_card(*, across_panel=False):
                move_game(957, 907)
                mouse((1, 272, 1))  # BTN_LEFT
                try:
                    if not embed or across_panel:
                        move(1655, 410)
                    else:
                        move_game(1180, 715)
                    if not across_panel:
                        move_game(1437, 633)  # Cubex Construct hitbox
                finally:
                    mouse((1, 272, 0))

            def wait_layout(mode):
                deadline = time.monotonic() + 5
                while (info := client.info())["layoutState"] != mode:
                    assert time.monotonic() < deadline, info
                    time.sleep(0.05)
                assert info["gameVisibleSize"] == [1920, 1080]
                if mode == "full":
                    assert info["gameRect"] == [0, 0, 1920, 1080]
                    assert info["rightPanelRect"] is info["bottomPanelRect"] is None
                else:
                    assert info["gameRect"] == [0, 0, 1472, 828]
                    assert info["rightPanelRect"] == [1472, 0, 448, 1080]
                    assert info["bottomPanelRect"] == [0, 828, 1472, 252]

            baseline = client.observe(include_audit=True)
            assert baseline["allowHumanTakeover"] and baseline["controlMode"] == "ai"
            wait_for_hud("HUD mounted layer=2 zhs=True/True/True toggle=F8")
            for count in range(1, 4):
                client.hud_push({"thinking": f"实时思考 {count}"})
                key(66)  # KEY_F8
                if embed:
                    wait_layout("full")
                else:
                    wait_for_hud("HUD hidden", count)
                key(66)
                if embed:
                    wait_layout("split")
                else:
                    wait_for_hud("HUD expanded", count)
            key(18)  # KEY_E, end turn
            drag_card()
            time.sleep(0.25)
            strict = client.observe(include_audit=True)
            for field in ("audit", "observationVersion", "legalActions"):
                assert strict[field] == baseline[field]
            client.request("hud.control", action="pause")
            client.request("hud.control", action="takeover.enter")
            human = wait_for(client, lambda obs: obs["controlMode"] == "human_takeover")
            assert human["ownershipEpoch"] > baseline["ownershipEpoch"]
            assert not human["legalActions"] and not human["decisionReady"]
            with pytest.raises(ProtocolError, match="ERR_CONTROL_OWNERSHIP"):
                client.submit(baseline, 999, action=baseline["legalActions"][0])
            if embed:
                drag_card(across_panel=True)
                wait_for_hud("Arena gesture canceled (panel)")
                after_cancel = client.observe(include_audit=True)
                assert after_cancel["player"]["hand"] == human["player"]["hand"]
                assert after_cancel["audit"] == human["audit"]
            drag_card()
            changed = wait_for(
                client,
                lambda obs: len(obs["player"]["hand"]) < len(human["player"]["hand"]),
            )
            assert changed["observationVersion"] > human["observationVersion"]
            client.request("hud.control", action="takeover.exit")
            handback = wait_for(
                client, lambda obs: obs["controlMode"] == "ai" and obs["decisionReady"]
            )
            assert handback["ownershipEpoch"] > human["ownershipEpoch"]
            assert handback["decisionSeq"] > baseline["decisionSeq"]
            assert digest(handback) != digest(baseline)
            with pytest.raises(ProtocolError, match="ERR_STALE_OBSERVATION"):
                client.submit(baseline, 999, action=baseline["legalActions"][0])
            client.request("hud.control", action="resume")
            release.set()
            result = run.result(timeout=20)
        finally:
            release.set()
            runner.abort()
            with suppress(Exception):
                run.result(timeout=10)
    trace = read_trace(result.trace_path)
    assert result.terminal["strict_replayable"] is False
    assert (
        result.terminal["human_takeover_segments"][0]["enter_epoch"]
        == human["ownershipEpoch"]
    )
    assert (
        result.terminal["human_takeover_segments"][0]["exit_epoch"]
        == handback["ownershipEpoch"]
    )
    assert (
        next(event for event in trace if event["type"] == "decision")["decision_seq"]
        == handback["decisionSeq"]
    )
    with pytest.raises(ValueError, match="cannot be strictly replayed"):
        ReplayAgent(result.trace_path)


@contextmanager
def wayland_input(width=1, height=1):
    import fcntl

    # A virtual Wayland keyboard can report F8 as Escape in this Godot build.
    # Use Linux input events to exercise the compositor's physical key path.
    with open("/dev/uinput", "wb", buffering=0) as device:
        mouse = width > 1
        fcntl.ioctl(device, 0x40045564, 1)  # UI_SET_EVBIT, EV_KEY
        for code in range(272, 277) if mouse else (1, 18, 30, 66, 103, 108):
            fcntl.ioctl(device, 0x40045565, code)  # UI_SET_KEYBIT
        if mouse:
            fcntl.ioctl(device, 0x40045564, 3)  # EV_ABS
            for axis in (0, 1):
                fcntl.ioctl(device, 0x40045567, axis)  # UI_SET_ABSBIT
        device.write(
            struct.pack(
                "80sHHHHI256i",
                b"SL2 HUD test input",
                3,
                4660,
                22136,
                1,
                0,
                width - 1,
                height - 1,
                *([0] * 254),
            )
        )
        fcntl.ioctl(device, 0x5501)  # UI_DEV_CREATE
        try:
            time.sleep(0.8)

            def send(*events):
                device.write(
                    b"".join(
                        struct.pack("llHHi", 0, 0, kind, code, value)
                        for kind, code, value in (*events, (0, 0, 0))
                    )
                )
                time.sleep(0.18)

            yield send
        finally:
            fcntl.ioctl(device, 0x5502)  # UI_DEV_DESTROY
