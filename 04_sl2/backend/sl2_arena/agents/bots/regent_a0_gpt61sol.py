from __future__ import annotations

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


class RegentA0Bot(BaseArenaBot):
    """REGENT A0 strategy.

    Character: REGENT. Ascension: 0. Starting relic: Divine Right.

    Combat: spend opening Stars independently of energy, prevent dangerous
    incoming damage, and finish enemies before investing in more scaling.
    Favor Forge and Sovereign Blade development in longer fights.

    Outside combat: take moderate elite routes while healthy, seek healing
    when injured, remove curses before starter cards, and upgrade engine cards.
    Spend consumables to prevent substantial damage or secure important kills.

    Selection screens: follow the supplied intent and constraints; discard,
    exhaust, or remove weak cards, and retain or upgrade productive engine cards.
    """

    def on_run_start(self, seed: str) -> None:
        self._seed = seed
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._screen_attempts: dict[tuple, set[str]] = {}

    def _ensure_state(self) -> None:
        if not hasattr(self, "_skipped_card_rewards"):
            self._skipped_card_rewards = set()
        if not hasattr(self, "_screen_attempts"):
            self._screen_attempts = {}

    @staticmethod
    def _actions(observation: dict) -> list[dict]:
        return [
            action
            for action in observation.get("legalActions", []) or []
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    @staticmethod
    def _params(action: dict) -> dict:
        params = action.get("params")
        return params if isinstance(params, dict) else {}

    @staticmethod
    def _number(value, default: float = 0.0) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        return number if number == number and abs(number) != float("inf") else default

    @classmethod
    def _text(cls, action: dict) -> str:
        params = cls._params(action)
        return " ".join(
            str(params.get(key, "") or "")
            for key in (
                "id",
                "name",
                "title",
                "description",
                "renderedDesc",
                "type",
                "entryType",
            )
        ).lower()

    @staticmethod
    def _floor(ctx) -> tuple[int, int]:
        return int(ctx.act_index or 0), int(ctx.total_floor or 0)

    def _screen_key(self, observation: dict, screen: str) -> tuple:
        ctx = extract_context(observation)
        event = observation.get("event") or {}
        if not isinstance(event, dict):
            event = {}
        return (
            screen,
            *self._floor(ctx),
            str(event.get("id", event.get("title", ""))),
        )

    @staticmethod
    def _choice_key(action: dict) -> str:
        # Action IDs can change after a purchase or event transition.
        handle = action.get("handle")
        if handle:
            return str(handle)
        params = RegentA0Bot._params(action)
        return repr(
            (
                action.get("kind"),
                tuple(sorted((str(key), repr(value)) for key, value in params.items())),
            )
        )

    def _choose(
        self,
        observation: dict,
        scored: list[tuple[dict, float]],
        summary: str,
    ):
        self._ensure_state()
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, reason="没有可执行的合法动作")

        scores = {}
        for action, score in scored:
            aid = action.get("actionId")
            value = self._number(score, -1000.0)
            scores[aid] = max(scores.get(aid, -1000000.0), value)

        ranked = sorted(
            enumerate(actions),
            key=lambda item: (
                -scores.get(item[1]["actionId"], -1000.0),
                item[0],
            ),
        )
        candidates = [
            (action, scores.get(action["actionId"], -1000.0))
            for _, action in ranked[:3]
        ]
        chosen = candidates[0][0]

        if chosen.get("kind") == "card_alternative":
            alternative = str(classify_card_alternative(chosen)).lower()
            if "skip" in alternative or "跳过" in self._text(chosen):
                self._skipped_card_rewards.add(
                    self._floor(extract_context(observation))
                )

        return choose_action(chosen, summary=summary, scored=candidates)

    def decide_combat(self, observation: dict):
        ctx = extract_context(observation)
        incoming = max(
            0,
            total_incoming_damage(ctx.living_enemies) - ctx.block,
        )
        scores = []
        long_fight = (
            len(ctx.living_enemies) > 1
            or str(ctx.room_type).lower() in ("elite", "boss", "secondboss")
            or any(self._number(enemy.get("hp")) > 60 for enemy in ctx.living_enemies)
        )

        for action in self._actions(observation):
            kind = action.get("kind")
            score = -100.0

            if kind == "play_card":
                card = card_for_action(ctx, action) or {}
                target = target_enemy_for_action(ctx, action)
                features = parse_card_features(card)
                damage = features.total_damage
                if features.is_aoe:
                    damage *= max(1, len(ctx.hittable_enemies))

                score = 1.0 + damage * 1.25
                score += min(features.block, incoming) * 1.6
                score += max(0, features.block - incoming) * 0.1
                score += min(features.heal, max(0, ctx.max_hp - ctx.hp)) * 2.0
                score += features.draw * 2.0 + features.energy_gain * 2.5
                score += features.star_gain * (3.0 if ctx.stars < 3 else 1.5)
                score += features.apply_vulnerable * (2.2 if target else 0.8)
                score += features.apply_weak * (2.0 if incoming > 0 else 0.6)
                score += features.apply_poison * (1.5 if long_fight else 0.6)
                score += features.gain_strength * (3.0 if long_fight else 1.0)
                score += features.gain_dexterity * (2.5 if long_fight else 0.8)
                score += features.gain_focus * (2.5 if long_fight else 0.8)
                score -= self._number(features.energy_cost) * 0.45
                score -= self._number(features.star_cost) * (
                    0.5 if ctx.stars <= 2 else 0.15
                )

                if features.unplayable:
                    score -= 100.0
                if features.is_x_cost:
                    score += min(ctx.energy, 5) * 0.7
                if target and features.can_kill(target):
                    score += 12.0
                name = str(card.get("name", card.get("id", ""))).lower()
                text = f"{name} {card.get('renderedDesc', '')}".lower()
                if any(word in text for word in ("forge", "锻造")):
                    score += 4.0 if long_fight else 0.5
                if "sovereign" in name or "君王" in name:
                    score += 2.0 if long_fight else 0.5

            elif kind == "use_potion":
                params = self._params(action)
                potion = params
                for entry in ctx.potions:
                    if not isinstance(entry, dict) or entry.get("empty"):
                        continue
                    if params.get("slot") is not None and params.get(
                        "slot"
                    ) == entry.get("slot"):
                        potion = entry
                        break
                effect = parse_effect_text(
                    " ".join(
                        str(potion.get(key, "") or "")
                        for key in ("name", "description", "renderedDesc")
                    )
                )
                score = -4.0 + effect.damage * 1.1
                score += min(effect.block, incoming) * 1.6
                score += min(effect.heal, max(0, ctx.max_hp - ctx.hp)) * 2.0
                score += effect.draw * 1.2 + effect.energy_gain * 1.6
                if incoming >= max(1, ctx.hp):
                    score += 20.0
                elif incoming >= 12:
                    score += 5.0
                if len(ctx.living_enemies) > 1 and effect.aoe:
                    score += 3.0
                if not ctx.open_potion_slots:
                    score += 1.0

            elif kind == "drop_potion":
                score = -50.0
            elif kind == "end_turn":
                score = 0.0

            scores.append((action, score))

        return self._choose(
            observation,
            scores,
            "优先击杀与有效防御，分别经营能量和星辰；长战斗考虑锻造成长。",
        )

    def decide_selection(self, observation: dict, scope: dict):
        ctx = extract_context(observation)
        intent = str(classify_selection_intent(scope)).lower()
        prompt = str(scope.get("prompt", "")).lower()
        text_intent = f"{intent} {prompt}"
        destructive = any(
            word in text_intent
            for word in (
                "discard",
                "exhaust",
                "remove",
                "transform",
                "弃",
                "消耗",
                "移除",
                "变化",
            )
        )
        upgrading = any(word in text_intent for word in ("upgrade", "升级"))
        ranked = []

        for candidate in scope.get("candidates", []) or []:
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            card = candidate.get("card")
            if not isinstance(card, dict):
                card = candidate
            features = parse_card_features(card)
            name = str(card.get("id", card.get("name", ""))).lower()
            value = features.total_damage * 0.65 + features.block * 0.45
            value += features.draw * 2.0 + features.star_gain * 1.6
            value += features.energy_gain * 1.7 + features.gain_strength * 1.5
            if features.is_curse_or_status:
                value -= 30.0
            if features.unplayable:
                value -= 8.0
            if any(word in name for word in ("strike", "defend", "打击", "防御")):
                value -= 2.0
            if upgrading and features.upgraded:
                value -= 10.0
            if destructive:
                value = -value
            elif ctx.in_combat:
                value -= self._number(features.energy_cost) * 0.25
            ranked.append((value, index))

        ranked.sort(key=lambda item: (-item[0], item[1]))
        return make_selection_decision(
            scope,
            [index for _, index in ranked],
            prefer_cancel=False,
            prefer_min=True,
            summary="遵循选择提示与数量限制，优先处理负担牌或保留关键引擎。",
        )

    def decide_card_reward(self, observation: dict):
        ctx = extract_context(observation)
        scores = []
        for action in self._actions(observation):
            kind = action.get("kind")
            score = -2.0
            if kind == "card_take":
                card = card_for_action(ctx, action) or {}
                features = parse_card_features(card)
                score = 1.0 + features.total_damage * 0.45 + features.block * 0.35
                score += features.draw * 1.4 + features.star_gain * 1.8
                score += features.energy_gain * 1.2 + features.gain_strength * 1.3
                score -= self._number(features.energy_cost) * 0.7
                score -= self._number(features.star_cost) * 0.5
                if str(features.rarity).lower() in ("rare", "special"):
                    score += 1.2
                if features.is_curse_or_status:
                    score -= 20.0
                if features.unplayable:
                    score -= 8.0
                score -= max(0, len(ctx.master_deck) - 20) * 0.35
            elif kind == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                score = 0.0 if "skip" in alternative else -0.5
            scores.append((action, score))
        return self._choose(
            observation,
            scores,
            "补足输出、抽牌与星辰引擎，牌组充足时提高选牌标准。",
        )

    def decide_reward(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        floor = self._floor(ctx)
        scores = []
        for action in self._actions(observation):
            kind = action.get("kind")
            score = -1.0
            if kind == "reward_take":
                params = self._params(action)
                reward_type = str(params.get("type", "")).lower()
                score = 2.0
                if "card" in reward_type:
                    score = -100.0 if floor in self._skipped_card_rewards else 4.0
                elif "gold" in reward_type:
                    score = 1.5 + self._number(params.get("gold")) * 0.03
                elif "relic" in reward_type:
                    score = 7.0
                elif "potion" in reward_type:
                    score = 3.5 if ctx.open_potion_slots else -2.0
            elif kind == "reward_skip":
                score = 0.0
            scores.append((action, score))
        return self._choose(
            observation,
            scores,
            "先领取有用奖励，本层已跳过的卡牌奖励不再开启。",
        )

    def decide_map(self, observation: dict):
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        weights = {
            "Elite": 4.0 if ctx.hp_ratio > 0.7 else -2.0,
            "Monster": 1.8,
            "RestSite": 5.0 if ctx.hp_ratio < 0.7 else 2.8,
            "Shop": 2.5 if ctx.gold >= 100 else 0.3,
            "Treasure": 4.5,
            "Unknown": 1.4,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        scores = []
        for action in self._actions(observation):
            params = self._params(action)
            col, row = params.get("col"), params.get("row")
            score = -10.0
            if isinstance(col, int) and isinstance(row, int):
                score = graph.best_path_score(col, row, weights)
                score += weights.get(str(params.get("type", "Unknown")), 0.0)
                if params.get("type") == "Elite" and ctx.hp_ratio < 0.45:
                    score -= 8.0
            scores.append((action, score))
        return self._choose(
            observation,
            scores,
            "健康时争取精英成长，受伤时优先通往休息点的路线。",
        )

    def decide_shop(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        key = self._screen_key(observation, "shop")
        attempted = self._screen_attempts.setdefault(key, set())
        scores = []
        for action in self._actions(observation):
            params = self._params(action)
            kind = action.get("kind")
            score = -100.0
            if kind == "shop_leave":
                score = 0.0
            elif kind == "shop_buy":
                cost = self._number(params.get("cost"))
                entry = str(params.get("entryType", "other")).lower()
                if cost <= ctx.gold:
                    if entry == "relic":
                        score = 8.0 - cost * 0.025
                    elif entry == "card":
                        card = card_for_action(ctx, action) or {}
                        features = parse_card_features(card)
                        score = 2.0 + features.total_damage * 0.35
                        score += features.draw * 1.2 + features.star_gain * 1.3
                        score += features.gain_strength - cost * 0.02
                        if features.is_curse_or_status or features.unplayable:
                            score -= 20.0
                    elif entry == "potion":
                        score = (3.0 if ctx.open_potion_slots else -5.0) - cost * 0.02
                    elif entry == "card_removal":
                        has_curse = any(
                            parse_card_features(card).is_curse_or_status
                            for card in ctx.master_deck
                        )
                        score = (9.0 if has_curse else 4.5) - cost * 0.015
                    else:
                        score = 0.5 - cost * 0.02
                if self._choice_key(action) in attempted:
                    score -= 1000.0
            scores.append((action, score))

        decision = self._choose(
            observation,
            scores,
            "优先高价值遗物、关键牌与移除诅咒，收益不足时离店。",
        )
        for action, _ in scores:
            if action["actionId"] == decision.action_id:
                if action.get("kind") == "shop_buy":
                    attempted.add(self._choice_key(action))
                break
        return decision

    def decide_rest(self, observation: dict):
        ctx = extract_context(observation)
        scores = []
        for action in self._actions(observation):
            choice = str(classify_rest_action(action)).lower()
            text = f"{choice} {self._text(action)}"
            if any(word in text for word in ("heal", "rest", "休息", "治疗")):
                score = 8.0 if ctx.hp_ratio < 0.72 else 2.0
            elif any(word in text for word in ("upgrade", "smith", "升级")):
                score = 7.0 if ctx.hp_ratio > 0.55 else 2.5
            else:
                score = 1.0
            scores.append((action, score))
        return self._choose(
            observation,
            scores,
            "血量不足时休息，安全时强化关键输出与引擎牌。",
        )

    def decide_event(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        key = self._screen_key(observation, "event")
        attempted = self._screen_attempts.setdefault(key, set())
        scores = []
        for action in self._actions(observation):
            text = self._text(action)
            effect = parse_effect_text(text)
            score = effect.gold_gain * 0.04 + effect.max_hp_gain * 1.5
            score += min(effect.heal, max(0, ctx.max_hp - ctx.hp)) * (
                2.0 if ctx.hp_ratio < 0.65 else 0.6
            )
            score += effect.obtain_relic * 5.0
            score += effect.obtain_potion * (2.0 if ctx.open_potion_slots else 0.0)
            score += effect.upgrade_card * 2.5 + effect.remove_card * 2.5
            score -= effect.hp_loss * (2.0 if ctx.hp_ratio < 0.5 else 0.8)
            score -= effect.max_hp_loss * 2.0
            score -= effect.gold_loss * (0.03 if ctx.gold < 100 else 0.01)
            score -= effect.curse_risk * 4.0
            if effect.hp_loss >= ctx.hp:
                score -= 100.0
            if any(
                word in text
                for word in (
                    "leave",
                    "skip",
                    "proceed",
                    "continue",
                    "离开",
                    "继续",
                )
            ):
                score += 0.1
            if self._choice_key(action) in attempted:
                score -= 1000.0
            scores.append((action, score))

        decision = self._choose(
            observation,
            scores,
            "权衡收益与生命代价，重复无进展的选项改选其他合法分支。",
        )
        for action, _ in scores:
            if action["actionId"] == decision.action_id:
                attempted.add(self._choice_key(action))
                break
        return decision

    def decide_treasure(self, observation: dict):
        return self._choose(
            observation,
            [
                (action, 5.0 if action.get("kind") == "treasure_open" else 0.0)
                for action in self._actions(observation)
            ],
            "开启宝箱获取遗物。",
        )

    def decide_act(self, observation: dict):
        return self._choose(
            observation,
            [
                (action, 5.0 if action.get("kind") == "act_proceed" else 0.0)
                for action in self._actions(observation)
            ],
            "进入下一幕，继续积累成长。",
        )

    def decide_other(self, observation: dict):
        actions = self._actions(observation)
        kinds = {action.get("kind") for action in actions}
        if "play_card" in kinds or "end_turn" in kinds:
            return self.decide_combat(observation)
        if "reward_take" in kinds or "reward_skip" in kinds:
            return self.decide_reward(observation)
        if "card_take" in kinds or "card_alternative" in kinds:
            return self.decide_card_reward(observation)
        if "shop_buy" in kinds or "shop_leave" in kinds:
            return self.decide_shop(observation)
        if "event_choose" in kinds:
            return self.decide_event(observation)
        if "rest_choose" in kinds:
            return self.decide_rest(observation)
        if "map_go" in kinds:
            return self.decide_map(observation)
        if "treasure_open" in kinds:
            return self.decide_treasure(observation)
        return self.decide_act(observation)


ALGORITHMS = {
    "regent_a0_gpt61sol": (
        lambda params: RegentA0Bot(),
        {
            "display_name": "储君A0 · GPT-6.1-Sol",
            "family": "Regent-A0",
            "color": "#f59e0b",
            "version": "1.0.0",
            "description": (
                "REGENT A0：利用Divine Right的起始星辰，分别经营能量与星辰；"
                "长战斗发展锻造与君王之剑，按血量规划路线、治疗与清牌。"
            ),
        },
    ),
}
