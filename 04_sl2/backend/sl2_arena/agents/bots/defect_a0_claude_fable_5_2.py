"""故障 A0 · Claude-Fable-5.2 — 集中与充能球经济、冰霜优先防守的 Defect A0 机器人。"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

ALGORITHM_ID = "defect_a0_claude_fable_5_2"
RANK_LIMIT = 3


class DefectA0OrbBot(BaseArenaBot):
    """A0 故障机器人：先铺集中与充能球slots，冰霜叠格挡，闪电/等离子收尾。"""

    # ------------------------------------------------------------------ 生命周期

    def on_run_start(self, seed: str) -> None:
        self._seed = seed or ""
        self._skipped_card_rewards = set()
        self._skip_counts = {}
        self._shop_key = None
        self._shop_tried = set()
        self._event_key = None
        self._event_tried = set()

    def _ensure_state(self) -> None:
        if not hasattr(self, "_skipped_card_rewards"):
            self.on_run_start(getattr(self, "_seed", "") or "")

    # ------------------------------------------------------------------ 通用工具

    def _ctx(self, observation: dict):
        try:
            return extract_context(observation)
        except Exception:
            return None

    def _jitter(self, observation: dict, salt: str) -> float:
        seq = observation.get("decisionSeq")
        try:
            seq = int(seq)
        except Exception:
            seq = 0
        try:
            rng = deterministic_rng(self._seed or "", seq, salt)
            return rng.uniform(-0.05, 0.05)
        except Exception:
            return 0.0

    def _best(self, scored):
        best_action = None
        best_value = -math.inf
        for action, value in scored:
            if value > best_value:
                best_value = value
                best_action = action
        return best_action, best_value

    def _finish(
        self,
        observation: dict,
        scored,
        summary: str,
        thinking: str = "",
        on_choose=None,
    ) -> AgentDecision:
        """按分数降序取前三名候选，被选动作永远排在第一位。"""
        legal = observation.get("legalActions") or []
        by_id: dict[int, dict] = {}
        for action in legal:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if isinstance(aid, int) and aid not in by_id:
                by_id[aid] = action

        table: dict[int, tuple[dict, float]] = {}
        for entry in scored:
            try:
                action, raw = entry
            except Exception:
                continue
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int) or aid not in by_id:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                value = 0.0
            if not math.isfinite(value):
                value = 0.0
            previous = table.get(aid)
            if previous is None or value > previous[1]:
                table[aid] = (by_id[aid], value)

        ranked = sorted(table.values(), key=lambda pair: pair[1], reverse=True)
        if len(ranked) < RANK_LIMIT:
            floor = (ranked[-1][1] if ranked else 0.0) - 1.0
            extras = [a for aid, a in sorted(by_id.items()) if aid not in table]
            for offset, action in enumerate(extras):
                if len(ranked) >= RANK_LIMIT:
                    break
                ranked.append((action, floor - offset))
        if not ranked:
            return safe_fallback_decision(observation, "没有可执行的合法动作")

        top = tuple(ranked[:RANK_LIMIT])
        chosen = top[0][0]
        if on_choose is not None:
            try:
                on_choose(chosen)
            except Exception:
                pass
        return choose_action(chosen, summary=summary, thinking=thinking, scored=top)

    # ------------------------------------------------------------------ 战斗

    def decide_combat(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "战斗上下文解析失败")

        player = observation.get("player") or {}
        enemies = list(ctx.living_enemies or ())
        incoming = total_incoming_damage(enemies) if enemies else 0
        unblocked = unblocked_damage(player, enemies) if enemies else 0
        hp_ratio = ctx.hp_ratio or 0.0

        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            kind = action.get("kind")
            if kind == "play_card":
                scored.append(
                    (
                        action,
                        self._score_play(
                            ctx, action, incoming, unblocked, hp_ratio, enemies
                        ),
                    )
                )
            elif kind == "use_potion":
                scored.append(
                    (
                        action,
                        self._score_potion(ctx, action, incoming, unblocked, hp_ratio),
                    )
                )
            elif kind == "drop_potion":
                scored.append((action, -60.0))

        best_play, best_value = self._best(scored)
        end_turn_value = 2.5 if best_value <= 1.0 else -1.0
        for action in observation.get("legalActions") or ():
            if isinstance(action, dict) and action.get("kind") == "end_turn":
                scored.append((action, end_turn_value))

        best_action, _ = self._best(scored)
        summary = "结束回合并保留资源"
        if best_action is not None:
            kind = best_action.get("kind")
            if kind == "play_card":
                name = "卡牌"
                try:
                    card = card_for_action(ctx, best_action) or {}
                    name = str(card.get("name") or card.get("id") or "卡牌")
                except Exception:
                    name = "卡牌"
                summary = f"打出「{name}」，预计承伤 {unblocked}"
            elif kind == "use_potion":
                summary = f"使用药水稳场，预计承伤 {unblocked}"
            else:
                summary = f"结束回合，预计承伤 {unblocked}"
        return self._finish(observation, scored, summary)

    def _score_play(self, ctx, action, incoming, unblocked, hp_ratio, enemies) -> float:
        try:
            card = card_for_action(ctx, action) or {}
        except Exception:
            card = {}
        try:
            f = parse_card_features(card)
        except Exception:
            return 0.5
        if f.unplayable or f.is_curse_or_status:
            return -80.0

        cost = f.energy_cost if isinstance(f.energy_cost, int) else 0
        if cost < 0:
            cost = 0

        score = 0.0
        damage = f.total_damage or 0
        enemies_count = len(enemies) or 1

        if damage > 0:
            score += 1.15 * damage
            if f.is_aoe:
                score += 0.55 * damage * (enemies_count - 1)
            target = None
            try:
                target = target_enemy_for_action(ctx, action)
            except Exception:
                target = None
            if target:
                try:
                    if f.can_kill(target):
                        score += 12.0
                except Exception:
                    pass

        block = f.block or 0
        if block:
            if unblocked > 0:
                score += 1.35 * min(block, unblocked) + 0.35 * max(0, block - unblocked)
            else:
                score += 0.22 * block

        score += 1.15 * (f.draw or 0)
        score += 1.5 * (f.energy_gain or 0)
        score += 0.45 * (f.star_gain or 0)
        score += 2.2 * (f.apply_vulnerable or 0)
        score += 1.9 * (f.apply_weak or 0)
        score += 1.1 * (f.apply_poison or 0)
        score += 2.0 * (f.gain_strength or 0)
        score += 1.7 * (f.gain_dexterity or 0)
        score += 4.5 * (f.gain_focus or 0)
        if f.heal:
            score += (2.0 if hp_ratio < 0.5 else 0.8) * f.heal

        try:
            turn = int(ctx.turn or 1)
        except Exception:
            turn = 1
        if str(f.card_type or "").lower() == "power":
            score += 2.6 + max(0, 3 - turn) * 0.8

        if f.exhausts:
            score -= 0.7
        score -= 0.5 * cost
        if f.is_x_cost:
            score -= 1.0
        if cost == 0:
            score += 0.6
        return score

    def _score_potion(self, ctx, action, incoming, unblocked, hp_ratio) -> float:
        params = action.get("params") or {}
        text = " ".join(
            str(params.get(key) or "")
            for key in ("id", "name", "renderedDesc", "description")
        ).lower()
        score = 1.2
        if any(
            k in text
            for k in ("damage", "伤害", "爆炸", "fire", "flame", "lightning", "闪电")
        ):
            score += 7.0
        if any(k in text for k in ("block", "格挡", "护甲", "armor", "shield")):
            score += 6.0 if incoming > 0 else 0.5
        if any(k in text for k in ("heal", "治疗", "回复", "regen")):
            score += 8.0 if hp_ratio < 0.5 else 1.0
        if any(
            k in text
            for k in (
                "strength",
                "力量",
                "focus",
                "集中",
                "dexterity",
                "敏捷",
                "energy",
                "能量",
                "draw",
                "抽牌",
            )
        ):
            score += 4.0
        if any(
            k in text for k in ("weak", "虚弱", "vulnerable", "易伤", "poison", "中毒")
        ):
            score += 3.0
        if unblocked >= max(1, ctx.hp or 1):
            score += 20.0
        return score

    # ------------------------------------------------------------------ 选牌

    def _is_curse(self, card) -> bool:
        try:
            return bool(parse_card_features(card).is_curse_or_status)
        except Exception:
            return False

    def _score_card_choice(self, ctx, card) -> float:
        try:
            f = parse_card_features(card)
        except Exception:
            return 1.0
        if f.is_curse_or_status or f.unplayable:
            return -40.0

        score = 2.0
        score += 0.55 * (f.total_damage or 0)
        if f.is_aoe:
            score += 1.8
        score += 0.45 * (f.block or 0)
        score += 1.6 * (f.draw or 0)
        score += 1.3 * (f.energy_gain or 0)
        score += 3.4 * (f.gain_focus or 0)
        score += 1.1 * (f.gain_strength or 0)
        score += 0.9 * (f.gain_dexterity or 0)
        score += 1.0 * (f.apply_vulnerable or 0)
        score += 0.9 * (f.apply_weak or 0)
        score += 0.6 * (f.apply_poison or 0)
        score += 0.7 * (f.heal or 0)

        if str(f.card_type or "").lower() == "power":
            score += 3.2

        text = ""
        if isinstance(card, dict):
            text = " ".join(
                str(card.get(key) or "")
                for key in ("id", "name", "renderedDesc", "description")
            ).lower()
        elif isinstance(card, str):
            text = card.lower()

        if any(k in text for k in ("focus", "集中")):
            score += 3.6
        if any(k in text for k in ("orb", "充能球")):
            score += 2.4
        if any(k in text for k in ("frost", "冰霜")):
            score += 2.0
        if any(k in text for k in ("lightning", "闪电")):
            score += 1.8
        if any(k in text for k in ("dark", "黑暗", "plasma", "等离子")):
            score += 1.2

        rarity = str(f.rarity or "").lower()
        if "rare" in rarity:
            score += 2.2
        elif "uncommon" in rarity:
            score += 1.0

        cost = f.energy_cost if isinstance(f.energy_cost, int) else 0
        if cost > 0:
            score -= 0.3 * cost
        if f.exhausts:
            score -= 1.0

        deck_size = len(ctx.master_deck or ()) if ctx is not None else 0
        if deck_size < 12:
            score += 2.2
        elif deck_size > 15:
            score -= 0.45 * (deck_size - 15)
        return score

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "卡牌奖励上下文缺失")

        key = (ctx.act_index, ctx.total_floor)
        force_take = self._skip_counts.get(key, 0) >= 2

        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            kind = action.get("kind")
            if kind == "card_take":
                try:
                    card = card_for_action(ctx, action) or {}
                except Exception:
                    card = action.get("params") or {}
                scored.append(
                    (
                        action,
                        self._score_card_choice(ctx, card)
                        + self._jitter(observation, "card"),
                    )
                )
            elif kind == "card_alternative":
                label = "other"
                try:
                    label = str(classify_card_alternative(action) or "other").lower()
                except Exception:
                    label = "other"
                if label == "skip":
                    scored.append((action, -10.0 if force_take else 5.0))
                else:
                    scored.append((action, -5.0))

        best_action, _ = self._best(scored)
        summary = "略过本次卡牌奖励"
        if best_action is not None and best_action.get("kind") == "card_take":
            name = "卡牌"
            try:
                card = card_for_action(ctx, best_action) or {}
                name = str(card.get("name") or card.get("id") or "卡牌")
            except Exception:
                name = "卡牌"
            summary = f"选取「{name}」补强牌组"
        elif force_take:
            summary = "为跳出跳过循环，强制选取最优卡牌"

        def _record(chosen: dict) -> None:
            kind = chosen.get("kind")
            if kind == "card_alternative":
                label = ""
                try:
                    label = str(classify_card_alternative(chosen) or "").lower()
                except Exception:
                    label = ""
                if label == "skip":
                    self._skipped_card_rewards.add(key)
                    self._skip_counts[key] = self._skip_counts.get(key, 0) + 1
            elif kind == "card_take":
                self._skipped_card_rewards.discard(key)

        return self._finish(observation, scored, summary, on_choose=_record)

    # ------------------------------------------------------------------ 奖励

    def decide_reward(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "奖励上下文缺失")

        key = (ctx.act_index, ctx.total_floor)
        slots = len(ctx.open_potion_slots or ())

        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            kind = action.get("kind")
            params = action.get("params") or {}
            if kind == "reward_skip":
                scored.append((action, 0.5))
                continue
            if kind != "reward_take":
                continue

            reward_type = str(params.get("type") or "").lower()
            value = 4.0
            if "card" in reward_type:
                value = 4.0 if key not in self._skipped_card_rewards else -30.0
            elif "relic" in reward_type:
                value = 30.0
            elif "potion" in reward_type:
                value = 14.0 if slots > 0 else -15.0
            elif "gold" in reward_type:
                value = 18.0
            elif "key" in reward_type:
                value = 3.0
            elif "max" in reward_type or "hp" in reward_type:
                value = 16.0
            scored.append((action, value))

        best_action, _ = self._best(scored)
        if best_action is not None and best_action.get("kind") == "reward_skip":
            summary = "跳过无价值奖励，直接推进"
        elif best_action is not None:
            rtype = str((best_action.get("params") or {}).get("type") or "")
            summary = f"领取奖励：{rtype or '通用奖励'}"
        else:
            summary = "无可用奖励"
        return self._finish(observation, scored, summary)

    # ------------------------------------------------------------------ 地图

    def _map_weights(self, ctx) -> dict:
        hp_ratio = ctx.hp_ratio or 0.0
        floor = ctx.total_floor or 0
        gold = ctx.gold or 0
        weights = {
            "Monster": 0.55,
            "Elite": 0.0,
            "RestSite": 0.5,
            "Shop": 0.3,
            "Treasure": 1.1,
            "Unknown": 0.6,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        if hp_ratio > 0.62 and floor >= 4:
            weights["Elite"] = 1.0
        elif hp_ratio > 0.45:
            weights["Elite"] = 0.15
        else:
            weights["Elite"] = -0.9
        if hp_ratio < 0.5:
            weights["RestSite"] = 1.4
        if gold >= 160:
            weights["Shop"] = 0.95
        if len(ctx.master_deck or ()) < 10:
            weights["Shop"] = max(weights["Shop"], 0.25)
        return weights

    def _node_value(self, ctx, node_type: str) -> float:
        text = str(node_type or "").lower()
        hp_ratio = ctx.hp_ratio or 0.0
        if "elite" in text:
            return 1.0 if hp_ratio > 0.6 else -0.8
        if "rest" in text:
            return 1.2 if hp_ratio < 0.55 else 0.4
        if "shop" in text:
            return 0.8 if (ctx.gold or 0) >= 150 else 0.2
        if "treasure" in text:
            return 1.3
        if "boss" in text:
            return 0.0
        if "unknown" in text or "event" in text:
            return 0.55
        if "monster" in text or "combat" in text:
            return 0.6
        return 0.4

    def decide_map(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "地图上下文缺失")

        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = self._map_weights(ctx)
        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict) or action.get("kind") != "map_go":
                continue
            params = action.get("params") or {}
            col = params.get("col")
            row = params.get("row")
            node_type = str(params.get("type") or "")
            value = self._node_value(ctx, node_type)
            if graph is not None and isinstance(col, int) and isinstance(row, int):
                try:
                    path_score = graph.best_path_score(col, row, weights)
                except Exception:
                    path_score = None
                if path_score is not None:
                    value = float(path_score) + 0.4 * value
            value += self._jitter(observation, "map")
            scored.append((action, value))

        best_action, best_value = self._best(scored)
        node_label = ""
        if best_action is not None:
            node_label = str((best_action.get("params") or {}).get("type") or "")
        summary = f"前往 {node_label or '下一节点'}（评分 {best_value:.2f}）"
        return self._finish(observation, scored, summary)

    # ------------------------------------------------------------------ 商店

    def decide_shop(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "商店上下文缺失")

        key = (ctx.act_index, ctx.total_floor)
        if self._shop_key != key:
            self._shop_key = key
            self._shop_tried = set()

        gold = ctx.gold or 0
        deck = ctx.master_deck or ()
        has_curse = any(self._is_curse(card) for card in deck)
        slots = len(ctx.open_potion_slots or ())

        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            kind = action.get("kind")
            params = action.get("params") or {}
            handle = str(action.get("handle") or "")

            is_leave = False
            try:
                is_leave = str(classify_shop_action(action) or "").lower() == "leave"
            except Exception:
                is_leave = kind == "shop_leave"
            if is_leave or kind == "shop_leave":
                scored.append((action, 0.2))
                continue
            if kind != "shop_buy":
                continue

            entry = str(params.get("entryType") or "other").lower()
            raw_cost = params.get("cost")
            cost = int(raw_cost) if isinstance(raw_cost, (int, float)) else 9999

            if handle and handle in self._shop_tried:
                scored.append((action, -50.0))
                continue

            if entry == "card":
                try:
                    card = card_for_action(ctx, action) or params
                except Exception:
                    card = params
                value = self._score_card_choice(ctx, card) - 1.0 - cost * 0.055
            elif entry == "relic":
                value = 13.0 - cost * 0.05
            elif entry == "potion":
                base = 8.0 if slots > 0 else -9.0
                value = base - cost * 0.06
            elif entry in ("card_removal", "removal", "purge"):
                base = 12.0 if (has_curse or len(deck) > 18) else 3.0
                value = base - cost * 0.05
            else:
                value = 4.0 - cost * 0.05

            if cost > gold:
                value = -60.0
            scored.append((action, value))

        best_action, _ = self._best(scored)
        summary = "离开商店"
        if best_action is not None and best_action.get("kind") == "shop_buy":
            params = best_action.get("params") or {}
            label = str(params.get("entryType") or "商品")
            summary = f"购买 {label}，剩余金币 {gold}"

        def _record(chosen: dict) -> None:
            if chosen.get("kind") == "shop_buy":
                handle = str(chosen.get("handle") or "")
                if handle:
                    self._shop_tried.add(handle)

        return self._finish(observation, scored, summary, on_choose=_record)

    # ------------------------------------------------------------------ 营火

    def _best_upgrade_value(self, ctx):
        best = None
        for card in ctx.master_deck or ():
            try:
                f = parse_card_features(card)
            except Exception:
                continue
            if getattr(f, "upgraded", False):
                continue
            value = self._score_card_choice(ctx, card)
            if best is None or value > best:
                best = value
        return best

    def decide_rest(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "营火上下文缺失")

        hp_ratio = ctx.hp_ratio or 0.0
        want_heal = hp_ratio < 0.62
        upgrade_value = self._best_upgrade_value(ctx)

        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict) or action.get("kind") != "rest_choose":
                continue
            params = action.get("params") or {}
            label = ""
            try:
                label = str(classify_rest_action(action) or "").lower()
            except Exception:
                label = ""
            text = " ".join(
                str(params.get(key) or "")
                for key in ("id", "title", "name", "description", "renderedDesc")
            ).lower()

            if "rest" in label or "heal" in label or "休息" in text or "回复" in text:
                value = 12.0 if want_heal else 1.5
                if hp_ratio < 0.35:
                    value += 12.0
            elif (
                "smith" in label
                or "upgrade" in label
                or "锻造" in text
                or "升级" in text
            ):
                if upgrade_value is None:
                    value = -5.0
                else:
                    value = (10.0 if not want_heal else 3.0) + min(
                        3.0, upgrade_value * 0.1
                    )
            else:
                value = 4.0
            scored.append((action, value))

        best_action, _ = self._best(scored)
        if best_action is not None and hp_ratio < 0.35:
            summary = "血量危险，营火优先休息回血"
        elif want_heal:
            summary = "血量偏低，营火以回复为主"
        else:
            summary = "血量健康，营火升级核心卡牌"
        return self._finish(observation, scored, summary)

    # ------------------------------------------------------------------ 事件

    def decide_event(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        if ctx is None:
            return safe_fallback_decision(observation, "事件上下文缺失")

        key = (ctx.act_index, ctx.total_floor)
        if self._event_key != key:
            self._event_key = key
            self._event_tried = set()

        hp_ratio = ctx.hp_ratio or 0.0
        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict) or action.get("kind") != "event_choose":
                continue
            params = action.get("params") or {}
            handle = str(action.get("handle") or "")
            text = " ".join(
                str(params.get(key_name) or "")
                for key_name in ("title", "name", "description", "renderedDesc", "text")
            )
            value = 5.0
            try:
                eff = parse_effect_text(text)
            except Exception:
                eff = None
            if eff is not None:
                value += 1.5 * (eff.max_hp_gain or 0)
                value -= 1.6 * (eff.max_hp_loss or 0)
                hp_loss = eff.hp_loss
                if isinstance(hp_loss, bool):
                    value -= 4.0 if hp_loss else 0.0
                elif isinstance(hp_loss, (int, float)):
                    value -= 1.4 * hp_loss * (1.6 if hp_ratio < 0.5 else 0.8)
                value += 0.12 * (eff.gold_gain or 0)
                value -= 0.10 * (eff.gold_loss or 0)
                value += 2.0 * (eff.upgrade_card or 0)
                value += 1.5 * (eff.remove_card or 0)
                value += 1.0 * (eff.draw or 0)
                value += 6.0 * (eff.obtain_relic or 0)
                value += 3.0 * (eff.obtain_potion or 0)
                value += 2.0 * (eff.obtain_card or 0)
                value -= 9.0 * (eff.curse_risk or 0)
            if handle and handle in self._event_tried:
                value -= 60.0
            value += self._jitter(observation, "event")
            scored.append((action, value))

        best_action, _ = self._best(scored)
        summary = "选择收益最稳的事件分支"
        if best_action is not None:
            params = best_action.get("params") or {}
            title = str(params.get("title") or params.get("name") or "")
            if title:
                summary = f"选择事件分支「{title}」"
        if hp_ratio < 0.4:
            summary += "，注意保血"

        def _record(chosen: dict) -> None:
            handle = str(chosen.get("handle") or "")
            if handle:
                self._event_tried.add(handle)

        return self._finish(observation, scored, summary, on_choose=_record)

    # ------------------------------------------------------------------ 宝箱 / 幕间 / 其他

    def decide_treasure(self, observation: dict) -> AgentDecision:
        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            if action.get("kind") == "treasure_open":
                scored.append((action, 10.0))
            else:
                scored.append((action, -5.0))
        return self._finish(observation, scored, "开启宝箱获取遗物")

    def decide_act(self, observation: dict) -> AgentDecision:
        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            if action.get("kind") == "act_proceed":
                scored.append((action, 10.0))
            else:
                scored.append((action, 0.0))
        return self._finish(observation, scored, "推进到下一幕")

    def decide_other(self, observation: dict) -> AgentDecision:
        self._ensure_state()
        priorities = {
            "reward_take": 6.0,
            "reward_skip": 2.0,
            "treasure_open": 6.0,
            "act_proceed": 6.0,
            "map_go": 5.0,
            "rest_choose": 4.0,
            "event_choose": 4.0,
            "card_take": 4.0,
            "shop_buy": 3.0,
            "shop_leave": 1.0,
            "card_alternative": 0.5,
            "end_turn": 0.5,
            "drop_potion": -40.0,
        }
        scored = []
        for action in observation.get("legalActions") or ():
            if not isinstance(action, dict):
                continue
            scored.append((action, priorities.get(action.get("kind"), 1.0)))
        return self._finish(observation, scored, "执行当前场景的通用动作")

    # ------------------------------------------------------------------ 选择界面

    def _selection_direction(self, prompt: str, intent: str) -> int:
        text = f"{prompt} {intent}".lower()
        negative = (
            "移除",
            "删除",
            "消耗",
            "丢弃",
            "弃置",
            "失去",
            "变化",
            "转化",
            "remove",
            "delete",
            "exhaust",
            "discard",
            "lose",
            "transform",
            "destroy",
        )
        positive = (
            "升级",
            "强化",
            "复制",
            "获得",
            "添加",
            "加入",
            "选择",
            "保留",
            "upgrade",
            "duplicate",
            "copy",
            "obtain",
            "add",
            "choose",
            "select",
            "retain",
            "keep",
        )
        if any(token in text for token in negative):
            return -1
        if any(token in text for token in positive):
            return 1
        return 1

    def _card_value(self, ctx, card: dict) -> float:
        try:
            f = parse_card_features(card)
        except Exception:
            return 1.0
        value = 2.0
        value += 0.5 * (f.total_damage or 0)
        value += 0.4 * (f.block or 0)
        value += 1.3 * (f.draw or 0)
        value += 3.0 * (f.gain_focus or 0)
        value += 1.0 * (f.gain_strength or 0)
        value += 0.8 * (f.gain_dexterity or 0)
        if str(f.card_type or "").lower() == "power":
            value += 2.5
        if f.is_curse_or_status:
            value -= 12.0
        if f.unplayable:
            value -= 6.0
        if getattr(f, "upgraded", False):
            value += 0.8
        text = (
            " ".join(
                str(card.get(key) or "")
                for key in ("id", "name", "renderedDesc", "description")
            ).lower()
            if isinstance(card, dict)
            else ""
        )
        if any(k in text for k in ("focus", "集中")):
            value += 2.0
        if any(
            k in text for k in ("orb", "充能球", "frost", "冰霜", "lightning", "闪电")
        ):
            value += 1.2
        return value

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        self._ensure_state()
        ctx = self._ctx(observation)
        raw_candidates = scope.get("candidates") or ()
        candidates = [
            candidate
            for candidate in raw_candidates
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        if not candidates:
            return safe_fallback_decision(observation, "选择界面没有候选项")

        prompt = str(scope.get("prompt") or "")
        intent = ""
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        direction = self._selection_direction(prompt, intent)

        ranked = [
            (candidate["index"], self._card_value(ctx, candidate))
            for candidate in candidates
        ]
        if direction < 0:
            ranked.sort(key=lambda pair: (pair[1], pair[0]))
        else:
            ranked.sort(key=lambda pair: (-pair[1], pair[0]))

        raw_min = scope.get("min")
        raw_max = scope.get("max")
        try:
            min_n = int(raw_min) if raw_min is not None else 0
        except Exception:
            min_n = 0
        try:
            max_n = int(raw_max) if raw_max is not None else max(1, min_n)
        except Exception:
            max_n = max(1, min_n)
        allow_empty = bool(scope.get("allowEmpty"))

        count = min(max(min_n, 0), max(max_n, 0), len(candidates))
        if count <= 0 and not allow_empty:
            count = 1
        chosen = [index for index, _ in ranked[:count]]
        prefer_cancel = count == 0

        if count == 0:
            summary = "不选择任何候选项"
        elif direction < 0:
            summary = f"选出最该被舍弃的 {count} 张候选"
        else:
            summary = f"选出收益最高的 {count} 张候选"

        return make_selection_decision(
            scope,
            chosen,
            prefer_cancel=prefer_cancel,
            prefer_min=True,
            summary=summary,
        )


def _factory(params):
    return DefectA0OrbBot()


ALGORITHMS = {
    "defect_a0_claude_fable_5_2": (
        _factory,
        {
            "display_name": "故障A0 · Claude-Fable-5.2",
            "family": "Defect-A0",
            "color": "#e879f9",
            "version": "1.0.0",
            "description": "A0 故障机器人：先铺集中与充能球，冰霜优先防守，闪电与等离子收尾。",
        },
    ),
}
