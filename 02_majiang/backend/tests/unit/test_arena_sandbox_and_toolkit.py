"""Unit tests for Sichuan V1 arena fair signals, math toolkit, AST sandbox, and plugin discovery."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from majiang.core.engine import GameEngine
from majiang.core.pace import PaceController
from majiang.core.state import TableState
from majiang.core.types import (
    Action,
    ActionType,
    PlayerObservation,
    SimulationPaceMode,
)
from majiang.players.scripted.registry import StrategyRegistry, default_strategy_registry
from majiang.players.scripted.sandbox import (
    SandboxViolationError,
    audit_strategy_source,
    load_sandboxed_strategy_class,
)
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
    get_active_opponents,
)
from majiang.rules.assembler import RuleAssembler


def test_fair_observation_exposes_only_own_swap_drawn_and_public_gang_signals() -> None:
    state = TableState(round_id="r1", rule_id="sichuan_blood", seed=7)
    state.hands = {
        0: ["1W", "2W", "3W"],
        1: ["4T", "5T", "6T"],
        2: ["7B", "8B", "9B"],
        3: ["1B", "2B", "3B"],
    }
    state.rule_state = {
        "ding_que": {0: "B", 1: "W", 2: "T", 3: "W"},
        "winners": [2],
        "swap_three": {
            "direction": "clockwise",
            "given": {
                0: ["1B", "2B", "3B"],
                1: ["1W", "2W", "3W"],
                2: ["7T", "8T", "9T"],
                3: ["4W", "5W", "6W"],
            },
            "received": {
                1: ["1B", "2B", "3B"],
                2: ["1W", "2W", "3W"],
                3: ["7T", "8T", "9T"],
                0: ["4W", "5W", "6W"],
            },
        },
        "gang_records": [
            {"seat": 0, "total_amount": 6, "transferred": False},
            {"seat": 0, "total_amount": 2, "transferred": True},
            {"seat": 1, "total_amount": 4, "transferred": False},
        ],
        "pending_gang_discard": {"seat": 0, "call_transfer_amount": 6},
        "last_drawn_seat": 1,
        "last_drawn_tile": "5T",
    }

    obs0 = state.build_fair_observation(0, [])
    rc0 = obs0.rule_context
    assert rc0["my_swap_three"] == {
        "direction": "clockwise",
        "given_to": 1,
        "given_tiles": ["1B", "2B", "3B"],
        "received_from": 3,
        "received_tiles": ["4W", "5W", "6W"],
    }
    # Seat 0 must NOT see seat 1's last_drawn_tile
    assert rc0["last_drawn_tile"] is None
    assert rc0["my_refundable_gang_amount"] == 6
    assert rc0["pending_gang_discard"] == {"seat": 0, "call_transfer_amount": 6}

    obs1 = state.build_fair_observation(1, [])
    assert obs1.rule_context["last_drawn_tile"] == "5T"
    assert obs1.rule_context["my_refundable_gang_amount"] == 4
    assert obs1.rule_context["my_swap_three"]["given_tiles"] == ["1W", "2W", "3W"]
    assert obs1.rule_context["my_swap_three"]["received_from"] == 0


def test_toolkit_math_and_back_mask_safety() -> None:
    obs = PlayerObservation(
        seat=0,
        round_id="r1",
        turn_index=5,
        hand=["1W", "1W", "2W", "3W", "4W", "5W", "6W", "7W", "8W", "9W", "9W", "9W", "5W"],
        melds={
            0: [],
            1: [{"type": "gang_an", "tiles": ["BACK", "BACK", "BACK", "BACK"]}],
            2: [{"type": "peng", "tiles": ["3T", "3T", "3T"]}],
            3: [],
        },
        discards={0: ["1B"], 1: ["5W"], 2: [], 3: ["3T"]},
        wall_remaining=40,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        recent_chat=[],
        rule_context={"winners": [3], "ding_que": {0: "B", 1: "W", 2: "W", 3: "T"}},
        legal_actions=[],
    )
    visible = count_visible_public_tiles(obs)
    assert "BACK" not in visible
    assert visible["3T"] == 4
    assert visible["5W"] == 3
    assert get_active_opponents(obs) == [1, 2]

    # Pure suit (清一色) winning hand
    win_eval = estimate_sichuan_win_points([*obs.hand, "5W"], [], is_zimo=True)
    assert win_eval["total_fan"] >= 3  # 清一色(2) + 自摸(1)
    assert win_eval["points"] >= 8

    # Tenpai waits evaluation
    tenpai = evaluate_tenpai_waits(obs.hand, [], visible, missing_suit="B")
    assert "5W" in tenpai["waits"]
    assert tenpai["wait_live_counts"]["5W"] == 1
    assert tenpai["max_dianpao_points"] >= 4
    assert tenpai["expected_zimo_points"] > tenpai["expected_dianpao_points"]

    # Non 3n+1 hand returns empty waits cleanly
    empty_tenpai = evaluate_tenpai_waits([*obs.hand, "5W"], [], visible, missing_suit="B")
    assert empty_tenpai["waits"] == []
    assert empty_tenpai["total_live"] == 0


@pytest.mark.parametrize(
    ("bad_code", "expected_fragment"),
    [
        ("import os\nclass Strategy:\n    async def decide(self, obs): pass\n", "非白名单模块"),
        ("import asyncio\nclass Strategy:\n    async def decide(self, obs): pass\n", "非白名单模块"),
        (
            "from majiang.players.scripted.heuristics import GreedyShantenStrategy\nclass Strategy:\n    async def decide(self, obs): pass\n",
            "受限引擎模块",
        ),
        (
            "from majiang.players.scripted import GreedyShantenStrategy\nclass Strategy:\n    async def decide(self, obs): pass\n",
            "仅允许 BaseScriptedStrategy",
        ),
        (
            "class Strategy:\n    async def decide(self, obs):\n        open('/etc/passwd')\n",
            "open()",
        ),
        (
            "class Strategy:\n    async def decide(self, obs):\n        return ().__class__.__subclasses__()\n",
            "受限属性",
        ),
        ("class NotStrategy:\n    async def decide(self, obs): pass\n", "名为 Strategy"),
    ],
)
def test_ast_sandbox_rejects_violations(bad_code: str, expected_fragment: str) -> None:
    violations = audit_strategy_source(bad_code)
    assert violations, "Expected AST sandbox to reject invalid strategy source"
    assert any(expected_fragment in v for v in violations), f"Got {violations}"


@pytest.mark.asyncio
async def test_sandbox_runtime_isolation_circuit_breaker_and_registry_discovery(
    tmp_path: Path,
) -> None:
    # 1. Valid strategy that tries to mutate observation.hand and emit illegal utterance
    good_file = tmp_path / "demo_clean.py"
    good_file.write_text(
        textwrap.dedent(
            """
            from __future__ import annotations
            from majiang.core.types import DecisionResult, PlayerObservation
            from majiang.players.base import SeatConfig
            from majiang.players.scripted import BaseScriptedStrategy

            class Strategy(BaseScriptedStrategy):
                strategy_id = "demo_clean"

                def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
                    super().__init__(config, seed=seed)

                async def decide(self, observation: PlayerObservation) -> DecisionResult:
                    observation.hand.clear()  # Should not mutate caller's hand
                    return DecisionResult(action=observation.legal_actions[0], utterance="forbidden")
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )

    # 2. Crashing strategy to test circuit breaker
    crash_file = tmp_path / "demo_crash.py"
    crash_file.write_text(
        textwrap.dedent(
            """
            from __future__ import annotations
            from majiang.core.types import DecisionResult, PlayerObservation
            from majiang.players.base import SeatConfig
            from majiang.players.scripted import BaseScriptedStrategy

            class Strategy(BaseScriptedStrategy):
                strategy_id = "demo_crash"

                async def decide(self, observation: PlayerObservation) -> DecisionResult:
                    raise RuntimeError("boom")
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )

    # 3. Invalid AST file should be skipped by registry discovery
    evil_file = tmp_path / "demo_evil.py"
    evil_file.write_text("import subprocess\nclass Strategy:\n    async def decide(self, o): pass\n", encoding="utf-8")

    with pytest.raises(SandboxViolationError):
        load_sandboxed_strategy_class(evil_file)

    reg = StrategyRegistry(arena_dir=tmp_path)
    discovered = reg.discover_arena_strategies()
    assert "sichuan_v1:demo_clean" in discovered
    assert "sichuan_v1:demo_crash" in discovered
    assert "sichuan_v1:demo_evil" not in discovered

    items = reg.list_strategy_items()
    assert any(it["strategy_id"] == "sichuan_v1:demo_clean" for it in items)

    # Verify observation mutation isolation + utterance stripping
    ctrl = reg.create("sichuan_v1:demo_clean", seat=0, seed=1)
    act = Action(seat=0, action_type=ActionType.DISCARD, tiles=("1W",))
    obs = PlayerObservation(
        seat=0,
        round_id="r1",
        turn_index=1,
        hand=["1W", "2W"],
        melds={0: [], 1: [], 2: [], 3: []},
        discards={0: [], 1: [], 2: [], 3: []},
        wall_remaining=50,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        recent_chat=[],
        rule_context={},
        legal_actions=[act],
    )
    res = await ctrl.decide(obs)
    assert obs.hand == ["1W", "2W"]
    assert res.action == act
    assert res.utterance is None
    assert ctrl.get_telemetry()["chat_violations"] == 1  # type: ignore[attr-defined]

    # Verify circuit breaker trips after 3 errors in one round and resets next round
    crash_ctrl = reg.create("sichuan_v1:demo_crash", seat=0, seed=1)
    for _ in range(4):
        fallback_res = await crash_ctrl.decide(obs)
        assert fallback_res.action == act
        assert fallback_res.used_fallback is True
    tel = crash_ctrl.get_telemetry()  # type: ignore[attr-defined]
    assert tel["errors"] == 3  # 4th call short-circuited by tripped breaker
    assert tel["tripped_rounds"] == 1


@pytest.mark.asyncio
async def test_engine_records_tsumogiri_in_public_actions() -> None:
    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")
    controllers = {
        s: default_strategy_registry.create("greedy_shanten", seat=s, seed=100 + s)
        for s in range(4)
    }
    engine = GameEngine(
        rule_set=rule_set,
        controllers=controllers,
        pace=PaceController(SimulationPaceMode.FAST),
    )
    await engine.run_round(seed=42, round_id="tsumogiri_check", dealer_seat=0)
    assert engine.state is not None
    discard_entries = [
        e for e in engine.state.public_action_log if e.get("action") == "discard"
    ]
    assert discard_entries
    assert all(isinstance(e.get("tsumogiri"), bool) for e in discard_entries)
