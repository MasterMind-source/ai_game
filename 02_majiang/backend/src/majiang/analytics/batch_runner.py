"""High-speed batch simulation runner, metrics aggregator, and JSON/Markdown report exporter."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from majiang.analytics.recorder import ReplayRecorder
from majiang.core.engine import GameEngine
from majiang.core.pace import PaceController
from majiang.core.types import SimulationPaceMode
from majiang.players.scripted.registry import StrategyRegistry, default_strategy_registry
from majiang.rules.assembler import RuleAssembler


@dataclass
class BatchSimConfig:
    rule_id: str = "sichuan_blood"
    rule_overrides: dict[str, Any] = field(default_factory=dict)
    seat_strategies: list[str] = field(
        default_factory=lambda: [
            "greedy_shanten",
            "balanced_defensive",
            "random_valid",
            "random_valid",
        ]
    )
    num_rounds: int = 100
    base_seed: int = 42
    rotate_seats: bool = False
    save_replay_path: str | None = None


def _empty_metrics() -> dict[str, Any]:
    return {
        "rounds_played": 0,
        "wins": 0,
        "zimo_wins": 0,
        "dianpao_wins": 0,
        "deal_ins": 0,
        "gangs": 0,
        "flower_pigs": 0,
        "net_score": 0,
        "max_round_delta": -10**9,
        "min_round_delta": 10**9,
    }


def _finalize_metrics(m: dict[str, Any]) -> dict[str, Any]:
    rp = max(1, m["rounds_played"])
    return {
        "rounds_played": m["rounds_played"],
        "wins": m["wins"],
        "win_rate": round(m["wins"] / rp, 4),
        "zimo_wins": m["zimo_wins"],
        "zimo_rate": round(m["zimo_wins"] / rp, 4),
        "dianpao_wins": m["dianpao_wins"],
        "deal_ins": m["deal_ins"],
        "deal_in_rate": round(m["deal_ins"] / rp, 4),
        "gangs": m["gangs"],
        "flower_pigs": m["flower_pigs"],
        "net_score": m["net_score"],
        "avg_score": round(m["net_score"] / rp, 3),
        "max_round_delta": 0 if m["rounds_played"] == 0 else m["max_round_delta"],
        "min_round_delta": 0 if m["rounds_played"] == 0 else m["min_round_delta"],
    }


class BatchSimulationRunner:
    """Executes N full-AI rounds in FAST mode and aggregates per-seat & per-strategy metrics."""

    def __init__(
        self,
        assembler: RuleAssembler | None = None,
        strategy_registry: StrategyRegistry | None = None,
    ) -> None:
        self.assembler = assembler or RuleAssembler()
        self.strategy_registry = strategy_registry or default_strategy_registry

    async def run_batch(self, config: BatchSimConfig) -> dict[str, Any]:
        if len(config.seat_strategies) != 4:
            raise ValueError("seat_strategies must contain exactly 4 strategy IDs.")

        t0 = time.perf_counter()
        rule_set = self.assembler.assemble_by_id(
            config.rule_id, overrides=config.rule_overrides or None
        )

        recorder: ReplayRecorder | None = None
        if config.save_replay_path:
            recorder = ReplayRecorder(config.save_replay_path)
            recorder.write_header(
                {
                    "rule_id": rule_set.rule_id,
                    "display_name": rule_set.display_name,
                    "seat_strategies": list(config.seat_strategies),
                    "num_rounds": config.num_rounds,
                    "base_seed": config.base_seed,
                    "rotate_seats": config.rotate_seats,
                }
            )

        by_seat: dict[int, dict[str, Any]] = {s: _empty_metrics() for s in range(4)}
        by_strategy: dict[str, dict[str, Any]] = {}
        round_results: list[dict[str, Any]] = []
        total_wins = 0
        total_gangs = 0
        zero_win_draws = 0
        total_turns = 0

        for idx in range(config.num_rounds):
            round_seed = config.base_seed + idx
            shift = (idx % 4) if config.rotate_seats else 0
            round_strats = [config.seat_strategies[(s - shift) % 4] for s in range(4)]

            controllers = {
                s: self.strategy_registry.create(
                    round_strats[s],
                    seat=s,
                    name=f"{round_strats[s]}-S{s}",
                    seed=round_seed * 10 + s,
                )
                for s in range(4)
            }

            listeners = [recorder.append_event] if recorder is not None else []
            engine = GameEngine(
                rule_set=rule_set,
                controllers=controllers,
                pace=PaceController(mode=SimulationPaceMode.FAST),
                event_listeners=listeners,
            )
            settlement = await engine.run_round(
                seed=round_seed,
                round_id=f"round_{idx + 1:04d}",
                dealer_seat=idx % 4,
            )
            if recorder is not None:
                recorder.write_settlement(settlement.to_dict())

            total_wins += len(settlement.winners)
            total_gangs += len(settlement.gang_records)
            total_turns += settlement.total_turns
            if settlement.is_draw:
                zero_win_draws += 1

            # Update per-seat and per-strategy accumulators
            for s in range(4):
                sid = round_strats[s]
                strat_m = by_strategy.setdefault(sid, _empty_metrics())
                delta = settlement.score_deltas[s]
                for bucket in (by_seat[s], strat_m):
                    bucket["rounds_played"] += 1
                    bucket["net_score"] += delta
                    bucket["max_round_delta"] = max(bucket["max_round_delta"], delta)
                    bucket["min_round_delta"] = min(bucket["min_round_delta"], delta)

            for rec in settlement.win_records:
                w = rec["winner_seat"]
                w_sid = round_strats[w]
                win_kind = rec["win_kind"]
                for bucket in (by_seat[w], by_strategy[w_sid]):
                    bucket["wins"] += 1
                    if win_kind == "zimo":
                        bucket["zimo_wins"] += 1
                    else:
                        bucket["dianpao_wins"] += 1

                loser = rec.get("from_seat")
                if loser is not None and win_kind in ("dianpao", "rob_gang"):
                    l_sid = round_strats[loser]
                    by_seat[loser]["deal_ins"] += 1
                    by_strategy[l_sid]["deal_ins"] += 1

            for grec in settlement.gang_records:
                gs = grec["seat"]
                g_sid = round_strats[gs]
                by_seat[gs]["gangs"] += 1
                by_strategy[g_sid]["gangs"] += 1

            if settlement.exhaustive_draw_info:
                for pig in settlement.exhaustive_draw_info.get("flower_pigs", []):
                    p_sid = round_strats[pig]
                    by_seat[pig]["flower_pigs"] += 1
                    by_strategy[p_sid]["flower_pigs"] += 1

            round_results.append(
                {
                    "round_index": idx,
                    "seed": round_seed,
                    "dealer_seat": idx % 4,
                    "seat_strategies": list(round_strats),
                    "score_deltas": [int(settlement.score_deltas[s]) for s in range(4)],
                    "winners": list(settlement.winners),
                    "gang_count": len(settlement.gang_records),
                    "total_turns": int(settlement.total_turns),
                    "is_draw": bool(settlement.is_draw),
                }
            )

        elapsed_s = time.perf_counter() - t0
        rounds = max(1, config.num_rounds)

        return {
            "rule_id": rule_set.rule_id,
            "rule_overrides": dict(config.rule_overrides),
            "display_name": rule_set.display_name,
            "num_rounds": config.num_rounds,
            "base_seed": config.base_seed,
            "rotate_seats": config.rotate_seats,
            "seat_strategies": list(config.seat_strategies),
            "elapsed_seconds": round(elapsed_s, 3),
            "ms_per_round": round((elapsed_s * 1000) / rounds, 2),
            "summary": {
                "total_wins": total_wins,
                "avg_wins_per_round": round(total_wins / rounds, 3),
                "zero_win_draws": zero_win_draws,
                "draw_rate": round(zero_win_draws / rounds, 4),
                "total_gangs": total_gangs,
                "avg_turns": round(total_turns / rounds, 2),
            },
            "by_seat": {str(s): _finalize_metrics(by_seat[s]) for s in range(4)},
            "by_strategy": {
                sid: _finalize_metrics(m)
                for sid, m in sorted(
                    by_strategy.items(), key=lambda kv: kv[1]["net_score"], reverse=True
                )
            },
            "round_results": round_results,
        }

    @staticmethod
    def render_markdown(report: dict[str, Any]) -> str:
        s = report["summary"]
        lines = [
            f"# 批量模拟战报：{report['display_name']} (`{report['rule_id']}`)",
            "",
            f"- **总局数**：{report['num_rounds']}（基准种子 `{report['base_seed']}`，轮转座位：`{report['rotate_seats']}`）",
            f"- **初始阵容**：`{', '.join(report['seat_strategies'])}`",
            f"- **耗时**：{report['elapsed_seconds']}s（{report['ms_per_round']} ms/局）",
            (
                f"- **总体表现**：总胡牌 {s['total_wins']} 人次（场均 {s['avg_wins_per_round']} 人次）、"
                f"无胡流局 {s['zero_win_draws']} 局（{s['draw_rate'] * 100:.1f}%）、"
                f"总开杠 {s['total_gangs']} 次、平均回合 {s['avg_turns']}"
            ),
            "",
            "## 策略对比总表（按净分排序）",
            "",
            "| 策略 | 参与局次 | 胡牌率 | 自摸率 | 点炮率 | 杠次 | 花猪 | 总净分 | 场均净分 |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for sid, m in report["by_strategy"].items():
            lines.append(
                f"| `{sid}` | {m['rounds_played']} | {m['win_rate'] * 100:.1f}% | "
                f"{m['zimo_rate'] * 100:.1f}% | {m['deal_in_rate'] * 100:.1f}% | "
                f"{m['gangs']} | {m['flower_pigs']} | {m['net_score']:+d} | {m['avg_score']:+.3f} |"
            )

        lines.extend(
            [
                "",
                "## 座位明细",
                "",
                "| 座位 | 胡牌 | 点炮 | 杠次 | 总净分 | 场均净分 | 单局最高 | 单局最低 |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for seat_str, m in report["by_seat"].items():
            lines.append(
                f"| Seat {seat_str} | {m['wins']} | {m['deal_ins']} | {m['gangs']} | "
                f"{m['net_score']:+d} | {m['avg_score']:+.3f} | "
                f"{m['max_round_delta']:+d} | {m['min_round_delta']:+d} |"
            )
        return "\n".join(lines) + "\n"

    @staticmethod
    def export_reports(
        report: dict[str, Any], output_dir: str | Path, prefix: str | None = None
    ) -> tuple[Path, Path]:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        tag = prefix or f"{report['rule_id']}_n{report['num_rounds']}_s{report['base_seed']}"
        json_path = out / f"{tag}.json"
        md_path = out / f"{tag}.md"
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        md_path.write_text(BatchSimulationRunner.render_markdown(report), encoding="utf-8")
        return json_path, md_path
