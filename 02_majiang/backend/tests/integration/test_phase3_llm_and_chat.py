"""Integration tests for Phase 3: Realtime LLM + Chat + Scripted AI mixed matches."""

import json
from pathlib import Path
from typing import Any

import pytest

from majiang.analytics.recorder import ReplayRecorder
from majiang.core.engine import GameEngine
from majiang.core.types import ControllerKind
from majiang.players.base import SeatConfig
from majiang.players.realtime_llm import (
    ChatPolicy,
    LLMProfile,
    MockLLMClient,
    RealtimeLLMController,
)
from majiang.players.scripted import default_strategy_registry
from majiang.rules.assembler import RuleAssembler


def _smart_mock_handler(seat_label: str, *, talk: bool) -> Any:
    """Mock LLM handler that parses legal_actions from prompt, picks HU if present, and chats."""
    counter = {"n": 0}

    def _handle(_system: str, user_prompt: str) -> dict[str, Any]:
        counter["n"] += 1
        # Parse payload JSON embedded in user prompt
        json_start = user_prompt.find("{")
        payload = json.loads(user_prompt[json_start:])
        legal_strs: list[str] = payload["legal_actions"]

        chosen_idx = 0
        for i, line in enumerate(legal_strs):
            if "[HU]" in line:
                chosen_idx = i
                break

        utterance = None
        if talk and payload.get("chat_allowed"):
            utterance = f"{seat_label}第{counter['n']}手出牌，稳扎稳打！"

        return {
            "action_index": chosen_idx,
            "reasoning_summary": f"{seat_label}选择动作 #{chosen_idx}",
            "utterance": utterance,
        }

    return _handle


@pytest.mark.asyncio
async def test_mixed_table_realtime_llm_with_chat_and_scripted_ai(tmp_path: Path) -> None:
    """Seat 0 & Seat 1: Realtime LLM (Seat 0 chat ON, Seat 1 pure AI chat OFF).
    Seat 2 & Seat 3: Scripted AI (greedy_shanten & balanced_defensive, chat strictly OFF)."""
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("sichuan_blood")

    client0 = MockLLMClient(handler=_smart_mock_handler("茶馆老友", talk=True))
    # Even though client1 tries to emit utterances, chat_enabled=False must block all of them!
    client1 = MockLLMClient(handler=_smart_mock_handler("沉默高手", talk=True))

    ctrl0 = RealtimeLLMController(
        SeatConfig(
            seat=0,
            name="LLM-Chat-0",
            kind=ControllerKind.REALTIME_LLM,
            chat_enabled=True,
            persona_id="friendly_casual",
        ),
        client=client0,
        profile=LLMProfile(profile_id="mock", model="mock-chat"),
        chat_policy=ChatPolicy(enabled=True, persona_id="friendly_casual", cooldown_turns=3),
    )
    ctrl1 = RealtimeLLMController(
        SeatConfig(
            seat=1,
            name="LLM-Pure-1",
            kind=ControllerKind.REALTIME_LLM,
            chat_enabled=False,
        ),
        client=client1,
        profile=LLMProfile(profile_id="mock", model="mock-pure"),
    )
    ctrl2 = default_strategy_registry.create("greedy_shanten", seat=2, seed=102)
    ctrl3 = default_strategy_registry.create("balanced_defensive", seat=3, seed=103)

    replay_path = tmp_path / "mixed_llm_chat.jsonl"
    recorder = ReplayRecorder(replay_path)
    recorder.write_header({"rule_id": "sichuan_blood", "mode": "mixed_llm_scripted"})

    engine = GameEngine(
        rule_set=rs,
        controllers={0: ctrl0, 1: ctrl1, 2: ctrl2, 3: ctrl3},
        event_listeners=[recorder.append_event],
    )
    settlement = await engine.run_round(seed=555, round_id="llm_mix_001")
    recorder.write_settlement(settlement.to_dict())

    assert engine.state is not None
    assert engine.state.total_tile_count() == 108
    assert sum(settlement.score_deltas.values()) == 0

    chat_events = [e for e in engine.events if e.event_type == "chat"]
    # Seat 0 (chat_enabled=True) must have spoken at least once
    assert len(chat_events) > 0
    # ONLY Seat 0 is allowed to appear in chat events (Seat 1/2/3 must have zero chat events)
    assert all(e.seat == 0 for e in chat_events)

    # Verify Seat 1 saw Seat 0's chat messages inside its prompt context (table psychology context)
    saw_seat0_chat = any(
        "茶馆老友" in call["user_prompt"] for call in client1.call_history
    )
    assert saw_seat0_chat

    # Verify telemetry and replay persistence
    assert ctrl0.stats.llm_calls > 0
    assert ctrl0.stats.chat_messages == len(chat_events)
    assert ctrl1.stats.chat_messages == 0

    loaded = ReplayRecorder.load(replay_path)
    assert any(e["event_type"] == "chat" for e in loaded["events"])
    assert len(loaded["settlements"]) == 1


@pytest.mark.asyncio
async def test_llm_fault_injection_full_round_never_crashes() -> None:
    """Inject intermittent invalid JSON and timeouts into a RealtimeLLM seat during a real round."""
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("sichuan_blood")

    call_idx = {"i": 0}

    def flaky_handler(_sys: str, _user: str) -> dict[str, Any]:
        call_idx["i"] += 1
        if call_idx["i"] % 3 == 0:
            raise TimeoutError("Simulated network flake")
        if call_idx["i"] % 3 == 1:
            return {"action_index": 9999, "reasoning_summary": "bad index"}
        return {"action_index": 0, "reasoning_summary": "valid"}

    flaky_client = MockLLMClient(handler=flaky_handler)
    ctrl0 = RealtimeLLMController(
        SeatConfig(seat=0, name="FlakyLLM", kind=ControllerKind.REALTIME_LLM),
        client=flaky_client,
        profile=LLMProfile(profile_id="mock", model="flaky", fallback_strategy="greedy_shanten"),
        max_retries=1,
    )
    controllers = {
        0: ctrl0,
        1: default_strategy_registry.create("greedy_shanten", seat=1, seed=1),
        2: default_strategy_registry.create("greedy_shanten", seat=2, seed=2),
        3: default_strategy_registry.create("random_valid", seat=3, seed=3),
    }

    engine = GameEngine(rule_set=rs, controllers=controllers)
    settlement = await engine.run_round(seed=888, round_id="flaky_test")
    assert engine.state is not None
    assert engine.state.total_tile_count() == 108
    assert sum(settlement.score_deltas.values()) == 0
    assert ctrl0.stats.fallbacks > 0
