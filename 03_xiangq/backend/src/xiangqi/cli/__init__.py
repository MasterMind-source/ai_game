"""CLI entrypoint for master_象弈坊 (perft / bench / sim / serve)."""
from __future__ import annotations

import argparse
import asyncio
import time

import uvicorn

from xiangqi.core.board import StandardBoard
from xiangqi.core.pace import PaceController
from xiangqi.core.perft import divide, perft
from xiangqi.engine.game_engine import GameEngine
from xiangqi.players.base import SeatConfig
from xiangqi.players.scripted.registry import default_strategy_registry
from xiangqi.rules.assembler import RuleAssembler


def _cmd_perft(depth: int, show_divide: bool) -> None:
    board = StandardBoard()
    t0 = time.perf_counter()
    nodes = perft(board, depth)
    dt = time.perf_counter() - t0
    nps = int(nodes / dt) if dt > 0 else 0
    print(f"perft(depth={depth}) = {nodes:,} nodes in {dt:.3f}s ({nps:,} nps)")
    if show_divide:
        for ucci, count in divide(board, depth).items():
            print(f"  {ucci}: {count}")


def _cmd_bench() -> None:
    board = StandardBoard()
    iters = 2000

    t0 = time.perf_counter()
    total_pseudo = 0
    for _ in range(iters):
        moves = board.generate_pseudo_legal_moves()
        total_pseudo += len(moves)
    dt_pseudo = time.perf_counter() - t0

    t0 = time.perf_counter()
    total_legal = 0
    for _ in range(iters):
        legal = board.generate_legal_moves()
        total_legal += len(legal)
    dt_legal = time.perf_counter() - t0

    t0 = time.perf_counter()
    moves = board.generate_legal_moves()
    mk_count = 0
    for _ in range(500):
        for m in moves:
            tok = board.make_move(m)
            board.undo_move(tok)
            mk_count += 1
    dt_mk = time.perf_counter() - t0

    print("=== Python 3.14 StandardBoard NPS Benchmark ===")
    print(f"pseudo_legal : {total_pseudo / dt_pseudo:,.0f} moves/s ({dt_pseudo / iters * 1000:.3f} ms/call)")
    print(f"legal_filter : {total_legal / dt_legal:,.0f} moves/s ({dt_legal / iters * 1000:.3f} ms/call)")
    print(f"make+undo    : {mk_count / dt_mk:,.0f} ops/s")


def _cmd_sim(red_id: str, black_id: str, games: int, budget_ms: int, seed: int) -> None:
    assembler = RuleAssembler()
    rule_set = assembler.validate_and_assemble(
        "standard_xiangqi",
        overrides={"move_time_budget_ms": budget_ms, "max_plies": 180},
    )

    async def _run_all() -> None:
        red_wins = 0
        black_wins = 0
        draws = 0
        t0 = time.perf_counter()
        for idx in range(games):
            r_seat = SeatConfig(
                side="RED",
                name=red_id,
                kind="scripted_ai",
                strategy_id=red_id,
                move_time_budget_ms=budget_ms,
            )
            b_seat = SeatConfig(
                side="BLACK",
                name=black_id,
                kind="scripted_ai",
                strategy_id=black_id,
                move_time_budget_ms=budget_ms,
            )
            r_ctrl = default_strategy_registry.create_controller(r_seat, seed=seed + idx * 2)
            b_ctrl = default_strategy_registry.create_controller(b_seat, seed=seed + idx * 2 + 1)
            eng = GameEngine(
                session_id=f"sim_{idx}",
                mode="ai_vs_ai",
                rule_set=rule_set,
                red_controller=r_ctrl,
                black_controller=b_ctrl,
                pace=PaceController(mode="fast", delay_ms=0, paused=False),
                seed=seed + idx,
                record_replay=False,
            )
            sett = await eng.run()
            eng.stop()
            w = sett.get("winner")
            if w == "RED":
                red_wins += 1
            elif w == "BLACK":
                black_wins += 1
            else:
                draws += 1
        dt = time.perf_counter() - t0
        print(
            f"Completed {games} games ({red_id} vs {black_id}, {budget_ms}ms/move) in {dt:.2f}s: "
            f"RED={red_wins}, BLACK={black_wins}, DRAW={draws}"
        )

    asyncio.run(_run_all())


def main() -> None:
    parser = argparse.ArgumentParser(prog="xiangqi", description="master_象弈坊 CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_perft = sub.add_parser("perft", help="Run perft move-generation verification")
    p_perft.add_argument("--depth", type=int, default=3)
    p_perft.add_argument("--divide", action="store_true")

    sub.add_parser("bench", help="Run pure-Python NPS micro-benchmark")

    p_sim = sub.add_parser("sim", help="Run headless AI vs AI simulation")
    p_sim.add_argument("--red", default="baseline_ab_d3")
    p_sim.add_argument("--black", default="baseline_greedy")
    p_sim.add_argument("--games", type=int, default=4)
    p_sim.add_argument("--budget-ms", type=int, default=60)
    p_sim.add_argument("--seed", type=int, default=42)

    p_serve = sub.add_parser("serve", help="Start FastAPI + WebSocket server")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)

    args = parser.parse_args()
    if args.command == "perft":
        _cmd_perft(args.depth, args.divide)
    elif args.command == "bench":
        _cmd_bench()
    elif args.command == "sim":
        _cmd_sim(args.red, args.black, args.games, args.budget_ms, args.seed)
    elif args.command == "serve":
        uvicorn.run("xiangqi.api.app:app", host=args.host, port=args.port, reload=False)
