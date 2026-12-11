"""猎手 A0（Silent, Ascension 0）机器人。

角色定位：
- 起始 70 点生命，无战斗后回复；RING_OF_THE_SNAKE 首回合多抽两张牌。
- 依靠 Neutralize（0 费、施加虚弱）与 Survivor（格挡 + 弃牌选择）建立节奏。
- 中后期用中毒叠加、敏捷堆叠与小刀循环滚雪球；低血线优先回复与稳健路线。
- 出牌遵循：斩杀 > 有效格挡 > 中毒/虚弱/敏捷成长 > 过牌与能量 > 结束回合。
"""

from __future__ import annotations

import math
from typing import Any, Iterable

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_reward_action,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------

_RARITY_BONUS = {
    "basic": 0.0,
    "starter": 0.0,
    "common": 1.0,
    "uncommon": 2.0,
    "rare": 3.6,
    "special": 1.6,
}


def _num(value: Any) -> float:
    """把任意协议字段安全转成有限浮点数。"""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(result):
        return 0.0
    return result


def _legal_actions(observation: dict) -> list[dict]:
    raw = observation.get("legalActions")
    out: list[dict] = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if not isinstance(item, dict):
                continue
            if type(item.get("actionId")) is not int:
                continue
            out.append(item)
    return out


def _prepare(scored: Iterable[tuple[dict, float]]) -> list[tuple[dict, float]]:
    """去重、清洗分数并降序排序（同分按 actionId 稳定排序）。"""
    items: list[tuple[dict, float]] = []
    seen: set[int] = set()
    for action, score in scored:
        if not isinstance(action, dict):
            continue
        action_id = action.get("actionId")
        if type(action_id) is not int or action_id in seen:
            continue
        seen.add(action_id)
        items.append((action, _num(score)))
    items.sort(key=lambda pair: (-pair[1], pair[0].get("actionId", 0)))
    return items


def _finalize(
    observation: dict,
    scored: Iterable[tuple[dict, float]],
    summary: str,
    thinking: str = "",
):
    """统一出口：保证 choose_action + 前三候选 + 首选在首位。"""
    items = _prepare(scored)
    if not items:
        return safe_fallback_decision(observation, "无合法动作，安全兜底")
    limit = 3 if len(items) >= 3 else len(items)
    top = items[:limit]
    return choose_action(top[0][0], summary=summary, thinking=thinking, scored=top)


def _action_text(action: dict) -> str:
    params = action.get("params") or {}
    parts: list[str] = []
    if isinstance(action.get("kind"), str):
        parts.append(action["kind"])
    if isinstance(action.get("handle"), str):
        parts.append(action["handle"])
    for key in (
        "id",
        "title",
        "name",
        "description",
        "renderedDesc",
        "text",
        "label",
        "optionId",
        "option",
        "type",
        "entryType",
    ):
        value = params.get(key)
        if isinstance(value, str):
            parts.append(value)
    return " ".join(parts)


class SilentA0Bot(BaseArenaBot):
    """Silent / A0 的通用策略机器人。"""

    def __init__(self):
        try:
            super().__init__()
        except Exception:
            pass
        self._reset_state()

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def _reset_state(self) -> None:
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._last_shop_sig: Any = None
        self._last_event_sig: Any = None
        self._event_attempts: dict[Any, int] = {}
        self._event_choice_counts: dict[Any, int] = {}

    def on_run_start(self, seed: str) -> None:
        self._reset_state()

    # ------------------------------------------------------------------
    # 卡牌价值评估（非战斗通用）
    # ------------------------------------------------------------------

    def _score_card_value(self, card: Any) -> float:
        if not isinstance(card, dict):
            return 0.0
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0

        score = 0.0
        score += min(_num(feats.total_damage), 60.0) * 0.35
        score += min(_num(feats.block), 40.0) * 0.30
        score += min(_num(feats.draw), 5.0) * 2.4
        score += min(_num(feats.energy_gain), 3.0) * 3.0
        score += min(_num(feats.star_gain), 3.0) * 1.0
        score += min(_num(feats.apply_poison), 25.0) * 0.90
        score += min(_num(feats.apply_vulnerable), 4.0) * 1.6
        score += min(_num(feats.apply_weak), 4.0) * 1.6
        score += min(_num(feats.gain_dexterity), 5.0) * 2.0
        score += min(_num(feats.gain_strength), 5.0) * 1.6
        score += min(_num(feats.gain_focus), 5.0) * 1.8
        score += min(_num(feats.heal), 20.0) * 0.45
        if feats.is_aoe:
            score += 2.0
        if feats.exhausts:
            score -= 0.4
        if feats.ethereal:
            score -= 0.6

        rarity = str(feats.rarity or card.get("rarity") or "").strip().lower()
        score += _RARITY_BONUS.get(rarity, 0.8)

        card_type = (
            str(feats.card_type or card.get("type") or card.get("cardType") or "")
            .strip()
            .lower()
        )
        if card_type == "power":
            score += 2.6
        elif card_type == "attack":
            score += 0.4

        if feats.is_curse_or_status:
            score -= 9.0
        if feats.unplayable:
            score -= 7.0
        if feats.upgraded:
            score += 0.4
        if feats.has_enchantment:
            score += 0.8
        return score

    def _selection_value(self, candidate: dict, text: str) -> float:
        value = self._score_card_value(candidate)
        try:
            feats = parse_card_features(candidate)
        except Exception:
            feats = None
        if feats is not None:
            if feats.is_curse_or_status:
                value -= 12.0
            if feats.unplayable:
                value -= 8.0

        cid = str(candidate.get("id") or "").upper()
        name = str(candidate.get("name") or "")
        low = (cid + " " + name).lower()
        if "strike" in low or "打击" in name:
            value -= 1.5
        if "defend" in low or "防御" in name:
            value -= 1.2
        if "curse" in low or "诅咒" in name:
            value -= 10.0
        if "upgrade" in text and _num(candidate.get("upgrade")) == 0:
            value += 1.2
        return value

    # ------------------------------------------------------------------
    # 战斗
    # ------------------------------------------------------------------

    def _score_play_card(
        self, ctx: Any, action: dict, incoming: float, unblocked: float
    ) -> float:
        card = card_for_action(ctx, action)
        if not card:
            return -1000.0
        try:
            feats = parse_card_features(card)
        except Exception:
            return -1000.0
        if feats.unplayable or feats.is_curse_or_status:
            return -80.0

        target = target_enemy_for_action(ctx, action)
        living = ctx.living_enemies
        hp_ratio = ctx.hp_ratio
        score = 0.0

        damage = _num(feats.total_damage)
        if damage > 0.0:
            score += damage * 1.55
            if feats.is_aoe and len(living) > 1:
                score += damage * 0.45 * (len(living) - 1)
            if target is not None:
                try:
                    if feats.can_kill(target):
                        score += 230.0
                        if len(living) <= 1:
                            score += 150.0
                except Exception:
                    pass

        poison = _num(feats.apply_poison)
        if poison > 0.0:
            score += min(poison, 25.0) * 1.35
            if target is not None:
                score += 1.0

        vuln = _num(feats.apply_vulnerable)
        if vuln > 0.0:
            score += min(vuln, 5.0) * 5.0

        weak = _num(feats.apply_weak)
        if weak > 0.0:
            multiplier = 6.5 if incoming > _num(ctx.block) else 3.0
            score += min(weak, 5.0) * multiplier

        block = _num(feats.block)
        if block > 0.0:
            useful = min(block, unblocked) if unblocked > 0.0 else 0.0
            score += useful * 1.7
            score += block * 0.12
            if hp_ratio < 0.45 and unblocked > 0.0:
                score += useful * 0.7

        heal = _num(feats.heal)
        if heal > 0.0:
            score += min(heal, _num(ctx.max_hp)) * (2.6 if hp_ratio < 0.6 else 1.0)

        score += min(_num(feats.draw), 5.0) * 4.2
        score += min(_num(feats.energy_gain), 3.0) * 6.5
        score += min(_num(feats.star_gain), 3.0) * 1.8
        score += min(_num(feats.gain_strength), 5.0) * 6.5
        score += min(_num(feats.gain_dexterity), 5.0) * 5.5
        score += min(_num(feats.gain_focus), 5.0) * 5.5

        card_type = str(
            feats.card_type or card.get("type") or card.get("cardType") or ""
        ).lower()
        if card_type == "power":
            score += 4.0
        if feats.exhausts:
            score -= 0.5
        if feats.ethereal:
            score -= 0.7
        if _num(feats.energy_cost) <= 0.0:
            score += 1.2

        name = str(card.get("name") or "")
        low = (name + " " + str(card.get("renderedDesc") or "")).lower()
        if "shiv" in low or "小刀" in name:
            score += 2.2
        if ("discard" in low or "弃置" in name) and len(ctx.hand or ()) >= 4:
            score += 1.4
        if "poison" in low or "中毒" in name:
            score += 1.2
        if "dexterity" in low or "敏捷" in name:
            score += 1.0
        return score

    def _score_potion(
        self, ctx: Any, action: dict, incoming: float, unblocked: float
    ) -> float:
        params = action.get("params") or {}
        text = " ".join(
            str(params.get(key) or "")
            for key in ("name", "id", "renderedDesc", "description", "text")
        )
        low = text.lower()
        hp = max(1.0, _num(ctx.hp))
        score = 1.0
        if ctx.hp_ratio < 0.45 and unblocked >= hp * 0.5:
            score += 32.0
        if ctx.hp_ratio < 0.30:
            score += 8.0
        if ("所有" in text or "all" in low) and len(ctx.living_enemies) >= 3:
            score += 10.0
        if "伤害" in text or "damage" in low:
            if any(_num(e.get("hp")) <= 14 for e in ctx.living_enemies):
                score += 8.0
        if ("中毒" in text or "poison" in low) and len(ctx.living_enemies) > 1:
            score += 4.0
        return score

    def decide_combat(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "战斗无合法动作")

            incoming = 0.0
            try:
                incoming = _num(total_incoming_damage(ctx.living_enemies))
            except Exception:
                incoming = 0.0
            block = _num(ctx.block)
            unblocked = max(0.0, incoming - block)

            scored: list[tuple[dict, float]] = []
            for action in actions:
                kind = action.get("kind")
                if kind == "play_card":
                    value = self._score_play_card(ctx, action, incoming, unblocked)
                elif kind == "end_turn":
                    value = 0.2
                elif kind == "use_potion":
                    value = self._score_potion(ctx, action, incoming, unblocked)
                elif kind == "drop_potion":
                    value = -12.0
                else:
                    value = 0.1
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            kind = (best or {}).get("kind")
            if kind == "play_card":
                card = card_for_action(ctx, best) or {}
                name = str(card.get("name") or card.get("id") or "卡牌")
                summary = f"打出「{name}」，兼顾输出与格挡节奏"
            elif kind == "end_turn":
                summary = "结束回合，保留手牌与能量，避免无谓溢出"
            elif kind == "use_potion":
                summary = "关键时机饮用药水，稳住血量或补足斩杀"
            else:
                summary = "按当前局面选择最稳妥的战斗行动"
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "战斗决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 奖励 / 卡牌奖励
    # ------------------------------------------------------------------

    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "奖励界面无合法动作")

            key = (ctx.act_index, ctx.total_floor)
            card_skipped = key in self._skipped_card_rewards
            potion_slots = len(ctx.open_potion_slots or ())

            scored: list[tuple[dict, float]] = []
            for action in actions:
                kind = action.get("kind")
                value = 0.0
                if kind == "reward_take":
                    params = action.get("params") or {}
                    try:
                        label = str(classify_reward_action(action) or "").lower()
                    except Exception:
                        label = ""
                    reward_type = str(
                        params.get("type") or params.get("rewardType") or ""
                    ).lower()
                    marker = reward_type + " " + label
                    if "card" in marker:
                        value = -50.0 if card_skipped else 6.0
                    elif "relic" in marker:
                        value = 12.0
                    elif "gold" in marker:
                        value = 8.0
                    elif "potion" in marker:
                        value = 7.0 if potion_slots > 0 else -2.0
                    else:
                        value = 5.0
                elif kind == "reward_skip":
                    value = 1.0
                else:
                    value = 0.0
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            best_kind = (best or {}).get("kind")
            if best_kind == "reward_skip":
                summary = "跳过当前奖励，保持节奏与卡组精简"
            else:
                summary = "优先拾取遗物与金币，其次卡牌与药水"
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "奖励决策异常，安全兜底")

    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "卡牌奖励无合法动作")

            key = (ctx.act_index, ctx.total_floor)
            deck_size = len(ctx.master_deck or ())

            scored: list[tuple[dict, float]] = []
            for action in actions:
                kind = action.get("kind")
                if kind == "card_take":
                    card = card_for_action(ctx, action)
                    if not card:
                        card = action.get("params") or {}
                    value = 0.5 + self._score_card_value(card)
                    if deck_size >= 20:
                        value -= 0.8
                    if deck_size >= 26:
                        value -= 1.2
                elif kind == "card_alternative":
                    try:
                        alt = str(classify_card_alternative(action) or "")
                    except Exception:
                        alt = ""
                    low = alt.lower()
                    if "skip" in low or "跳过" in alt:
                        value = 3.2
                    else:
                        value = 1.0
                else:
                    value = 0.2
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            is_skip = False
            if best is not None and best.get("kind") == "card_alternative":
                try:
                    alt = str(classify_card_alternative(best) or "").lower()
                except Exception:
                    alt = ""
                if "skip" in alt or "跳过" in alt:
                    is_skip = True
                    self._skipped_card_rewards.add(key)

            summary = (
                "跳过本张卡牌，保持卡组精简与抽牌质量"
                if is_skip
                else "选取补强输出或防御曲线的卡牌"
            )
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "卡牌奖励决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 地图
    # ------------------------------------------------------------------

    def _node_base_score(
        self,
        node_type: str,
        hp_ratio: float,
        gold: float,
        deck_size: int,
        act_index: int,
    ) -> float:
        base = {
            "Monster": 3.0,
            "Elite": 4.2,
            "RestSite": 2.6,
            "Shop": 1.8,
            "Treasure": 5.0,
            "Unknown": 2.4,
            "Boss": 6.0,
            "SecondBoss": 6.0,
        }.get(node_type, 2.0)

        if node_type == "Monster":
            if hp_ratio < 0.40:
                base -= 1.4
            if deck_size < 12:
                base += 1.0
        elif node_type == "Elite":
            if hp_ratio < 0.68:
                base -= 4.5
            if deck_size < 15:
                base -= 1.5
            if act_index == 0 and hp_ratio < 0.85:
                base -= 1.0
        elif node_type == "RestSite":
            if hp_ratio < 0.60:
                base += 3.2
            else:
                base -= 0.4
        elif node_type == "Shop":
            if gold >= 120:
                base += 2.2
            elif gold < 60:
                base -= 1.2
        elif node_type == "Unknown":
            if hp_ratio < 0.45:
                base -= 1.0
        return base

    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "地图无合法动作")

            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            hp_ratio = ctx.hp_ratio
            gold = _num(ctx.gold)
            deck_size = len(ctx.master_deck or ())
            weights = {
                "Elite": 0.6,
                "RestSite": 1.3,
                "Shop": 0.7,
                "Treasure": 1.2,
                "Monster": 0.5,
                "Unknown": 0.6,
                "Boss": 0.2,
            }

            scored: list[tuple[dict, float]] = []
            for action in actions:
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                col = params.get("col")
                row = params.get("row")
                value = self._node_base_score(
                    node_type, hp_ratio, gold, deck_size, ctx.act_index
                )
                if graph is not None and type(col) is int and type(row) is int:
                    try:
                        value += graph.best_path_score(col, row, weights) * 0.35
                    except Exception:
                        pass
                    if hp_ratio < 0.55:
                        try:
                            distance = graph.distance_to_next(col, row, "RestSite")
                            if distance is not None:
                                value += max(0.0, 1.8 - 0.45 * distance)
                        except Exception:
                            pass
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            node_label = str(((best or {}).get("params") or {}).get("type") or "下一层")
            summary = f"前往{node_label}节点，平衡血量与成长节奏"
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "地图决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 商店
    # ------------------------------------------------------------------

    def _removal_value(self, ctx: Any) -> float:
        curses = 0
        basics = 0
        for card in ctx.master_deck or ():
            try:
                feats = parse_card_features(card)
            except Exception:
                continue
            if feats.is_curse_or_status:
                curses += 1
            cid = str((card or {}).get("id") or "").upper()
            if cid in (
                "STRIKE_SILENT",
                "DEFEND_SILENT",
                "STRIKE",
                "DEFEND",
            ):
                basics += 1
        return 2.5 + 2.5 * curses + min(2.0, 0.25 * basics)

    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "商店无合法动作")

            signature = (
                ctx.act_index,
                ctx.total_floor,
                int(_num(ctx.gold)),
                tuple(
                    sorted(str(a.get("handle") or a.get("actionId")) for a in actions)
                ),
            )
            stuck = signature == self._last_shop_sig
            self._last_shop_sig = signature

            gold = _num(ctx.gold)
            open_slots = len(ctx.open_potion_slots or ())

            scored: list[tuple[dict, float]] = []
            for action in actions:
                kind = action.get("kind")
                try:
                    label = str(classify_shop_action(action) or "").lower()
                except Exception:
                    label = ""
                params = action.get("params") or {}
                entry = str(params.get("entryType") or "").lower()
                cost = _num(params.get("cost"))

                if kind == "shop_leave" or label == "leave":
                    value = 0.6
                elif cost > gold:
                    value = -60.0
                elif entry == "relic":
                    value = 9.0
                elif entry == "potion":
                    value = 5.0 if open_slots > 0 else -20.0
                elif entry == "card_removal":
                    value = self._removal_value(ctx)
                elif entry == "card":
                    card = card_for_action(ctx, action)
                    if not card:
                        card = params
                    value = 3.0 + self._score_card_value(card) * 0.6 - cost * 0.02
                else:
                    value = 2.0

                if stuck and kind != "shop_leave" and label != "leave":
                    value -= 100.0
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            if best is not None and best.get("kind") == "shop_leave":
                summary = "离开商店，保留金币用于后续关键投资"
            else:
                summary = "优先购入遗物与卡牌移除，控制卡组质量"
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "商店决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 营火
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "营火无合法动作")

            hp_ratio = ctx.hp_ratio
            scored: list[tuple[dict, float]] = []
            for action in actions:
                try:
                    label = str(classify_rest_action(action) or "")
                except Exception:
                    label = ""
                text = (label + " " + _action_text(action)).lower()
                if any(
                    key in text for key in ("rest", "heal", "回复", "休息", "sleep")
                ):
                    value = 1.0 + (1.0 - hp_ratio) * 6.0
                    if hp_ratio < 0.62:
                        value += 4.0
                elif any(key in text for key in ("smith", "upgrade", "升级", "锻造")):
                    value = 4.5 if hp_ratio >= 0.55 else 1.2
                    if hp_ratio >= 0.75:
                        value += 1.0
                elif any(key in text for key in ("recall", "回忆", "记忆")):
                    value = 5.0 if ctx.act_index >= 2 else 0.5
                else:
                    value = 1.0
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            text = _action_text(best or {}).lower()
            if any(key in text for key in ("rest", "heal", "回复", "休息")):
                summary = "营火休息回复生命，稳固后续战斗容错"
            else:
                summary = "营火锻造升级核心牌，提升中后期上限"
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "营火决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 事件
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "事件无合法动作")

            event_data = observation.get("event") or {}
            event_id = str(
                event_data.get("id")
                or event_data.get("eventId")
                or event_data.get("title")
                or ""
            )
            group_key = (ctx.act_index, ctx.total_floor, event_id)

            total_attempts = self._event_attempts.get(group_key, 0)
            self._event_attempts[group_key] = total_attempts + 1

            scored: list[tuple[dict, float]] = []
            for action in actions:
                params = action.get("params") or {}
                text = _action_text(action)
                try:
                    effect = parse_effect_text(text)
                except Exception:
                    effect = None

                value = 1.0
                if effect is not None:
                    value += _num(effect.gold_gain) * 0.05
                    value -= _num(effect.gold_loss) * 0.05
                    value += min(_num(effect.heal), 40.0) * 0.35
                    value += min(_num(effect.max_hp_gain), 10.0) * 3.0
                    value -= min(_num(effect.max_hp_loss), 10.0) * 3.5
                    value -= min(_num(effect.hp_loss), 60.0) * 0.45
                    value += min(_num(effect.obtain_relic), 3.0) * 6.0
                    value += min(_num(effect.obtain_potion), 3.0) * 1.2
                    value += min(_num(effect.obtain_card), 3.0) * 1.5
                    value += min(_num(effect.upgrade_card), 3.0) * 2.0
                    value += min(_num(effect.remove_card), 3.0) * 2.5
                    value += min(_num(effect.draw), 5.0) * 0.2
                    value -= min(_num(effect.curse_risk), 5.0) * 7.0
                    if _num(effect.max_hp_loss) > 0 and ctx.hp_ratio < 0.5:
                        value -= 2.0

                handle = str(
                    params.get("id")
                    or params.get("title")
                    or action.get("handle")
                    or ""
                )
                choice_key = (group_key, handle)
                repeats = self._event_choice_counts.get(choice_key, 0)
                if repeats >= 2:
                    value -= 40.0
                if total_attempts >= 8:
                    value -= 0.01 * repeats
                scored.append((action, value))

            items = _prepare(scored)
            best = items[0][0] if items else None
            if best is not None:
                params = best.get("params") or {}
                handle = str(
                    params.get("id") or params.get("title") or best.get("handle") or ""
                )
                choice_key = (group_key, handle)
                self._event_choice_counts[choice_key] = (
                    self._event_choice_counts.get(choice_key, 0) + 1
                )

            summary = "选择收益最高且诅咒风险最低的事件选项"
            return _finalize(observation, scored, summary)
        except Exception:
            return safe_fallback_decision(observation, "事件决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 宝箱 / 幕间
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "宝箱无合法动作")
            scored = []
            for action in actions:
                value = 10.0 if action.get("kind") == "treasure_open" else 1.0
                scored.append((action, value))
            return _finalize(observation, scored, "开启宝箱获取遗物收益")
        except Exception:
            return safe_fallback_decision(observation, "宝箱决策异常，安全兜底")

    def decide_act(self, observation: dict):
        try:
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "幕间无合法动作")
            scored = []
            for action in actions:
                value = 10.0 if action.get("kind") == "act_proceed" else 1.0
                scored.append((action, value))
            return _finalize(observation, scored, "推进到下一幕，继续规划路线")
        except Exception:
            return safe_fallback_decision(observation, "幕间决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 选择界面
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict):
        try:
            selection = (
                scope
                if isinstance(scope, dict) and scope
                else (observation.get("selectionScope") or {})
            )
            candidates = [
                item
                for item in (selection.get("candidates") or [])
                if isinstance(item, dict) and type(item.get("index")) is int
            ]
            if not candidates:
                return make_selection_decision(
                    selection,
                    [],
                    prefer_cancel=True,
                    summary="无候选时安全取消选择",
                )

            try:
                intent = str(classify_selection_intent(selection) or "")
            except Exception:
                intent = ""
            prompt = str(selection.get("prompt") or "")
            text = (intent + " " + prompt).lower()

            worst_first = any(
                key in text
                for key in (
                    "discard",
                    "弃置",
                    "弃掉",
                    "exhaust",
                    "消耗",
                    "remove",
                    "移除",
                    "删除",
                    "transform",
                    "变化",
                    "转化",
                )
            )
            best_first = any(
                key in text
                for key in (
                    "upgrade",
                    "升级",
                    "duplicate",
                    "复制",
                    "copy",
                    "choose",
                    "选择",
                    "获得",
                    "gain",
                    "add",
                )
            )
            ascending = worst_first and not best_first

            scored: list[tuple[int, float]] = []
            for candidate in candidates:
                value = self._selection_value(candidate, text)
                scored.append((candidate["index"], value))

            scored.sort(key=lambda pair: (pair[1] if ascending else -pair[1], pair[0]))
            ranked = [index for index, _ in scored]

            max_count = int(_num(selection.get("max")))
            if max_count > 0:
                ranked = ranked[:max_count]

            min_count = int(_num(selection.get("min")))
            prefer_cancel = (
                bool(selection.get("allowEmpty")) and min_count <= 0 and not ranked
            )

            if ascending:
                summary = "优先弃置/移除低价值卡牌（诅咒、状态与基础牌）"
            else:
                summary = "优先选择价值最高的卡牌或选项"
            return make_selection_decision(
                selection,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=True,
                summary=summary,
                thinking="",
            )
        except Exception:
            try:
                return make_selection_decision(
                    scope if isinstance(scope, dict) else {},
                    [],
                    prefer_cancel=True,
                    summary="选择安全兜底",
                )
            except Exception:
                return safe_fallback_decision(observation, "选择决策异常，安全兜底")

    # ------------------------------------------------------------------
    # 通用兜底
    # ------------------------------------------------------------------

    def decide_other(self, observation: dict):
        try:
            scope = observation.get("selectionScope")
            if isinstance(scope, dict) and scope:
                return self.decide_selection(observation, scope)
            actions = _legal_actions(observation)
            if not actions:
                return safe_fallback_decision(observation, "通用阶段无合法动作")
            scored = []
            for action in actions:
                kind = str(action.get("kind") or "")
                value = 2.0 if kind in ("reachable", "act_proceed", "map_go") else 1.0
                scored.append((action, value))
            return _finalize(observation, scored, "按当前可行动作选择收益最高的一项")
        except Exception:
            return safe_fallback_decision(observation, "通用决策异常，安全兜底")


ALGORITHMS = {
    "silent_a0_deepseek_flash": (
        lambda params: SilentA0Bot(),
        {
            "display_name": "猎手A0 · DeepSeek-Flash",
            "family": "Silent-A0",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": "猎手 A0：以毒伤、虚弱与敏捷格挡滚雪球，低血线优先回复与稳健路线。",
        },
    ),
}
