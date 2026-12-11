"""Unit tests for granular, individually toggleable Sichuan Blood rules."""

from majiang.core.state import TableState
from majiang.core.types import ActionType
from majiang.rules.assembler import RuleAssembler
from majiang.rules.components.sichuan import (
    SichuanBloodScoring,
    SichuanMissingSuitValidator,
    SichuanPengGangOnlyRules,
    SwapThreeSetupPhase,
)
from majiang.rules.options import get_sichuan_option_schema


def test_option_schema_has_five_groups() -> None:
    schema = get_sichuan_option_schema()
    assert [g["group_id"] for g in schema] == ["setup", "play", "scoring", "gang", "flow"]


def test_dynamic_assembly_disables_swap_three_ding_que_and_switches_single_win() -> None:
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id(
        "sichuan_blood",
        overrides={
            "enable_swap_three": False,
            "enable_ding_que": False,
            "blood_battle_mode": "single_win",
        },
    )
    assert rs.setup_phases == []
    assert rs.round_flow.name == "single_win_ends_round"
    # Linked invariants auto-disabled when ding_que is off
    assert rs.options["must_discard_missing_first"] is False
    assert rs.options["check_flower_pig"] is False
    assert rs.options["gang_requires_non_missing"] is False


def test_swap_three_any_suit_allows_mixed_suit_combinations() -> None:
    phase = SwapThreeSetupPhase({"swap_three_mode": "any_suit", "swap_three_direction": "opposite"})
    hand = ["1W", "2W", "1T", "2T", "1B", "2B", "3B", "4B", "5B", "6B", "7B", "8B", "9B"]
    actions = phase._build_swap_actions(0, hand)
    assert any(a.metadata.get("suit") == "MIX" for a in actions)


def test_pass_hu_lock_scopes_and_rob_gang_toggle() -> None:
    validator = SichuanMissingSuitValidator({"enable_ding_que": True})
    state = TableState(
        round_id="r_lock",
        rule_id="sichuan_blood",
        seed=1,
        wall=["9T"] * 10,
        rule_state={
            "ding_que": {0: "B", 1: "B", 2: "W", 3: "T"},
            "missed_win_seats": {1},
            "missed_win_tiles": {1: {"3W"}},
        },
    )
    # Seat 1 waits on both 3W and 6W
    state.hands[1] = [
        "4W", "5W",
        "1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T",
        "9W", "9W",
    ]

    # 1. same_turn scope blocks both 3W and 6W
    rules_turn = SichuanPengGangOnlyRules({"enable_pass_hu_lock": True, "pass_hu_lock_scope": "same_turn"})
    assert not any(
        a.action_type == ActionType.HU
        for a in rules_turn.get_discard_response_actions(state, 1, 0, "6W", validator)
    )

    # 2. same_tile scope blocks 3W but allows 6W
    rules_tile = SichuanPengGangOnlyRules({"enable_pass_hu_lock": True, "pass_hu_lock_scope": "same_tile"})
    assert not any(
        a.action_type == ActionType.HU
        for a in rules_tile.get_discard_response_actions(state, 1, 0, "3W", validator)
    )
    assert any(
        a.action_type == ActionType.HU
        for a in rules_tile.get_discard_response_actions(state, 1, 0, "6W", validator)
    )

    # 3. Lock disabled -> even 3W can win
    rules_off = SichuanPengGangOnlyRules({"enable_pass_hu_lock": False})
    assert any(
        a.action_type == ActionType.HU
        for a in rules_off.get_discard_response_actions(state, 1, 0, "3W", validator)
    )

    # 4. allow_rob_gang=False suppresses rob_gang HU
    rules_no_rob = SichuanPengGangOnlyRules({"enable_pass_hu_lock": False, "allow_rob_gang": False})
    rob_acts = rules_no_rob.get_discard_response_actions(
        state, 1, 0, "3W", validator, is_rob_gang=True
    )
    assert [a.action_type for a in rob_acts] == [ActionType.PASS]


def test_zimo_rules_optional_fans_and_uncapped_max_fan() -> None:
    # Zhong Zhang (all ranks 2..8) + Men Qing (no open melds)
    hand = [
        "2W", "3W", "4W", "5W", "6W", "7W",
        "2T", "3T", "4T", "5T", "6T", "7T",
        "8T", "8T",
    ]

    # zimo_rule: add_fan -> 0 base + 1 zimo = 1 fan -> 2 pts
    s_fan = SichuanBloodScoring({"base_score": 1, "zimo_rule": "add_fan"})
    assert s_fan.evaluate_hand_fan(hand, [], {"zimo": True})["points"] == 2

    # zimo_rule: add_base -> 0 base = 1 pt + 1 base = 2 pts (on a 1-fan hand: 2 + 1 = 3 vs 4)
    duidui = ["2W", "2W", "2W", "3W", "3W", "3W", "5T", "5T", "5T", "7T", "7T", "7T", "8T", "8T"]
    s_base = SichuanBloodScoring({"base_score": 1, "zimo_rule": "add_base"})
    s_none = SichuanBloodScoring({"base_score": 1, "zimo_rule": "none"})
    assert s_fan.evaluate_hand_fan(duidui, [], {"zimo": True})["points"] == 4
    assert s_base.evaluate_hand_fan(duidui, [], {"zimo": True})["points"] == 3
    assert s_none.evaluate_hand_fan(duidui, [], {"zimo": True})["points"] == 2

    # Enable optional men_qing + zhong_zhang -> adds +2 fan -> 4 points on non-zimo
    s_variants = SichuanBloodScoring(
        {
            "fan_rules": {
                "men_qing": {"enabled": True, "fan": 1},
                "zhong_zhang": {"enabled": True, "fan": 1},
            }
        }
    )
    res_var = s_variants.evaluate_hand_fan(hand, [], {})
    names = [i["name"] for i in res_var["items"]]
    assert "门前清" in names and "中张" in names
    assert res_var["points"] == 4

    # Disable seven_pairs -> validator rejects 7 pairs
    val_no_7p = SichuanMissingSuitValidator({"fan_rules": {"seven_pairs": {"enabled": False, "fan": 2}}})
    seven_p = ["1W", "1W", "3W", "3W", "5W", "5W", "2T", "2T", "4T", "4T", "6T", "6T", "8T", "8T"]
    assert not val_no_7p.can_win(seven_p, [], {"missing_suit": "B"})

    # Uncapped max_fan=0 allows >16 multiplier
    qing_duidui = ["1W", "1W", "1W", "3W", "3W", "3W", "5W", "5W", "5W", "9W", "9W"]
    melds = [{"type": "gang_ming", "tiles": ["7W", "7W", "7W", "7W"]}]
    s_uncapped = SichuanBloodScoring({"max_fan": 0})
    assert s_uncapped.evaluate_hand_fan(qing_duidui, melds, {"zimo": True})["multiplier"] == 32


def test_call_transfer_gang_shang_hua_bao_and_immediate_gua_feng() -> None:
    scoring = SichuanBloodScoring(
        {
            "base_score": 1,
            "call_transfer": True,
            "gang_shang_hua_rule": "as_dianpao",
            "gua_feng_immediate_only": True,
        }
    )
    state = TableState(
        round_id="r_ct",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={"winners": [], "ding_que": {0: "B", 1: "B", 2: "B", 3: "B"}},
    )
    # 1. Immediate gua_feng=False (delayed bu_gang) earns 0
    delayed = scoring.score_gang(state, 0, "gang_bu", None, "2W", is_immediate=False)
    assert delayed["total_amount"] == 0
    assert state.scores == {0: 100, 1: 100, 2: 100, 3: 100}

    # 2. An-gang earns +6 (+2 from each of 3 opponents), then Seat 0 deals in gang_shang_pao to Seat 1
    an_rec = scoring.score_gang(state, 0, "gang_an", None, "3W", is_immediate=True)
    assert an_rec["total_amount"] == 6
    assert state.scores[0] == 106

    state.hands[1] = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "2T", "3T", "4T", "6T", "7T", "8T", "5W",
    ]
    win_ct = scoring.score_win(
        state,
        winner_seat=1,
        win_tile="5W",
        win_kind="dianpao",
        from_seat=0,
        extra_flags={"gang_shang_pao": True, "call_transfer_record": an_rec},
    )
    assert win_ct["call_transfer_amount"] == 6
    assert an_rec["transferred"] is True
    assert sum(state.scores.values()) == 400

    # 3. Point-gang flower with gang_shang_hua_rule="as_dianpao": only Seat 2 (who fed ming-gang) pays Seat 3
    state2 = TableState(
        round_id="r_gsh",
        rule_id="sichuan_blood",
        seed=1,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        rule_state={"winners": [], "ding_que": {0: "B", 1: "B", 2: "B", 3: "B"}},
    )
    state2.hands[3] = [
        "1W", "2W", "3W", "4W", "5W", "6W",
        "2T", "3T", "4T", "6T", "7T", "8T", "5W", "5W",
    ]
    scoring.score_win(
        state2,
        winner_seat=3,
        win_tile="5W",
        win_kind="zimo",
        from_seat=None,
        extra_flags={
            "gang_shang_hua": True,
            "last_gang_type": "gang_ming",
            "last_gang_from_seat": 2,
        },
    )
    # Seat 0 and Seat 1 must remain untouched at 100; only Seat 2 pays Seat 3
    assert state2.scores[0] == 100
    assert state2.scores[1] == 100
    assert state2.scores[2] < 100
    assert state2.scores[3] > 100
    assert sum(state2.scores.values()) == 400
