"""Tests for Step 3: Dual/tri-engine AI Advisor, prompt modes, tile Q&A, permissions, and in-flight cancel."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from majiang.api.app import app, session_manager
from majiang.api.schemas import CreateSessionRequest, SeatSpecSchema
from majiang.api.session import GameSession
from majiang.cheat.advisor import DecisionAdvisor, build_advisor_system_prompt
from majiang.core.state import TableState
from majiang.core.types import Action, ActionType, ControllerKind, SimulationPaceMode
from majiang.players.realtime_llm import LLMProfile, MockLLMClient, load_advisor_presets
from majiang.rules.assembler import RuleAssembler


def _make_advisor_state() -> tuple[TableState, list[Action]]:
    state = TableState(
        round_id="adv_upgrade",
        rule_id="sichuan_blood",
        seed=11,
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
    state.melds[2] = [{"type": "gang_an", "tiles": ["7B", "7B", "7B", "7B"], "from_seat": 2}]
    state.hands[2] = ["1T"] * 10
    state.hands[3] = ["1B"] * 13

    legal = [
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("5W",)),
        Action(seat=0, action_type=ActionType.DISCARD, tiles=("9W",)),
    ]
    return state, legal


@pytest.mark.asyncio
async def test_advisor_fair_vs_omniscient_llm_and_hybrid_with_tile_question() -> None:
    presets = load_advisor_presets()
    assert "coach_teacher" in presets

    sys_none = build_advisor_system_prompt(prompt_mode="none", advisor_preset_id="coach_teacher")
    assert "教学教练" not in sys_none
    sys_preset = build_advisor_system_prompt(prompt_mode="preset", advisor_preset_id="coach_teacher")
    assert "教学教练" in sys_preset

    state, legal = _make_advisor_state()
    advisor = DecisionAdvisor()

    # 1) Local algo with question_tile
    local_res = await advisor.advise(
        state, 0, legal, omniscient=True, engine="local_algo", question_tile="5W"
    )
    assert local_res["engine_actual"] == "local_algo"
    assert local_res["tile_verdict"] is not None
    assert "不建议" in local_res["tile_verdict"]

    # 2) Hybrid fair mode -> MUST NOT leak Seat 1's concealed gang 7B or opponent hand or wall!
    mock_fair = MockLLMClient(
        responses=[
            {
                "recommended_action_index": 0,
                "explanation": "公平视角下打五万听牌效率最优。",
                "win_rate_hint": "进攻占优",
                "tile_verdict": "五万是当前孤张，打出最优。",
                "alternatives": ["打九万拆对子次之"],
                "danger_tiles": [],
            }
        ]
    )
    fair_res = await advisor.advise(
        state,
        0,
        legal,
        omniscient=False,
        engine="hybrid",
        llm_profile=LLMProfile(profile_id="mock_p", model="mock-gpt"),
        llm_client=mock_fair,
        prompt_mode="preset",
        advisor_preset_id="coach_teacher",
        question_tile="5W",
    )
    assert fair_res["engine_actual"] == "hybrid"
    assert fair_res["used_fallback"] is False
    assert fair_res["tile_verdict"] == "五万是当前孤张，打出最优。"
    assert "教学教练" in mock_fair.call_history[0]["system_prompt"]
    sent_fair = mock_fair.call_history[0]["user_prompt"]
    assert "omniscient_info" not in sent_fair
    assert "7B" not in sent_fair
    assert "local_algo_math_summary" in sent_fair

    # 3) Pure LLM omniscient mode -> receives omniscient_info, does NOT receive local_algo_math_summary
    mock_omni = MockLLMClient(
        responses=[
            {
                "recommended_action_index": 1,
                "explanation": "全知视角发现打五万会点炮 Seat 1，改打九万保命。",
                "win_rate_hint": "避炮优先",
                "tile_verdict": "打五万直接点炮，绝对不能打。",
                "alternatives": [],
                "danger_tiles": ["5W"],
            }
        ]
    )
    omni_res = await advisor.advise(
        state,
        0,
        legal,
        omniscient=True,
        engine="llm",
        llm_profile=LLMProfile(profile_id="mock_p", model="mock-gpt"),
        llm_client=mock_omni,
        prompt_mode="none",
        question_tile="5W",
    )
    assert omni_res["engine_actual"] == "llm"
    assert omni_res["recommended_action_index"] == 1
    sent_omni = mock_omni.call_history[0]["user_prompt"]
    assert "omniscient_info" in sent_omni
    assert "local_algo_math_summary" not in sent_omni

    # 4) LLM error gracefully degrades to local_algo
    mock_err = MockLLMClient(responses=[RuntimeError("network down")])
    fb_res = await advisor.advise(
        state,
        0,
        legal,
        omniscient=False,
        engine="hybrid",
        llm_profile=LLMProfile(profile_id="mock_p", model="mock-gpt"),
        llm_client=mock_err,
    )
    assert fb_res["used_fallback"] is True
    assert fb_res["engine_actual"] == "local_algo"


@pytest.mark.asyncio
async def test_always_on_advisor_cancels_inflight_when_human_acts_early(tmp_path: Path) -> None:
    req = CreateSessionRequest(
        rule_id="sichuan_blood",
        pace_mode=SimulationPaceMode.SLOW,
        delay_seconds=0.0,
        allow_cheats=True,
        advisor_config={
            "enabled": True,
            "decision_advisor": True,
            "advisor_omniscient": False,
            "advisor_engine": "hybrid",
            "advisor_trigger_mode": "always_on",
        },
        seed=555,
        save_replay=False,
        seats=[
            SeatSpecSchema(seat=0, name="master", kind=ControllerKind.HUMAN),
            SeatSpecSchema(seat=1, name="AI-1", kind=ControllerKind.SCRIPTED_AI),
            SeatSpecSchema(seat=2, name="AI-2", kind=ControllerKind.SCRIPTED_AI),
            SeatSpecSchema(seat=3, name="AI-3", kind=ControllerKind.SCRIPTED_AI),
        ],
    )
    sess = GameSession("cancel_test", req, RuleAssembler(), tmp_path)

    # Monkeypatch advisor.advise with a slow coroutine to test cancellation
    started = asyncio.Event()

    async def slow_advise(*_args, **_kwargs):
        started.set()
        await asyncio.sleep(5.0)
        return {"available": True, "recommended_action_index": 0}

    sess.advisor.advise = slow_advise  # type: ignore[method-assign]
    sess.start()
    try:
        # Wait until human controller is waiting and slow advisor started
        for _ in range(100):
            hctrl = sess._get_human_controller()
            if hctrl and hctrl.is_waiting and started.is_set():
                break
            await asyncio.sleep(0.02)

        assert started.is_set()
        assert sess.advisor_thinking is True

        # Human acts immediately WITHOUT waiting for slow advisor!
        sess.submit_human_action_index(0)
        await asyncio.sleep(0.05)

        assert sess.advisor_stats.cancelled >= 1
        assert sess.latest_advice is None
    finally:
        await sess.stop()


@pytest.mark.asyncio
async def test_always_on_advisor_rapid_turns_never_overwrite_newer_turn_with_stale_result(
    tmp_path: Path,
) -> None:
    """Consecutive rapid human actions cancel prior always_on advice; stale results never clobber new turn."""
    req = CreateSessionRequest(
        rule_id="sichuan_blood",
        pace_mode=SimulationPaceMode.SLOW,
        delay_seconds=0.0,
        allow_cheats=True,
        advisor_config={
            "enabled": True,
            "decision_advisor": True,
            "advisor_omniscient": False,
            "advisor_engine": "hybrid",
            "advisor_trigger_mode": "always_on",
        },
        seed=777,
        save_replay=False,
        seats=[
            SeatSpecSchema(seat=0, name="master", kind=ControllerKind.HUMAN),
            SeatSpecSchema(seat=1, name="AI-1", kind=ControllerKind.SCRIPTED_AI),
            SeatSpecSchema(seat=2, name="AI-2", kind=ControllerKind.SCRIPTED_AI),
            SeatSpecSchema(seat=3, name="AI-3", kind=ControllerKind.SCRIPTED_AI),
        ],
    )
    sess = GameSession("rapid_race_test", req, RuleAssembler(), tmp_path)

    call_idx = 0
    started_events = [asyncio.Event(), asyncio.Event(), asyncio.Event()]
    release_turn3 = asyncio.Event()

    async def staged_advise(*_args, **_kwargs):
        nonlocal call_idx
        idx = call_idx
        call_idx += 1
        if idx < len(started_events):
            started_events[idx].set()
        if idx < 2:
            # First two turns are slow and should be cancelled when human acts rapidly
            await asyncio.sleep(5.0)
            return {
                "available": True,
                "recommended_action_index": 0,
                "explanation": f"STALE_TURN_{idx}",
                "latency_ms": 5000.0,
            }
        # Third turn waits until we verify earlier cancellations didn't clobber advisor_thinking
        await release_turn3.wait()
        return {
            "available": True,
            "recommended_action_index": 0,
            "explanation": "FRESH_TURN_3",
            "latency_ms": 12.0,
        }

    sess.advisor.advise = staged_advise  # type: ignore[method-assign]
    sess.start()
    try:
        # Turn 1 (swap_three): wait for advisor #0 to start, then act immediately
        await asyncio.wait_for(started_events[0].wait(), timeout=3.0)
        sess.submit_human_action_index(0)

        # Turn 2 (ding_que): wait for advisor #1 to start, then act immediately
        await asyncio.wait_for(started_events[1].wait(), timeout=3.0)
        sess.submit_human_action_index(0)

        # Turn 3 (first self discard): wait for advisor #2 to start
        await asyncio.wait_for(started_events[2].wait(), timeout=3.0)
        # Allow event loop ticks for prior cancellations to unwind; Turn 3 MUST still be thinking!
        await asyncio.sleep(0.05)
        assert sess.advisor_thinking is True
        assert sess.latest_advice is None

        # Also simulate an out-of-band stale refresh_advice holding an old expected_req_seq
        stale_out = await sess.refresh_advice(expected_req_seq=1)
        assert stale_out is None
        assert sess.latest_advice is None

        # Complete Turn 3 advisor
        release_turn3.set()
        for _ in range(100):
            if sess.latest_advice is not None and not sess.advisor_thinking:
                break
            await asyncio.sleep(0.02)

        assert sess.latest_advice is not None
        assert sess.latest_advice["explanation"] == "FRESH_TURN_3"
        assert sess.advisor_thinking is False
        assert sess.advisor_stats.cancelled == 2
    finally:
        await sess.stop()


def test_post_advice_permission_escalation_blocked() -> None:
    with TestClient(app) as client:
        r = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "allow_cheats": True,
                "delay_seconds": 0.0,
                "save_replay": False,
                "seats": [
                    {"seat": 0, "name": "master", "kind": "human"},
                    {"seat": 1, "name": "AI-1", "kind": "scripted_ai"},
                    {"seat": 2, "name": "AI-2", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-3", "kind": "scripted_ai"},
                ],
            },
        )
        sid = r.json()["session_id"]

        # Enable fair advisor (on_demand), omniscient OFF
        client.post(
            f"/api/sessions/{sid}/cheats",
            json={
                "enabled": True,
                "decision_advisor": True,
                "advisor_omniscient": False,
                "advisor_engine": "local_algo",
                "advisor_trigger_mode": "on_demand",
            },
        )
        # Escalating to omniscient via POST /advice MUST return 403
        r_forbid = client.post(
            f"/api/sessions/{sid}/advice",
            json={"omniscient": True, "question_tile": "1W"},
        )
        assert r_forbid.status_code == 403

        # Fair POST /advice succeeds
        r_ok = client.post(
            f"/api/sessions/{sid}/advice",
            json={"omniscient": False, "question_tile": "1W"},
        )
        assert r_ok.status_code == 200
        sess = session_manager.get(sid)
        assert sess is not None and sess.cheat_used is True

        client.delete(f"/api/sessions/{sid}")
