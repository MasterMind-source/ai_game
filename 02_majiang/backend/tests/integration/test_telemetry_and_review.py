"""Integration tests for Step 5: LLM telemetry aggregation and post-round AI review."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from majiang.analytics.reviewer import generate_round_review
from majiang.api.app import app, session_manager
from majiang.players.realtime_llm import MockLLMClient


@pytest.mark.asyncio
async def test_telemetry_and_post_round_ai_review() -> None:
    with TestClient(app) as client:
        res = client.post(
            "/api/sessions",
            json={
                "rule_id": "sichuan_blood",
                "pace_mode": "slow",
                "delay_seconds": 0.0,
                "seed": 31415,
                "save_replay": False,
                "seats": [
                    {
                        "seat": 0,
                        "name": "LLM-Alpha",
                        "kind": "realtime_llm",
                        "llm_profile": "mock_demo",
                        "prompt_mode": "none",
                        "chat_enabled": True,
                        "custom_utterances": ["遥测测试发言"],
                        "chat_cooldown_turns": 2,
                    },
                    {"seat": 1, "name": "AI-2", "kind": "scripted_ai"},
                    {"seat": 2, "name": "AI-3", "kind": "scripted_ai"},
                    {"seat": 3, "name": "AI-4", "kind": "scripted_ai"},
                ],
            },
        )
        assert res.status_code == 200
        sid = res.json()["session_id"]

        finished_snap = None
        with client.websocket_connect(f"/ws/sessions/{sid}") as ws:
            ws.receive_json()
            for _ in range(1200):
                frame = ws.receive_json()
                snap = frame.get("snapshot")
                if snap and snap.get("status") == "finished":
                    finished_snap = snap
                    break

        assert finished_snap is not None
        telemetry = finished_snap.get("llm_telemetry")
        assert telemetry is not None
        assert len(telemetry["seats"]) == 1
        seat0_t = telemetry["seats"][0]
        assert seat0_t["seat"] == 0
        assert seat0_t["llm_calls"] > 0
        assert seat0_t["prompt_tokens"] > 0
        assert telemetry["totals"]["llm_calls"] == seat0_t["llm_calls"]

        sess = session_manager.get(sid)
        assert sess is not None

        mock_reviewer = MockLLMClient(
            responses=[
                {
                    "headline": "攻守兼备的一局血战",
                    "overall_summary": "本局节奏紧凑，Seat 0 开局定缺合理，中盘顺利推进听牌。",
                    "key_turning_points": ["中盘关键碰牌加速听牌", "尾盘稳守避免放炮"],
                    "seat_highlights": ["Seat 0 (LLM-Alpha): 牌效稳健", "Seat 1 (AI-2): 防守谨慎"],
                    "advice_for_next_round": "下局可更早留意对家副露花色以预判清一色。",
                }
            ]
        )
        review = await generate_round_review(sess, llm_client=mock_reviewer, focus_seat=0)
        assert review["headline"] == "攻守兼备的一局血战"
        assert len(review["key_turning_points"]) == 2
        assert review["token_usage"]["prompt_tokens"] > 0

        client.delete(f"/api/sessions/{sid}")
