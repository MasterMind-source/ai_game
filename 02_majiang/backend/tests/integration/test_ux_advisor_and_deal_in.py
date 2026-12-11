"""Integration & unit tests for GPT family metadata, partial cheat patch, standalone deal-in warning, and plain-spoken strategy advisor."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from majiang.api.app import app
from majiang.cheat.advisor import DecisionAdvisor
from majiang.cheat.vision import CheatPermissions, CheatVisionService
from majiang.core.state import TableState
from majiang.core.types import Action, ActionType


def test_meta_family_catalog_includes_gpt_family() -> None:
    with TestClient(app) as client:
        res = client.get("/api/meta")
        assert res.status_code == 200
        meta = res.json()

        strat_by_id = {x["strategy_id"]: x for x in meta["strategy_items"]}
        assert "sichuan_v1:gpt_6_1_sol" in strat_by_id
        gpt_strat = strat_by_id["sichuan_v1:gpt_6_1_sol"]
        assert gpt_strat["family_id"] == "openai"
        assert "GPT" in gpt_strat["family_label"]
        assert gpt_strat["model_label"] == "GPT 6.1 Sol"

        llm_by_id = {x["profile_id"]: x for x in meta["llm_profiles"]}
        for pid in ("default_fast", "default_reasoning"):
            assert pid in llm_by_id
            assert llm_by_id[pid]["family_id"] == "openai"
            assert "GPT" in llm_by_id[pid]["family_label"]


def test_cheat_permissions_partial_patch_preserves_existing() -> None:
    with TestClient(app) as client:
        create = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "pace_mode": "slow",
                "delay_seconds": 0.2,
                "start_paused": True,
                "allow_cheats": True,
                "seed": 777,
                "save_replay": False,
                "seats": [
                    {"seat": 0, "name": "master", "kind": "human"},
                    {"seat": 1, "name": "DeepSeek V4 Pro", "kind": "scripted_ai", "strategy_id": "greedy_shanten"},
                    {"seat": 2, "name": "Claude Sonnet 5.5", "kind": "scripted_ai", "strategy_id": "greedy_shanten"},
                    {"seat": 3, "name": "GPT 6.1 Sol", "kind": "scripted_ai", "strategy_id": "greedy_shanten"},
                ],
            },
        )
        assert create.status_code == 200
        sid = create.json()["session_id"]

        r1 = client.post(
            f"/api/sessions/{sid}/cheats",
            json={"enabled": True, "peek_opponent_hands": True, "peek_wall_count": 4},
        )
        assert r1.status_code == 200
        p1 = r1.json()["permissions"]
        assert p1["peek_opponent_hands"] is True
        assert p1["peek_wall_count"] == 4
        assert p1["deal_in_warning"] is False

        # Partial patch: only enable deal_in_warning -> existing flags must remain intact
        r2 = client.post(
            f"/api/sessions/{sid}/cheats",
            json={"deal_in_warning": True},
        )
        assert r2.status_code == 200
        body2 = r2.json()
        p2 = body2["permissions"]
        assert p2["deal_in_warning"] is True
        assert p2["peek_opponent_hands"] is True
        assert p2["peek_wall_count"] == 4
        assert body2["snapshot"]["cheat_used"] is True

        client.delete(f"/api/sessions/{sid}")


def test_cheat_vision_deal_in_map_rules_and_phases() -> None:
    state = TableState(
        round_id="deal_in_unit",
        rule_id="sichuan_blood",
        seed=42,
        rule_state={"ding_que": {0: "B", 1: "B", 2: "B", 3: "W"}, "winners": []},
    )
    state.hands[0] = [
        "1W", "2W", "3W", "4T", "5T", "6T",
        "7T", "8T", "9T", "2W", "2W", "5W", "9W", "9W",
    ]
    # Seat 1 (下家) waiting on 5W (standard hand)
    state.hands[1] = [
        "3W", "4W", "1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T", "8W", "8W",
    ]
    # Seat 2 (对家) waiting on 5W (dragon seven pairs: 4x 1T + 2x 2T + 2x 3T + 2x 4T + 2x 6T + 5W)
    state.hands[2] = [
        "1T", "1T", "1T", "1T", "2T", "2T", "3T", "3T", "4T", "4T", "6T", "6T", "5W",
    ]
    # Seat 3 (上家) has ding_que=W so CANNOT win on 5W even with complete shape
    state.hands[3] = list(state.hands[1])

    discard_legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("5W",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9W",)),
    ]
    seat_names = {0: "master", 1: "DeepSeek V4 Pro", 2: "Claude Sonnet 5.5", 3: "GPT 6.1 Sol"}

    # 1. Disabled -> empty deal_in_map
    v_off = CheatVisionService(CheatPermissions(enabled=True, deal_in_warning=False))
    ov_off = v_off.get_overlay(state, 0, legal_actions=discard_legal, seat_names=seat_names)
    assert ov_off["deal_in_map"] == {}

    # 2. Enabled -> multi-hu hits Seat 1 (下家) and Seat 2 (对家), skips Seat 3 (missing suit W)
    v_on = CheatVisionService(CheatPermissions(enabled=True, deal_in_warning=True))
    assert v_on.permissions.any_active() is True
    ov_on = v_on.get_overlay(
        state,
        0,
        legal_actions=discard_legal,
        rule_options={"allow_seven_pairs": True, "allow_dragon_seven_pairs": True, "allow_multi_hu": True},
        seat_names=seat_names,
    )
    assert "5W" in ov_on["deal_in_map"]
    assert "9W" not in ov_on["deal_in_map"]
    assert [(h["seat"], h["relation"]) for h in ov_on["deal_in_map"]["5W"]] == [
        (1, "下家"),
        (2, "对家"),
    ]

    # 3. Rule option allow_dragon_seven_pairs=False excludes Seat 2's dragon 7 pairs
    ov_no_dragon = v_on.get_overlay(
        state,
        0,
        legal_actions=discard_legal,
        rule_options={"allow_seven_pairs": True, "allow_dragon_seven_pairs": False},
        seat_names=seat_names,
    )
    assert [h["seat"] for h in ov_no_dragon["deal_in_map"]["5W"]] == [1]

    # 4. Winner skipped
    state.rule_state["winners"] = [1]
    ov_skip_winner = v_on.get_overlay(
        state,
        0,
        legal_actions=discard_legal,
        rule_options={"allow_seven_pairs": True, "allow_dragon_seven_pairs": True},
        seat_names=seat_names,
    )
    assert [h["seat"] for h in ov_skip_winner["deal_in_map"]["5W"]] == [2]
    state.rule_state["winners"] = []

    # 5. Non-discard phase (e.g., ding_que / peng+pass) -> empty deal_in_map
    non_discard = [
        Action(seat=0, action_type=ActionType.PASS),
        Action(seat=0, action_type=ActionType.PENG, tiles=("2W",)),
    ]
    ov_phase = v_on.get_overlay(state, 0, legal_actions=non_discard, seat_names=seat_names)
    assert ov_phase["deal_in_map"] == {}


@pytest.mark.asyncio
async def test_strategy_advisor_plain_copy_fair_vs_omniscient() -> None:
    advisor = DecisionAdvisor()
    state = TableState(
        round_id="adv_plain_test",
        rule_id="sichuan_blood",
        seed=99,
        wall=["3W", "6W", "2T", "8T"],
        rule_state={"ding_que": {0: "B", 1: "B", 2: "W", 3: "T"}, "winners": []},
    )
    state.hands[0] = [
        "1W", "2W", "3W", "4T", "5T", "6T",
        "7T", "8T", "9T", "2W", "2W", "5W", "9W", "9W",
    ]
    state.hands[1] = [
        "3W", "4W", "1T", "2T", "3T", "4T", "5T", "6T", "7T", "8T", "9T", "8W", "8W",
    ]
    state.hands[2] = ["1T"] * 13
    state.hands[3] = ["1B"] * 13
    legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("5W",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9W",)),
    ]
    seat_names = {0: "master", 1: "DeepSeek V4 Pro", 2: "Claude Sonnet 5.5", 3: "GPT 6.1 Sol"}

    for sid, expected_label in (
        ("sichuan_v1:claude_sonnet_5_5", "Claude Sonnet 5.5 策略"),
        ("sichuan_v1:gpt_6_1_sol", "GPT 6.1 Sol 策略"),
    ):
        fair = await advisor.advise(
            state,
            0,
            legal,
            omniscient=False,
            advisor_strategy_id=sid,
            seat_names=seat_names,
        )
        assert fair["available"] is True
        assert fair["visibility_scope"] == "fair"
        assert fair["advisor_strategy_id"] == sid
        assert fair["advisor_source_label"] == expected_label
        assert fair["danger_map"] == {}
        for field in ("action_headline", "why_plain", "next_plan", "explanation"):
            txt = fair[field]
            assert isinstance(txt, str) and txt.strip()
            assert "Seat " not in txt
            assert "向听=" not in txt
            assert "进张=" not in txt

    # Omniscient intercepts 5W deal-in to Seat 1 and recommends 9W with readable relation name
    omni = await advisor.advise(
        state,
        0,
        legal,
        omniscient=True,
        advisor_strategy_id="sichuan_v1:claude_sonnet_5_5",
        seat_names=seat_names,
    )
    assert omni["visibility_scope"] == "omniscient"
    assert omni["danger_map"] == {"5W": [1]}
    assert legal[omni["recommended_action_index"]].tiles == ("9W",)
    assert "Seat " not in omni["why_plain"]

    # Ding que action headline uses Chinese suit from metadata["suit"]
    dq_legal = [
        Action(seat=0, action_type=ActionType.DING_QUE, metadata={"suit": "B"}),
        Action(seat=0, action_type=ActionType.DING_QUE, metadata={"suit": "W"}),
    ]
    dq_res = await advisor.advise(
        state,
        0,
        dq_legal,
        omniscient=False,
        advisor_strategy_id="sichuan_v1:gpt_6_1_sol",
        seat_names=seat_names,
    )
    assert "门" in dq_res["action_headline"]
    assert "ding_que" not in dq_res["action_headline"]
