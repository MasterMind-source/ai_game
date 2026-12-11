"""Integration tests for Phase 2: multi-rule switching, CHI flow, external strategy loading, and batch benchmarks."""

from pathlib import Path
from typing import Any

import pytest

from majiang.analytics.batch_runner import BatchSimConfig, BatchSimulationRunner
from majiang.core.engine import GameEngine
from majiang.core.types import (
    Action,
    ActionType,
    ControllerKind,
    DecisionResult,
    PlayerObservation,
)
from majiang.players.base import PlayerController, SeatConfig
from majiang.players.scripted.registry import StrategyRegistry
from majiang.rules.assembler import RuleAssembler


class _FixedWall136:
    name = "fixed_136"

    def __init__(self, wall: list[str], candidate_tiles: tuple[str, ...]) -> None:
        self._wall = wall
        self.candidate_tiles = candidate_tiles

    def build_wall(self, seed: int) -> list[str]:
        return list(self._wall)


class _ActionChooser(PlayerController):
    def __init__(self, seat: int, fn: Any) -> None:
        super().__init__(
            SeatConfig(seat=seat, name=f"P-{seat}", kind=ControllerKind.SCRIPTED_AI)
        )
        self._fn = fn

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        return DecisionResult(action=self._fn(observation))


@pytest.mark.asyncio
async def test_standard_simple_chi_event_and_conservation() -> None:
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("standard_simple")

    seat0 = ["4W", "1B", "3B", "5B", "7B", "9B", "1T", "3T", "5T", "7T", "9T", "EW", "SW", "WW"]
    seat1 = ["3W", "5W", "1W", "9W", "2B", "4B", "6B", "8B", "2T", "4T", "6T", "8T", "NW"]
    seat2 = ["1B", "2B", "3B", "4B", "5B", "6B", "7B", "8B", "9B", "RD", "GD", "WD", "EW"]
    seat3 = ["1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T", "RD", "GD", "WD", "SW"]

    full = [t for t in rs.tile_set.candidate_tiles for _ in range(4)]
    for t in seat0 + seat1 + seat2 + seat3:
        full.remove(t)
    crafted_wall = seat0 + seat1 + seat2 + seat3 + full
    assert len(crafted_wall) == 136
    rs.tile_set = _FixedWall136(crafted_wall, rs.tile_set.candidate_tiles)

    def make_fn(seat: int):
        def choose(obs: PlayerObservation) -> Action:
            legal = obs.legal_actions
            for a in legal:
                if a.action_type == ActionType.HU:
                    return a
            if seat == 0:
                for a in legal:
                    if a.action_type == ActionType.DISCARD and a.tiles == ("4W",):
                        return a
            if seat == 1:
                for a in legal:
                    if a.action_type == ActionType.CHI:
                        return a
            discards = [a for a in legal if a.action_type == ActionType.DISCARD]
            return discards[0] if discards else legal[0]

        return choose

    ctrls = {s: _ActionChooser(s, make_fn(s)) for s in range(4)}
    engine = GameEngine(rule_set=rs, controllers=ctrls)
    settlement = await engine.run_round(seed=1, round_id="chi_test", dealer_seat=0)

    chi_events = [e for e in engine.events if e.event_type == "chi"]
    assert len(chi_events) >= 1
    assert chi_events[0].seat == 1
    assert chi_events[0].payload["claimed_tile"] == "4W"
    assert engine.state is not None
    assert engine.state.total_tile_count() == 136
    assert sum(settlement.score_deltas.values()) == 0


@pytest.mark.asyncio
async def test_dynamic_external_strategy_loading(tmp_path: Path) -> None:
    plugin_file = tmp_path / "custom_bot.py"
    plugin_file.write_text(
        """
from majiang.core.types import DecisionResult, PlayerObservation
from majiang.players.scripted import BaseScriptedStrategy

class FirstActionBot(BaseScriptedStrategy):
    strategy_id = "first_action_bot"

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        return DecisionResult(action=observation.legal_actions[0])
""",
        encoding="utf-8",
    )

    reg = StrategyRegistry()
    loaded = reg.load_external_strategy_file(plugin_file)
    assert loaded == ["first_action_bot"]

    runner = BatchSimulationRunner(strategy_registry=reg)
    report = await runner.run_batch(
        BatchSimConfig(
            rule_id="sichuan_blood",
            seat_strategies=["first_action_bot"] * 4,
            num_rounds=3,
            base_seed=11,
        )
    )
    assert report["num_rounds"] == 3
    assert "first_action_bot" in report["by_strategy"]


@pytest.mark.asyncio
async def test_batch_benchmark_sichuan_and_standard_and_report_export(tmp_path: Path) -> None:
    runner = BatchSimulationRunner()

    # 1. Sichuan Blood: heuristic strategies vs random_valid
    sc_report = await runner.run_batch(
        BatchSimConfig(
            rule_id="sichuan_blood",
            seat_strategies=[
                "greedy_shanten",
                "balanced_defensive",
                "random_valid",
                "random_valid",
            ],
            num_rounds=40,
            base_seed=100,
            rotate_seats=True,
        )
    )
    assert sc_report["rule_id"] == "sichuan_blood"
    # Zero-sum across all strategies
    assert sum(m["net_score"] for m in sc_report["by_seat"].values()) == 0
    # Heuristic bots must decisively outperform random_valid in win rate
    greedy_wr = sc_report["by_strategy"]["greedy_shanten"]["win_rate"]
    balanced_wr = sc_report["by_strategy"]["balanced_defensive"]["win_rate"]
    random_wr = sc_report["by_strategy"]["random_valid"]["win_rate"]
    assert greedy_wr > random_wr
    assert balanced_wr > random_wr

    json_p, md_p = BatchSimulationRunner.export_reports(sc_report, tmp_path)
    assert json_p.exists() and md_p.exists()
    assert "策略对比总表" in md_p.read_text(encoding="utf-8")

    # 2. Standard Simple (136 tiles): zero code change on engine
    std_report = await runner.run_batch(
        BatchSimConfig(
            rule_id="standard_simple",
            seat_strategies=[
                "greedy_shanten",
                "balanced_defensive",
                "random_valid",
                "random_valid",
            ],
            num_rounds=40,
            base_seed=200,
            rotate_seats=True,
        )
    )
    assert std_report["rule_id"] == "standard_simple"
    assert sum(m["net_score"] for m in std_report["by_seat"].values()) == 0
    assert (
        std_report["by_strategy"]["greedy_shanten"]["win_rate"]
        > std_report["by_strategy"]["random_valid"]["win_rate"]
    )
