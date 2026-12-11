import asyncio
import json
import time
from pathlib import Path

import pytest

from sl2_arena.rpc.config import PlatformProfile
from sl2_arena.server.events import HudHub
from sl2_arena.tournament import (
    TournamentAgent,
    TournamentRequest,
    TournamentService,
    rank_results,
    recalculate_standings,
    verify_standings,
)
from sl2_arena.trace.timeline import RecordingTimeline


def report():
    participants = [
        {"participant_id": "002", "status": "failed", "decisions": 0},
        {
            "participant_id": "001",
            "status": "stopped",
            "decisions": 8,
            "terminal": {
                "execution_status": "stopped",
                "bossesDefeated": 1,
                "totalFloor": 5,
                "hpBeforeKill": 20,
            },
        },
    ]
    return {
        "schema_version": 1,
        "ranking_rule_version": "sl2-same-seed-v1",
        "participants": participants,
        "standings": rank_results(participants),
    }


def test_offline_standings_recalculation():
    saved = report()
    assert verify_standings(saved)
    assert recalculate_standings(saved) == saved["standings"]
    saved["standings"][0]["rank"] = 2
    assert not verify_standings(saved)


def test_ranking_is_stable_for_ties():
    rows = [{"participant_id": value} for value in ("b", "a")]
    assert [row["participant_id"] for row in rank_results(rows)] == ["a", "b"]


def test_v3_decision_speed_scale_and_v2_offline_compatibility():
    from sl2_arena.tournament.ranking import recompute_standings
    from sl2_arena.tournament.ranking import (
        LEGACY_MATRIX_RANKING_RULE_VERSION,
        MATRIX_RANKING_RULE_VERSION,
    )

    base = {
        "schema_version": 1,
        "format": "custom",
        "per_run_timeout_sec": 600,
        "scoring_rule": {
            "type": "points_weighted",
            "win_points": 0,
            "boss_points": 0,
            "floor_points": 0,
            "hp_weight": 0,
            "speed_bonus": 100,
        },
        "entrants": [{"entrant_id": "fast"}, {"entrant_id": "slow"}],
        "matches": [
            {
                "entrant_id": "fast",
                "status": "completed",
                "floor": 1,
                "avg_decision_ms": 30,
                "terminal": {"totalFloor": 1},
            },
            {
                "entrant_id": "slow",
                "status": "completed",
                "floor": 1,
                "avg_decision_ms": 100,
                "terminal": {"totalFloor": 1},
            },
        ],
    }
    v3 = recompute_standings(
        {**base, "ranking_rule_version": MATRIX_RANKING_RULE_VERSION}
    )
    scores = {row["entrant_id"]: row["total_score"] for row in v3}
    assert scores["fast"] - scores["slow"] == 7.0

    old = {
        **base,
        "ranking_rule_version": LEGACY_MATRIX_RANKING_RULE_VERSION,
        "matches": [
            {
                "entrant_id": "fast",
                "status": "completed",
                "floor": 1,
                "elapsed_ms": 30000,
                "terminal": {"totalFloor": 1},
            },
            {
                "entrant_id": "slow",
                "status": "completed",
                "floor": 1,
                "elapsed_ms": 60000,
                "terminal": {"totalFloor": 1},
            },
        ],
    }
    old_scores = {
        row["entrant_id"]: row["total_score"] for row in recompute_standings(old)
    }
    assert old_scores == {"fast": 95.0, "slow": 90.0}


def test_timeline_trace_anchors_and_terminal():
    timeline = RecordingTimeline("service-run", "tournament")
    timeline.trace_event(
        {"type": "trace_header", "run_id": "engine-run", "effective_config": {}}
    )
    timeline.trace_event(
        {
            "type": "decision",
            "decision_seq": 3,
            "action_seq": 4,
            "awaiting": "reward",
            "chosen_action": {"handle": "reward"},
        }
    )
    timeline.trace_event({"type": "settlement", "action_seq": 4, "status": "ok"})
    timeline.trace_event(
        {
            "type": "terminal",
            "outcome": "victory",
            "execution_status": "completed",
            "defeatedBossIds": ["BOSS"],
        }
    )
    document = timeline.document(Path("run.jsonl"))
    assert document["run_id"] == "engine-run"
    decision, settlement = document["events"][1:3]
    assert (decision["decision_seq"], decision["action_seq"]) == (3, 4)
    assert settlement["action_seq"] == decision["action_seq"]
    assert document["events"][-1]["terminal"]["outcome"] == "victory"


def test_request_excludes_api_key_from_serialization():
    request = TournamentRequest(
        seed="FLOWTEST",
        agents=[
            TournamentAgent(name="one", api_key="secret"),
            TournamentAgent(name="two"),
        ],
    )
    assert "secret" not in request.model_dump_json()
    assert "secret" not in json.dumps(
        [agent.model_dump(exclude={"api_key"}) for agent in request.agents]
    )


def test_cancel_stops_unstarted_participants_and_persists(tmp_path, monkeypatch):
    import sl2_arena.tournament as tournament

    started = []

    class Runner:
        def __init__(self, *args, **kwargs):
            self.callbacks = kwargs["callbacks"]

        def run(self, **kwargs):
            started.append(True)
            time.sleep(0.1)
            raise RuntimeError("cancelled")

        def terminate(self):
            pass

        def abort(self):
            pass

    monkeypatch.setattr(tournament, "RunOrchestrator", Runner)
    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    profile = PlatformProfile(root=tmp_path, executable=tmp_path / "ninefold")
    service = TournamentService(
        profile, tmp_path / "traces", HudHub(), concurrency_limit=2
    )
    request = TournamentRequest(
        seed="SAME",
        concurrency=1,
        agents=[TournamentAgent(name=f"p{i}") for i in range(3)],
    )
    result = service.create(request)
    service.cancel(result["tournament_id"])
    service.shutdown()
    final = service.get(result["tournament_id"])
    assert final["status"] == "cancelled"
    assert len(started) <= 1
    assert [p["status"] for p in final["participants"]].count("cancelled") >= 1
    assert (
        tmp_path
        / "traces"
        / "tournaments"
        / result["tournament_id"]
        / "tournament_report.json"
    ).is_file()


def test_restart_recovers_interrupted_history_and_report(tmp_path):
    from sl2_arena.trace.timeline import write_json

    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    trace_dir = tmp_path / "traces"
    tournament_dir = trace_dir / "tournaments" / "interrupted"
    tournament_dir.mkdir(parents=True)
    record = {
        "tournament_id": "interrupted",
        "status": "running",
        "created_at": "2026-12-06T00:00:00+00:00",
        "seed": "SAME",
        "character": "IRONCLAD",
        "act": "OVERGROWTH",
        "ascension": 0,
        "start_room_mode": "unassigned",
        "max_decisions": 2,
        "per_run_timeout_sec": 10,
        "concurrency": 2,
        "agents": [],
        "template_hashes": {},
        "profile_binary": str(tmp_path / "ninefold"),
        "participants": [
            {"participant_id": "000", "name": "active", "status": "running"},
            {"participant_id": "001", "name": "waiting", "status": "queued"},
        ],
        "standings": [],
    }
    write_json(trace_dir / "tournaments" / "history.json", {"interrupted": record})
    service = TournamentService(
        PlatformProfile(root=tmp_path, executable=tmp_path / "ninefold"),
        trace_dir,
        HudHub(),
    )
    recovered = service.get("interrupted")
    assert recovered["status"] == "failed"
    assert [row["status"] for row in recovered["participants"]] == [
        "failed",
        "cancelled",
    ]
    report = json.loads(Path(recovered["report_path"]).read_text())
    assert verify_standings(report)
    assert Path(recovered["timeline_path"]).is_file()


def test_timeout_terminates_participant_and_saves_failure(tmp_path, monkeypatch):
    import threading

    import sl2_arena.tournament as tournament

    terminated = []

    class Runner:
        def __init__(self, *args, **kwargs):
            self.stopped = threading.Event()
            self.timeline = None

        def run(self, **kwargs):
            self.stopped.wait()
            raise RuntimeError("process interrupted")

        def terminate(self):
            terminated.append(True)
            self.stopped.set()

        def abort(self):
            self.stopped.set()

    monkeypatch.setattr(tournament, "RunOrchestrator", Runner)
    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    service = TournamentService(
        PlatformProfile(root=tmp_path, executable=tmp_path / "ninefold"),
        tmp_path / "traces",
        HudHub(),
    )
    result = service.create(
        TournamentRequest(
            seed="TIMEOUT",
            per_run_timeout_sec=0.1,
            agents=[TournamentAgent(name="one"), TournamentAgent(name="two")],
        )
    )
    deadline = time.monotonic() + 5
    while service.get(result["tournament_id"])["status"] in {"queued", "running"}:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    record = service.get(result["tournament_id"])
    assert record["status"] == "completed_with_errors"
    assert [row["status"] for row in record["participants"]] == ["timeout", "timeout"]
    assert len(terminated) == 2
    assert verify_standings(json.loads(Path(record["report_path"]).read_text()))


def test_tournament_concurrency_has_a_safe_upper_bound():
    with pytest.raises(ValueError):
        TournamentRequest(
            seed="LIMIT",
            concurrency=5,
            agents=[TournamentAgent(name="one"), TournamentAgent(name="two")],
        )


def test_hud_hub_restores_tournament_and_run_snapshots():
    async def exercise():
        hub = HudHub()
        hub.broadcast(
            "tournament_update", {"tournament_id": "t-1", "status": "running"}
        )
        hub.broadcast(
            "run_meta",
            {"tournament_id": "t-1", "run_id": "r-1", "status": "running"},
        )
        hub.broadcast(
            "state_snapshot",
            {"tournament_id": "t-1", "run_id": "r-1", "state": {"totalFloor": 3}},
        )
        queue, initial = hub.subscribe(tournament_id="t-1", run_id="r-1")
        assert [event["type"] for event in initial] == [
            "tournament_update",
            "run_meta",
            "state_snapshot",
        ]
        hub.unsubscribe(queue)

    asyncio.run(exercise())


def test_same_seed_leaderboard_merges_runs_and_persisted_tournaments(tmp_path):
    from sl2_arena.server.manager import ArenaService

    service = ArenaService(trace_dir=tmp_path / "traces")
    service._records["single"] = {
        "run_id": "single",
        "seed": "BOARD",
        "mode": "headless",
        "agent": "single-agent",
        "status": "stopped",
        "decisions": 3,
        "terminal": {"totalFloor": 2, "bossesDefeated": 0, "hpBeforeKill": 15},
    }
    service.tournaments._records["history"] = {
        "tournament_id": "history",
        "seed": "BOARD",
        "standings": [
            {
                "participant_id": "000",
                "run_id": "tournament-run",
                "name": "tournament-agent",
                "status": "stopped",
                "decisions": 7,
                "terminal": {"totalFloor": 5, "bossesDefeated": 1, "hpBeforeKill": 25},
                "rank": 1,
            }
        ],
    }
    try:
        board = service._leaderboard("BOARD")
        assert [row["agent"] for row in board] == [
            "tournament-agent",
            "single-agent",
        ]
        assert [row["rank"] for row in board] == [1, 2]
    finally:
        service.shutdown()


def test_tournament_concurrency_and_rest_credential_exclusion(tmp_path, monkeypatch):
    from threading import Condition, Event

    from fastapi.testclient import TestClient

    import sl2_arena.tournament as tournament
    from sl2_arena.server.app import create_app
    from sl2_arena.server.manager import ArenaService

    changed = Condition()
    release = Event()
    launched = []
    active = peak = 0

    class Runner:
        def __init__(self, agent, **kwargs):
            assert kwargs["headless"] and not kwargs["allow_human_takeover"]
            self.config = kwargs["config"]
            self.template_path = kwargs["template_path"]
            self.timeline = None

        def run(self, **kwargs):
            nonlocal active, peak
            with changed:
                launched.append((self.config, self.template_path))
                active += 1
                peak = max(peak, active)
                changed.notify_all()
            try:
                assert release.wait(5)
            finally:
                with changed:
                    active -= 1
            raise RuntimeError("simulated failure")

        def abort(self):
            release.set()

    monkeypatch.setattr(tournament, "RunOrchestrator", Runner)
    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    trace_dir = tmp_path / "traces"
    arena = ArenaService(
        profile=PlatformProfile(root=tmp_path), trace_dir=trace_dir, native_desktop=True
    )
    request = {
        "seed": "PARALLEL",
        "character": "SILENT",
        "act": "HIVE",
        "ascension": 2,
        "start_room_mode": "Monster",
        "agents": [
            {
                "name": "one",
                "type": "llm",
                "model": "test",
                "base_url": "http://localhost:1/?token=private-token",
                "api_key": "private-key",
            },
            {"name": "two"},
            {"name": "three"},
        ],
    }
    with TestClient(create_app(arena)) as client:
        invalid = client.post("/api/tournaments", json={**request, "concurrency": 5})
        assert invalid.status_code == 422
        assert "private-key" not in invalid.text
        accepted = client.post("/api/tournaments", json=request)
        assert accepted.status_code == 202
        endpoint = "/api/tournaments/" + accepted.json()["tournament_id"]
        try:
            with changed:
                assert changed.wait_for(lambda: active == 2, timeout=3)
                assert len(launched) == 2
            assert client.get("/api/health").json()["active_run_id"] is None
            with client.websocket_connect(
                "/ws/hud?tournament_id=" + accepted.json()["tournament_id"]
            ) as ws:
                state = ws.receive_json()
                assert state["type"] == "tournament_update"
                assert [row["status"] for row in state["participants"]] == [
                    "running",
                    "running",
                    "queued",
                ]
        finally:
            release.set()
        deadline = time.monotonic() + 5
        while (finished := client.get(endpoint)).json()["status"] == "running":
            assert time.monotonic() < deadline
            time.sleep(0.02)
        saved = Path(finished.json()["report_path"]).read_text()
        assert verify_standings(json.loads(saved))
        assert len(launched) == 3 and peak == 2
        assert len({config for config, _ in launched}) == 1
        assert len({path for _, path in launched}) == 1
        for content in (
            accepted.text,
            finished.text,
            saved,
            (trace_dir / "tournaments" / "history.json").read_text(),
        ):
            assert "private-key" not in content
            assert "private-token" not in content


def test_tournament_startup_failure_still_produces_a_report(tmp_path, monkeypatch):
    import sl2_arena.tournament as tournament

    class BrokenRunner:
        def __init__(self, *args, **kwargs):
            raise ValueError("sensitive-provider-detail")

    monkeypatch.setattr(tournament, "RunOrchestrator", BrokenRunner)
    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    service = TournamentService(
        PlatformProfile(root=tmp_path), tmp_path / "traces", HudHub()
    )
    created = service.create(
        TournamentRequest(
            seed="FAIL", agents=[TournamentAgent(name="A"), TournamentAgent(name="B")]
        )
    )
    deadline = time.monotonic() + 5
    while (result := service.get(created["tournament_id"]))["status"] in {
        "queued",
        "running",
    }:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    service.shutdown()
    assert result["status"] == "completed_with_errors"
    report_text = Path(result["report_path"]).read_text()
    assert "sensitive-provider-detail" not in report_text
    assert verify_standings(json.loads(report_text))
    assert all(row["error"] == "ValueError" for row in result["participants"])


def test_restarted_and_evicted_run_id_subscriptions_restore_results(tmp_path):
    from sl2_arena.trace.timeline import write_json

    record = {
        "tournament_id": "old",
        "seed": "OLD",
        "status": "completed",
        "participants": [
            {"run_id": "target", "participant_id": "0", "status": "stopped", "floor": 5}
        ],
        "standings": [],
    }
    write_json(tmp_path / "tournaments" / "history.json", {"old": record})
    hub = HudHub()
    service = TournamentService(PlatformProfile(), tmp_path, hub)

    async def exercise():
        for evict in (False, True):
            if evict:
                for i in range(129):
                    hub.broadcast(
                        "run_finished",
                        {"tournament_id": "new", "run_id": str(i), "status": "failed"},
                    )
            queue, initial = hub.subscribe(run_id="target")
            assert len(initial) == 1
            assert initial[0]["type"] == "run_finished"
            assert initial[0]["tournament_id"] == "old"
            assert initial[0]["floor"] == 5
            hub.unsubscribe(queue)

    try:
        asyncio.run(exercise())
    finally:
        service.shutdown()


def test_global_concurrency_limit_covers_multiple_tournaments(tmp_path, monkeypatch):
    from threading import Condition, Event

    import sl2_arena.tournament as tournament

    condition, release = Condition(), Event()
    active = peak = started = 0

    class Runner:
        def __init__(self, *args, **kwargs):
            self.timeline = None

        def run(self, **kwargs):
            nonlocal active, peak, started
            with condition:
                active += 1
                started += 1
                peak = max(active, peak)
                condition.notify_all()
            try:
                assert release.wait(5)
            finally:
                with condition:
                    active -= 1
            raise RuntimeError("fixture")

        def abort(self):
            release.set()

    monkeypatch.setattr(tournament, "RunOrchestrator", Runner)
    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    service = TournamentService(
        PlatformProfile(root=tmp_path),
        tmp_path / "traces",
        HudHub(),
        concurrency_limit=2,
    )
    ids = []
    try:
        for seed in ("FIRST", "SECOND"):
            ids.append(
                service.create(
                    TournamentRequest(
                        seed=seed,
                        agents=[TournamentAgent(name=str(i)) for i in range(3)],
                    )
                )["tournament_id"]
            )
        with condition:
            assert condition.wait_for(lambda: active == 2, timeout=3)
        release.set()
        deadline = time.monotonic() + 5
        while any(service.get(tid)["status"] in {"queued", "running"} for tid in ids):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert peak == 2 and started == 6
    finally:
        release.set()
        service.shutdown()


@pytest.mark.parametrize("before_launch", [True, False])
def test_launcher_interrupt_reaps_child_during_startup(tmp_path, before_launch):
    import sys
    from threading import Thread

    from sl2_arena.rpc.config import RunConfig
    from sl2_arena.rpc.launcher import ProcessLauncher
    from sl2_arena.rpc.sandbox import SandboxDirManager

    class Profile(PlatformProfile):
        def args(self, **kwargs):
            return [sys.executable, "-c", "import time; time.sleep(60)"]

    template = tmp_path / "data" / "userdata.template"
    template.mkdir(parents=True)
    (template / "profile").write_text("fixture")
    failures = []
    with SandboxDirManager(
        Profile(root=tmp_path, executable=Path(sys.executable))
    ) as sandbox:
        launcher = ProcessLauncher(sandbox, RunConfig(), startup_timeout=5)
        if before_launch:
            launcher.interrupt()

        def launch():
            try:
                with launcher:
                    pytest.fail("Fixture must never become ready")
            except (InterruptedError, RuntimeError) as error:
                failures.append(error)

        thread = Thread(target=launch)
        thread.start()
        if not before_launch:
            deadline = time.monotonic() + 3
            while launcher.process is None:
                assert time.monotonic() < deadline
                time.sleep(0.01)
            launcher.interrupt()
        thread.join(timeout=5)
        assert not thread.is_alive()
        assert failures
        if before_launch:
            assert launcher.process is None
        else:
            assert launcher.process.returncode is not None
    assert not sandbox.path.exists()


def test_ranking_priorities_and_version_rejection():
    rows = [
        {
            "participant_id": "timeout",
            "status": "timeout",
            "terminal": {"totalFloor": 99},
        },
        {
            "participant_id": "stop",
            "status": "stopped",
            "terminal": {"totalFloor": 9, "bossesDefeated": 0},
        },
        {
            "participant_id": "defeat",
            "status": "completed",
            "terminal": {"outcome": "defeat", "totalFloor": 1, "bossesDefeated": 1},
        },
        {
            "participant_id": "win",
            "status": "completed",
            "terminal": {"outcome": "victory"},
        },
    ]
    assert [row["participant_id"] for row in rank_results(rows)] == [
        "win",
        "defeat",
        "stop",
        "timeout",
    ]
    with pytest.raises(ValueError, match="version"):
        recalculate_standings({**report(), "ranking_rule_version": "future"})


def test_512_match_ws_summary_budget_and_rest_details(tmp_path):
    from itertools import product

    from fastapi.testclient import TestClient

    from sl2_arena.server.app import create_app
    from sl2_arena.server.manager import ArenaService
    from sl2_arena.tournament.ranking import MATRIX_RANKING_RULE_VERSION

    arena = ArenaService(trace_dir=tmp_path / "traces", native_desktop=True)
    entrants = [
        {"entrant_id": f"{i:03d}", "name": f"{i}" + "选手" * 39} for i in range(8)
    ]
    matches = []
    for index, (seed, ascension, character, entrant) in enumerate(
        product(range(8), range(4), ("IRONCLAD", "SILENT"), entrants)
    ):
        matches.append(
            {
                **entrant,
                "run_id": f"{index:032x}",
                "participant_id": f"{entrant['entrant_id']}-{index:03d}",
                "status": "completed",
                "seed": str(seed) + "种" * 127,
                "ascension": ascension,
                "character": character,
                "algorithm_id": "heuristic",
                "algorithm_name": "算法" * 24,
                "floor": 50,
                "bosses": 3,
                "hp": 60,
                "trace_path": f"/some/path/{index}.jsonl",
                "terminal": {
                    "outcome": "victory",
                    "totalFloor": 50,
                    "bossesDefeated": 3,
                    "hpBeforeKill": 60,
                    "masterDeck": [
                        {"name": "卡牌" * 20, "id": f"CARD_{i}"} for i in range(30)
                    ],
                },
            }
        )
    record = {
        "schema_version": 1,
        "ranking_rule_version": MATRIX_RANKING_RULE_VERSION,
        "tournament_id": "cup",
        "status": "running",
        "format": "custom",
        "entrants": entrants,
        "participants": matches,
        "scoring_rule": TournamentRequest(
            seed="A", agents=[TournamentAgent(name="a"), TournamentAgent(name="b")]
        ).scoring_rule.model_dump(),
        "per_run_timeout_sec": 600,
    }
    assert len(matches) == 512
    arena.tournaments._records["cup"] = record
    arena.tournaments._publish(record)
    with TestClient(create_app(arena)) as client:
        with client.websocket_connect("/ws/hud?tournaments=1") as socket:
            packet = socket.receive_text()
            assert len(packet.encode("utf-8")) < 512 * 1024
            assert "masterDeck" not in packet
            event = json.loads(packet)
            assert len(event["participants"]) == 512
            assert len(event["standings"]) == 8
            assert event["revision"] == arena.tournaments.get("cup")["revision"]
        detail = client.get(f"/api/tournaments/cup/matches/{matches[0]['run_id']}")
        assert len(detail.json()["terminal"]["masterDeck"]) == 30


def test_recovery_isolates_bad_records_and_reconciles_jsonl_terminal(tmp_path, caplog):
    from sl2_arena.server.manager import ArenaService
    from sl2_arena.trace import TraceRecorder
    from sl2_arena.trace.timeline import write_json

    trace_dir = tmp_path / "traces"
    with TraceRecorder("completed-engine", trace_dir) as trace:
        trace.write(
            "trace_header",
            schema_version=1,
            run_id="completed-engine",
            effective_config={},
            platform="linux",
            template_hashes={},
            mod_version="0.4",
            fast_mode=True,
        )
        trace.write(
            "terminal",
            outcome="victory",
            ascension=0,
            totalFloor=50,
            bossesDefeated=3,
            defeatedBossIds=[],
            hpBeforeKill=65,
            maxHp=80,
            gold=23,
            masterDeck=[],
            execution_status="completed",
        )
    write_json(
        trace_dir / "history.json",
        {
            "completed": {"status": "running", "trace_path": str(trace.path)},
            "bad": ["broken"],
        },
    )
    (trace_dir / "seed_pools.json").write_text("{", encoding="utf-8")
    write_json(trace_dir / "tournament_presets.json", {"corrupt": {"name": None}})
    directory = trace_dir / "tournaments" / "cup"
    directory.mkdir(parents=True)
    (directory / "tournament_report.json").write_text("{", encoding="utf-8")
    damaged = directory / "invalid.json"
    damaged.write_text("[]", encoding="utf-8")
    write_json(
        trace_dir / "tournaments" / "history.json",
        {
            "cup": {
                "tournament_id": "cup",
                "status": "running",
                "participants": [
                    {
                        "participant_id": "01",
                        "run_id": "recovered",
                        "status": "running",
                        "trace_path": str(trace.path),
                        "timeline_path": str(directory / "missing.json"),
                    },
                    {
                        "participant_id": "02",
                        "status": "running",
                        "timeline_path": str(damaged),
                    },
                    None,
                ],
            },
            "bad": 1,
        },
    )
    arena = ArenaService(trace_dir=trace_dir, native_desktop=True)
    try:
        record = arena.get_run("completed")
        assert record["status"] == "completed" and record["replayable"]
        assert len(arena.list_runs()) == 1
        assert arena.seed_pools.list()
        assert arena.tournament_presets.list() == []
        result = arena.tournaments.get("cup")
        recovered, failed = result["participants"]
        assert recovered["status"] == "completed" and recovered["replayable"]
        assert Path(recovered["timeline_path"]).is_file()
        assert failed["status"] == "failed" and failed["timeline_path"] is None
        assert "Could not read child timeline" in caplog.text
        assert "Could not read tournament report" in caplog.text
    finally:
        arena.shutdown()

    (trace_dir / "history.json").write_text("{", encoding="utf-8")
    (trace_dir / "tournaments" / "history.json").write_text("[", encoding="utf-8")
    arena = ArenaService(trace_dir=trace_dir, native_desktop=True)
    try:
        assert arena.list_runs() == arena.tournaments.list() == []
    finally:
        arena.shutdown()


def test_cancel_does_not_signal_workers_on_persistence_failure(tmp_path, monkeypatch):
    from threading import Event, Thread

    service = TournamentService(PlatformProfile(), tmp_path, HudHub())
    cancelled = Event()
    service._records["cup"] = {"tournament_id": "cup", "status": "running"}
    service._active["cup"] = cancelled, Thread()

    def fail():
        raise OSError("Disk unavailable")

    monkeypatch.setattr(service, "_save", fail)
    with pytest.raises(OSError):
        service.cancel("cup")
    assert not cancelled.is_set()
    assert service._records["cup"]["status"] == "running"


def test_tournament_normalizes_host_capabilities_before_start():
    fields = {
        "format": "custom",
        "seed": "SAME",
        "agents": [{"name": "A"}, {"name": "B"}],
    }
    request = TournamentRequest(
        **fields,
        characters=["character.ironclad", "silent"],
        act="1",
        start_room_mode="shop",
    )
    assert request.characters == ["IRONCLAD", "SILENT"]
    assert request.act == "HIVE"
    assert request.start_room_mode == "Shop"
    for invalid in (
        {"characters": ["ironclad", "CHARACTER.IRONCLAD"]},
        {"character": "UNKNOWN"},
        {"act": "moon"},
        {"start_room_mode": "Map"},
    ):
        with pytest.raises(ValueError):
            TournamentRequest(**fields, **invalid)


def test_spirenet_mismatch_never_queues_matrix(tmp_path, monkeypatch):
    from sl2_arena.agents.spirenet import SpireNetAgent

    monkeypatch.setattr(
        TournamentAgent, "build", lambda self, registry: SpireNetAgent("SILENT")
    )
    service = TournamentService(
        PlatformProfile(root=tmp_path), tmp_path / "traces", HudHub()
    )
    request = TournamentRequest(
        seed="SAME",
        character="IRONCLAD",
        agents=[TournamentAgent(name="silent"), TournamentAgent(name="other")],
    )
    try:
        with pytest.raises(ValueError, match="角色不匹配"):
            service.create(request)
        assert not service.directory.exists()
    finally:
        service.shutdown()
