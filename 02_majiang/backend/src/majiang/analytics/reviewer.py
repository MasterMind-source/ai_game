"""On-demand post-round LLM review generator (AI 复盘本局)."""

from __future__ import annotations

import json
from typing import Any

from majiang.players.realtime_llm import (
    LLMClient,
    LLMProfile,
    OpenAICompatibleLLMClient,
    load_llm_profiles,
)

REVIEW_SYSTEM_PROMPT = """你是一位精通中国麻将（尤其是四川血战到底与大众麻将）的职业赛事解说与复盘教练。
请根据已结束这一局的真实结算明细、关键行牌事件流与四家表现，为玩家做一次高含金量的赛后复盘。

## 硬性要求
1. 只能依据提供的数据客观复盘，不要编造未发生的番型或事件。
2. 必须严格输出一个合法 JSON 对象，字段如下：
{
  "headline": "一句话总结本局核心看点（25字以内）",
  "overall_summary": "本局整体走势、节奏与胜负主线复盘（80-160字）",
  "key_turning_points": ["关键转折手1（结合巡数/座位/牌面说明）", "关键转折手2..."],
  "seat_highlights": ["Seat 0 (名字): 点评", "Seat 1 (名字): 点评"],
  "advice_for_next_round": "面向重点关注席位的下一局具体改进建议（60-120字）"
}
"""


def _extract_key_events(recent_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    important_types = {
        "ding_que",
        "peng",
        "chi",
        "gang_ming",
        "gang_an",
        "gang_bu",
        "rob_gang",
        "win",
        "chat",
        "exhaustive_draw",
    }
    highlights: list[dict[str, Any]] = []
    discards: list[dict[str, Any]] = []
    for ev in recent_events:
        et = ev.get("event_type")
        if et in important_types:
            highlights.append(
                {
                    "seq": ev.get("seq"),
                    "type": et,
                    "seat": ev.get("seat"),
                    "payload": ev.get("payload", {}),
                }
            )
        elif et == "discard":
            discards.append(
                {
                    "seq": ev.get("seq"),
                    "type": "discard",
                    "seat": ev.get("seat"),
                    "tile": (ev.get("payload") or {}).get("tile"),
                }
            )
    merged = highlights + discards[-12:]
    merged.sort(key=lambda x: int(x.get("seq") or 0))
    return merged[-30:]


def _resolve_review_client(
    profile_id: str | None,
    llm_client: LLMClient | None,
) -> tuple[LLMProfile, LLMClient]:
    if llm_client is not None:
        return LLMProfile(profile_id=profile_id or "custom", model="injected-llm"), llm_client

    profiles = load_llm_profiles()
    prof: LLMProfile | None = None
    if profile_id and profile_id != "mock_demo":
        prof = profiles.get(profile_id)
    if prof is None:
        for cand in profiles.values():
            if cand.is_key_configured():
                prof = cand
                break

    if prof is None or not prof.is_key_configured():
        raise ValueError("未检测到已配置的外部大模型 API，请先在「AI 模型接入中心」配置并测通。")

    client = OpenAICompatibleLLMClient(
        api_key=prof.resolved_api_key(),
        base_url=prof.base_url,
        api_key_env=prof.api_key_env,
    )
    return prof, client


async def generate_round_review(
    session: Any,
    *,
    profile_id: str | None = None,
    focus_seat: int | None = None,
    custom_note: str | None = None,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Generate a structured post-round AI review for a finished GameSession."""
    if session.settlement is None:
        raise ValueError("本局尚未结算，无法发起 AI 复盘。")

    prof, client = _resolve_review_client(profile_id, llm_client)
    st = session.engine.state
    settlement = session.settlement.to_dict()
    ding_que = st.rule_state.get("ding_que", {}) if st is not None else {}

    seats_summary = []
    for seat in range(4):
        cfg = session._resolved_configs[seat]
        seats_summary.append(
            {
                "seat": seat,
                "name": cfg.name,
                "kind": cfg.kind.value,
                "llm_profile": cfg.llm_profile if cfg.kind.value == "realtime_llm" else None,
                "ding_que": ding_que.get(seat),
                "score_delta": settlement["score_deltas"].get(str(seat), 0),
                "final_score": settlement["final_scores"].get(str(seat), 100),
                "won": seat in settlement["winners"],
            }
        )

    target_seat = focus_seat if focus_seat is not None else (session.human_seat if session.human_seat is not None else 0)
    payload: dict[str, Any] = {
        "rule_summary": session._build_rule_summary(),
        "seed": session.seed,
        "total_turns": settlement.get("total_turns", 0),
        "is_draw": settlement.get("is_draw", False),
        "cheated": settlement.get("cheated", False),
        "focus_seat": target_seat,
        "seats": seats_summary,
        "win_records": settlement.get("win_records", []),
        "gang_records": settlement.get("gang_records", []),
        "exhaustive_draw_info": settlement.get("exhaustive_draw_info"),
        "key_events": _extract_key_events(session.recent_events),
    }
    if custom_note and custom_note.strip():
        payload["user_focus_note"] = custom_note.strip()

    user_prompt = (
        "以下是刚结束的一局麻将结算数据与关键事件流，请输出复盘 JSON：\n"
        + json.dumps(payload, ensure_ascii=False, indent=2)
    )
    resp = await client.complete_json(
        system_prompt=REVIEW_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        model=prof.model,
        temperature=0.35,
        timeout_seconds=max(60.0, prof.timeout_seconds),
    )
    data = resp.data

    review = {
        "headline": str(data.get("headline") or "本局复盘完成").strip(),
        "overall_summary": str(data.get("overall_summary") or "").strip(),
        "key_turning_points": [
            str(x).strip() for x in (data.get("key_turning_points") or []) if str(x).strip()
        ][:5],
        "seat_highlights": [
            str(x).strip() for x in (data.get("seat_highlights") or []) if str(x).strip()
        ][:4],
        "advice_for_next_round": str(data.get("advice_for_next_round") or "").strip(),
        "focus_seat": target_seat,
        "profile_id": prof.profile_id,
        "model": prof.model,
        "latency_ms": resp.latency_ms,
        "token_usage": {
            "prompt_tokens": resp.prompt_tokens,
            "completion_tokens": resp.completion_tokens,
        },
    }
    session.latest_review = review
    return review
