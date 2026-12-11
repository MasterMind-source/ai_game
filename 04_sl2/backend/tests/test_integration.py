"""Live Protocol 0.4 tests against the local Ninefold build and read-only template."""

import json
import os
import runpy
import shutil
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import pytest

from sl2_arena.agents.heuristic import HeuristicAgent
from sl2_arena.agents.replay import ReplayAgent
from sl2_arena.rpc.client import Protocol04Client, ProtocolError
from sl2_arena.rpc.config import PROJECT_ROOT, PlatformProfile, RunConfig
from sl2_arena.rpc.launcher import ProcessLauncher
from sl2_arena.rpc.sandbox import SandboxDirManager
from sl2_arena.runner import RunCallbacks, RunOrchestrator
from sl2_arena.trace import digest, file_hash, read_trace, template_hashes

PROFILE = PlatformProfile()
SEED = "FLOWTEST"


def ninefold_pids():
    rows = subprocess.check_output(["ps", "-eo", "pid=,comm="], encoding="utf-8")
    return {
        int(pid)
        for pid, command in (row.split(maxsplit=1) for row in rows.splitlines())
        if command == "ninefold"
    }


# A desktop or a separate test session can already own a host when pytest starts.
PREEXISTING_NINEFOLD = ninefold_pids() if PROFILE.platform == "linux" else set()


@pytest.fixture
def pristine_template():
    hashes = template_hashes(PROFILE.template)
    assert hashes
    yield hashes
    assert template_hashes(PROFILE.template) == hashes


def assert_reaped(ready, sandbox):
    assert not sandbox.exists()
    with pytest.raises(OSError):
        with socket.create_connection(("127.0.0.1", ready.port), timeout=1):
            pytest.fail(f"PID {ready.pid} still has a listening port")
    if os.name == "posix":
        with pytest.raises(ChildProcessError):
            os.waitpid(ready.pid, os.WNOHANG)


def finish_floor_two(observation):
    return observation["totalFloor"] == 2 and observation["awaiting"] == "map"


def test_protocol_contract_and_speed(pristine_template):
    def play(scale, exercise_contract):
        config = RunConfig(seed=SEED, start_room_mode="Monster")
        with SandboxDirManager(PROFILE) as sandbox:
            with ProcessLauncher(sandbox, config, launch_mode="bootstrap") as host:
                client = Protocol04Client(host.ready)
                assert client.identity["launchMode"] == "bootstrap"
                assert (
                    Path(client.identity["userDataDir"])
                    == sandbox.data_dir / "SlayTheSpire2"
                )
                try:
                    with pytest.raises(ProtocolError, match="ERR_START_OWNER_MISMATCH"):
                        client.start(**config.start_fields())
                    with pytest.raises(ProtocolError, match="ERR_DEBUG_DISABLED"):
                        client.request("state")
                    obs = client.wait_for_decision_ready(include_audit=True)
                    assert all(
                        "renderedDesc" in relic for relic in obs["player"]["relics"]
                    )
                    assert all(
                        {"energyCost", "renderedDesc", "rarity"} <= card.keys()
                        for card in obs["player"]["masterDeck"]
                    )
                    public = client.observe()
                    assert (
                        "audit" not in public
                        and "ordered" not in public["player"]["drawPile"]
                    )
                    assert client.speed_set(scale)["scale"] == scale
                    first = HeuristicAgent().decide(obs).resolve(obs)["action"]
                    if exercise_contract:
                        stale = obs | {
                            "observationVersion": obs["observationVersion"] - 1
                        }
                        with pytest.raises(
                            ProtocolError, match="ERR_STALE_OBSERVATION"
                        ):
                            client.submit(stale, 1000, action=first)
                        assert (
                            client.observe(include_audit=True)["audit"] == obs["audit"]
                        )

                        # Both peers send before either reads its ACK, reproducing competing submits.
                        fields = dict(
                            cmd="submit",
                            runId=obs["runId"],
                            decisionSeq=obs["decisionSeq"],
                            observationVersion=obs["observationVersion"],
                            actionId=first["actionId"],
                            handle=first["handle"],
                        )
                        with (
                            socket.create_connection(
                                ("127.0.0.1", host.ready.port), timeout=5
                            ) as peer_a,
                            socket.create_connection(
                                ("127.0.0.1", host.ready.port), timeout=5
                            ) as peer_b,
                        ):
                            for sequence, peer in enumerate((peer_a, peer_b), 1):
                                peer.sendall(
                                    (
                                        json.dumps(fields | {"actionSeq": sequence})
                                        + "\n"
                                    ).encode("utf-8")
                                )
                            replies = []
                            for peer in (peer_a, peer_b):
                                with peer.makefile("r", encoding="utf-8") as lines:
                                    replies.append(json.loads(lines.readline()))
                        assert [reply.get("status") for reply in replies].count(
                            "accepted"
                        ) == 1, replies
                        rejected = next(reply for reply in replies if not reply["ok"])
                        assert rejected["code"] == "ERR_DECISION_OCCUPIED", replies
                        sequence = next(
                            reply["actionSeq"] for reply in replies if reply["ok"]
                        )
                        settled = client.wait_for_settlement(sequence)
                        assert settled["status"] == "committed"
                        assert client.submit(obs, sequence, action=first) == settled
                        with pytest.raises(
                            ProtocolError, match="ERR_IDEMPOTENCY_CONFLICT"
                        ):
                            client.submit(
                                obs, sequence, action=first | {"handle": "different"}
                            )
                    else:
                        client.submit(obs, 1, action=first)
                        assert client.wait_for_settlement(1)["status"] == "committed"

                    hashes = [digest(obs)]
                    previous = obs
                    obs = client.wait_for_decision_ready(
                        include_audit=True, after_decision_seq=obs["decisionSeq"]
                    )
                    assert (
                        len(obs["player"]["hand"])
                        == len(previous["player"]["hand"]) - 1
                    )
                    if exercise_contract:
                        # Drop the genuine host reply at the transport boundary and force the retry.
                        real_exchange = client._exchange
                        requests = []
                        seen = []

                        def drop_ack(request, timeout):
                            fields = json.loads(request)
                            assert fields.pop("rpcDeadlineUnixMs") > 0
                            requests.append(fields)
                            response = real_exchange(request, timeout)
                            seen.append(response)
                            if len(requests) == 1:
                                raise TimeoutError("simulated lost ACK")
                            return response

                        client._exchange = drop_ack
                        try:
                            payload = HeuristicAgent().decide(obs).resolve(obs)
                            result = client.submit(obs, 3, **payload)
                        finally:
                            client._exchange = real_exchange
                        assert requests[0] == requests[1]
                        assert (
                            seen[0]["status"] == "accepted" and result["actionSeq"] == 3
                        )
                        assert client.wait_for_settlement(3)["status"] == "committed"
                        hashes.append(digest(obs))
                        obs = client.wait_for_decision_ready(
                            include_audit=True, after_decision_seq=obs["decisionSeq"]
                        )
                    for sequence in range(4, 60):
                        hashes.append(digest(obs))
                        if obs["awaiting"] == "map":
                            assert obs["map"]["actIndex"] == obs["actIndex"]
                            assert isinstance(obs["map"]["nodes"], list)
                            assert all(
                                {"col", "row", "type", "children"} <= node.keys()
                                for node in obs["map"]["nodes"]
                            )
                            break
                        payload = HeuristicAgent().decide(obs).resolve(obs)
                        client.submit(obs, sequence, **payload)
                        result = client.wait_for_settlement(sequence)
                        assert result["status"] in {"committed", "selection_opened"}
                        obs = client.wait_for_decision_ready(
                            include_audit=True, after_decision_seq=obs["decisionSeq"]
                        )
                    assert obs["awaiting"] == "map"
                    terminal = client.run_abandon()["terminal"]
                    assert terminal["outcome"] == "abandoned"
                    assert (
                        client.observe()["terminal"]
                        == client.observe()["terminal"]
                        == terminal
                    )
                    assert client.info()["timeScale"] == 1.0
                finally:
                    client.quit()
                    host.close(grace=3)
        assert host.process.poll() == 0
        assert_reaped(host.ready, sandbox.path)
        return hashes

    hashes = [play(scale, scale == 1.0) for scale in (1.0, 1.5, 2.0)]
    assert hashes[0] == hashes[1] == hashes[2]


@pytest.fixture(scope="module")
def floor_two_recording(tmp_path_factory):
    directory = tmp_path_factory.mktemp("recording")
    config = RunConfig(seed=SEED)
    snapshots = []
    recorded = RunOrchestrator(
        HeuristicAgent(),
        config=config,
        trace_dir=directory,
        callbacks=RunCallbacks(on_state_snapshot=snapshots.append),
    ).run(stop_at=finish_floor_two)
    event_snapshots = [item for item in snapshots if item.get("awaiting") == "event"]
    assert event_snapshots
    assert event_snapshots[0]["event"]["id"]
    assert isinstance(event_snapshots[0]["event"]["description"], str)
    events = read_trace(recorded.trace_path)
    assert events[0]["effective_config"]["startRoomMode"] == "Unassigned"
    assert events[0]["template_hashes"] == template_hashes(PROFILE.template)
    assert events[0]["pack_name"] == PROFILE.main_pack.name
    assert events[0]["pack_hash"] == file_hash(PROFILE.main_pack)
    settlements = {
        event["action_seq"]: event for event in events if event["type"] == "settlement"
    }
    child = settlements[2]
    assert settlements[1]["status"] == "selection_opened"
    assert child["parent_settlement"]["action_seq"] == 1
    assert child["parent_settlement"]["status"] == "committed"
    decisions = {
        (event["floor"], event["awaiting"])
        for event in events
        if event["type"] == "decision"
    }
    assert {
        (1, "event"),
        (1, "select"),
        (2, "none"),
        (2, "reward"),
        (2, "card"),
    } <= decisions
    map_snapshots = [item for item in snapshots if item.get("awaiting") == "map"]
    assert map_snapshots and map_snapshots[-1]["map"]["nodes"]
    assert (
        recorded.terminal["totalFloor"] == 2
        and recorded.terminal["outcome"] == "abandoned"
    )
    assert recorded.decisions > 10
    assert_reaped(recorded.identity, recorded.sandbox_path)
    return recorded


@pytest.mark.parametrize(
    ("headless", "embed"),
    [(True, True), (False, False), (False, True)],
    ids=["headless", "wayland", "arena-wayland"],
)
def test_strict_replay(
    floor_two_recording, tmp_path, headless, embed, monkeypatch, pristine_template
):
    if not headless:
        if PROFILE.platform != "linux":
            pytest.skip("Wayland replay runs on Linux")
        assert os.environ.get("WAYLAND_DISPLAY"), "Live Wayland is required"
        monkeypatch.delenv("DISPLAY", raising=False)
    profile = PlatformProfile(display_driver="wayland", arena_embed=embed)
    niri = (
        shutil.which("niri") if not headless and os.environ.get("NIRI_SOCKET") else None
    )
    windows = []

    class WindowReplay(ReplayAgent):
        def _decide(self, observation):
            if niri and not windows:
                reply = subprocess.check_output(
                    [niri, "msg", "--json", "windows"], encoding="utf-8"
                )
                windows.extend(json.loads(reply))
            return super()._decide(observation)

    def verify_layout(client):
        if client is None:
            return
        info = client.info()
        assert info["embedMode"] is (embed and not headless)
        if info["embedMode"]:
            assert info["gameVisibleSize"] == [1920, 1080]
            assert info["gameRenderSize"] == [1472, 828]
            assert info["gameRect"] == [0, 0, 1472, 828]
            assert info["rightPanelRect"] == [1472, 0, 448, 1080]
            assert info["bottomPanelRect"] == [0, 828, 1472, 252]

    replay = WindowReplay(floor_two_recording.trace_path)
    result = RunOrchestrator(
        replay,
        profile=profile,
        headless=headless,
        trace_dir=tmp_path,
        callbacks=RunCallbacks(on_client_changed=verify_layout),
    ).run()
    assert replay.exhausted and result.decisions == floor_two_recording.decisions
    assert result.terminal == floor_two_recording.terminal
    if niri:
        assert any(window.get("pid") == result.identity.pid for window in windows)
    source = read_trace(floor_two_recording.trace_path)
    copied = read_trace(result.trace_path)
    for expected, actual in zip(source[1:-1], copied[1:-1], strict=True):
        assert expected["type"] == actual["type"]
        keys = (
            ("candidate_handles", "canonical_pre_hash", "chosen_action")
            if actual["type"] == "decision"
            else ("canonical_post_hash", "status", "rng_counters", "time_scale")
        )
        assert {key: expected[key] for key in keys} == {
            key: actual[key] for key in keys
        }
    assert_reaped(result.identity, result.sandbox_path)
    timeline = json.loads(
        (tmp_path / copied[0]["run_id"] / "recording_timeline.json").read_text()
    )
    assert timeline["run_id"] == copied[0]["run_id"]
    events = timeline["events"]
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert [event["t_rel_ms"] for event in events] == sorted(
        event["t_rel_ms"] for event in events
    )
    anchors = [
        (event["decision_seq"], event["action_seq"])
        for event in copied
        if event["type"] == "decision"
    ]
    assert anchors == [
        (event["decision_seq"], event["action_seq"])
        for event in events
        if event["type"] == "decision"
    ]
    assert [
        event["action_seq"] for event in copied if event["type"] == "settlement"
    ] == [event["action_seq"] for event in events if event["type"] == "settlement"]
    assert next(
        event["terminal"] for event in events if event["type"] == "terminal"
    ) == {key: value for key, value in copied[-1].items() if key != "type"}


def test_two_process_isolation_and_controls(pristine_template, tmp_path):
    rendezvous = Barrier(2, timeout=45)
    paused = Event()
    release = Event()

    class ConcurrentAgent(HeuristicAgent):
        def __init__(self, *, controlled):
            self.controlled = controlled
            self.first = True

        def _decide(self, observation):
            if self.first:
                self.first = False
                rendezvous.wait()
                if self.controlled:
                    paused.set()
                    assert release.wait(20)
            return super()._decide(observation)

    first = RunOrchestrator(
        ConcurrentAgent(controlled=True),
        config=RunConfig(seed=SEED),
        trace_dir=tmp_path,
        launch_mode="bootstrap",
    )
    second = RunOrchestrator(
        ConcurrentAgent(controlled=False),
        config=RunConfig(seed="ISOLATIONB", character="SILENT"),
        trace_dir=tmp_path,
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(first.run, stop_at=lambda obs: obs["totalFloor"] >= 2)
        b = pool.submit(second.run, stop_at=lambda obs: obs["totalFloor"] >= 2)
        try:
            assert paused.wait(50)
            first.pause()
            first.set_speed(1.5)
            release.set()
            result_b = b.result(timeout=45)
            assert not a.done()
            # The paused run has only written its header, so no first action was submitted.
            headers = [
                read_trace(path)
                for path in tmp_path.glob("*.jsonl")
                if path != result_b.trace_path
            ]
            assert len(headers) == 1 and [event["type"] for event in headers[0]] == [
                "trace_header"
            ]
        finally:
            release.set()
            first.resume()
        result_a = a.result(timeout=45)
    assert result_a.identity.pid != result_b.identity.pid
    assert result_a.identity.port != result_b.identity.port
    assert result_a.sandbox_path != result_b.sandbox_path
    assert result_a.terminal["outcome"] == result_b.terminal["outcome"] == "abandoned"
    assert result_a.terminal["totalFloor"] == result_b.terminal["totalFloor"] == 2
    trace_a, trace_b = read_trace(result_a.trace_path), read_trace(result_b.trace_path)
    assert trace_a[0]["effective_config"]["rawSeed"] == SEED
    assert trace_b[0]["effective_config"]["rawSeed"] == "ISOLATIONB"
    assert trace_a[0]["effective_config"]["character"] == "IRONCLAD"
    assert trace_b[0]["effective_config"]["character"] == "SILENT"
    assert trace_a[0]["run_id"] != trace_b[0]["run_id"]
    assert trace_a[2]["time_scale"] == 1.5 and trace_b[2]["time_scale"] == 1.0
    assert_reaped(result_a.identity, result_a.sandbox_path)
    assert_reaped(result_b.identity, result_b.sandbox_path)


def test_act_transition_offers_ancient_and_heals(pristine_template, monkeypatch):
    popen = subprocess.Popen

    def launch_debug(*args, **kwargs):
        kwargs["env"]["NINEFOLD_STRICT_PROTOCOL"] = "0"
        return popen(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch_debug)
    config = RunConfig(seed=SEED, start_room_mode="Boss")
    with SandboxDirManager(PROFILE) as sandbox:
        with ProcessLauncher(sandbox, config) as host:
            client = Protocol04Client(host.ready)
            client.start(**config.start_fields())
            obs = client.wait_for_decision_ready()
            client.speed_set(2.0)
            agent = HeuristicAgent()
            for sequence in range(1, 30):
                if obs["awaiting"] == "act":
                    break
                if obs["combat"]:
                    client.request("player.buff", enemyHp=1)
                    obs = client.wait_for_decision_ready()
                if obs["awaiting"] == "reward":
                    skip = next(
                        action
                        for action in obs["legalActions"]
                        if action["kind"] == "reward_skip"
                    )
                    client.submit(obs, sequence, action=skip)
                else:
                    client.submit(obs, sequence, **agent.decide(obs).resolve(obs))
                result = client.wait_for_settlement(sequence)
                assert result["status"] == "committed", result
                obs = client.wait_for_decision_ready(
                    after_decision_seq=obs["decisionSeq"]
                )
            assert obs["awaiting"] == "act"
            assert obs["actIndex"] == 0
            injured = client.request("player.buff", hp=20)
            obs = client.wait_for_decision_ready()
            (proceed,) = [
                action
                for action in obs["legalActions"]
                if action["kind"] == "act_proceed"
            ]
            client.submit(obs, sequence, action=proceed)
            assert client.wait_for_settlement(sequence)["status"] == "committed"
            act_map = client.wait_for_decision_ready(
                after_decision_seq=obs["decisionSeq"]
            )
            assert act_map["actIndex"] == 1
            assert act_map["awaiting"] == "map"
            assert act_map["map"]["currentCoord"] is None
            assert act_map["player"]["hp"] == injured["hp"] == 20
            (start,) = [
                action
                for action in act_map["legalActions"]
                if action["kind"] == "map_go"
            ]
            assert start["params"]["type"] == "Ancient"
            coord = [start["params"]["col"], start["params"]["row"]]
            assert coord[1] == 0
            (node,) = [
                node
                for node in act_map["map"]["nodes"]
                if [node["col"], node["row"]] == coord
            ]
            assert node["type"] == "Ancient"
            assert node["children"] and all(row == 1 for _, row in node["children"])

            client.submit(act_map, sequence + 1, action=start)
            assert client.wait_for_settlement(sequence + 1)["status"] == "committed"
            event = client.wait_for_decision_ready(
                after_decision_seq=act_map["decisionSeq"]
            )
            assert event["actIndex"] == 1
            assert event["mapCoord"] == coord
            assert event["roomType"] == "Event"
            assert event["awaiting"] == "event"
            assert event["event"]["id"] != "NEOW"
            assert any(
                action["kind"] == "event_choose" and not action["params"]["proceed"]
                for action in event["legalActions"]
            )
            assert event["player"]["hp"] == event["player"]["maxHp"] > injured["hp"]


def test_remaining_host_contract_gates(tmp_path, pristine_template):
    if PROFILE.platform != "linux":
        pytest.skip("The host QA harness uses the Linux distribution")
    qa = PROJECT_ROOT / "ninefold" / "tools" / "qa" / "protocol_0_4.py"
    # The existing host checks use test-only fixtures to reach and exercise both final bosses.
    checks = runpy.run_path(str(qa))
    checks["selections"](tmp_path)
    checks["treasure"](tmp_path)
    checks["defeat"](tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [
            pool.submit(checks["a10"], tmp_path, victory) for victory in (True, False)
        ]
        for result in results:
            result.result()


def test_no_stray_ninefold_processes():
    if PROFILE.platform == "linux":
        assert not ninefold_pids() - PREEXISTING_NINEFOLD


def test_replay_legacy_trace_with_parent_selection(floor_two_recording, tmp_path):
    legacy = tmp_path / "legacy.jsonl"
    events = read_trace(floor_two_recording.trace_path)
    events[0].pop("pack_name")
    events[0].pop("pack_hash")
    for event in events:
        event.pop("parent_settlement", None)
    legacy.write_text("".join(json.dumps(event) + "\n" for event in events))
    result = RunOrchestrator(ReplayAgent(legacy), trace_dir=tmp_path).run()
    assert result.terminal == floor_two_recording.terminal


@pytest.mark.skipif(sys.platform != "linux", reason="Headless Linux distribution")
def test_expired_rpc_is_skipped_and_old_run_commands_are_rejected(
    tmp_path, monkeypatch
):
    popen = subprocess.Popen

    def launch_probe(*args, **kwargs):
        kwargs["env"]["NINEFOLD_STRICT_PROTOCOL"] = "0"
        return popen(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch_probe)

    class PersistentSandbox(SandboxDirManager):
        def environment(self):
            return super().environment() | {
                "NINEFOLD_PERSISTENT_HOST": "1",
                "NINEFOLD_DETERMINISM_PROBE": "1",
            }

    config = RunConfig(seed=SEED, start_room_mode="Monster")
    with PersistentSandbox(PROFILE, parent=tmp_path) as sandbox:
        with ProcessLauncher(sandbox, config) as host:
            client = Protocol04Client(host.ready)
            try:
                client.start(**config.start_fields())
                first = client.wait_for_decision_ready()
                epoch = client.info()["startEpoch"]
                client.request("probe.pause_dispatch")
                with pytest.raises(TimeoutError):
                    client.request("run.reset", runId=first["runId"], timeout=0.2)
                # The host answers after the dispatch pause without resetting the run.
                assert client.info()["hostPhase"] == "in_run"
                assert client.observe()["runId"] == first["runId"]
                client.run_reset()
                with pytest.raises(ProtocolError, match="ERR_STALE_RUN"):
                    client.request("run.reset", startEpoch=epoch)
                assert client.run_reset()["hostPhase"] == "menu_ready"
                client.start(**config.start_fields())
                second = client.wait_for_decision_ready()
                assert second["runId"] != first["runId"]
                for cmd, fields in (
                    ("run.reset", {}),
                    ("run.abandon", {}),
                    ("speed.set", {"scale": 2.0}),
                    ("action.status", {"actionSeq": 1}),
                ):
                    for identity in (
                        {},
                        {"runId": None},
                        {"runId": ""},
                        {"runId": first["runId"]},
                    ):
                        with pytest.raises(ProtocolError, match="ERR_STALE_RUN"):
                            client.request(cmd, **identity, **fields)
                with pytest.raises(ProtocolError, match="ERR_STALE_RUN"):
                    client.request("start", startEpoch=epoch, **config.start_fields())
                assert client.info()["timeScale"] == 1.0
                assert client.speed_set(1.5)["scale"] == 1.5
                assert client.observe()["runId"] == second["runId"]
                client.request("probe.hold_reset")
                with pytest.raises(ProtocolError, match="ERR_RESET_FAILED.*15s"):
                    client.run_reset(timeout=20)
                assert client.info()["hostPhase"] == "reset_failed"
                with pytest.raises(ProtocolError, match="ERR_RESET_FAILED"):
                    client.request("start", **config.start_fields())
            finally:
                client.quit()
                host.close(grace=2)
    assert_reaped(host.ready, sandbox.path)
