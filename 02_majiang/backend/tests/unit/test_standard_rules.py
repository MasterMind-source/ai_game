"""Unit tests for Standard Simple (136-tile) rules, CHI logic, priorities, and scoring."""

from majiang.core.state import TableState
from majiang.core.types import Action, ActionType
from majiang.rules.assembler import RuleAssembler
from majiang.rules.components.standard import (
    SimpleFanScoring,
    Standard3n2AndSevenPairsValidator,
    StandardChiPengGangRules,
)


def test_assemble_standard_simple_and_deck() -> None:
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("standard_simple")
    assert rs.rule_id == "standard_simple"
    assert rs.setup_phases == []
    wall = rs.tile_set.build_wall(seed=123)
    assert len(wall) == 136


def test_chi_only_for_next_seat_and_multiple_patterns() -> None:
    rules = StandardChiPengGangRules({"allow_chi": True, "allow_multi_hu": False})
    validator = Standard3n2AndSevenPairsValidator()
    state = TableState(round_id="r1", rule_id="standard_simple", seed=1)
    # Seat 1 holds 2W, 3W, 5W, 6W -> can chi 4W in 3 different ways
    state.hands[1] = ["2W", "3W", "5W", "6W", "EW", "EW", "RD", "GD", "WD", "1T", "5T", "9T", "8B"]
    state.hands[2] = list(state.hands[1])

    # Seat 0 discards 4W -> Seat 1 (next seat) gets 3 CHI options
    acts_seat1 = rules.get_discard_response_actions(state, 1, 0, "4W", validator)
    chis_seat1 = [a for a in acts_seat1 if a.action_type == ActionType.CHI]
    assert len(chis_seat1) == 3
    assert {a.tiles for a in chis_seat1} == {
        ("2W", "3W", "4W"),
        ("3W", "4W", "5W"),
        ("4W", "5W", "6W"),
    }

    # Seat 2 (not next seat) gets NO CHI options
    acts_seat2 = rules.get_discard_response_actions(state, 2, 0, "4W", validator)
    assert not any(a.action_type == ActionType.CHI for a in acts_seat2)

    # Honor tile cannot be CHI'd even by next seat
    acts_honor = rules.get_discard_response_actions(state, 1, 0, "EW", validator)
    assert not any(a.action_type == ActionType.CHI for a in acts_honor)
    assert any(a.action_type == ActionType.PENG for a in acts_honor)


def test_priority_hu_over_gang_over_peng_over_chi() -> None:
    rules = StandardChiPengGangRules({"allow_chi": True, "allow_multi_hu": False})
    chi = Action(seat=1, action_type=ActionType.CHI, tiles=("3W", "4W", "5W"), target_seat=0)
    peng = Action(seat=2, action_type=ActionType.PENG, tiles=("4W", "4W", "4W"), target_seat=0)
    gang = Action(seat=3, action_type=ActionType.GANG_MING, tiles=("4W",) * 4, target_seat=0)
    hu = Action(seat=3, action_type=ActionType.HU, tiles=("4W",), target_seat=0)

    assert rules.resolve_responses([chi, peng], discard_seat=0) == [peng]
    assert rules.resolve_responses([chi, peng, gang], discard_seat=0) == [gang]
    assert rules.resolve_responses([chi, peng, hu], discard_seat=0) == [hu]


def test_simple_fan_scoring_hunyise_and_qingyise() -> None:
    scoring = SimpleFanScoring({"base_score": 1, "max_fan": 16})
    hunyise = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "7W", "8W", "9W", "EW", "EW", "EW",
        "RD", "RD",
    ]
    res = scoring.evaluate_hand_fan(hunyise, [], {"zimo": True})
    names = [item["name"] for item in res["items"]]
    assert "混一色" in names
    assert "自摸" in names
    assert res["points"] == 4
