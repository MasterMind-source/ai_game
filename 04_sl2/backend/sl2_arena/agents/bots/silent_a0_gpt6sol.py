"""Silent A0 bot focused on poison, defense, safe routing, and deck cleanup."""

from __future__ import annotations

from typing import Any, Iterable

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    extract_context,
    make_selection_decision,
    parse_card_features,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


class SilentA0Bot(BaseArenaBot):
    """Deterministic Silent A0 strategy.

    Character: Silent, Ascension 0.
    Starting relic: Ring of the Snake.
    Combat economy: use the extra opening draw to establish Weak, poison, draw,
    and efficient block while preserving HP.
    Scaling: prioritize poison lethals, upgraded defense, Dexterity, draw,
    Shivs with payoff cards, and removal of basic cards.
    Routes: favor safe combats, upgrades, shops, treasure, and rest sites;
    take elites when current HP supports them.
    Healing and removal: rest below roughly 55% HP and remove Strikes, curses,
    and weak basics when the price is reasonable.
    Consumables: use potions to prevent lethal damage or secure important kills.
    Selection screens: discard curses and weak basics before useful engine cards.
    """

    def on_run_start(self, seed: str) -> None:
        self._seed = seed
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._screen_attempts: dict[tuple[Any, ...], set[Any]] = {}

    @staticmethod
    def _actions(observation: dict) -> list[dict]:
        return [
            action
            for action in (observation.get("legalActions") or [])
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    @staticmethod
    def _text(value: dict) -> str:
        return " ".join(
            str(value.get(key) or "")
            for key in ("name", "id", "title", "description", "renderedDesc")
        ).lower()

    @staticmethod
    def _card_name(card: dict) -> str:
        return str(card.get("name") or card.get("id") or "").lower()

    def _decision(
        self,
        actions: Iterable[dict],
        scores: dict[int, float],
        summary: str,
    ) -> AgentDecision:
        rows = list(actions)
        if not rows:
            return safe_fallback_decision({}, reason=summary)

        ranked = sorted(
            rows,
            key=lambda action: (
                -float(scores.get(int(action["actionId"]), -10000.0)),
                int(action["actionId"]),
            ),
        )
        scored = [
            (action, float(scores.get(int(action["actionId"]), -10000.0)))
            for action in ranked[:3]
        ]
        return choose_action(ranked[0], summary=summary, scored=scored)

    @staticmethod
    def _floor_key(ctx: Any) -> tuple[int, int]:
        return (int(ctx.act_index or 0), int(ctx.total_floor or 0))

    @staticmethod
    def _is_card_reward(action: dict) -> bool:
        params = action.get("params") or {}
        reward_type = str(
            params.get("type")
            or params.get("rewardType")
            or params.get("entryType")
            or ""
        ).lower()
        return "card" in reward_type

    def _remember_reward_choice(
        self,
        ctx: Any,
        actions: list[dict],
        decision: AgentDecision,
    ) -> None:
        chosen = next(
            (
                action
                for action in actions
                if action.get("actionId") == decision.action_id
            ),
            None,
        )
        if chosen and chosen.get("kind") == "card_alternative":
            self._skipped_card_rewards.add(self._floor_key(ctx))

    def _reward_decision(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        actions = self._actions(observation)
        floor_key = self._floor_key(ctx)
        already_skipped = floor_key in self._skipped_card_rewards
        scores: dict[int, float] = {}

        for action in actions:
            kind = action.get("kind")
            params = action.get("params") or {}

            if kind == "reward_skip":
                score = 22.0 if already_skipped else 5.0
            elif kind == "card_alternative":
                alternative = classify_card_alternative(action).lower()
                score = 28.0 if alternative == "skip" else 10.0
                if already_skipped:
                    score = -1000.0
            elif kind == "card_take":
                card = card_for_action(ctx, action) or params
                features = parse_card_features(card)
                name = self._card_name(card)
                score = 10.0
                score += features.apply_poison * 13.0
                score += features.draw * 8.0
                score += features.block * 1.5
                score += features.gain_dexterity * 10.0
                score += features.apply_weak * 7.0
                score += features.total_damage * 1.5
                if any(word in name for word in ("strike", "defend", "打击", "防御")):
                    score -= 7.0
                if features.is_curse_or_status:
                    score -= 35.0
                if already_skipped:
                    score = -1000.0
            elif kind == "reward_take":
                reward_type = str(
                    params.get("type") or params.get("rewardType") or ""
                ).lower()
                score = 13.0
                if "card" in reward_type:
                    score = -1000.0 if already_skipped else 8.0
                elif "relic" in reward_type:
                    score += 25.0
                elif "gold" in reward_type:
                    score += float(params.get("gold") or 0) / 8.0
                elif "potion" in reward_type:
                    score += 9.0 if ctx.open_potion_slots else -8.0
            else:
                score = -10.0

            scores[int(action["actionId"])] = score

        decision = self._decision(
            actions,
            scores,
            "优先选择毒、抽牌、弱化和防御；已跳过的卡牌奖励不会再次领取。",
        )
        self._remember_reward_choice(ctx, actions, decision)
        return decision

    def _combat_score(self, ctx: Any, action: dict) -> float:
        kind = action.get("kind")

        if kind == "end_turn":
            incoming = total_incoming_damage(ctx.living_enemies)
            return 8.0 - incoming * 0.6 + (12.0 if ctx.hp_ratio < 0.35 else 0.0)

        if kind == "play_card":
            card = card_for_action(ctx, action) or {}
            features = parse_card_features(card)
            target = target_enemy_for_action(ctx, action)
            score = 10.0
            score += features.total_damage * 2.2
            score += features.block * 1.8
            score += features.draw * 2.5
            score += features.energy_gain * 4.0
            score += features.apply_weak * 5.0
            score += features.apply_poison * (6.0 if target else 2.0)
            score += features.gain_dexterity * 6.0
            score += features.gain_strength * 3.0
            if target and features.can_kill(target):
                score += 80.0
            if features.is_aoe:
                score += 8.0 * max(0, len(ctx.living_enemies) - 1)
            if features.is_curse_or_status:
                score -= 20.0
            if features.unplayable:
                score -= 100.0
            score -= features.energy_cost * 0.8
            return score

        if kind == "use_potion":
            text = self._text(action.get("params") or {})
            score = 10.0
            if any(word in text for word in ("block", "防", "heal", "治疗")):
                score += max(0.0, (0.55 - ctx.hp_ratio) * 40.0)
            if any(word in text for word in ("damage", "伤害", "poison", "中毒")):
                score += 15.0 if ctx.living_enemies else -8.0
            return score

        if kind == "drop_potion":
            return -8.0

        return -20.0

    def decide_combat(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        ctx = extract_context(observation)
        scores = {
            int(action["actionId"]): self._combat_score(ctx, action)
            for action in actions
        }
        return self._decision(
            actions,
            scores,
            "优先处理致命威胁，利用毒、弱化和高效防御保存生命。",
        )

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        return self._reward_decision(observation)

    def decide_reward(self, observation: dict) -> AgentDecision:
        return self._reward_decision(observation)

    def decide_map(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        weights = {
            "Monster": 5.0,
            "Elite": 7.0 if ctx.hp_ratio > 0.72 else 1.0,
            "RestSite": 9.0 if ctx.hp_ratio < 0.55 else 4.0,
            "Shop": 6.0 if ctx.gold >= 80 else 2.0,
            "Treasure": 7.0,
            "Unknown": 3.0,
            "Boss": 20.0,
            "SecondBoss": 20.0,
        }
        scores: dict[int, float] = {}
        for action in actions:
            params = action.get("params") or {}
            try:
                col = int(params.get("col", 0))
                row = int(params.get("row", 0))
                score = graph.best_path_score(col, row, weights)
            except (AttributeError, TypeError, ValueError):
                score = -20.0
            scores[int(action["actionId"])] = score
        return self._decision(
            actions,
            scores,
            "根据生命、金币和未来路线选择安全且能提升牌组的节点。",
        )

    def decide_shop(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        ctx = extract_context(observation)
        scores: dict[int, float] = {}

        for action in actions:
            kind = action.get("kind")
            params = action.get("params") or {}

            if kind == "shop_leave":
                score = 4.0
            elif kind == "shop_buy":
                cost = float(params.get("cost") or 0)
                entry = str(params.get("entryType") or "").lower()
                score = 10.0 - cost / 20.0
                if entry == "card_removal":
                    score += 26.0
                elif entry == "relic":
                    score += 21.0
                elif entry == "card":
                    features = parse_card_features(params)
                    score += features.apply_poison * 13.0
                    score += features.block + features.draw * 3.0
                elif entry == "potion":
                    score += 7.0 if ctx.open_potion_slots else -15.0
                if cost > ctx.gold:
                    score -= 100.0
            else:
                score = -10.0

            scores[int(action["actionId"])] = score

        return self._decision(
            actions,
            scores,
            "商店优先购买遗物、移除基础牌和能形成毒或防御体系的牌。",
        )

    def decide_rest(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        ctx = extract_context(observation)
        scores: dict[int, float] = {}

        for action in actions:
            rest_kind = str(classify_rest_action(action)).lower()
            text = self._text(action.get("params") or {})
            score = 5.0

            if any(
                word in text or word in rest_kind
                for word in ("heal", "rest", "恢复", "休息")
            ):
                score += 30.0 if ctx.hp_ratio < 0.58 else 4.0
            if any(
                word in text or word in rest_kind
                for word in ("upgrade", "smith", "升级", "锻造")
            ):
                score += 25.0 if ctx.hp_ratio >= 0.58 else 4.0
            if "leave" in rest_kind:
                score += 1.0

            scores[int(action["actionId"])] = score

        return self._decision(actions, scores, "低生命时休息，生命充足时升级关键牌。")

    def decide_event(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        event = observation.get("event") or {}
        event_key = (
            "event",
            str(event.get("id") or ""),
            int(observation.get("decisionSeq") or 0),
        )
        attempted = self._screen_attempts.setdefault(event_key, set())
        scores: dict[int, float] = {}

        for action in actions:
            params = action.get("params") or {}
            choice_id = params.get(
                "choiceId",
                params.get("id", action.get("handle")),
            )
            text = self._text(params)
            score = 8.0

            if any(
                word in text
                for word in ("heal", "relic", "card", "gold", "恢复", "遗物", "牌")
            ):
                score += 12.0
            if any(
                word in text
                for word in ("curse", "damage", "lose hp", "诅咒", "失去生命")
            ):
                score -= 16.0
            if choice_id in attempted:
                score -= 100.0
            if any(
                word in text
                for word in ("leave", "continue", "proceed", "离开", "继续")
            ):
                score += 8.0

            scores[int(action["actionId"])] = score

        decision = self._decision(
            actions,
            scores,
            "优先选择收益稳定且风险较低的事件选项。",
        )
        chosen = next(
            (
                action
                for action in actions
                if action.get("actionId") == decision.action_id
            ),
            None,
        )
        if chosen:
            params = chosen.get("params") or {}
            attempted.add(
                params.get("choiceId", params.get("id", chosen.get("handle")))
            )
        return decision

    def decide_treasure(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        scores = {
            int(action["actionId"]): (
                25.0 if action.get("kind") == "treasure_open" else 5.0
            )
            for action in actions
        }
        return self._decision(actions, scores, "打开宝箱获取稳定资源。")

    def decide_act(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        scores = {
            int(action["actionId"]): (
                30.0 if action.get("kind") == "act_proceed" else -5.0
            )
            for action in actions
        }
        return self._decision(actions, scores, "推进到下一幕。")

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        candidates = list(scope.get("candidates") or [])
        ranked: list[tuple[float, int]] = []

        for candidate in candidates:
            text = self._text(candidate)
            score = 20.0

            if any(
                word in text
                for word in ("curse", "status", "strike", "诅咒", "状态", "打击")
            ):
                score += 30.0
            if any(
                word in text
                for word in ("defend", "block", "poison", "draw", "防御", "中毒", "抽")
            ):
                score -= 12.0
            if any(
                word in text
                for word in ("shiv", "retain", "power", "刀", "保留", "能力")
            ):
                score -= 8.0

            try:
                index = int(candidate["index"])
            except (KeyError, TypeError, ValueError):
                continue
            ranked.append((score, index))

        ranked.sort(key=lambda item: (-item[0], item[1]))
        indices = [index for _, index in ranked]
        minimum = int(scope.get("min") or 0)
        maximum = int(scope.get("max") or minimum or len(indices))
        count = max(minimum, min(maximum, len(indices)))
        chosen = indices[:count]

        if not chosen and scope.get("allowEmpty"):
            chosen = []

        return make_selection_decision(
            scope,
            chosen,
            prefer_cancel=not chosen and bool(scope.get("cancelable")),
            prefer_min=True,
            summary="优先弃置诅咒和基础牌，保留毒、抽牌与防御组件。",
        )

    def decide_other(self, observation: dict) -> AgentDecision:
        actions = self._actions(observation)
        scores = {
            int(action["actionId"]): (
                20.0 if action.get("kind") in {"end_turn", "act_proceed"} else 5.0
            )
            for action in actions
        }
        return self._decision(actions, scores, "选择当前可推进流程的动作。")


ALGORITHMS = {
    "silent_a0_gpt6sol": (
        lambda params: SilentA0Bot(),
        {
            "display_name": "猎手A0 · GPT-6-Sol",
            "family": "Silent-A0",
            "color": "#f97316",
            "version": "1.0.0",
            "description": (
                "Silent A0 strategy focused on poison, efficient defense, "
                "safe routing, and basic-card removal."
            ),
        },
    ),
}
