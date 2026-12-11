"""CLI entrypoint for headless batch simulation, rule/strategy inspection, and report export."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from majiang import __version__
from majiang.analytics.batch_runner import BatchSimConfig, BatchSimulationRunner
from majiang.players.scripted.registry import default_strategy_registry
from majiang.rules.assembler import RuleAssembler


async def _run_sim(
    rule_id: str,
    strategies_csv: str,
    rounds: int,
    seed: int,
    rotate_seats: bool,
    save_replay: str | None,
    report_dir: str | None,
) -> None:
    parts = [p.strip() for p in strategies_csv.split(",") if p.strip()]
    if len(parts) == 1:
        seat_strategies = parts * 4
    elif len(parts) == 4:
        seat_strategies = parts
    else:
        raise ValueError("--strategies must specify either 1 strategy or 4 comma-separated strategies.")

    runner = BatchSimulationRunner()
    report = await runner.run_batch(
        BatchSimConfig(
            rule_id=rule_id,
            seat_strategies=seat_strategies,
            num_rounds=rounds,
            base_seed=seed,
            rotate_seats=rotate_seats,
            save_replay_path=save_replay,
        )
    )

    s = report["summary"]
    print(f"=== Simulation Report [{report['display_name']} ({report['rule_id']})] ===")
    print(
        f"Rounds: {report['num_rounds']} | Seed: {report['base_seed']} | "
        f"Rotate: {report['rotate_seats']} | Time: {report['elapsed_seconds']}s "
        f"({report['ms_per_round']} ms/round)"
    )
    print(
        f"Total Wins: {s['total_wins']} (avg {s['avg_wins_per_round']}/round) | "
        f"Zero-Win Draws: {s['zero_win_draws']} | Total Gangs: {s['total_gangs']} | "
        f"Avg Turns: {s['avg_turns']}"
    )
    print("Strategy Summary:")
    for sid, m in report["by_strategy"].items():
        print(
            f"  {sid:20s} | played={m['rounds_played']:3d} | "
            f"win={m['win_rate'] * 100:5.1f}% | zimo={m['zimo_rate'] * 100:4.1f}% | "
            f"deal_in={m['deal_in_rate'] * 100:4.1f}% | gangs={m['gangs']:3d} | "
            f"net={m['net_score']:+6d} (avg {m['avg_score']:+.3f})"
        )

    if save_replay:
        print(f"Replay saved to: {Path(save_replay).resolve()}")
    if report_dir:
        json_p, md_p = BatchSimulationRunner.export_reports(report, report_dir)
        print(f"Reports exported to:\n  - {json_p.resolve()}\n  - {md_p.resolve()}")


def _cmd_rules() -> None:
    assembler = RuleAssembler()
    components = assembler.registry.list_components()
    print("=== Registered Rule Components ===")
    for cat, items in components.items():
        print(f"  {cat}: {', '.join(items)}")


def _cmd_strategies() -> None:
    print("=== Registered Scripted Strategies ===")
    for sid in default_strategy_registry.list_strategies():
        print(f"  - {sid}")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="majiang",
        description="Majiang AI Simulation & Human Play CLI",
    )
    parser.add_argument("--version", action="store_true", help="Show version and exit.")
    subparsers = parser.add_subparsers(dest="command")

    sim_parser = subparsers.add_parser("sim", help="Run headless 4-AI simulation rounds.")
    sim_parser.add_argument(
        "--rule", default="sichuan_blood", help="Rule ID (default: sichuan_blood)."
    )
    sim_parser.add_argument(
        "--strategies",
        default="greedy_shanten,balanced_defensive,random_valid,random_valid",
        help="1 strategy or 4 comma-separated strategy IDs.",
    )
    sim_parser.add_argument(
        "--rounds", type=int, default=20, help="Number of rounds to simulate."
    )
    sim_parser.add_argument("--seed", type=int, default=42, help="Base random seed.")
    sim_parser.add_argument(
        "--rotate-seats",
        action="store_true",
        help="Rotate strategies across seats each round to reduce seating bias.",
    )
    sim_parser.add_argument(
        "--save-replay", default=None, help="Optional output JSONL replay path."
    )
    sim_parser.add_argument(
        "--report-dir", default=None, help="Optional directory to export JSON/MD reports."
    )

    subparsers.add_parser("rules", help="List registered rule components.")
    subparsers.add_parser("strategies", help="List registered scripted AI strategies.")

    serve_parser = subparsers.add_parser("serve", help="Start FastAPI + WebSocket backend server.")
    serve_parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    serve_parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000).")
    serve_parser.add_argument("--reload", action="store_true", help="Enable uvicorn auto-reload.")

    args = parser.parse_args()
    if args.version:
        print(f"majiang-sim {__version__}")
        return

    if args.command == "sim":
        asyncio.run(
            _run_sim(
                args.rule,
                args.strategies,
                args.rounds,
                args.seed,
                args.rotate_seats,
                args.save_replay,
                args.report_dir,
            )
        )
    elif args.command == "rules":
        _cmd_rules()
    elif args.command == "strategies":
        _cmd_strategies()
    elif args.command == "serve":
        import uvicorn

        uvicorn.run("majiang.api.app:app", host=args.host, port=args.port, reload=args.reload)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
