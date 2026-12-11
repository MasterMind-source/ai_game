#!/usr/bin/env python3
"""Round robin with identical opening/seed pairs and exchanged candidate colors."""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.insert(0, str(ROOT / "scripts"))

from gen_xiangqi_strategies import redact_secrets, write_json  # noqa: E402
from xiangqi_eval import (  # noqa: E402
    STRATEGIES,
    controller,
    empty_stats,
    merge_stats,
    observation,
    play_game,
    resolve_model,
    summarize,
)

from xiangqi.core.board import StandardBoard  # noqa: E402
from xiangqi.core.constants import move_to_ucci  # noqa: E402


async def run_tactics(name: str, budget_ms: int) -> dict[str, Any]:
    cases = json.loads((ROOT / "configs/openings/tactics_endgame_v1.json").read_text())
    answers = []
    spec = resolve_model(name)
    for case in cases:
        ctrl = None
        row: dict[str, Any] = {"id": case["id"], "name": case["name"]}
        try:
            board = StandardBoard.from_fen(case["fen"])
            obs = observation(board, game_id=case["id"], budget_ms=budget_ms)
            row["position_warning"] = (
                "Nonmoving side is already in check" if board.is_in_check(-board.side_to_move)
                else None)
            if not obs.legal_moves:
                row["status"] = "NO_LEGAL_MOVES"
            else:
                ctrl = controller(spec, board.side_to_move, budget_ms, 42)
                ctrl.reset_game(case["id"], 42)
                res = await ctrl.decide(obs)
                ucci = move_to_ucci(res.move)
                board.make_move(res.move)
                solution = case.get("solution_ucci", [])
                successful = not (res.used_fallback or res.timed_out_hard)
                initial = StandardBoard.from_fen(case["fen"])
                legal_ucci = {move_to_ucci(m) for m in initial.generate_legal_moves()}
                immediate = not board.generate_legal_moves()
                row.update(status="OK" if successful else "FAIL",
                           move=ucci, elapsed_ms=round(res.elapsed_ms, 3),
                           solution_first_move_match=(successful and ucci == solution[0]) if solution else None,
                           solution_first_move_legal=(solution[0] in legal_ucci) if solution else None,
                           raw_immediate_win=successful and immediate,
                           immediate_win=successful and not row["position_warning"] and immediate,
                           stats=summarize(ctrl.stats))
        except Exception as exc:
            row.update(status="FAIL", error=redact_secrets(f"{type(exc).__name__}: {exc}"))
        finally:
            if ctrl is not None:
                ctrl.close()
        answers.append(row)
    return {"model": name, "cases": answers,
            "answer_matches": sum(r.get("solution_first_move_match") is True for r in answers),
            "scored_answers": sum(r.get("solution_first_move_match") is not None for r in answers),
            "immediate_wins": sum(r.get("immediate_win", False) for r in answers),
            "note": "First-move matching is diagnostic, not a multi-ply proof; verified immediate wins exclude invalid starts and fallback decisions."}


async def run_arena(models: list[str], openings: int = 4, budget_ms: int = 100,
                    tactics: bool = False, *, previous: dict[str, Any] | None = None,
                    checkpoint: Callable[[dict[str, Any]], None] | None = None) -> dict[str, Any]:
    if len(models) < 2 or len(set(models)) != len(models):
        raise ValueError("At least two distinct models are required")
    opening_pool = json.loads((ROOT / "configs/openings/openings_balanced_v1.json").read_text())
    if not 1 <= openings <= len(opening_pool):
        raise ValueError(f"--openings must be in 1..{len(opening_pool)}")
    specs = {name: resolve_model(name) for name in models}
    stats = {name: {"games": 0, "wins": 0, "draws": 0, "losses": 0,
                    "runtime": empty_stats()} for name in models}
    previous = previous or {}
    if previous and any(previous.get(k) != v for k, v in {
        "mode": "paired_colors_same_fen_seed", "openings": openings,
        "budget_ms": budget_ms, "max_plies": 120,
    }.items()):
        raise ValueError("Existing arena uses a different format")
    cached = {}
    for game in previous.get("games", []):
        key = (game["red"], game["black"], game["opening_id"])
        if key in cached or game["red"] not in specs or game["black"] not in specs:
            raise ValueError("Duplicate game or model outside requested roster")
        opening_index = next((i for i, o in enumerate(opening_pool[:openings])
                              if o["id"] == game["opening_id"]), None)
        if opening_index is None or any(game.get(k) != v for k, v in {
            "initial_fen": opening_pool[opening_index]["fen"], "seed": 42 + opening_index,
            "budget_ms": budget_ms, "max_plies": 120, "hard_timeout_ms": max(500, budget_ms * 3),
        }.items()):
            raise ValueError("Existing game has a different opening, seed or time control")
        cached[key] = game
    games = []
    for a, b in itertools.combinations(models, 2):
        for i, opening in enumerate(opening_pool[:openings]):
            for red, black in ((a, b), (b, a)):
                key = (red, black, opening["id"])
                reused = key in cached
                if reused:
                    game = cached[key]
                else:
                    game = await play_game(specs[red], specs[black], fen=opening["fen"],
                                           budget_ms=budget_ms, seed=42 + i, max_plies=120)
                    game.update(red=red, black=black, opening_id=opening["id"])
                games.append(game)
                winner = game["settlement"]["winner"]
                for side, name in (("RED", red), ("BLACK", black)):
                    st = stats[name]
                    st["games"] += 1
                    st["wins"] += int(winner == side)
                    st["draws"] += int(winner == "DRAW")
                    st["losses"] += int(winner not in (side, "DRAW"))
                    merge_stats(st["runtime"], game["stats"][side])
                if not reused:
                    print(f"{opening['id']} {red} vs {black}: {winner}", flush=True)
                    if checkpoint:
                        checkpoint({**previous, "mode": "paired_colors_same_fen_seed",
                                    "openings": openings, "budget_ms": budget_ms, "max_plies": 120,
                                    "games": list(cached.values()) + [g for g in games if (
                                        g["red"], g["black"], g["opening_id"]) not in cached]})
    leaderboard = [{"model": name, **{k: v for k, v in st.items() if k != "runtime"},
                    "score_rate": (st["wins"] + 0.5 * st["draws"]) / st["games"],
                    **summarize(st["runtime"])} for name, st in stats.items()]
    leaderboard.sort(key=lambda r: r["score_rate"], reverse=True)
    result = {"mode": "paired_colors_same_fen_seed", "generated_at": datetime.now(UTC).isoformat(),
              "openings": openings, "budget_ms": budget_ms, "max_plies": 120,
              "total_games": len(games), "leaderboard": leaderboard, "games": games}
    if tactics:
        old_tactics = {t["model"]: t for t in previous.get("tactics", [])}
        result["tactics"] = [old_tactics[name] if name in old_tactics
                             else await run_tactics(name, budget_ms) for name in models]
    return result


def master_summary(result: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """Build the existing frontend contract from the complete mirrored game records."""
    names = [r["model"] for r in result["leaderboard"]]
    elo = dict.fromkeys(names, 1500.0)
    h2h = {name: {} for name in names}
    for game in result["games"]:
        red, black = game["red"], game["black"]
        winner = game["settlement"]["winner"]
        score = 1.0 if winner == "RED" else 0.0 if winner == "BLACK" else 0.5
        expected = 1 / (1 + 10 ** ((elo[black] - elo[red]) / 400))
        delta = 24 * (score - expected)
        elo[red] += delta
        elo[black] -= delta
        for side, name, opponent in (("RED", red, black), ("BLACK", black, red)):
            row = h2h[name].setdefault(opponent, {
                "strategy_id": opponent, "wins": 0, "draws": 0, "losses": 0, "games": 0})
            row["games"] += 1
            row["wins"] += int(winner == side)
            row["draws"] += int(winner == "DRAW")
            row["losses"] += int(winner not in (side, "DRAW"))
    return {
        "available": True, "updated_at": result["generated_at"],
        "leaderboard": [{
            "rank": rank, "strategy_id": r["model"], "display_name": r["model"],
            "elo": round(elo[r["model"]]), "games": r["games"], "wins": r["wins"],
            "draws": r["draws"], "losses": r["losses"],
            "win_rate": r["wins"] / r["games"], "avg_ms": r["avg_ms"], "p99_ms": r["p99_ms"],
            "tags": ["baseline"] if r["model"].startswith("baseline_") else ["model", *metadata[
                "models"][r["model"]].get("smoke", {}).get("tech_tags", [])],
        } for rank, r in enumerate(result["leaderboard"], 1)],
        "h2h_matrix": [{"strategy_id": name, "opponents": list(h2h[name].values())} for name in names],
        # Fast arena games do not save replays; replay cards require real replay IDs.
        "highlights": [],
    }


def render_markdown(result: dict[str, Any]) -> str:
    lines = ["# 中国象棋轻量镜像摸底赛", "", f"对局数：{result['total_games']}；"
             f"开局数：{result['openings']}；预算：{result['budget_ms']} ms。", "",
             "| 模型 | 胜/和/负 | 得分率 | 均步 ms | P99 ms | 错误/硬超时/兜底 |",
             "|---|---|---|---|---|---|"]
    for row in result["leaderboard"]:
        lines.append(f"| {row['model']} | {row['wins']}/{row['draws']}/{row['losses']} | "
                     f"{row['score_rate']:.3f} | {row['avg_ms']:.3f} | {row['p99_ms']:.3f} | "
                     f"{row['errors']}/{row['hard_timeouts']}/{row['used_fallback']} |")
    if "tactics" in result:
        lines += ["", "杀法：答案首着命中与实际一步取胜分别统计；无答案题不计入答案命中率。", "",
                  "| 模型 | 答案首着命中/有答案题 | 实际一步取胜 | 题库告警数 |", "|---|---|---|---|"]
        for row in result["tactics"]:
            warnings = sum(bool(c.get("position_warning")) or
                           c.get("solution_first_move_legal") is False for c in row["cases"])
            lines.append(f"| {row['model']} | {row['answer_matches']}/{row['scored_answers']} | "
                         f"{row['immediate_wins']} | {warnings} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", help="Comma-separated plugin stems and optional builtin IDs")
    parser.add_argument("--openings", type=int, default=4)
    parser.add_argument("--budget-ms", type=int, choices=range(20, 5001), default=100)
    parser.add_argument("--tactics", action="store_true")
    parser.add_argument("--extend-from", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--publish-summary", action="store_true")
    args = parser.parse_args()
    models = args.models.split(",") if args.models else [p.stem for p in sorted(STRATEGIES.glob("*.py"))
                                                        if not p.name.startswith("_")]
    try:
        previous = json.loads(args.extend_from.read_text()) if args.extend_from else None
        target = args.output or ROOT / "data/arena/xiangqi_v1/reports/light_arena_summary"
        partial = target.with_suffix(".partial.json")
        result = asyncio.run(run_arena(models, args.openings, args.budget_ms, args.tactics,
                                      previous=previous, checkpoint=lambda r: write_json(partial, r)))
        write_json(target.with_suffix(".json"), result)
        target.with_suffix(".md").write_text(redact_secrets(render_markdown(result)), encoding="utf-8")
        if args.publish_summary:
            metadata = json.loads((ROOT / "data/arena/xiangqi_v1/gen_meta.json").read_text())
            write_json(ROOT / "data/arena/xiangqi_v1/master_summary.json", master_summary(result, metadata))
        partial.unlink(missing_ok=True)
        return int(any(r["errors"] or r["hard_timeouts"] or r["used_fallback"]
                       for r in result["leaderboard"]) or any(
                           c["status"] == "FAIL" for t in result.get("tactics", []) for c in t["cases"]))
    except Exception as exc:
        print(redact_secrets(f"FAIL: {type(exc).__name__}: {exc}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
