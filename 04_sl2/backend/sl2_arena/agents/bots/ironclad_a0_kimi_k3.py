"""铁甲 A0 · Kimi-K3 —— Ironclad（铁甲战士）A0 决策机器人。

角色定位：
- 起始遗物「燃烧之血」：战斗后回复 6 点生命，视作预期恢复，不为贪输出而承受可避免的致命伤。
- 战斗经济：优先兑现斩杀，其次把格挡压到“即将到来的未格挡伤害”上限，再考虑成长/抽牌/高效攻击。
- 成长计划：力量 + 多段攻击、易伤、虚弱；抓牌只补强当前计划或修补短板。
- 路线胃口：按 DAG 全路径评估，生命/药水/卡组强度不足时回避精英，优先可到达的休息点。
- 消耗品：药水保留给精英与 Boss，仅在濒死或决定性收益时使用。
- 选牌界面：严格遵循 min/max/allowEmpty/cancelable/ordered。
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_rest_action,
    classify_selection_intent,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

_RARITY_BONUS = {
    "common": 0.0,
    "uncommon": 2.5,
    "rare": 5.0,
    "basic": -1.0,
    "special": 2.0,
}

_NODE_BASE = {
    "Monster": 3.0,
    "Elite": 5.0,
    "RestSite": 3.5,
    "Shop": 2.5,
    "Treasure": 5.0,
    "Unknown": 3.0,
    "Boss": 7.0,
    "SecondBoss": 7.0,
}


def _num(value) -> float:
    try:
        val = float(value)
    except (TypeError, ValueError):
        return 0.0
    return val if math.isfinite(val) else 0.0


class IroncladA0KimiK3Bot(BaseArenaBot):
    """铁甲战士 A0：稳血线、抢斩杀、按路径价值行棋。"""

    # ------------------------------------------------------------------ 状态
    def _reset(self) -> None:
        self._skipped_card_rewards = set()
        self._shop_key = None
        self._shop_tried = set()
        self._event_key = None
        self._event_tried = set()

    def _ensure(self) -> None:
        if not hasattr(self, "_skipped_card_rewards"):
            self._reset()

    def on_run_start(self, seed: str) -> None:
        self._reset()

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _features(card):
        try:
            return parse_card_features(card)
        except Exception:
            return None

    @staticmethod
    def _deck_counts(ctx) -> dict:
        counts: dict = {}
        for card in ctx.master_deck or []:
            if not isinstance(card, dict):
                continue
            cid = str(card.get("id") or card.get("name") or card.get("cardId") or "")
            if cid:
                counts[cid] = counts.get(cid, 0) + 1
        return counts

    def _wants_removal(self, ctx) -> bool:
        for card in ctx.master_deck or []:
            if not isinstance(card, dict):
                continue
            name = str(card.get("name") or card.get("id") or "").lower()
            ctype = str(card.get("type") or card.get("cardType") or "").lower()
            if "curse" in ctype or "curse" in name:
                return True
        counts = self._deck_counts(ctx)
        basics = sum(
            v
            for k, v in counts.items()
            if "strike" in k.lower() or "defend" in k.lower()
        )
        return basics >= 4

    def _finalize(self, actions, chosen, scores, summary: str, thinking: str = ""):
        """统一输出：选中动作置顶，按分数降序，最多三张候选。"""
        if not actions:
            raise ValueError("empty actions")
        if chosen is None or chosen.get("actionId") is None:
            chosen = max(
                actions, key=lambda a: _num(scores.get(a.get("actionId"), 0.0))
            )
        cid = chosen.get("actionId")

        clean = {}
        for action in actions:
            aid = action.get("actionId")
            if aid is None:
                continue
            clean[aid] = _num(scores.get(aid, 0.0))
        if cid not in clean:
            clean[cid] = 0.0

        others_max = max([v for k, v in clean.items() if k != cid], default=None)
        if others_max is not None and clean[cid] <= others_max:
            clean[cid] = others_max + 0.01

        rows = [
            (a, clean[a.get("actionId")]) for a in actions if a.get("actionId") in clean
        ]
        rows.sort(key=lambda row: (-row[1], str(row[0].get("handle") or "")))
        chosen_rows = [row for row in rows if row[0].get("actionId") == cid]
        rest_rows = [row for row in rows if row[0].get("actionId") != cid]
        ordered = (chosen_rows + rest_rows)[:3]
        scored = tuple((action, float(score)) for action, score in ordered)
        return choose_action(chosen, summary=summary, thinking=thinking, scored=scored)

    # ------------------------------------------------------------- 战斗评分
    def _score_play(self, ctx, action, unblocked: float, incoming: float) -> float:
        try:
            card = card_for_action(ctx, action) or {}
        except Exception:
            card = action.get("params") or {}
        feats = self._features(card)
        if feats is None:
            return 0.0
        if getattr(feats, "is_curse_or_status", False) or getattr(
            feats, "unplayable", False
        ):
            return -60.0

        score = 0.0
        living = max(1, len(ctx.living_enemies))
        enemy = None
        try:
            enemy = target_enemy_for_action(ctx, action)
        except Exception:
            enemy = None

        hits = max(1.0, _num(getattr(feats, "hits", 1)))
        damage = _num(getattr(feats, "damage", 0.0)) * hits
        is_aoe = bool(getattr(feats, "is_aoe", False))

        if damage > 0:
            if is_aoe:
                dealt = damage * living
            elif enemy is not None:
                ehp = max(0.0, _num(effective_hp(enemy)))
                dealt = min(damage, ehp) if ehp > 0 else damage
            else:
                dealt = damage
            score += dealt * 1.0
            if enemy is not None and not is_aoe:
                try:
                    if feats.can_kill(enemy):
                        threat = _num(enemy_incoming_damage(enemy))
                        score += 130.0 + 5.0 * threat
                except Exception:
                    pass
            if is_aoe and living >= 2:
                score += 6.0 * living

        block = _num(getattr(feats, "block", 0.0))
        if block > 0:
            need = max(0.0, unblocked)
            score += min(block, need) * 1.4 + max(0.0, block - need) * 0.15

        heal = _num(getattr(feats, "heal", 0.0))
        if heal > 0:
            score += heal * 1.5

        vuln = _num(getattr(feats, "apply_vulnerable", 0.0))
        if vuln > 0:
            score += 6.0 + 2.0 * vuln
        weak = _num(getattr(feats, "apply_weak", 0.0))
        if weak > 0:
            score += 5.0 + 2.0 * weak + (0.15 * incoming if incoming > 0 else 0.0)
        poison = _num(getattr(feats, "apply_poison", 0.0))
        if poison > 0:
            score += 4.0 * poison

        score += _num(getattr(feats, "gain_strength", 0.0)) * 9.0
        score += _num(getattr(feats, "gain_dexterity", 0.0)) * 7.0
        score += _num(getattr(feats, "gain_focus", 0.0)) * 6.0
        score += _num(getattr(feats, "draw", 0.0)) * 2.5
        score += _num(getattr(feats, "energy_gain", 0.0)) * 6.0
        score += _num(getattr(feats, "star_gain", 0.0)) * 1.0

        score -= _num(getattr(feats, "energy_cost", 0.0)) * 0.7
        score -= _num(getattr(feats, "star_cost", 0.0)) * 0.5
        if getattr(feats, "exhausts", False):
            score -= 0.5
        if getattr(feats, "has_enchantment", False):
            score += 1.0
        if getattr(feats, "upgraded", False):
            score += 0.2
        return score

    def _score_potion(self, ctx, action, unblocked: float) -> float:
        params = action.get("params") or {}
        desc = str(params.get("renderedDesc") or params.get("name") or "")
        lethal = unblocked >= max(1.0, float(ctx.hp))
        if lethal:
            score = 90.0
        elif ctx.hp_ratio < 0.3 and unblocked > 0:
            score = 15.0
        else:
            score = -6.0
        if "格挡" in desc or "Block" in desc:
            score += 3.0
        return score

    # --------------------------------------------------------------- 战斗钩子
    def decide_combat(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "战斗上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "战斗无合法动作")

        player = observation.get("player") or {}
        unblocked = _num(unblocked_damage(player, ctx.living_enemies))
        incoming = _num(total_incoming_damage(ctx.living_enemies))

        scores = {}
        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            if kind == "play_card":
                scores[aid] = self._score_play(ctx, action, unblocked, incoming)
            elif kind == "end_turn":
                scores[aid] = -3.0 - 2.0 * max(0.0, unblocked)
            elif kind == "use_potion":
                scores[aid] = self._score_potion(ctx, action, unblocked)
            elif kind == "drop_potion":
                scores[aid] = -10.0
            else:
                scores[aid] = 0.0

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        kind = chosen.get("kind")
        if kind == "play_card":
            try:
                card = card_for_action(ctx, chosen) or {}
            except Exception:
                card = {}
            name = str(card.get("name") or "")
            summary = f"出牌「{name}」：先兑现斩杀，再按未格挡伤害补防"
        elif kind == "end_turn":
            summary = "结束回合：当前无更高收益出牌，留着能量无益"
        elif kind == "use_potion":
            summary = "使用药水：用于避免濒死或换取决定性收益"
        else:
            summary = "战斗动作：按收益排序选择"
        return self._finalize(actions, chosen, scores, summary)

    # --------------------------------------------------------------- 奖励钩子
    def decide_reward(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "奖励上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "奖励无合法动作")

        key = (ctx.act_index, ctx.total_floor)
        scores = {}
        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            params = action.get("params") or {}
            if kind == "reward_skip":
                scores[aid] = 0.5
            elif kind == "reward_take":
                rtype = str(params.get("type") or "").lower()
                if "gold" in rtype:
                    scores[aid] = 6.0
                elif "relic" in rtype:
                    scores[aid] = 14.0
                elif "potion" in rtype:
                    scores[aid] = 5.0 if ctx.open_potion_slots else 1.0
                elif "card" in rtype:
                    scores[aid] = 8.0
                    if key in self._skipped_card_rewards:
                        scores[aid] = -20.0
                else:
                    scores[aid] = 5.0
            else:
                scores[aid] = 0.0

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        if chosen.get("kind") == "reward_skip":
            summary = "跳过奖励：卡牌奖励此前已放弃，避免重复打开"
        else:
            summary = "领取奖励：金币/遗物/药水优先，卡牌奖励再进入选牌"
        return self._finalize(actions, chosen, scores, summary)

    def _card_value(self, card, counts: dict, ctx) -> float:
        feats = self._features(card)
        if feats is None:
            return 2.0
        if getattr(feats, "is_curse_or_status", False):
            return -20.0
        score = 4.0
        rarity = str(getattr(feats, "rarity", "") or "").lower()
        score += _RARITY_BONUS.get(rarity, 0.0)
        score += min(_num(getattr(feats, "total_damage", 0.0)), 20.0) * 0.12
        score += min(_num(getattr(feats, "block", 0.0)), 16.0) * 0.08
        score += _num(getattr(feats, "draw", 0.0)) * 1.5
        score += _num(getattr(feats, "energy_gain", 0.0)) * 3.5
        score += _num(getattr(feats, "apply_vulnerable", 0.0)) * 2.0
        score += _num(getattr(feats, "apply_weak", 0.0)) * 1.8
        score += _num(getattr(feats, "gain_strength", 0.0)) * 2.5
        score += _num(getattr(feats, "gain_dexterity", 0.0)) * 2.0
        score += _num(getattr(feats, "heal", 0.0)) * 0.8
        if getattr(feats, "is_aoe", False):
            score += 1.5
        if _num(getattr(feats, "energy_cost", 0.0)) >= 3.0:
            score -= 1.0
        cid = str(card.get("id") or card.get("name") or card.get("cardId") or "")
        dup = counts.get(cid, 0)
        if dup >= 2:
            score -= 1.5 * (dup - 1)
        elif dup == 1:
            score -= 0.4
        return score

    def decide_card_reward(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "选牌上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "选牌无合法动作")

        key = (ctx.act_index, ctx.total_floor)
        skip_actions = [a for a in actions if a.get("kind") == "card_alternative"]
        if key in self._skipped_card_rewards and skip_actions:
            scores = {a.get("actionId"): -1.0 for a in actions}
            chosen = skip_actions[0]
            scores[chosen.get("actionId")] = 100.0
            return self._finalize(
                actions, chosen, scores, "跳过该卡牌奖励：本层已放弃过一次，避免循环"
            )

        counts = self._deck_counts(ctx)
        scores = {}
        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            if kind == "card_take":
                try:
                    card = card_for_action(ctx, action) or action.get("params") or {}
                except Exception:
                    card = action.get("params") or {}
                scores[aid] = self._card_value(card, counts, ctx)
            elif kind == "card_alternative":
                scores[aid] = 2.0
            else:
                scores[aid] = 0.0

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        if chosen.get("kind") == "card_alternative":
            self._skipped_card_rewards.add(key)
            summary = "跳过选牌：现有卡牌不符合卡组计划"
        else:
            summary = "选取卡牌：补强输出/防御/成长，避免重复稀释卡组"
        return self._finalize(actions, chosen, scores, summary)

    # ----------------------------------------------------------------- 地图
    def decide_map(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "地图上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "地图无合法动作")

        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = {
            "Monster": 1.0,
            "Elite": 2.5 if ctx.hp_ratio > 0.6 else 1.2,
            "RestSite": 2.5,
            "Shop": 1.6,
            "Treasure": 2.4,
            "Unknown": 1.2,
            "Boss": 5.0,
            "SecondBoss": 5.0,
        }

        scores = {}
        for action in actions:
            params = action.get("params") or {}
            node_type = str(params.get("type") or "")
            score = _NODE_BASE.get(node_type, 2.0)
            if node_type == "Elite":
                if ctx.hp_ratio < 0.45:
                    score -= 4.0
                elif ctx.hp_ratio < 0.65:
                    score -= 1.5
            if node_type == "RestSite" and ctx.hp_ratio < 0.7:
                score += 1.5
            if node_type == "Shop":
                score += 1.5 if ctx.gold >= 80 else -0.5
            col = params.get("col")
            row = params.get("row")
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    future = graph.best_path_score(col, row, weights)
                    if future is not None:
                        score += _num(future) * 0.6
                except Exception:
                    pass
                try:
                    counts = graph.reachable_type_counts(col, row)
                    if ctx.hp_ratio < 0.6:
                        rests = counts.get("RestSite", 0) + counts.get("rest", 0)
                        if rests > 0:
                            score += 1.0
                except Exception:
                    pass
            scores[action.get("actionId")] = score

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        summary = "行棋：按全路径价值权衡精英收益、休息点与商店"
        return self._finalize(actions, chosen, scores, summary)

    # ----------------------------------------------------------------- 商店
    def decide_shop(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "商店上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "商店无合法动作")

        key = (ctx.act_index, ctx.total_floor)
        if getattr(self, "_shop_key", None) != key:
            self._shop_key = key
            self._shop_tried = set()

        counts = self._deck_counts(ctx)
        scores = {}
        leave_id = None
        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            if kind == "shop_leave":
                scores[aid] = 1.0
                leave_id = aid
            elif kind == "shop_buy":
                params = action.get("params") or {}
                entry = str(params.get("entryType") or "").lower()
                cost = _num(params.get("cost"))
                if cost > ctx.gold:
                    scores[aid] = -80.0
                    continue
                if entry == "card_removal":
                    score = 13.0 if self._wants_removal(ctx) else 5.0
                elif entry == "card":
                    try:
                        card = card_for_action(ctx, action) or params
                    except Exception:
                        card = params
                    score = self._card_value(card, counts, ctx) + 1.0 - cost * 0.02
                elif entry == "relic":
                    score = 9.0 - cost * 0.02
                elif entry == "potion":
                    score = 4.0 if ctx.open_potion_slots else -6.0
                else:
                    score = 0.5
                if action.get("handle") in getattr(self, "_shop_tried", set()):
                    score -= 40.0
                scores[aid] = score
            else:
                scores[aid] = 0.0

        if len(getattr(self, "_shop_tried", set())) >= 4 and leave_id is not None:
            scores[leave_id] = 1e5

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        if chosen.get("kind") == "shop_buy" and chosen.get("handle"):
            self._shop_tried.add(chosen.get("handle"))
        summary = "商店：优先删牌/关键补强，留足金币，避免重复购买"
        return self._finalize(actions, chosen, scores, summary)

    # ----------------------------------------------------------------- 休息
    def decide_rest(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "休息点上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "休息点无合法动作")

        scores = {}
        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            if kind != "rest_choose":
                scores[aid] = 0.0
                continue
            try:
                intent = str(classify_rest_action(action) or "")
            except Exception:
                intent = ""
            if intent == "rest":
                scores[aid] = 25.0 * (1.0 - ctx.hp_ratio) + (
                    6.0 if ctx.hp_ratio < 0.5 else 0.0
                )
            elif intent == "smith":
                scores[aid] = 9.0 if ctx.hp_ratio > 0.65 else 2.0
            elif intent == "recall":
                scores[aid] = 4.0
            else:
                scores[aid] = 1.0

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        summary = "休息点：血量安全则升级关键牌，否则回血保命"
        return self._finalize(actions, chosen, scores, summary)

    # ----------------------------------------------------------------- 事件
    def decide_event(self, observation: dict):
        self._ensure()
        try:
            ctx = extract_context(observation)
        except Exception:
            return safe_fallback_decision(observation, "事件上下文解析失败")
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "事件无合法动作")

        event = observation.get("event") or {}
        if not isinstance(event, dict):
            event = {}
        key = (
            ctx.act_index,
            ctx.total_floor,
            str(event.get("id") or event.get("title") or ""),
        )
        if getattr(self, "_event_key", None) != key:
            self._event_key = key
            self._event_tried = set()

        scores = {}
        fallback_id = None
        for action in actions:
            aid = action.get("actionId")
            kind = action.get("kind")
            params = action.get("params") or {}
            if kind == "event_choose":
                text = str(
                    params.get("renderedDesc")
                    or params.get("description")
                    or params.get("title")
                    or ""
                )
                try:
                    eff = parse_effect_text(text)
                except Exception:
                    eff = None
                score = 1.0
                if eff is not None:
                    score += _num(getattr(eff, "gold_gain", 0.0)) * 0.1
                    score -= _num(getattr(eff, "gold_loss", 0.0)) * 0.08
                    score += _num(getattr(eff, "heal", 0.0)) * 0.5
                    score += _num(getattr(eff, "max_hp_gain", 0.0)) * 2.0
                    score -= _num(getattr(eff, "max_hp_loss", 0.0)) * 2.5
                    score -= _num(getattr(eff, "hp_loss", 0.0)) * 0.6
                    score -= _num(getattr(eff, "curse_risk", 0.0)) * 8.0
                    score += _num(getattr(eff, "remove_card", 0.0)) * 3.0
                    score += _num(getattr(eff, "upgrade_card", 0.0)) * 2.0
                    if getattr(eff, "obtain_relic", False):
                        score += 8.0
                    if getattr(eff, "obtain_potion", False):
                        score += 3.0
                if action.get("handle") in getattr(self, "_event_tried", set()):
                    score -= 30.0
                scores[aid] = score
            elif kind in ("act_proceed", "map_go", "shop_leave"):
                scores[aid] = 6.0
                fallback_id = aid
            else:
                scores[aid] = 0.0
                fallback_id = aid

        if len(getattr(self, "_event_tried", set())) >= 2 and fallback_id is not None:
            scores[fallback_id] = 1e5

        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        if chosen.get("kind") == "event_choose" and chosen.get("handle"):
            self._event_tried.add(chosen.get("handle"))
        summary = "事件：按生命/金币/遗物收益与诅咒风险权衡，必要时推进离开"
        return self._finalize(actions, chosen, scores, summary)

    # ------------------------------------------------------------- 宝箱/幕间
    def decide_treasure(self, observation: dict):
        self._ensure()
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "宝箱无合法动作")
        scores = {}
        for action in actions:
            aid = action.get("actionId")
            scores[aid] = 10.0 if action.get("kind") == "treasure_open" else 0.0
        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        return self._finalize(actions, chosen, scores, "打开宝箱：白嫖遗物/金币")

    def decide_act(self, observation: dict):
        self._ensure()
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "幕间无合法动作")
        scores = {}
        for action in actions:
            aid = action.get("actionId")
            scores[aid] = 10.0 if action.get("kind") == "act_proceed" else 1.0
        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        return self._finalize(actions, chosen, scores, "推进到下一幕：继续行棋")

    def decide_other(self, observation: dict):
        self._ensure()
        actions = list(observation.get("legalActions") or [])
        if not actions:
            return safe_fallback_decision(observation, "无合法动作")
        preferred = {
            "act_proceed",
            "map_go",
            "treasure_open",
            "shop_leave",
            "reward_skip",
        }
        scores = {}
        for action in actions:
            aid = action.get("actionId")
            scores[aid] = 5.0 if action.get("kind") in preferred else 0.0
        chosen = max(actions, key=lambda a: scores.get(a.get("actionId"), -1e9))
        return self._finalize(actions, chosen, scores, "通用决策：选择可推进流程的动作")

    # --------------------------------------------------------------- 选择界面
    def _sel_quality(self, cand: dict, upgrading: bool) -> float:
        card = cand.get("card") if isinstance(cand.get("card"), dict) else cand
        feats = self._features(card)
        name = str(card.get("name") or card.get("id") or "")
        lowered = name.lower()
        ctype = str(card.get("type") or card.get("cardType") or "").lower()

        quality = 0.0
        if "curse" in ctype or "curse" in lowered:
            quality -= 50.0
        if "status" in ctype:
            quality -= 30.0
        if feats is not None:
            quality += min(_num(getattr(feats, "total_damage", 0.0)), 24.0) * 0.3
            quality += min(_num(getattr(feats, "block", 0.0)), 18.0) * 0.18
            quality += _num(getattr(feats, "draw", 0.0)) * 2.0
            quality += _num(getattr(feats, "energy_gain", 0.0)) * 3.0
            quality += _num(getattr(feats, "gain_strength", 0.0)) * 3.0
            quality += _num(getattr(feats, "apply_vulnerable", 0.0)) * 1.5
            quality += _num(getattr(feats, "apply_weak", 0.0)) * 1.5
            quality += _num(getattr(feats, "heal", 0.0)) * 1.0
            rarity = str(getattr(feats, "rarity", "") or "").lower()
            quality += {"common": 0.5, "uncommon": 2.0, "rare": 4.0}.get(rarity, 0.0)
            if getattr(feats, "upgraded", False):
                quality -= 8.0 if upgrading else 0.0
        if "strike" in lowered or "defend" in lowered:
            quality -= 5.0
        return quality

    def decide_selection(self, observation: dict, scope: dict):
        self._ensure()
        scope = scope or observation.get("selectionScope") or {}
        if not isinstance(scope, dict):
            scope = {}
        candidates = list(scope.get("candidates") or [])
        prompt = str(scope.get("prompt") or "")
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        lowered = (intent + " " + prompt).lower()
        bad_first = any(
            token in lowered
            for token in (
                "discard",
                "exhaust",
                "remove",
                "transform",
                "弃置",
                "消耗",
                "移除",
                "变化",
                "转化",
                "销毁",
            )
        )
        upgrading = ("upgrade" in lowered) or ("升级" in lowered)

        if not candidates:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=bool(scope.get("allowEmpty") or scope.get("cancelable")),
                prefer_min=True,
                summary="选择界面：无候选，直接取消",
            )

        scored = []
        for pos, cand in enumerate(candidates):
            if not isinstance(cand, dict):
                continue
            idx = cand.get("index")
            if not isinstance(idx, int):
                idx = pos
            scored.append((idx, self._sel_quality(cand, upgrading)))
        if not scored:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=True,
                prefer_min=True,
                summary="选择界面：候选非法，取消",
            )

        if bad_first:
            scored.sort(key=lambda item: item[1])
            summary = "选择界面：优先弃置/消耗/移除最弱或诅咒牌"
        else:
            scored.sort(key=lambda item: -item[1])
            summary = "选择界面：优先保留/加入高质量卡牌"
        ranked = [idx for idx, _ in scored]

        best = scored[0][1] if not bad_first else scored[0][1]
        prefer_cancel = bool(scope.get("allowEmpty")) and not bad_first and best < 2.0
        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=prefer_cancel,
            prefer_min=True,
            summary=summary,
        )


ALGORITHMS = {
    "ironclad_a0_kimi_k3": (
        lambda params: IroncladA0KimiK3Bot(),
        {
            "display_name": "铁甲A0 · Kimi-K3",
            "family": "Ironclad-A0",
            "color": "#f472b6",
            "version": "1.0.0",
            "description": "铁甲战士 A0：燃烧之血节奏、斩杀优先、按路径价值行棋，稳健补强卡组。",
        },
    ),
}
