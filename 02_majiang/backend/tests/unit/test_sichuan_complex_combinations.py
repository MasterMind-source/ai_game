"""Complex Sichuan rule combinations and strict zero-sum / tile-conservation verification."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from majiang.core.engine import GameEngine
from majiang.core.pace import PaceController
from majiang.core.state import TableState
from majiang.core.tiles import SUITED_TILE_TYPES
from majiang.core.types import (
    Action,
    ActionType,
    ControllerKind,
    DecisionResult,
    PlayerObservation,
    SimulationPaceMode,
)
from majiang.players.base import SeatConfig
from majiang.players.scripted import default_strategy_registry
from majiang.rules.assembler import RuleAssembler
from majiang.rules.components.sichuan import (
    SichuanBloodScoring,
    SichuanMissingSuitValidator,
)


class _DeterministicController:
    """Minimal controller choosing action via a caller-supplied selector."""

    def __init__(self, seat: int, selector: Callable[[PlayerObservation], Action]) -> None:
        self.config = SeatConfig(seat=seat, name=f"P{seat}", kind=ControllerKind.SCRIPTED_AI)
        self.kind = ControllerKind.SCRIPTED_AI
        self.chat_enabled = False
        self._selector = selector

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        return DecisionResult(action=self._selector(observation))


@pytest.mark.asyncio
async def test_multi_winner_rob_gang_hu_conserves_tiles_and_is_zero_sum() -> None:
    """Seat 0 executes GANG_BU on 5W while BOTH Seat 1 and Seat 2 wait on 5W -> multi rob-gang HU."""
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id(
        "sichuan_blood",
        overrides={
            "enable_swap_three": False,
            "enable_ding_que": False,
            "allow_multi_hu": True,
            "allow_rob_gang": True,
            "blood_battle_mode": "until_one_left",
        },
    )

    # Craft deterministic 108-tile deck so Seat 0 Pengs 5W BEFORE Seat 1 & Seat 2 complete tenpai for 5W:
    # - Seat 0 (dealer, 14): 5W,5W, 1T..9T, 1B,2B,3B -> discards 3B
    # - Seat 1 (13): 4W, 1T..9T, 2B,2B, 9B -> draws 8B (discards 8B, NOT yet waiting on 5W)
    # - Seat 2 (13): 4W, 1T..9T, 3B,3B, 9B -> draws 7B (discards 7B, NOT yet waiting on 5W)
    # - Seat 3 (13): 5W, 1W..3W, 7W..9W, ... -> draws 9B, discards 5W -> Seat 0 PENGS 5W and discards 2B
    # - Seat 1 draws 6W, discards 9B -> NOW waiting on 5W!
    # - Seat 2 draws 6W, discards 9B -> NOW waiting on 5W!
    # - Seat 3 draws 4B, discards 4B
    # - Seat 0 draws 5W -> executes GANG_BU on 5W -> BOTH Seat 1 & Seat 2 rob-gang HU on 5W!
    s0_hand = ["5W", "5W", "1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T", "1B", "4B", "7B"]
    s1_hand = ["4W", "9B", "1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T", "2B", "2B"]
    s2_hand = ["4W", "9B", "1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T", "3B", "3B"]
    s3_hand = ["5W", "1W", "2W", "3W", "7W", "8W", "9W", "1B", "2B", "4B", "6B", "7B", "8B"]
    front_draws = ["8B", "7B", "9B", "6W", "6W", "4B", "5W"]

    # Build remaining tiles so total deck is exact 108 tiles (4 of each suited tile)
    pool = [t for t in SUITED_TILE_TYPES for _ in range(4)]
    fixed = [*s0_hand, *s1_hand, *s2_hand, *s3_hand, *front_draws]
    for t in fixed:
        pool.remove(t)
    full_deck = [*s0_hand, *s1_hand, *s2_hand, *s3_hand, *front_draws, *pool]
    assert len(full_deck) == 108

    # Override wall builder to return our crafted deterministic 108-tile deck
    rs.tile_set.build_wall = lambda _seed: list(full_deck)  # type: ignore[method-assign]

    def _pick(seat: int) -> Callable[[PlayerObservation], Action]:
        def _select(obs: PlayerObservation) -> Action:
            # Always HU (including rob_gang) if available
            for a in obs.legal_actions:
                if a.action_type == ActionType.HU:
                    return a
            if seat == 0:
                for a in obs.legal_actions:
                    if a.action_type == ActionType.GANG_BU and a.tiles == ("5W",):
                        return a
                for a in obs.legal_actions:
                    if a.action_type == ActionType.PENG and a.tiles[0] == "5W":
                        return a
                for pref in ("7B", "4B", "1B"):
                    for a in obs.legal_actions:
                        if a.action_type == ActionType.DISCARD and a.tiles == (pref,):
                            return a
            if seat == 3:
                for a in obs.legal_actions:
                    if a.action_type == ActionType.DISCARD and a.tiles == ("5W",):
                        return a
            if seat in (1, 2):
                # Discard non-winning B tiles (prefer 8B/7B first, then 9B once 6W arrives)
                for pref in ("8B", "7B", "9B", "6B"):
                    for a in obs.legal_actions:
                        if a.action_type == ActionType.DISCARD and a.tiles == (pref,):
                            return a
            # Default: PASS if response window, else last discard
            for a in obs.legal_actions:
                if a.action_type == ActionType.PASS:
                    return a
            discards = [a for a in obs.legal_actions if a.action_type == ActionType.DISCARD]
            return discards[-1] if discards else obs.legal_actions[0]

        return _select

    controllers = {s: _DeterministicController(s, _pick(s)) for s in range(4)}
    engine = GameEngine(
        rule_set=rs,
        controllers=controllers,
        pace=PaceController(mode=SimulationPaceMode.FAST),
    )
    settlement = await engine.run_round(seed=1, round_id="rob_gang_multi", dealer_seat=0)

    rob_events = [e for e in engine.events if e.event_type == "rob_gang"]
    assert len(rob_events) == 1
    assert rob_events[0].payload["tile"] == "5W"
    assert rob_events[0].payload["from_seat"] == 0
    assert rob_events[0].payload["winners"] == [1, 2]

    rob_wins = [w for w in settlement.win_records if w["win_kind"] == "rob_gang"]
    assert len(rob_wins) == 2
    assert {w["winner_seat"] for w in rob_wins} == {1, 2}
    for w in rob_wins:
        assert any(item["name"] == "抢杠胡" for item in w["items"])
        assert w["from_seat"] == 0

    assert engine.state is not None
    assert engine.state.total_tile_count() == 108
    assert sum(settlement.score_deltas.values()) == 0


def test_multi_hu_gang_shang_pao_call_transfer_and_no_double_tui_shui() -> None:
    """Multi-hu on gang_shang_pao transfers gang money ONLY once (to first winner) and tui_shui skips it."""
    scoring = SichuanBloodScoring(
        {
            "base_score": 1,
            "allow_multi_hu": True,
            "call_transfer": True,
            "enable_gang_scoring": True,
            "enable_tui_shui": True,
            "check_flower_pig": False,
            "check_ting": True,
            "enable_ding_que": True,
        }
    )
    validator = SichuanMissingSuitValidator({"enable_ding_que": True})
    state = TableState(
        round_id="multi_ct_tui_shui",
        rule_id="sichuan_blood",
        seed=9,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={
            "winners": [],
            "ding_que": {0: "B", 1: "B", 2: "B", 3: "B"},
            "gang_records": [],
            "score_ledger": [],
        },
    )
    # Seat 0 makes an earlier an-gang (NOT transferred later -> SHOULD be refunded in tui_shui)
    earlier_gang = scoring.score_gang(state, 0, "gang_an", None, "9W", is_immediate=True)
    assert earlier_gang["total_amount"] == 6

    # Seat 0 makes a second an-gang immediately before dealing in gang_shang_pao (SHOULD call-transfer once)
    latest_gang = scoring.score_gang(state, 0, "gang_an", None, "8W", is_immediate=True)
    assert latest_gang["total_amount"] == 6
    assert state.scores == {0: 112, 1: 96, 2: 96, 3: 96}

    # Seat 1 and Seat 2 both wait on 5W (multi-hu on Seat 0's gang_shang_pao discard)
    win_hand_13 = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "2T", "3T", "4T", "6T", "7T", "8T", "5W",
    ]
    state.hands[1] = list(win_hand_13)
    state.hands[2] = list(win_hand_13)

    # First winner clockwise from Seat 0 is Seat 1 -> receives call_transfer = 6
    w1 = scoring.score_win(
        state,
        winner_seat=1,
        win_tile="5W",
        win_kind="dianpao",
        from_seat=0,
        extra_flags={"gang_shang_pao": True, "call_transfer_record": latest_gang},
    )
    state.rule_state["winners"].append(1)

    # Second winner is Seat 2 -> must NOT receive a second call_transfer
    w2 = scoring.score_win(
        state,
        winner_seat=2,
        win_tile="5W",
        win_kind="dianpao",
        from_seat=0,
        extra_flags={"gang_shang_pao": True, "call_transfer_record": latest_gang},
    )
    state.rule_state["winners"].append(2)

    assert w1["call_transfer_amount"] == 6
    assert w2["call_transfer_amount"] == 0
    assert latest_gang["transferred"] is True
    assert earlier_gang["transferred"] is False
    assert sum(state.scores.values()) == 400

    # Now exhaustive draw with Seat 0 (not tenpai) and Seat 3 (tenpai) still active:
    state.hands[0] = ["1W", "3W", "5W", "7W", "9W", "1T", "3T", "5T", "7T", "9T", "2W", "4T", "6T"]
    state.hands[3] = list(win_hand_13)  # Tenpai waiting on 5W

    ex = scoring.score_exhaustive_draw(state, validator, SUITED_TILE_TYPES)
    tui_shui_transfers = [t for t in ex["transfers"] if t["reason"] == "tui_shui"]
    # Only earlier_gang (6 pts = 2+2+2) is refunded; latest_gang is NOT double-deducted!
    assert sum(t["amount"] for t in tui_shui_transfers) == 6
    assert all(t["from_seat"] == 0 for t in tui_shui_transfers)
    assert sum(state.scores.values()) == 400


def test_gang_shang_hua_both_modes_strictly_zero_sum() -> None:
    """Compare gang_shang_hua_rule='as_zimo' vs 'as_dianpao' on identical ming-gang flower."""
    hand_14 = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "2T", "3T", "4T", "6T", "7T", "8T", "5W", "5W",
    ]
    flags = {
        "gang_shang_hua": True,
        "last_gang_type": "gang_ming",
        "last_gang_from_seat": 1,
    }

    # Mode 1: as_zimo -> all 3 opponents pay, includes 自摸加番 + 杠上开花
    st_zimo = TableState(
        round_id="gsh_zimo",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={"winners": [], "ding_que": {0: "B", 1: "B", 2: "B", 3: "B"}},
    )
    st_zimo.hands[0] = list(hand_14)
    sc_zimo = SichuanBloodScoring({"base_score": 1, "zimo_rule": "add_fan", "gang_shang_hua_rule": "as_zimo"})
    res_zimo = sc_zimo.score_win(st_zimo, 0, "5W", "zimo", None, flags)
    names_zimo = {i["name"] for i in res_zimo["items"]}
    assert "杠上开花" in names_zimo and "自摸加番" in names_zimo
    assert st_zimo.scores[1] < 100 and st_zimo.scores[2] < 100 and st_zimo.scores[3] < 100
    assert sum(st_zimo.scores.values()) == 400

    # Mode 2: as_dianpao -> only Seat 1 (ming-gang feeder) pays, no 自摸加番
    st_bao = TableState(
        round_id="gsh_bao",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={"winners": [], "ding_que": {0: "B", 1: "B", 2: "B", 3: "B"}},
    )
    st_bao.hands[0] = list(hand_14)
    sc_bao = SichuanBloodScoring({"base_score": 1, "zimo_rule": "add_fan", "gang_shang_hua_rule": "as_dianpao"})
    res_bao = sc_bao.score_win(st_bao, 0, "5W", "zimo", None, flags)
    names_bao = {i["name"] for i in res_bao["items"]}
    assert "杠上开花" in names_bao and "自摸加番" not in names_bao
    assert res_bao["from_seat"] == 1
    assert st_bao.scores[2] == 100 and st_bao.scores[3] == 100
    assert st_bao.scores[1] < 100 and st_bao.scores[0] > 100
    assert sum(st_bao.scores.values()) == 400


@pytest.mark.asyncio
async def test_no_ding_que_no_swap_three_single_win_end_to_end() -> None:
    """Linked override run: enable_ding_que=False + enable_swap_three=False + blood_battle_mode='single_win'."""
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id(
        "sichuan_blood",
        overrides={
            "enable_ding_que": False,
            "enable_swap_three": False,
            "blood_battle_mode": "single_win",
            "allow_multi_hu": False,
        },
    )
    assert rs.setup_phases == []
    assert rs.options["check_flower_pig"] is False
    assert rs.options["must_discard_missing_first"] is False

    for seed in (101, 202, 303, 404, 505):
        ctrls = {
            s: default_strategy_registry.create("greedy_shanten", seat=s, name=f"AI-{s}", seed=seed + s)
            for s in range(4)
        }
        engine = GameEngine(
            rule_set=rs,
            controllers=ctrls,
            pace=PaceController(mode=SimulationPaceMode.FAST),
        )
        settlement = await engine.run_round(seed=seed, round_id=f"linked_{seed}", dealer_seat=seed % 4)
        etypes = {e.event_type for e in engine.events}
        assert "swap_three" not in etypes
        assert "ding_que" not in etypes
        assert len(settlement.winners) <= 1
        assert sum(settlement.score_deltas.values()) == 0
        assert engine.state is not None and engine.state.total_tile_count() == 108
