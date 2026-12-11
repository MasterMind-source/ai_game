"""FOOL A0 bot, starting with Song Bow.

Combat: use observed costs and effects to balance energy/stars, lethal damage,
incoming damage, draw, and persistent scaling. Do not assume hidden card order
or undocumented Song Bow effects.

Outside combat: take moderate elite risk when healthy, prefer recovery when
injured, remove curses and weak cards, and upgrade when recovery is unnecessary.
Use potions to prevent substantial damage or secure kills. Selection screens
follow the prompt and supplied bounds; removal/discard prioritizes weak cards.
"""

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


class FoolA0Bot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._seed = seed
        self._skipped_card_rewards = set()
        self._screen_attempts = {}
        self._active_screen = None

    @staticmethod
    def _floor_key(ctx):
        return ctx.act_index, ctx.total_floor

    @staticmethod
    def _actions(observation):
        return [
            action
            for action in observation.get("legalActions") or []
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    @staticmethod
    def _number(value, default=0.0):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if number != number or abs(number) == float("inf"):
            return default
        return number

    @staticmethod
    def _text(params):
        return " ".join(
            str(params.get(key) or "")
            for key in ("title", "name", "description", "renderedDesc")
        )

    def _pick(self, observation, scored, summary, on_chosen=None):
        """Include every legal action before returning the best three."""
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, reason="当前没有合法动作")

        scores = {}
        for action, score in scored:
            action_id = action.get("actionId")
            scores[action_id] = self._number(score, -1000.0)

        ranked = sorted(
            ((action, scores.get(action["actionId"], -1000.0)) for action in actions),
            key=lambda item: (-item[1], item[0]["actionId"]),
        )
        distinct = []
        seen = set()
        for action, score in ranked:
            if action["actionId"] not in seen:
                seen.add(action["actionId"])
                distinct.append((action, score))

        chosen = distinct[0][0]
        if on_chosen is not None:
            on_chosen(chosen)
        return choose_action(
            chosen,
            summary=summary,
            scored=distinct[:3],
        )

    @staticmethod
    def _card_value(card):
        f = parse_card_features(card or {})
        value = (
            f.total_damage * 0.35
            + f.block * 0.4
            + f.draw * 2.2
            + f.energy_gain * 2.5
            + f.star_gain * 1.8
            + f.heal * 1.6
            + f.apply_vulnerable * 1.5
            + f.apply_weak * 1.3
            + f.apply_poison
            + f.gain_strength * 2.0
            + f.gain_dexterity * 1.8
            + f.gain_focus * 1.8
            - f.energy_cost * 0.6
            - f.star_cost * 0.4
        )
        if f.is_curse_or_status:
            value -= 30.0
        if f.unplayable:
            value -= 10.0
        return value

    def _screen_state(self, observation, phase):
        ctx = extract_context(observation)
        event = observation.get("event") or {}
        key = (
            ctx.act_index,
            ctx.total_floor,
            phase,
            str(event.get("id") or event.get("title") or ""),
        )
        if key != self._active_screen:
            self._screen_attempts = {}
            self._active_screen = key
        return self._screen_attempts

    @staticmethod
    def _choice_key(action):
        params = action.get("params") or {}
        return (
            str(action.get("kind") or ""),
            str(action.get("handle") or ""),
            repr(sorted((str(key), repr(value)) for key, value in params.items())),
        )

    def decide_selection(self, observation, scope):
        scope = scope or observation.get("selectionScope") or {}
        prompt = str(scope.get("prompt") or "").lower()
        removal = any(
            word in prompt
            for word in (
                "弃",
                "移除",
                "删除",
                "消耗",
                "discard",
                "remove",
                "exhaust",
                "transform",
                "变化",
                "转化",
            )
        )
        ranked = []
        for candidate in scope.get("candidates") or []:
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            score = self._card_value(candidate)
            if removal:
                score = -score
            elif any(word in prompt for word in ("升级", "强化", "upgrade")):
                f = parse_card_features(candidate)
                if f.upgraded:
                    score -= 20.0
                if f.is_curse_or_status:
                    score -= 20.0
            ranked.append((score, index))

        ranked.sort(key=lambda item: (-item[0], item[1]))
        return make_selection_decision(
            scope,
            [index for _, index in ranked],
            prefer_cancel=False,
            prefer_min=True,
            summary="遵循选择提示和数量限制，优先处理适合当前用途的牌",
        )

    def decide_combat(self, observation):
        ctx = extract_context(observation)
        incoming = total_incoming_damage(ctx.living_enemies)
        deficit = max(0, incoming - ctx.block)
        scored = []

        for action in self._actions(observation):
            kind = action.get("kind")
            score = -20.0
            if kind == "end_turn":
                score = 0.0
            elif kind == "play_card":
                card = card_for_action(ctx, action)
                target = target_enemy_for_action(ctx, action)
                f = parse_card_features(card or {})
                useful_block = min(f.block, deficit)
                damage = f.total_damage
                if target is not None:
                    damage = min(damage, effective_hp(target))
                if f.is_aoe:
                    damage = sum(
                        min(f.total_damage, effective_hp(enemy))
                        for enemy in ctx.hittable_enemies
                    )
                score = (
                    1.0
                    + damage * 0.85
                    + useful_block * (1.5 if ctx.hp_ratio < 0.4 else 1.1)
                    + max(0, f.block - useful_block) * 0.08
                    + f.draw * (2.5 if ctx.energy > f.energy_cost else 1.0)
                    + f.energy_gain * 3.0
                    + f.star_gain * 2.0
                    + min(f.heal, max(0, ctx.max_hp - ctx.hp)) * 2.0
                    + f.apply_vulnerable * 2.0
                    + f.apply_weak * (1.7 if incoming else 0.4)
                    + f.apply_poison
                    + f.gain_strength * 2.2
                    + f.gain_dexterity * 1.8
                    + f.gain_focus * 1.8
                    - f.energy_cost * 0.4
                    - f.star_cost * 0.3
                )
                if target is not None and f.can_kill(target):
                    score += 18.0 + enemy_incoming_damage(target) * 1.2
                if f.unplayable:
                    score = -100.0
            elif kind == "use_potion":
                params = action.get("params") or {}
                target = target_enemy_for_action(ctx, action)
                slot = params.get("slot", params.get("potionSlot"))
                potion = params
                for item in ctx.potions:
                    if isinstance(item, dict) and (
                        item.get("slot") == slot
                        or item.get("id") == params.get("potionId")
                    ):
                        if not item.get("empty"):
                            potion = item
                            break
                effects = parse_effect_text(self._text(potion))
                heal = min(effects.heal, max(0, ctx.max_hp - ctx.hp))
                prevention = min(effects.block, deficit)
                score = (
                    -7.0
                    + heal * (1.3 if ctx.hp_ratio < 0.5 else 0.3)
                    + prevention * 1.2
                    + effects.draw
                    + effects.energy_gain * 2.0
                )
                if target is not None and effects.damage >= effective_hp(target):
                    score += 15.0 + enemy_incoming_damage(target)
                elif effects.damage and deficit >= ctx.hp:
                    score += effects.damage
                if deficit >= ctx.hp:
                    score += 8.0
            elif kind == "drop_potion":
                score = -50.0
            scored.append((action, score))

        return self._pick(
            observation,
            scored,
            "比较击杀、有效格挡与资源收益，优先解除当前威胁",
        )

    def decide_card_reward(self, observation):
        ctx = extract_context(observation)
        key = self._floor_key(ctx)
        scored = []

        for action in self._actions(observation):
            kind = action.get("kind")
            score = -100.0
            if kind == "card_take":
                score = self._card_value(card_for_action(ctx, action)) - 2.0
                if len(ctx.master_deck) > 22:
                    score -= 2.0
            elif kind == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                score = 0.0 if "skip" in alternative else -1.0
            elif kind == "reward_skip":
                score = 0.0
            scored.append((action, score))

        def record_skip(action):
            kind = action.get("kind")
            if kind == "reward_skip" or (
                kind == "card_alternative"
                and "skip" in str(classify_card_alternative(action)).lower()
            ):
                self._skipped_card_rewards.add(key)

        return self._pick(
            observation,
            scored,
            "按牌效与牌组规模决定补强；收益不足时跳过",
            on_chosen=record_skip,
        )

    def decide_reward(self, observation):
        ctx = extract_context(observation)
        key = self._floor_key(ctx)
        scored = []

        for action in self._actions(observation):
            kind = action.get("kind")
            score = -100.0
            if kind == "reward_take":
                params = action.get("params") or {}
                reward_type = str(params.get("type") or "").lower()
                score = 3.0
                if "gold" in reward_type:
                    score = 5.0 + self._number(params.get("gold")) * 0.04
                elif "relic" in reward_type:
                    score = 10.0
                elif "potion" in reward_type:
                    score = 4.0 if ctx.open_potion_slots else -2.0
                elif "card" in reward_type:
                    score = -100.0 if key in self._skipped_card_rewards else 2.0
            elif kind == "reward_skip":
                score = 0.0
            scored.append((action, score))

        return self._pick(
            observation,
            scored,
            "先领取有效奖励，已跳过的卡牌奖励不再重复打开",
        )

    def decide_shop(self, observation):
        ctx = extract_context(observation)
        attempts = self._screen_state(observation, "shop")
        scored = []

        for action in self._actions(observation):
            kind = action.get("kind")
            score = -100.0
            if kind == "shop_leave":
                score = 0.0
            elif kind == "shop_buy":
                params = action.get("params") or {}
                cost = self._number(params.get("cost"))
                entry = str(params.get("entryType") or "").lower()
                if cost <= ctx.gold:
                    if entry == "card":
                        score = self._card_value(card_for_action(ctx, action)) - 2.5
                    elif entry == "relic":
                        score = 9.0
                    elif entry == "potion":
                        score = (
                            4.0
                            if ctx.open_potion_slots and ctx.hp_ratio < 0.6
                            else -1.0
                        )
                    elif entry == "card_removal":
                        has_bad_card = any(
                            parse_card_features(card).is_curse_or_status
                            for card in ctx.master_deck
                        )
                        score = 12.0 if has_bad_card else 5.0
                    else:
                        score = -1.0
                    score -= cost * 0.025
                score -= 1000.0 * attempts.get(self._choice_key(action), 0)
            scored.append((action, score))

        def record_choice(action):
            if action.get("kind") == "shop_buy":
                choice = self._choice_key(action)
                attempts[choice] = attempts.get(choice, 0) + 1

        return self._pick(
            observation,
            scored,
            "优先高价值成长与移除负面牌，重复购买未推进时离开",
            on_chosen=record_choice,
        )

    def decide_event(self, observation):
        ctx = extract_context(observation)
        attempts = self._screen_state(observation, "event")
        scored = []

        for action in self._actions(observation):
            text = self._text(action.get("params") or {})
            effects = parse_effect_text(text)
            missing_hp = max(0, ctx.max_hp - ctx.hp)
            score = (
                min(effects.heal, missing_hp) * 0.7
                + effects.max_hp_gain * 1.2
                - effects.max_hp_loss * 1.8
                - effects.hp_loss * (2.0 if ctx.hp_ratio < 0.5 else 0.8)
                + effects.gold_gain * 0.04
                - effects.gold_loss * 0.04
                + effects.upgrade_card * 4.0
                + effects.remove_card * 5.0
                + effects.transform_card * 2.0
                + effects.obtain_relic * 8.0
                + effects.obtain_potion * (2.0 if ctx.open_potion_slots else 0)
                - effects.curse_risk * 8.0
            )
            if any(
                word in text.lower() for word in ("离开", "继续", "leave", "proceed")
            ):
                score += 0.5
            score -= 1000.0 * attempts.get(self._choice_key(action), 0)
            scored.append((action, score))

        def record_choice(action):
            choice = self._choice_key(action)
            attempts[choice] = attempts.get(choice, 0) + 1

        return self._pick(
            observation,
            scored,
            "权衡事件收益与生命代价，重复未推进时选择其他选项",
            on_chosen=record_choice,
        )

    def decide_map(self, observation):
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        weights = {
            "Monster": 1.5,
            "Elite": 3.5 if ctx.hp_ratio > 0.7 else -3.0,
            "RestSite": 5.0 if ctx.hp_ratio < 0.6 else 2.0,
            "Shop": 3.0 if ctx.gold >= 150 else 0.5,
            "Treasure": 5.0,
            "Unknown": 1.5,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        scored = []
        for action in self._actions(observation):
            score = -100.0
            if action.get("kind") == "map_go":
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                score = weights.get(node_type, 0.0)
                col = params.get("col")
                row = params.get("row")
                if isinstance(col, int) and isinstance(row, int):
                    score += 0.25 * graph.best_path_score(col, row, weights)
                    rest_distance = graph.distance_to_next(col, row, "RestSite")
                    if ctx.hp_ratio < 0.45 and rest_distance is not None:
                        score += 3.0 / (1.0 + rest_distance)
            scored.append((action, score))
        return self._pick(
            observation,
            scored,
            "结合后续路线选择节点，健康时适度挑战精英，低血量寻找休息",
        )

    def decide_rest(self, observation):
        ctx = extract_context(observation)
        scored = []
        for action in self._actions(observation):
            params = action.get("params") or {}
            text = (self._text(params) + " " + str(params.get("id") or "")).lower()
            effects = parse_effect_text(text)
            score = 0.0
            if effects.heal or any(
                word in text for word in ("休息", "治疗", "rest", "heal")
            ):
                score = (
                    10.0
                    if ctx.hp_ratio < 0.55
                    else (5.0 if ctx.hp_ratio < 0.75 else -1.0)
                )
            if effects.upgrade_card or any(
                word in text for word in ("升级", "强化", "smith", "upgrade")
            ):
                score = 6.0 if ctx.hp_ratio >= 0.55 else 2.0
            if effects.remove_card:
                score = 5.0
            scored.append((action, score))
        return self._pick(
            observation,
            scored,
            "生命不足时恢复，状态良好时优先升级关键牌",
        )

    def _advance(self, observation):
        scores = {
            "treasure_open": 5.0,
            "act_proceed": 5.0,
            "reward_skip": 1.0,
            "shop_leave": 1.0,
            "end_turn": 0.0,
        }
        return self._pick(
            observation,
            [
                (action, scores.get(action.get("kind"), -1.0))
                for action in self._actions(observation)
            ],
            "执行当前合法推进动作",
        )

    def decide_treasure(self, observation):
        return self._advance(observation)

    def decide_act(self, observation):
        return self._advance(observation)

    def decide_other(self, observation):
        kinds = {action.get("kind") for action in self._actions(observation)}
        if "play_card" in kinds or "end_turn" in kinds:
            return self.decide_combat(observation)
        if "shop_buy" in kinds or "shop_leave" in kinds:
            return self.decide_shop(observation)
        if "event_choose" in kinds:
            return self.decide_event(observation)
        if "card_take" in kinds or "card_alternative" in kinds:
            return self.decide_card_reward(observation)
        if "reward_take" in kinds:
            return self.decide_reward(observation)
        if "map_go" in kinds:
            return self.decide_map(observation)
        if "rest_choose" in kinds:
            return self.decide_rest(observation)
        return self._advance(observation)


ALGORITHMS = {
    "fool_a0_gpt61sol": (
        lambda params: FoolA0Bot(),
        {
            "display_name": "愚者A0 · GPT-6.1-Sol",
            "family": "Fool-A0",
            "color": "#f59e0b",
            "version": "1.0.0",
            "description": (
                "Song Bow 起步的愚者A0策略，重视能量与星数效率、"
                "稳健成长、路线规划及奖励防循环。"
            ),
        },
    ),
}
