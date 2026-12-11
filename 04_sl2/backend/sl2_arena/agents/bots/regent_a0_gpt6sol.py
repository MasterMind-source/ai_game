"""Deterministic Regent A0 bot.

Specialization: REGENT, ascension 0, starting relic Pure Water. In combat, manage
Stars independently from energy: spend Divine Right's opening Stars efficiently,
and value Forge and Sovereign Blade more in longer fights. Build toward reliable
damage and scaling while preserving enough energy for useful card combinations.
Out of combat, favor safe elite opportunities, upgrades, and useful card rewards;
heal when missing HP makes the next route meaningfully risky, and remove weak
strikes or curses when affordable. Use potions to prevent substantial damage or
secure a dangerous kill. Selection screens follow the prompt and its count limits.
"""

from __future__ import annotations

from typing import Any

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_shop_action,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    choose_action,
)


class IroncladA0Bot(BaseArenaBot):
    """Regent A0 policy with deterministic action ranking and loop guards."""

    def on_run_start(self, seed: str) -> None:
        self._seed = str(seed)
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._attempted_shop: set[tuple[Any, ...]] = set()
        self._attempted_event: set[tuple[Any, ...]] = set()

    @staticmethod
    def _actions(observation: dict) -> list[dict]:
        rows = observation.get("legalActions") or []
        return [
            row
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("actionId"), int)
        ]

    @staticmethod
    def _summary(text: str) -> str:
        return text[:120]

    def _choose(self, actions: list[dict], scores: list[float], summary: str):
        if not actions:
            return None
        ranked = sorted(
            zip(actions, scores),
            key=lambda pair: (-pair[1], int(pair[0].get("actionId", 0))),
        )
        return choose_action(
            ranked[0][0],
            summary=self._summary(summary),
            scored=[(action, float(score)) for action, score in ranked],
        )

    @staticmethod
    def _player_number(observation: dict, key: str, default: float = 0) -> float:
        player = observation.get("player") or {}
        try:
            return float(player.get(key, default) or 0)
        except (TypeError, ValueError):
            return default

    def _combat_scores(
        self, observation: dict, actions: list[dict]
    ) -> tuple[list[float], str]:
        ctx = extract_context(observation)
        incoming = total_incoming_damage(ctx.living_enemies)
        hp = ctx.hp
        scores: list[float] = []
        for action in actions:
            kind = action.get("kind")
            params = action.get("params") or {}
            score = -20.0

            if kind == "play_card":
                card = card_for_action(ctx, action) or {}
                feat = parse_card_features(card)
                target = target_enemy_for_action(ctx, action)
                score = -2.0
                if feat.unplayable:
                    score = -100.0
                else:
                    score += feat.damage * 0.62 + feat.total_damage * 0.16
                    score += feat.block * (0.42 if incoming > ctx.block else 0.12)
                    score += feat.heal * (0.9 if hp < ctx.max_hp else 0.15)
                    score += feat.draw * 1.25 + feat.energy_gain * 1.7
                    score += feat.star_gain * (1.0 if ctx.stars < 2 else 0.25)
                    score += feat.apply_vulnerable * 2.1 + feat.apply_weak * (
                        1.8 if incoming else 0.5
                    )
                    score += feat.apply_poison * 0.9
                    score += feat.gain_strength * 2.3 + feat.gain_dexterity * 1.8
                    score += feat.gain_focus * 1.2
                    if feat.is_aoe:
                        score += min(6, max(0, len(ctx.living_enemies) - 1)) * 2.0
                    if target and feat.can_kill(target):
                        score += 9.0
                    if feat.is_x_cost:
                        score += min(5, ctx.energy) * 0.7
                    name = str(card.get("name", card.get("id", ""))).lower()
                    if "forge" in name:
                        score += 2.0 + min(4, len(ctx.living_enemies)) * 0.7
                    if "sovereign blade" in name:
                        score += 1.5 + (2.5 if len(ctx.living_enemies) > 1 else 0.0)
                    if feat.exhausts:
                        score -= 0.35
                    if feat.energy_cost > ctx.energy and not feat.is_x_cost:
                        score = -100.0
                    if feat.star_cost > ctx.stars:
                        score = -100.0
            elif kind == "use_potion":
                potion = params.get("potion") or params
                text = str(potion.get("renderedDesc", potion.get("description", "")))
                effect = parse_effect_text(text)
                score = (
                    0.5
                    + effect.damage * 0.35
                    + effect.block * (0.35 if incoming > ctx.block else 0.08)
                )
                score += effect.heal * (0.8 if hp < ctx.max_hp * 0.65 else 0.05)
                score += effect.draw * 1.0 + effect.energy_gain * 1.3
                if effect.damage and any(
                    effect.damage >= effective_hp(enemy)
                    for enemy in ctx.hittable_enemies
                ):
                    score += 5.0
                if incoming <= ctx.block and not effect.damage:
                    score -= 3.5
            elif kind == "drop_potion":
                score = -30.0
            elif kind == "end_turn":
                score = -12.0
                if not any(row.get("kind") == "play_card" for row in actions):
                    score = 1.0
                if incoming > ctx.block:
                    score -= min(8.0, (incoming - ctx.block) * 0.15)
            else:
                score = -15.0
            scores.append(float(score))

        reason = "先处理高威胁敌人并利用可用资源"
        if incoming > ctx.block:
            reason = "优先减轻本回合即将承受的伤害"
        return scores, reason

    def decide_combat(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗阶段没有可用动作")
        scores, summary = self._combat_scores(observation, actions)
        return self._choose(actions, scores, summary)

    def decide_card_reward(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励没有可用选项")
        ctx = extract_context(observation)
        scores = []
        for action in actions:
            kind = action.get("kind")
            card = card_for_action(ctx, action) or {}
            feat = parse_card_features(card) if card else None
            if kind == "card_take":
                score = 2.0
                if feat:
                    score += feat.damage * 0.18 + feat.block * 0.16 + feat.draw * 1.4
                    score += feat.gain_strength * 1.8 + feat.gain_dexterity * 1.2
                    score += feat.apply_vulnerable * 1.2 + feat.energy_gain
                    score += 1.1 if feat.rarity in ("Rare", "rare") else 0
                    score -= 1.5 if feat.is_curse_or_status else 0
                scores.append(float(score))
            elif kind == "card_alternative":
                alt = classify_card_alternative(action).lower()
                is_skip = "skip" in alt or "pass" in alt
                scores.append(0.0 if is_skip else -1.0)
                if is_skip:
                    self._skipped_card_rewards.add((ctx.act_index, ctx.total_floor))
            else:
                scores.append(-10.0)
        return self._choose(actions, scores, "选择能补足伤害、防御或成长的卡牌")

    def decide_reward(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励阶段没有可用选项")
        ctx = extract_context(observation)
        skipped_here = (ctx.act_index, ctx.total_floor) in self._skipped_card_rewards
        scores = []
        for action in actions:
            kind = action.get("kind")
            category = classify_reward_action(action).lower()
            params = action.get("params") or {}
            reward_type = str(params.get("type", params.get("rewardType", ""))).lower()
            is_card = "card" in reward_type or "card" in category
            if kind == "reward_skip":
                score = 0.0
            elif kind == "reward_take":
                score = 3.0
                if "gold" in reward_type:
                    score += min(3.0, float(params.get("gold", 0) or 0) / 30.0)
                elif "relic" in reward_type:
                    score += 5.0
                elif "potion" in reward_type:
                    score += 2.0
                elif is_card:
                    score += -1.0 if skipped_here else 2.0
                else:
                    score += 1.0
                if skipped_here and is_card:
                    score = -50.0
            else:
                score = -10.0
            scores.append(float(score))
        return self._choose(
            actions, scores, "优先领取高价值奖励，避免重复打开已跳过的卡牌奖励"
        )

    def decide_map(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "地图阶段没有可用路线")
        weights = {
            "Elite": 4.0,
            "Treasure": 2.6,
            "RestSite": 2.4,
            "Shop": 1.8,
            "Monster": 1.1,
            "Unknown": 0.9,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        graph = MapGraph.from_observation(observation)
        ctx = extract_context(observation)
        scores = []
        for action in actions:
            params = action.get("params") or {}
            col, row = params.get("col"), params.get("row")
            node_type = str(params.get("type", "Unknown"))
            score = (
                graph.best_path_score(int(col), int(row), weights)
                if col is not None and row is not None
                else 0.0
            )
            if node_type.lower() in ("elite", "boss") and ctx.hp_ratio < 0.55:
                score -= 3.0
            if node_type.lower() in ("restsite", "rest") and ctx.hp_ratio < 0.72:
                score += 2.0
            scores.append(float(score))
        return self._choose(actions, scores, "按生存状态权衡精英收益、休息与后续路线")

    def decide_shop(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店没有可用动作")
        ctx = extract_context(observation)
        key = (
            ctx.act_index,
            ctx.total_floor,
            str((observation.get("event") or {}).get("id", "shop")),
        )
        scores = []
        for action in actions:
            kind = action.get("kind")
            category = classify_shop_action(action).lower()
            params = action.get("params") or {}
            cost = float(params.get("cost", 0) or 0)
            entry = str(params.get("entryType", "other")).lower()
            identity = (entry, str(params.get("id", params.get("title", ""))), cost)
            attempted = key + identity in self._attempted_shop
            if kind == "shop_leave" or category == "leave":
                score = 0.0
            elif kind == "shop_buy":
                affordable = ctx.gold >= cost
                if entry == "relic":
                    score = 8.0
                elif entry == "card_removal":
                    score = 7.0 if len(ctx.master_deck) >= 8 else 3.0
                elif entry == "card":
                    card = card_for_action(ctx, action) or {}
                    feat = parse_card_features(card) if card else None
                    score = 3.5 + (feat.draw * 0.6 + feat.gain_strength if feat else 0)
                elif entry == "potion":
                    score = 2.0 if ctx.open_potion_slots else -2.0
                else:
                    score = 1.0
                if not affordable or attempted:
                    score = -10.0
                else:
                    self._attempted_shop.add(key + identity)
            else:
                score = -10.0
            scores.append(float(score))
        return self._choose(actions, scores, "购买当前最有价值且负担得起的补强")

    def decide_rest(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "休息点没有可用选项")
        ctx = extract_context(observation)
        scores = []
        for action in actions:
            choice = classify_rest_action(action).lower()
            params = action.get("params") or {}
            label = " ".join(
                (
                    choice,
                    str(params.get("id", "")),
                    str(params.get("title", "")),
                    str(params.get("description", "")),
                )
            ).lower()
            if "heal" in label or "rest" in label:
                score = 5.0 if ctx.hp_ratio < 0.72 else 0.5
                score += (1.0 - ctx.hp_ratio) * 5.0
            elif "upgrade" in label or "smith" in label:
                score = 5.0 if ctx.hp_ratio >= 0.55 else 1.0
            else:
                score = 2.0
            scores.append(float(score))
        return self._choose(actions, scores, "低生命时恢复，高生命时优先强化牌组")

    def decide_event(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件没有可用选项")
        ctx = extract_context(observation)
        event = observation.get("event") or {}
        key = (
            ctx.act_index,
            ctx.total_floor,
            str(event.get("id", event.get("title", ""))),
        )
        scores = []
        for action in actions:
            params = action.get("params") or {}
            identity = (
                str(params.get("id", "")),
                str(params.get("index", "")),
                str(params.get("title", "")),
            )
            attempted = key + identity in self._attempted_event
            text = " ".join(
                str(params.get(k, "")) for k in ("title", "description", "renderedDesc")
            ).lower()
            effect = parse_effect_text(text)
            score = (
                effect.gold_gain * 0.12
                + effect.obtain_relic * 5
                + effect.obtain_potion * 2
            )
            score += (
                effect.obtain_card * 2
                + effect.upgrade_card * 2
                + effect.remove_card * 2
            )
            score += effect.heal * (0.8 if ctx.hp_ratio < 0.75 else 0.2)
            score -= effect.gold_loss * 0.12 + effect.hp_loss * (
                1.0 if ctx.hp_ratio < 0.5 else 0.45
            )
            score -= effect.max_hp_loss * 2 + effect.curse_risk * 2
            if not text:
                score = 1.0
            if attempted:
                score = -10.0
            else:
                self._attempted_event.add(key + identity)
            scores.append(float(score))
        return self._choose(actions, scores, "选择收益明确且代价可承受的事件选项")

    def decide_treasure(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "宝箱没有可用动作")
        return self._choose(
            actions,
            [
                5.0 if action.get("kind") == "treasure_open" else 0.0
                for action in actions
            ],
            "开启宝箱获取遗物",
        )

    def decide_act(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "章节阶段没有可用动作")
        return self._choose(
            actions,
            [5.0 if action.get("kind") == "act_proceed" else 0.0 for action in actions],
            "继续前往下一章节",
        )

    def decide_selection(self, observation: dict, scope: dict):
        candidates = scope.get("candidates") or []
        ranked = []
        for candidate in candidates:
            card = candidate if isinstance(candidate, dict) else {}
            feat = parse_card_features(card)
            value = feat.damage * 0.2 + feat.block * 0.15 + feat.draw * 1.0
            value += (
                feat.gain_strength * 1.3 + feat.gain_dexterity + feat.apply_vulnerable
            )
            value -= 3.0 if feat.is_curse_or_status else 0.0
            ranked.append((int(card.get("index", -1)), float(value)))
        ranked.sort(key=lambda row: (-row[1], row[0]))
        indices = [index for index, _ in ranked if index >= 0]
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=False,
            prefer_min=True,
            summary="按选择提示优先保留或处理价值较低的牌",
        )

    def decide_other(self, observation: dict):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "当前阶段没有可用动作")
        scores = [
            1.0
            if action.get("kind") in ("event_choose", "act_proceed", "treasure_open")
            else 0.0
            for action in actions
        ]
        return self._choose(actions, scores, "选择当前阶段安全且有进展的合法动作")


ALGORITHMS = {
    "regent_a0_gpt6sol": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "储君A0 · GPT-6-Sol",
            "family": "Regent-A0",
            "color": "#f97316",
            "version": "1.0.0",
            "description": "REGENT A0 策略：分开管理星辰与能量，兼顾战斗成长、路线风险与牌组强化。",
        },
    ),
}
