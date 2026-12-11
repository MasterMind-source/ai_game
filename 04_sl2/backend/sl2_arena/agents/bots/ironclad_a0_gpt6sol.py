from __future__ import annotations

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
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


class IroncladA0Bot(BaseArenaBot):
    """
    铁甲 A0 专精。

    角色与经济：使用铁甲人的生命值、能量和格挡经济，依靠灼热之血在战斗
    胜利后的回复降低休息压力。战斗中优先击杀危险敌人，随后用高效攻击、
    格挡、易伤和力量完成滚雪球。

    成长计划：优先选择能补足当前牌组缺口的攻击、防御、抽牌、力量和易伤牌，
    避免无目的膨胀。商店优先考虑移除弱牌、核心遗物和高重复价值卡牌。

    路线与资源：通过 MapGraph 评估完整可达路线。生命值充足时承担精英风险
    获取成长，生命值较低时偏向休息、宝箱和稳定战斗。药水保留给精英和首领，
    但在即将承受致命伤害或能显著改变战斗结果时使用。

    选择界面：根据提示、候选牌描述和选择意图处理弃置、升级、移除、耗尽、
    返回和组合选择，并严格遵守选择数量、顺序和取消规则。
    """

    def on_run_start(self, seed: str) -> None:
        self._seed = seed
        self._skipped_card_rewards: set[tuple[int, int]] = set()
        self._shop_attempts: dict[tuple[int, int], set[str]] = {}
        self._event_attempts: dict[tuple[int, int], set[str]] = {}

    @staticmethod
    def _legal(observation: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            action
            for action in (observation.get("legalActions") or [])
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    def _ctx(self, observation: dict[str, Any]) -> Any:
        return extract_context(observation)

    def _floor_key(self, observation: dict[str, Any]) -> tuple[int, int]:
        ctx = self._ctx(observation)
        return int(ctx.act_index), int(ctx.total_floor)

    @staticmethod
    def _open_slots(ctx: Any) -> int:
        """
        GameContext 的 open_potion_slots 在不同 SDK 版本中可能是整数或
        空槽集合。统一转换为整数，避免对 tuple/list 直接做数值比较。
        """
        value = getattr(ctx, "open_potion_slots", 0)
        if isinstance(value, (tuple, list, set, frozenset)):
            return len(value)
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _first(
        actions: Iterable[dict[str, Any]],
        kinds: tuple[str, ...],
    ) -> dict[str, Any] | None:
        for action in actions:
            if action.get("kind") in kinds:
                return action
        return None

    @staticmethod
    def _finite(value: Any, default: float = 0.0) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default
        if number != number or number in (float("inf"), float("-inf")):
            return default
        return number

    def _choose(
        self,
        chosen: dict[str, Any],
        summary: str,
        scored: Iterable[tuple[dict[str, Any], float]],
    ):
        """
        Keep the chosen legal action first and expose at most three complete
        legal action dictionaries to the HUD and verifier.
        """
        chosen_id = chosen.get("actionId")
        rows: list[tuple[dict[str, Any], float]] = [(chosen, 1000.0)]
        seen = {chosen_id}

        candidates = sorted(
            (
                (action, self._finite(score))
                for action, score in scored
                if isinstance(action, dict)
                and isinstance(action.get("actionId"), int)
                and action.get("actionId") not in seen
            ),
            key=lambda item: (-item[1], item[0].get("actionId", 0)),
        )

        for action, score in candidates:
            if action.get("actionId") in seen:
                continue
            rows.append((action, score))
            seen.add(action.get("actionId"))
            if len(rows) >= 3:
                break

        return choose_action(
            chosen,
            summary=str(summary)[:160],
            scored=rows,
        )

    def _card_score(self, observation: dict[str, Any], action: dict[str, Any]) -> float:
        ctx = self._ctx(observation)
        try:
            card = card_for_action(ctx, action)
            features = parse_card_features(card)
        except Exception:
            return -100.0

        incoming = total_incoming_damage(ctx.living_enemies)
        score = (
            features.total_damage * 2.0
            + features.block * (1.35 if incoming > ctx.block else 0.3)
            + features.heal * (2.0 if ctx.hp_ratio < 0.45 else 0.2)
            + features.draw * 1.6
            + features.energy_gain * 4.0
            + features.star_gain * 0.2
            + features.gain_strength * (5.0 + len(ctx.living_enemies))
            + features.apply_vulnerable * 3.5
            + features.apply_weak * (4.0 if incoming > ctx.block else 1.0)
            + features.apply_poison * 1.2
            + features.exhausts * 0.8
        )

        target = target_enemy_for_action(ctx, action)
        if target is not None:
            try:
                if features.can_kill(target):
                    score += 90.0
                score += max(0.0, 30.0 - effective_hp(target)) * (
                    max(0.0, features.damage) / 12.0
                )
            except Exception:
                pass

        if features.is_curse_or_status or features.unplayable:
            score -= 25.0
        if features.energy_cost > ctx.energy:
            score -= 100.0
        if features.star_cost > ctx.stars:
            score -= 100.0

        if str(features.card_type).lower() == "skill" and incoming > ctx.block:
            score += 8.0
        if str(features.card_type).lower() == "attack" and incoming <= ctx.block:
            score += 3.0

        return self._finite(score, -100.0)

    def _potion_score(self, ctx: Any, action: dict[str, Any]) -> float:
        params = action.get("params") or {}
        text = " ".join(
            str(params.get(key, ""))
            for key in ("id", "name", "title", "description", "renderedDesc")
        ).lower()
        incoming = total_incoming_damage(ctx.living_enemies)
        score = -4.0

        if any(word in text for word in ("heal", "治疗", "生命", "血")):
            score = 30.0 if ctx.hp_ratio < 0.45 else 4.0
        if any(word in text for word in ("block", "护甲", "格挡")):
            score = 25.0 if incoming > ctx.block else 3.0
        if any(word in text for word in ("strength", "力量", "damage", "伤害")):
            score = 18.0 if incoming > ctx.block else 7.0
        if any(word in text for word in ("energy", "能量")):
            score = 16.0
        if any(word in text for word in ("weak", "虚弱", "vulnerable", "易伤")):
            score = 14.0

        return score

    def decide_combat(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        ctx = self._ctx(observation)
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            kind = action.get("kind")
            if kind == "play_card":
                scored.append((action, self._card_score(observation, action)))
            elif kind == "use_potion":
                scored.append((action, self._potion_score(ctx, action)))
            elif kind == "end_turn":
                incoming = total_incoming_damage(ctx.living_enemies)
                score = -25.0 if incoming > ctx.block else 2.0
                if not ctx.living_enemies:
                    score = 20.0
                scored.append((action, score))

        if not scored:
            fallback = self._first(actions, ("end_turn",)) or (
                actions[0] if actions else None
            )
            if fallback is None:
                return safe_fallback_decision(observation, "战斗阶段没有可用动作")
            return self._choose(
                fallback,
                "当前没有可用的进攻或防御动作，选择合法动作继续战斗。",
                [(fallback, 0.0)],
            )

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        chosen = scored[0][0]
        if chosen.get("kind") == "play_card":
            summary = "优先使用高价值牌，兼顾击杀、易伤和当前防御需求。"
        elif chosen.get("kind") == "use_potion":
            summary = "当前伤害压力较高，使用药水降低生命损失或提高击杀率。"
        else:
            summary = "当前出牌收益有限，结束回合保留可接受的防御状态。"
        return self._choose(chosen, summary, scored)

    def decide_selection(
        self,
        observation: dict[str, Any],
        scope: dict[str, Any],
    ):
        candidates = scope.get("candidates") or []
        if not isinstance(candidates, list) or not candidates:
            return safe_fallback_decision(observation, "选择界面没有候选项")

        prompt = str(scope.get("prompt", "")).lower()
        intent = classify_selection_intent(scope)
        minimum = max(0, int(scope.get("min", 0) or 0))
        maximum = max(minimum, int(scope.get("max", minimum) or minimum))

        def score(candidate: dict[str, Any]) -> float:
            text = " ".join(
                str(candidate.get(key, ""))
                for key in (
                    "id",
                    "name",
                    "type",
                    "rarity",
                    "description",
                    "renderedDesc",
                )
            ).lower()
            value = 0.0

            discarding = any(
                word in prompt for word in ("弃置", "discard", "丢弃")
            ) or intent in ("discard", "exhaust")
            removing = any(word in prompt for word in ("移除", "remove"))
            upgrading = any(word in prompt for word in ("升级", "upgrade"))

            if discarding or removing:
                if any(
                    word in text
                    for word in ("strike", "打击", "defend", "防御", "curse", "诅咒")
                ):
                    value += 22.0
                if any(
                    word in text
                    for word in ("bash", "pommel", "shrug", "strength", "力量")
                ):
                    value -= 12.0

            if upgrading and any(
                word in text
                for word in ("bash", "打击", "defend", "防御", "strength", "力量")
            ):
                value += 16.0

            if not discarding and not removing:
                if any(
                    word in text
                    for word in ("attack", "攻击", "skill", "技能", "power", "能力")
                ):
                    value += 6.0

            try:
                features = parse_card_features(candidate)
                value += features.total_damage * 0.5
                value += features.block * 0.25
                value += features.draw * 1.2
                value += features.gain_strength * 4.0
                if features.is_curse_or_status:
                    value -= 12.0
            except Exception:
                pass
            return value

        ranked = sorted(
            (
                candidate
                for candidate in candidates
                if isinstance(candidate, dict)
                and isinstance(candidate.get("index"), int)
            ),
            key=lambda candidate: (-score(candidate), candidate["index"]),
        )
        indices = [candidate["index"] for candidate in ranked[:maximum]]
        if len(indices) < minimum:
            indices = [candidate["index"] for candidate in ranked[:minimum]]

        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=bool(scope.get("cancelable")) and not indices,
            prefer_min=True,
            summary="按选择提示处理低价值牌，并保留铁甲人的攻防成长牌。",
            thinking="优先精简牌组、保留力量成长和当前战斗需要的牌。",
        )

    def decide_card_reward(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        key = self._floor_key(observation)
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            kind = action.get("kind")
            if kind == "card_take":
                try:
                    features = parse_card_features(
                        card_for_action(self._ctx(observation), action)
                    )
                    value = (
                        features.total_damage * 1.7
                        + features.block * 0.8
                        + features.draw * 3.0
                        + features.gain_strength * 8.0
                        + features.apply_vulnerable * 4.0
                        + features.energy_gain * 5.0
                        - (25.0 if features.is_curse_or_status else 0.0)
                    )
                except Exception:
                    value = 0.0
                scored.append((action, value))
            elif kind == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                value = 7.0 if alternative not in ("skip", "skipped") else -4.0
                scored.append((action, value))
            elif kind == "reward_skip":
                scored.append(
                    (action, 4.0 if key in self._skipped_card_rewards else -2.0)
                )

        if key in self._skipped_card_rewards:
            skip = self._first(actions, ("reward_skip",))
            if skip is not None:
                return self._choose(
                    skip,
                    "本层卡牌奖励已经跳过，继续推进奖励界面，避免重复打开。",
                    [(skip, 10.0)],
                )

        if not scored:
            fallback = actions[0] if actions else None
            if fallback is None:
                return safe_fallback_decision(observation, "卡牌奖励没有可用动作")
            return self._choose(
                fallback,
                "奖励选项有限，选择当前唯一合法奖励动作。",
                [(fallback, 0.0)],
            )

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        chosen = scored[0][0]

        # card_alternative(Skip) returns to the same card reward. Mark the
        # floor before returning the action so the next observation advances.
        if chosen.get("kind") == "card_alternative":
            alternative = str(classify_card_alternative(chosen)).lower()
            if alternative in ("skip", "skipped"):
                self._skipped_card_rewards.add(key)

        return self._choose(
            chosen,
            "优先加入能补足攻防、抽牌、易伤或力量成长的卡牌，保持牌组精简。",
            scored,
        )

    def decide_reward(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        key = self._floor_key(observation)
        ctx = self._ctx(observation)
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            kind = str(classify_reward_action(action)).lower()
            params = action.get("params") or {}

            if kind == "skip":
                value = 3.0 if key in self._skipped_card_rewards else -2.0
            elif kind == "card":
                value = -20.0 if key in self._skipped_card_rewards else 12.0
            elif kind == "relic":
                value = 28.0
            elif kind == "potion":
                # open_potion_slots may be a tuple/list in the SDK.
                value = 14.0 if self._open_slots(ctx) > 0 else 1.0
            elif kind == "gold":
                value = self._finite(params.get("gold"), 0.0) * 0.25
            else:
                value = 4.0

            scored.append((action, value))

        if not scored:
            return safe_fallback_decision(observation, "奖励界面没有可用动作")

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return self._choose(
            scored[0][0],
            "优先选择能提升后续战斗稳定性的遗物、药水或高质量奖励。",
            scored,
        )

    def decide_map(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        ctx = self._ctx(observation)
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        weights = {
            "Monster": 5.0,
            "Elite": 10.0 if ctx.hp_ratio > 0.65 else 3.0,
            "RestSite": 9.0 if ctx.hp_ratio < 0.65 else 4.0,
            "Shop": 5.0 if ctx.gold >= 80 else 1.0,
            "Treasure": 7.0,
            "Unknown": 3.0,
            "Boss": 20.0,
            "SecondBoss": 20.0,
        }
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            if action.get("kind") != "map_go":
                continue
            params = action.get("params") or {}
            node_type = str(params.get("type", "Unknown"))
            try:
                col = int(params.get("col", 0))
                row = int(params.get("row", 0))
            except (TypeError, ValueError):
                col, row = 0, 0

            value = weights.get(node_type, weights.get(node_type.title(), 3.0))
            if graph is not None:
                try:
                    value += graph.best_path_score(col, row, weights) * 0.35
                    value += graph.reachable_type_counts(col, row).get("Elite", 0) * 1.5
                except Exception:
                    pass
            scored.append((action, value))

        if not scored:
            fallback = self._first(
                actions, ("act_proceed", "treasure_open", "shop_leave")
            ) or (actions[0] if actions else None)
            if fallback is None:
                return safe_fallback_decision(observation, "地图没有可用路线")
            return self._choose(
                fallback,
                "地图没有可评估的路线，选择合法推进动作。",
                [(fallback, 0.0)],
            )

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return self._choose(
            scored[0][0],
            "结合生命值、奖励密度和后续路线，选择更适合铁甲人的路径。",
            scored,
        )

    def decide_shop(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        ctx = self._ctx(observation)
        key = self._floor_key(observation)
        attempts = self._shop_attempts.setdefault(key, set())
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            kind = classify_shop_action(action)
            handle = str(action.get("handle", action.get("actionId")))
            params = action.get("params") or {}

            if kind == "leave":
                value = 5.0
            else:
                cost = self._finite(params.get("cost"), 999.0)
                value = -cost * 0.08
                entry_type = str(params.get("entryType", "")).lower()

                if entry_type == "card":
                    try:
                        features = parse_card_features(card_for_action(ctx, action))
                        value += (
                            features.total_damage * 1.2
                            + features.block * 0.5
                            + features.draw * 2.0
                            + features.gain_strength * 6.0
                        )
                    except Exception:
                        value += 2.0
                elif entry_type == "relic":
                    value += 20.0
                elif entry_type == "potion":
                    value += 8.0 if self._open_slots(ctx) > 0 else -2.0
                elif entry_type == "card_removal":
                    value += 17.0

                if cost > ctx.gold:
                    value -= 100.0
                if handle in attempts:
                    value -= 80.0

            scored.append((action, value))

        if not scored:
            return safe_fallback_decision(observation, "商店没有可用动作")

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        chosen = scored[0][0]

        if classify_shop_action(chosen) != "leave":
            handle = str(chosen.get("handle", chosen.get("actionId")))
            attempts.add(handle)

            all_attempted = all(
                classify_shop_action(action) == "leave"
                or str(action.get("handle", action.get("actionId"))) in attempts
                for action in actions
            )
            if all_attempted:
                leave = self._first(actions, ("shop_leave",))
                if leave is not None:
                    chosen = leave
                    scored = [(leave, 10.0)] + [
                        item
                        for item in scored
                        if item[0].get("actionId") != leave.get("actionId")
                    ]

        return self._choose(
            chosen,
            "保留金币购买高价值遗物、移除弱牌或能补足当前牌组的卡牌。",
            scored,
        )

    def decide_rest(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        ctx = self._ctx(observation)
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            kind = str(classify_rest_action(action)).lower()
            params = action.get("params") or {}
            text = " ".join(str(value) for value in params.values()).lower()

            if kind in ("rest", "heal") or any(
                word in text for word in ("heal", "休息", "回复", "治疗")
            ):
                value = 22.0 if ctx.hp_ratio < 0.75 else 5.0
            elif kind in ("upgrade", "smith") or any(
                word in text for word in ("upgrade", "锻造", "升级")
            ):
                value = 25.0 if ctx.hp_ratio > 0.45 else 8.0
            else:
                value = 4.0
            scored.append((action, value))

        if not scored:
            return safe_fallback_decision(observation, "休息处没有可用动作")

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return self._choose(
            scored[0][0],
            "生命值较低时利用灼热之血后的回复空间，否则优先升级高频核心牌。",
            scored,
        )

    def decide_event(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        key = self._floor_key(observation)
        attempts = self._event_attempts.setdefault(key, set())
        ctx = self._ctx(observation)
        scored: list[tuple[dict[str, Any], float]] = []

        for action in actions:
            handle = str(action.get("handle", action.get("actionId")))
            params = action.get("params") or {}
            text = " ".join(str(value) for value in params.values()).lower()
            value = 5.0

            if any(
                word in text
                for word in ("relic", "遗物", "gold", "金币", "card", "卡牌")
            ):
                value += 10.0
            if any(
                word in text
                for word in (
                    "curse",
                    "诅咒",
                    "damage",
                    "伤害",
                    "lose hp",
                    "失去生命",
                )
            ):
                value -= 12.0 if ctx.hp_ratio < 0.55 else 4.0
            if handle in attempts:
                value -= 90.0
            if action.get("kind") in ("act_proceed", "reward_skip", "shop_leave"):
                value += 6.0

            scored.append((action, value))

        if not scored:
            return safe_fallback_decision(observation, "事件没有可用动作")

        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        chosen = scored[0][0]

        if chosen.get("kind") == "event_choose":
            attempts.add(str(chosen.get("handle", chosen.get("actionId"))))
            if all(
                action.get("kind") != "event_choose"
                or str(action.get("handle", action.get("actionId"))) in attempts
                for action in actions
            ):
                proceed = self._first(
                    actions, ("act_proceed", "reward_skip", "shop_leave")
                )
                if proceed is not None:
                    chosen = proceed
                    scored = [(proceed, 12.0)] + [
                        item
                        for item in scored
                        if item[0].get("actionId") != proceed.get("actionId")
                    ]

        return self._choose(
            chosen,
            "优先获取长期资源，避免低生命值承担高风险代价，并确保事件向前推进。",
            scored,
        )

    def decide_treasure(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        scored = [
            (action, 20.0 if action.get("kind") == "treasure_open" else 3.0)
            for action in actions
        ]
        if not scored:
            return safe_fallback_decision(observation, "宝箱没有可用动作")
        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return self._choose(
            scored[0][0],
            "立即打开宝箱获取稳定资源，继续推进当前楼层。",
            scored,
        )

    def decide_act(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        scored = [
            (action, 20.0 if action.get("kind") == "act_proceed" else 3.0)
            for action in actions
        ]
        if not scored:
            return safe_fallback_decision(observation, "章节推进没有可用动作")
        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return self._choose(
            scored[0][0],
            "完成当前章节结算，进入下一段流程。",
            scored,
        )

    def decide_other(self, observation: dict[str, Any]):
        actions = self._legal(observation)
        if not actions:
            return safe_fallback_decision(observation, "没有可用的合法动作")

        priorities = {
            "end_turn": 3.0,
            "reward_skip": 2.0,
            "shop_leave": 4.0,
            "act_proceed": 5.0,
            "treasure_open": 6.0,
        }
        scored = [
            (action, priorities.get(action.get("kind"), 1.0)) for action in actions
        ]
        scored.sort(key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return self._choose(
            scored[0][0],
            "选择当前阶段最直接的合法推进动作。",
            scored,
        )

    def _decide(self, observation: dict[str, Any]):
        awaiting = str(observation.get("awaiting", "none"))
        scope = observation.get("selectionScope")

        if awaiting == "select" or isinstance(scope, dict):
            return self.decide_selection(observation, scope or {})
        if awaiting == "card":
            return self.decide_card_reward(observation)
        if awaiting == "reward":
            return self.decide_reward(observation)
        if awaiting == "map":
            return self.decide_map(observation)
        if awaiting == "shop":
            return self.decide_shop(observation)
        if awaiting == "rest":
            return self.decide_rest(observation)
        if awaiting == "event":
            return self.decide_event(observation)
        if awaiting == "treasure":
            return self.decide_treasure(observation)
        if awaiting == "act":
            return self.decide_act(observation)

        room_type = str(observation.get("roomType", "")).lower()
        if room_type in ("combat", "enemy", "monster", "elite", "boss"):
            return self.decide_combat(observation)
        if room_type == "map":
            return self.decide_map(observation)
        if room_type == "shop":
            return self.decide_shop(observation)
        if room_type in ("rest", "restsite"):
            return self.decide_rest(observation)
        if room_type in ("event", "unknown"):
            return self.decide_event(observation)
        if room_type == "treasure":
            return self.decide_treasure(observation)

        return self.decide_other(observation)


ALGORITHMS = {
    "ironclad_a0_gpt6sol": (
        lambda params: IroncladA0Bot(),
        {
            "display_name": "铁甲A0 · GPT-6-Sol",
            "family": "Ironclad-A0",
            "color": "#f97316",
            "version": "1.0.0",
            "description": (
                "铁甲人 A0 决策：围绕灼热之血、击杀优先、力量成长、"
                "路线评估和精简牌组进行稳定推进。"
            ),
        },
    ),
}
