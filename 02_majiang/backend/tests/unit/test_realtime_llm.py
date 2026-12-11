"""Unit tests for LLM client JSON parsing, profiles, prompt serialization, retry/fallback, and chat gating."""

import pytest

from majiang.core.types import Action, ActionType, ControllerKind, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.realtime_llm import (
    ChatPolicy,
    LLMProfile,
    MockLLMClient,
    ObservationSerializer,
    RealtimeLLMController,
    extract_json_object,
    load_chat_personas,
    load_decision_system_prompt,
    load_llm_profiles,
)


def _sample_obs(turn: int = 5) -> PlayerObservation:
    legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("1W",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9B",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("5T",)),
    ]
    return PlayerObservation(
        seat=0,
        round_id="r_llm",
        turn_index=turn,
        hand=["1W", "2W", "3W", "5T", "6T", "7T", "9B", "2T", "2T", "4W", "5W", "6W", "8W", "8W"],
        melds={0: [], 1: [], 2: [], 3: []},
        discards={0: ["1B"], 1: ["9W"], 2: [], 3: []},
        wall_remaining=48,
        scores={0: 100, 1: 100, 2: 100, 3: 100},
        recent_chat=[{"seat": 1, "name": "LLM-1", "turn": 3, "text": "这把牌不错啊"}],
        rule_context={"ding_que": {0: "B", 1: "W", 2: "T", 3: "B"}, "winners": []},
        legal_actions=legal,
    )


def test_extract_json_object_handles_fences_and_prose() -> None:
    assert extract_json_object('{"action_index": 1}') == {"action_index": 1}
    fenced = '好的，我的选择如下：\n```json\n{"action_index": 2, "utterance": "碰！"}\n```'
    assert extract_json_object(fenced)["action_index"] == 2
    noisy = '思考完后决定 {"action_index": 0, "utterance": null} 以上。'
    assert extract_json_object(noisy)["action_index"] == 0

    with pytest.raises(ValueError):
        extract_json_object("no json at all")


def test_config_and_prompt_loaders() -> None:
    profiles = load_llm_profiles()
    assert "default_fast" in profiles
    assert "default_reasoning" in profiles

    personas = load_chat_personas()
    assert "calm_analyst" in personas
    assert "trash_talker" in personas

    sys_prompt = load_decision_system_prompt()
    assert "action_index" in sys_prompt


def test_observation_serializer_includes_indexed_actions_and_chat() -> None:
    obs = _sample_obs()
    text = ObservationSerializer.serialize(
        obs,
        chat_allowed=True,
        persona_context={"persona_id": "trash_talker", "name": "牌桌心理战"},
    )
    assert "0: [DISCARD] 打出 1W(一万)" in text
    assert "1: [DISCARD] 打出 9B(九筒)" in text
    assert "这把牌不错啊" in text
    assert '"chat_allowed": true' in text


@pytest.mark.asyncio
async def test_pure_ai_mode_strips_utterance_even_if_model_outputs_one() -> None:
    mock = MockLLMClient(
        responses=[
            {
                "action_index": 1,
                "reasoning_summary": "打掉缺门九筒",
                "utterance": "我不应该能说话！",
            }
        ]
    )
    ctrl = RealtimeLLMController(
        SeatConfig(seat=0, name="PureLLM", kind=ControllerKind.REALTIME_LLM, chat_enabled=False),
        client=mock,
        profile=LLMProfile(profile_id="test", model="mock-1"),
    )
    res = await ctrl.decide(_sample_obs())
    assert res.action.tiles == ("9B",)
    assert res.utterance is None
    assert res.used_fallback is False
    assert ctrl.stats.chat_messages == 0


@pytest.mark.asyncio
async def test_chat_mode_cooldown_and_length_cap() -> None:
    long_text = "这是一句非常非常非常非常非常非常非常非常非常非常非常长的话超过上限需要自动截断"
    mock = MockLLMClient(
        responses=[
            {"action_index": 1, "reasoning_summary": "打九筒", "utterance": long_text},
            {"action_index": 0, "reasoning_summary": "打一万", "utterance": "冷却中还想说"},
            {"action_index": 2, "reasoning_summary": "打五条", "utterance": "冷却结束了！"},
        ]
    )
    policy = ChatPolicy(enabled=True, persona_id="trash_talker", cooldown_turns=3, max_chars=20)
    ctrl = RealtimeLLMController(
        SeatConfig(
            seat=0,
            name="ChatLLM",
            kind=ControllerKind.REALTIME_LLM,
            chat_enabled=True,
            persona_id="trash_talker",
        ),
        client=mock,
        profile=LLMProfile(profile_id="test", model="mock-1"),
        chat_policy=policy,
    )

    # Turn 5: speaks, truncated to max_chars=20
    r1 = await ctrl.decide(_sample_obs(turn=5))
    assert r1.utterance is not None
    assert len(r1.utterance) == 20
    assert r1.utterance.endswith("…")

    # Turn 6: within cooldown (6 - 5 < 3) -> stripped!
    r2 = await ctrl.decide(_sample_obs(turn=6))
    assert r2.utterance is None

    # Turn 8: cooldown elapsed (8 - 5 >= 3) -> allowed again
    r3 = await ctrl.decide(_sample_obs(turn=8))
    assert r3.utterance == "冷却结束了！"
    assert ctrl.stats.chat_messages == 2


@pytest.mark.asyncio
async def test_invalid_index_retries_once_and_recovers() -> None:
    mock = MockLLMClient(
        responses=[
            {"action_index": 99, "reasoning_summary": "hallucinated index"},
            {"action_index": 1, "reasoning_summary": "corrected index", "utterance": None},
        ]
    )
    ctrl = RealtimeLLMController(
        SeatConfig(seat=0, name="RetryLLM", kind=ControllerKind.REALTIME_LLM),
        client=mock,
        profile=LLMProfile(profile_id="test", model="mock-1"),
        max_retries=1,
    )
    res = await ctrl.decide(_sample_obs())
    assert res.action.tiles == ("9B",)
    assert res.used_fallback is False
    assert ctrl.stats.retries == 1
    assert ctrl.stats.fallbacks == 0
    assert "上次输出无效" in mock.call_history[1]["user_prompt"]


@pytest.mark.asyncio
async def test_double_invalid_and_timeout_gracefully_fallback() -> None:
    # Case 1: Twice invalid -> fallback to greedy_shanten
    mock_bad = MockLLMClient(
        responses=[
            {"action_index": -1},
            {"action_index": "not_an_int"},
        ]
    )
    ctrl = RealtimeLLMController(
        SeatConfig(seat=0, name="BadLLM", kind=ControllerKind.REALTIME_LLM),
        client=mock_bad,
        profile=LLMProfile(profile_id="test", model="mock-1", fallback_strategy="greedy_shanten"),
        max_retries=1,
    )
    res = await ctrl.decide(_sample_obs())
    assert res.used_fallback is True
    assert res.utterance is None
    assert res.action in _sample_obs().legal_actions
    assert ctrl.stats.fallbacks == 1

    # Case 2: Single timeout recovers on retry; repeated timeouts exhaust max_retries then fallback
    mock_recover = MockLLMClient(
        responses=[TimeoutError("transient timeout"), {"action_index": 2, "reasoning_summary": "recovered"}]
    )
    ctrl_recover = RealtimeLLMController(
        SeatConfig(seat=0, name="RecoverLLM", kind=ControllerKind.REALTIME_LLM),
        client=mock_recover,
        profile=LLMProfile(profile_id="test", model="mock-1"),
        max_retries=1,
        retry_backoff_seconds=0.0,
    )
    res_rec = await ctrl_recover.decide(_sample_obs())
    assert res_rec.used_fallback is False
    assert res_rec.action.tiles == ("5T",)
    assert ctrl_recover.stats.retries == 1

    mock_timeout = MockLLMClient(responses=[TimeoutError("t1"), TimeoutError("t2")])
    ctrl2 = RealtimeLLMController(
        SeatConfig(seat=0, name="TimeoutLLM", kind=ControllerKind.REALTIME_LLM),
        client=mock_timeout,
        profile=LLMProfile(profile_id="test", model="mock-1"),
        max_retries=1,
        retry_backoff_seconds=0.0,
    )
    res2 = await ctrl2.decide(_sample_obs())
    assert res2.used_fallback is True
    assert ctrl2.stats.llm_calls == 2
    assert ctrl2.stats.retries == 1
    assert ctrl2.stats.fallbacks == 1
