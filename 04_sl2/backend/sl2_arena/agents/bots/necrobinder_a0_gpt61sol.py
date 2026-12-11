"""NECROBINDER A0: Osty protection, Doom-aware damage, and compact scaling.

Character: NECROBINDER. Ascension: 0.
Starting relic: Bound Phylactery, which summons Osty.
Combat economy: use actual observed energy/star costs; prioritize lethal damage,
useful block, efficient draw, and summon effects that sustain Osty.
Scaling plan: Doom, repeatable summon effects, and efficient persistent powers.
Route appetite: moderate elites when healthy, with reachable healing preferred.
Healing/removal: heal when survival requires it; otherwise upgrade. Remove curses,
statuses, and redundant starter cards before useful scaling.
Consumables: spend potions to avert meaningful damage or secure difficult kills;
take potion rewards when a slot is available.
Selection intent: interpret removal, exhaust, discard, upgrade, retrieval, and
bundle prompts; delegate selection bounds and cancellation rules to the SDK.

Only public observations are used. All per-run state is instance-local.
"""

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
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
)


def _num(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _text(value):
    if isinstance(value, dict):
        return " ".join(
            str(value.get(key) or "")
            for key in ("id", "name", "title", "description", "renderedDesc")
        ).lower()
    return str(value or "").lower()


def _contains(text, *parts):
    return any(part in text for part in parts)


def _description(value):
    return str(
        value.get("renderedDesc")
        or value.get("description")
        or value.get("title")
        or ""
    )


def _doom(enemy):
    """Read only explicitly observed Doom powers."""
    powers = enemy.get("powers") or []
    if isinstance(powers, dict):
        powers = [
            dict(value, id=key)
            if isinstance(value, dict)
            else {"id": key, "amount": value}
            for key, value in powers.items()
        ]
    result = 0.0
    for power in powers:
        if isinstance(power, dict) and _contains(_text(power), "doom", "灾厄", "灾殃"):
            result += max(
                0.0,
                _num(power.get("amount", power.get("stacks", power.get("value", 0)))),
            )
    return result


class NecrobinderA0GPT61SolBot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._attempted_screens = {}

    def _pick(self, observation, scored, summary):
        """Rank every legal action; pass action dictionaries directly to the SDK."""
        legal = observation.get("legalActions") or []
        if not legal:
            return safe_fallback_decision(observation, reason="当前没有可执行动作")

        values = {}
        for action, score in scored:
            values[action["actionId"]] = _num(score, -1000000.0)

        ranked = sorted(
            ((action, values.get(action["actionId"], -1000000.0)) for action in legal),
            key=lambda pair: (-pair[1], pair[0]["actionId"]),
        )
        return choose_action(
            ranked[0][0],
            summary=summary,
            scored=ranked[:3],
        )

    @staticmethod
    def _floor(ctx):
        return ctx.act_index, ctx.total_floor

    def _screen(self, observation, phase):
        event = observation.get("event") or {}
        key = (
            phase,
            observation.get("actIndex"),
            observation.get("totalFloor"),
            observation.get("encounterId"),
            event.get("id"),
            event.get("title"),
        )
        return self._attempted_screens.setdefault(key, set())

    @staticmethod
    def _choice_key(action):
        params = action.get("params") or {}
        return (
            action.get("kind"),
            tuple(sorted((str(key), repr(value)) for key, value in params.items())),
        )

    @staticmethod
    def _osty(ctx):
        allies = ctx.allies or []
        if isinstance(allies, dict):
            allies = list(allies.values())
        for ally in allies:
            if isinstance(ally, dict) and _contains(
                _text(ally), "osty", "奥斯", "欧斯", "奥丝"
            ):
                return ally
        return {}

    def _card_value(self, card, ctx):
        features = parse_card_features(card)
        if features.is_curse_or_status or features.unplayable:
            return -22.0

        text = _text(card)
        value = (
            min(features.total_damage, 30) * 0.45
            + min(features.block, 25) * 0.60
            + features.draw * 3.4
            + features.energy_gain * 5.0
            + features.heal * 2.0
            + features.apply_weak * 1.7
            + features.apply_vulnerable * 1.5
            + features.gain_strength * 3.5
            + features.gain_dexterity * 3.5
        )
        value -= max(0, features.energy_cost) * 1.8
        value -= max(0, features.star_cost) * 0.7
        if features.is_aoe:
            value += 2.5
        if features.card_type.lower() == "power":
            value += 4.0
        if features.upgraded:
            value += 1.5
        if _contains(text, "doom", "灾厄", "灾殃"):
            value += 5.5
        if _contains(text, "summon", "召唤"):
            value += 5.0
        if _contains(text, "osty", "奥斯", "欧斯", "奥丝"):
            value += 2.0
        if _contains(text, "strike", "defend", "打击", "防御"):
            value -= 4.0
        if features.exhausts and features.draw:
            value += 1.0
        return value

    def decide_combat(self, observation):
        ctx = extract_context(observation)
        incoming = total_incoming_damage(ctx.living_enemies)
        need = max(0.0, incoming - ctx.block)
        osty = self._osty(ctx)
        osty_hp = _num(osty.get("hp"))
        osty_max = max(1.0, _num(osty.get("maxHp"), max(1.0, osty_hp)))
        scored = []

        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            params = action.get("params") or {}
            score = -100.0

            if kind == "end_turn":
                score = 0.0
            elif kind == "play_card":
                card = card_for_action(ctx, action)
                features = parse_card_features(card)
                effects = parse_effect_text(_description(card))
                target = target_enemy_for_action(ctx, action)
                text = _text(card)
                score = 1.0

                targets = (
                    list(ctx.hittable_enemies)
                    if features.is_aoe
                    else ([target] if target is not None else [])
                )
                for enemy in targets:
                    hp = max(1.0, _num(enemy.get("hp")))
                    doom_lethal = _doom(enemy) >= hp
                    damage = min(features.total_damage, effective_hp(enemy))
                    score += damage * (0.30 if doom_lethal else 1.15)
                    if features.can_kill(enemy):
                        score += 14.0 + enemy_incoming_damage(enemy) * 1.4
                    elif not doom_lethal:
                        score += features.apply_vulnerable * 1.5
                        score += features.apply_weak * (
                            2.2 if enemy_incoming_damage(enemy) > 0 else 0.7
                        )
                    if doom_lethal and features.can_kill(enemy):
                        score += enemy_incoming_damage(enemy) * 0.6

                useful_block = min(need, features.block)
                score += useful_block * (1.75 if ctx.hp_ratio < 0.4 else 1.25)
                score += max(0, features.block - useful_block) * 0.05
                score += features.heal * (2.8 if ctx.hp_ratio < 0.6 else 1.2)
                score += min(features.draw, ctx.draw_pile_count) * (
                    3.2 if ctx.energy > max(0, features.energy_cost) else 1.2
                )
                score += features.energy_gain * 5.5 + features.star_gain * 1.5
                score += (
                    features.gain_strength * 3.6
                    + features.gain_dexterity * 3.8
                    + features.gain_focus * 2.0
                )
                score -= max(0, features.energy_cost) * 0.9
                score -= max(0, features.star_cost) * 0.5
                score -= effects.hp_loss * (2.5 if ctx.hp_ratio < 0.4 else 1.1)

                if _contains(text, "doom", "灾厄", "灾殃"):
                    score += 5.0
                    if target is not None:
                        gap = max(0, _num(target.get("hp")) - _doom(target))
                        if gap == 0:
                            score -= 6.0
                if _contains(text, "summon", "召唤"):
                    score += 5.0 + 5.0 * (1.0 - min(1.0, osty_hp / osty_max))
                    if need > 0:
                        score += 2.0
                if features.card_type.lower() == "power":
                    score += 5.0 if ctx.turn <= 3 else 1.0
                    if need > ctx.hp * 0.35:
                        score -= 7.0
                if features.unplayable:
                    score = -1000.0

            elif kind == "use_potion":
                target = target_enemy_for_action(ctx, action)
                potion = dict(params)
                for item in ctx.potions:
                    if not isinstance(item, dict) or item.get("empty"):
                        continue
                    if any(
                        params.get(key) is not None
                        and params.get(key) == item.get(other)
                        for key, other in (
                            ("slot", "slot"),
                            ("slotIndex", "slot"),
                            ("potionSlot", "slot"),
                            ("potionId", "id"),
                        )
                    ):
                        potion = item
                        break

                effect = parse_effect_text(_description(potion))
                danger = need >= max(8.0, ctx.hp * 0.23)
                score = -8.0
                score += min(effect.block, need) * 1.8
                score += min(effect.heal, max(0, ctx.max_hp - ctx.hp)) * 2.2
                if target is not None and effect.damage:
                    score += min(effect.damage, effective_hp(target))
                    if effect.damage >= effective_hp(target):
                        score += 12 + enemy_incoming_damage(target)
                elif effect.aoe:
                    score += sum(
                        min(effect.damage, effective_hp(enemy))
                        for enemy in ctx.hittable_enemies
                    )
                score += effect.energy_gain * (4.0 if ctx.hand else 0.0)
                score += effect.draw * (2.0 if ctx.energy > 0 else 0.5)
                if danger:
                    score += 12.0
                if not ctx.open_potion_slots:
                    score += 2.0
            scored.append((action, score))

        return self._pick(
            observation,
            scored,
            "优先斩杀与当回合减伤，结合奥斯血量和已观察灾厄安排资源",
        )

    def decide_card_reward(self, observation):
        ctx = extract_context(observation)
        scored = []
        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            score = -20.0
            if kind == "card_take":
                card = card_for_action(ctx, action)
                score = self._card_value(card, ctx)
                score -= max(0, len(ctx.master_deck) - 19) * 0.55
            elif kind == "card_alternative":
                text = _text(action.get("params") or {})
                score = 5.0
                if _contains(text, "skip", "跳过", "放弃"):
                    score = 6.0
            scored.append((action, score))

        if scored:
            best = max(scored, key=lambda pair: (pair[1], -pair[0]["actionId"]))[0]
            if best.get("kind") == "card_alternative":
                text = _text(best.get("params") or {})
                if _contains(text, "skip", "跳过", "放弃"):
                    self._skipped_card_rewards.add(self._floor(ctx))
        return self._pick(
            observation, scored, "优先补充高效召唤、灾厄和防御，弱牌可跳过"
        )

    def decide_reward(self, observation):
        ctx = extract_context(observation)
        scored = []
        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            params = action.get("params") or {}
            text = _text(params) + " " + str(params.get("type") or "").lower()
            score = -20.0
            if kind == "reward_skip":
                score = 0.0
            elif kind == "reward_take":
                score = 15.0
                if "cardreward" in text:
                    score = (
                        -1000.0
                        if self._floor(ctx) in self._skipped_card_rewards
                        else 12.0
                    )
                elif "potion" in text:
                    score = 18.0 if ctx.open_potion_slots else -5.0
                elif "relic" in text:
                    score = 40.0
                elif "gold" in text:
                    score = 30.0
            scored.append((action, score))
        return self._pick(
            observation, scored, "领取有效奖励，已跳过的卡牌奖励不再重复打开"
        )

    def decide_map(self, observation):
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        healthy = ctx.hp_ratio >= 0.72
        weights = {
            "Monster": 1.0,
            "Elite": 3.2 if healthy else -5.0,
            "RestSite": 1.3 if healthy else 7.0,
            "Shop": 3.0 if ctx.gold >= 150 else -0.8,
            "Treasure": 5.0,
            "Unknown": 2.1,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        scored = []
        for action in observation.get("legalActions") or []:
            params = action.get("params") or {}
            score = -100.0
            if action.get("kind") == "map_go":
                col, row = params.get("col"), params.get("row")
                score = weights.get(params.get("type"), 0.0)
                if col is not None and row is not None:
                    score += 0.28 * graph.best_path_score(col, row, weights)
                    distance = graph.distance_to_next(col, row, "RestSite")
                    if ctx.hp_ratio < 0.5 and distance is not None:
                        score += 5.0 / max(1, distance)
            scored.append((action, score))
        return self._pick(
            observation, scored, "根据血量选择精英收益，并评估后续休息与商店路线"
        )

    def _effect_value(self, params, ctx):
        effect = parse_effect_text(_description(params))
        return (
            min(effect.heal, max(0, ctx.max_hp - ctx.hp))
            * (2.5 if ctx.hp_ratio < 0.55 else 1.0)
            + effect.max_hp_gain * 2.2
            - effect.max_hp_loss * 2.5
            - effect.hp_loss * (3.2 if ctx.hp_ratio < 0.5 else 1.3)
            + effect.gold_gain * 0.10
            - effect.gold_loss * 0.11
            + effect.upgrade_card * 8.0
            + effect.remove_card * 11.0
            + effect.transform_card * 5.0
            - effect.curse_risk * 16.0
            + effect.obtain_relic * 23.0
            + effect.obtain_potion * (5.0 if ctx.open_potion_slots else 0.0)
        )

    def decide_shop(self, observation):
        ctx = extract_context(observation)
        attempted = self._screen(observation, "shop")
        scored = []
        for action in observation.get("legalActions") or []:
            params = action.get("params") or {}
            kind = action.get("kind")
            score = -100.0
            if kind == "shop_leave":
                score = 0.0
            elif kind == "shop_buy":
                cost = max(0, _num(params.get("cost")))
                entry = str(params.get("entryType") or "").lower()
                score = -5.0
                if cost <= ctx.gold:
                    if entry == "card":
                        score = self._card_value(card_for_action(ctx, action), ctx) - 6
                    elif entry == "card_removal":
                        bad_cards = [
                            card
                            for card in ctx.master_deck
                            if self._card_value(card, ctx) < 0
                        ]
                        score = 15.0 if bad_cards else -5.0
                    elif entry == "relic":
                        score = 24.0 + self._effect_value(params, ctx) * 0.2
                    elif entry == "potion":
                        score = (
                            8.0
                            if ctx.hp_ratio < 0.55 and ctx.open_potion_slots
                            else -5.0
                        )
                    score -= cost * 0.075
                else:
                    score = -1000.0
                if self._choice_key(action) in attempted:
                    score = -10000.0
            scored.append((action, score))

        if scored:
            best = max(scored, key=lambda pair: (pair[1], -pair[0]["actionId"]))[0]
            if best.get("kind") == "shop_buy":
                attempted.add(self._choice_key(best))
        return self._pick(
            observation, scored, "优先必要删牌与高收益补强，重复无进展购买后离店"
        )

    def decide_rest(self, observation):
        ctx = extract_context(observation)
        scored = []
        for action in observation.get("legalActions") or []:
            params = action.get("params") or {}
            text = _text(params)
            score = self._effect_value(params, ctx)
            if _contains(text, "rest", "heal", "休息", "治疗", "恢复"):
                score += (
                    35.0
                    if ctx.hp_ratio < 0.48
                    else (17.0 if ctx.hp_ratio < 0.68 else -8.0)
                )
            if _contains(text, "smith", "upgrade", "锻造", "升级"):
                score += 14.0
            if _contains(text, "remove", "purge", "移除", "删除"):
                score += 13.0
            scored.append((action, score))
        return self._pick(
            observation, scored, "危险血线先恢复，安全时升级核心牌或清理低效牌"
        )

    def decide_event(self, observation):
        ctx = extract_context(observation)
        attempted = self._screen(observation, "event")
        scored = []
        for action in observation.get("legalActions") or []:
            params = action.get("params") or {}
            text = _text(params)
            score = self._effect_value(params, ctx)
            if _contains(text, "leave", "proceed", "continue", "离开", "继续"):
                score += 0.5
            if self._choice_key(action) in attempted:
                score -= 10000.0
            scored.append((action, score))
        if scored:
            best = max(scored, key=lambda pair: (pair[1], -pair[0]["actionId"]))[0]
            attempted.add(self._choice_key(best))
        return self._pick(
            observation, scored, "比较公开收益与生命代价，避免重复无进展的事件选项"
        )

    def decide_selection(self, observation, scope):
        ctx = extract_context(observation)
        intent = str(classify_selection_intent(scope)).lower()
        prompt = str(scope.get("prompt") or "").lower()
        text = intent + " " + prompt
        harmful = _contains(
            text,
            "remove",
            "purge",
            "exhaust",
            "discard",
            "移除",
            "删除",
            "消耗",
            "弃置",
        )
        upgrading = _contains(text, "upgrade", "升级")
        sacrificing = _contains(text, "remove", "purge", "移除", "删除")
        ranked = []

        for candidate in scope.get("candidates") or []:
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            cards = candidate.get("cards")
            if isinstance(cards, list):
                value = sum(
                    self._card_value(card, ctx)
                    for card in cards
                    if isinstance(card, (dict, str))
                )
            else:
                value = self._card_value(candidate, ctx)
            if harmful:
                value = -value
                if not sacrificing:
                    features = parse_card_features(candidate)
                    if features.ethereal:
                        value -= 1.5
                    if features.unplayable or features.is_curse_or_status:
                        value += 8.0
            elif upgrading:
                features = parse_card_features(candidate)
                if features.upgraded:
                    value -= 100.0
            ranked.append((index, value))

        ranked.sort(key=lambda pair: (-pair[1], pair[0]))
        return make_selection_decision(
            scope,
            [index for index, _ in ranked],
            prefer_cancel=False,
            prefer_min=True,
            summary=(
                "按提示优先清理低效牌，并遵守选择数量限制"
                if harmful
                else "按提示选择核心收益最高的卡牌或组合"
            ),
        )

    def decide_treasure(self, observation):
        return self._pick(
            observation,
            [
                (action, 20.0 if action.get("kind") == "treasure_open" else 0.0)
                for action in observation.get("legalActions") or []
            ],
            "开启宝箱获取遗物收益",
        )

    def decide_act(self, observation):
        return self._pick(
            observation,
            [
                (action, 20.0 if action.get("kind") == "act_proceed" else 0.0)
                for action in observation.get("legalActions") or []
            ],
            "完成当前阶段并继续推进",
        )

    def decide_other(self, observation):
        actions = observation.get("legalActions") or []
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
        return self._pick(
            observation,
            [
                (
                    action,
                    20.0
                    if action.get("kind") in ("treasure_open", "act_proceed")
                    else -10.0
                    if action.get("kind") == "drop_potion"
                    else 0.0,
                )
                for action in actions
            ],
            "选择当前合法的推进动作",
        )


ALGORITHMS = {
    "necrobinder_a0_gpt61sol": (
        lambda params: NecrobinderA0GPT61SolBot(),
        {
            "display_name": "亡灵A0 · GPT-6.1-Sol",
            "family": "Necrobinder-A0",
            "color": "#f59e0b",
            "version": "1.0.0",
            "description": (
                "亡灵A0：围绕奥斯召唤与灾厄成长，优先斩杀减伤，"
                "结合血量规划路线，并防止奖励、商店和事件重复操作。"
            ),
        },
    ),
}
