import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from sl2_arena.rpc.config import PROJECT_ROOT, PlatformProfile
from sl2_arena.server.app import create_app
from sl2_arena.server.events import HudHub
from sl2_arena.server.manager import ArenaService
from sl2_arena.tournament import TournamentAgent, TournamentRequest, TournamentService
from sl2_arena.tournament.ranking import recompute_standings, verify_standings
from sl2_arena.tournament.seed_pools import SeedPoolStore


def fixture(tmp_path):
    trace_dir = tmp_path / "traces"
    arena = ArenaService(
        profile=PlatformProfile(root=PROJECT_ROOT),
        trace_dir=trace_dir,
        native_desktop=True,
    )
    return arena, trace_dir


def test_seed_pool_and_preset_crud(tmp_path):
    arena, trace_dir = fixture(tmp_path)
    with TestClient(create_app(arena)) as client:
        assert client.get("/api/seeds/FLOWTEST/summary").json() == {
            "seed": "FLOWTEST",
            "historical_results": 0,
        }
        pools = client.get("/api/seed-pools").json()
        assert {pool["id"] for pool in pools} >= {"classic_benchmark_5", "sprint_3"}
        assert (
            len(
                next(pool for pool in pools if pool["id"] == "classic_benchmark_5")[
                    "seeds"
                ]
            )
            == 5
        )
        created = client.post(
            "/api/seed-pools", json={"name": "我的种子", "seeds": ["ALPHA", "BETA"]}
        )
        assert created.status_code == 201
        pool_id = created.json()["id"]
        assert (
            client.put(
                f"/api/seed-pools/{pool_id}", json={"name": "改名", "seeds": ["GAMMA"]}
            ).status_code
            == 200
        )
        assert client.delete(f"/api/seed-pools/{pool_id}").status_code == 204
        assert client.delete("/api/seed-pools/classic_benchmark_5").status_code == 403
        config = {
            "format": "multi_seed",
            "seed_pool_id": "sprint_3",
            "agents": [{"name": "A"}, {"name": "B"}],
        }
        preset = client.post(
            "/api/tournament-presets", json={"name": "短赛", "config": config}
        )
        assert preset.status_code == 201
        assert preset.json()["config"]["seeds"] == ["FLOWTEST", "SPRINT", "EMBER"]
        assert (
            client.get("/api/tournament-presets").json()[0]["id"] == preset.json()["id"]
        )
        assert (
            client.delete("/api/tournament-presets/" + preset.json()["id"]).status_code
            == 204
        )
    saved_pools = json.loads((trace_dir / "seed_pools.json").read_text())
    assert set(saved_pools) == {"classic_benchmark_5", "sprint_3"}
    assert saved_pools["classic_benchmark_5"]["read_only"] is True
    assert json.loads((trace_dir / "tournament_presets.json").read_text()) == {}


def test_custom_points_recompute_and_matrix_validation(tmp_path):
    store = SeedPoolStore(tmp_path)
    request = TournamentRequest(
        format="custom",
        seeds=["A", "B"],
        ascensions=[0, 5],
        characters=["IRONCLAD", "SILENT"],
        scoring_rule={
            "type": "points_weighted",
            "win_points": 7,
            "boss_points": 3,
            "floor_points": 2,
        },
        agents=[TournamentAgent(name="A"), TournamentAgent(name="B")],
    )
    assert len(request.validate_matrix(store)) == 2
    rows = []
    for entrant_id, name, floors in (
        ("000", "A", [4, 5, 6, 7, 8, 9, 10, 11]),
        ("001", "B", [5, 6, 7, 8, 9, 10, 11, 12]),
    ):
        for index, floor in enumerate(floors):
            rows.append(
                {
                    "entrant_id": entrant_id,
                    "participant_id": f"{entrant_id}-{index}",
                    "name": name,
                    "status": "completed",
                    "floor": floor,
                    "bosses": 1,
                    "hp": 50,
                    "elapsed_ms": 1000,
                    "ascension": [0, 5][index // 4],
                    "terminal": {
                        "outcome": "victory" if floor == 12 else "defeat",
                        "totalFloor": floor,
                        "bossesDefeated": 1,
                        "hpBeforeKill": 50,
                    },
                }
            )
    report = {
        "schema_version": 1,
        "ranking_rule_version": "sl2-tournament-v2",
        "format": "custom",
        "per_run_timeout_sec": 20,
        "scoring_rule": request.scoring_rule.model_dump(),
        "entrants": [
            {"entrant_id": "000", "name": "A"},
            {"entrant_id": "001", "name": "B"},
        ],
        "participants": rows,
        "matches": rows,
    }
    standings = recompute_standings(report)
    report["standings"] = standings
    assert standings[0]["name"] == "B"
    assert verify_standings(report)
    report["matches"][0]["floor"] = 1000
    assert not verify_standings(report)


def test_real_headless_multi_seed_concurrent_tournament(tmp_path):
    arena, trace_dir = fixture(tmp_path)
    request = TournamentRequest(
        format="multi_seed",
        seeds=["FLOWTEST", "ANCHOR"],
        max_decisions=2,
        concurrency=2,
        per_run_timeout_sec=90,
        agents=[
            TournamentAgent(
                name="DeepSeek",
                type="algorithm",
                algorithm_id="ironclad_a0_deepseek_flash",
            ),
            TournamentAgent(
                name="第二席",
                type="algorithm",
                algorithm_id="ironclad_a0_deepseek_flash",
            ),
        ],
    )
    created = arena.tournaments.create(request)
    tid = created["tournament_id"]
    try:
        assert created["total_matches"] == 4
        deadline = time.monotonic() + 180
        while True:
            current = arena.tournaments.get(tid)
            if current["status"] not in {"queued", "running", "cancelling"}:
                break
            assert time.monotonic() < deadline, current
            time.sleep(0.1)
        report = json.loads(Path(current["report_path"]).read_text())
        assert report["status"] in {"completed", "completed_with_errors"}
        assert len(report["matches"]) == 4
        assert {match["seed"] for match in report["matches"]} == {"FLOWTEST", "ANCHOR"}
        assert {match["status"] for match in report["matches"]} == {"stopped"}
        assert report["completed_matches"] == report["total_matches"] == 4
        assert verify_standings(report)
        assert recompute_standings(report) == report["standings"]
        assert all(
            Path(match["timeline_path"]).is_file() for match in report["matches"]
        )
        assert all(Path(match["trace_path"]).is_file() for match in report["matches"])
        restored = TournamentService(
            arena.profile, trace_dir, HudHub(), seed_pools=arena.seed_pools
        )
        recovered = restored.get(tid)
        assert recovered["status"] == current["status"]
        assert len(recovered["matches"]) == 4
        restored.shutdown()
    finally:
        arena.tournaments.shutdown()


def test_ascension_ladder_ranks_highest_cleared_level():
    report = {
        "schema_version": 1,
        "ranking_rule_version": "sl2-tournament-v2",
        "format": "ascension_ladder",
        "per_run_timeout_sec": 60,
        "scoring_rule": {"type": "standard_climb"},
        "entrants": [
            {"entrant_id": "000", "name": "广泛胜场"},
            {"entrant_id": "001", "name": "高阶突破"},
        ],
        "matches": [
            {
                "entrant_id": "000",
                "status": "completed",
                "ascension": 0,
                "floor": 20,
                "bosses": 2,
                "hp": 10,
                "elapsed_ms": 1000,
                "terminal": {"outcome": "victory"},
            },
            {
                "entrant_id": "000",
                "status": "completed",
                "ascension": 5,
                "floor": 18,
                "bosses": 2,
                "hp": 8,
                "elapsed_ms": 1000,
                "terminal": {"outcome": "victory"},
            },
            {
                "entrant_id": "001",
                "status": "completed",
                "ascension": 10,
                "floor": 8,
                "bosses": 1,
                "hp": 1,
                "elapsed_ms": 1000,
                "terminal": {"outcome": "victory"},
            },
        ],
    }
    assert recompute_standings(report)[0]["name"] == "高阶突破"
