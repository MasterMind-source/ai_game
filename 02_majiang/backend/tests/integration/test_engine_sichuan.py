"""Integration tests for GameEngine running full Sichuan Blood rounds, edge cases, and replay."""

from pathlib import Path
from typing import Any

import pytest

from majiang.analytics.recorder import ReplayRecorder
from majiang.core.engine import GameEngine
from majiang.core.pace import PaceController
from majiang.core.types import (
    Action,
    ActionType,
    ControllerKind,
    DecisionResult,
    PlayerObservation,
    SimulationPaceMode,
)
from majiang.players.base import PlayerController, SeatConfig
from majiang.players.scripted import RandomValidStrategy
from majiang.rules.assembler import RuleAssembler


class _FixedWallTileSet:
    name = "fixed_wall"

    def __init__(self, wall: list[str], candidate_tiles: tuple[str, ...]) -> None:
        self._wall = wall
        self.candidate_tiles = candidate_tiles

    def build_wall(self, seed: int) -> list[str]:
        return list(self._wall)


class _DeterministicController(PlayerController):
    """Test helper controller accepting explicit preferred action rules."""

    def __init__(self, seat: int, chooser: Any) -> None:
        super().__init__(
            SeatConfig(seat=seat, name=f"Test-{seat}", kind=ControllerKind.SCRIPTED_AI)
        )
        self._chooser = chooser

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        act = self._chooser(observation)
        return DecisionResult(action=act)


@pytest.mark.asyncio
async def test_100_rounds_sichuan_blood_conservation_and_determinism(tmp_path: Path) -> None:
    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")
    replay_path = tmp_path / "sichuan_test.jsonl"
    recorder = ReplayRecorder(replay_path)
    recorder.write_header({"rule_id": "sichuan_blood", "rounds": 5})

    for i in range(100):
        seed = 1000 + i
        controllers = {
            s: RandomValidStrategy(
                SeatConfig(seat=s, name=f"Bot-{s}", kind=ControllerKind.SCRIPTED_AI),
                seed=seed * 10 + s,
            )
            for s in range(4)
        }
        listeners = [recorder.append_event] if i < 5 else []
        engine = GameEngine(
            rule_set=rule_set,
            controllers=controllers,
            pace=PaceController(mode=SimulationPaceMode.FAST),
            event_listeners=listeners,
        )
        settlement = await engine.run_round(seed=seed, round_id=f"r_{i:03d}", dealer_seat=i % 4)
        assert sum(settlement.score_deltas.values()) == 0
        assert engine.state is not None
        assert engine.state.total_tile_count() == 108
        if i < 5:
            recorder.write_settlement(settlement.to_dict())

    # Verify replay file loads cleanly with all 5 settlements
    loaded = ReplayRecorder.load(replay_path)
    assert loaded["header"]["rule_id"] == "sichuan_blood"
    assert len(loaded["settlements"]) == 5
    assert len(loaded["events"]) > 50

    # Verify strict determinism for identical seed
    async def _run_once(seed: int) -> dict[str, Any]:
        ctrls = {
            s: RandomValidStrategy(
                SeatConfig(seat=s, name=f"Bot-{s}", kind=ControllerKind.SCRIPTED_AI),
                seed=seed * 10 + s,
            )
            for s in range(4)
        }
        eng = GameEngine(rule_set=rule_set, controllers=ctrls)
        res = await eng.run_round(seed=seed, round_id="det_check")
        return res.to_dict()

    assert await _run_once(777) == await _run_once(777)


@pytest.mark.asyncio
async def test_multi_hu_and_blood_battle_continuation() -> None:
    """Seat 0 discards 5W; both Seat 1 and Seat 2 win simultaneously (一炮多响),
    then Seat 0 and Seat 3 continue blood battle until round ends."""
    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")
    # Remove swap_three so our exact dealt hands stay untouched; keep ding_que
    rule_set.setup_phases = [p for p in rule_set.setup_phases if p.name == "ding_que"]

    # Build a valid 108-tile deck with crafted opening hands
    seat0_hand = [
        "5W", "1W", "3W", "7W", "9W",
        "1T", "3T", "5T", "7T", "9T",
        "2T", "4T", "6T", "8T",
    ]
    # Seat 1 waits on 5W (missing B)
    seat1_hand = [
        "3W", "4W",
        "1T", "2T", "3T",
        "4T", "5T", "6T",
        "7T", "8T", "9T",
        "9W", "9W",
    ]
    # Seat 2 also waits on 5W (missing B)
    seat2_hand = [
        "4W", "6W",
        "1T", "2T", "3T",
        "4T", "5T", "6T",
        "7T", "8T", "9T",
        "8W", "8W",
    ]
    # Seat 3 arbitrary hand
    seat3_hand = [
        "1B", "2B", "3B", "4B", "5B", "6B",
        "7B", "8B", "9B", "1B", "2B", "3B", "4B",
    ]

    # Compute remaining tiles to complete a valid 108-tile wall
    full_deck = [t for t in rule_set.tile_set.candidate_tiles for _ in range(4)]
    dealt = seat0_hand + seat1_hand + seat2_hand + seat3_hand
    for t in dealt:
        full_deck.remove(t)
    crafted_wall = dealt + full_deck
    assert len(crafted_wall) == 108
    rule_set.tile_set = _FixedWallTileSet(crafted_wall, rule_set.tile_set.candidate_tiles)

    def make_chooser(seat: int, ding_suit: str):
        def choose(obs: PlayerObservation) -> Action:
            legal = obs.legal_actions
            if legal[0].action_type == ActionType.DING_QUE:
                for a in legal:
                    if a.metadata.get("suit") == ding_suit:
                        return a
            for a in legal:
                if a.action_type == ActionType.HU:
                    return a
            if seat == 0:
                for a in legal:
                    if a.action_type == ActionType.DISCARD and a.tiles == ("5W",):
                        return a
            discards = [a for a in legal if a.action_type == ActionType.DISCARD]
            if discards:
                return discards[0]
            return legal[0]

        return choose

    controllers = {
        0: _DeterministicController(0, make_chooser(0, "B")),
        1: _DeterministicController(1, make_chooser(1, "B")),
        2: _DeterministicController(2, make_chooser(2, "B")),
        3: _DeterministicController(3, make_chooser(3, "W")),
    }

    engine = GameEngine(rule_set=rule_set, controllers=controllers)
    settlement = await engine.run_round(seed=1, round_id="multi_hu_test", dealer_seat=0)

    # First two winners must be Seat 1 and Seat 2 from Seat 0's 5W discard
    assert settlement.winners[:2] == [1, 2]
    assert settlement.win_records[0]["win_kind"] == "dianpao"
    assert settlement.win_records[0]["from_seat"] == 0
    assert settlement.win_records[1]["win_kind"] == "dianpao"
    assert settlement.win_records[1]["from_seat"] == 0
    assert sum(settlement.score_deltas.values()) == 0
    assert engine.state is not None
    assert engine.state.total_tile_count() == 108


@pytest.mark.asyncio
async def test_rob_gang_hu() -> None:
    """Seat 2 discards 2W -> Seat 0 pengs 2W; later Seat 0 draws 4th 2W and attempts gang_bu -> Seat 1 robs the gang."""
    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")
    rule_set.setup_phases = [p for p in rule_set.setup_phases if p.name == "ding_que"]

    # Turn sequence:
    # 1. Seat 0 (dealer) discards 9T -> all pass
    # 2. Seat 1 draws 8W, discards 8W -> all pass
    # 3. Seat 2 draws 2W, discards 2W (missing suit W) -> Seat 0 pengs 2W (Seat 1 passes on 2W? No, Seat 1 isn't waiting on 2W yet! Wait: let's have Seat 1 become tenpai on 2W on its next draw, OR simply pass Seat 1 once? Even cleaner: Seat 1 starts holding 8W instead of 3W, then draws 3W on Turn 2 to become tenpai on 2W? Wait: if Seat 1 is already tenpai on 2W when Seat 2 discards 2W, Seat 1 would HU on Seat 2's 2W!)
    # Cleanest sequence:
    # 1. Seat 0 discards 9T -> all pass
    # 2. Seat 1 (not yet tenpai, holds 1W + 8W) draws 8W, discards 8W -> all pass
    # 3. Seat 2 (ding_que W) draws 2W, MUST discard 2W -> Seat 0 pengs 2W, discards 8T -> all pass
    # 4. Seat 1 draws 3W (now tenpai on 2W!), discards 8W -> all pass
    # 5. Seat 2 draws 7W, discards 7W -> all pass
    # 6. Seat 3 draws 6T, discards 6T -> all pass
    # 7. Seat 0 draws 2W (4th copy), chooses GANG_BU -> Seat 1 robs gang and wins!
    seat0_hand = [
        "2W", "2W", "9T", "8T",
        "1T", "1T", "3T", "3T", "5T", "5T",
        "7T", "7T", "4W", "5W",
    ]
    # Seat 1 holds 1W + 8W (once it draws 3W and discards 8W, it waits on 2W)
    seat1_hand = [
        "1W", "8W",
        "4T", "5T", "6T",
        "7T", "8T", "9T",
        "1T", "2T", "3T",
        "9W", "9W",
    ]
    seat2_hand = [
        "1B", "2B", "3B", "4B", "5B", "6B",
        "7B", "8B", "9B", "1B", "2B", "3B", "4B",
    ]
    seat3_hand = [
        "5B", "6B", "7B", "8B", "9B", "1B",
        "2B", "3B", "4B", "5B", "6B", "7B", "8B",
    ]

    draw_sequence = ["8W", "2W", "3W", "7W", "6T", "2W"]
    full_deck = [t for t in rule_set.tile_set.candidate_tiles for _ in range(4)]
    for t in seat0_hand + seat1_hand + seat2_hand + seat3_hand + draw_sequence:
        full_deck.remove(t)
    crafted_wall = seat0_hand + seat1_hand + seat2_hand + seat3_hand + draw_sequence + full_deck
    assert len(crafted_wall) == 108
    rule_set.tile_set = _FixedWallTileSet(crafted_wall, rule_set.tile_set.candidate_tiles)

    def make_chooser(seat: int, ding_suit: str):
        def choose(obs: PlayerObservation) -> Action:
            legal = obs.legal_actions
            if legal[0].action_type == ActionType.DING_QUE:
                return next(a for a in legal if a.metadata.get("suit") == ding_suit)
            for a in legal:
                if a.action_type == ActionType.HU:
                    return a
            if seat == 0:
                for a in legal:
                    if a.action_type in (ActionType.PENG, ActionType.GANG_BU):
                        return a
                for pref in ("9T", "8T"):
                    for a in legal:
                        if a.action_type == ActionType.DISCARD and a.tiles == (pref,):
                            return a
            if seat == 1:
                for a in legal:
                    if a.action_type == ActionType.DISCARD and a.tiles == ("8W",):
                        return a
            discards = [a for a in legal if a.action_type == ActionType.DISCARD]
            if discards:
                return discards[0]
            return legal[0]

        return choose

    controllers = {
        0: _DeterministicController(0, make_chooser(0, "B")),
        1: _DeterministicController(1, make_chooser(1, "B")),
        2: _DeterministicController(2, make_chooser(2, "W")),
        3: _DeterministicController(3, make_chooser(3, "T")),
    }

    engine = GameEngine(rule_set=rule_set, controllers=controllers)
    settlement = await engine.run_round(seed=2, round_id="rob_gang_test", dealer_seat=0)

    assert len(settlement.win_records) >= 1
    first_win = settlement.win_records[0]
    assert first_win["winner_seat"] == 1
    assert first_win["win_kind"] == "rob_gang"
    assert first_win["from_seat"] == 0
    assert any(item["name"] == "抢杠胡" for item in first_win["items"])
    # The robbed gang_bu must NOT have been recorded as a paid gang
    assert not any(g["gang_type"] == "gang_bu" and g["seat"] == 0 for g in settlement.gang_records)
    assert sum(settlement.score_deltas.values()) == 0
    assert engine.state is not None
    assert engine.state.total_tile_count() == 108
