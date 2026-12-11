#!/usr/bin/env python3
"""True Duplicate Mahjong (4-Rotation Paired-Seed) Sichuan Blood Battle Arena Runner.

For every seed in [base_seed, base_seed + num_seeds), runs 4 rounds cycling the 4 strategies
through seats (0,1,2,3) -> (1,2,3,0) -> (2,3,0,1) -> (3,0,1,2) on the EXACT SAME wall & dealer,
cancelling dealing variance and reporting 95% CIs + full Sichuan behavioral radar stats.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from majiang.core.engine import GameEngine
from majiang.core.hand_eval import estimate_shanten
from majiang.core.pace import PaceController
from majiang.core.types import SimulationPaceMode
from majiang.players.scripted.registry import default_strategy_registry
from majiang.players.scripted.sandbox import SandboxedStrategyWrapper
from majiang.rules.assembler import RuleAssembler

DEFAULT_REPORT_DIR = REPO_ROOT / "data" / "arena" / "sichuan_v1" / "reports"


def _resolve_strategy_id(raw: str) -> str:
    s = raw.strip()
    p = Path(s)
    if p.suffix == ".py" and p.exists():
        loaded = default_strategy_registry.load_external_strategy_file(
            p, strategy_id=f"file:{p.stem}", sandboxed=True
        )
        return loaded[0]
    default_strategy_registry.discover_arena_strategies()
    default_strategy_registry.get(s)  # verify exists
    return s


async def run_duplicate_arena(
    seat_strategies: list[str],
    *,
    num_seeds: int = 25,
    base_seed: int = 42,
) -> dict[str, Any]:
    if len(seat_strategies) != 4:
        raise ValueError("Duplicate arena requires exactly 4 seat strategies.")

    resolved = [_resolve_strategy_id(s) for s in seat_strategies]
    # Warm up hand_eval cache
    estimate_shanten(
        ["1W", "2W", "3W", "4T", "5T", "6T", "7B", "8B", "9B", "2W", "2W", "5B", "6B"],
        [],
    )

    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")

    # Track per-slot (0..3) so even duplicate strategy IDs in same match stay distinct cleanly
    slot_keys = [
        f"{sid}" if resolved.count(sid) == 1 else f"{sid}#{idx}"
        for idx, sid in enumerate(resolved)
    ]

    stats: dict[str, dict[str, Any]] = {
        key: {
            "strategy_id": sid,
            "rounds": 0,
            "total_score": 0,
            "per_seed_scores": [],
            "wins": 0,
            "zimos": 0,
            "dianpao_losses": 0,
            "win_fan_sum": 0,
            "net_gang_score": 0,
            "cha_hua_zhu": 0,
            "cha_da_jiao_paid": 0,
            "tui_shui_events": 0,
            "latencies_ms": [],
            "errors": 0,
            "timeouts": 0,
            "tripped_rounds": 0,
        }
        for key, sid in zip(slot_keys, resolved)
    }

    t0 = time.perf_counter()
    total_rounds = num_seeds * 4

    for seed_offset in range(num_seeds):
        seed = base_seed + seed_offset
        dealer = seed_offset % 4
        seed_bucket = {key: 0 for key in slot_keys}

        for rot in range(4):
            # Cyclic seat assignment: slot i plays seat (i + rot) % 4
            seat_to_slot: dict[int, int] = {(i + rot) % 4: i for i in range(4)}
            controllers: dict[int, Any] = {}
            for seat in range(4):
                slot_i = seat_to_slot[seat]
                sid = resolved[slot_i]
                controllers[seat] = default_strategy_registry.create(
                    sid, seat=seat, name=slot_keys[slot_i], seed=seed * 31 + seat
                )

            engine = GameEngine(
                rule_set=rule_set,
                controllers=controllers,
                pace=PaceController(SimulationPaceMode.FAST),
            )
            settlement = await engine.run_round(
                seed=seed,
                round_id=f"dup_{seed}_r{rot}",
                dealer_seat=dealer,
            )

            for seat in range(4):
                key = slot_keys[seat_to_slot[seat]]
                st = stats[key]
                delta = int(settlement.score_deltas[seat])
                st["rounds"] += 1
                st["total_score"] += delta
                seed_bucket[key] += delta

                ctrl = controllers[seat]
                if isinstance(ctrl, SandboxedStrategyWrapper):
                    st["latencies_ms"].extend(ctrl.latencies_ms)
                    st["errors"] += ctrl.errors
                    st["timeouts"] += ctrl.timeouts
                    st["tripped_rounds"] += ctrl.tripped_rounds

            for wr in settlement.win_records:
                w_seat = int(wr["winner_seat"])
                w_key = slot_keys[seat_to_slot[w_seat]]
                stats[w_key]["wins"] += 1
                stats[w_key]["win_fan_sum"] += int(wr.get("total_fan", 0))
                if wr.get("win_kind") == "zimo":
                    stats[w_key]["zimos"] += 1
                elif wr.get("from_seat") is not None:
                    l_key = slot_keys[seat_to_slot[int(wr["from_seat"])]]
                    stats[l_key]["dianpao_losses"] += 1

            score_ledger = (
                engine.state.rule_state.get("score_ledger", [])
                if engine.state is not None
                else []
            )
            for tr in score_ledger:
                reason = tr.get("reason", "")
                amt = int(tr.get("amount", 0))
                from_k = slot_keys[seat_to_slot[int(tr["from_seat"])]]
                to_k = slot_keys[seat_to_slot[int(tr["to_seat"])]]
                if reason in ("dian_gang", "gua_feng", "xia_yu"):
                    stats[to_k]["net_gang_score"] += amt
                    stats[from_k]["net_gang_score"] -= amt
                elif reason == "tui_shui":
                    stats[from_k]["net_gang_score"] -= amt
                    stats[to_k]["net_gang_score"] += amt
                    stats[from_k]["tui_shui_events"] += 1
                elif reason == "cha_da_jiao":
                    stats[from_k]["cha_da_jiao_paid"] += 1

            for pig_seat in (settlement.exhaustive_draw_info or {}).get("flower_pigs", []):
                stats[slot_keys[seat_to_slot[int(pig_seat)]]]["cha_hua_zhu"] += 1

        for key in slot_keys:
            stats[key]["per_seed_scores"].append(seed_bucket[key])

    elapsed_sec = round(time.perf_counter() - t0, 2)

    leaderboard: list[dict[str, Any]] = []
    for key, st in stats.items():
        n = max(1, st["rounds"])
        seed_means = [x / 4.0 for x in st["per_seed_scores"]]
        mean_score = sum(seed_means) / max(1, len(seed_means))
        if len(seed_means) > 1:
            var = sum((x - mean_score) ** 2 for x in seed_means) / (len(seed_means) - 1)
            ci95 = 1.96 * math.sqrt(var / len(seed_means))
        else:
            ci95 = 0.0

        lats = sorted(st["latencies_ms"])
        avg_ms = (sum(lats) / len(lats)) if lats else 0.0
        p99_ms = lats[min(len(lats) - 1, int(len(lats) * 0.99))] if lats else 0.0

        leaderboard.append(
            {
                "slot": key,
                "strategy_id": st["strategy_id"],
                "rounds": st["rounds"],
                "total_score": st["total_score"],
                "avg_score": round(mean_score, 3),
                "ci95": round(ci95, 3),
                "win_rate": round(st["wins"] / n, 4),
                "zimo_rate": round(st["zimos"] / n, 4),
                "dianpao_rate": round(st["dianpao_losses"] / n, 4),
                "avg_win_fan": round(st["win_fan_sum"] / max(1, st["wins"]), 2),
                "avg_net_gang": round(st["net_gang_score"] / n, 3),
                "cha_hua_zhu_rate": round(st["cha_hua_zhu"] / n, 4),
                "cha_da_jiao_rate": round(st["cha_da_jiao_paid"] / n, 4),
                "tui_shui_events": st["tui_shui_events"],
                "avg_ms": round(avg_ms, 3),
                "p99_ms": round(p99_ms, 3),
                "errors": st["errors"],
                "timeouts": st["timeouts"],
                "tripped_rounds": st["tripped_rounds"],
            }
        )

    leaderboard.sort(key=lambda x: x["avg_score"], reverse=True)
    return {
        "rule_id": "sichuan_blood",
        "mode": "duplicate_4_rotation",
        "num_seeds": num_seeds,
        "total_rounds": total_rounds,
        "base_seed": base_seed,
        "elapsed_seconds": elapsed_sec,
        "generated_at": datetime.now(UTC).isoformat(),
        "leaderboard": leaderboard,
    }


def format_markdown_report(report: dict[str, Any]) -> str:
    lines = [
        f"# 四川血战到底复式竞技场报告 ({report['num_seeds']} seeds × 4 换位 = {report['total_rounds']} 局)",
        "",
        f"- 基础种子：`{report['base_seed']}`，耗时：`{report['elapsed_seconds']}s`",
        "",
        "| 排名 | 策略 | 场均分 (±95%CI) | 总净分 | 胡牌率 | 自摸率 | 点炮率 | 均番 | 均杠钱 | 花猪率 | 均耗时ms | P99ms | 异常 |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for rank, row in enumerate(report["leaderboard"], start=1):
        lines.append(
            f"| {rank} | `{row['slot']}` | {row['avg_score']:+.3f} ± {row['ci95']:.3f} | "
            f"{row['total_score']:+d} | {row['win_rate']:.1%} | {row['zimo_rate']:.1%} | "
            f"{row['dianpao_rate']:.1%} | {row['avg_win_fan']:.2f} | {row['avg_net_gang']:+.2f} | "
            f"{row['cha_hua_zhu_rate']:.1%} | {row['avg_ms']:.2f} | {row['p99_ms']:.2f} | {row['errors']}/{row['timeouts']} |"
        )
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Duplicate 4-Rotation Sichuan Blood Battle Arena")
    p.add_argument(
        "--seats",
        type=str,
        required=True,
        help="4 comma-separated strategy IDs or .py paths",
    )
    p.add_argument("--seeds", type=int, default=25, help="Number of paired seeds (total rounds = seeds * 4)")
    p.add_argument("--base-seed", type=int, default=42)
    p.add_argument("--export-name", type=str, default=None, help="Optional report filename prefix")
    return p.parse_args(argv)


async def main_async(argv: list[str]) -> int:
    args = parse_args(argv)
    seats = [s.strip() for s in args.seats.split(",") if s.strip()]
    report = await run_duplicate_arena(seats, num_seeds=args.seeds, base_seed=args.base_seed)
    md = format_markdown_report(report)
    print(md)

    if args.export_name:
        DEFAULT_REPORT_DIR.mkdir(parents=True, exist_ok=True)
        (DEFAULT_REPORT_DIR / f"{args.export_name}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (DEFAULT_REPORT_DIR / f"{args.export_name}.md").write_text(md, encoding="utf-8")
        print(f"Exported reports -> {DEFAULT_REPORT_DIR / args.export_name}.{{json,md}}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async(sys.argv[1:])))
