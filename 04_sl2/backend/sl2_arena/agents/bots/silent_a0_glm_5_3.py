"""猎手A0 · GLM-5.3 — SILENT / Ascension 0 竞技场决策体。

战斗：剧毒与匕首滚雪球、按来袭伤害精确格挡、残血时药水兜底。
战外：低血量规避精英、优先篝火治疗与商店删牌、升级核心卡。
"""

from __future__ import annotations

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    unblocked_damage,
)

_NODE_CN = {
    "Monster": "普通战斗",
    "Elite": "精英战",
    "RestSite": "篝火",
    "Shop": "商店",
    "Treasure": "宝箱",
    "Unknown": "未知事件",
    "Boss": "首领",
    "SecondBoss": "次级首领",
}


class SilentA0Bot(BaseArenaBot):
    """SILENT A0：毒伤 / 格挡双轴的确定性机器人。"""

    # ------------------------------------------------------------- 运行状态
    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._shop_attempts: dict[tuple[int, int], set[int]] = {}
        self._event_attempts: dict[tuple, set[int]] = {}

    # ------------------------------------------------------------- 基础工具
    @staticmethod
    def _legal(observation: dict) -> list[dict]:
        out: list[dict] = []
        for action in observation.get("legalActions") or []:
            if isinstance(action, dict) and isinstance(action.get("actionId"), int):
                out.append(action)
        return out

    @staticmethod
    def _ranked(scored) -> list[tuple[dict, float]]:
        pairs = [(action, float(score)) for action, score in scored]
        pairs.sort(key=lambda t: (-t[1], t[0].get("actionId", 0)))
        return pairs

    @staticmethod
    def _decision(pairs, summarizer):
        chosen = pairs[0][0]
        return choose_action(chosen, summary=summarizer(chosen), scored=pairs[:3])

    @staticmethod
    def _has_power(enemy: dict, key: str) -> bool:
        for power in enemy.get("powers") or []:
            if not isinstance(power, dict):
                continue
            text = " ".join(
                str(power.get(k, "")) for k in ("id", "name", "powerId")
            ).lower()
            if key in text:
                return True
        return False

    # ------------------------------------------------------------- 卡牌估值
    def _card_pick_value(self, card) -> float:
        try:
            if not card:
                return 0.0
            features = parse_card_features(card)
        except Exception:
            return 0.0
        if features.is_curse_or_status:
            return -50.0
        value = 0.0
        value += features.total_damage * 0.8
        value += (features.block or 0) * 1.0
        value += (features.draw or 0) * 5.0
        value += (features.energy_gain or 0) * 6.0
        if features.apply_poison:
            value += 6.0
        if features.apply_vulnerable:
            value += 5.0
        if features.apply_weak:
            value += 4.0
        if features.gain_strength or features.gain_dexterity or features.gain_focus:
            value += 6.0
        if features.heal:
            value += 3.0
        rarity = str(features.rarity or "").lower()
        if "rare" in rarity or "稀有" in rarity:
            value += 5.0
        elif "uncommon" in rarity or "罕见" in rarity:
            value += 2.5
        if features.upgraded:
            value += 1.5
        return value

    def _has_removable(self, ctx) -> bool:
        for card in ctx.master_deck or []:
            if not isinstance(card, dict):
                continue
            try:
                features = parse_card_features(card)
            except Exception:
                continue
            if features.is_curse_or_status:
                return True
            name = str(card.get("name") or card.get("id") or "").lower()
            if "strike" in name or "defend" in name or "打击" in name or "防御" in name:
                return True
        return False

    # ------------------------------------------------------------- 战斗
    def _score_play(self, ctx, action: dict, incoming: int, hp_ratio: float) -> float:
        card = card_for_action(ctx, action)
        if not card:
            return -40.0
        try:
            features = parse_card_features(card)
        except Exception:
            return -10.0
        if features.unplayable or features.is_curse_or_status:
            return -60.0
        enemy = target_enemy_for_action(ctx, action)
        living = [e for e in (ctx.hittable_enemies or []) if isinstance(e, dict)]
        score = 0.0

        # 防御：按未被格挡的来袭伤害计价，避免过量格挡
        block = features.block or 0
        if block:
            need = max(0, incoming - (ctx.block or 0))
            if need > 0:
                score += min(block, need)
                if block >= need:
                    score += 4.0  # 完全抵消本回合伤害
            else:
                score += block * 0.35  # 无压力时格挡贬值

        # 伤害 / 击杀
        damage = features.total_damage or 0
        vulnerable_target = enemy is not None and self._has_power(enemy, "vuln")
        if features.is_aoe and living:
            total = 0.0
            kills = 0
            for target in living:
                hp = effective_hp(target)
                total += min(damage, hp)
                if features.can_kill(target):
                    kills += 1
            score += total * 1.05 + 25.0 * kills
        elif enemy is not None:
            if features.can_kill(enemy):
                score += 40.0
            score += min(damage, effective_hp(enemy)) * (
                1.6 if vulnerable_target else 1.1
            )
        else:
            score += damage * 0.9

        # 增益 / 减益
        if features.apply_vulnerable:
            score += 6.0
        if features.apply_weak:
            pressure = enemy_incoming_damage(enemy) if enemy is not None else incoming
            score += 7.0 if pressure >= 10 else 3.0
        if features.apply_poison:
            scale = effective_hp(enemy) if enemy is not None else 20
            score += 5.0 + min(8.0, scale / 6.0)
        if features.gain_strength:
            score += 7.0
        if features.gain_dexterity or features.gain_focus:
            score += 6.0
        if features.draw:
            score += 6.0 * features.draw
        if features.energy_gain:
            score += 7.0 * features.energy_gain
        if features.heal:
            score += features.heal * (1.0 - hp_ratio) * 4.0
        if features.star_gain:
            score += 2.0 * features.star_gain

        cost = (
            features.energy_cost
            if features.energy_cost and features.energy_cost > 0
            else 0
        )
        score -= cost * 1.2
        if features.exhausts:
            score += 1.0
        return score

    def _score_potion(
        self, ctx, action: dict, incoming: int, hp_ratio: float, boss_fight: bool
    ) -> float:
        params = action.get("params") or {}
        potions = [p for p in (ctx.potions or []) if isinstance(p, dict)]
        potion = None
        slot = params.get("slot", params.get("potionSlot", params.get("index")))
        if (
            isinstance(slot, int)
            and 0 <= slot < len(potions)
            and not potions[slot].get("empty")
        ):
            potion = potions[slot]
        if potion is None:
            pid = params.get("id") or params.get("potionId")
            for candidate in potions:
                if candidate.get("empty"):
                    continue
                if pid and (
                    candidate.get("id") == pid or candidate.get("potionId") == pid
                ):
                    potion = candidate
                    break
        if potion is None:
            return 0.0
        try:
            effect = parse_effect_text(
                str(potion.get("renderedDesc") or potion.get("description") or "")
            )
        except Exception:
            effect = parse_effect_text("")
        danger = incoming >= max(8, int((ctx.max_hp or 70) * 0.12)) or hp_ratio <= 0.45
        value = 0.0
        if effect.heal:
            value += 20.0 if hp_ratio < 0.6 else 2.0
        if effect.block:
            value += 16.0 if danger else 3.0
        if effect.damage:
            value += 14.0 if (boss_fight or danger) else 4.0
        if effect.draw or effect.energy_gain:
            value += 10.0 if boss_fight else 3.0
        if effect.gold_gain:
            value += 6.0
        if value == 0.0:
            value = 8.0 if (boss_fight and danger) else 1.0
        return value

    def decide_combat(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗中无合法动作")
        ctx = extract_context(observation)
        player = observation.get("player") or {}
        enemies = [e for e in (ctx.enemies or []) if isinstance(e, dict)]
        incoming = unblocked_damage(player, enemies) if enemies else 0
        hp_ratio = ctx.hp_ratio if ctx.max_hp else 1.0
        encounter = str(ctx.encounter_id or "").lower()
        boss_fight = (
            "boss" in encounter
            or "elite" in encounter
            or any((e.get("maxHp") or e.get("hp") or 0) >= 60 for e in enemies)
        )
        scored: list[tuple[dict, float]] = []
        for action in actions:
            kind = action.get("kind")
            if kind == "play_card":
                score = self._score_play(ctx, action, incoming, hp_ratio)
            elif kind == "end_turn":
                score = (
                    0.5
                    if not any(a.get("kind") == "play_card" for a in actions)
                    else 0.0
                )
            elif kind == "use_potion":
                score = self._score_potion(ctx, action, incoming, hp_ratio, boss_fight)
            elif kind == "drop_potion":
                score = -30.0
            else:
                score = -5.0
            scored.append((action, score))
        pairs = self._ranked(scored)

        def summarize(action: dict) -> str:
            kind = action.get("kind")
            if kind == "play_card":
                card = card_for_action(ctx, action) or {}
                return f"打出「{card.get('name') or '卡牌'}」，优先处理来袭伤害与击杀线"
            if kind == "use_potion":
                return "危机或首领战中使用药水，稳住血线"
            if kind == "end_turn":
                return "结束回合，保留资源"
            return f"执行 {kind}"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 卡牌奖励
    def decide_card_reward(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励无合法动作")
        ctx = extract_context(observation)
        key = (ctx.act_index, ctx.total_floor)
        revisit = key in self._skipped_card_rewards
        deck_size = len(ctx.master_deck or [])
        threshold = 8.0 if deck_size < 16 else 10.5
        scored: list[tuple[dict, float]] = []
        best_value = -1e9
        for action in actions:
            kind = action.get("kind")
            if kind == "card_take":
                card = card_for_action(ctx, action)
                value = self._card_pick_value(card)
                best_value = max(best_value, value)
                scored.append((action, value))
            elif kind == "card_alternative":
                label = (classify_card_alternative(action) or "").lower()
                score = 4.0 if "skip" in label else 0.5
                if revisit:
                    score += 100.0
                scored.append((action, score))
            elif kind == "reward_skip":
                scored.append((action, 3.5 + (100.0 if revisit else 0.0)))
            else:
                scored.append((action, 0.0))
        pairs = self._ranked(scored)
        chosen = pairs[0][0]
        chosen_is_skip = chosen.get("kind") in ("card_alternative", "reward_skip")
        if chosen_is_skip and best_value < threshold:
            self._skipped_card_rewards.add(key)

        def summarize(action: dict) -> str:
            if action.get("kind") == "card_take":
                card = card_for_action(ctx, action) or {}
                return f"选入「{card.get('name') or '新卡'}」，补充毒伤或防御轴线"
            return "卡牌质量不足，跳过以保持卡组精炼"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 普通奖励
    def decide_reward(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励界面无合法动作")
        ctx = extract_context(observation)
        key = (ctx.act_index, ctx.total_floor)
        scored: list[tuple[dict, float]] = []
        for action in actions:
            kind = action.get("kind")
            if kind == "reward_take":
                params = action.get("params") or {}
                rtype = str(params.get("type") or params.get("rewardType") or "")
                if "card" in rtype.lower():
                    score = -50.0 if key in self._skipped_card_rewards else 18.0
                elif "gold" in rtype.lower():
                    score = 16.0 + (params.get("gold") or 0) * 0.05
                elif "relic" in rtype.lower():
                    score = 20.0
                elif "potion" in rtype.lower():
                    score = 12.0 if ctx.open_potion_slots else 5.0
                else:
                    score = 10.0
                scored.append((action, score))
            elif kind == "reward_skip":
                scored.append((action, 1.0))
            else:
                scored.append((action, 0.0))
        pairs = self._ranked(scored)

        def summarize(action: dict) -> str:
            if action.get("kind") == "reward_take":
                rtype = str((action.get("params") or {}).get("type") or "奖励")
                return f"领取奖励（{rtype}），扩充资源"
            return "跳过剩余奖励，继续前进"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 路线
    def decide_map(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "地图无合法动作")
        ctx = extract_context(observation)
        hp_ratio = ctx.hp_ratio if ctx.max_hp else 1.0
        weights = {
            "Elite": 4.0 if hp_ratio >= 0.65 else -3.0,
            "RestSite": 3.5 if hp_ratio < 0.75 else 1.5,
            "Shop": 2.0 if (ctx.gold or 0) >= 120 else 0.5,
            "Treasure": 5.0,
            "Unknown": 1.5,
            "Monster": 1.2,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None
        scored: list[tuple[dict, float]] = []
        for action in actions:
            if action.get("kind") != "map_go":
                scored.append((action, -10.0))
                continue
            params = action.get("params") or {}
            node_type = str(params.get("type") or "")
            score = weights.get(node_type, 0.5)
            if graph is not None:
                try:
                    col, row = int(params.get("col")), int(params.get("row"))
                    score += 0.25 * graph.best_path_score(col, row, weights)
                except Exception:
                    pass
            scored.append((action, score))
        pairs = self._ranked(scored)

        def summarize(action: dict) -> str:
            node_type = str((action.get("params") or {}).get("type") or "下一节点")
            label = _NODE_CN.get(node_type, node_type)
            if node_type == "Elite" and hp_ratio < 0.65:
                return "血量偏低，规避精英"
            return f"前往{label}，兼顾血量恢复与资源积累"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 商店
    def decide_shop(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店无合法动作")
        ctx = extract_context(observation)
        key = (ctx.act_index, ctx.total_floor)
        attempted = self._shop_attempts.setdefault(key, set())
        gold = ctx.gold or 0
        scored: list[tuple[dict, float]] = []
        for action in actions:
            kind = action.get("kind")
            action_id = action.get("actionId")
            if kind == "shop_leave":
                scored.append((action, 1.0 + (20.0 if attempted else 0.0)))
                continue
            if kind != "shop_buy":
                scored.append((action, 0.0))
                continue
            if action_id in attempted:
                scored.append((action, -100.0))  # 防循环：已尝试未推进
                continue
            params = action.get("params") or {}
            entry_type = str(params.get("entryType") or "")
            cost = params.get("cost")
            cost = cost if isinstance(cost, (int, float)) else 0
            if entry_type == "card":
                card = card_for_action(ctx, action)
                value = self._card_pick_value(card)
                score = value - cost / 12.0
                if value >= 10.0 and gold - cost >= 50:
                    score += 3.0
                if gold - cost < 0:
                    score = -50.0
            elif entry_type == "relic":
                score = 10.0 if gold - cost >= 60 else -5.0
            elif entry_type == "potion":
                score = 8.0 if (ctx.open_potion_slots and gold - cost >= 60) else -5.0
            elif entry_type == "card_removal":
                score = (
                    12.0 if (gold - cost >= 60 and self._has_removable(ctx)) else -5.0
                )
            else:
                score = 2.0 if gold - cost >= 80 else -5.0
            scored.append((action, score))
        pairs = self._ranked(scored)
        chosen = pairs[0][0]
        if chosen.get("kind") == "shop_buy":
            attempted.add(chosen.get("actionId"))

        def summarize(action: dict) -> str:
            if action.get("kind") == "shop_leave":
                return "无高性价比商品，离开商店"
            entry_type = str((action.get("params") or {}).get("entryType") or "商品")
            return f"购买{entry_type}，强化卡组与资源"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 篝火
    def decide_rest(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "篝火无合法动作")
        ctx = extract_context(observation)
        hp_ratio = ctx.hp_ratio if ctx.max_hp else 1.0
        scored: list[tuple[dict, float]] = []
        for action in actions:
            label = (classify_rest_action(action) or "").lower()
            text = label + " " + str(action.get("params") or "").lower()
            if "rest" in text or "heal" in text or "休息" in text:
                score = 20.0 if hp_ratio < 0.62 else 4.0
            elif (
                "smith" in text or "upgrade" in text or "升级" in text or "锻造" in text
            ):
                score = 16.0 if hp_ratio >= 0.62 else 5.0
            else:
                score = 1.0
            scored.append((action, score))
        pairs = self._ranked(scored)

        def summarize(action: dict) -> str:
            text = (
                (classify_rest_action(action) or "") + str(action.get("params") or "")
            ).lower()
            if "smith" in text or "upgrade" in text or "升级" in text:
                return "血量健康，升级核心卡提升上限"
            return "血量偏低，休息恢复生命"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 事件
    def decide_event(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件无合法动作")
        ctx = extract_context(observation)
        event = observation.get("event") or {}
        key = (
            ctx.act_index,
            ctx.total_floor,
            str(event.get("id") or event.get("title") or ""),
        )
        attempted = self._event_attempts.setdefault(key, set())
        hp_ratio = ctx.hp_ratio if ctx.max_hp else 1.0
        gold = ctx.gold or 0
        scored: list[tuple[dict, float]] = []
        for action in actions:
            if action.get("actionId") in attempted:
                scored.append((action, -100.0))  # 防循环：换一个选项
                continue
            params = action.get("params") or {}
            text = " ".join(
                str(params.get(k, ""))
                for k in ("title", "description", "renderedDesc", "text", "label")
            )
            try:
                effect = parse_effect_text(text)
            except Exception:
                effect = parse_effect_text("")
            score = 2.0
            score += (effect.gold_gain or 0) * 0.3
            score -= (effect.gold_loss or 0) * (0.6 if gold < 100 else 0.4)
            score += (effect.max_hp_gain or 0) * 1.5
            score -= (effect.max_hp_loss or 0) * 1.5
            score -= (effect.hp_loss or 0) * (2.0 - hp_ratio) * 0.8
            score += (effect.heal or 0) * 0.8
            if effect.obtain_relic:
                score += 12.0
            if effect.obtain_card:
                score += 6.0
            if effect.upgrade_card:
                score += 8.0
            if effect.remove_card:
                score += 7.0
            if effect.curse_risk:
                score -= 10.0
            if effect.transform_card:
                score += 1.0
            scored.append((action, score))
        pairs = self._ranked(scored)
        chosen = pairs[0][0]
        if chosen.get("kind") == "event_choose":
            attempted.add(chosen.get("actionId"))

        def summarize(action: dict) -> str:
            params = action.get("params") or {}
            title = params.get("title") or params.get("label") or "选项"
            return f"事件选择「{title}」，权衡收益与风险"

        return self._decision(pairs, summarize)

    # ------------------------------------------------------------- 宝箱 / 层间
    def decide_treasure(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "宝箱无合法动作")
        scored = [
            (a, 5.0 if a.get("kind") == "treasure_open" else 0.0) for a in actions
        ]
        pairs = self._ranked(scored)
        return self._decision(pairs, lambda a: "开启宝箱，获取遗物")

    def decide_act(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "层间无合法动作")
        scored = [(a, 5.0 if a.get("kind") == "act_proceed" else 0.0) for a in actions]
        pairs = self._ranked(scored)
        return self._decision(pairs, lambda a: "进入下一幕")

    # ------------------------------------------------------------- 兜底
    def decide_other(self, observation: dict):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "无合法动作")
        preference = {
            "act_proceed": 5.0,
            "treasure_open": 5.0,
            "shop_leave": 4.0,
            "reward_skip": 3.0,
            "end_turn": 2.0,
            "card_alternative": 1.0,
        }
        scored = [(a, preference.get(a.get("kind"), 0.0)) for a in actions]
        pairs = self._ranked(scored)
        return self._decision(pairs, lambda a: f"执行 {a.get('kind')}，保持推进")

    # ------------------------------------------------------------- 选择界面
    def _resolve_candidate_card(self, ctx, candidate: dict):
        if any(
            k in candidate
            for k in ("energyCost", "cost", "renderedDesc", "upgrade", "description")
        ):
            return candidate
        handle = candidate.get("handle")
        card_id = candidate.get("id") or candidate.get("cardId")
        pools = (
            list(ctx.hand or [])
            + list(ctx.master_deck or [])
            + list(ctx.discard_pile or [])
            + list(ctx.exhaust_pile or [])
        )
        for card in pools:
            if not isinstance(card, dict):
                continue
            if handle and card.get("cardInstanceId") == handle:
                return card
            if card_id and (card.get("id") == card_id or card.get("cardId") == card_id):
                return card
        return candidate

    def _candidate_value(self, ctx, candidate: dict) -> float:
        card = self._resolve_candidate_card(ctx, candidate)
        card_value = self._card_pick_value(card)
        text = " ".join(
            str(candidate.get(k, ""))
            for k in ("renderedDesc", "description", "title", "label")
        )
        if text.strip():
            try:
                effect = parse_effect_text(text)
            except Exception:
                effect = parse_effect_text("")
            bonus = 0.0
            bonus += (effect.gold_gain or 0) * 0.3
            bonus += (effect.max_hp_gain or 0) * 1.5
            bonus += (effect.heal or 0) * 0.8
            bonus += 12.0 if effect.obtain_relic else 0.0
            bonus += 6.0 if effect.obtain_card else 0.0
            bonus -= (effect.hp_loss or 0) * 0.8
            bonus -= (effect.gold_loss or 0) * 0.4
            bonus -= 10.0 if effect.curse_risk else 0.0
            return card_value + bonus
        return card_value

    def decide_selection(self, observation: dict, scope: dict):
        scope = scope or {}
        candidates = [c for c in (scope.get("candidates") or []) if isinstance(c, dict)]
        cancelable = bool(scope.get("cancelable"))
        if not candidates:
            return make_selection_decision(
                scope, [], prefer_cancel=cancelable, summary="无候选，按规则取消"
            )
        ctx = extract_context(observation)
        prompt = str(scope.get("prompt") or "")
        negative = any(
            k in prompt
            for k in ("弃", "移除", "删除", "消耗", "discard", "remove", "exhaust")
        )
        ranked: list[tuple[int, float]] = []
        for candidate in candidates:
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            ranked.append((index, self._candidate_value(ctx, candidate)))
        if not ranked:
            return make_selection_decision(
                scope, [], prefer_cancel=cancelable, summary="候选无效，按规则取消"
            )
        if negative:
            ranked.sort(key=lambda t: (t[1], t[0]))  # 移除 / 弃置：优先价值最低
        else:
            ranked.sort(key=lambda t: (-t[1], t[0]))  # 升级 / 获取：优先价值最高
        indices = [index for index, _ in ranked]
        minimum = scope.get("min")
        if minimum == 0 and cancelable and all(value <= 0 for _, value in ranked):
            return make_selection_decision(
                scope, [], prefer_cancel=True, summary="候选无收益，选择取消"
            )
        if negative:
            summary = "按提示舍弃价值最低的牌，保持卡组质量"
        else:
            summary = "按提示选择收益最高的目标"
        return make_selection_decision(scope, indices, summary=summary)


ALGORITHMS = {
    "silent_a0_glm_5_3": (
        lambda params: SilentA0Bot(),
        {
            "display_name": "猎手A0 · GLM-5.3",
            "family": "Silent-A0",
            "color": "#34d399",
            "version": "1.0.0",
            "description": "寂静A0：剧毒与匕首滚雪球，精确格挡保血，残血避精英，优先篝火治疗与删牌升级。",
        },
    ),
}
