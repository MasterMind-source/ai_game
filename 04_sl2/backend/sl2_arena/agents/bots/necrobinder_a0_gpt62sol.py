"""Necrobinder A0 bot for SL2 Arena.

Character and ascension: Necrobinder, A0.
Starting relic: Bound Phylactery summons Osty.
Combat economy: use actual legal card costs and visible effects, prevent incoming
damage, and conserve potions unless they improve survival or secure a kill.
Scaling: favor recurring powers, summon and Osty synergies, and Doom while
considering visible ally health and whether existing Doom can finish an enemy.
Route appetite: seek rewards and manageable fights, with more rest and fewer
elites when health is low.
Out of combat: heal when necessary, remove curses and weak starter cards, and
upgrade useful cards when health permits.
Selection screens: follow the selection intent and prompt, ranking cards for
removal, discard, exhaust, upgrade, or acquisition as appropriate.
"""

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_selection_intent,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


def _text(value):
    """Return searchable text for a visible protocol object."""
    if not isinstance(value, dict):
        return str(value or "").lower()
    fields = (
        "id",
        "name",
        "title",
        "description",
        "renderedDesc",
        "type",
        "choiceId",
        "optionId",
        "entryType",
        "prompt",
    )
    return " ".join(str(value.get(field) or "") for field in fields).lower()


def _number(value, default=0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _card_value(card):
    features = parse_card_features(card)
    text = _text(card)
    value = (
        features.total_damage * 0.65
        + features.block * 0.7
        + features.heal * 1.3
        + features.draw * 2.5
        + features.energy_gain * 3.5
        + features.apply_vulnerable * 1.8
        + features.apply_weak * 2.0
        + features.gain_strength * 2.5
        + features.gain_dexterity * 2.5
        + features.gain_focus * 1.5
        + features.apply_poison * 1.4
    )
    if features.is_aoe:
        value += 3
    if features.card_type.lower() == "power":
        value += 4
    if any(word in text for word in ("osty", "奥斯提", "奥斯蒂", "召唤", "summon")):
        value += 2.5
    if any(word in text for word in ("doom", "厄运")):
        value += 2
    if features.is_curse_or_status or features.unplayable:
        value -= 18
    if "strike" in text or "打击" in text:
        value -= 3
    if "defend" in text or "防御" in text:
        value -= 1.5
    value -= max(0, features.energy_cost) * 1.5
    return value


def _doom_amount(enemy):
    """Read visible Doom stacks when the power is present."""
    total = 0.0
    for power in enemy.get("powers") or []:
        if not isinstance(power, dict):
            continue
        text = _text(power)
        if "doom" in text or "厄运" in text:
            total += _number(
                power.get("amount", power.get("stacks", power.get("value", 0)))
            )
    return total


class NecrobinderA0Bot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._pending_card_reward = None
        self._attempted = {}
        self._screen_key = None

    def _location(self, ctx):
        return (ctx.act_index, ctx.total_floor)

    def _screen(self, observation, ctx):
        event = observation.get("event") or {}
        if not isinstance(event, dict):
            event = {}
        return (
            ctx.act_index,
            ctx.total_floor,
            observation.get("awaiting"),
            observation.get("roomType"),
            event.get("id") or event.get("eventId") or event.get("title"),
        )

    def _choose(self, observation, scored, summary):
        """Choose a supplied action and report every available top candidate."""
        if not scored:
            return safe_fallback_decision(observation, reason="当前没有可评分的行动")
        ranked = sorted(scored, key=lambda item: (-item[1], item[0].get("actionId", 0)))
        return choose_action(ranked[0][0], summary=summary, scored=ranked[:3])

    def _actions(self, observation):
        return [
            action
            for action in observation.get("legalActions") or []
            if isinstance(action, dict) and isinstance(action.get("actionId"), int)
        ]

    def _track_screen(self, observation, ctx):
        key = self._screen(observation, ctx)
        if key != self._screen_key:
            self._attempted = {}
            self._screen_key = key

    def _action_key(self, action):
        params = action.get("params") or {}
        # Stable handles identify shop entries and event choices across observations.
        return (
            action.get("kind"),
            str(action.get("handle") or ""),
            str(
                params.get("id")
                or params.get("choiceId")
                or params.get("optionId")
                or ""
            ),
            str(params.get("index", "")),
            str(params.get("entryType") or ""),
        )

    def _combat_score(self, ctx, action):
        kind = action.get("kind")
        incoming = total_incoming_damage(ctx.living_enemies)
        danger = max(0, incoming - ctx.block)
        if kind == "end_turn":
            return -10 - min(danger, 50)
        if kind == "drop_potion":
            return -80
        if kind == "use_potion":
            params = action.get("params") or {}
            text = _text(params)
            effects = parse_effect_text(text)
            lethal_danger = danger >= ctx.hp and ctx.hp > 0
            score = (
                -12
                + min(danger, effects.block) * 1.2
                + effects.heal * (1.5 if ctx.hp_ratio < 0.5 else 0.5)
            )
            target = target_enemy_for_action(ctx, action)
            if target and effects.damage >= effective_hp(target):
                score += 20
            if lethal_danger:
                score += 25
            if ctx.room_type and "boss" in str(ctx.room_type).lower():
                score += 4
            return score
        if kind != "play_card":
            return -30

        card = card_for_action(ctx, action)
        features = parse_card_features(card)
        target = target_enemy_for_action(ctx, action)
        score = (
            min(features.block, danger) * 1.1
            + max(0, features.block - danger) * 0.08
            + features.heal * (1.3 if ctx.hp_ratio < 0.75 else 0.4)
            + features.draw * 3.0
            + features.energy_gain * 4.0
            + features.star_gain * 1.0
            + features.apply_weak * (2.5 if danger else 1.0)
            + features.apply_vulnerable * 1.8
            + features.apply_poison * 1.4
            + features.gain_strength * 2.5
            + features.gain_dexterity * 2.5
            + features.gain_focus * 1.5
        )
        enemies = ctx.hittable_enemies or []
        if features.is_aoe:
            score += (
                sum(
                    min(features.total_damage, effective_hp(enemy)) for enemy in enemies
                )
                * 0.8
            )
            score += sum(8 for enemy in enemies if features.can_kill(enemy))
        elif target:
            hp = effective_hp(target)
            damage = min(features.total_damage, hp)
            score += damage * 0.9
            if features.can_kill(target):
                score += 12 + min(total_incoming_damage([target]), 20)
            elif _doom_amount(target) >= hp:
                # Existing visible Doom may finish this enemy without more damage.
                score -= damage * 0.45
        else:
            score += features.total_damage * 0.5

        text = _text(card)
        if features.card_type.lower() == "power":
            score += 4 if len(ctx.living_enemies) else 0
        if any(word in text for word in ("osty", "奥斯提", "奥斯蒂", "召唤", "summon")):
            score += 2
            allies = ctx.allies or []
            if allies:
                health_ratios = [
                    _number(ally.get("hp")) / max(1, _number(ally.get("maxHp"), 1))
                    for ally in allies
                    if isinstance(ally, dict)
                ]
                if health_ratios and min(health_ratios) < 0.4:
                    score += 1
        if any(word in text for word in ("doom", "厄运")):
            score += 1.5
        if features.triggers_selection:
            score += 0.5
        if features.exhausts:
            score -= 0.5
        if features.is_curse_or_status or features.unplayable:
            score -= 20
        return score

    def decide_combat(self, observation):
        ctx = extract_context(observation)
        scored = [
            (action, self._combat_score(ctx, action))
            for action in self._actions(observation)
        ]
        return self._choose(
            observation, scored, "根据来袭伤害、击杀机会与奥斯提协同选择行动"
        )

    def decide_selection(self, observation, scope):
        intent = str(classify_selection_intent(scope) or "").lower()
        prompt = str(scope.get("prompt") or "").lower()
        combined = intent + " " + prompt
        candidates = [
            candidate
            for candidate in scope.get("candidates") or []
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        bad_first = any(
            word in combined
            for word in ("remove", "discard", "exhaust", "移除", "弃置", "消耗", "删除")
        )
        upgrade = any(word in combined for word in ("upgrade", "升级"))
        ranked = []
        for candidate in candidates:
            value = _card_value(candidate)
            if bad_first:
                value = -value
            elif upgrade:
                features = parse_card_features(candidate)
                value += 2 if not features.upgraded else -8
            ranked.append((candidate["index"], value))
        ranked.sort(key=lambda item: (-item[1], item[0]))
        return make_selection_decision(
            scope,
            [index for index, _ in ranked],
            prefer_min=True,
            summary="按选择提示和卡牌价值排序",
        )

    def decide_card_reward(self, observation):
        ctx = extract_context(observation)
        actions = self._actions(observation)
        scored = []
        for action in actions:
            kind = action.get("kind")
            if kind == "card_take":
                score = _card_value(card_for_action(ctx, action))
            elif kind == "card_alternative":
                text = _text(action.get("params") or {})
                score = (
                    2 if any(word in text for word in ("skip", "跳过", "略过")) else 1
                )
            else:
                score = -20
            scored.append((action, score))
        if scored:
            best = min(scored, key=lambda item: (-item[1], item[0].get("actionId", 0)))[
                0
            ]
            if best.get("kind") == "card_alternative":
                text = _text(best.get("params") or {})
                if any(word in text for word in ("skip", "跳过", "略过")):
                    self._skipped_card_rewards.add(
                        self._pending_card_reward or self._location(ctx)
                    )
            self._pending_card_reward = None
        return self._choose(observation, scored, "比较卡牌强度与跳过选项")

    def decide_reward(self, observation):
        ctx = extract_context(observation)
        location = self._location(ctx)
        scored = []
        for action in self._actions(observation):
            kind = action.get("kind")
            params = action.get("params") or {}
            text = _text(params)
            if kind == "reward_skip":
                score = 0
            elif kind == "reward_take":
                if "card" in text or "卡牌" in text:
                    score = -20 if location in self._skipped_card_rewards else 8
                elif "potion" in text or "药水" in text:
                    score = 7 if ctx.open_potion_slots else -2
                elif "relic" in text or "遗物" in text:
                    score = 15
                elif "gold" in text or "金币" in text:
                    score = 10 + min(_number(params.get("gold")), 100) / 100
                else:
                    score = 6
            else:
                score = -30
            scored.append((action, score))
        if scored:
            best = min(scored, key=lambda item: (-item[1], item[0].get("actionId", 0)))[
                0
            ]
            if best.get("kind") == "reward_take":
                text = _text(best.get("params") or {})
                if "card" in text or "卡牌" in text:
                    self._pending_card_reward = location
        return self._choose(
            observation, scored, "领取可用奖励并避免重复打开已跳过的卡牌奖励"
        )

    def decide_map(self, observation):
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        low_health = ctx.hp_ratio < 0.5
        weights = {
            "Monster": 1.5,
            "Elite": -4 if low_health else 2.5,
            "RestSite": 5 if low_health else 2,
            "Shop": 2.5 if ctx.gold >= 75 else 0.5,
            "Treasure": 4,
            "Unknown": 1.5,
            "Boss": 0,
            "SecondBoss": 0,
        }
        scored = []
        for action in self._actions(observation):
            params = action.get("params") or {}
            if action.get("kind") != "map_go":
                scored.append((action, -30))
                continue
            node_type = str(params.get("type") or "")
            score = weights.get(node_type, 0)
            col, row = params.get("col"), params.get("row")
            if isinstance(col, int) and isinstance(row, int):
                score += graph.best_path_score(col, row, weights)
            scored.append((action, score))
        return self._choose(observation, scored, "结合当前血量和后续路线选择节点")

    def decide_shop(self, observation):
        ctx = extract_context(observation)
        self._track_screen(observation, ctx)
        scored = []
        for action in self._actions(observation):
            params = action.get("params") or {}
            kind = action.get("kind")
            if kind == "shop_leave":
                score = 0
            elif kind == "shop_buy":
                entry = str(params.get("entryType") or "").lower()
                cost = _number(params.get("cost"))
                if entry == "card":
                    score = _card_value(card_for_action(ctx, action)) - 3
                elif entry == "relic":
                    score = 12
                elif entry == "potion":
                    score = 5 if ctx.open_potion_slots else -8
                elif entry == "card_removal":
                    score = 9
                else:
                    score = 1
                score -= cost / 40
                if self._action_key(action) in self._attempted:
                    score = -100
            else:
                score = -30
            scored.append((action, score))
        if scored:
            best = min(scored, key=lambda item: (-item[1], item[0].get("actionId", 0)))[
                0
            ]
            if best.get("kind") == "shop_buy":
                self._attempted[self._action_key(best)] = True
        return self._choose(observation, scored, "比较商品价值、金币和药水空位")

    def decide_rest(self, observation):
        ctx = extract_context(observation)
        scored = []
        for action in self._actions(observation):
            params = action.get("params") or {}
            text = _text(params)
            effects = parse_effect_text(text)
            if action.get("kind") != "rest_choose":
                score = -30
            elif any(word in text for word in ("rest", "heal", "休息", "治疗")):
                score = (1 - ctx.hp_ratio) * 25 + effects.heal
            elif any(word in text for word in ("smith", "upgrade", "锻造", "升级")):
                score = 9 if ctx.hp_ratio >= 0.6 else 3
            else:
                score = 3 + effects.heal + effects.max_hp_gain * 2
            scored.append((action, score))
        return self._choose(observation, scored, "根据血量决定休息或强化牌组")

    def decide_event(self, observation):
        ctx = extract_context(observation)
        self._track_screen(observation, ctx)
        scored = []
        for action in self._actions(observation):
            params = action.get("params") or {}
            text = _text(params)
            effects = parse_effect_text(text)
            if action.get("kind") != "event_choose":
                score = -30
            else:
                score = (
                    effects.heal * (1.3 if ctx.hp_ratio < 0.6 else 0.4)
                    + effects.max_hp_gain * 2
                    + effects.gold_gain / 15
                    + effects.upgrade_card * 5
                    + effects.remove_card * 7
                    + effects.obtain_relic * 12
                    + effects.obtain_potion * (4 if ctx.open_potion_slots else 0)
                    + effects.obtain_card * 2
                    - effects.hp_loss * (1.5 if ctx.hp_ratio < 0.5 else 0.7)
                    - effects.max_hp_loss * 2
                    - effects.gold_loss / 15
                    - effects.curse_risk * 8
                )
                if any(word in text for word in ("leave", "proceed", "离开", "继续")):
                    score += 0.5
                if self._action_key(action) in self._attempted:
                    score = -100
            scored.append((action, score))
        if scored:
            best = min(scored, key=lambda item: (-item[1], item[0].get("actionId", 0)))[
                0
            ]
            if best.get("kind") == "event_choose":
                self._attempted[self._action_key(best)] = True
        return self._choose(observation, scored, "比较事件收益、生命损失和已尝试的选项")

    def _simple_phase(self, observation, preferred_kind, summary):
        scored = []
        for action in self._actions(observation):
            score = 10 if action.get("kind") == preferred_kind else 0
            scored.append((action, score))
        return self._choose(observation, scored, summary)

    def decide_treasure(self, observation):
        return self._simple_phase(observation, "treasure_open", "打开宝箱获取奖励")

    def decide_act(self, observation):
        return self._simple_phase(observation, "act_proceed", "继续前进")

    def decide_other(self, observation):
        actions = self._actions(observation)
        kinds = {action.get("kind") for action in actions}
        if kinds & {"play_card", "end_turn", "use_potion"}:
            return self.decide_combat(observation)
        if kinds & {"card_take", "card_alternative"}:
            return self.decide_card_reward(observation)
        if kinds & {"reward_take", "reward_skip"}:
            return self.decide_reward(observation)
        if kinds & {"shop_buy", "shop_leave"}:
            return self.decide_shop(observation)
        if "map_go" in kinds:
            return self.decide_map(observation)
        if "rest_choose" in kinds:
            return self.decide_rest(observation)
        if "event_choose" in kinds:
            return self.decide_event(observation)
        if "treasure_open" in kinds:
            return self.decide_treasure(observation)
        if "act_proceed" in kinds:
            return self.decide_act(observation)
        return self._choose(
            observation, [(action, 0) for action in actions], "选择可用行动"
        )


ALGORITHMS = {
    "necrobinder_a0_gpt62sol": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · GPT-6.2-Sol",
            "family": "Necrobinder-A0",
            "color": "#fb923c",
            "version": "1.0.0",
            "description": "重视奥斯提协同、厄运、路线风险与生存的亡灵契师 A0 策略。",
        },
    ),
}
