"""Shared process-isolated smoke, match and tactics evaluation primitives."""
from __future__ import annotations

import ast
import math
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import (
    BLACK,
    RED,
    STANDARD_INITIAL_FEN,
    encode_move,
    move_from_sq,
    move_to_ucci,
)
from xiangqi.core.pace import PaceController
from xiangqi.engine.game_engine import GameEngine
from xiangqi.players.base import DecisionResult, FairObservation, SeatConfig, StrategyInitConfig
from xiangqi.players.scripted.registry import BUILTIN_STRATEGIES
from xiangqi.players.scripted.sandbox import (
    ProcessSandboxSupervisor,
    ScriptedAIController,
    audit_strategy_source,
)
from xiangqi.rules.assembler import RuleAssembler

ROOT = Path(__file__).resolve().parents[1]
STRATEGIES = ROOT / "strategies" / "xiangqi_v1"


def latency_summary(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    def percentile(q: float) -> float:
        return round(ordered[max(0, math.ceil(q * len(ordered)) - 1)], 3) if ordered else 0.0
    return {
        "avg_ms": round(sum(values) / len(values), 3) if values else 0.0,
        "p95_ms": percentile(0.95),
        "p99_ms": percentile(0.99),
    }


def empty_stats() -> dict[str, Any]:
    return dict(moves=0, errors=0, hard_timeouts=0, used_fallback=0, illegal=0,
                utterances=0, soft_timeouts=0, latencies_ms=[])


def record_decision(stats: dict[str, Any], obs: FairObservation, res: DecisionResult) -> None:
    stats["moves"] += 1
    stats["latencies_ms"].append(res.elapsed_ms)
    stats["hard_timeouts"] += int(res.timed_out_hard)
    stats["used_fallback"] += int(res.used_fallback)
    stats["illegal"] += int(res.move not in obs.legal_moves or (
        res.used_fallback and (res.reasoning_summary or "").startswith("illegal_move_returned:")))
    stats["utterances"] += int(res.utterance is not None)
    stats["soft_timeouts"] += int(res.timed_out_soft)
    # The supervisor represents runtime exceptions and illegal outputs as fallbacks.
    stats["errors"] += int(res.used_fallback and not res.timed_out_hard)


def summarize(stats: dict[str, Any]) -> dict[str, Any]:
    return {
        **{k: v for k, v in stats.items() if k != "latencies_ms"},
        **latency_summary(stats["latencies_ms"]),
        "soft_timeout_rate": stats["soft_timeouts"] / max(1, stats["moves"]),
        "legal_rate": 1 - stats["illegal"] / max(1, stats["moves"]),
    }


def passes(stats: dict[str, Any], *, level2: bool = False) -> bool:
    return (stats["moves"] > 0
            and all(stats[k] == 0 for k in
                    ("errors", "hard_timeouts", "used_fallback", "illegal", "utterances"))
            and (not level2 or stats["soft_timeouts"] / stats["moves"] <= 0.15))


def observation(board: StandardBoard, *, game_id: str = "boundary", repeated: bool = False,
                budget_ms: int = 100) -> FairObservation:
    return FairObservation(
        schema_version="1.0", game_id=game_id, rule_id="standard_xiangqi", ply=0,
        side_to_move=board.side_to_move, fen=board.to_fen(), squares=tuple(board.squares),
        legal_moves=tuple(board.generate_legal_moves()), no_capture_plies=board.no_capture_plies,
        in_check=board.is_in_check(board.side_to_move),
        position_counts=((board.zobrist_hash, 2 if repeated else 1),),
        recent_moves=(), time_budget_ms=float(budget_ms), hard_timeout_ms=500.0,
    )


def boundary_cases() -> list[tuple[str, FairObservation]]:
    def board(pieces: dict[int, int], side: int = RED) -> StandardBoard:
        squares = [0] * 90
        for sq, piece in pieces.items():
            squares[sq] = piece
        return StandardBoard(squares, side)
    checked = board({4: -1, 85: 1, 67: -5, 81: 5})
    pinned = board({4: -1, 85: 1, 49: 5})
    # Both kings are boxed in: the candidate must actually move the crossed pawn.
    red_pieces = {4: -1, 85: 1, 36: 7, 49: -7, 75: -5, 68: -5}
    red = board(red_pieces)
    black = board({89 - sq: -piece for sq, piece in red_pieces.items()}, BLACK)
    red_obs, black_obs = observation(red), observation(black)
    assert checked.is_in_check(RED)
    assert encode_move(49, 48) in pinned.generate_pseudo_legal_moves()
    assert encode_move(49, 48) not in pinned.generate_legal_moves()
    assert {encode_move(36, 27), encode_move(36, 37)} <= set(red_obs.legal_moves)
    assert encode_move(36, 45) not in red_obs.legal_moves
    assert {encode_move(53, 62), encode_move(53, 52)} <= set(black_obs.legal_moves)
    assert encode_move(53, 44) not in black_obs.legal_moves
    assert all(move_from_sq(m) == 36 for m in red_obs.legal_moves)
    assert all(move_from_sq(m) == 53 for m in black_obs.legal_moves)
    return [
        ("check_evasion", observation(checked)),
        ("avoid_exposing_king", observation(pinned)),
        ("red_crossed_pawn", red_obs),
        ("black_crossed_pawn", black_obs),
        ("repetition_safe_return", observation(StandardBoard(), repeated=True)),
        ("reset_game", observation(StandardBoard(), game_id="after_reset")),
    ]


class MeasuredController(ScriptedAIController):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.stats = empty_stats()

    async def decide(self, obs: FairObservation) -> DecisionResult:
        try:
            res = await super().decide(obs)
        except Exception:
            self.stats["errors"] += 1
            raise
        record_decision(self.stats, obs, res)
        return res


def resolve_model(name: str) -> str | Path:
    if name in BUILTIN_STRATEGIES:
        return name
    # Accept only plugin stems, never arbitrary paths from the arena CLI.
    if not name or Path(name).name != name:
        raise ValueError("Expected a strategy slot name")
    path = STRATEGIES / f"{name}.py"
    if not path.is_file():
        raise ValueError(f"Strategy missing: {name}")
    return path


def controller(spec: str | Path, side: int, budget_ms: int, seed: int) -> MeasuredController:
    sid = spec.stem if isinstance(spec, Path) else spec
    seat = SeatConfig(side="RED" if side == RED else "BLACK", name=sid,
                      strategy_id=sid, move_time_budget_ms=budget_ms)
    cfg = StrategyInitConfig(side=side, strategy_id=sid, seed=seed,
                             move_time_budget_ms=float(budget_ms))
    if isinstance(spec, Path):
        return MeasuredController(seat, supervisor=ProcessSandboxSupervisor(spec, cfg))
    return MeasuredController(seat, strategy=BUILTIN_STRATEGIES[spec][0](cfg))


async def play_game(red: str | Path, black: str | Path, *, fen: str = STANDARD_INITIAL_FEN,
                    max_plies: int = 120, budget_ms: int = 100, seed: int = 42) -> dict[str, Any]:
    controllers: dict[int, MeasuredController] = {}
    try:
        for side, spec in ((RED, red), (BLACK, black)):
            controllers[side] = controller(spec, side, budget_ms, seed)
        rules = RuleAssembler().validate_and_assemble(
            "standard_xiangqi", overrides={"max_plies": max_plies,
                                           "move_time_budget_ms": budget_ms,
                                           "hard_timeout_ms": max(500, budget_ms * 3)},
            initial_fen_override=fen,
        )
        engine = GameEngine(session_id=f"eval_{seed}", mode="arena", rule_set=rules,
                            red_controller=controllers[RED], black_controller=controllers[BLACK],
                            pace=PaceController(mode="fast", delay_ms=0), seed=seed,
                            record_replay=False)
        settlement = await engine.run()
        return {"seed": seed, "initial_fen": fen, "max_plies": max_plies,
                "budget_ms": budget_ms, "hard_timeout_ms": rules.options.hard_timeout_ms,
                "settlement": settlement,
                "stats": {"RED": controllers[RED].stats, "BLACK": controllers[BLACK].stats}}
    finally:
        for ctrl in controllers.values():
            ctrl.close()


def merge_stats(target: dict[str, Any], source: dict[str, Any]) -> None:
    for k, v in source.items():
        if k == "latencies_ms":
            target[k].extend(v)
        else:
            target[k] += v


def ast_profile(source: str) -> dict[str, Any]:
    report = asdict(audit_strategy_source(source))
    if report["ok"]:
        # Analyze identifiers and attributes, excluding comments and string constants.
        tree = ast.parse(source)
        words = " ".join(
            n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute)
            else n.name if isinstance(n, (ast.FunctionDef, ast.ClassDef)) else ""
            for n in ast.walk(tree)
        ).lower()
        patterns = {"alpha_beta": ("alpha", "beta"), "qsearch": ("quiesc", "qsearch"),
                    "killer_heuristic": ("killer",),
                    "history_heuristic": ("history",), "null_move": ("null_move",),
                    "pst": ("pst", "piece_square")}
        tags = [tag for tag, markers in patterns.items()
                if (all(m in words for m in markers) if tag == "alpha_beta"
                    else any(m in words for m in markers))]
        if "iterative" in words or any(
            (isinstance(n, ast.For) and isinstance(n.target, ast.Name)
             and "depth" in n.target.id.lower()) or (
                 isinstance(n, ast.While) and any(isinstance(v, ast.Name) and
                 "depth" in v.id.lower() for v in ast.walk(n.test))) for n in ast.walk(tree)
        ):
            tags.append("iddfs")
        cache_names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)
                       and (n.id.lower() in ("tt", "ttable") or "transposition" in n.id.lower()
                            or "tt_table" in n.id.lower())}
        cache_names.update(n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                           and (n.attr.lower() in ("tt", "ttable") or "transposition" in n.attr.lower()
                                or "tt_table" in n.attr.lower()))
        if cache_names and "zobrist_hash" in words:
            tags.append("transposition_table")
        report["tech_tags"] = tags
    return report


async def smoke_level1(path: Path) -> dict[str, Any]:
    stats = empty_stats()
    result: dict[str, Any] = {"status": "FAIL", "boundary_cases": [], "games": []}
    sup = None
    try:
        result["audit"] = ast_profile(path.read_text(encoding="utf-8"))
        if not result["audit"]["ok"]:
            return result
        for name, obs in boundary_cases():
            # Same worker/reset is exercised twice in the reset boundary case.
            sup = ProcessSandboxSupervisor(path, StrategyInitConfig(
                side=obs.side_to_move, strategy_id=path.stem, seed=42))
            try:
                sup.reset_game("before_reset" if name == "reset_game" else obs.game_id, 42)
                if name == "reset_game":
                    before = sup.choose_move(replace(obs, game_id="before_reset"))
                    record_decision(stats, obs, before)
                    if not passes(stats):
                        return {**result, **summarize(stats)}
                    sup.reset_game(obs.game_id, 43)
                res = sup.choose_move(obs)
                record_decision(stats, obs, res)
                b = StandardBoard.from_fen(obs.fen)
                safe = res.move in obs.legal_moves
                if safe:
                    b.make_move(res.move)
                    safe = not b.is_in_check(obs.side_to_move)
                if not safe:
                    stats["illegal"] += 1
                result["boundary_cases"].append({"name": name, "status": "PASS" if
                    passes(stats) else "FAIL", "move": move_to_ucci(res.move),
                    "reason": res.reasoning_summary if res.used_fallback else None})
                if not passes(stats):
                    return {**result, **summarize(stats)}
            finally:
                sup.close()
        for side in (RED, BLACK):
            game = await play_game(path if side == RED else "baseline_greedy",
                                   "baseline_greedy" if side == RED else path, max_plies=80)
            game["candidate_side"] = "RED" if side == RED else "BLACK"
            candidate = game["stats"][game["candidate_side"]]
            merge_stats(stats, candidate)
            result["games"].append(game)
            if not passes(stats):
                return {**result, **summarize(stats)}
        result["status"] = "PASS"
    except Exception as exc:
        stats["errors"] += 1
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if sup is not None:
            sup.close()
    return {**result, **summarize(stats)}


async def smoke_level2(path: Path) -> dict[str, Any]:
    import json
    stats = empty_stats()
    result: dict[str, Any] = {"status": "FAIL", "games": [], "random_wins": 0}
    try:
        result["audit"] = ast_profile(path.read_text(encoding="utf-8"))
        if not result["audit"]["ok"]:
            return result
        openings = json.loads((ROOT / "configs/openings/openings_balanced_v1.json").read_text())[:2]
        for index, opening in enumerate(openings):
            opponent = ("baseline_random", "baseline_greedy")[index]
            for side in (RED, BLACK):
                side_name = "RED" if side == RED else "BLACK"
                game = await play_game(path if side == RED else opponent,
                                       opponent if side == RED else path,
                                       fen=opening["fen"], seed=42 + index, max_plies=120)
                game.update(opening_id=opening["id"], candidate_side=side_name, opponent=opponent)
                merge_stats(stats, game["stats"][side_name])
                result["games"].append(game)
                if opponent == "baseline_random":
                    result["random_wins"] += int(game["settlement"]["winner"] == side_name)
                if any(stats[k] for k in ("errors", "hard_timeouts", "used_fallback", "illegal")):
                    return {**result, **summarize(stats)}
        result["random_win_rate"] = result["random_wins"] / 2
        result["status"] = "PASS" if passes(stats, level2=True) else "FAIL"
    except Exception as exc:
        stats["errors"] += 1
        result["error"] = f"{type(exc).__name__}: {exc}"
    return {**result, **summarize(stats)}


async def smoke_strategy(path: Path) -> dict[str, Any]:
    l1 = await smoke_level1(path)
    l2 = await smoke_level2(path) if l1["status"] == "PASS" else {"status": "SKIPPED"}
    values = [ms for level in (l1, l2) for game in level.get("games", [])
              for ms in game["stats"][game["candidate_side"]]["latencies_ms"]]
    return {"status": "PASS" if l1["status"] == l2["status"] == "PASS" else "FAIL",
            "l1": l1, "l2": l2, "tech_tags": l1.get("audit", {}).get("tech_tags", []),
            "measured_game_moves": len(values),
            **latency_summary(values)}
