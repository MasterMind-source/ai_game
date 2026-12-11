#!/usr/bin/env python3
"""Manifest-first 7-module multi-format Xiangqi AI tournament engine.

Aligned with docs/MULTI_FORMAT_TOURNAMENT_SPEC.md and 02_majiang's
multi-format tournament architecture.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import itertools
import json
import math
import os
import platform
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.insert(0, str(ROOT / "scripts"))

from xiangqi_eval import (  # noqa: E402
    STRATEGIES,
    controller,
    observation,
    resolve_model,
    summarize,
)

from xiangqi.analytics.replay import ReplayRecorder  # noqa: E402
from xiangqi.core.board import StandardBoard  # noqa: E402
from xiangqi.core.constants import BLACK, RED, move_to_ucci  # noqa: E402
from xiangqi.core.pace import PaceController  # noqa: E402
from xiangqi.engine.game_engine import GameEngine  # noqa: E402
from xiangqi.rules.assembler import RuleAssembler  # noqa: E402

OVERSEAS_MODELS = [
    "gemini_4_neon",
    "gemini_4_hydrogen",
    "gpt_6_2_astra",
    "gpt_6_2_sol",
    "gpt_6_1_terra",
    "claude_opus_5_5",
    "claude_fable_5_2",
    "claude_sonnet_5_5",
]
DOMESTIC_MODELS = [
    "glm_5_3",
    "ds_flash",
    "ds_v4_pro",
    "doubao_seed_2_1_turbo",
    "doubao_seed_2_1_pro",
    "qwen_3_8_max",
    "minimax_m3",
]
ALL_MODELS = OVERSEAS_MODELS + DOMESTIC_MODELS
BASELINES = ["baseline_ab_d3", "baseline_greedy"]

SEED_SEGMENTS = {
    "M1": (100000, 199999),
    "M2": (200000, 299999),
    "M3": (300000, 399999),
    "M4": (400000, 499999),
    "M5": (500000, 599999),
    "M6": (600000, 699999),
    "M7": (700000, 799999),
}

PRESETS: dict[str, dict[str, Any]] = {
    "smoke": {
        "roster_limit": 4,
        "m1_openings": 1,
        "m1_tactics": 6,
        "m2_openings": 1,
        "m2_finals_openings": 1,
        "m2_finals_budget_ms": 80,
        "m3_rounds": 2,
        "m3_openings": 1,
        "m4_openings": 1,
        "m5_openings": 1,
        "m6_boss_openings": 1,
        "m6_mirror_games": 1,
        "m7_budgets": [50, 100],
        "m7_time_openings": 1,
        "m7_handicap_games": 1,
        "budget_ms": 50,
        "max_plies": 80,
        "highlights_top_k": 4,
    },
    "light": {
        "roster_limit": 15,
        "m1_openings": 2,
        "m1_tactics": 30,
        "m2_openings": 2,
        "m2_finals_openings": 4,
        "m2_finals_budget_ms": 150,
        "m3_rounds": 4,
        "m3_openings": 1,
        "m4_openings": 2,
        "m5_openings": 2,
        "m6_boss_openings": 2,
        "m6_mirror_games": 4,
        "m7_budgets": [50, 150, 400],
        "m7_time_openings": 1,
        "m7_handicap_games": 2,
        "budget_ms": 100,
        "max_plies": 140,
        "highlights_top_k": 10,
    },
    "standard": {
        "roster_limit": 15,
        "m1_openings": 6,
        "m1_tactics": 30,
        "m2_openings": 8,
        "m2_finals_openings": 10,
        "m2_finals_budget_ms": 200,
        "m3_rounds": 6,
        "m3_openings": 2,
        "m4_openings": 4,
        "m5_openings": 4,
        "m6_boss_openings": 4,
        "m6_mirror_games": 10,
        "m7_budgets": [50, 150, 400],
        "m7_time_openings": 3,
        "m7_handicap_games": 4,
        "budget_ms": 100,
        "max_plies": 160,
        "highlights_top_k": 10,
    },
}


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_openings_v2() -> list[dict[str, Any]]:
    path = ROOT / "configs/openings/openings_balanced_v2.json"
    if not path.exists():
        path = ROOT / "configs/openings/openings_balanced_v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def load_tactics_v2() -> list[dict[str, Any]]:
    path = ROOT / "configs/openings/tactics_endgame_v2.json"
    if not path.exists():
        path = ROOT / "configs/openings/tactics_endgame_v1.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _play_single_game_sync(task: dict[str, Any]) -> dict[str, Any]:
    """Worker entrypoint: play one sandboxed Xiangqi game and return full telemetry."""
    return asyncio.run(_play_single_game_async(task))


async def _play_single_game_async(task: dict[str, Any]) -> dict[str, Any]:
    red_name = task["red"]
    black_name = task["black"]
    fen = task["fen"]
    seed = int(task["seed"])
    budget_ms = int(task["budget_ms"])
    max_plies = int(task["max_plies"])
    rule_id = task.get("rule_id", "standard_xiangqi")
    rule_overrides = task.get("rule_overrides") or {}
    game_id = task["game_id"]

    red_spec = resolve_model(red_name)
    black_spec = resolve_model(black_name)
    red_ctrl = controller(red_spec, RED, budget_ms, seed)
    black_ctrl = controller(black_spec, BLACK, budget_ms, seed + 1)

    events: list[tuple[str, dict[str, Any]]] = []
    checks_red = 0
    checks_black = 0
    captures_red = 0
    captures_black = 0
    moves_ucci: list[str] = []

    async def sink(event_type: str, _seq: int, payload: dict[str, Any]) -> None:
        nonlocal checks_red, checks_black, captures_red, captures_black
        events.append((event_type, payload))
        if event_type == "move_applied":
            rec = payload.get("move_record") or {}
            side = rec.get("side")
            if rec.get("in_check"):
                if side == "RED":
                    checks_red += 1
                else:
                    checks_black += 1
            if rec.get("captured"):
                if side == "RED":
                    captures_red += 1
                else:
                    captures_black += 1
            if rec.get("ucci"):
                moves_ucci.append(str(rec["ucci"]))

    try:
        rules = RuleAssembler().validate_and_assemble(
            rule_id,
            overrides={
                "move_time_budget_ms": budget_ms,
                "hard_timeout_ms": max(500, budget_ms * 3),
                "max_plies": max_plies,
                **rule_overrides,
            },
            initial_fen_override=fen,
        )
        engine = GameEngine(
            session_id=game_id,
            mode="arena",
            rule_set=rules,
            red_controller=red_ctrl,
            black_controller=black_ctrl,
            pace=PaceController(mode="fast", delay_ms=0),
            seed=seed,
            record_replay=False,
            on_event=sink,
        )
        settlement = await engine.run()
        red_sum = summarize(red_ctrl.stats)
        black_sum = summarize(black_ctrl.stats)
        plies = int(settlement.get("total_plies", len(moves_ucci)))
        winner = settlement.get("winner")
        reason = str(settlement.get("reason_code", ""))
        # Dramatic tension score for highlight mining
        tension = 0.0
        if winner in ("RED", "BLACK"):
            tension += 30.0
        if "checkmate" in reason or "stalemate" in reason:
            tension += 25.0
        tension += min(30.0, (checks_red + checks_black) * 2.5)
        tension += min(20.0, (captures_red + captures_black) * 1.2)
        if 20 <= plies <= 75 and winner in ("RED", "BLACK"):
            tension += 15.0  # crisp tactical win
        elif plies > 80 and winner in ("RED", "BLACK"):
            tension += 10.0  # epic endgame grind

        return {
            "game_id": game_id,
            "module": task.get("module", ""),
            "group": task.get("group", ""),
            "opening_id": task.get("opening_id", ""),
            "initial_fen": fen,
            "seed": seed,
            "budget_ms": budget_ms,
            "max_plies": max_plies,
            "rule_id": rule_id,
            "red": red_name,
            "black": black_name,
            "winner": winner,
            "reason_code": reason,
            "total_plies": plies,
            "checks_red": checks_red,
            "checks_black": checks_black,
            "captures_red": captures_red,
            "captures_black": captures_black,
            "tension_score": round(tension, 2),
            "red_stats": red_sum,
            "black_stats": black_sum,
            "moves_ucci": moves_ucci,
            "record_replay": bool(task.get("record_replay", False)),
            "events": events if task.get("record_replay", False) else [],
        }
    finally:
        red_ctrl.close()
        black_ctrl.close()


def _run_tactic_for_model_sync(args: tuple[str, list[dict[str, Any]], int]) -> dict[str, Any]:
    return asyncio.run(_run_tactic_for_model_async(*args))


async def _run_tactic_for_model_async(
    name: str, cases: list[dict[str, Any]], budget_ms: int
) -> dict[str, Any]:
    spec = resolve_model(name)
    rows = []
    for case in cases:
        board = StandardBoard.from_fen(case["fen"])
        obs = observation(board, game_id=case["id"], budget_ms=budget_ms)
        ctrl = controller(spec, board.side_to_move, budget_ms, 42)
        try:
            ctrl.reset_game(case["id"], 42)
            res = await ctrl.decide(obs)
            ucci = move_to_ucci(res.move)
            ok = not (res.used_fallback or res.timed_out_hard)
            winning_set = set(case.get("all_winning_first_moves") or case.get("solution_ucci") or [])
            matched = ok and (ucci in winning_set)
            board.make_move(res.move)
            immediate_mate = ok and (len(board.generate_legal_moves()) == 0)
            rows.append({
                "id": case["id"],
                "name": case["name"],
                "mate_in": case.get("mate_in", 1),
                "move": ucci,
                "matched": matched,
                "immediate_mate": immediate_mate,
                "elapsed_ms": round(res.elapsed_ms, 3),
                "ok": ok,
            })
        finally:
            ctrl.close()
    total = len(rows)
    matched_cnt = sum(r["matched"] for r in rows)
    m1_rows = [r for r in rows if r["mate_in"] == 1]
    m2_rows = [r for r in rows if r["mate_in"] == 2]
    return {
        "model": name,
        "total": total,
        "matched": matched_cnt,
        "accuracy": round(matched_cnt / max(1, total), 4),
        "mate1_matched": sum(r["matched"] for r in m1_rows),
        "mate1_total": len(m1_rows),
        "mate2_matched": sum(r["matched"] for r in m2_rows),
        "mate2_total": len(m2_rows),
        "avg_ms": round(sum(r["elapsed_ms"] for r in rows) / max(1, total), 3),
        "cases": rows,
    }


def execute_game_batch(tasks: list[dict[str, Any]], workers: int) -> list[dict[str, Any]]:
    if not tasks:
        return []
    if workers <= 1 or len(tasks) == 1:
        return [_play_single_game_sync(t) for t in tasks]
    results: dict[str, dict[str, Any]] = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_play_single_game_sync, t): t["game_id"] for t in tasks}
        for fut in as_completed(futs):
            res = fut.result()
            results[res["game_id"]] = res
    return [results[t["game_id"]] for t in tasks]


def compute_elo_and_ci(
    players: list[str], games: list[dict[str, Any]], *, n_boot: int = 400, seed: int = 2026
) -> dict[str, dict[str, float]]:
    """Iterative Bradley-Terry / Elo rating + Bootstrap 95% CI."""
    def fit_elo(sample: list[dict[str, Any]]) -> dict[str, float]:
        ratings = {p: 1500.0 for p in players}
        if not sample:
            return ratings
        # Iterative logistic MLE (25 passes)
        for _ in range(25):
            scores = {p: 0.0 for p in players}
            expected = {p: 0.0 for p in players}
            counts = {p: 0 for p in players}
            for g in sample:
                r, b = g["red"], g["black"]
                if r not in ratings or b not in ratings:
                    continue
                er = 1.0 / (1.0 + 10.0 ** ((ratings[b] - ratings[r]) / 400.0))
                w = g["winner"]
                sr = 1.0 if w == "RED" else (0.0 if w == "BLACK" else 0.5)
                scores[r] += sr
                scores[b] += 1.0 - sr
                expected[r] += er
                expected[b] += 1.0 - er
                counts[r] += 1
                counts[b] += 1
            for p in players:
                if counts[p] > 0:
                    ratings[p] += (32.0 / math.sqrt(max(1.0, counts[p] / 8.0))) * (scores[p] - expected[p])
            mean_r = sum(ratings.values()) / max(1, len(ratings))
            for p in players:
                ratings[p] = ratings[p] - mean_r + 1500.0
        return ratings

    point = fit_elo(games)
    rng = random.Random(seed)
    boot_samples: dict[str, list[float]] = {p: [] for p in players}
    n = len(games)
    if n > 0 and n_boot > 0:
        for _ in range(n_boot):
            resample = [games[rng.randrange(n)] for _ in range(n)]
            r_map = fit_elo(resample)
            for p in players:
                boot_samples[p].append(r_map[p])
    out: dict[str, dict[str, float]] = {}
    for p in players:
        vals = sorted(boot_samples[p])
        if vals:
            lo = vals[max(0, int(0.025 * len(vals)))]
            hi = vals[min(len(vals) - 1, int(0.975 * len(vals)))]
            ci95 = round((hi - lo) / 2.0, 1)
        else:
            lo = hi = point[p]
            ci95 = 0.0
        out[p] = {
            "elo": round(point[p], 1),
            "ci95_low": round(lo, 1),
            "ci95_high": round(hi, 1),
            "ci95_half": ci95,
        }
    return out


def aggregate_standings(
    players: list[str],
    games: list[dict[str, Any]],
    tactics_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, dict[str, int]]]]:
    stats: dict[str, dict[str, Any]] = {
        p: {
            "games": 0, "wins": 0, "draws": 0, "losses": 0,
            "red_games": 0, "red_wins": 0, "red_draws": 0,
            "black_games": 0, "black_wins": 0, "black_draws": 0,
            "total_plies": 0, "win_plies": 0,
            "checks": 0, "captures": 0,
            "errors": 0, "hard_timeouts": 0, "fallbacks": 0,
            "avg_ms_sum": 0.0, "p99_ms_max": 0.0, "moves": 0,
        }
        for p in players
    }
    h2h: dict[str, dict[str, dict[str, int]]] = {
        a: {b: {"wins": 0, "draws": 0, "losses": 0} for b in players if b != a}
        for a in players
    }
    for g in games:
        r, b, w = g["red"], g["black"], g["winner"]
        if r not in stats or b not in stats:
            continue
        plies = int(g.get("total_plies", 0))
        stats[r]["games"] += 1
        stats[b]["games"] += 1
        stats[r]["red_games"] += 1
        stats[b]["black_games"] += 1
        stats[r]["total_plies"] += plies
        stats[b]["total_plies"] += plies
        stats[r]["checks"] += int(g.get("checks_red", 0))
        stats[b]["checks"] += int(g.get("checks_black", 0))
        stats[r]["captures"] += int(g.get("captures_red", 0))
        stats[b]["captures"] += int(g.get("captures_black", 0))

        for side_name, key in ((r, "red_stats"), (b, "black_stats")):
            st = g.get(key) or {}
            mv = int(st.get("moves", 0))
            stats[side_name]["moves"] += mv
            stats[side_name]["avg_ms_sum"] += float(st.get("avg_ms", 0.0)) * mv
            stats[side_name]["p99_ms_max"] = max(stats[side_name]["p99_ms_max"], float(st.get("p99_ms", 0.0)))
            stats[side_name]["errors"] += int(st.get("errors", 0))
            stats[side_name]["hard_timeouts"] += int(st.get("hard_timeouts", 0))
            stats[side_name]["fallbacks"] += int(st.get("used_fallback", 0))

        if w == "RED":
            stats[r]["wins"] += 1
            stats[r]["red_wins"] += 1
            stats[r]["win_plies"] += plies
            stats[b]["losses"] += 1
            if b in h2h[r]:
                h2h[r][b]["wins"] += 1
                h2h[b][r]["losses"] += 1
        elif w == "BLACK":
            stats[b]["wins"] += 1
            stats[b]["black_wins"] += 1
            stats[b]["win_plies"] += plies
            stats[r]["losses"] += 1
            if b in h2h[r]:
                h2h[r][b]["losses"] += 1
                h2h[b][r]["wins"] += 1
        else:
            stats[r]["draws"] += 1
            stats[b]["draws"] += 1
            stats[r]["red_draws"] += 1
            stats[b]["black_draws"] += 1
            if b in h2h[r]:
                h2h[r][b]["draws"] += 1
                h2h[b][r]["draws"] += 1

    elos = compute_elo_and_ci(players, games)
    board = []
    for p in players:
        s = stats[p]
        gm = max(1, s["games"])
        score_rate = (s["wins"] + 0.5 * s["draws"]) / gm
        win_rate = s["wins"] / gm
        red_sr = (s["red_wins"] + 0.5 * s["red_draws"]) / max(1, s["red_games"])
        black_sr = (s["black_wins"] + 0.5 * s["black_draws"]) / max(1, s["black_games"])
        avg_ms = s["avg_ms_sum"] / max(1, s["moves"])
        tac_acc = (tactics_map or {}).get(p, {}).get("accuracy", 0.0)
        board.append({
            "strategy_id": p,
            "display_name": p,
            "faction": "overseas" if p in OVERSEAS_MODELS else ("domestic" if p in DOMESTIC_MODELS else "baseline"),
            "elo": round(elos[p]["elo"]),
            "elo_exact": elos[p]["elo"],
            "ci95_low": elos[p]["ci95_low"],
            "ci95_high": elos[p]["ci95_high"],
            "ci95_half": elos[p]["ci95_half"],
            "games": s["games"],
            "wins": s["wins"],
            "draws": s["draws"],
            "losses": s["losses"],
            "win_rate": round(win_rate, 4),
            "score_rate": round(score_rate, 4),
            "red_score_rate": round(red_sr, 4),
            "black_score_rate": round(black_sr, 4),
            "draw_rate": round(s["draws"] / gm, 4),
            "avg_plies": round(s["total_plies"] / gm, 1),
            "avg_win_plies": round(s["win_plies"] / max(1, s["wins"]), 1) if s["wins"] else 0.0,
            "checks_per_game": round(s["checks"] / gm, 2),
            "captures_per_game": round(s["captures"] / gm, 2),
            "tactics_accuracy": round(tac_acc, 4),
            "avg_ms": round(avg_ms, 3),
            "p99_ms": round(s["p99_ms_max"], 3),
            "errors": s["errors"],
            "hard_timeouts": s["hard_timeouts"],
            "fallbacks": s["fallbacks"],
        })
    board.sort(key=lambda x: (-x["score_rate"], -x["elo_exact"], -x["wins"], x["strategy_id"]))
    for rank, row in enumerate(board, start=1):
        row["rank"] = rank
    return board, h2h


def export_top_highlights(games: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
    """Export Top-K high-tension games as standard JSONL replays for UI & video recording."""
    candidates = [g for g in games if g.get("events")]
    candidates.sort(key=lambda g: (-g.get("tension_score", 0.0), g.get("total_plies", 999)))
    selected = candidates[:top_k]
    hl_dir = ROOT / "data/replays/arena_finals_highlights"
    hl_dir.mkdir(parents=True, exist_ok=True)
    main_replays_dir = ROOT / "data/replays"
    main_replays_dir.mkdir(parents=True, exist_ok=True)

    index_rows: list[dict[str, Any]] = []
    for idx, g in enumerate(selected, start=1):
        rid = f"hl_{idx:02d}_{g['red']}_vs_{g['black']}_{g['opening_id']}"
        for target_dir in (hl_dir, main_replays_dir):
            rec = ReplayRecorder(
                replay_id=rid,
                replays_dir=target_dir,
                seed=g["seed"],
                rule_id=g.get("rule_id", "standard_xiangqi"),
                initial_fen=g["initial_fen"],
                red_meta={"name": g["red"], "strategy_id": g["red"], "type": "scripted_ai"},
                black_meta={"name": g["black"], "strategy_id": g["black"], "type": "scripted_ai"},
            )
            for seq, (etype, payload) in enumerate(g["events"], start=1):
                rec.record_event(seq, etype, payload)
        index_rows.append({
            "rank": idx,
            "replay_id": rid,
            "path": f"data/replays/arena_finals_highlights/{rid}.jsonl",
            "red": g["red"],
            "black": g["black"],
            "opening_id": g["opening_id"],
            "winner": g["winner"],
            "reason_code": g["reason_code"],
            "total_plies": g["total_plies"],
            "tension_score": g["tension_score"],
            "title": f"{g['red']} vs {g['black']} ({g['winner']} · {g['total_plies']}步)",
        })
    write_json_atomic(hl_dir / "index.json", {"updated_at": datetime.now(UTC).isoformat(), "highlights": index_rows})
    return index_rows


def strip_events(games: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in g.items() if k != "events"} for g in games]


def run_module_1(
    roster: list[str], openings: list[dict[str, Any]], tactics: list[dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "01_baseline_and_tactics"
    summary_path = mod_dir / "summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    tasks = []
    seed = SEED_SEGMENTS["M1"][0]
    for m in roster:
        for base in BASELINES:
            for op in openings[:cfg["m1_openings"]]:
                for r, b in ((m, base), (base, m)):
                    tasks.append({
                        "game_id": f"m1_{r}_vs_{b}_{op['id']}",
                        "module": "M1", "group": base, "opening_id": op["id"],
                        "fen": op["fen"], "seed": seed, "budget_ms": cfg["budget_ms"],
                        "max_plies": cfg["max_plies"], "red": r, "black": b,
                    })
                seed += 1
    games = execute_game_batch(tasks, workers)
    tac_cases = tactics[:cfg["m1_tactics"]]
    tac_results: dict[str, dict[str, Any]] = {}
    tac_targets = roster + ["baseline_ab_d3"]
    if workers <= 1:
        for name in tac_targets:
            tac_results[name] = _run_tactic_for_model_sync((name, tac_cases, cfg["budget_ms"]))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_run_tactic_for_model_sync, (name, tac_cases, cfg["budget_ms"])) for name in tac_targets]
            for fut in as_completed(futs):
                res = fut.result()
                tac_results[res["model"]] = res
    standings, _ = aggregate_standings(roster + BASELINES, games, tac_results)
    result = {
        "module": "M1_baseline_and_tactics",
        "games_count": len(games),
        "tactics_count": len(tac_cases),
        "standings": standings,
        "tactics": tac_results,
        "games": strip_events(games),
    }
    write_json_atomic(summary_path, result)
    return result


def run_module_2(
    roster: list[str], openings: list[dict[str, Any]], tactics_map: dict[str, dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "02_round_robin_and_finals"
    summary_path = mod_dir / "league_summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    # 2A: All-pairs paired-color round robin
    tasks = []
    seed = SEED_SEGMENTS["M2"][0]
    for a, b in itertools.combinations(roster, 2):
        for op in openings[:cfg["m2_openings"]]:
            for r, b_side in ((a, b), (b, a)):
                tasks.append({
                    "game_id": f"m2rr_{r}_vs_{b_side}_{op['id']}",
                    "module": "M2A", "group": "round_robin", "opening_id": op["id"],
                    "fen": op["fen"], "seed": seed, "budget_ms": cfg["budget_ms"],
                    "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                    "record_replay": cfg["m2_openings"] <= 2,
                })
            seed += 1
    rr_games = execute_game_batch(tasks, workers)
    standings, h2h = aggregate_standings(roster, rr_games, tactics_map)
    top4 = [row["strategy_id"] for row in standings[:4]]

    # 2B: Top-4 Grand Finals with higher time budget + full replay recording for highlights
    finals_tasks = []
    fseed = SEED_SEGMENTS["M2"][0] + 50000
    for a, b in itertools.combinations(top4, 2):
        for op in openings[:cfg["m2_finals_openings"]]:
            for r, b_side in ((a, b), (b, a)):
                finals_tasks.append({
                    "game_id": f"m2fn_{r}_vs_{b_side}_{op['id']}",
                    "module": "M2B", "group": "grand_finals", "opening_id": op["id"],
                    "fen": op["fen"], "seed": fseed, "budget_ms": cfg["m2_finals_budget_ms"],
                    "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                    "record_replay": True,
                })
            fseed += 1
    finals_games = execute_game_batch(finals_tasks, workers)
    finals_standings, finals_h2h = aggregate_standings(top4, finals_games, tactics_map)
    highlights = export_top_highlights(finals_games + rr_games, cfg["highlights_top_k"])

    result = {
        "module": "M2_round_robin_and_finals",
        "league_games_count": len(rr_games),
        "finals_games_count": len(finals_games),
        "standings": standings,
        "h2h_matrix": h2h,
        "top4": top4,
        "finals_standings": finals_standings,
        "finals_h2h": finals_h2h,
        "highlights": highlights,
        "games": strip_events(rr_games),
        "finals_games": strip_events(finals_games),
    }
    write_json_atomic(summary_path, result)
    return result


def run_module_3(
    ranked_roster: list[str], openings: list[dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "03_tier_ladder"
    summary_path = mod_dir / "ladder_summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    pool = list(ranked_roster)
    if len(pool) < 16 and "baseline_ab_d3" not in pool:
        pool.append("baseline_ab_d3")
    n_tiers = max(1, len(pool) // 4)
    tier_names = ["S", "A", "B", "C"][:n_tiers]
    # Initial snake seeding into 4-player tiers
    tiers: list[list[str]] = [[] for _ in range(n_tiers)]
    for i, p in enumerate(pool[: n_tiers * 4]):
        block = i // n_tiers
        idx = (i % n_tiers) if block % 2 == 0 else (n_tiers - 1 - (i % n_tiers))
        tiers[idx].append(p)

    seed = SEED_SEGMENTS["M3"][0]
    history = []
    s_stays: dict[str, int] = {p: 0 for p in pool}
    all_games = []
    for rnd in range(1, cfg["m3_rounds"] + 1):
        round_tasks = []
        for t_idx, members in enumerate(tiers):
            t_name = tier_names[t_idx]
            if t_idx == 0:
                for p in members:
                    s_stays[p] += 1
            for a, b in itertools.combinations(members, 2):
                for op in openings[(rnd - 1) % len(openings): (rnd - 1) % len(openings) + cfg["m3_openings"]]:
                    for r, b_side in ((a, b), (b, a)):
                        round_tasks.append({
                            "game_id": f"m3r{rnd}_{t_name}_{r}_vs_{b_side}_{op['id']}",
                            "module": "M3", "group": f"R{rnd}_{t_name}", "opening_id": op["id"],
                            "fen": op["fen"], "seed": seed, "budget_ms": cfg["budget_ms"],
                            "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                        })
                    seed += 1
        rnd_games = execute_game_batch(round_tasks, workers)
        all_games.extend(rnd_games)
        tier_orders = []
        for t_idx, members in enumerate(tiers):
            t_games = [g for g in rnd_games if g["group"] == f"R{rnd}_{tier_names[t_idx]}"]
            st, _ = aggregate_standings(members, t_games)
            tier_orders.append([x["strategy_id"] for x in st])
        history.append({"round": rnd, "tiers": {tier_names[i]: tier_orders[i] for i in range(n_tiers)}})
        if n_tiers > 1:
            next_tiers: list[list[str]] = [[] for _ in range(n_tiers)]
            for i in range(n_tiers):
                top_half = tier_orders[i][:2]
                bot_half = tier_orders[i][2:]
                if i == 0:
                    next_tiers[0].extend(top_half)
                    next_tiers[1].extend(bot_half)
                elif i == n_tiers - 1:
                    next_tiers[i - 1].extend(top_half)
                    next_tiers[i].extend(bot_half)
                else:
                    next_tiers[i - 1].extend(top_half)
                    next_tiers[i + 1].extend(bot_half)
            tiers = next_tiers

    result = {
        "module": "M3_tier_ladder",
        "rounds": cfg["m3_rounds"],
        "games_count": len(all_games),
        "s_tier_stays": s_stays,
        "final_tiers": {tier_names[i]: tiers[i] for i in range(n_tiers)},
        "history": history,
        "games": strip_events(all_games),
    }
    write_json_atomic(summary_path, result)
    return result


def run_module_4(
    ranked_roster: list[str], openings: list[dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "04_knockout_cup"
    summary_path = mod_dir / "knockout_summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    bracket = list(ranked_roster)
    if len(bracket) < 16 and "baseline_ab_d3" not in bracket:
        bracket.append("baseline_ab_d3")
    size = 1
    while size * 2 <= len(bracket):
        size *= 2
    bracket = bracket[:size]
    # Standard bracket pairing (1 vs N, 2 vs N-1, ...)
    current = [(bracket[i], bracket[size - 1 - i]) for i in range(size // 2)]
    seed = SEED_SEGMENTS["M4"][0]
    rounds_out = []
    all_games = []
    rnd = 1
    while current:
        tasks = []
        for idx, (a, b) in enumerate(current):
            for op in openings[:cfg["m4_openings"]]:
                for r, b_side in ((a, b), (b, a)):
                    tasks.append({
                        "game_id": f"m4r{rnd}_m{idx}_{r}_vs_{b_side}_{op['id']}",
                        "module": "M4", "group": f"R{rnd}_M{idx}", "opening_id": op["id"],
                        "fen": op["fen"], "seed": seed, "budget_ms": cfg["budget_ms"],
                        "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                    })
                seed += 1
        rnd_games = execute_game_batch(tasks, workers)
        all_games.extend(rnd_games)
        winners = []
        matches_info = []
        for idx, (a, b) in enumerate(current):
            mg = [g for g in rnd_games if g["group"] == f"R{rnd}_M{idx}"]
            sa = sum(1.0 if (g["red"] == a and g["winner"] == "RED") or (g["black"] == a and g["winner"] == "BLACK")
                     else (0.5 if g["winner"] not in ("RED", "BLACK") else 0.0) for g in mg)
            sb = len(mg) - sa
            adv = a if sa >= sb else b
            winners.append(adv)
            matches_info.append({"player_a": a, "player_b": b, "score_a": sa, "score_b": sb, "winner": adv})
        rounds_out.append({"round": rnd, "matches": matches_info})
        if len(winners) == 1:
            break
        current = [(winners[i], winners[i + 1]) for i in range(0, len(winners), 2)]
        rnd += 1
    champion = rounds_out[-1]["matches"][0]["winner"] if rounds_out else ""
    result = {
        "module": "M4_knockout_cup",
        "bracket_size": size,
        "games_count": len(all_games),
        "champion": champion,
        "rounds": rounds_out,
        "games": strip_events(all_games),
    }
    write_json_atomic(summary_path, result)
    return result


def run_module_5(
    ranked_roster: list[str], openings: list[dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "05_faction_derby"
    summary_path = mod_dir / "derby_summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    overseas_top = [p for p in ranked_roster if p in OVERSEAS_MODELS][:4]
    domestic_top = [p for p in ranked_roster if p in DOMESTIC_MODELS][:4]
    tasks = []
    seed = SEED_SEGMENTS["M5"][0]
    # 5A: Overseas Top vs Domestic Top cross-team clash
    for a in overseas_top:
        for b in domestic_top:
            for op in openings[:cfg["m5_openings"]]:
                for r, b_side in ((a, b), (b, a)):
                    tasks.append({
                        "game_id": f"m5clash_{r}_vs_{b_side}_{op['id']}",
                        "module": "M5", "group": "overseas_vs_domestic", "opening_id": op["id"],
                        "fen": op["fen"], "seed": seed, "budget_ms": cfg["budget_ms"],
                        "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                    })
                seed += 1
    games = execute_game_batch(tasks, workers)
    ov_pts = 0.0
    dom_pts = 0.0
    for g in games:
        r_ov = g["red"] in OVERSEAS_MODELS
        w = g["winner"]
        if w == "RED":
            if r_ov:
                ov_pts += 1.0
            else:
                dom_pts += 1.0
        elif w == "BLACK":
            if r_ov:
                dom_pts += 1.0
            else:
                ov_pts += 1.0
        else:
            ov_pts += 0.5
            dom_pts += 0.5
    result = {
        "module": "M5_faction_derby",
        "overseas_lineup": overseas_top,
        "domestic_lineup": domestic_top,
        "games_count": len(games),
        "overseas_points": ov_pts,
        "domestic_points": dom_pts,
        "games": strip_events(games),
    }
    write_json_atomic(summary_path, result)
    return result


def run_module_6(
    ranked_roster: list[str], openings: list[dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "06_boss_and_mirror"
    summary_path = mod_dir / "stress_summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    boss = ranked_roster[0]
    tasks = []
    seed = SEED_SEGMENTS["M6"][0]
    for ch in ranked_roster[1:]:
        for op in openings[:cfg["m6_boss_openings"]]:
            for r, b_side in ((ch, boss), (boss, ch)):
                tasks.append({
                    "game_id": f"m6boss_{r}_vs_{b_side}_{op['id']}",
                    "module": "M6A", "group": f"vs_{boss}", "opening_id": op["id"],
                    "fen": op["fen"], "seed": seed, "budget_ms": cfg["budget_ms"],
                    "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                })
            seed += 1
    mseed = SEED_SEGMENTS["M6"][0] + 50000
    for m in ranked_roster:
        for i in range(cfg["m6_mirror_games"]):
            op = openings[i % len(openings)]
            tasks.append({
                "game_id": f"m6mir_{m}_{op['id']}_{i}",
                "module": "M6B", "group": "mirror_dna", "opening_id": op["id"],
                "fen": op["fen"], "seed": mseed + i, "budget_ms": cfg["budget_ms"],
                "max_plies": cfg["max_plies"], "red": m, "black": m,
            })
    games = execute_game_batch(tasks, workers)
    boss_games = [g for g in games if g["module"] == "M6A"]
    mirror_games = [g for g in games if g["module"] == "M6B"]
    dna = {}
    for m in ranked_roster:
        mg = [g for g in mirror_games if g["red"] == m]
        n = max(1, len(mg))
        dna[m] = {
            "games": len(mg),
            "red_win_rate": round(sum(g["winner"] == "RED" for g in mg) / n, 3),
            "draw_rate": round(sum(g["winner"] not in ("RED", "BLACK") for g in mg) / n, 3),
            "avg_plies": round(sum(g["total_plies"] for g in mg) / n, 1),
            "avg_checks": round(sum(g["checks_red"] + g["checks_black"] for g in mg) / n, 2),
            "avg_captures": round(sum(g["captures_red"] + g["captures_black"] for g in mg) / n, 2),
        }
    result = {
        "module": "M6_boss_and_mirror",
        "boss": boss,
        "boss_games_count": len(boss_games),
        "mirror_games_count": len(mirror_games),
        "mirror_dna": dna,
        "games": strip_events(games),
    }
    write_json_atomic(summary_path, result)
    return result


def run_module_7(
    ranked_roster: list[str], openings: list[dict[str, Any]],
    cfg: dict[str, Any], out_dir: Path, workers: int, force: bool,
) -> dict[str, Any]:
    mod_dir = out_dir / "07_time_and_handicap"
    summary_path = mod_dir / "variants_summary.json"
    if summary_path.exists() and not force:
        return json.loads(summary_path.read_text(encoding="utf-8"))
    top4 = ranked_roster[:4]
    tasks = []
    seed = SEED_SEGMENTS["M7"][0]
    # 7A: Time-control sensitivity (Top 4 vs baseline_ab_d3 across budgets)
    for b_ms in cfg["m7_budgets"]:
        for m in top4:
            for op in openings[:cfg["m7_time_openings"]]:
                for r, b_side in ((m, "baseline_ab_d3"), ("baseline_ab_d3", m)):
                    tasks.append({
                        "game_id": f"m7t{b_ms}_{r}_vs_{b_side}_{op['id']}",
                        "module": "M7A", "group": f"budget_{b_ms}ms", "opening_id": op["id"],
                        "fen": op["fen"], "seed": seed, "budget_ms": b_ms,
                        "max_plies": cfg["max_plies"], "red": r, "black": b_side,
                    })
                seed += 1
    # 7B: Handicap (Red gives left knight: remove b0 knight from startpos)
    handicap_fen = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/R1BAKABNR w - - 0 1"
    hseed = SEED_SEGMENTS["M7"][0] + 50000
    for m in top4[:2]:
        for i in range(cfg["m7_handicap_games"]):
            tasks.append({
                "game_id": f"m7hc_{m}_vs_baseline_ab_d3_{i}",
                "module": "M7B", "group": "handicap_left_knight", "opening_id": "handicap_knight",
                "fen": handicap_fen, "seed": hseed + i, "budget_ms": cfg["budget_ms"],
                "max_plies": cfg["max_plies"], "red": m, "black": "baseline_ab_d3",
            })
    games = execute_game_batch(tasks, workers)
    sensitivity: dict[str, dict[str, float]] = {}
    for m in top4:
        sensitivity[m] = {}
        for b_ms in cfg["m7_budgets"]:
            mg = [g for g in games if g["module"] == "M7A" and g["budget_ms"] == b_ms and (g["red"] == m or g["black"] == m)]
            pts = sum(
                1.0 if (g["red"] == m and g["winner"] == "RED") or (g["black"] == m and g["winner"] == "BLACK")
                else (0.5 if g["winner"] not in ("RED", "BLACK") else 0.0)
                for g in mg
            )
            sensitivity[m][f"{b_ms}ms"] = round(pts / max(1, len(mg)), 3)
    result = {
        "module": "M7_time_and_handicap",
        "budgets_ms": cfg["m7_budgets"],
        "games_count": len(games),
        "time_sensitivity": sensitivity,
        "games": strip_events(games),
    }
    write_json_atomic(summary_path, result)
    return result


def write_master_report(out_dir: Path, manifest: dict[str, Any], modules_data: dict[str, Any]) -> dict[str, Any]:
    m2 = modules_data.get("M2") or {}
    m1 = modules_data.get("M1") or {}
    standings = m2.get("standings") or m1.get("standings") or []
    h2h = m2.get("h2h_matrix") or {}
    highlights = m2.get("highlights") or []
    total_games = sum(
        int(v.get("games_count", 0)) + int(v.get("league_games_count", 0)) + int(v.get("finals_games_count", 0))
        + int(v.get("boss_games_count", 0)) + int(v.get("mirror_games_count", 0))
        for v in modules_data.values() if isinstance(v, dict)
    )
    summary_payload = {
        "available": True,
        "updated_at": datetime.now(UTC).isoformat(),
        "preset": manifest["preset"],
        "total_games": total_games,
        "leaderboard": [
            {
                "rank": row["rank"],
                "strategy_id": row["strategy_id"],
                "display_name": row["display_name"],
                "elo": row["elo"],
                "ci95_low": row["ci95_low"],
                "ci95_high": row["ci95_high"],
                "games": row["games"],
                "wins": row["wins"],
                "draws": row["draws"],
                "losses": row["losses"],
                "win_rate": row["win_rate"],
                "score_rate": row["score_rate"],
                "avg_ms": row["avg_ms"],
                "p99_ms": row["p99_ms"],
                "tactics_accuracy": row["tactics_accuracy"],
                "tags": [row["faction"]],
            }
            for row in standings
        ],
        "h2h_matrix": h2h,
        "highlights": highlights,
        "modules_completed": sorted(modules_data.keys()),
    }
    write_json_atomic(out_dir / "master_summary.json", summary_payload)

    lines = [
        f"# master_象弈坊 · 多赛制锦标赛总战报（Preset: `{manifest['preset']}`）",
        "",
        f"- 生成时间：`{summary_payload['updated_at']}`",
        f"- 总对局数：**{total_games} 盘**（完成模块：`{', '.join(summary_payload['modules_completed'])}`）",
        "",
        "## 核心排行榜（Elo + Bootstrap 95% CI）",
        "",
        "| 排名 | 模型 | 阵营 | Elo (95% CI) | 胜/和/负 | 得分率 | 均步 ms | 杀法命中 |",
        "|---:|---|---|---:|---|---:|---:|---:|",
    ]
    for row in standings:
        ci_str = f"{row['elo']} ± {row['ci95_half']:.1f}"
        lines.append(
            f"| {row['rank']} | `{row['strategy_id']}` | {row['faction']} | {ci_str} | "
            f"{row['wins']}/{row['draws']}/{row['losses']} | {row['score_rate']:.3f} | "
            f"{row['avg_ms']:.1f} | {row['tactics_accuracy'] * 100:.1f}% |"
        )
    if highlights:
        lines.extend(["", "## Top 高光名局（已导出标准 JSONL 回放）", ""])
        for hl in highlights:
            lines.append(f"- #{hl['rank']} `{hl['replay_id']}`：{hl['title']}（张力分 {hl['tension_score']}）")
    (out_dir / "MASTER_REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 7-module Xiangqi multi-format tournament.")
    parser.add_argument("--preset", choices=("smoke", "light", "standard"), default="smoke")
    parser.add_argument("--modules", default="M1,M2,M3,M4,M5,M6,M7")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out-dir", default="")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--sync-frontend-summary", action="store_true",
                        help="Also copy master_summary.json to data/arena/xiangqi_v1/master_summary.json")
    args = parser.parse_args()

    cfg = PRESETS[args.preset]
    max_workers = max(1, min(args.workers, min(8, os.cpu_count() or 4)))
    out_dir = Path(args.out_dir) if args.out_dir else (
        ROOT / "data/arena/xiangqi_v1" / f"multi_format_{args.preset}"
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    available_models = [m for m in ALL_MODELS if (STRATEGIES / f"{m}.py").is_file()]
    roster = available_models[: cfg["roster_limit"]]
    openings = load_openings_v2()
    tactics = load_tactics_v2()
    requested_modules = [m.strip().upper() for m in args.modules.split(",") if m.strip()]

    # Manifest-first contract
    manifest = {
        "schema_version": "1.0",
        "created_at": datetime.now(UTC).isoformat(),
        "preset": args.preset,
        "modules": requested_modules,
        "workers": max_workers,
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count(),
        "roster": roster,
        "strategy_sha256": {m: sha256_file(STRATEGIES / f"{m}.py") for m in roster},
        "openings_pool_size": len(openings),
        "tactics_pool_size": len(tactics),
        "seed_segments": SEED_SEGMENTS,
        "config": cfg,
    }
    write_json_atomic(out_dir / "tournament_manifest.json", manifest)

    t0 = time.monotonic()
    modules_data: dict[str, Any] = {}
    tactics_map: dict[str, dict[str, Any]] = {}
    ranked_roster = list(roster)

    if "M1" in requested_modules:
        print(f"[M1] Running baseline & tactics ({len(roster)} models)...", flush=True)
        modules_data["M1"] = run_module_1(roster, openings, tactics, cfg, out_dir, max_workers, args.force)
        tactics_map = modules_data["M1"].get("tactics", {})
    if "M2" in requested_modules:
        print(f"[M2] Running round-robin & finals ({len(roster)} models)...", flush=True)
        modules_data["M2"] = run_module_2(roster, openings, tactics_map, cfg, out_dir, max_workers, args.force)
        ranked_roster = [row["strategy_id"] for row in modules_data["M2"]["standings"]]
    if "M3" in requested_modules:
        print("[M3] Running tier ladder...", flush=True)
        modules_data["M3"] = run_module_3(ranked_roster, openings, cfg, out_dir, max_workers, args.force)
    if "M4" in requested_modules:
        print("[M4] Running knockout cup...", flush=True)
        modules_data["M4"] = run_module_4(ranked_roster, openings, cfg, out_dir, max_workers, args.force)
    if "M5" in requested_modules:
        print("[M5] Running faction derby...", flush=True)
        modules_data["M5"] = run_module_5(ranked_roster, openings, cfg, out_dir, max_workers, args.force)
    if "M6" in requested_modules:
        print("[M6] Running boss gauntlet & mirror DNA...", flush=True)
        modules_data["M6"] = run_module_6(ranked_roster, openings, cfg, out_dir, max_workers, args.force)
    if "M7" in requested_modules:
        print("[M7] Running time sensitivity & handicap...", flush=True)
        modules_data["M7"] = run_module_7(ranked_roster, openings, cfg, out_dir, max_workers, args.force)

    summary = write_master_report(out_dir, manifest, modules_data)
    if args.sync_frontend_summary:
        write_json_atomic(ROOT / "data/arena/xiangqi_v1/master_summary.json", summary)
    elapsed = round(time.monotonic() - t0, 1)
    print(f"Tournament ({args.preset}) complete in {elapsed}s: {summary['total_games']} games -> {out_dir}", flush=True)


if __name__ == "__main__":
    main()
