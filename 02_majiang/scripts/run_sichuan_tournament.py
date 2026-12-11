#!/usr/bin/env python3
"""Unified Multi-Format Standard Large-Sample Sichuan Blood Battle Tournament Engine.

Strictly implements docs/MULTI_FORMAT_TOURNAMENT_SPEC.md across all 7 modules:
  1. baseline  : 13 models vs fixed heuristic baseline + pure baseline control (shared seeds)
  2. pg23      : PG(2,3) BIBD(13,4,1) 13-table league + dynamic Top 4 Grand Finals (with OT + Top 10 JSONL highlights)
  3. ladder    : 16-player (13 models + 3 baselines) 6-round S/A/B/C Tier Ladder with promotion/relegation
  4. survival  : 13-model 4-round Survival Battle Royale (13 -> 10 -> 8 -> 4 -> Champion)
  5. derby     : Overseas Top 4, Domestic Top 4, 2v2 Mixed Tier 1 & Tier 2, Claude & Gemini Family Derbies
  6. stress    : 1v3 Boss Gauntlet (vs PG(2,3) #1) + 4-Copy Mirror DNA analysis
  7. variants  : Uncapped High-Roller (Top 4 + Big-Fan Challenger), Single-Win Sprint, Bankroll Hanchan Survival

All paired duplicate tables use Duplicate 4-Rotation x 6-Order Balance, disjoint seed ranges,
sandboxed external strategies, controlled multiprocessing (max_workers <= 10), atomic writes,
and per-table resumability.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import platform
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from majiang.analytics.recorder import ReplayRecorder
from majiang.core.engine import GameEngine
from majiang.core.hand_eval import estimate_shanten
from majiang.core.pace import PaceController
from majiang.core.types import SimulationPaceMode
from majiang.players.scripted.registry import default_strategy_registry
from majiang.players.scripted.sandbox import SandboxedStrategyWrapper
from majiang.rules.assembler import RuleAssembler

# Fixed alphabetical 00..12 roster (zero subjective ordering)
MODELS: tuple[str, ...] = (
    "claude_fable_5_2",
    "claude_opus_5_5",
    "claude_sonnet_5_5",
    "ds_flash",
    "ds_v4_pro",
    "gemini_4_carbon",
    "gemini_4_hydrogen",
    "gemini_4_neon",
    "glm_5_3",
    "gpt_6_1_sol",
    "kimi_k3",
    "minimax_m3",
    "qwen_3_8_max",
)

OVERSEAS_SET: frozenset[str] = frozenset(
    {
        "claude_fable_5_2",
        "claude_opus_5_5",
        "claude_sonnet_5_5",
        "gemini_4_carbon",
        "gemini_4_hydrogen",
        "gemini_4_neon",
        "gpt_6_1_sol",
    }
)
DOMESTIC_SET: frozenset[str] = frozenset(
    {
        "ds_flash",
        "ds_v4_pro",
        "glm_5_3",
        "kimi_k3",
        "minimax_m3",
        "qwen_3_8_max",
    }
)
BASELINES: tuple[str, ...] = ("balanced_defensive", "greedy_shanten", "random_valid")
MODEL_SET: frozenset[str] = frozenset(MODELS)

# All 6 directed cyclic relative seating orders for 4 players
PERMS_6: tuple[tuple[int, int, int, int], ...] = (
    (0, 1, 2, 3),
    (0, 1, 3, 2),
    (0, 2, 1, 3),
    (0, 2, 3, 1),
    (0, 3, 1, 2),
    (0, 3, 2, 1),
)

SPECIAL_BIG_FAN_NAMES: frozenset[str] = frozenset(
    {"清一色", "龙七对", "将对", "带幺九", "天胡", "地胡", "金钩钓"}
)

DEFAULT_STD_DIR = REPO_ROOT / "data" / "arena" / "sichuan_v1" / "multi_format_standard"
DEFAULT_FAST_DIR = REPO_ROOT / "data" / "arena" / "sichuan_v1" / "_smoke_fast"
HIGHLIGHTS_DIR_DEFAULT = REPO_ROOT / "data" / "replays" / "arena_finals_highlights"

PRESET_SCALES: dict[str, dict[str, int]] = {
    "standard": {
        "baseline_seeds": 300,
        "pg23_table_seeds": 240,
        "finals_seeds": 600,
        "finals_ot_seeds": 300,
        "ladder_round_seeds": 72,
        "survival_r1_seeds": 24,
        "survival_r2_seeds": 36,
        "survival_r3_seeds": 72,
        "survival_r4_seeds": 300,
        "derby_main_seeds": 300,
        "derby_family_seeds": 240,
        "boss_seeds": 150,
        "mirror_rounds": 200,
        "variant_seeds": 300,
        "bankroll_groups": 120,
        "bankroll_max_rounds": 16,
    },
    "fast": {
        "baseline_seeds": 6,
        "pg23_table_seeds": 6,
        "finals_seeds": 12,
        "finals_ot_seeds": 6,
        "ladder_round_seeds": 6,
        "survival_r1_seeds": 6,
        "survival_r2_seeds": 6,
        "survival_r3_seeds": 6,
        "survival_r4_seeds": 6,
        "derby_main_seeds": 6,
        "derby_family_seeds": 6,
        "boss_seeds": 6,
        "mirror_rounds": 12,
        "variant_seeds": 6,
        "bankroll_groups": 6,
        "bankroll_max_rounds": 16,
    },
}


# ---------------------------------------------------------------------------
# Pure-Python Statistics (CI95, Trimmed Mean, Exact Two-Sided Paired t-Test)
# ---------------------------------------------------------------------------


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for regularized incomplete beta I_x(a, b)."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _reg_inc_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t_stat: float, df: int) -> float:
    """Exact two-sided p-value for Student's t distribution."""
    if df <= 0:
        return 1.0
    if not math.isfinite(t_stat):
        return 0.0
    x = df / (df + t_stat * t_stat)
    p = _reg_inc_beta(0.5 * df, 0.5, x)
    return max(0.0, min(1.0, p))


def sig_stars(p_value: float) -> str:
    if p_value < 0.001:
        return "***"
    if p_value < 0.01:
        return "**"
    if p_value < 0.05:
        return "*"
    return "ns"


def calc_ci95(values: list[float]) -> float:
    n = len(values)
    if n <= 1:
        return 0.0
    mean_v = sum(values) / n
    var = sum((v - mean_v) ** 2 for v in values) / (n - 1)
    return 1.96 * math.sqrt(max(0.0, var) / n)


def calc_trimmed_mean_1pct(values: list[float]) -> float:
    n = len(values)
    if n == 0:
        return 0.0
    if n < 20:
        return sum(values) / n
    s = sorted(values)
    k = max(1, int(n * 0.01))
    trimmed = s[k : n - k]
    return sum(trimmed) / max(1, len(trimmed))


def paired_t_test(xs: list[float], ys: list[float]) -> dict[str, Any]:
    n = min(len(xs), len(ys))
    if n <= 1:
        return {
            "n_seeds": n,
            "mean_diff": 0.0,
            "ci95": 0.0,
            "t_stat": 0.0,
            "p_value": 1.0,
            "sig": "ns",
        }
    diffs = [xs[i] - ys[i] for i in range(n)]
    mean_d = sum(diffs) / n
    var = sum((d - mean_d) ** 2 for d in diffs) / (n - 1)
    se = math.sqrt(max(0.0, var) / n)
    if se <= 1e-12:
        t_stat = 0.0 if abs(mean_d) <= 1e-12 else math.copysign(1e6, mean_d)
        p_val = 1.0 if abs(mean_d) <= 1e-12 else 0.0
    else:
        t_stat = mean_d / se
        p_val = student_t_two_sided_p(t_stat, n - 1)
    return {
        "n_seeds": n,
        "mean_diff": round(mean_d, 4),
        "ci95": round(1.96 * se, 4),
        "t_stat": round(t_stat, 4),
        "p_value": round(p_val, 6),
        "sig": sig_stars(p_val),
    }


# ---------------------------------------------------------------------------
# IO, Strategy ID & Hashing Utilities
# ---------------------------------------------------------------------------


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def short_name(strategy_id: str) -> str:
    return strategy_id.split(":", 1)[1] if strategy_id.startswith("sichuan_v1:") else strategy_id


def full_strategy_id(name: str) -> str:
    if name.startswith("sichuan_v1:"):
        return name
    if name in MODEL_SET:
        return f"sichuan_v1:{name}"
    return name


def compute_strategy_hashes() -> dict[str, str]:
    strat_dir = REPO_ROOT / "strategies" / "sichuan_v1"
    hashes: dict[str, str] = {}
    for p in sorted(strat_dir.glob("*.py")):
        hashes[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    return hashes


def make_slot_keys(resolved_ids: list[str]) -> list[str]:
    return [
        short_name(sid)
        if resolved_ids.count(sid) == 1
        else f"{short_name(sid)}#{idx}"
        for idx, sid in enumerate(resolved_ids)
    ]


# ---------------------------------------------------------------------------
# Worker Initialization & Core Round Simulation Primitives
# ---------------------------------------------------------------------------


def _worker_init() -> None:
    """Warm up shanten LRU cache and discover arena strategies once per worker process."""
    estimate_shanten(
        ["1W", "2W", "3W", "4T", "5T", "6T", "7B", "8B", "9B", "2W", "2W", "5B", "6B"],
        [],
    )
    default_strategy_registry.discover_arena_strategies()


def _empty_slot_acc(strategy_id: str) -> dict[str, Any]:
    return {
        "strategy_id": strategy_id,
        "rounds": 0,
        "total_score": 0,
        "per_seed_means": [],  # list[float], 4-rotation mean per seed
        "wins": 0,
        "zimos": 0,
        "win_turn_sum": 0,
        "win_fan_sum": 0,
        "big_fan_wins": 0,
        "dianpao_losses": 0,
        "dianpao_loss_points": 0,
        "net_gang_score": 0,
        "tui_shui_events": 0,
        "call_transfer_net": 0,
        "cha_hua_zhu": 0,
        "cha_da_jiao_paid": 0,
        "latencies_ms": [],
        "errors": 0,
        "timeouts": 0,
        "tripped_rounds": 0,
    }


def _compute_drama_score(
    settlement: Any, score_ledger: list[dict[str, Any]]
) -> tuple[float, list[str]]:
    reasons: list[str] = []
    max_abs = max((abs(int(v)) for v in settlement.score_deltas.values()), default=0)
    score = float(max_abs)

    has_special = False
    max_fan_seen = 0
    dianpao_groups: dict[tuple[int | None, str | None], int] = {}
    for wr in settlement.win_records:
        tf = int(wr.get("total_fan", 0))
        if tf > max_fan_seen:
            max_fan_seen = tf
        for item in wr.get("items", []):
            if item.get("name") in SPECIAL_BIG_FAN_NAMES:
                has_special = True
                reasons.append(str(item["name"]))
        if wr.get("win_kind") == "dianpao":
            k = (wr.get("from_seat"), wr.get("win_tile"))
            dianpao_groups[k] = dianpao_groups.get(k, 0) + 1
        ct = int(wr.get("call_transfer_amount", 0))
        if ct > 0:
            score += 20.0 + ct
            reasons.append(f"呼叫转移+{ct}")

    if max_fan_seen >= 4:
        score += 25.0
        reasons.append(f"{max_fan_seen}番大牌")
    elif max_fan_seen == 3:
        score += 12.0
        reasons.append("3番")
    if has_special:
        score += 20.0
    if any(cnt >= 2 for cnt in dianpao_groups.values()):
        score += 22.0
        reasons.append("一炮多响")
    if len(settlement.winners) >= 3:
        score += 10.0
        reasons.append("血战三家连胡")
    if max_abs >= 24:
        score += 15.0
        reasons.append(f"单局净胜≥24({max_abs})")

    cdj_total = sum(
        int(tr.get("amount", 0)) for tr in score_ledger if tr.get("reason") == "cha_da_jiao"
    )
    if settlement.is_draw and cdj_total >= 8:
        score += 15.0
        reasons.append(f"流局查大叫逆转({cdj_total})")

    # Deduplicate reasons preserving order
    dedup = list(dict.fromkeys(reasons))
    return round(score, 2), dedup


def _extract_round_metrics_into_acc(
    acc_map: dict[str, dict[str, Any]],
    slot_keys: list[str],
    seat_to_slot: dict[int, int],
    controllers: dict[int, Any],
    engine: GameEngine,
    settlement: Any,
    win_turns_by_seat: dict[int, list[int]],
) -> None:
    for seat in range(4):
        key = slot_keys[seat_to_slot[seat]]
        st = acc_map[key]
        delta = int(settlement.score_deltas[seat])
        st["rounds"] += 1
        st["total_score"] += delta

        ctrl = controllers[seat]
        if isinstance(ctrl, SandboxedStrategyWrapper):
            st["latencies_ms"].extend(ctrl.latencies_ms)
            st["errors"] += ctrl.errors
            st["timeouts"] += ctrl.timeouts
            st["tripped_rounds"] += ctrl.tripped_rounds

    turn_cursors: dict[int, int] = {}
    for wr in settlement.win_records:
        w_seat = int(wr["winner_seat"])
        w_key = slot_keys[seat_to_slot[w_seat]]
        tf = int(wr.get("total_fan", 0))
        st_w = acc_map[w_key]
        st_w["wins"] += 1
        st_w["win_fan_sum"] += tf
        if tf >= 3:
            st_w["big_fan_wins"] += 1
        idx = turn_cursors.get(w_seat, 0)
        turn_cursors[w_seat] = idx + 1
        turns_list = win_turns_by_seat.get(w_seat, [])
        w_turn = turns_list[idx] if idx < len(turns_list) else int(settlement.total_turns)
        st_w["win_turn_sum"] += w_turn
        if wr.get("win_kind") == "zimo":
            st_w["zimos"] += 1
        elif wr.get("from_seat") is not None:
            l_key = slot_keys[seat_to_slot[int(wr["from_seat"])]]
            acc_map[l_key]["dianpao_losses"] += 1

    score_ledger = (
        engine.state.rule_state.get("score_ledger", []) if engine.state is not None else []
    )
    for tr in score_ledger:
        reason = str(tr.get("reason", ""))
        amt = int(tr.get("amount", 0))
        from_k = slot_keys[seat_to_slot[int(tr["from_seat"])]]
        to_k = slot_keys[seat_to_slot[int(tr["to_seat"])]]
        if reason in ("dian_gang", "gua_feng", "xia_yu"):
            acc_map[to_k]["net_gang_score"] += amt
            acc_map[from_k]["net_gang_score"] -= amt
        elif reason == "tui_shui":
            acc_map[from_k]["net_gang_score"] -= amt
            acc_map[to_k]["net_gang_score"] += amt
            acc_map[from_k]["tui_shui_events"] += 1
        elif reason == "call_transfer":
            acc_map[to_k]["call_transfer_net"] += amt
            acc_map[from_k]["call_transfer_net"] -= amt
        elif reason == "cha_da_jiao":
            acc_map[from_k]["cha_da_jiao_paid"] += 1
        elif reason in ("win_dianpao", "win_rob_gang", "win_gang_shang_hua_dianpao"):
            acc_map[from_k]["dianpao_loss_points"] += amt

    for pig_seat in (settlement.exhaustive_draw_info or {}).get("flower_pigs", []):
        acc_map[slot_keys[seat_to_slot[int(pig_seat)]]]["cha_hua_zhu"] += 1


def _worker_duplicate_chunk(task: dict[str, Any]) -> dict[str, Any]:
    """Run a slice of paired seeds with Duplicate 4-Rotation x 6-Order Balance."""
    resolved: list[str] = task["resolved_ids"]
    slot_keys: list[str] = task["slot_keys"]
    base_seed: int = task["base_seed"]
    seed_offsets: list[int] = task["seed_offsets"]
    rule_overrides: dict[str, Any] | None = task.get("rule_overrides")
    collect_highlights: bool = bool(task.get("collect_highlights", False))

    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood", overrides=rule_overrides)

    acc_map = {key: _empty_slot_acc(sid) for key, sid in zip(slot_keys, resolved)}
    highlights: list[dict[str, Any]] = []

    async def _run() -> None:
        for seed_offset in seed_offsets:
            seed = base_seed + seed_offset
            dealer = seed_offset % 4
            perm = PERMS_6[seed_offset % 6]
            seed_bucket = {key: 0 for key in slot_keys}

            for rot in range(4):
                seat_to_slot = {(pos + rot) % 4: perm[pos] for pos in range(4)}
                controllers: dict[int, Any] = {}
                for seat in range(4):
                    slot_i = seat_to_slot[seat]
                    sid = resolved[slot_i]
                    controllers[seat] = default_strategy_registry.create(
                        sid,
                        seat=seat,
                        name=slot_keys[slot_i],
                        seed=seed * 31 + seat,
                    )

                win_turns: dict[int, list[int]] = {}
                engine_ref: list[GameEngine] = []

                def _on_event(evt: Any) -> None:
                    if evt.event_type == "hu" and evt.seat is not None and engine_ref:
                        st = engine_ref[0].state
                        t_idx = st.turn_index if st is not None else 0
                        win_turns.setdefault(int(evt.seat), []).append(int(t_idx))

                engine = GameEngine(
                    rule_set=rule_set,
                    controllers=controllers,
                    pace=PaceController(SimulationPaceMode.FAST),
                    event_listeners=[_on_event],
                )
                engine_ref.append(engine)
                settlement = await engine.run_round(
                    seed=seed,
                    round_id=f"dup_{seed}_r{rot}",
                    dealer_seat=dealer,
                )

                for seat in range(4):
                    key = slot_keys[seat_to_slot[seat]]
                    seed_bucket[key] += int(settlement.score_deltas[seat])

                _extract_round_metrics_into_acc(
                    acc_map, slot_keys, seat_to_slot, controllers, engine, settlement, win_turns
                )

                if collect_highlights:
                    ledger = (
                        engine.state.rule_state.get("score_ledger", [])
                        if engine.state is not None
                        else []
                    )
                    d_score, d_reasons = _compute_drama_score(settlement, ledger)
                    if d_score >= 16.0:
                        highlights.append(
                            {
                                "drama_score": d_score,
                                "reasons": d_reasons,
                                "seed": seed,
                                "seed_offset": seed_offset,
                                "rot": rot,
                                "dealer_seat": dealer,
                                "seat_strategies": [
                                    resolved[seat_to_slot[s]] for s in range(4)
                                ],
                                "seat_names": [
                                    slot_keys[seat_to_slot[s]] for s in range(4)
                                ],
                                "score_deltas": {
                                    str(s): int(settlement.score_deltas[s]) for s in range(4)
                                },
                                "total_turns": int(settlement.total_turns),
                                "win_count": len(settlement.win_records),
                                "is_draw": bool(settlement.is_draw),
                            }
                        )

            for key in slot_keys:
                acc_map[key]["per_seed_means"].append(seed_bucket[key] / 4.0)

    asyncio.run(_run())

    if collect_highlights:
        highlights.sort(key=lambda x: (-x["drama_score"], x["seed"], x["rot"]))
        highlights = highlights[:20]

    return {
        "acc_map": acc_map,
        "highlights": highlights,
        "effective_options": rule_set.options,
    }


def _worker_mirror_chunk(task: dict[str, Any]) -> dict[str, Any]:
    """Run 4-copy mirror rounds [M, M, M, M] on fixed shared seeds (no rotation needed)."""
    sid: str = task["strategy_id"]
    name: str = short_name(sid)
    base_seed: int = task["base_seed"]
    seed_offsets: list[int] = task["seed_offsets"]

    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")

    acc = {
        "strategy_id": sid,
        "model": name,
        "table_rounds": 0,
        "seat_rounds": 0,
        "draw_rounds": 0,
        "wins": 0,
        "zimos": 0,
        "win_turn_sum": 0,
        "win_fan_sum": 0,
        "big_fan_wins": 0,
        "dianpao_losses": 0,
        "dianpao_loss_points": 0,
        "cha_hua_zhu": 0,
        "cha_da_jiao_paid": 0,
        "tui_shui_events": 0,
        "gang_events": 0,
        "total_turns_sum": 0,
        "latencies_ms": [],
        "errors": 0,
        "timeouts": 0,
        "tripped_rounds": 0,
    }

    async def _run() -> None:
        for offset in seed_offsets:
            seed = base_seed + offset
            dealer = offset % 4
            controllers = {
                seat: default_strategy_registry.create(
                    sid,
                    seat=seat,
                    name=f"{name}#{seat}",
                    seed=seed * 31 + seat,
                )
                for seat in range(4)
            }
            win_turns: dict[int, list[int]] = {}
            engine_ref: list[GameEngine] = []

            def _on_event(evt: Any) -> None:
                if evt.event_type == "hu" and evt.seat is not None and engine_ref:
                    st = engine_ref[0].state
                    t_idx = st.turn_index if st is not None else 0
                    win_turns.setdefault(int(evt.seat), []).append(int(t_idx))

            engine = GameEngine(
                rule_set=rule_set,
                controllers=controllers,
                pace=PaceController(SimulationPaceMode.FAST),
                event_listeners=[_on_event],
            )
            engine_ref.append(engine)
            settlement = await engine.run_round(
                seed=seed,
                round_id=f"mirror_{name}_{seed}",
                dealer_seat=dealer,
            )

            acc["table_rounds"] += 1
            acc["seat_rounds"] += 4
            acc["total_turns_sum"] += int(settlement.total_turns)
            if settlement.is_draw:
                acc["draw_rounds"] += 1

            for seat in range(4):
                ctrl = controllers[seat]
                if isinstance(ctrl, SandboxedStrategyWrapper):
                    acc["latencies_ms"].extend(ctrl.latencies_ms)
                    acc["errors"] += ctrl.errors
                    acc["timeouts"] += ctrl.timeouts
                    acc["tripped_rounds"] += ctrl.tripped_rounds

            turn_cursors: dict[int, int] = {}
            for wr in settlement.win_records:
                w_seat = int(wr["winner_seat"])
                tf = int(wr.get("total_fan", 0))
                acc["wins"] += 1
                acc["win_fan_sum"] += tf
                if tf >= 3:
                    acc["big_fan_wins"] += 1
                idx = turn_cursors.get(w_seat, 0)
                turn_cursors[w_seat] = idx + 1
                t_list = win_turns.get(w_seat, [])
                acc["win_turn_sum"] += t_list[idx] if idx < len(t_list) else int(settlement.total_turns)
                if wr.get("win_kind") == "zimo":
                    acc["zimos"] += 1
                elif wr.get("from_seat") is not None:
                    acc["dianpao_losses"] += 1

            ledger = (
                engine.state.rule_state.get("score_ledger", []) if engine.state is not None else []
            )
            acc["gang_events"] += len(settlement.gang_records)
            for tr in ledger:
                reason = str(tr.get("reason", ""))
                amt = int(tr.get("amount", 0))
                if reason == "tui_shui":
                    acc["tui_shui_events"] += 1
                elif reason == "cha_da_jiao":
                    acc["cha_da_jiao_paid"] += 1
                elif reason in ("win_dianpao", "win_rob_gang", "win_gang_shang_hua_dianpao"):
                    acc["dianpao_loss_points"] += amt

            acc["cha_hua_zhu"] += len((settlement.exhaustive_draw_info or {}).get("flower_pigs", []))

    asyncio.run(_run())
    return acc


def _worker_bankroll_chunk(task: dict[str, Any]) -> dict[str, Any]:
    """Run paired duplicate 16-round Bankroll Hanchan Survival groups (4 rotations per group)."""
    resolved: list[str] = task["resolved_ids"]
    slot_keys: list[str] = task["slot_keys"]
    base_seed: int = task["base_seed"]
    group_indices: list[int] = task["group_indices"]
    max_rounds: int = task["max_rounds"]
    initial_points: int = task.get("initial_points", 100)

    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood", overrides={"initial_points": initial_points})

    stats = {
        key: {
            "strategy_id": sid,
            "hanchans": 0,
            "rounds_played": 0,
            "first_places": 0.0,
            "top2_places": 0.0,
            "fourth_places": 0.0,
            "busts": 0,
            "final_chips_sum": 0.0,
            "per_group_chips": [],  # 4-rotation mean final chips per group
            "max_drawdown_sum": 0.0,
            "latencies_ms": [],
            "errors": 0,
            "timeouts": 0,
            "tripped_rounds": 0,
        }
        for key, sid in zip(slot_keys, resolved)
    }
    total_hanchans = 0
    total_rounds = 0
    busted_hanchans = 0

    async def _run() -> None:
        nonlocal total_hanchans, total_rounds, busted_hanchans
        for g_idx in group_indices:
            perm = PERMS_6[g_idx % 6]
            group_base = base_seed + g_idx * max_rounds
            group_chips_bucket = {key: 0.0 for key in slot_keys}

            for rot in range(4):
                seat_to_slot = {(pos + rot) % 4: perm[pos] for pos in range(4)}
                chips = {s: initial_points for s in range(4)}
                peak = {s: initial_points for s in range(4)}
                max_dd = {s: 0 for s in range(4)}
                rounds_in_hanchan = 0
                busted_seats: list[int] = []

                for k in range(max_rounds):
                    seed = group_base + k
                    dealer = k % 4
                    controllers = {
                        seat: default_strategy_registry.create(
                            resolved[seat_to_slot[seat]],
                            seat=seat,
                            name=slot_keys[seat_to_slot[seat]],
                            seed=seed * 31 + seat,
                        )
                        for seat in range(4)
                    }
                    engine = GameEngine(
                        rule_set=rule_set,
                        controllers=controllers,
                        pace=PaceController(SimulationPaceMode.FAST),
                    )
                    settlement = await engine.run_round(
                        seed=seed,
                        round_id=f"hc_g{g_idx}_r{rot}_k{k}",
                        dealer_seat=dealer,
                    )
                    rounds_in_hanchan += 1
                    total_rounds += 1

                    for seat in range(4):
                        key = slot_keys[seat_to_slot[seat]]
                        chips[seat] += int(settlement.score_deltas[seat])
                        if chips[seat] > peak[seat]:
                            peak[seat] = chips[seat]
                        dd = peak[seat] - chips[seat]
                        if dd > max_dd[seat]:
                            max_dd[seat] = dd

                        ctrl = controllers[seat]
                        if isinstance(ctrl, SandboxedStrategyWrapper):
                            stats[key]["latencies_ms"].extend(ctrl.latencies_ms)
                            stats[key]["errors"] += ctrl.errors
                            stats[key]["timeouts"] += ctrl.timeouts
                            stats[key]["tripped_rounds"] += ctrl.tripped_rounds

                    busted_seats = [s for s in range(4) if chips[s] <= 0]
                    if busted_seats:
                        busted_hanchans += 1
                        break

                total_hanchans += 1
                # Compute fractional placement ranks (handles exact chip ties cleanly)
                ordered_vals = sorted(chips.values(), reverse=True)
                for seat in range(4):
                    key = slot_keys[seat_to_slot[seat]]
                    val = chips[seat]
                    # Ranks 0..3 matching val
                    matching_pos = [idx for idx, v in enumerate(ordered_vals) if v == val]
                    n_tie = len(matching_pos)
                    st = stats[key]
                    st["hanchans"] += 1
                    st["rounds_played"] += rounds_in_hanchan
                    st["final_chips_sum"] += val
                    st["max_drawdown_sum"] += max_dd[seat]
                    group_chips_bucket[key] += val
                    if seat in busted_seats:
                        st["busts"] += 1
                    # Fractional shares for 1st (pos 0), top2 (pos 0 or 1), 4th (pos 3)
                    st["first_places"] += sum(1 for p in matching_pos if p == 0) / n_tie
                    st["top2_places"] += sum(1 for p in matching_pos if p <= 1) / n_tie
                    st["fourth_places"] += sum(1 for p in matching_pos if p == 3) / n_tie

            for key in slot_keys:
                stats[key]["per_group_chips"].append(group_chips_bucket[key] / 4.0)

    asyncio.run(_run())
    return {
        "stats": stats,
        "total_hanchans": total_hanchans,
        "total_rounds": total_rounds,
        "busted_hanchans": busted_hanchans,
    }


# ---------------------------------------------------------------------------
# Aggregation & Table Execution Engine
# ---------------------------------------------------------------------------


def _summarize_slot_acc(key: str, st: dict[str, Any]) -> dict[str, Any]:
    n = max(1, st["rounds"])
    seed_means: list[float] = st["per_seed_means"]
    mean_score = (sum(seed_means) / len(seed_means)) if seed_means else (st["total_score"] / n)
    ci95 = calc_ci95(seed_means)
    trimmed = calc_trimmed_mean_1pct(seed_means)
    pos_rate = (
        sum(1 for x in seed_means if x > 0.0) / len(seed_means) if seed_means else 0.0
    )

    lats = sorted(st["latencies_ms"])
    avg_ms = (sum(lats) / len(lats)) if lats else 0.0
    p99_ms = lats[min(len(lats) - 1, int(len(lats) * 0.99))] if lats else 0.0

    wins = st["wins"]
    dp = st["dianpao_losses"]

    return {
        "slot": key,
        "strategy_id": st["strategy_id"],
        "rounds": st["rounds"],
        "num_seeds": len(seed_means),
        "total_score": st["total_score"],
        "avg_score": round(mean_score, 4),
        "ci95": round(ci95, 4),
        "trimmed_mean_1pct": round(trimmed, 4),
        "positive_seed_rate": round(pos_rate, 4),
        "win_rate": round(wins / n, 4),
        "avg_win_turn": round(st["win_turn_sum"] / max(1, wins), 2),
        "zimo_rate": round(st["zimos"] / n, 4),
        "zimo_share": round(st["zimos"] / max(1, wins), 4),
        "dianpao_rate": round(dp / n, 4),
        "avg_dianpao_loss": round(st["dianpao_loss_points"] / max(1, dp), 2),
        "avg_win_fan": round(st["win_fan_sum"] / max(1, wins), 3),
        "big_fan_rate": round(st["big_fan_wins"] / max(1, wins), 4),
        "avg_net_gang": round(st["net_gang_score"] / n, 3),
        "tui_shui_rate": round(st["tui_shui_events"] / n, 4),
        "call_transfer_net": round(st["call_transfer_net"] / n, 4),
        "cha_hua_zhu_rate": round(st["cha_hua_zhu"] / n, 4),
        "cha_da_jiao_rate": round(st["cha_da_jiao_paid"] / n, 4),
        "avg_ms": round(avg_ms, 3),
        "p99_ms": round(p99_ms, 3),
        "errors": st["errors"],
        "timeouts": st["timeouts"],
        "tripped_rounds": st["tripped_rounds"],
        # Keep raw integer/series fields needed for multi-table aggregation & paired t-tests
        "_raw": {
            "wins": wins,
            "zimos": st["zimos"],
            "win_turn_sum": st["win_turn_sum"],
            "win_fan_sum": st["win_fan_sum"],
            "big_fan_wins": st["big_fan_wins"],
            "dianpao_losses": dp,
            "dianpao_loss_points": st["dianpao_loss_points"],
            "net_gang_score": st["net_gang_score"],
            "tui_shui_events": st["tui_shui_events"],
            "call_transfer_net": st["call_transfer_net"],
            "cha_hua_zhu": st["cha_hua_zhu"],
            "cha_da_jiao_paid": st["cha_da_jiao_paid"],
            "lat_count": len(lats),
            "lat_sum": round(sum(lats), 3),
            "per_seed_means": [round(x, 4) for x in seed_means],
        },
    }


def run_duplicate_table(
    pool: ProcessPoolExecutor,
    *,
    table_id: str,
    seats: list[str],
    num_seeds: int,
    base_seed: int,
    cache_path: Path,
    force: bool = False,
    rule_overrides: dict[str, Any] | None = None,
    collect_highlights: bool = False,
    workers: int = 8,
) -> dict[str, Any]:
    """Run (or load cached) a single 4-player table using Duplicate 4-Rotation x 6-Order Balance."""
    if num_seeds % 6 != 0:
        raise ValueError(f"num_seeds ({num_seeds}) must be a multiple of 6 for 6-order balance.")
    if len(seats) != 4:
        raise ValueError(f"Table {table_id} must have exactly 4 seats.")

    if not force and cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                cached.get("complete") is True
                and cached.get("mode") == "duplicate_4rot_6order"
                and cached.get("num_seeds") == num_seeds
                and cached.get("base_seed") == base_seed
                and cached.get("seats_resolved") == [full_strategy_id(s) for s in seats]
                and (not collect_highlights or "highlights" in cached)
            ):
                return cached
        except (json.JSONDecodeError, OSError):
            pass

    t0 = time.perf_counter()
    resolved = [full_strategy_id(s) for s in seats]
    slot_keys = make_slot_keys(resolved)

    # Split seeds evenly across workers to saturate CPU even on single-table stages
    n_chunks = min(max(1, workers), max(1, num_seeds))
    chunk_size = math.ceil(num_seeds / n_chunks)
    tasks: list[dict[str, Any]] = []
    for start in range(0, num_seeds, chunk_size):
        end = min(num_seeds, start + chunk_size)
        tasks.append(
            {
                "resolved_ids": resolved,
                "slot_keys": slot_keys,
                "base_seed": base_seed,
                "seed_offsets": list(range(start, end)),
                "rule_overrides": rule_overrides,
                "collect_highlights": collect_highlights,
            }
        )

    futures = [pool.submit(_worker_duplicate_chunk, t) for t in tasks]
    chunk_results = [f.result() for f in futures]  # preserves deterministic seed chunk order!

    merged = {key: _empty_slot_acc(sid) for key, sid in zip(slot_keys, resolved)}
    all_highlights: list[dict[str, Any]] = []
    effective_options: dict[str, Any] = {}

    for cr in chunk_results:
        effective_options = cr["effective_options"]
        all_highlights.extend(cr["highlights"])
        for key in slot_keys:
            dst = merged[key]
            src = cr["acc_map"][key]
            dst["rounds"] += src["rounds"]
            dst["total_score"] += src["total_score"]
            dst["per_seed_means"].extend(src["per_seed_means"])
            dst["wins"] += src["wins"]
            dst["zimos"] += src["zimos"]
            dst["win_turn_sum"] += src["win_turn_sum"]
            dst["win_fan_sum"] += src["win_fan_sum"]
            dst["big_fan_wins"] += src["big_fan_wins"]
            dst["dianpao_losses"] += src["dianpao_losses"]
            dst["dianpao_loss_points"] += src["dianpao_loss_points"]
            dst["net_gang_score"] += src["net_gang_score"]
            dst["tui_shui_events"] += src["tui_shui_events"]
            dst["call_transfer_net"] += src["call_transfer_net"]
            dst["cha_hua_zhu"] += src["cha_hua_zhu"]
            dst["cha_da_jiao_paid"] += src["cha_da_jiao_paid"]
            dst["latencies_ms"].extend(src["latencies_ms"])
            dst["errors"] += src["errors"]
            dst["timeouts"] += src["timeouts"]
            dst["tripped_rounds"] += src["tripped_rounds"]

    leaderboard = [_summarize_slot_acc(key, merged[key]) for key in slot_keys]
    leaderboard.sort(
        key=lambda r: (
            -r["avg_score"],
            -r["positive_seed_rate"],
            r["dianpao_rate"],
            r["slot"],
        )
    )

    # Pairwise paired t-tests inside this table
    pairwise: dict[str, dict[str, Any]] = {}
    for i, a in enumerate(leaderboard):
        for b in leaderboard[i + 1 :]:
            pair_key = f"{a['slot']}__vs__{b['slot']}"
            pairwise[pair_key] = paired_t_test(
                a["_raw"]["per_seed_means"], b["_raw"]["per_seed_means"]
            )

    if collect_highlights:
        # Deduplicate by (seed, rot), keep top 25 candidates
        seen_sr: set[tuple[int, int]] = set()
        dedup_hl: list[dict[str, Any]] = []
        for h in sorted(all_highlights, key=lambda x: (-x["drama_score"], x["seed"], x["rot"])):
            k = (int(h["seed"]), int(h["rot"]))
            if k not in seen_sr:
                seen_sr.add(k)
                dedup_hl.append(h)
            if len(dedup_hl) >= 25:
                break
        all_highlights = dedup_hl

    result: dict[str, Any] = {
        "complete": True,
        "table_id": table_id,
        "rule_id": "sichuan_blood",
        "rule_overrides": rule_overrides or {},
        "effective_rule_options": effective_options,
        "mode": "duplicate_4rot_6order",
        "seats": [short_name(s) for s in seats],
        "seats_resolved": resolved,
        "num_seeds": num_seeds,
        "total_rounds": num_seeds * 4,
        "base_seed": base_seed,
        "seed_range": [base_seed, base_seed + num_seeds - 1],
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "generated_at": datetime.now(UTC).isoformat(),
        "leaderboard": leaderboard,
        "pairwise_tests": pairwise,
    }
    if collect_highlights:
        result["highlights"] = all_highlights

    atomic_write_json(cache_path, result)
    return result


# ---------------------------------------------------------------------------
# Highlight Replay Exporter (Full Event-Sourced JSONL via ReplayRecorder)
# ---------------------------------------------------------------------------


def export_finals_highlights(
    candidates: list[dict[str, Any]],
    highlights_dir: Path,
    top_k: int = 10,
) -> dict[str, Any]:
    """Replay Top K dramatic Finals rounds through GameEngine + ReplayRecorder."""
    highlights_dir.mkdir(parents=True, exist_ok=True)
    # Remove stale highlight files if any
    for old in highlights_dir.glob("highlight_*.jsonl"):
        old.unlink(missing_ok=True)

    default_strategy_registry.discover_arena_strategies()
    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")

    selected = candidates[:top_k]
    index_entries: list[dict[str, Any]] = []

    async def _replay_one(rank: int, cand: dict[str, Any]) -> dict[str, Any]:
        seed = int(cand["seed"])
        rot = int(cand["rot"])
        dealer = int(cand["dealer_seat"])
        seat_strats: list[str] = list(cand["seat_strategies"])
        seat_names: list[str] = list(cand["seat_names"])

        controllers = {
            seat: default_strategy_registry.create(
                seat_strats[seat],
                seat=seat,
                name=seat_names[seat],
                seed=seed * 31 + seat,
            )
            for seat in range(4)
        }

        fname = f"highlight_{rank:02d}.jsonl"
        out_path = highlights_dir / fname
        recorder = ReplayRecorder(out_path)
        session_id = f"arena_finals_hl_{rank:02d}"
        recorder.write_header(
            {
                "session_id": session_id,
                "rule_id": "sichuan_blood",
                "display_name": rule_set.display_name,
                "rule_options": rule_set.options,
                "seed": seed,
                "dealer_seat": dealer,
                "allow_cheats": False,
                "human_seat": None,
                "arena_highlight": {
                    "rank": rank,
                    "drama_score": cand["drama_score"],
                    "reasons": cand["reasons"],
                    "rotation": rot,
                },
                "seats": [
                    {
                        "seat": seat,
                        "name": seat_names[seat],
                        "kind": "scripted_ai",
                        "preset_id": None,
                        "strategy_id": seat_strats[seat],
                        "llm_profile": "mock_demo",
                        "chat_enabled": False,
                        "persona_id": None,
                        "speech_bank_id": "default",
                    }
                    for seat in range(4)
                ],
            }
        )

        engine = GameEngine(
            rule_set=rule_set,
            controllers=controllers,
            pace=PaceController(SimulationPaceMode.FAST),
            event_listeners=[recorder.append_event],
        )
        settlement = await engine.run_round(
            seed=seed,
            round_id=f"finals_hl_{rank:02d}_s{seed}_r{rot}",
            dealer_seat=dealer,
        )
        recorder.write_settlement(settlement.to_dict())
        recorder.close()

        loaded = ReplayRecorder.load(out_path)
        if loaded["total_events"] < 20 or not loaded["settlements"]:
            raise RuntimeError(
                f"Highlight replay {fname} validation failed: events={loaded['total_events']}"
            )
        return {
            "rank": rank,
            "filename": fname,
            "seed": seed,
            "rot": rot,
            "dealer_seat": dealer,
            "drama_score": cand["drama_score"],
            "reasons": cand["reasons"],
            "seats": seat_names,
            "score_deltas": {str(s): int(settlement.score_deltas[s]) for s in range(4)},
            "total_turns": int(settlement.total_turns),
            "total_events": int(loaded["total_events"]),
            "file_bytes": out_path.stat().st_size,
        }

    async def _run_all() -> None:
        for rank, cand in enumerate(selected, start=1):
            entry = await _replay_one(rank, cand)
            index_entries.append(entry)

    asyncio.run(_run_all())

    index_payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "count": len(index_entries),
        "highlights": index_entries,
    }
    atomic_write_json(highlights_dir / "index.json", index_payload)
    return index_payload


# ---------------------------------------------------------------------------
# Markdown Formatting Helpers
# ---------------------------------------------------------------------------


def format_standard_table_md(title: str, rows: list[dict[str, Any]], extra_col: str | None = None) -> str:
    header = (
        "| 排名 | 策略 | 场均分 (±95%CI) | 1%截尾均分 | 正分Seed率 | 总净分 | 胡牌率(均巡) | 自摸率(占比) | 点炮率(均失) | 均番(≥3番) | 均杠钱 | 呼叫转移 | 花猪/查大叫 | 均/P99ms | 错/超/熔 |"
    )
    sep = "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |"
    if extra_col:
        header = header + f" {extra_col} |"
        sep = sep + " :---: |"
    lines = [f"### {title}", "", header, sep]
    for rank, r in enumerate(rows, start=1):
        line = (
            f"| {rank} | `{r['slot']}` | {r['avg_score']:+.3f} ± {r['ci95']:.3f} | "
            f"{r['trimmed_mean_1pct']:+.3f} | {r['positive_seed_rate']:.1%} | {r['total_score']:+d} | "
            f"{r['win_rate']:.1%} ({r['avg_win_turn']:.1f}) | {r['zimo_rate']:.1%} ({r['zimo_share']:.0%}) | "
            f"{r['dianpao_rate']:.1%} ({r['avg_dianpao_loss']:.1f}) | {r['avg_win_fan']:.2f} ({r['big_fan_rate']:.1%}) | "
            f"{r['avg_net_gang']:+.2f} | {r['call_transfer_net']:+.3f} | "
            f"{r['cha_hua_zhu_rate']:.1%}/{r['cha_da_jiao_rate']:.1%} | "
            f"{r['avg_ms']:.2f}/{r['p99_ms']:.2f} | {r['errors']}/{r['timeouts']}/{r['tripped_rounds']} |"
        )
        if extra_col:
            line += f" {r.get('_extra', '')} |"
        lines.append(line)
    return "\n".join(lines) + "\n"


def aggregate_multi_table_players(
    tables: list[dict[str, Any]],
    *,
    include_only: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate player stats across multiple disjoint duplicate tables with exact 8D radar metrics."""
    agg: dict[str, dict[str, Any]] = {}
    table_points: dict[str, float] = {}

    for tbl in tables:
        lb = tbl["leaderboard"]
        # Table points: 1st=4, 2nd=2, 3rd=1, 4th=0 (split evenly on exact avg_score ties)
        pts_scale = [4.0, 2.0, 1.0, 0.0]
        scores = [r["avg_score"] for r in lb]
        for r in lb:
            s = r["slot"]
            if include_only is not None and s not in include_only:
                continue
            matching = [idx for idx, v in enumerate(scores) if v == r["avg_score"]]
            tp = sum(pts_scale[idx] for idx in matching) / len(matching)
            table_points[s] = table_points.get(s, 0.0) + tp

            raw = r["_raw"]
            if s not in agg:
                agg[s] = {
                    "slot": s,
                    "strategy_id": r["strategy_id"],
                    "tables_played": 0,
                    "rounds": 0,
                    "total_score": 0,
                    "per_seed_means": [],
                    "wins": 0,
                    "zimos": 0,
                    "win_turn_sum": 0,
                    "win_fan_sum": 0,
                    "big_fan_wins": 0,
                    "dianpao_losses": 0,
                    "dianpao_loss_points": 0,
                    "net_gang_score": 0,
                    "tui_shui_events": 0,
                    "call_transfer_net": 0,
                    "cha_hua_zhu": 0,
                    "cha_da_jiao_paid": 0,
                    "lat_count": 0,
                    "lat_sum": 0.0,
                    "p99_ms_max": 0.0,
                    "errors": 0,
                    "timeouts": 0,
                    "tripped_rounds": 0,
                }
            a = agg[s]
            a["tables_played"] += 1
            a["rounds"] += r["rounds"]
            a["total_score"] += r["total_score"]
            a["per_seed_means"].extend(raw["per_seed_means"])
            a["wins"] += raw["wins"]
            a["zimos"] += raw["zimos"]
            a["win_turn_sum"] += raw["win_turn_sum"]
            a["win_fan_sum"] += raw["win_fan_sum"]
            a["big_fan_wins"] += raw["big_fan_wins"]
            a["dianpao_losses"] += raw["dianpao_losses"]
            a["dianpao_loss_points"] += raw["dianpao_loss_points"]
            a["net_gang_score"] += raw["net_gang_score"]
            a["tui_shui_events"] += raw["tui_shui_events"]
            a["call_transfer_net"] += raw["call_transfer_net"]
            a["cha_hua_zhu"] += raw["cha_hua_zhu"]
            a["cha_da_jiao_paid"] += raw["cha_da_jiao_paid"]
            a["lat_count"] += raw["lat_count"]
            a["lat_sum"] += raw["lat_sum"]
            a["p99_ms_max"] = max(a["p99_ms_max"], float(r["p99_ms"]))
            a["errors"] += r["errors"]
            a["timeouts"] += r["timeouts"]
            a["tripped_rounds"] += r["tripped_rounds"]

    rows: list[dict[str, Any]] = []
    for s, a in agg.items():
        n = max(1, a["rounds"])
        sm = a["per_seed_means"]
        mean_score = sum(sm) / len(sm) if sm else (a["total_score"] / n)
        wins = a["wins"]
        dp = a["dianpao_losses"]
        rows.append(
            {
                "slot": s,
                "strategy_id": a["strategy_id"],
                "tables_played": a["tables_played"],
                "table_points": round(table_points.get(s, 0.0), 2),
                "rounds": a["rounds"],
                "num_seeds": len(sm),
                "total_score": a["total_score"],
                "avg_score": round(mean_score, 4),
                "ci95": round(calc_ci95(sm), 4),
                "trimmed_mean_1pct": round(calc_trimmed_mean_1pct(sm), 4),
                "positive_seed_rate": round(
                    sum(1 for x in sm if x > 0.0) / max(1, len(sm)), 4
                ),
                "win_rate": round(wins / n, 4),
                "avg_win_turn": round(a["win_turn_sum"] / max(1, wins), 2),
                "zimo_rate": round(a["zimos"] / n, 4),
                "zimo_share": round(a["zimos"] / max(1, wins), 4),
                "dianpao_rate": round(dp / n, 4),
                "avg_dianpao_loss": round(a["dianpao_loss_points"] / max(1, dp), 2),
                "avg_win_fan": round(a["win_fan_sum"] / max(1, wins), 3),
                "big_fan_rate": round(a["big_fan_wins"] / max(1, wins), 4),
                "avg_net_gang": round(a["net_gang_score"] / n, 3),
                "tui_shui_rate": round(a["tui_shui_events"] / n, 4),
                "call_transfer_net": round(a["call_transfer_net"] / n, 4),
                "cha_hua_zhu_rate": round(a["cha_hua_zhu"] / n, 4),
                "cha_da_jiao_rate": round(a["cha_da_jiao_paid"] / n, 4),
                "avg_ms": round(a["lat_sum"] / max(1, a["lat_count"]), 3),
                "p99_ms": round(a["p99_ms_max"], 3),
                "errors": a["errors"],
                "timeouts": a["timeouts"],
                "tripped_rounds": a["tripped_rounds"],
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Module 1: Baseline Anchor Benchmark
# ---------------------------------------------------------------------------


def run_module_baseline(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    workers: int,
    force: bool,
) -> dict[str, Any]:
    mod_dir = out_root / "01_baseline"
    mod_dir.mkdir(parents=True, exist_ok=True)
    seeds = cfg["baseline_seeds"]
    base_seed = 100000

    model_rows: list[dict[str, Any]] = []
    total_rounds = 0
    for idx, model in enumerate(MODELS):
        res = run_duplicate_table(
            pool,
            table_id=f"baseline_{idx:02d}_{model}",
            seats=[model, "greedy_shanten", "balanced_defensive", "greedy_shanten"],
            num_seeds=seeds,
            base_seed=base_seed,
            cache_path=mod_dir / f"model_{idx:02d}_{model}.json",
            force=force,
            workers=workers,
        )
        total_rounds += res["total_rounds"]
        target = next(r for r in res["leaderboard"] if r["slot"] == model)
        model_rows.append(target)

    control_res = run_duplicate_table(
        pool,
        table_id="baseline_control",
        seats=["greedy_shanten", "balanced_defensive", "greedy_shanten", "balanced_defensive"],
        num_seeds=seeds,
        base_seed=base_seed,
        cache_path=mod_dir / "builtin_control.json",
        force=force,
        workers=workers,
    )
    total_rounds += control_res["total_rounds"]

    model_rows.sort(
        key=lambda r: (-r["avg_score"], -r["positive_seed_rate"], r["dianpao_rate"], r["slot"])
    )

    summary = {
        "module": "01_baseline",
        "complete": True,
        "shared_seed_range": [base_seed, base_seed + seeds - 1],
        "seeds_per_group": seeds,
        "rounds_per_group": seeds * 4,
        "total_rounds": total_rounds,
        "champion": model_rows[0]["slot"],
        "leaderboard": [{k: v for k, v in r.items() if k != "_raw"} for r in model_rows],
        "builtin_control": [
            {k: v for k, v in r.items() if k != "_raw"} for r in control_res["leaderboard"]
        ],
    }
    atomic_write_json(mod_dir / "summary.json", summary)

    md = (
        f"# 模块 1 · 同标尺基准定级赛（{total_rounds:,} 局）\n\n"
        f"- 共享牌山种子：`{base_seed} ~ {base_seed + seeds - 1}`（每组 `{seeds} seeds × 4 换位 = {seeds * 4} 局`，6 阶相对座次平衡）\n"
        f"- 陪练席位：`[目标模型, greedy_shanten, balanced_defensive, greedy_shanten]`\n\n"
        + format_standard_table_md("13 模型基准总榜", summary["leaderboard"])
        + "\n"
        + format_standard_table_md("纯手写内置对照组", summary["builtin_control"])
    )
    atomic_write_text(mod_dir / "summary.md", md)
    print(f"[01_baseline] done: {total_rounds} rounds, #1={summary['champion']} ({model_rows[0]['avg_score']:+.3f})")
    return summary


# ---------------------------------------------------------------------------
# Module 2: PG(2,3) 13-Table Perfect Balanced League + Top 4 Grand Finals
# ---------------------------------------------------------------------------


def run_module_pg23_and_finals(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    workers: int,
    force: bool,
    highlights_dir: Path,
) -> dict[str, Any]:
    mod_dir = out_root / "02_pg23_and_finals"
    mod_dir.mkdir(parents=True, exist_ok=True)
    table_seeds = cfg["pg23_table_seeds"]

    # 2A: 13 PG(2,3) tables
    league_tables: list[dict[str, Any]] = []
    league_rounds = 0
    for t in range(13):
        seats = [MODELS[(t + d) % 13] for d in (0, 1, 3, 9)]
        b_seed = 200000 + t * 240  # strictly matches spec seed segments
        res = run_duplicate_table(
            pool,
            table_id=f"league_L{t:02d}",
            seats=seats,
            num_seeds=table_seeds,
            base_seed=b_seed,
            cache_path=mod_dir / f"league_L{t:02d}.json",
            force=force,
            workers=workers,
        )
        league_tables.append(res)
        league_rounds += res["total_rounds"]

    # Build 13x13 direct H2H matrix (every pair meets in exactly 1 PG(2,3) table!)
    h2h_matrix: dict[str, dict[str, Any]] = {m: {} for m in MODELS}
    for tbl in league_tables:
        by_slot = {r["slot"]: r for r in tbl["leaderboard"]}
        slots = list(by_slot.keys())
        for i, a in enumerate(slots):
            for b in slots[i + 1 :]:
                pa = by_slot[a]["_raw"]["per_seed_means"]
                pb = by_slot[b]["_raw"]["per_seed_means"]
                tt = paired_t_test(pa, pb)
                h2h_matrix[a][b] = {
                    "table_id": tbl["table_id"],
                    "mean_diff": tt["mean_diff"],
                    "ci95": tt["ci95"],
                    "p_value": tt["p_value"],
                    "sig": tt["sig"],
                }
                h2h_matrix[b][a] = {
                    "table_id": tbl["table_id"],
                    "mean_diff": round(-tt["mean_diff"], 4),
                    "ci95": tt["ci95"],
                    "p_value": tt["p_value"],
                    "sig": tt["sig"],
                }

    rows = aggregate_multi_table_players(league_tables)

    # Sort by spec tie-break: avg_score -> table_points -> positive_seed_rate -> lower dianpao
    rows.sort(
        key=lambda r: (
            -r["avg_score"],
            -r["table_points"],
            -r["positive_seed_rate"],
            r["dianpao_rate"],
            r["slot"],
        )
    )
    # Apply adjacent direct H2H tie-break if avg_score and table_points are identical
    for i in range(len(rows) - 1):
        a, b = rows[i], rows[i + 1]
        if a["avg_score"] == b["avg_score"] and a["table_points"] == b["table_points"]:
            h2h = h2h_matrix.get(a["slot"], {}).get(b["slot"], {})
            if float(h2h.get("mean_diff", 0.0)) < 0.0:
                rows[i], rows[i + 1] = b, a

    for r in rows:
        r["_extra"] = f"{r['table_points']:.1f}"

    # Export 8D Radar CSV
    csv_fields = [
        "rank",
        "slot",
        "faction",
        "avg_score",
        "ci95",
        "trimmed_mean_1pct",
        "positive_seed_rate",
        "table_points",
        "total_score",
        "rounds",
        "win_rate",
        "avg_win_turn",
        "zimo_rate",
        "zimo_share",
        "dianpao_rate",
        "avg_dianpao_loss",
        "avg_win_fan",
        "big_fan_rate",
        "avg_net_gang",
        "tui_shui_rate",
        "call_transfer_net",
        "cha_hua_zhu_rate",
        "cha_da_jiao_rate",
        "avg_ms",
        "p99_ms",
        "errors",
        "timeouts",
        "tripped_rounds",
    ]
    csv_path = mod_dir / "radar_8d.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields)
        writer.writeheader()
        for rank, r in enumerate(rows, start=1):
            row_out = {k: r.get(k, "") for k in csv_fields}
            row_out["rank"] = rank
            row_out["faction"] = "overseas" if r["slot"] in OVERSEAS_SET else "domestic"
            writer.writerow(row_out)

    # Adjacent significance list
    adjacent_tests = []
    for i in range(len(rows) - 1):
        a, b = rows[i]["slot"], rows[i + 1]["slot"]
        h = h2h_matrix[a][b]
        adjacent_tests.append(
            {
                "rank_pair": f"#{i + 1} vs #{i + 2}",
                "a": a,
                "b": b,
                "league_avg_diff": round(rows[i]["avg_score"] - rows[i + 1]["avg_score"], 4),
                "direct_h2h_diff": h["mean_diff"],
                "direct_h2h_p": h["p_value"],
                "direct_h2h_sig": h["sig"],
                "table_id": h["table_id"],
            }
        )

    league_summary = {
        "module": "02_pg23_league",
        "complete": True,
        "tables": 13,
        "seeds_per_table": table_seeds,
        "rounds_per_model": table_seeds * 4 * 4,
        "total_rounds": league_rounds,
        "ranking": [r["slot"] for r in rows],
        "top4": [r["slot"] for r in rows[:4]],
        "champion": rows[0]["slot"],
        "leaderboard": [{k: v for k, v in r.items() if k != "_extra"} for r in rows],
        "adjacent_h2h_tests": adjacent_tests,
    }
    atomic_write_json(mod_dir / "league_summary.json", league_summary)
    atomic_write_json(mod_dir / "h2h_matrix.json", h2h_matrix)

    league_md_lines = [
        f"# 模块 2A · PG(2,3) 13 强完美平衡循环联赛（{league_rounds:,} 局）",
        "",
        f"- 赛制：$\text{{BIBD}}(13,4,1)$ 13 桌，每桌 `{table_seeds} seeds × 4 换位 = {table_seeds * 4} 局`，每模型打满 `{table_seeds * 16} 局`",
        f"- 晋级四强总决赛：`{', '.join(league_summary['top4'])}`",
        "",
        format_standard_table_md("13 强官方循环总榜", rows, extra_col="桌积分"),
        "### 邻位直接交锋配对检验（同桌 H2H）",
        "",
        "| 排名对 | 选手 A | 选手 B | 总榜均分差 | 同桌直接交锋差 | p 值 | 显著性 | 交锋桌 |",
        "| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for at in adjacent_tests:
        league_md_lines.append(
            f"| {at['rank_pair']} | `{at['a']}` | `{at['b']}` | {at['league_avg_diff']:+.3f} | "
            f"{at['direct_h2h_diff']:+.3f} | {at['direct_h2h_p']:.4f} | {at['direct_h2h_sig']} | `{at['table_id']}` |"
        )
    atomic_write_text(mod_dir / "league_summary.md", "\n".join(league_md_lines) + "\n")

    # 2B: Grand Finals (Dynamic PG(2,3) Top 4!)
    top4 = league_summary["top4"]
    finals_seeds = cfg["finals_seeds"]
    finals_main = run_duplicate_table(
        pool,
        table_id="grand_finals_main",
        seats=top4,
        num_seeds=finals_seeds,
        base_seed=210000,
        cache_path=mod_dir / "finals_main.json",
        force=force,
        collect_highlights=True,
        workers=workers,
    )

    # Check Overtime Clause: #1 - #2 < 0.15 AND paired t-test p >= 0.05
    lb_f = finals_main["leaderboard"]
    diff_12 = lb_f[0]["avg_score"] - lb_f[1]["avg_score"]
    tt_12 = paired_t_test(lb_f[0]["_raw"]["per_seed_means"], lb_f[1]["_raw"]["per_seed_means"])
    overtime_triggered = (diff_12 < 0.15) and (tt_12["p_value"] >= 0.05)

    finals_ot: dict[str, Any] | None = None
    all_hl_cands = list(finals_main.get("highlights", []))

    if overtime_triggered:
        ot_seeds = cfg["finals_ot_seeds"]
        finals_ot = run_duplicate_table(
            pool,
            table_id="grand_finals_overtime",
            seats=top4,
            num_seeds=ot_seeds,
            base_seed=211000,
            cache_path=mod_dir / "finals_overtime.json",
            force=force,
            collect_highlights=True,
            workers=workers,
        )
        all_hl_cands.extend(finals_ot.get("highlights", []))
        combined_rows = aggregate_multi_table_players([finals_main, finals_ot])
        combined_rows.sort(
            key=lambda r: (-r["avg_score"], -r["positive_seed_rate"], r["dianpao_rate"], r["slot"])
        )
        # Recompute combined pairwise tests from merged seed series
        series_map: dict[str, list[float]] = {m: [] for m in top4}
        for tbl in (finals_main, finals_ot):
            for r in tbl["leaderboard"]:
                series_map[r["slot"]].extend(r["_raw"]["per_seed_means"])
        combined_pairwise: dict[str, Any] = {}
        for i, a in enumerate(combined_rows):
            for b in combined_rows[i + 1 :]:
                combined_pairwise[f"{a['slot']}__vs__{b['slot']}"] = paired_t_test(
                    series_map[a["slot"]], series_map[b["slot"]]
                )
        finals_total_rounds = finals_main["total_rounds"] + finals_ot["total_rounds"]
    else:
        combined_rows = [{k: v for k, v in r.items() if k != "_raw"} for r in lb_f]
        combined_pairwise = finals_main["pairwise_tests"]
        finals_total_rounds = finals_main["total_rounds"]

    # Export Top 10 real highlight replays from Finals
    all_hl_cands.sort(key=lambda x: (-x["drama_score"], x["seed"], x["rot"]))
    seen_hl: set[tuple[int, int]] = set()
    uniq_hl: list[dict[str, Any]] = []
    for c in all_hl_cands:
        k = (int(c["seed"]), int(c["rot"]))
        if k not in seen_hl:
            seen_hl.add(k)
            uniq_hl.append(c)
    hl_index = export_finals_highlights(uniq_hl, highlights_dir, top_k=10)

    finals_summary = {
        "module": "02_grand_finals",
        "complete": True,
        "seats": top4,
        "main_rounds": finals_main["total_rounds"],
        "overtime_triggered": overtime_triggered,
        "overtime_check": {
            "top1": lb_f[0]["slot"],
            "top2": lb_f[1]["slot"],
            "main_avg_diff": round(diff_12, 4),
            "main_p_value": tt_12["p_value"],
        },
        "overtime_rounds": finals_ot["total_rounds"] if finals_ot else 0,
        "total_rounds": finals_total_rounds,
        "champion": combined_rows[0]["slot"],
        "leaderboard": combined_rows,
        "pairwise_tests": combined_pairwise,
        "highlights_dir": str(highlights_dir),
        "highlights_count": hl_index["count"],
    }
    atomic_write_json(mod_dir / "finals.json", finals_summary)

    finals_md_lines = [
        f"# 模块 2B · 四强巅峰总决赛（{finals_total_rounds:,} 局）",
        "",
        f"- 参赛四强（PG(2,3) 实绩晋级）：`{', '.join(top4)}`",
        f"- 常规赛：`{finals_main['total_rounds']:,} 局`；焦灼加赛触发：`{'是 (+' + str(finals_summary['overtime_rounds']) + ' 局)' if overtime_triggered else '否'}`",
        f"- 最终总冠军：**`{finals_summary['champion']}`**",
        "",
        format_standard_table_md("四强总决赛最终成绩", combined_rows),
        "### 四强两两配对 t 检验",
        "",
        "| 对阵 | 均分差 | ±95%CI | t 值 | p 值 | 显著性 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for pk, pv in combined_pairwise.items():
        finals_md_lines.append(
            f"| `{pk.replace('__vs__', ' vs ')}` | {pv['mean_diff']:+.3f} | ±{pv['ci95']:.3f} | "
            f"{pv['t_stat']:+.2f} | {pv['p_value']:.4f} | {pv['sig']} |"
        )
    atomic_write_text(mod_dir / "finals.md", "\n".join(finals_md_lines) + "\n")

    print(
        f"[02_pg23_and_finals] league={league_rounds} (#1={league_summary['champion']}), "
        f"finals={finals_total_rounds} (#1={finals_summary['champion']}, OT={overtime_triggered}), "
        f"highlights={hl_index['count']}"
    )
    return {
        "league": league_summary,
        "finals": finals_summary,
        "total_rounds": league_rounds + finals_total_rounds,
    }


# ---------------------------------------------------------------------------
# Module 3: 16-Player 6-Round S/A/B/C Tier Ladder
# ---------------------------------------------------------------------------


def run_module_tier_ladder(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    pg23_ranking: list[str],
    workers: int,
    force: bool,
) -> dict[str, Any]:
    mod_dir = out_root / "03_tier_ladder"
    mod_dir.mkdir(parents=True, exist_ok=True)

    # 16 players: PG(2,3) 1..13 + 3 built-in baselines
    pool16 = list(pg23_ranking) + list(BASELINES)
    assert len(pool16) == 16

    # Round 1 deterministic snake seeding across S/A/B/C
    tiers: dict[str, list[str]] = {
        "S": [pool16[0], pool16[7], pool16[8], pool16[15]],
        "A": [pool16[1], pool16[6], pool16[9], pool16[14]],
        "B": [pool16[2], pool16[5], pool16[10], pool16[13]],
        "C": [pool16[3], pool16[4], pool16[11], pool16[12]],
    }
    tier_names = ("S", "A", "B", "C")
    round_seeds = cfg["ladder_round_seeds"]

    history_rounds: list[dict[str, Any]] = []
    all_tables: list[dict[str, Any]] = []
    player_trace: dict[str, dict[str, Any]] = {
        p: {
            "slot": p,
            "tier_history": [],
            "round_scores": [],
            "s_tier_rounds": 0,
            "s_tier_scores": [],
            "s_tier_total_score": 0,
            "s_tier_games": 0,
            "final_tier": "C",
            "final_tier_rank": 4,
        }
        for p in pool16
    }

    seed_cursor = 300000
    total_rounds = 0

    for rd in range(1, 7):
        round_results: dict[str, dict[str, Any]] = {}
        for t_name in tier_names:
            seats = tiers[t_name]
            res = run_duplicate_table(
                pool,
                table_id=f"ladder_r{rd}_{t_name}",
                seats=seats,
                num_seeds=round_seeds,
                base_seed=seed_cursor,
                cache_path=mod_dir / f"round_{rd:02d}_tier_{t_name}.json",
                force=force,
                workers=workers,
            )
            seed_cursor += 72  # fixed spec spacing
            round_results[t_name] = res
            all_tables.append(res)
            total_rounds += res["total_rounds"]

            for rank_in_t, row in enumerate(res["leaderboard"], start=1):
                p = row["slot"]
                tr = player_trace[p]
                tr["tier_history"].append(f"{t_name}#{rank_in_t}")
                tr["round_scores"].append(row["avg_score"])
                if t_name == "S":
                    tr["s_tier_rounds"] += 1
                    tr["s_tier_scores"].extend(row["_raw"]["per_seed_means"])
                    tr["s_tier_total_score"] += row["total_score"]
                    tr["s_tier_games"] += row["rounds"]
                if rd == 6:
                    tr["final_tier"] = t_name
                    tr["final_tier_rank"] = rank_in_t

        history_rounds.append(
            {
                "round": rd,
                "tables": {
                    t_name: {
                        "seats": tiers[t_name],
                        "order": [r["slot"] for r in round_results[t_name]["leaderboard"]],
                        "scores": {
                            r["slot"]: r["avg_score"]
                            for r in round_results[t_name]["leaderboard"]
                        },
                    }
                    for t_name in tier_names
                },
            }
        )

        # Promotion / Relegation for next round
        if rd < 6:
            s_ord = [r["slot"] for r in round_results["S"]["leaderboard"]]
            a_ord = [r["slot"] for r in round_results["A"]["leaderboard"]]
            b_ord = [r["slot"] for r in round_results["B"]["leaderboard"]]
            c_ord = [r["slot"] for r in round_results["C"]["leaderboard"]]
            tiers = {
                "S": [s_ord[0], s_ord[1], a_ord[0], a_ord[1]],
                "A": [s_ord[2], s_ord[3], b_ord[0], b_ord[1]],
                "B": [a_ord[2], a_ord[3], c_ord[0], c_ord[1]],
                "C": [b_ord[2], b_ord[3], c_ord[2], c_ord[3]],
            }

    agg_rows = aggregate_multi_table_players(all_tables)
    agg_map = {r["slot"]: r for r in agg_rows}

    tier_order_val = {"S": 0, "A": 1, "B": 2, "C": 3}
    standings: list[dict[str, Any]] = []
    for p in pool16:
        tr = player_trace[p]
        ag = agg_map[p]
        s_avg = (
            round(sum(tr["s_tier_scores"]) / len(tr["s_tier_scores"]), 4)
            if tr["s_tier_scores"]
            else None
        )
        standings.append(
            {
                "slot": p,
                "final_tier": tr["final_tier"],
                "final_tier_rank": tr["final_tier_rank"],
                "s_tier_rounds": tr["s_tier_rounds"],
                "s_tier_avg_score": s_avg,
                "overall_avg_score": ag["avg_score"],
                "overall_ci95": ag["ci95"],
                "overall_win_rate": ag["win_rate"],
                "overall_dianpao_rate": ag["dianpao_rate"],
                "tier_history": tr["tier_history"],
                "errors": ag["errors"],
                "timeouts": ag["timeouts"],
                "tripped_rounds": ag["tripped_rounds"],
            }
        )

    # Final ladder rank: final Round 6 tier -> Round 6 table rank -> S-tier rounds -> overall avg
    standings.sort(
        key=lambda x: (
            tier_order_val[x["final_tier"]],
            x["final_tier_rank"],
            -x["s_tier_rounds"],
            -x["overall_avg_score"],
        )
    )

    summary = {
        "module": "03_tier_ladder",
        "complete": True,
        "participants": 16,
        "num_rounds": 6,
        "tables_per_round": 4,
        "total_rounds": total_rounds,
        "champion": standings[0]["slot"],
        "s_tier_finalists": [x["slot"] for x in standings if x["final_tier"] == "S"],
        "standings": standings,
        "round_history": history_rounds,
    }
    atomic_write_json(mod_dir / "ladder_summary.json", summary)

    lines = [
        f"# 模块 3 · 16 席 6 轮天梯升降级联赛（{total_rounds:,} 局）",
        "",
        f"- 最终 S 桌冠军：**`{summary['champion']}`**；终盘 S 桌四强：`{', '.join(summary['s_tier_finalists'])}`",
        "",
        "| 终盘排位 | 选手 | 终盘段位 | S桌轮数 | S桌均分 | 全程均分 (±CI95) | 胡牌/点炮 | 6轮升降轨迹 |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for rank, x in enumerate(standings, start=1):
        s_str = f"{x['s_tier_avg_score']:+.3f}" if x["s_tier_avg_score"] is not None else "—"
        lines.append(
            f"| {rank} | `{x['slot']}` | {x['final_tier']}#{x['final_tier_rank']} | "
            f"{x['s_tier_rounds']}/6 | {s_str} | {x['overall_avg_score']:+.3f} ± {x['overall_ci95']:.3f} | "
            f"{x['overall_win_rate']:.1%}/{x['overall_dianpao_rate']:.1%} | {' → '.join(x['tier_history'])} |"
        )
    atomic_write_text(mod_dir / "ladder_summary.md", "\n".join(lines) + "\n")
    print(f"[03_tier_ladder] done: {total_rounds} rounds, champion={summary['champion']}")
    return summary


# ---------------------------------------------------------------------------
# Module 4: 13-Model Survival Battle Royale (13 -> 10 -> 8 -> 4 -> Champion)
# ---------------------------------------------------------------------------


def run_module_survival(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    workers: int,
    force: bool,
) -> dict[str, Any]:
    mod_dir = out_root / "04_survival_royale"
    mod_dir.mkdir(parents=True, exist_ok=True)
    total_rounds = 0

    # Round 1: 13 -> 10 via PG(2,3) 13 tables
    r1_tables: list[dict[str, Any]] = []
    r1_seeds = cfg["survival_r1_seeds"]
    for t in range(13):
        seats = [MODELS[(t + d) % 13] for d in (0, 1, 3, 9)]
        res = run_duplicate_table(
            pool,
            table_id=f"surv_r1_T{t:02d}",
            seats=seats,
            num_seeds=r1_seeds,
            base_seed=400000 + t * 24,
            cache_path=mod_dir / f"r1_T{t:02d}.json",
            force=force,
            workers=workers,
        )
        r1_tables.append(res)
        total_rounds += res["total_rounds"]

    r1_rows = aggregate_multi_table_players(r1_tables)
    r1_rows.sort(
        key=lambda r: (-r["avg_score"], -r["table_points"], -r["positive_seed_rate"], r["dianpao_rate"], r["slot"])
    )
    r1_survivors = [r["slot"] for r in r1_rows[:10]]
    r1_eliminated = [r["slot"] for r in r1_rows[10:]]

    # Round 2: 10 -> 8 via 10 cyclic tables (k, k+1, k+3, k+6) mod 10
    r2_tables: list[dict[str, Any]] = []
    r2_seeds = cfg["survival_r2_seeds"]
    for k in range(10):
        seats = [r1_survivors[(k + d) % 10] for d in (0, 1, 3, 6)]
        res = run_duplicate_table(
            pool,
            table_id=f"surv_r2_T{k:02d}",
            seats=seats,
            num_seeds=r2_seeds,
            base_seed=400312 + k * 36,
            cache_path=mod_dir / f"r2_T{k:02d}.json",
            force=force,
            workers=workers,
        )
        r2_tables.append(res)
        total_rounds += res["total_rounds"]

    r2_rows = aggregate_multi_table_players(r2_tables)
    r2_rows.sort(
        key=lambda r: (-r["avg_score"], -r["table_points"], -r["positive_seed_rate"], r["dianpao_rate"], r["slot"])
    )
    r2_survivors = [r["slot"] for r in r2_rows[:8]]
    r2_eliminated = [r["slot"] for r in r2_rows[8:]]

    # Round 3: 8 -> 4 via 4 balanced tables
    r3_designs = [(0, 3, 4, 7), (1, 2, 5, 6), (0, 2, 5, 7), (1, 3, 4, 6)]
    r3_tables: list[dict[str, Any]] = []
    r3_seeds = cfg["survival_r3_seeds"]
    for idx, design in enumerate(r3_designs):
        seats = [r2_survivors[i] for i in design]
        res = run_duplicate_table(
            pool,
            table_id=f"surv_r3_T{idx:02d}",
            seats=seats,
            num_seeds=r3_seeds,
            base_seed=400672 + idx * 72,
            cache_path=mod_dir / f"r3_T{idx:02d}.json",
            force=force,
            workers=workers,
        )
        r3_tables.append(res)
        total_rounds += res["total_rounds"]

    r3_rows = aggregate_multi_table_players(r3_tables)
    r3_rows.sort(
        key=lambda r: (-r["avg_score"], -r["table_points"], -r["positive_seed_rate"], r["dianpao_rate"], r["slot"])
    )
    r3_survivors = [r["slot"] for r in r3_rows[:4]]
    r3_eliminated = [r["slot"] for r in r3_rows[4:]]

    # Round 4: 4-player Survival Finals
    r4_seeds = cfg["survival_r4_seeds"]
    r4_res = run_duplicate_table(
        pool,
        table_id="surv_r4_finals",
        seats=r3_survivors,
        num_seeds=r4_seeds,
        base_seed=400960,
        cache_path=mod_dir / "r4_finals.json",
        force=force,
        workers=workers,
    )
    total_rounds += r4_res["total_rounds"]
    r4_rows = [{k: v for k, v in r.items() if k != "_raw"} for r in r4_res["leaderboard"]]

    summary = {
        "module": "04_survival_royale",
        "complete": True,
        "total_rounds": total_rounds,
        "champion": r4_rows[0]["slot"],
        "rounds": {
            "round_1_13_to_10": {
                "total_rounds": sum(t["total_rounds"] for t in r1_tables),
                "survivors": r1_survivors,
                "eliminated": r1_eliminated,
                "leaderboard": r1_rows,
            },
            "round_2_10_to_8": {
                "total_rounds": sum(t["total_rounds"] for t in r2_tables),
                "survivors": r2_survivors,
                "eliminated": r2_eliminated,
                "leaderboard": r2_rows,
            },
            "round_3_8_to_4": {
                "total_rounds": sum(t["total_rounds"] for t in r3_tables),
                "survivors": r3_survivors,
                "eliminated": r3_eliminated,
                "leaderboard": r3_rows,
            },
            "round_4_finals": {
                "total_rounds": r4_res["total_rounds"],
                "champion": r4_rows[0]["slot"],
                "leaderboard": r4_rows,
                "pairwise_tests": r4_res["pairwise_tests"],
            },
        },
    }
    atomic_write_json(mod_dir / "survival_summary.json", summary)

    md = "\n".join(
        [
            f"# 模块 4 · 13 强末位淘汰大逃杀（{total_rounds:,} 局）",
            "",
            f"- 生存总冠军：**`{summary['champion']}`**",
            f"- R1（13→10）淘汰：`{', '.join(r1_eliminated)}`",
            f"- R2（10→8）淘汰：`{', '.join(r2_eliminated)}`",
            f"- R3（8→4）淘汰：`{', '.join(r3_eliminated)}`",
            "",
            format_standard_table_md("R4 · 四强生存总决赛", r4_rows),
            format_standard_table_md("R3 · 八进四半决赛", r3_rows),
            format_standard_table_md("R2 · 十进八淘汰赛", r2_rows),
            format_standard_table_md("R1 · 十三进十初赛", r1_rows),
        ]
    )
    atomic_write_text(mod_dir / "survival_summary.md", md)
    print(f"[04_survival_royale] done: {total_rounds} rounds, champion={summary['champion']}")
    return summary


# ---------------------------------------------------------------------------
# Module 5: Faction & Family Derbies
# ---------------------------------------------------------------------------


def run_module_derby(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    pg23_ranking: list[str],
    workers: int,
    force: bool,
) -> dict[str, Any]:
    mod_dir = out_root / "05_faction_derby"
    mod_dir.mkdir(parents=True, exist_ok=True)

    overseas_top4 = [m for m in pg23_ranking if m in OVERSEAS_SET][:4]
    domestic_top4 = [m for m in pg23_ranking if m in DOMESTIC_SET][:4]

    specs = [
        ("5A_overseas_top4", overseas_top4, 500000, cfg["derby_main_seeds"]),
        ("5B_domestic_top4", domestic_top4, 500300, cfg["derby_main_seeds"]),
        (
            "5C_mixed_2v2_tier1",
            [overseas_top4[0], overseas_top4[1], domestic_top4[0], domestic_top4[1]],
            500600,
            cfg["derby_main_seeds"],
        ),
        (
            "5D_mixed_2v2_tier2",
            [overseas_top4[2], overseas_top4[3], domestic_top4[2], domestic_top4[3]],
            500900,
            cfg["derby_main_seeds"],
        ),
        (
            "5E_claude_family",
            ["claude_fable_5_2", "claude_opus_5_5", "claude_sonnet_5_5", "balanced_defensive"],
            501200,
            cfg["derby_family_seeds"],
        ),
        (
            "5F_gemini_family",
            ["gemini_4_carbon", "gemini_4_neon", "gemini_4_hydrogen", "balanced_defensive"],
            501440,
            cfg["derby_family_seeds"],
        ),
    ]

    results: dict[str, dict[str, Any]] = {}
    total_rounds = 0
    for tid, seats, b_seed, n_seeds in specs:
        res = run_duplicate_table(
            pool,
            table_id=tid,
            seats=seats,
            num_seeds=n_seeds,
            base_seed=b_seed,
            cache_path=mod_dir / f"{tid}.json",
            force=force,
            workers=workers,
        )
        results[tid] = res
        total_rounds += res["total_rounds"]

    # Compute Overseas vs Domestic 2v2 combined faction delta (per-seed team sum diff)
    ov_series: list[float] = []
    dm_series: list[float] = []
    ov_total_pts = 0
    dm_total_pts = 0
    for tid in ("5C_mixed_2v2_tier1", "5D_mixed_2v2_tier2"):
        tbl = results[tid]
        n_s = tbl["num_seeds"]
        ov_rows = [r for r in tbl["leaderboard"] if r["slot"] in OVERSEAS_SET]
        dm_rows = [r for r in tbl["leaderboard"] if r["slot"] in DOMESTIC_SET]
        ov_total_pts += sum(r["total_score"] for r in ov_rows)
        dm_total_pts += sum(r["total_score"] for r in dm_rows)
        for i in range(n_s):
            ov_series.append(sum(r["_raw"]["per_seed_means"][i] for r in ov_rows))
            dm_series.append(sum(r["_raw"]["per_seed_means"][i] for r in dm_rows))

    faction_test = paired_t_test(ov_series, dm_series)
    faction_winner = "overseas" if ov_total_pts >= dm_total_pts else "domestic"

    summary = {
        "module": "05_faction_derby",
        "complete": True,
        "total_rounds": total_rounds,
        "overseas_top4": overseas_top4,
        "domestic_top4": domestic_top4,
        "overseas_champion": results["5A_overseas_top4"]["leaderboard"][0]["slot"],
        "domestic_champion": results["5B_domestic_top4"]["leaderboard"][0]["slot"],
        "mixed_tier1_mvp": results["5C_mixed_2v2_tier1"]["leaderboard"][0]["slot"],
        "mixed_tier2_mvp": results["5D_mixed_2v2_tier2"]["leaderboard"][0]["slot"],
        "claude_family_winner": results["5E_claude_family"]["leaderboard"][0]["slot"],
        "gemini_family_winner": results["5F_gemini_family"]["leaderboard"][0]["slot"],
        "faction_2v2_battle": {
            "winner": faction_winner,
            "overseas_total_score": ov_total_pts,
            "domestic_total_score": dm_total_pts,
            "paired_test_overseas_minus_domestic": faction_test,
        },
        "tables": {
            tid: {
                "seats": r["seats"],
                "total_rounds": r["total_rounds"],
                "leaderboard": [{k: v for k, v in row.items() if k != "_raw"} for row in r["leaderboard"]],
                "pairwise_tests": r["pairwise_tests"],
            }
            for tid, r in results.items()
        },
    }
    atomic_write_json(mod_dir / "derby_summary.json", summary)

    md_parts = [
        f"# 模块 5 · 阵营对抗与同门德比专题杯（{total_rounds:,} 局）",
        "",
        f"- 海外冠军：**`{summary['overseas_champion']}`** | 国产冠军：**`{summary['domestic_champion']}`**",
        f"- 中外 2v2 混桌总阵营对抗：海外 `{ov_total_pts:+d}` vs 国产 `{dm_total_pts:+d}`（均差 `{faction_test['mean_diff']:+.3f}` / 局，`p={faction_test['p_value']:.4f}` `{faction_test['sig']}`，胜方：**{faction_winner}**）",
        f"- 同门内战冠军：Claude 家族 **`{summary['claude_family_winner']}`** | Gemini 家族 **`{summary['gemini_family_winner']}`**",
        "",
    ]
    for tid, label in [
        ("5A_overseas_top4", "5A · 海外四强内战"),
        ("5B_domestic_top4", "5B · 国产四强内战"),
        ("5C_mixed_2v2_tier1", "5C · 中外 2v2 巅峰对抗（一队）"),
        ("5D_mixed_2v2_tier2", "5D · 中外 2v2 次强对抗（二队）"),
        ("5E_claude_family", "5E · Claude 同门内战"),
        ("5F_gemini_family", "5F · Gemini 同门内战"),
    ]:
        md_parts.append(format_standard_table_md(label, summary["tables"][tid]["leaderboard"]))
    atomic_write_text(mod_dir / "derby_summary.md", "\n".join(md_parts))
    print(f"[05_faction_derby] done: {total_rounds} rounds, 2v2={faction_winner} ({ov_total_pts:+d} vs {dm_total_pts:+d})")
    return summary


# ---------------------------------------------------------------------------
# Module 6: 1v3 Boss Gauntlet + 4-Copy Mirror DNA
# ---------------------------------------------------------------------------


def run_module_stress_and_mirror(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    boss_model: str,
    workers: int,
    force: bool,
) -> dict[str, Any]:
    mod_dir = out_root / "06_stress_and_mirror"
    mod_dir.mkdir(parents=True, exist_ok=True)

    # 6A: 1v3 Boss Gauntlet
    boss_seeds = cfg["boss_seeds"]
    boss_rows: list[dict[str, Any]] = []
    boss_total_rounds = 0
    challengers = [m for m in MODELS if m != boss_model]
    for idx, ch in enumerate(challengers):
        res = run_duplicate_table(
            pool,
            table_id=f"boss_vs_{ch}",
            seats=[ch, boss_model, boss_model, boss_model],
            num_seeds=boss_seeds,
            base_seed=600000,
            cache_path=mod_dir / f"boss_{idx:02d}_{ch}.json",
            force=force,
            workers=workers,
        )
        boss_total_rounds += res["total_rounds"]
        target = next(r for r in res["leaderboard"] if r["slot"] == ch)
        boss_rows.append({k: v for k, v in target.items() if k != "_raw"})

    boss_rows.sort(
        key=lambda r: (-r["avg_score"], -r["positive_seed_rate"], r["dianpao_rate"], r["slot"])
    )
    boss_summary = {
        "module": "06A_boss_gauntlet",
        "complete": True,
        "boss_model": boss_model,
        "shared_seed_range": [600000, 600000 + boss_seeds - 1],
        "rounds_per_challenger": boss_seeds * 4,
        "total_rounds": boss_total_rounds,
        "top_slayer": boss_rows[0]["slot"],
        "leaderboard": boss_rows,
    }
    atomic_write_json(mod_dir / "boss_gauntlet.json", boss_summary)

    # 6B: 4-Copy Mirror DNA
    mirror_rounds = cfg["mirror_rounds"]
    mirror_rows: list[dict[str, Any]] = []
    mirror_total_rounds = 0
    for idx, model in enumerate(MODELS):
        cache_p = mod_dir / f"mirror_{idx:02d}_{model}.json"
        cached_ok = None
        if not force and cache_p.exists():
            try:
                c = json.loads(cache_p.read_text(encoding="utf-8"))
                if (
                    c.get("complete") is True
                    and c.get("table_rounds") == mirror_rounds
                    and c.get("model") == model
                ):
                    cached_ok = c
            except (json.JSONDecodeError, OSError):
                pass

        if cached_ok is not None:
            mirror_rows.append(cached_ok)
            mirror_total_rounds += int(cached_ok["table_rounds"])
            continue

        sid = full_strategy_id(model)
        n_chunks = min(max(1, workers), max(1, mirror_rounds // 4))
        c_size = math.ceil(mirror_rounds / n_chunks)
        tasks = [
            {
                "strategy_id": sid,
                "base_seed": 610000,
                "seed_offsets": list(range(s, min(mirror_rounds, s + c_size))),
            }
            for s in range(0, mirror_rounds, c_size)
        ]
        parts = [f.result() for f in [pool.submit(_worker_mirror_chunk, t) for t in tasks]]

        tr = sum(p["table_rounds"] for p in parts)
        sr = sum(p["seat_rounds"] for p in parts)
        dr = sum(p["draw_rounds"] for p in parts)
        wins = sum(p["wins"] for p in parts)
        zimos = sum(p["zimos"] for p in parts)
        dp = sum(p["dianpao_losses"] for p in parts)
        lats = sorted(x for p in parts for x in p["latencies_ms"])
        avg_ms = (sum(lats) / len(lats)) if lats else 0.0
        p99_ms = lats[min(len(lats) - 1, int(len(lats) * 0.99))] if lats else 0.0

        row = {
            "complete": True,
            "model": model,
            "strategy_id": sid,
            "table_rounds": tr,
            "seat_rounds": sr,
            "draw_rate": round(dr / max(1, tr), 4),
            "avg_round_turns": round(sum(p["total_turns_sum"] for p in parts) / max(1, tr), 2),
            "win_rate": round(wins / max(1, sr), 4),
            "avg_win_turn": round(sum(p["win_turn_sum"] for p in parts) / max(1, wins), 2),
            "zimo_rate": round(zimos / max(1, sr), 4),
            "zimo_share": round(zimos / max(1, wins), 4),
            "dianpao_rate": round(dp / max(1, sr), 4),
            "avg_dianpao_loss": round(sum(p["dianpao_loss_points"] for p in parts) / max(1, dp), 2),
            "avg_win_fan": round(sum(p["win_fan_sum"] for p in parts) / max(1, wins), 3),
            "big_fan_rate": round(sum(p["big_fan_wins"] for p in parts) / max(1, wins), 4),
            "avg_gangs_per_round": round(sum(p["gang_events"] for p in parts) / max(1, tr), 3),
            "cha_hua_zhu_rate": round(sum(p["cha_hua_zhu"] for p in parts) / max(1, sr), 4),
            "cha_da_jiao_rate": round(sum(p["cha_da_jiao_paid"] for p in parts) / max(1, sr), 4),
            "avg_ms": round(avg_ms, 3),
            "p99_ms": round(p99_ms, 3),
            "errors": sum(p["errors"] for p in parts),
            "timeouts": sum(p["timeouts"] for p in parts),
            "tripped_rounds": sum(p["tripped_rounds"] for p in parts),
        }
        atomic_write_json(cache_p, row)
        mirror_rows.append(row)
        mirror_total_rounds += tr

    mirror_rows.sort(key=lambda r: (-r["win_rate"], r["avg_win_turn"]))
    mirror_summary = {
        "module": "06B_mirror_dna",
        "complete": True,
        "shared_seed_range": [610000, 610000 + mirror_rounds - 1],
        "rounds_per_model": mirror_rounds,
        "total_rounds": mirror_total_rounds,
        "dna_profiles": mirror_rows,
    }
    atomic_write_json(mod_dir / "mirror_dna.json", mirror_summary)

    md_lines = [
        f"# 模块 6 · 1v3 魔王围剿战 + 4 副本镜像基因解剖（{boss_total_rounds + mirror_total_rounds:,} 局）",
        "",
        f"## 6A · 1v3 魔王围剿战（大魔王：`{boss_model}`，每挑战者 `{boss_seeds * 4} 局`）",
        "",
        format_standard_table_md(f"屠龙榜（挑战 3×{boss_model}）", boss_rows),
        f"## 6B · 4 副本镜像基因解剖（每模型 `[M,M,M,M]` 共 `{mirror_rounds} 局`）",
        "",
        "| 模型 | 席位胡牌率 | 均胡牌巡数 | 流局率 | 自摸占比 | 点炮率(均失) | 均番(≥3番) | 局均杠数 | 花猪/查大叫 | 均/P99ms | 错/超/熔 |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in mirror_rows:
        md_lines.append(
            f"| `{r['model']}` | {r['win_rate']:.1%} | {r['avg_win_turn']:.1f} | {r['draw_rate']:.1%} | "
            f"{r['zimo_share']:.1%} | {r['dianpao_rate']:.1%} ({r['avg_dianpao_loss']:.1f}) | "
            f"{r['avg_win_fan']:.2f} ({r['big_fan_rate']:.1%}) | {r['avg_gangs_per_round']:.2f} | "
            f"{r['cha_hua_zhu_rate']:.1%}/{r['cha_da_jiao_rate']:.1%} | "
            f"{r['avg_ms']:.2f}/{r['p99_ms']:.2f} | {r['errors']}/{r['timeouts']}/{r['tripped_rounds']} |"
        )
    atomic_write_text(mod_dir / "stress_summary.md", "\n".join(md_lines) + "\n")
    print(
        f"[06_stress_and_mirror] done: boss={boss_total_rounds} (top_slayer={boss_summary['top_slayer']} vs {boss_model}), "
        f"mirror={mirror_total_rounds}"
    )
    return {
        "boss_gauntlet": boss_summary,
        "mirror_dna": mirror_summary,
        "total_rounds": boss_total_rounds + mirror_total_rounds,
    }


# ---------------------------------------------------------------------------
# Module 7: Rule-Shift Variants + Bankroll Hanchan Survival
# ---------------------------------------------------------------------------


def run_bankroll_hanchan(
    pool: ProcessPoolExecutor,
    *,
    seats: list[str],
    num_groups: int,
    base_seed: int,
    max_rounds: int,
    cache_path: Path,
    workers: int,
    force: bool,
) -> dict[str, Any]:
    if not force and cache_path.exists():
        try:
            c = json.loads(cache_path.read_text(encoding="utf-8"))
            if (
                c.get("complete") is True
                and c.get("num_groups") == num_groups
                and c.get("seats") == [short_name(s) for s in seats]
            ):
                return c
        except (json.JSONDecodeError, OSError):
            pass

    t0 = time.perf_counter()
    resolved = [full_strategy_id(s) for s in seats]
    slot_keys = make_slot_keys(resolved)

    n_chunks = min(max(1, workers), max(1, num_groups))
    c_size = math.ceil(num_groups / n_chunks)
    tasks = [
        {
            "resolved_ids": resolved,
            "slot_keys": slot_keys,
            "base_seed": base_seed,
            "group_indices": list(range(s, min(num_groups, s + c_size))),
            "max_rounds": max_rounds,
            "initial_points": 100,
        }
        for s in range(0, num_groups, c_size)
    ]
    parts = [f.result() for f in [pool.submit(_worker_bankroll_chunk, t) for t in tasks]]

    total_hanchans = sum(p["total_hanchans"] for p in parts)
    total_rounds = sum(p["total_rounds"] for p in parts)
    busted_hanchans = sum(p["busted_hanchans"] for p in parts)

    leaderboard: list[dict[str, Any]] = []
    for key, sid in zip(slot_keys, resolved):
        h = sum(p["stats"][key]["hanchans"] for p in parts)
        n_h = max(1, h)
        g_chips = [x for p in parts for x in p["stats"][key]["per_group_chips"]]
        lats = sorted(x for p in parts for x in p["stats"][key]["latencies_ms"])
        avg_ms = (sum(lats) / len(lats)) if lats else 0.0
        p99_ms = lats[min(len(lats) - 1, int(len(lats) * 0.99))] if lats else 0.0

        avg_chips = sum(p["stats"][key]["final_chips_sum"] for p in parts) / n_h
        leaderboard.append(
            {
                "slot": key,
                "strategy_id": sid,
                "hanchans": h,
                "first_rate": round(sum(p["stats"][key]["first_places"] for p in parts) / n_h, 4),
                "top2_rate": round(sum(p["stats"][key]["top2_places"] for p in parts) / n_h, 4),
                "fourth_rate": round(sum(p["stats"][key]["fourth_places"] for p in parts) / n_h, 4),
                "bust_rate": round(sum(p["stats"][key]["busts"] for p in parts) / n_h, 4),
                "avg_final_chips": round(avg_chips, 2),
                "chips_ci95": round(calc_ci95(g_chips), 2),
                "avg_net_chips": round(avg_chips - 100.0, 2),
                "avg_max_drawdown": round(
                    sum(p["stats"][key]["max_drawdown_sum"] for p in parts) / n_h, 2
                ),
                "avg_ms": round(avg_ms, 3),
                "p99_ms": round(p99_ms, 3),
                "errors": sum(p["stats"][key]["errors"] for p in parts),
                "timeouts": sum(p["stats"][key]["timeouts"] for p in parts),
                "tripped_rounds": sum(p["stats"][key]["tripped_rounds"] for p in parts),
            }
        )

    leaderboard.sort(key=lambda r: (-r["first_rate"], -r["avg_final_chips"], r["fourth_rate"]))
    res = {
        "complete": True,
        "module": "07C_bankroll_hanchan",
        "seats": [short_name(s) for s in seats],
        "initial_points": 100,
        "max_rounds_per_hanchan": max_rounds,
        "num_groups": num_groups,
        "total_hanchans": total_hanchans,
        "busted_hanchans": busted_hanchans,
        "bust_hanchan_rate": round(busted_hanchans / max(1, total_hanchans), 4),
        "total_rounds": total_rounds,
        "base_seed": base_seed,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "champion": leaderboard[0]["slot"],
        "leaderboard": leaderboard,
    }
    atomic_write_json(cache_path, res)
    return res


def run_module_variants(
    pool: ProcessPoolExecutor,
    out_root: Path,
    cfg: dict[str, int],
    pg23_ranking: list[str],
    workers: int,
    force: bool,
) -> dict[str, Any]:
    mod_dir = out_root / "07_variants_and_bankroll"
    mod_dir.mkdir(parents=True, exist_ok=True)

    top4 = list(pg23_ranking[:4])
    challenger = "gemini_4_carbon" if "gemini_4_carbon" not in top4 else pg23_ranking[4]
    challenger_seats = [top4[0], top4[1], top4[2], challenger]

    uncapped_overrides = {
        "max_fan": 0,
        "dian_gang_points": 4,
        "gua_feng_points": 2,
        "xia_yu_points": 4,
    }
    single_win_overrides = {"blood_battle_mode": "single_win"}

    v_seeds = cfg["variant_seeds"]
    uncapped_top4 = run_duplicate_table(
        pool,
        table_id="7A_uncapped_top4",
        seats=top4,
        num_seeds=v_seeds,
        base_seed=700000,
        cache_path=mod_dir / "uncapped.json",
        force=force,
        rule_overrides=uncapped_overrides,
        workers=workers,
    )
    uncapped_challenger = run_duplicate_table(
        pool,
        table_id="7A_uncapped_challenger",
        seats=challenger_seats,
        num_seeds=v_seeds,
        base_seed=700300,
        cache_path=mod_dir / "uncapped_challenger.json",
        force=force,
        rule_overrides=uncapped_overrides,
        workers=workers,
    )
    single_win = run_duplicate_table(
        pool,
        table_id="7B_single_win_top4",
        seats=top4,
        num_seeds=v_seeds,
        base_seed=700600,
        cache_path=mod_dir / "single_win.json",
        force=force,
        rule_overrides=single_win_overrides,
        workers=workers,
    )
    bankroll = run_bankroll_hanchan(
        pool,
        seats=top4,
        num_groups=cfg["bankroll_groups"],
        base_seed=710000,
        max_rounds=cfg["bankroll_max_rounds"],
        cache_path=mod_dir / "bankroll_hanchan.json",
        workers=workers,
        force=force,
    )

    total_rounds = (
        uncapped_top4["total_rounds"]
        + uncapped_challenger["total_rounds"]
        + single_win["total_rounds"]
        + bankroll["total_rounds"]
    )

    def _strip(tbl: dict[str, Any]) -> dict[str, Any]:
        return {
            "table_id": tbl["table_id"],
            "seats": tbl["seats"],
            "rule_overrides": tbl["rule_overrides"],
            "total_rounds": tbl["total_rounds"],
            "champion": tbl["leaderboard"][0]["slot"],
            "leaderboard": [{k: v for k, v in r.items() if k != "_raw"} for r in tbl["leaderboard"]],
            "pairwise_tests": tbl["pairwise_tests"],
        }

    summary = {
        "module": "07_variants_and_bankroll",
        "complete": True,
        "total_rounds": total_rounds,
        "uncapped_top4": _strip(uncapped_top4),
        "uncapped_challenger": _strip(uncapped_challenger),
        "single_win_top4": _strip(single_win),
        "bankroll_hanchan": bankroll,
    }
    atomic_write_json(mod_dir / "variants_summary.json", summary)

    md_lines = [
        f"# 模块 7 · 规则突变泛化赛 + 筹码半庄生存赛（{total_rounds:,} 局）",
        "",
        format_standard_table_md(
            "7A-1 · 无封顶豪赌局（Top 4，max_fan=0 / 刮风下雨加倍）",
            summary["uncapped_top4"]["leaderboard"],
        ),
        format_standard_table_md(
            f"7A-2 · 无封顶大番挑战桌（含 `{challenger}`）",
            summary["uncapped_challenger"]["leaderboard"],
        ),
        format_standard_table_md(
            "7B · 一胡即止速决局（Top 4，blood_battle_mode=single_win）",
            summary["single_win_top4"]["leaderboard"],
        ),
        f"### 7C · 筹码半庄击飞生存赛（{bankroll['total_hanchans']} 半庄 / {bankroll['total_rounds']:,} 局，击飞半庄占比 {bankroll['bust_hanchan_rate']:.1%}）",
        "",
        "| 排名 | 策略 | 一位率 | 连对率(Top2) | 吃四率 | 击飞破产率 | 场均终盘筹码 (±CI95) | 净筹码 | 平均最大回撤 | 均/P99ms | 错/超/熔 |",
        "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for rank, r in enumerate(bankroll["leaderboard"], start=1):
        md_lines.append(
            f"| {rank} | `{r['slot']}` | {r['first_rate']:.1%} | {r['top2_rate']:.1%} | "
            f"{r['fourth_rate']:.1%} | {r['bust_rate']:.1%} | {r['avg_final_chips']:.1f} ± {r['chips_ci95']:.1f} | "
            f"{r['avg_net_chips']:+.1f} | {r['avg_max_drawdown']:.1f} | "
            f"{r['avg_ms']:.2f}/{r['p99_ms']:.2f} | {r['errors']}/{r['timeouts']}/{r['tripped_rounds']} |"
        )
    atomic_write_text(mod_dir / "variants_summary.md", "\n".join(md_lines) + "\n")
    print(
        f"[07_variants_and_bankroll] done: {total_rounds} rounds, "
        f"uncapped={summary['uncapped_top4']['champion']}, "
        f"single_win={summary['single_win_top4']['champion']}, "
        f"bankroll={bankroll['champion']}"
    )
    return summary


# ---------------------------------------------------------------------------
# Master Report & Manifest Builder
# ---------------------------------------------------------------------------


def build_master_report(
    out_root: Path,
    *,
    preset: str,
    fmt: str,
    workers: int,
    elapsed_sec: float,
    hashes: dict[str, str],
    mod_results: dict[str, Any],
    highlights_dir: Path,
) -> dict[str, Any]:
    total_rounds = sum(int(v.get("total_rounds", 0)) for v in mod_results.values())

    # Aggregate global errors / timeouts / tripped across all saved module summaries
    def _collect_health(obj: Any) -> tuple[int, int, int]:
        err = to = tr = 0
        if isinstance(obj, dict):
            if "errors" in obj and "timeouts" in obj and "tripped_rounds" in obj and "slot" in obj:
                return int(obj["errors"]), int(obj["timeouts"]), int(obj["tripped_rounds"])
            if "errors" in obj and "timeouts" in obj and "tripped_rounds" in obj and "model" in obj:
                return int(obj["errors"]), int(obj["timeouts"]), int(obj["tripped_rounds"])
            for v in obj.values():
                e, t, r = _collect_health(v)
                err += e
                to += t
                tr += r
        elif isinstance(obj, list):
            for x in obj:
                e, t, r = _collect_health(x)
                err += e
                to += t
                tr += r
        return err, to, tr

    g_err, g_to, g_trip = _collect_health(mod_results)

    champions: dict[str, Any] = {}
    if "baseline" in mod_results:
        champions["01_baseline"] = mod_results["baseline"]["champion"]
    if "pg23" in mod_results:
        champions["02A_pg23_league"] = mod_results["pg23"]["league"]["champion"]
        champions["02B_grand_finals"] = mod_results["pg23"]["finals"]["champion"]
    if "ladder" in mod_results:
        champions["03_tier_ladder"] = mod_results["ladder"]["champion"]
    if "survival" in mod_results:
        champions["04_survival_royale"] = mod_results["survival"]["champion"]
    if "derby" in mod_results:
        champions["05_overseas"] = mod_results["derby"]["overseas_champion"]
        champions["05_domestic"] = mod_results["derby"]["domestic_champion"]
        champions["05_2v2_faction"] = mod_results["derby"]["faction_2v2_battle"]["winner"]
        champions["05_claude_family"] = mod_results["derby"]["claude_family_winner"]
        champions["05_gemini_family"] = mod_results["derby"]["gemini_family_winner"]
    if "stress" in mod_results:
        champions["06A_boss_top_slayer"] = mod_results["stress"]["boss_gauntlet"]["top_slayer"]
    if "variants" in mod_results:
        champions["07A_uncapped_top4"] = mod_results["variants"]["uncapped_top4"]["champion"]
        champions["07A_uncapped_challenger"] = mod_results["variants"]["uncapped_challenger"]["champion"]
        champions["07B_single_win"] = mod_results["variants"]["single_win_top4"]["champion"]
        champions["07C_bankroll_hanchan"] = mod_results["variants"]["bankroll_hanchan"]["champion"]

    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "preset": preset,
        "format": fmt,
        "workers": workers,
        "total_rounds": total_rounds,
        "elapsed_seconds": round(elapsed_sec, 2),
        "rounds_per_second": round(total_rounds / max(0.01, elapsed_sec), 1),
        "global_health": {
            "errors": g_err,
            "timeouts": g_to,
            "tripped_rounds": g_trip,
        },
        "champions": champions,
        "strategy_sha256": hashes,
        "python": platform.python_version(),
        "host_cpu_count": os.cpu_count(),
    }
    atomic_write_json(out_root / "manifest.json", manifest)

    master_summary = {
        "generated_at": manifest["generated_at"],
        "preset": preset,
        "total_rounds": total_rounds,
        "elapsed_seconds": manifest["elapsed_seconds"],
        "global_health": manifest["global_health"],
        "champions": champions,
        "modules": list(mod_results.keys()),
    }
    atomic_write_json(out_root / "master_summary.json", master_summary)

    # Build publication-grade MASTER_REPORT.md
    lines: list[str] = [
        f"# master_雀弈坊 · 四川血战到底多赛制大样本总战报（`{preset}`）",
        "",
        f"- 生成时间：`{manifest['generated_at']}`",
        f"- 总模拟局数：**`{total_rounds:,}` 局**（并发 `{workers}` 进程，耗时 `{manifest['elapsed_seconds']}s`，吞吐 `{manifest['rounds_per_second']} 局/秒`）",
        f"- 工程健康度：运行报错 **`{g_err}`** | 单步超时 **`{g_to}`** | 沙箱熔断局 **`{g_trip}`**",
        "- 公平协议：全部复式桌均执行 **4 轮循环换位 × 6 阶相对座次平衡**，零修改策略与规则基线。",
        "",
        "---",
        "",
        "## 一、全赛制冠军总览",
        "",
        "| 赛制模块 | 冠军 / 胜方 |",
        "| :--- | :--- |",
    ]
    for k, v in champions.items():
        lines.append(f"| `{k}` | **`{v}`** |")

    # Cross-format rank comparison matrix if pg23 & baseline exist
    if "pg23" in mod_results:
        pg_lb = mod_results["pg23"]["league"]["leaderboard"]
        base_map = (
            {r["slot"]: (i + 1, r["avg_score"]) for i, r in enumerate(mod_results["baseline"]["leaderboard"])}
            if "baseline" in mod_results
            else {}
        )
        ladder_map = (
            {
                r["slot"]: (i + 1, f"{r['final_tier']}#{r['final_tier_rank']}", r["s_tier_rounds"], r["s_tier_avg_score"])
                for i, r in enumerate(mod_results["ladder"]["standings"])
            }
            if "ladder" in mod_results
            else {}
        )
        boss_map = (
            {r["slot"]: (i + 1, r["avg_score"]) for i, r in enumerate(mod_results["stress"]["boss_gauntlet"]["leaderboard"])}
            if "stress" in mod_results
            else {}
        )

        lines.extend(
            [
                "",
                "---",
                "",
                "## 二、13 强跨赛制实力与 Meta Shift 总对照",
                "",
                "| PG(2,3)排名 | 模型 | 阵营 | PG(2,3)均分 (±CI95) | 基准定级均分(名次) | 天梯终盘(S桌轮/均分) | 1v3 魔王战均分 | 胡牌率/点炮率 | 均番(≥3番) | 均耗时ms |",
                "| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for rank, r in enumerate(pg_lb, start=1):
            m = r["slot"]
            fac = "海外" if m in OVERSEAS_SET else "国产"
            b_str = f"{base_map[m][1]:+.3f} (#{base_map[m][0]})" if m in base_map else "—"
            if m in ladder_map:
                lr, lt, sr, savg = ladder_map[m]
                s_part = f"{savg:+.2f}" if savg is not None else "—"
                l_str = f"{lt} ({sr}轮/{s_part})"
            else:
                l_str = "—"
            if m in boss_map:
                bs_str = f"{boss_map[m][1]:+.3f} (#{boss_map[m][0]})"
            elif "stress" in mod_results and m == mod_results["stress"]["boss_gauntlet"]["boss_model"]:
                bs_str = "BOSS 本尊"
            else:
                bs_str = "—"
            lines.append(
                f"| {rank} | `{m}` | {fac} | **{r['avg_score']:+.3f}** ± {r['ci95']:.3f} | "
                f"{b_str} | {l_str} | {bs_str} | {r['win_rate']:.1%}/{r['dianpao_rate']:.1%} | "
                f"{r['avg_win_fan']:.2f} ({r['big_fan_rate']:.1%}) | {r['avg_ms']:.2f} |"
            )

    # Append each module's markdown report cleanly
    module_md_files = [
        out_root / "01_baseline" / "summary.md",
        out_root / "02_pg23_and_finals" / "league_summary.md",
        out_root / "02_pg23_and_finals" / "finals.md",
        out_root / "03_tier_ladder" / "ladder_summary.md",
        out_root / "04_survival_royale" / "survival_summary.md",
        out_root / "05_faction_derby" / "derby_summary.md",
        out_root / "06_stress_and_mirror" / "stress_summary.md",
        out_root / "07_variants_and_bankroll" / "variants_summary.md",
    ]
    for p in module_md_files:
        if p.exists():
            lines.extend(["", "---", "", p.read_text(encoding="utf-8").strip()])

    # Append Highlights Index if available
    hl_idx = highlights_dir / "index.json"
    if hl_idx.exists():
        hdata = json.loads(hl_idx.read_text(encoding="utf-8"))
        lines.extend(
            [
                "",
                "---",
                "",
                f"## 总决赛 Top {hdata['count']} 高光录像索引",
                "",
                "| 序号 | 文件 | 种子 | 张力分 | 亮点标签 | 事件数 | 四家净分 |",
                "| :---: | :--- | :---: | :---: | :--- | :---: | :--- |",
            ]
        )
        for item in hdata.get("highlights", []):
            deltas = ", ".join(
                f"{item['seats'][i]}:{item['score_deltas'][str(i)]:+d}" for i in range(4)
            )
            lines.append(
                f"| {item['rank']} | `{item['filename']}` | `{item['seed']}` | {item['drama_score']:.1f} | "
                f"{', '.join(item['reasons'])} | {item['total_events']} | {deltas} |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 策略文件 SHA-256 冻结存证",
            "",
            "| 策略文件 | SHA-256 |",
            "| :--- | :--- |",
        ]
    )
    for fn, digest in sorted(hashes.items()):
        lines.append(f"| `{fn}` | `{digest}` |")

    atomic_write_text(out_root / "MASTER_REPORT.md", "\n".join(lines) + "\n")
    return manifest


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Unified Multi-Format Sichuan Blood Battle Tournament Engine"
    )
    p.add_argument(
        "--format",
        choices=["all", "baseline", "pg23", "ladder", "survival", "derby", "stress", "variants"],
        default="all",
    )
    p.add_argument("--preset", choices=["fast", "standard"], default="standard")
    p.add_argument("--workers", type=int, default=8, help="Process workers (1..10, default 8)")
    p.add_argument("--output-dir", type=str, default=None)
    p.add_argument("--highlights-dir", type=str, default=None)
    p.add_argument("--force", action="store_true", help="Ignore cached JSON and rerun tables")
    return p.parse_args(argv)


def _load_or_require_pg23_ranking(out_root: Path) -> list[str]:
    p = out_root / "02_pg23_and_finals" / "league_summary.json"
    if not p.exists():
        raise SystemExit(
            f"PG(2,3) league summary not found at {p}. Run --format pg23 (or --format all) first."
        )
    data = json.loads(p.read_text(encoding="utf-8"))
    return list(data["ranking"])


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not (1 <= args.workers <= 10):
        raise SystemExit("--workers must be between 1 and 10 (hard cap to prevent false timeouts).")

    cfg = PRESET_SCALES[args.preset]
    if args.output_dir:
        out_root = Path(args.output_dir)
    else:
        out_root = DEFAULT_STD_DIR if args.preset == "standard" else DEFAULT_FAST_DIR
    out_root.mkdir(parents=True, exist_ok=True)

    if args.highlights_dir:
        highlights_dir = Path(args.highlights_dir)
    else:
        highlights_dir = (
            HIGHLIGHTS_DIR_DEFAULT
            if args.preset == "standard"
            else (out_root / "highlights_preview")
        )

    hashes_before = compute_strategy_hashes()
    t0 = time.perf_counter()
    mod_results: dict[str, Any] = {}

    with ProcessPoolExecutor(max_workers=args.workers, initializer=_worker_init) as pool:
        if args.format in ("all", "baseline"):
            mod_results["baseline"] = run_module_baseline(
                pool, out_root, cfg, args.workers, args.force
            )

        if args.format in ("all", "pg23"):
            mod_results["pg23"] = run_module_pg23_and_finals(
                pool, out_root, cfg, args.workers, args.force, highlights_dir
            )
            pg23_ranking = mod_results["pg23"]["league"]["ranking"]
        elif args.format in ("ladder", "derby", "stress", "variants"):
            pg23_ranking = _load_or_require_pg23_ranking(out_root)
        else:
            pg23_ranking = list(MODELS)

        if args.format in ("all", "ladder"):
            mod_results["ladder"] = run_module_tier_ladder(
                pool, out_root, cfg, pg23_ranking, args.workers, args.force
            )

        if args.format in ("all", "survival"):
            mod_results["survival"] = run_module_survival(
                pool, out_root, cfg, args.workers, args.force
            )

        if args.format in ("all", "derby"):
            mod_results["derby"] = run_module_derby(
                pool, out_root, cfg, pg23_ranking, args.workers, args.force
            )

        if args.format in ("all", "stress"):
            mod_results["stress"] = run_module_stress_and_mirror(
                pool, out_root, cfg, pg23_ranking[0], args.workers, args.force
            )

        if args.format in ("all", "variants"):
            mod_results["variants"] = run_module_variants(
                pool, out_root, cfg, pg23_ranking, args.workers, args.force
            )

    hashes_after = compute_strategy_hashes()
    if hashes_before != hashes_after:
        raise RuntimeError("Strategy file SHA-256 changed during tournament execution!")

    elapsed = time.perf_counter() - t0
    manifest = build_master_report(
        out_root,
        preset=args.preset,
        fmt=args.format,
        workers=args.workers,
        elapsed_sec=elapsed,
        hashes=hashes_after,
        mod_results=mod_results,
        highlights_dir=highlights_dir,
    )
    print(
        f"\n=== ALL DONE ({args.preset}/{args.format}) === "
        f"rounds={manifest['total_rounds']:,}, elapsed={manifest['elapsed_seconds']}s, "
        f"health={manifest['global_health']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
