"""Unit tests for Step 2: L2 structured_context fair isolation and orthogonal AI dimensions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from majiang.core.state import TableState
from majiang.core.types import Action, ActionType, ControllerKind
from majiang.players.base import SeatConfig
from majiang.players.realtime_llm import (
    LLMProfile,
    MockLLMClient,
    ObservationSerializer,
    RealtimeLLMController,
    build_decision_system_prompt,
    load_decision_presets,
)


def _build_fair_test_state() -> TableState:
    st = TableState(round_id="r_l2", rule_id="sichuan_blood", seed=7)
    st.turn_index = 14
    st.wall = ["7W", "8W", "9W", "1T"]  # private wall
    st.hands = {
        0: ["1W", "2W", "3W", "5T", "5T", "6T", "7T", "8T", "2B", "9B", "4W", "4W", "6W", "6W"],
        1: ["3B", "3B", "3B", "9T"],  # private opponent hand
        2: ["1T", "2T", "3T", "7B"],
        3: ["8B", "8B", "8B", "4T"],
    }
    st.melds = {
        0: [],
        1: [{"type": "gang_an", "tiles": ["7B", "7B", "7B", "7B"], "from_seat": 1}],  # private concealed gang!
        2: [{"type": "peng", "tiles": ["9W", "9W", "9W"], "from_seat": 0}],
        3: [],
    }
    st.discards = {
        0: ["1B", "3B"],
        1: ["5W", "5W", "5W", "5W"],  # 4x 5W seen -> dead tile
        2: ["2T", "2T", "2T"],  # 3x 2T seen -> scarce tile
        3: ["9W"],  # + Seat 2 peng 9W*3 -> 4x 9W dead
    }
    st.chat_history = [
        {"seat": 1, "name": "AI-2", "turn": 12, "text": "这把牌烂透了，别防我"},
    ]
    st.public_action_log = [
        {"turn": 11, "seat": 1, "action": "gang_an", "tile": "BACK"},
        {"turn": 12, "seat": 2, "action": "peng", "tile": "9W", "from_seat": 0},
        {"turn": 13, "seat": 3, "action": "discard", "tile": "9W"},
    ]
    st.rule_state = {
        "ding_que": {0: "B", 1: "W", 2: "T", 3: "W"},
        "winners": [],
    }
    return st


def test_l2_structured_context_fair_isolation_and_no_math_spoilers() -> None:
    st = _build_fair_test_state()
    legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("2B",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9B",)),
    ]
    obs = st.build_fair_observation(0, legal)
    text = ObservationSerializer.serialize(
        obs,
        chat_allowed=False,
        context_mode="structured_context",
        ignore_table_chat=False,
    )
    payload = json.loads(text[text.find("{") :])

    assert payload["context_mode"] == "structured_context"
    assert payload["missing_suit_remaining_in_hand"] == 2
    assert "W(万)" in payload["my_hand_by_suit"]
    assert "B(筒)" in payload["my_hand_by_suit"]

    # Opponent gang_an is strictly masked and NEVER counted in visible counts
    assert payload["seats_overview"]["Seat 1"]["public_melds"] == ["gang_an:BACK-BACK-BACK-BACK"]
    assert "7B" not in text  # Seat 1's concealed gang 7B must NEVER appear anywhere!
    assert "BACK×4" in payload["recent_public_actions"][0]

    # Public dead/scarce tile counting is accurate
    vis = payload["public_tile_visibility"]
    assert any("5W" in t for t in vis["dead_tiles_4_seen"])
    assert any("9W" in t for t in vis["dead_tiles_4_seen"])
    assert any("2T" in t for t in vis["scarce_tiles_3_seen"])

    # L2 structured_context must NOT compute shanten/ukeire/recommended discard
    assert "shanten" not in text.lower()
    assert "ukeire" not in text.lower()


def test_seat_config_rejects_removed_l1_minimal_raw() -> None:
    with pytest.raises(ValueError, match="context_mode"):
        SeatConfig(
            seat=1,
            name="AI-1",
            kind=ControllerKind.REALTIME_LLM,
            context_mode="minimal_raw",
        )


@pytest.mark.asyncio
async def test_orthogonal_prompt_mode_and_ignore_table_chat(tmp_path: Path) -> None:
    presets = load_decision_presets()
    assert "sichuan_defensive" in presets

    # Prompt mode 'none' excludes strategy presets
    sys_none = build_decision_system_prompt(
        prompt_mode="none", decision_preset_id="sichuan_defensive"
    )
    assert "川麻稳健防点炮" not in sys_none

    # Prompt mode 'preset' hot-loads preset markdown
    custom_dir = tmp_path / "decision_presets"
    custom_dir.mkdir()
    (custom_dir / "hot_test.md").write_text("# 热加载测试流派\n专打清一色。", encoding="utf-8")
    sys_preset = build_decision_system_prompt(
        prompt_mode="preset",
        decision_preset_id="hot_test",
        presets_dir=custom_dir,
    )
    assert "热加载测试流派" in sys_preset
    assert "专打清一色" in sys_preset

    # ignore_table_chat=True strips opponent chat from prompt while ignore_table_chat=False keeps it
    st = _build_fair_test_state()
    legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("2B",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9B",)),
    ]
    obs = st.build_fair_observation(0, legal)

    mock_ignored = MockLLMClient(responses=[{"action_index": 0, "reasoning_summary": "ok", "utterance": None}])
    ctrl_ignored = RealtimeLLMController(
        SeatConfig(
            seat=0,
            name="QuietFocus",
            kind=ControllerKind.REALTIME_LLM,
            chat_enabled=False,
            ignore_table_chat=True,
        ),
        client=mock_ignored,
        profile=LLMProfile(profile_id="m", model="m"),
    )
    await ctrl_ignored.decide(obs)
    assert "这把牌烂透了" not in mock_ignored.call_history[0]["user_prompt"]
    assert '"table_chat_ignored": true' in mock_ignored.call_history[0]["user_prompt"]

    mock_listen = MockLLMClient(responses=[{"action_index": 1, "reasoning_summary": "ok", "utterance": "别装啦"}])
    ctrl_listen = RealtimeLLMController(
        SeatConfig(
            seat=0,
            name="SocialPlayer",
            kind=ControllerKind.REALTIME_LLM,
            prompt_mode="preset",
            decision_preset_id="sichuan_aggressive",
            chat_enabled=True,
            ignore_table_chat=False,
        ),
        client=mock_listen,
        profile=LLMProfile(profile_id="m", model="m"),
    )
    res = await ctrl_listen.decide(obs)
    assert "这把牌烂透了" in mock_listen.call_history[0]["user_prompt"]
    assert "川麻激进做大牌" in ctrl_listen.system_prompt
    assert res.utterance == "别装啦"
