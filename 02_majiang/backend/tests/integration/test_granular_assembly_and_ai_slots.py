"""Integration tests for granular Sichuan rule assembly via API/Engine and hot-swappable AI seat slots."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from majiang.api.app import app
from majiang.core.engine import GameEngine
from majiang.core.types import ControllerKind
from majiang.players.base import SeatConfig
from majiang.players.realtime_llm import (
    LLMProfile,
    MockLLMClient,
    RealtimeLLMController,
    load_ai_defaults,
    load_ai_presets,
    resolve_seat_utterances,
)
from majiang.players.scripted import default_strategy_registry
from majiang.rules.assembler import RuleAssembler


def test_ai_defaults_and_external_preset_and_speech_bank_loading(tmp_path: Path) -> None:
    defaults = load_ai_defaults()
    assert defaults["default_human_name"] == "master"
    assert defaults["default_persona_id"] is None
    assert defaults["default_chat_enabled"] is False
    assert defaults["default_ai_names"] == ["AI-1", "AI-2", "AI-3", "AI-4"]

    # Default speech bank loads from external YAML
    default_lines = resolve_seat_utterances()
    assert len(default_lines) >= 2

    # Custom seat utterances override speech bank cleanly
    custom = resolve_seat_utterances(["自定义台词A", "自定义台词B"])
    assert custom == ["自定义台词A", "自定义台词B"]

    # External preset YAML dynamically scanned without code changes
    preset_file = tmp_path / "my_bot.yaml"
    preset_file.write_text(
        """
preset_id: my_bot
name: "自定义预设"
kind: realtime_llm
chat_enabled: true
custom_utterances:
  - "预设专属发言！"
""",
        encoding="utf-8",
    )
    presets = load_ai_presets(tmp_path)
    assert "my_bot" in presets
    assert presets["my_bot"]["custom_utterances"] == ["预设专属发言！"]


@pytest.mark.asyncio
async def test_sichuan_no_swap_no_dingque_single_win_end_to_end() -> None:
    assembler = RuleAssembler()
    rs = assembler.assemble_by_id(
        "sichuan_blood",
        overrides={
            "enable_swap_three": False,
            "enable_ding_que": False,
            "enable_gang_scoring": False,
            "blood_battle_mode": "single_win",
            "zimo_rule": "add_base",
        },
    )
    controllers = {
        s: default_strategy_registry.create("greedy_shanten", seat=s, seed=200 + s)
        for s in range(4)
    }
    engine = GameEngine(rule_set=rs, controllers=controllers)
    settlement = await engine.run_round(seed=404, round_id="custom_sc_001")

    assert not any(e.event_type in ("swap_three", "ding_que") for e in engine.events)
    assert len(settlement.winners) <= 1  # single_win mode ends on first win
    assert sum(settlement.score_deltas.values()) == 0
    assert engine.state is not None
    assert engine.state.total_tile_count() == 108


@pytest.mark.asyncio
async def test_per_seat_decision_prompt_and_custom_utterances_isolation() -> None:
    """Two realtime LLM seats carry distinct custom prompts & utterances without leaking into each other."""
    client0 = MockLLMClient(
        handler=lambda _s, _u: {
            "action_index": 0,
            "reasoning_summary": "s0",
            "utterance": "席位0专属发言",
        }
    )
    client1 = MockLLMClient(
        handler=lambda _s, _u: {
            "action_index": 0,
            "reasoning_summary": "s1",
            "utterance": "席位1专属发言",
        }
    )

    ctrl0 = RealtimeLLMController(
        SeatConfig(
            seat=0,
            name="AI-1",
            kind=ControllerKind.REALTIME_LLM,
            decision_prompt_override="指令ALPHA：优先防守",
            chat_enabled=True,
            chat_style_override="风格ALPHA",
            custom_utterances=["席位0专属发言"],
            chat_cooldown_turns=1,
        ),
        client=client0,
        profile=LLMProfile(profile_id="mock", model="m0"),
        skip_single_action=False,
    )
    ctrl1 = RealtimeLLMController(
        SeatConfig(
            seat=1,
            name="AI-2",
            kind=ControllerKind.REALTIME_LLM,
            decision_prompt_override="指令BETA：全力进攻",
            chat_enabled=True,
            chat_style_override="风格BETA",
            custom_utterances=["席位1专属发言"],
            chat_cooldown_turns=1,
        ),
        client=client1,
        profile=LLMProfile(profile_id="mock", model="m1"),
        skip_single_action=False,
    )
    assert "指令ALPHA" in ctrl0.system_prompt
    assert "指令BETA" not in ctrl0.system_prompt
    assert "指令BETA" in ctrl1.system_prompt

    assembler = RuleAssembler()
    rs = assembler.assemble_by_id("sichuan_blood")
    ctrls = {
        0: ctrl0,
        1: ctrl1,
        2: default_strategy_registry.create("greedy_shanten", seat=2, seed=2),
        3: default_strategy_registry.create("greedy_shanten", seat=3, seed=3),
    }
    engine = GameEngine(rule_set=rs, controllers=ctrls)
    await engine.run_round(seed=606, round_id="slot_isolation")

    assert any("风格ALPHA" in c["user_prompt"] for c in client0.call_history)
    assert any("风格BETA" in c["user_prompt"] for c in client1.call_history)
    seat0_chats = [e.payload["text"] for e in engine.events if e.event_type == "chat" and e.seat == 0]
    seat1_chats = [e.payload["text"] for e in engine.events if e.event_type == "chat" and e.seat == 1]
    assert len(seat0_chats) > 0 and all(t == "席位0专属发言" for t in seat0_chats)
    assert len(seat1_chats) > 0 and all(t == "席位1专属发言" for t in seat1_chats)


def test_api_meta_and_session_with_rule_overrides_and_custom_seat_utterances() -> None:
    with TestClient(app) as client:
        meta = client.get("/api/meta").json()
        assert "sichuan_blood" in meta["rule_option_schemas"]
        assert meta["ai_defaults"]["default_human_name"] == "master"
        assert any(b["bank_id"] == "default" for b in meta["speech_banks"])

        create_res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "rule_overrides": {
                    "enable_swap_three": False,
                    "zimo_rule": "add_base",
                    "call_transfer": True,
                    "fan_rules": {"men_qing": {"enabled": True, "fan": 1}},
                },
                "pace_mode": "slow",
                "delay_seconds": 0.0,
                "seed": 909,
                "save_replay": False,
                "seats": [
                    {
                        "seat": 0,
                        "name": "AI-1",
                        "kind": "realtime_llm",
                        "chat_enabled": True,
                        "custom_utterances": ["定制测试发言-001"],
                        "chat_cooldown_turns": 1,
                    },
                    {"seat": 1, "name": "AI-2", "kind": "scripted_ai"},
                    {"seat": 2, "name": "AI-3", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-4", "kind": "scripted_ai"},
                ],
            },
        )
        assert create_res.status_code == 200
        body = create_res.json()
        sid = body["session_id"]
        assert body["snapshot"]["rule_options"]["enable_swap_three"] is False
        assert body["snapshot"]["rule_options"]["zimo_rule"] == "add_base"
        assert body["snapshot"]["rule_options"]["fan_rules"]["men_qing"]["enabled"] is True

        with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
            ws.receive_json()
            finished_snap = None
            for _ in range(1000):
                frame = ws.receive_json()
                snap = frame.get("snapshot")
                if snap and snap.get("status") == "finished":
                    finished_snap = snap
                    break

            assert finished_snap is not None
            chats = finished_snap["state"]["chat_history"]
            assert len(chats) > 0
            assert all(c["text"] == "定制测试发言-001" for c in chats)
            assert sum(finished_snap["settlement"]["score_deltas"].values()) == 0

        client.delete(f"/api/sessions/{sid}")
