"""Unit tests for Sichuan Blood rule assembly, fan scoring, gangs, draw checks, and chat gate."""

import pytest

from majiang.core.state import TableState
from majiang.core.tiles import SUITED_TILE_TYPES
from majiang.core.types import Action, ActionType, ControllerKind
from majiang.players.base import SeatConfig
from majiang.rules.assembler import RuleAssembler, RuleCompatibilityError
from majiang.rules.components.sichuan import (
    SichuanBloodScoring,
    SichuanMissingSuitValidator,
    SichuanPengGangOnlyRules,
)


def test_rule_assembler_sichuan_and_compatibility_errors() -> None:
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("sichuan_blood")
    assert rs.rule_id == "sichuan_blood"
    assert len(rs.tile_set.build_wall(seed=1)) == 108
    assert [p.name for p in rs.setup_phases] == ["swap_three", "ding_que"]

    # Invalid: ding_que with non-108 tile set
    with pytest.raises(RuleCompatibilityError):
        assembler.validate_spec(
            {
                "rule_id": "bad_rule",
                "tile_set": "tiles_136_standard",
                "setup_phases": ["ding_que"],
                "action_rules": "sichuan_peng_gang_only",
                "win_validator": "sichuan_missing_suit_validator",
                "scoring": "sichuan_blood_scoring",
                "round_flow": "blood_battle_until_one_left",
            }
        )

    # Invalid: missing_suit validator without ding_que setup
    with pytest.raises(RuleCompatibilityError):
        assembler.validate_spec(
            {
                "rule_id": "bad_rule_2",
                "tile_set": "tiles_108_suits",
                "setup_phases": [],
                "action_rules": "sichuan_peng_gang_only",
                "win_validator": "sichuan_missing_suit_validator",
                "scoring": "sichuan_blood_scoring",
                "round_flow": "blood_battle_until_one_left",
            }
        )


def test_chat_gating_only_allows_realtime_llm() -> None:
    with pytest.raises(ValueError):
        SeatConfig(seat=1, name="bot", kind=ControllerKind.SCRIPTED_AI, chat_enabled=True)
    with pytest.raises(ValueError):
        SeatConfig(seat=0, name="me", kind=ControllerKind.HUMAN, chat_enabled=True)

    ok_cfg = SeatConfig(
        seat=2, name="llm_bot", kind=ControllerKind.REALTIME_LLM, chat_enabled=True
    )
    assert ok_cfg.chat_enabled is True


def test_sichuan_fan_scoring_and_cap() -> None:
    scoring = SichuanBloodScoring({"base_score": 1, "max_fan": 16})

    # Ping Hu (0 fan -> 1 point)
    pinghu = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "2T", "3T", "4T", "6T", "7T", "8T",
        "5W", "5W",
    ]
    res = scoring.evaluate_hand_fan(pinghu, [])
    assert res["total_fan"] == 0
    assert res["points"] == 1

    # Qing Yi Se + Dui Dui Hu + 1 Gen -> 2 + 1 + 1 = 4 fan -> 16 points
    qing_duidui = [
        "1W", "1W", "1W", "3W", "3W", "3W",
        "5W", "5W", "5W", "9W", "9W",
    ]
    melds = [{"type": "gang_ming", "tiles": ["7W", "7W", "7W", "7W"]}]
    res2 = scoring.evaluate_hand_fan(qing_duidui, melds, {"zimo": True})
    assert res2["total_fan"] >= 5
    assert res2["multiplier"] == 16  # capped at max_fan=16

    # Long Qi Dui (3 fan -> 8 points)
    long_qidui = [
        "1W", "1W", "1W", "1W",
        "3W", "3W", "5W", "5W",
        "2T", "2T", "4T", "4T",
        "8T", "8T",
    ]
    res3 = scoring.evaluate_hand_fan(long_qidui, [])
    assert any(item["name"] == "龙七对" for item in res3["items"])
    assert res3["points"] == 8


def test_response_priority_and_multi_hu() -> None:
    rules = SichuanPengGangOnlyRules({"allow_multi_hu": True})
    proposals = [
        Action(seat=2, action_type=ActionType.PENG, tiles=("5W", "5W", "5W"), target_seat=0),
        Action(seat=3, action_type=ActionType.HU, tiles=("5W",), target_seat=0),
        Action(seat=1, action_type=ActionType.HU, tiles=("5W",), target_seat=0),
    ]
    resolved = rules.resolve_responses(proposals, discard_seat=0)
    assert [a.seat for a in resolved] == [1, 3]
    assert all(a.action_type == ActionType.HU for a in resolved)

    # Single-hu mode keeps only seat closest to discard_seat
    rules_single = SichuanPengGangOnlyRules({"allow_multi_hu": False})
    resolved_single = rules_single.resolve_responses(proposals, discard_seat=0)
    assert [a.seat for a in resolved_single] == [1]


def test_exhaustive_draw_cha_hua_zhu_cha_da_jiao_and_tui_shui() -> None:
    scoring = SichuanBloodScoring(
        {"base_score": 1, "max_fan": 16, "check_flower_pig": True, "check_ting": True}
    )
    validator = SichuanMissingSuitValidator()
    state = TableState(
        round_id="r_draw",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={
            "winners": [3],  # Seat 3 already won earlier
            "ding_que": {0: "B", 1: "B", 2: "B", 3: "W"},
            "gang_records": [],
        },
    )
    # Seat 0: Tenpai waiting on 3W / 6W (Qing Yi Se wait -> 4 pts)
    state.hands[0] = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "7W", "8W", "9W", "4W", "5W", "2W", "2W",
    ]
    # Seat 1: Not tenpai, not flower pig, previously got an an-gang (+2 from seat 0 and seat 2)
    state.hands[1] = [
        "1W", "3W", "5W", "7W", "9W",
        "1T", "3T", "5T", "7T", "9T",
        "2W", "4T", "6W",
    ]
    scoring.score_gang(state, seat=1, gang_type="gang_an", from_seat=None, tile="8T")
    # Before draw settlement: Seat 1 got +4 (from seats 0 and 2)
    assert state.scores[1] == 104

    # Seat 2: Flower pig (still holds 1B)
    state.hands[2] = [
        "1B", "1W", "2W", "3W", "4W", "5W",
        "6W", "7W", "8W", "9W", "2T", "2T", "5T",
    ]

    info = scoring.score_exhaustive_draw(state, validator, SUITED_TILE_TYPES)
    assert info["flower_pigs"] == [2]
    assert len(info["ting_map"]["0"]) > 0
    assert info["ting_map"]["1"] == []

    # Check zero-sum preserved across all 4 seats
    assert sum(state.scores.values()) == 400
    # Seat 1 must have refunded its gang money (tui_shui)
    assert any(t["reason"] == "tui_shui" and t["from_seat"] == 1 for t in info["transfers"])
    # Seat 2 must have paid cha_hua_zhu to Seat 0 and Seat 1
    pig_payments = [t for t in info["transfers"] if t["reason"] == "cha_hua_zhu"]
    assert len(pig_payments) == 2
    assert all(t["amount"] == 16 for t in pig_payments)
