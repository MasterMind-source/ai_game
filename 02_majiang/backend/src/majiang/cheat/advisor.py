"""Human AI Advisor: local_algo / llm / hybrid engines, prompt modes, tile Q&A, fair vs omniscient."""

from __future__ import annotations

import json
import asyncio
import time
from collections import Counter
from pathlib import Path
from typing import Any

from majiang.core.hand_eval import can_win_hand, estimate_shanten, find_waiting_tiles
from majiang.core.state import TableState
from majiang.core.tiles import STANDARD_TILE_TYPES, SUITED_TILE_TYPES, tile_display_zh
from majiang.core.types import Action, ActionType, ControllerKind
from majiang.players.base import SeatConfig
from majiang.players.realtime_llm.config_loader import load_advisor_presets
from majiang.players.realtime_llm.llm_client import (
    LLMClient,
    LLMProfile,
    OpenAICompatibleLLMClient,
    load_llm_profiles,
)
from majiang.players.realtime_llm.prompt_builder import (
    ObservationSerializer,
    format_action,
    format_tile,
)
from majiang.players.scripted.heuristics import GreedyShantenStrategy, _compute_ukeire
from majiang.players.scripted import default_strategy_registry

REPO_ROOT = Path(__file__).resolve().parents[4]

def _seat_relation_label(human_seat: int, target_seat: int, seat_names: dict[int, str] | None = None) -> str:
    rel = {1: "下家", 2: "对家", 3: "上家"}.get((target_seat - human_seat) % 4, "本家")
    return f"{rel}（{(seat_names or {}).get(target_seat, f'玩家{target_seat}')}）"


def load_advisor_system_prompt(prompt_path: str | Path | None = None) -> str:
    """Load base neutral prompt/assist_advisor.md."""
    p = Path(prompt_path) if prompt_path else (REPO_ROOT / "prompt" / "assist_advisor.md")
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    return (
        "你是本地人类玩家的麻将辅助决策军师。请严格根据提供的牌面与合法动作输出 JSON：\n"
        '{"recommended_action_index": 0, "alternatives": [], "win_rate_hint": "", '
        '"tile_verdict": null, "danger_tiles": [], "explanation": ""}'
    )


def build_advisor_system_prompt(
    *,
    prompt_mode: str = "none",
    advisor_preset_id: str | None = None,
    prompt_override: str | None = None,
    presets_dir: str | Path | None = None,
) -> str:
    """Compose advisor system prompt respecting prompt_mode ('none' vs 'preset')."""
    base = load_advisor_system_prompt()
    parts = [
        base,
        (
            "## 严格输出格式要求\n"
            "必须只输出一个合法 JSON 对象，字段如下：\n"
            "- `recommended_action_index`: 整数，必须在 legal_actions 合法索引范围内。\n"
            "- `explanation`: 字符串，清晰简明的中文战略解牌与理由（80-200字）。\n"
            "- `win_rate_hint`: 字符串，一句简短的当前局势评估（如“向听领先，进攻有利”）。\n"
            "- `tile_verdict`: 字符串或 null；若上下文包含 `user_question_tile`，必须先在此直接回答打这张牌的利弊评价，否则为 null。\n"
            "- `alternatives`: 数组，最多 2 个备选动作说明（每项为字符串）。\n"
            "- `danger_tiles`: 数组，重点提示的危险牌代码列表（没有则为空数组）。\n"
            "- `action_headline`: 人话动作标题；`why_plain`: 牌桌口语原因；`next_plan`: 结合牌形的后续计划。三者均不得出现英文枚举、Seat、向听=、进张=或机器黑话。"
        ),
    ]

    if prompt_mode == "preset" and advisor_preset_id:
        presets = load_advisor_presets(presets_dir)
        preset = presets.get(advisor_preset_id)
        if preset and preset.content.strip():
            parts.append(f"## 军师风格预设 ({preset.name})\n{preset.content.strip()}")

    if prompt_override and prompt_override.strip():
        parts.append(f"## 玩家临时自定义军师指令\n{prompt_override.strip()}")

    return "\n\n".join(parts)


class DecisionAdvisor:
    """Computes real-time play advice for the local human player (local_algo / llm / hybrid)."""

    def _visible_counts(
        self, state: TableState, seat: int, *, omniscient: bool = False
    ) -> Counter[str]:
        cnt: Counter[str] = Counter(state.hands[seat])
        melds_view = state.project_melds_for_viewer(seat, omniscient=omniscient)
        for ms in melds_view.values():
            for m in ms:
                for t in m.get("tiles", ()):
                    if t != "BACK":
                        cnt[t] += 1
        for ds in state.discards.values():
            for t in ds:
                cnt[t] += 1
        return cnt

    def _exact_deal_in_map(
        self,
        state: TableState,
        human_seat: int,
        candidate_tiles: set[str],
        rule_options: dict[str, Any] | None = None,
    ) -> dict[str, list[int]]:
        """Omniscient exact check: which active AI seats will immediately HU on each tile."""
        winners = set(state.rule_state.get("winners", []))
        ding_que = state.rule_state.get("ding_que", {})
        active_opponents = [s for s in range(4) if s != human_seat and s not in winners]

        danger_map: dict[str, list[int]] = {}
        for tile in candidate_tiles:
            attackers: list[int] = []
            for opp in active_opponents:
                opp_ms = ding_que.get(opp)
                if can_win_hand(
                    [*state.hands[opp], tile],
                    state.melds[opp],
                    missing_suit=opp_ms,
                    allow_seven_pairs=bool((rule_options or {}).get("allow_seven_pairs", True)),
                    allow_dragon_seven_pairs=bool((rule_options or {}).get("allow_dragon_seven_pairs", True)),
                ):
                    attackers.append(opp)
            if attackers:
                danger_map[tile] = attackers
        return danger_map

    def _build_plain_advice(
        self,
        action: Action,
        *,
        selected: dict[str, Any] | None = None,
        current_shanten: int = 0,
        current_waits: list[str] | None = None,
        missing_suit: str | None = None,
        hand: list[str] | None = None,
        melds: list[Any] | None = None,
        exact_danger: dict[str, list[int]] | None = None,
        intercepted_tile: str | None = None,
        human_seat: int = 0,
        seat_names: dict[int, str] | None = None,
    ) -> tuple[str, str, str]:
        suit_zh_map = {"W": "万", "T": "条", "B": "筒"}
        hand_list = list(hand or [])
        melds_list = list(melds or [])
        typ = action.action_type

        if typ == ActionType.DISCARD and action.tiles:
            headline = f"建议打出：{tile_display_zh(action.tiles[0])}"
        elif typ == ActionType.HU:
            headline = "建议直接胡牌！"
        elif typ == ActionType.PENG and action.tiles:
            headline = f"建议碰：{tile_display_zh(action.tiles[0])}"
        elif typ in (ActionType.GANG_MING, ActionType.GANG_AN, ActionType.GANG_BU) and action.tiles:
            headline = f"建议开杠：{tile_display_zh(action.tiles[0])}"
        elif typ == ActionType.CHI:
            headline = f"建议吃：{'、'.join(tile_display_zh(t) for t in action.tiles)}"
        elif typ == ActionType.PASS:
            headline = "建议先过，按原计划做牌"
        elif typ == ActionType.DING_QUE:
            dq_suit = str(action.metadata.get("suit") or "")
            dq_zh = suit_zh_map.get(dq_suit, dq_suit or "该")
            dq_cnt = sum(1 for t in hand_list if dq_suit and t.endswith(dq_suit))
            headline = f"建议定缺：{dq_zh}门（手里仅 {dq_cnt} 张）"
        elif typ == ActionType.SWAP_THREE:
            headline = f"建议换出：{'、'.join(tile_display_zh(t) for t in action.tiles)}"
        else:
            headline = "建议继续按当前牌型推进"

        if typ == ActionType.SWAP_THREE:
            why = "这三张在手里花色偏少且不易成搭，换出去更容易把主花色凑齐。"
        elif typ == ActionType.DING_QUE:
            dq_suit = str(action.metadata.get("suit") or "")
            dq_zh = suit_zh_map.get(dq_suit, dq_suit or "这")
            why = f"手里{dq_zh}门张数最少、搭子也最散，果断缺{dq_zh}门，把精力集中在另外两门。"
        elif typ == ActionType.DISCARD and action.tiles:
            d_tile = action.tiles[0]
            if intercepted_tile and exact_danger and intercepted_tile in exact_danger:
                names = "、".join(
                    _seat_relation_label(human_seat, s, seat_names)
                    for s in exact_danger[intercepted_tile]
                )
                multi_tag = "（一炮多响）" if len(exact_danger[intercepted_tile]) > 1 else ""
                why = (
                    f"原策略想打 {tile_display_zh(intercepted_tile)}，但全知查到会点炮给{names}{multi_tag}，"
                    f"已为你改推安全牌 {tile_display_zh(d_tile)}。"
                )
            elif exact_danger and d_tile in exact_danger:
                names = "、".join(
                    _seat_relation_label(human_seat, s, seat_names)
                    for s in exact_danger[d_tile]
                )
                why = f"全知预警：手里所有可打牌都有风险，打出 {tile_display_zh(d_tile)} 可能点炮给{names}，请谨慎。"
            elif missing_suit and d_tile.endswith(missing_suit):
                why = f"{tile_display_zh(d_tile)}是你定的缺门牌，必须先把缺门清干净，避免后期花猪或卡听。"
            elif selected and selected.get("waits"):
                w_str = "、".join(tile_display_zh(w) for w in selected["waits"][:5])
                why = f"打完 {tile_display_zh(d_tile)} 就能立刻听牌，胡 {w_str}，外面还剩 {selected.get('ukeire', 0)} 张，好胡得多。"
            elif selected:
                sh_after = int(selected.get("shanten", current_shanten))
                uk_after = int(selected.get("ukeire", 0))
                suit = d_tile[-1] if len(d_tile) == 2 else ""
                rank = int(d_tile[0]) if len(d_tile) == 2 and d_tile[0].isdigit() else 0
                rem_hand = list(hand_list)
                if d_tile in rem_hand:
                    rem_hand.remove(d_tile)
                has_same = d_tile in rem_hand
                has_adj = any(
                    len(t) == 2 and t[-1] == suit and t[0].isdigit() and abs(int(t[0]) - rank) <= 2
                    for t in rem_hand
                )
                if not has_same and not has_adj:
                    shape_desc = f"{tile_display_zh(d_tile)}是单张孤张，左右都不靠边"
                elif rank in (1, 2, 8, 9):
                    shape_desc = f"{tile_display_zh(d_tile)}偏边张、进张面较窄"
                else:
                    shape_desc = f"拆掉多余的 {tile_display_zh(d_tile)} 能把更好进张的搭子留住"
                step_txt = "立刻听牌" if sh_after <= 0 else f"离听牌只差 {sh_after} 步"
                why = f"{shape_desc}，打完{step_txt}，好摸的有效牌有 {uk_after} 张。"
            else:
                why = "这一手稳步整理手牌，优先留下容易连成顺子或对子的好搭子。"
        elif typ == ActionType.HU:
            why = "已经胡牌了，直接落袋为安！"
        elif typ in (ActionType.PENG, ActionType.GANG_MING, ActionType.GANG_AN, ActionType.GANG_BU):
            why = "这个动作能直接提速下叫或加番刮风下雨，当前牌型很适合顺势推进。"
        elif typ == ActionType.PASS:
            why = "先过牌可以保住手里的好搭子、顺子或做清一色/七对的空间，不用急着破坏牌型。"
        else:
            why = "当前牌形稳步推进，优先保留两面好搭子。"

        # Build hand-aware next_plan (post-discard hand if discarding)
        rem_for_plan = list(hand_list)
        if typ == ActionType.DISCARD and action.tiles and action.tiles[0] in rem_for_plan:
            rem_for_plan.remove(action.tiles[0])

        post_waits = list(selected.get("waits", [])) if (typ == ActionType.DISCARD and selected) else list(current_waits or [])
        post_shanten = int(selected.get("shanten", current_shanten)) if (typ == ActionType.DISCARD and selected) else current_shanten
        rem_missing_cnt = sum(1 for t in rem_for_plan if missing_suit and t.endswith(missing_suit))

        suit_counts: Counter[str] = Counter()
        for t in rem_for_plan:
            if len(t) == 2 and t[-1] in suit_zh_map:
                suit_counts[t[-1]] += 1
        meld_suits: set[str] = set()
        for m in melds_list:
            for t in m.get("tiles", ()):
                if len(t) == 2 and t[-1] in suit_zh_map:
                    suit_counts[t[-1]] += 1
                    meld_suits.add(t[-1])

        pair_cnt = sum(c // 2 for c in Counter(rem_for_plan).values())
        top_suit, top_suit_cnt = suit_counts.most_common(1)[0] if suit_counts else ("", 0)

        if post_waits:
            w_str = "、".join(tile_display_zh(w) for w in post_waits[:5])
            plan = f"接下来盯紧 {w_str} 等自摸或抓炮，生张尽量别乱动；除非摸到听口更宽的牌再考虑换听。"
        elif top_suit and top_suit_cnt >= 8 and (not meld_suits or meld_suits == {top_suit}):
            s_zh = suit_zh_map[top_suit]
            plan = f"手里{s_zh}子已经非常集中（共 {top_suit_cnt} 张），有做清一色大牌的潜力，接下来优先留{s_zh}子，尽量别乱碰其他花色。"
        elif not melds_list and pair_cnt >= 4:
            plan = f"手里已有 {pair_cnt} 个对子且门清，可以顺势走七对/龙七对路线，少碰散牌，等摸成对子直接听牌。"
        elif melds_list and pair_cnt >= 2:
            plan = "手里碰子和对子较多，适合走对对胡或快碰路线，后面遇到对子可以多考虑碰牌提速下叫。"
        else:
            step_str = "随时准备听牌" if post_shanten <= 1 else f"目前离听牌还差 {post_shanten} 步"
            dq_extra = f"先把手里的 {rem_missing_cnt} 张缺门牌清完，" if rem_missing_cnt > 0 else ""
            plan = f"走快速平胡路线（{step_str}），{dq_extra}接下来重点留住两面好搭子，优先清理孤张边张尽快下叫。"

        return headline, why, plan

    async def _compute_local_algo(
        self,
        state: TableState,
        human_seat: int,
        legal_actions: list[Action],
        *,
        omniscient: bool = False,
        candidate_tiles: tuple[str, ...] | None = None,
        question_tile: str | None = None,
        advisor_strategy_id: str | None = None,
        rule_options: dict[str, Any] | None = None,
        seat_names: dict[int, str] | None = None,
    ) -> dict[str, Any]:
        ding_que = state.rule_state.get("ding_que", {})
        missing_suit = ding_que.get(human_seat)
        is_sichuan = bool(ding_que) or state.rule_id == "sichuan_blood"
        cands = candidate_tiles or (SUITED_TILE_TYPES if is_sichuan else STANDARD_TILE_TYPES)
        has_honors = not is_sichuan

        hand = list(state.hands[human_seat])
        melds = list(state.melds[human_seat])
        current_shanten = estimate_shanten(hand, melds, missing_suit=missing_suit)

        obs = state.build_fair_observation(human_seat, legal_actions)
        sid = advisor_strategy_id if advisor_strategy_id in default_strategy_registry.list_strategies() else None
        if sid is None:
            sid = "sichuan_v1:claude_sonnet_5_5" if "sichuan_v1:claude_sonnet_5_5" in default_strategy_registry.list_strategies() else "greedy_shanten"
        try:
            fair_bot = default_strategy_registry.create(sid, seat=human_seat, name="advisor", seed=state.seed)
            base_dec = await asyncio.wait_for(fair_bot.decide(obs), timeout=1.5)
            if base_dec.action not in legal_actions: raise ValueError("策略返回非法动作")
        except Exception:
            sid = "greedy_shanten"
            fair_bot = GreedyShantenStrategy(SeatConfig(seat=human_seat, name="advisor", kind=ControllerKind.SCRIPTED_AI))
            base_dec = await fair_bot.decide(obs)
        rec_idx = legal_actions.index(base_dec.action)
        explanation = base_dec.reasoning_summary or "推荐最优牌效动作"

        discard_actions = [a for a in legal_actions if a.action_type == ActionType.DISCARD]
        discard_analysis: list[dict[str, Any]] = []
        exact_danger: dict[str, list[int]] = {}
        upcoming_wall_hits: list[str] = []

        if discard_actions:
            visible = self._visible_counts(state, human_seat, omniscient=omniscient)
            discard_tiles = {a.tiles[0] for a in discard_actions}
            if omniscient:
                exact_danger = self._exact_deal_in_map(state, human_seat, discard_tiles, rule_options)

            upcoming = state.wall[:8] if omniscient else []

            for act in discard_actions:
                idx = legal_actions.index(act)
                tile = act.tiles[0]
                rem = list(hand)
                rem.remove(tile)
                sh = estimate_shanten(rem, melds, missing_suit=missing_suit)
                waits = (
                    find_waiting_tiles(
                        rem, melds, candidate_tiles=cands, missing_suit=missing_suit
                    )
                    if sh == 0
                    else []
                )
                uk = (
                    sum(max(0, 4 - visible[w]) for w in waits)
                    if sh == 0
                    else _compute_ukeire(rem, melds, visible, sh, missing_suit, has_honors)
                )
                deal_in_seats = exact_danger.get(tile, [])
                upcoming_bonus = 0
                if omniscient and waits:
                    upcoming_bonus = sum(1 for u in upcoming if u in waits)
                    if upcoming_bonus > 0:
                        upcoming_wall_hits.extend([u for u in upcoming if u in waits])

                discard_analysis.append(
                    {
                        "action_index": idx,
                        "tile": tile,
                        "tile_zh": tile_display_zh(tile),
                        "shanten": sh,
                        "ukeire": uk,
                        "waits": waits,
                        "deal_in_seats": deal_in_seats,
                        "upcoming_hits": upcoming_bonus,
                    }
                )

            discard_analysis.sort(
                key=lambda x: (
                    1 if (omniscient and x["deal_in_seats"]) else 0,
                    x["shanten"],
                    -(x["upcoming_hits"] * 6 + x["ukeire"]),
                )
            )

            intercepted_tile: str | None = None
            if legal_actions[rec_idx].action_type == ActionType.DISCARD and discard_analysis:
                best = discard_analysis[0]
                selected_tile = legal_actions[rec_idx].tiles[0]
                # 公平模式严格遵循所选策略；全知模式只在明确点炮时拦截。
                if omniscient and selected_tile in exact_danger:
                    intercepted_tile = selected_tile
                    rec_idx = best["action_index"]
        else:
            intercepted_tile = None

        tile_verdict: str | None = None
        if question_tile:
            q_zh = tile_display_zh(question_tile) if question_tile else ""
            matched = next((d for d in discard_analysis if d["tile"] == question_tile), None)
            if matched is not None:
                best = discard_analysis[0]
                if omniscient and matched["deal_in_seats"]:
                    who = "、".join(
                        _seat_relation_label(human_seat, s, seat_names)
                        for s in matched["deal_in_seats"]
                    )
                    tile_verdict = f"不建议打 {q_zh}！全知预警：打出会直接点炮给{who}，建议改打 {best['tile_zh']}。"
                elif matched["tile"] == best["tile"]:
                    step_txt = "立刻听牌" if matched["shanten"] <= 0 else f"差 {matched['shanten']} 步听牌"
                    tile_verdict = f"可以打 {q_zh}，正是当前好选择（打完{step_txt}，好摸的牌有 {matched['ukeire']} 张）。"
                else:
                    m_step = "立刻听牌" if matched["shanten"] <= 0 else f"差 {matched['shanten']} 步听牌"
                    b_step = "立刻听牌" if best["shanten"] <= 0 else f"差 {best['shanten']} 步听牌"
                    tile_verdict = (
                        f"打 {q_zh} 会稍慢一点（{m_step}、好摸牌 {matched['ukeire']} 张）；"
                        f"相比之下打 {best['tile_zh']} 更顺手（{b_step}、好摸牌 {best['ukeire']} 张）。"
                    )
            else:
                tile_verdict = f"当前不能打 {q_zh}（可能受缺门必打或非出牌阶段限制）。"

        current_waits: list[str] = []
        if len(hand) % 3 == 1:
            current_waits = find_waiting_tiles(
                hand, melds, candidate_tiles=cands, missing_suit=missing_suit
            )

        selected_item = next((d for d in discard_analysis if d["action_index"] == rec_idx), None)
        action_headline, why_plain, next_plan = self._build_plain_advice(
            legal_actions[rec_idx],
            selected=selected_item,
            current_shanten=current_shanten,
            current_waits=current_waits,
            missing_suit=missing_suit,
            hand=hand,
            melds=melds,
            exact_danger=exact_danger,
            intercepted_tile=intercepted_tile,
            human_seat=human_seat,
            seat_names=seat_names,
        )
        explanation = f"{action_headline}。{why_plain}"
        model_label = next(
            (
                x.get("model_label", x.get("label", sid))
                for x in default_strategy_registry.list_strategy_items()
                if x.get("strategy_id") == sid
            ),
            sid,
        )
        source_label = model_label if str(model_label).endswith("策略") else f"{model_label} 策略"

        if current_waits:
            win_rate_hint = f"已听牌（可胡 {len(current_waits)} 种牌），准备收官"
        elif selected_item and selected_item.get("waits"):
            win_rate_hint = f"打出即可听牌（可胡 {len(selected_item['waits'])} 种牌）"
        elif current_shanten <= 1:
            win_rate_hint = "差一步就听牌，进攻节奏很好"
        else:
            win_rate_hint = f"距离听牌还差 {current_shanten} 步，稳步整理搭子"

        alt_lines: list[str] = []
        for d in discard_analysis:
            if d["action_index"] == rec_idx:
                continue
            step_txt = "立刻听牌" if d["shanten"] <= 0 else f"差 {d['shanten']} 步听牌"
            alt_lines.append(f"备选打 {d['tile_zh']}（打完{step_txt}，好摸牌 {d['ukeire']} 张）")
            if len(alt_lines) >= 2:
                break

        return {
            "available": True,
            "omniscient": omniscient,
            "engine_requested": "local_algo",
            "engine_actual": "local_algo",
            "advisor_strategy_id": sid,
            "advisor_source_label": source_label,
            "visibility_scope": "omniscient" if omniscient else "fair",
            "model": "local_algo",
            "latency_ms": 0.0,
            "token_usage": None,
            "used_fallback": False,
            "fallback_reason": None,
            "prompt_mode": "none",
            "advisor_preset_id": None,
            "question_tile": question_tile,
            "tile_verdict": tile_verdict,
            "win_rate_hint": win_rate_hint,
            "alternatives": alt_lines,
            "current_shanten": current_shanten,
            "current_waits": current_waits,
            "recommended_action_index": rec_idx,
            "recommended_action_type": legal_actions[rec_idx].action_type.value,
            "recommended_tiles": list(legal_actions[rec_idx].tiles),
            "explanation": explanation,
            "action_headline": action_headline,
            "why_plain": why_plain,
            "next_plan": next_plan,
            "danger_map": exact_danger,
            "top_discards": discard_analysis[:5],
            "upcoming_wall_hits": sorted(set(upcoming_wall_hits)),
        }

    def _resolve_llm_profile_and_client(
        self,
        *,
        profile_id: str | None,
        llm_profile: LLMProfile | None,
        llm_client: LLMClient | None,
    ) -> tuple[LLMProfile | None, LLMClient | None, str | None]:
        if llm_client is not None:
            prof = llm_profile or LLMProfile(profile_id=profile_id or "custom", model="injected-llm")
            return prof, llm_client, None

        profiles = load_llm_profiles()
        target_profile = llm_profile
        if target_profile is None and profile_id and profile_id != "mock_demo":
            target_profile = profiles.get(profile_id)
        if target_profile is None:
            # Auto-pick first configured real profile if profile_id omitted
            for p in profiles.values():
                if p.is_key_configured():
                    target_profile = p
                    break

        if target_profile is None or not target_profile.is_key_configured():
            return None, None, "未检测到已配置的外部大模型 API，已自动降级为本地算法军师"

        client = OpenAICompatibleLLMClient(
            api_key=target_profile.resolved_api_key(),
            base_url=target_profile.base_url,
            api_key_env=target_profile.api_key_env,
        )
        return target_profile, client, None

    async def advise(
        self,
        state: TableState,
        human_seat: int,
        legal_actions: list[Action],
        *,
        omniscient: bool = False,
        candidate_tiles: tuple[str, ...] | None = None,
        engine: str = "local_algo",
        advisor_profile: str | None = None,
        llm_profile: LLMProfile | None = None,
        llm_client: LLMClient | None = None,
        prompt_mode: str = "none",
        advisor_preset_id: str | None = None,
        prompt_override: str | None = None,
        question_tile: str | None = None,
        question_text: str | None = None,
        rule_summary: str | None = None,
        advisor_strategy_id: str | None = None,
        rule_options: dict[str, Any] | None = None,
        seat_names: dict[int, str] | None = None,
    ) -> dict[str, Any]:
        if not legal_actions:
            return {"available": False}

        engine_norm = "local_algo" if engine == "strategy_algo" else (engine if engine in ("local_algo", "llm", "hybrid") else "local_algo")
        t0 = time.perf_counter()

        # Always compute local baseline for local_algo & hybrid (and as safe fallback for llm)
        local_result = await self._compute_local_algo(
            state,
            human_seat,
            legal_actions,
            omniscient=omniscient,
            candidate_tiles=candidate_tiles,
            question_tile=question_tile,
            advisor_strategy_id=advisor_strategy_id, rule_options=rule_options, seat_names=seat_names,
        )
        local_result["engine_requested"] = engine_norm
        local_result["prompt_mode"] = prompt_mode
        local_result["advisor_preset_id"] = advisor_preset_id

        if engine_norm == "local_algo":
            local_result["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return local_result

        prof, client, unavail_reason = self._resolve_llm_profile_and_client(
            profile_id=advisor_profile,
            llm_profile=llm_profile,
            llm_client=llm_client,
        )
        if prof is None or client is None:
            local_result["used_fallback"] = True
            local_result["fallback_reason"] = unavail_reason
            local_result["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return local_result

        # Build fair L2 structured context first (NEVER leaks hidden info when omniscient=False)
        obs = state.build_fair_observation(human_seat, legal_actions)
        fair_context_text = ObservationSerializer.serialize(
            obs,
            chat_allowed=False,
            rule_summary=rule_summary,
            context_mode="structured_context",
            ignore_table_chat=False,
        )
        fair_payload = json.loads(fair_context_text[fair_context_text.find("{") :])

        advisor_payload: dict[str, Any] = {
            "advisor_engine": engine_norm,
            "omniscient_mode": omniscient,
            "table_context": fair_payload,
            "legal_actions": [format_action(i, act) for i, act in enumerate(legal_actions)],
            "seat_relations": {"本家": (seat_names or {}).get(human_seat, f"玩家{human_seat}"), **{_seat_relation_label(human_seat,s,seat_names).split("（")[0]: _seat_relation_label(human_seat,s,seat_names) for s in range(4) if s != human_seat}},
        }

        if engine_norm == "hybrid":
            advisor_payload["local_algo_math_summary"] = {
                "current_shanten": local_result["current_shanten"],
                "current_waits": [format_tile(w) for w in local_result["current_waits"]],
                "local_recommended_index": local_result["recommended_action_index"],
                "advisor_source_label": local_result.get("advisor_source_label"),
                "top_discard_candidates": [
                    {
                        "action_index": d["action_index"],
                        "tile": format_tile(d["tile"]),
                        "shanten": d["shanten"],
                        "ukeire": d["ukeire"],
                        "waits": [format_tile(w) for w in d["waits"]],
                        **({"deal_in_seats": d["deal_in_seats"]} if omniscient else {}),
                    }
                    for d in local_result["top_discards"]
                ],
            }

        if omniscient:
            advisor_payload["omniscient_info"] = {
                "opponent_hands": {
                    f"Seat {s}": [format_tile(t) for t in state.hands[s]]
                    for s in range(4)
                    if s != human_seat
                },
                "next_wall_tiles": [format_tile(t) for t in state.wall[:8]],
                "exact_deal_in_danger_map": {
                    format_tile(t): [f"Seat {s}" for s in seats]
                    for t, seats in local_result["danger_map"].items()
                },
                "upcoming_wall_hits": [format_tile(t) for t in local_result["upcoming_wall_hits"]],
            }

        if question_tile:
            advisor_payload["user_question_tile"] = format_tile(question_tile)
            advisor_payload["user_question"] = (
                question_text.strip()
                if question_text and question_text.strip()
                else f"玩家正在纠结：这一手打 {format_tile(question_tile)} 行不行？请先明确给出这张牌的利弊评价（tile_verdict），再给出综合推荐动作。"
            )
        elif question_text and question_text.strip():
            advisor_payload["user_question"] = question_text.strip()

        sys_prompt = build_advisor_system_prompt(
            prompt_mode=prompt_mode,
            advisor_preset_id=advisor_preset_id,
            prompt_override=prompt_override,
        )
        user_prompt = (
            "以下是当前人类玩家的牌面态势，请作为 AI 军师给出专业建议并严格输出 JSON：\n"
            + json.dumps(advisor_payload, ensure_ascii=False, indent=2)
        )

        try:
            resp = await client.complete_json(
                system_prompt=sys_prompt,
                user_prompt=user_prompt,
                model=prof.model,
                temperature=min(0.4, prof.temperature),
                timeout_seconds=prof.timeout_seconds,
            )
            data = resp.data
            raw_idx = data.get("recommended_action_index")
            if isinstance(raw_idx, int) and not isinstance(raw_idx, bool) and 0 <= raw_idx < len(legal_actions):
                rec_idx = raw_idx
            else:
                rec_idx = local_result["recommended_action_index"]

            explanation = str(data.get("explanation") or "").strip() or local_result["explanation"]
            win_hint = str(data.get("win_rate_hint") or "").strip() or local_result["win_rate_hint"]
            raw_verdict = data.get("tile_verdict")
            tile_verdict = (
                str(raw_verdict).strip()
                if isinstance(raw_verdict, str) and raw_verdict.strip()
                else local_result["tile_verdict"]
            )
            alts_raw = data.get("alternatives")
            alternatives = (
                [str(a).strip() for a in alts_raw if str(a).strip()][:3]
                if isinstance(alts_raw, list)
                else local_result["alternatives"]
            )

            out = dict(local_result)
            out.update(
                {
                    "engine_requested": engine_norm,
                    "engine_actual": engine_norm,
                    "model": prof.model,
                    "profile_id": prof.profile_id,
                    "latency_ms": resp.latency_ms,
                    "token_usage": {
                        "prompt_tokens": resp.prompt_tokens,
                        "completion_tokens": resp.completion_tokens,
                    },
                    "used_fallback": False,
                    "fallback_reason": None,
                    "recommended_action_index": rec_idx,
                    "recommended_action_type": legal_actions[rec_idx].action_type.value,
                    "recommended_tiles": list(legal_actions[rec_idx].tiles),
                    "explanation": explanation,
                    "win_rate_hint": win_hint,
                    "tile_verdict": tile_verdict,
                    "alternatives": alternatives,
                }
            )
            for k in ("action_headline", "why_plain", "next_plan"):
                if isinstance(data.get(k), str) and data[k].strip(): out[k] = data[k].strip()
            out["explanation"] = f"{out.get('action_headline', '')}。{out.get('why_plain', '')}" if out.get("action_headline") and out.get("why_plain") else out["explanation"]
            if prof:
                out["advisor_source_label"] = f"{prof.model} 实时模型" + (f"（参考 {local_result.get('advisor_source_label')}）" if engine_norm == "hybrid" else "")
            return out
        except Exception as exc:  # noqa: BLE001 — advisor must never crash gameplay
            local_result["used_fallback"] = True
            local_result["fallback_reason"] = f"大模型军师调用失败({type(exc).__name__})，已降级为本地算法"
            local_result["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            return local_result
