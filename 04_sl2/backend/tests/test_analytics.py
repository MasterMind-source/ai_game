import csv
import json
import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from sl2_arena.analytics import export_analytics, summarize
from sl2_arena.rpc.config import PROJECT_ROOT, PlatformProfile
from sl2_arena.results import result_qualification
from sl2_arena.server.app import create_app
from sl2_arena.server.manager import ArenaService
from sl2_arena.server.writer_lock import data_directory_writer
from sl2_arena.trace import TraceRecorder


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _hold_writer_lock(directory, entered, release):
    with data_directory_writer(directory):
        entered.set()
        release.wait(5)


def fixture(tmp_path):
    trace = tmp_path / "traces"
    single = {
        "run_id": "same-run",
        "status": "completed",
        "seed": "FLOWTEST",
        "character": "IRONCLAD",
        "ascension": 2,
        "algorithm_id": "heuristic",
        "floor": 40,
        "bosses": 2,
        "terminal": {"outcome": "victory", "totalFloor": 40},
        "trace_path": "/tmp/run.trace",
        "allow_human_takeover": False,
    }
    write(
        trace / "history.json",
        {
            "same-run": single,
            "single-loss": {
                **single,
                "run_id": "single-loss",
                "seed": "ANCHOR",
                "status": "stopped",
                "floor": 19,
                "bosses": 1,
                "terminal": {"outcome": "defeat", "totalFloor": 19},
                "takeover_used": True,
            },
        },
    )
    report = {
        "tournament_id": "cup",
        "matches": [
            {
                **single,
                "run_id": "same-run",
                "status": "completed",
                "floor": 42,
                "terminal": {"outcome": "victory", "totalFloor": 42},
                "elapsed_ms": 1200,
                "avg_decision_ms": 20,
                "decisions": 60,
            },
            {
                **single,
                "run_id": "tournament-loss",
                "seed": "FLOWTEST",
                "algorithm_id": "heuristic",
                "status": "stopped",
                "floor": 12,
                "bosses": 0,
                "terminal": {"outcome": "defeat", "totalFloor": 12},
                "trace_path": "",
            },
        ],
    }
    write(trace / "tournaments" / "cup" / "tournament_report.json", report)
    return trace


def test_aggregation_filters_deduplication_and_highlights(tmp_path):
    trace = fixture(tmp_path)
    summary = summarize(trace)
    assert summary["overview"]["total_runs"] == 2
    assert summary["overview"]["wins"] == 1
    assert summary["overview"]["max_floor"] == 42
    assert summary["algorithm_ladder"][0]["runs"] == 2
    assert summary["algorithm_ladder"][0]["avg_decision_ms"] == 20
    assert summary["seed_difficulty"][0]["seed"] == "FLOWTEST"
    assert summary["seed_difficulty"][0]["floor_spread"] == 30
    assert {row["tag"] for row in summary["highlights"]} >= {
        "victory",
        "near_miss",
        "max_seed_spread",
        "boss_slayer",
    }
    assert summarize(trace, character="SILENT")["overview"]["total_runs"] == 0
    assert summarize(trace, ascension=4)["overview"]["total_runs"] == 0
    pools = [{"id": "flow", "seeds": ["FLOWTEST"]}]
    assert (
        summarize(trace, seed_pool_id="flow", seed_pools=pools)["overview"][
            "total_runs"
        ]
        == 2
    )
    assert summarize(trace, source="single")["overview"]["total_runs"] == 0
    assert summarize(trace, source="tournament")["overview"]["total_runs"] == 2
    assert summarize(trace, exclude_non_strict=True)["overview"]["total_runs"] == 2


def test_algorithm_ladder_separates_implementation_and_parameters(tmp_path):
    trace = tmp_path / "traces"
    rows = []
    for run_id, fingerprint, params in (
        ("one", "sha-a", {"depth": 1}),
        ("two", "sha-b", {"depth": 1}),
        ("three", "sha-a", {"depth": 2}),
    ):
        path = trace / f"{run_id}.jsonl"
        with TraceRecorder(run_id, trace) as recorder:
            recorder.write(
                "trace_header",
                schema_version=1,
                run_id=run_id,
                effective_config={},
                platform="linux",
                template_hashes={},
                mod_version="0.4",
                fast_mode=True,
            )
        rows.append(
            {
                "run_id": run_id,
                "status": "completed",
                "seed": run_id,
                "character": "IRONCLAD",
                "ascension": 0,
                "algorithm_id": "same",
                "algorithm_name": "历史名称",
                "algorithm_version": "v1",
                "implementation_sha256": fingerprint,
                "algorithm_params": params,
                "floor": 2,
                "terminal": {"outcome": "defeat", "totalFloor": 2},
                "trace_path": str(path),
            }
        )
    write(trace / "history.json", {row["run_id"]: row for row in rows})
    ladder = summarize(trace)["algorithm_ladder"]
    assert len(ladder) == 3
    assert {row["display_name"] for row in ladder} == {"历史名称"}
    assert {row["algorithm_fingerprint"] for row in ladder} == {"sha-a", "sha-b"}
    assert {row["effective_params"]["depth"] for row in ladder} == {1, 2}


def test_trace_file_removal_or_corruption_disables_replayability(tmp_path):
    trace = tmp_path / "run.jsonl"
    with TraceRecorder("run", tmp_path) as recorder:
        recorder.write(
            "trace_header",
            schema_version=1,
            run_id="run",
            effective_config={},
            platform="linux",
            template_hashes={},
            mod_version="0.4",
            fast_mode=True,
        )
        recorder.write(
            "terminal",
            outcome="victory",
            ascension=0,
            totalFloor=1,
            bossesDefeated=0,
            defeatedBossIds=[],
            hpBeforeKill=20,
            maxHp=20,
            gold=0,
            masterDeck=[],
            execution_status="completed",
        )
    row = {"status": "completed", "trace_path": str(trace)}
    assert result_qualification(row)["replayable"]
    trace.write_text('{"type":"wrong"}\n', encoding="utf-8")
    assert not result_qualification(row)["replayable"]
    trace.unlink()
    assert not result_qualification(row)["replayable"]


def test_data_directory_writer_lock_excludes_second_writer(tmp_path):
    context = multiprocessing.get_context("spawn")
    directory = tmp_path / "traces"
    entered, release = context.Event(), context.Event()
    process = context.Process(
        target=_hold_writer_lock, args=(directory, entered, release)
    )
    process.start()
    try:
        assert entered.wait(5)
        alternate = directory / "nested" / ".."
        with pytest.raises(RuntimeError, match="already in use"):
            with data_directory_writer(alternate):
                pytest.fail("Second writer acquired the lock")
        with data_directory_writer(tmp_path / "other"):
            pass
    finally:
        release.set()
        process.join(5)
    assert process.exitcode == 0
    with data_directory_writer(directory):
        pass


def test_json_csv_export_persist_and_rest_api(tmp_path):
    trace = fixture(tmp_path)
    summary = summarize(trace)
    content, metadata = export_analytics(trace, summary, "json", persist=True)
    saved = json.loads((tmp_path / metadata["path"]).read_text(encoding="utf-8"))
    assert saved == summary
    assert metadata["bytes"] == len(content)
    assert metadata["rows"] == sum(
        len(summary[key])
        for key in ("algorithm_ladder", "seed_difficulty", "highlights")
    )
    csv_content, csv_meta = export_analytics(trace, summary, "csv", persist=True)
    rows = list(csv.DictReader(csv_content.decode("utf-8-sig").splitlines()))
    assert len(rows) == csv_meta["rows"]
    assert rows[0]["section"] == "algorithm"
    assert (tmp_path / csv_meta["path"]).is_file()

    arena = ArenaService(
        profile=PlatformProfile(root=PROJECT_ROOT), trace_dir=trace, native_desktop=True
    )
    with TestClient(create_app(arena)) as client:
        assert (
            client.get("/api/analytics/summary").json()["overview"]["total_runs"] == 2
        )
        assert client.get("/api/analytics/summary?source=invalid").status_code == 422
        direct = client.get("/api/analytics/export?format=csv")
        assert direct.status_code == 200 and direct.text.startswith("\ufeffsection,")
        persisted = client.get("/api/analytics/export?format=json&persist=true").json()
        assert json.loads(persisted["content"])["overview"]["total_runs"] == 2
        assert Path(persisted["path"]).is_file()


def test_result_qualification_excludes_replays_and_operational_losses(tmp_path):
    trace = fixture(tmp_path)
    path = trace / "history.json"
    history = json.loads(path.read_text())
    base = history["same-run"]
    replay_trace = trace / "allowed.jsonl"
    with TraceRecorder("allowed", trace) as recorder:
        recorder.write(
            "trace_header",
            schema_version=1,
            run_id="allowed",
            effective_config={},
            platform="linux",
            template_hashes={},
            mod_version="0.4",
            fast_mode=True,
        )
        recorder.write(
            "terminal",
            outcome="victory",
            ascension=2,
            totalFloor=40,
            bossesDefeated=2,
            defeatedBossIds=[],
            hpBeforeKill=60,
            maxHp=80,
            gold=0,
            masterDeck=[],
            execution_status="completed",
        )
    history.update(
        {
            "replay": {**base, "run_id": "replay", "mode": "replay"},
            "timeout": {**base, "run_id": "timeout", "status": "timeout", "floor": 100},
            "confirmed": {
                **base,
                "run_id": "confirmed",
                "terminal": {
                    "totalFloor": 70,
                    "outcome": "defeat",
                    "human_takeover_segments": [{"enter_epoch": 2}],
                },
            },
            "allowed": {
                **base,
                "run_id": "allowed",
                "trace_path": str(replay_trace),
                "allow_human_takeover": True,
            },
            "disabled": {
                **base,
                "run_id": "disabled",
                "replayable": False,
                "terminal": {**base["terminal"], "strict_replayable": False},
            },
        }
    )
    write(path, history)
    arena = ArenaService(trace_dir=trace, native_desktop=True)
    try:
        summary = summarize(trace)
        assert summary["overview"]["total_runs"] == 3
        assert summary["overview"]["operational_statuses"] == {"timeout": 1}
        assert summary["overview"]["non_strict_runs"] == 3
        assert summarize(trace, exclude_non_strict=True)["overview"]["total_runs"] == 3
        assert arena.get_run("allowed")["replayable"]
        assert arena.get_run("confirmed")["takeover_used"]
        assert not arena.get_run("confirmed")["replayable"]
        assert not arena.get_run("timeout")["replayable"]
        assert not arena.get_run("disabled")["replayable"]
        assert {row["run_id"] for row in summary["highlights"]}.isdisjoint(
            {"timeout", "replay"}
        )
    finally:
        arena.shutdown()


def test_analytics_typed_filters_and_exports_share_a_snapshot(tmp_path):
    trace = fixture(tmp_path)
    arena = ArenaService(trace_dir=trace, native_desktop=True)
    with TestClient(create_app(arena)) as client:
        for endpoint in ("summary", "export"):
            for query in (
                "ascension=-1",
                "ascension=11",
                "ascension=invalid",
                "seed_pool_id=missing",
            ):
                assert (
                    client.get(f"/api/analytics/{endpoint}?{query}").status_code == 422
                )
        for body in (
            {"ascension": "invalid"},
            {"seed_pool_id": "missing"},
            {"ascension": 11},
        ):
            assert client.post("/api/analytics/export", json=body).status_code == 422

        summary = client.get("/api/analytics/summary").json()
        snapshot = summary["snapshot_id"]
        write(trace / "history.json", {})

        def export(format):
            response = client.get(
                "/api/analytics/export",
                params={"format": format, "persist": True, "snapshot_id": snapshot},
            )
            assert response.status_code == 200
            return response.json()

        with ThreadPoolExecutor(max_workers=8) as pool:
            exports = list(pool.map(export, ["json", "csv"] * 6))
        assert len({result["path"] for result in exports}) == len(exports)
        assert all(Path(result["path"]).exists() for result in exports)
        for result in exports[::2]:
            assert json.loads(result["content"]) == summary
        assert exports[1]["content"] == exports[-1]["content"]
        assert exports[1]["rows"] == exports[0]["rows"]
        assert (
            client.get(
                f"/api/analytics/export?snapshot_id={snapshot}&ascension=1"
            ).status_code
            == 409
        )
        outcome = client.get("/api/analytics/summary?source=tournament").json()
        assert outcome["algorithm_ladder"][0]["avg_elapsed_ms"] == 1200
        assert outcome["algorithm_ladder"][0]["avg_decision_ms"] == 20

    lobby = PROJECT_ROOT / "ninefold/src/mods/ninefold.sim/arena_lobby.gd"
    assert 'return "-" if value == null' in lobby.read_text(encoding="utf-8")


def test_leaderboard_filters_and_includes_in_progress_series(tmp_path):
    trace = tmp_path / "traces"

    def match(run_id, algorithm, floor, outcome, character="IRONCLAD"):
        return {
            "run_id": run_id,
            "algorithm_id": algorithm,
            "character": character,
            "ascension": 10,
            "status": "completed",
            "floor": floor,
            "bosses": 2,
            "terminal": {"outcome": outcome},
        }

    bot = match("bot", "ironclad_a0_gpt62sol", 8, "defeat")
    spire = match("spire", "spirenet_ironclad", 48, "defeat")
    winner = match("winner", "ironclad_a0_gpt62sol", 40, "victory")
    other = match("other", "spirenet_silent", 28, "defeat", "SILENT")
    write(trace / "history.json", {"bot": bot, "spire": spire})
    write(
        trace / "tournaments" / "history.json",
        {"batch": {"status": "running", "participants": [winner, other, spire]}},
    )
    with TestClient(create_app(ArenaService(trace_dir=trace))) as client:
        url = "/api/analytics/leaderboard"
        response = client.get(url, params={"sort": "avg_floor", "ascension": 10})
        assert response.status_code == 200
        board = response.json()
        assert (board["runs"], board["wins"]) == (4, 1)
        assert [row["category"] for row in board["entries"]] == [
            "spirenet",
            "spirenet",
            "llm_bot",
        ]
        assert [row["rank"] for row in board["entries"]] == [1, 2, 3]
        entries = client.get(
            url,
            params={
                "category": "llm_bot",
                "model_family": "OpenAI",
                "source": "tournament",
                "character": "IRONCLAD",
            },
        ).json()["entries"]
        (row,) = entries
        assert (row["wins"], row["losses"], row["win_rate"], row["characters"]) == (
            1,
            0,
            1.0,
            ["IRONCLAD"],
        )
        assert client.get(url, params={"sort": "unknown"}).status_code == 422
