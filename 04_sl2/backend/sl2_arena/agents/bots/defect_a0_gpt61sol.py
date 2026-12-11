"""DEFECT A0 bot: 故障A0 · GPT-6.1-Sol.

Character: DEFECT. Ascension: 0. Starting relic: Cracked Core (Lightning).
Combat: respect observed energy/star costs; prefer lethal attacks, useful block,
draw, Focus, Frost and efficient orb generation. Estimate passive orb damage
and defense, and account for the oldest orb when channeling into full slots.
Scaling: Focus, orb capacity, Frost defense and repeatable Lightning damage.
Routes: seek early normal fights and rewards; take elites with healthy HP and
a developed deck; favor reachable rest sites when hurt.
Recovery: heal before dangerous routes, otherwise upgrade; remove curses,
statuses and surplus starter cards before buying marginal cards.
Consumables: spend damage/block potions to prevent substantial HP loss or
secure kills; use utility potions when their resources are useful.
Selections: obey the actual prompt, selecting weak cards for removal/discard,
strong cards for acquisition/retrieval/upgrade, and useful bundles.

Out of combat, deck quality and survival take precedence over deck size.
All action choices expose up to three legal, distinctly ranked HUD candidates.
No hidden draw order, seed reconstruction, external I/O or global randomness.
"""

import json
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


def _number(value, default=0.0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _text(value):
    if isinstance(value, dict):
        return " ".join(
            str(value.get(key) or "")
            for key in (
                "id",
                "name",
                "title",
                "type",
                "cardType",
                "renderedDesc",
                "description",
                "text",
            )
        ).lower()
    return str(value or "").lower()


def _has(text, *terms):
    return any(term in text for term in terms)


def _signature(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


class DefectA0GPT61SolBot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._skipped_cards = set()
        self._attempts = {}

    def _floor(self, ctx):
        return (ctx.act_index, ctx.total_floor)

    def _pick(self, observation, ranked, summary):
        """Normalize scores and always publish three distinct legal actions."""
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, reason="当前没有可执行动作")

        supplied = {}
        for action, score in ranked:
            action_id = action.get("actionId")
            value = _number(score, -100000.0)
            supplied[action_id] = max(value, supplied.get(action_id, -1000000000.0))

        unique = {}
        for position, action in enumerate(actions):
            action_id = action.get("actionId")
            if action_id not in unique:
                unique[action_id] = (
                    action,
                    supplied.get(action_id, -100000.0),
                    position,
                )
        ordered = sorted(unique.values(), key=lambda row: (-row[1], row[2]))
        candidates = [(action, score) for action, score, _ in ordered[:3]]
        return choose_action(
            candidates[0][0],
            summary=summary,
            scored=candidates,
        )

    def _card_value(self, ctx, card):
        f = parse_card_features(card)
        if f.is_curse_or_status or f.unplayable:
            return -35.0

        deck = ctx.master_deck or ()
        size = len(deck)
        name = _text(card)
        value = (
            0.66 * f.total_damage
            + 0.82 * f.block
            + 3.2 * f.draw
            + 4.2 * f.energy_gain
            + 2.0 * f.star_gain
            + 2.3 * f.apply_weak
            + 1.6 * f.apply_vulnerable
            + 3.0 * f.gain_strength
            + 4.0 * f.gain_dexterity
            + 12.0 * f.gain_focus
            + 1.4 * f.heal
            - 2.1 * max(0, f.energy_cost)
            - 1.5 * max(0, f.star_cost)
        )
        if f.is_aoe:
            value += 4.0
        if f.upgraded:
            value += 1.8
        if f.card_type.lower() == "power":
            value += 3.5
        if _has(
            name,
            "frost",
            "冰霜",
            "cold snap",
            "coolheaded",
            "glacier",
            "寒流",
            "冷静头脑",
            "冰川",
        ):
            value += 7.0
        if _has(name, "lightning", "闪电", "ball lightning", "球状闪电"):
            value += 3.5
        if _has(name, "focus", "集中", "defragment", "碎片整理"):
            value += 7.0
        if _has(name, "capacitor", "扩容"):
            value += 5.0 if size >= 15 else 2.0
        if _has(name, "electrodynamics", "电动力学", "echo form", "回响形态"):
            value += 10.0
        if _has(name, "biased cognition", "偏差认知", "seek", "搜寻"):
            value += 8.0
        if _has(name, "claw", "爪击"):
            copies = sum(_has(_text(c), "claw", "爪击") for c in deck)
            value += min(7.0, copies * 2.0) - (2.5 if copies == 0 else 0)
        if _has(name, "strike", "打击", "defend", "防御"):
            value -= 5.0
        if f.energy_cost >= 3 and ctx.max_energy <= 3:
            value -= 2.5
        return value

    def _orb_state(self, observation, ctx):
        player = observation.get("player") or {}
        focus = 0.0
        powers = player.get("powers") or []
        if isinstance(powers, dict):
            powers = [{"id": key, "amount": value} for key, value in powers.items()]
        for power in powers:
            if isinstance(power, dict) and _has(_text(power), "focus", "集中"):
                focus += _number(
                    power.get("amount", power.get("stacks", power.get("value", 0)))
                )

        orbs = ctx.orbs or ()
        passive_damage = 0.0
        passive_block = 0.0
        for orb in orbs:
            text = _text(orb)
            if _has(text, "lightning", "闪电"):
                passive_damage += max(0.0, 3.0 + focus)
            elif _has(text, "frost", "冰霜"):
                passive_block += max(0.0, 2.0 + focus)

        slots = _number(
            player.get("maxOrbSlots", player.get("orbSlots", max(3, len(orbs)))),
            max(3, len(orbs)),
        )
        return focus, passive_damage, passive_block, slots

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        incoming = total_incoming_damage(ctx.living_enemies)
        focus, passive_damage, passive_block, slots = self._orb_state(observation, ctx)
        danger = max(0.0, incoming - ctx.block - passive_block)
        urgent = danger >= max(8.0, ctx.hp * 0.22)
        enemies = list(ctx.hittable_enemies or ())
        all_hp = sum(effective_hp(enemy) for enemy in enemies)
        ranked = []

        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            score = -1000.0

            if kind == "play_card":
                card = card_for_action(ctx, action)
                target = target_enemy_for_action(ctx, action)
                f = parse_card_features(card)
                text = _text(card)
                damage = max(0.0, f.total_damage)
                if f.is_aoe:
                    useful_damage = sum(
                        min(damage, effective_hp(enemy)) for enemy in enemies
                    )
                    prevented = sum(
                        enemy_incoming_damage(enemy)
                        for enemy in enemies
                        if damage >= effective_hp(enemy)
                    )
                    kills = sum(damage >= effective_hp(enemy) for enemy in enemies)
                elif target:
                    useful_damage = min(damage, effective_hp(target))
                    kills = int(damage >= effective_hp(target) and damage > 0)
                    prevented = enemy_incoming_damage(target) if kills else 0
                else:
                    useful_damage = min(damage, all_hp)
                    kills = 0
                    prevented = 0

                remaining_danger = max(0.0, danger - prevented)
                useful_block = min(max(0.0, f.block), remaining_danger)
                score = (
                    useful_damage * 1.15
                    + useful_block * (1.65 if urgent else 1.15)
                    + min(prevented, danger) * 1.5
                    + kills * 14.0
                    + f.heal * (2.5 if ctx.hp_ratio < 0.6 else 1.4)
                    + f.draw * (4.2 if ctx.energy > f.energy_cost else 1.5)
                    + f.energy_gain * 5.8
                    + f.star_gain * 2.0
                    + f.apply_weak * (3.0 if incoming > 0 else 0.8)
                    + f.apply_vulnerable * 1.8
                    + f.gain_focus * (7.0 + 3.0 * len(ctx.orbs or ()))
                    + f.gain_dexterity * 3.0
                    + f.gain_strength * 2.3
                    - max(0, f.energy_cost) * 1.6
                    - max(0, f.star_cost)
                )
                if f.energy_cost == 0:
                    score += 1.0
                if f.is_curse_or_status or f.unplayable:
                    score -= 80.0
                if f.card_type.lower() == "power":
                    score += 4.0 if ctx.turn <= 3 else 1.0
                    if all_hp <= passive_damage + 10:
                        score -= 8.0

                frost = _has(
                    text,
                    "frost",
                    "冰霜",
                    "cold snap",
                    "coolheaded",
                    "glacier",
                    "寒流",
                    "冷静头脑",
                    "冰川",
                )
                lightning = _has(text, "lightning", "闪电", "zap", "电击")
                channel = (
                    frost
                    or lightning
                    or _has(
                        text, "channel", "生成", "darkness", "暗黑", "fusion", "聚变"
                    )
                )
                if frost:
                    score += 4.0 + max(0.0, 2.0 + focus)
                    score += min(remaining_danger, max(0.0, 2.0 + focus))
                if lightning:
                    score += 3.5 + max(0.0, 3.0 + focus) * 0.8
                if _has(text, "focus", "集中", "defragment", "碎片整理"):
                    score += 4.0 + 2.0 * len(ctx.orbs or ())
                if _has(text, "capacitor", "扩容"):
                    score += 4.0 if len(ctx.orbs or ()) >= slots - 1 else 0.0
                if channel and ctx.orbs and len(ctx.orbs) >= slots:
                    oldest = _text(ctx.orbs[0])
                    if _has(oldest, "frost", "冰霜"):
                        score += min(remaining_danger, max(0.0, 5.0 + focus)) * 1.2
                        if not frost and ctx.turn <= 2:
                            score -= 2.5
                    elif _has(oldest, "lightning", "闪电"):
                        score += min(all_hp, max(0.0, 8.0 + focus)) * 0.75
                    elif _has(oldest, "plasma", "等离子"):
                        score += 5.0 if ctx.hand else 0.0
                if _has(text, "dualcast", "双重释放") and ctx.orbs:
                    oldest = _text(ctx.orbs[0])
                    if _has(oldest, "lightning", "闪电"):
                        score += min(all_hp, 2 * max(0.0, 8.0 + focus))
                    elif _has(oldest, "frost", "冰霜"):
                        score += min(danger, 2 * max(0.0, 5.0 + focus)) * 1.4
                        if danger == 0:
                            score -= 7.0
                if f.is_x_cost and ctx.energy <= 0:
                    score -= 15.0
                if target and damage > 0 and not kills:
                    score += 2.0 / max(1.0, effective_hp(target))
                if all_hp > 0 and passive_damage >= all_hp and danger == 0:
                    score -= 10.0

            elif kind == "use_potion":
                params = action.get("params") or {}
                potion = self._potion(ctx, params)
                effect = parse_effect_text(_text(potion))
                target = target_enemy_for_action(ctx, action)
                effective_damage = (
                    min(effect.damage, effective_hp(target))
                    if target
                    else min(effect.damage, all_hp)
                )
                score = (
                    effective_damage
                    + min(effect.block, danger) * 1.7
                    + min(effect.heal, max(0, ctx.max_hp - ctx.hp)) * 2.0
                    - 13.0
                )
                if effect.aoe:
                    score += (
                        sum(
                            min(effect.damage, effective_hp(enemy)) for enemy in enemies
                        )
                        * 0.6
                    )
                if target and effect.damage >= effective_hp(target) > 0:
                    score += 16.0 + min(danger, enemy_incoming_damage(target))
                if urgent:
                    score += 7.0
                if effect.energy_gain and ctx.hand:
                    score += effect.energy_gain * 4.0
                if effect.draw and ctx.energy > 0:
                    score += effect.draw * 3.0
                if _has(_text(potion), "focus", "集中"):
                    score += len(ctx.orbs or ()) * 4.0
                if not ctx.open_potion_slots:
                    score += 3.0

            elif kind == "end_turn":
                score = -4.0 if danger == 0 else -12.0 - danger
                if enemies and passive_damage >= all_hp and danger == 0:
                    score = 35.0
            ranked.append((action, score))

        return self._pick(
            observation,
            ranked,
            "优先斩杀与减伤，结合冰霜被动、集中和充能球顺序分配能量",
        )

    def _potion(self, ctx, params):
        for key in ("potionSlot", "slot", "potionIndex", "slotIndex"):
            if key in params:
                slot = params[key]
                for position, potion in enumerate(ctx.potions or ()):
                    if isinstance(potion, dict) and (
                        potion.get("slot", potion.get("slotIndex", position)) == slot
                    ):
                        return potion
        identity = params.get("potionId", params.get("id"))
        if identity is not None:
            for potion in ctx.potions or ():
                if isinstance(potion, dict) and potion.get("id") == identity:
                    return potion
        return params

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        threshold = 5.5 + max(0, len(ctx.master_deck or ()) - 15) * 0.45
        ranked = []
        for action in observation.get("legalActions") or []:
            if action.get("kind") == "card_take":
                score = self._card_value(ctx, card_for_action(ctx, action)) - threshold
            elif action.get("kind") == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                score = 0.0 if _has(alternative, "skip", "跳过") else -1.0
            else:
                score = -100.0
            ranked.append((action, score))

        decision = self._pick(
            observation, ranked, "优先补充冰霜、集中和高效抽牌，低收益卡牌跳过"
        )
        chosen = next(
            (
                a
                for a in observation.get("legalActions") or []
                if a.get("actionId") == decision.action_id
            ),
            None,
        )
        if chosen and chosen.get("kind") == "card_alternative":
            label = (
                str(classify_card_alternative(chosen)).lower()
                + " "
                + _text(chosen.get("params") or {})
            )
            if _has(label, "skip", "跳过"):
                self._skipped_cards.add(self._floor(ctx))
        return decision

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        ranked = []
        for action in observation.get("legalActions") or []:
            kind = action.get("kind")
            params = action.get("params") or {}
            text = _text(params)
            score = -100.0
            if kind == "reward_skip":
                score = 0.0
            elif kind == "reward_take":
                score = 15.0
                if _has(text, "cardreward", "card_reward"):
                    score = -1000.0 if self._floor(ctx) in self._skipped_cards else 12.0
                elif _has(text, "relic"):
                    score = 45.0
                elif _has(text, "gold"):
                    score = 35.0
                elif _has(text, "potion"):
                    score = 22.0 if ctx.open_potion_slots else -3.0
            ranked.append((action, score))
        return self._pick(
            observation, ranked, "领取可用奖励，已跳过的本层卡牌奖励不再重复打开"
        )

    def _screen_key(self, observation, ctx, phase):
        base = (phase, ctx.act_index, ctx.total_floor, ctx.encounter_id)
        if phase == "event":
            return base + (
                _signature(observation.get("event") or {}),
                _signature(
                    [
                        (a.get("kind"), a.get("params"))
                        for a in observation.get("legalActions") or []
                    ]
                ),
            )
        return base

    def _remembered_pick(self, observation, ctx, phase, ranked, summary):
        key = self._screen_key(observation, ctx, phase)
        attempts = self._attempts.setdefault(key, {})
        adjusted = []
        for action, score in ranked:
            signature = _signature((action.get("kind"), action.get("params") or {}))
            adjusted.append((action, score - 10000.0 * attempts.get(signature, 0)))
        decision = self._pick(observation, adjusted, summary)
        for action in observation.get("legalActions") or []:
            if action.get("actionId") == decision.action_id:
                signature = _signature((action.get("kind"), action.get("params") or {}))
                attempts[signature] = attempts.get(signature, 0) + 1
                break
        return decision

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        ranked = []
        for action in observation.get("legalActions") or []:
            params = action.get("params") or {}
            category = str(classify_shop_action(action)).lower()
            entry = str(params.get("entryType") or category).lower()
            cost = max(0.0, _number(params.get("cost")))
            score = -100.0
            if action.get("kind") == "shop_leave":
                score = 0.0
            elif action.get("kind") == "shop_buy" and cost <= ctx.gold:
                if entry == "card":
                    value = self._card_value(ctx, card_for_action(ctx, action))
                    score = value - 8.0 - cost / 16.0
                    score -= max(0, len(ctx.master_deck or ()) - 20) * 0.4
                elif entry in ("card_removal", "remove", "removal"):
                    values = [self._card_value(ctx, card) for card in ctx.master_deck]
                    weakest = min(values, default=0.0)
                    score = 10.0 - cost / 22.0 - min(0.0, weakest) * 0.55
                    if len(ctx.master_deck or ()) <= 8 and weakest > -10:
                        score -= 15.0
                elif entry == "relic":
                    score = 9.0 - cost / 24.0
                    if _has(_text(params), "focus", "集中", "orb", "充能球"):
                        score += 7.0
                elif entry == "potion":
                    score = (
                        5.0 + (5.0 if ctx.hp_ratio < 0.5 else 0.0) - cost / 12.0
                        if ctx.open_potion_slots
                        else -100.0
                    )
            ranked.append((action, score))
        return self._remembered_pick(
            observation,
            ctx,
            "shop",
            ranked,
            "优先移除负担与购买集中、冰霜组件；购买无进展时换选项或离店",
        )

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        healthy = ctx.hp_ratio >= 0.72
        developed = len(ctx.master_deck or ()) >= 14
        weights = {
            "Monster": 2.6 if ctx.total_floor < 7 else 1.4,
            "Elite": 4.0 if healthy and developed else -3.5,
            "RestSite": 5.0 if ctx.hp_ratio < 0.55 else 2.0,
            "Shop": 3.5 if ctx.gold >= 160 else -0.2,
            "Treasure": 5.0,
            "Unknown": 1.8,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        try:
            graph = MapGraph.from_observation(observation)
        except (TypeError, ValueError, KeyError, AttributeError):
            graph = None

        ranked = []
        for action in observation.get("legalActions") or []:
            score = -100.0
            if action.get("kind") == "map_go":
                params = action.get("params") or {}
                node_type = params.get("type", "Unknown")
                score = weights.get(node_type, 1.0)
                if graph is not None:
                    try:
                        col, row = int(params["col"]), int(params["row"])
                        score += 0.28 * graph.best_path_score(col, row, weights)
                        distance = graph.distance_to_next(col, row, "RestSite")
                        if ctx.hp_ratio < 0.5:
                            score += (
                                3.0 / (1.0 + max(0, distance))
                                if distance is not None
                                else -3.0
                            )
                    except (TypeError, ValueError, KeyError, AttributeError):
                        pass
                if node_type == "Elite" and ctx.hp_ratio < 0.45:
                    score -= 15.0
            ranked.append((action, score))
        return self._pick(
            observation, ranked, "结合后续路线与营火距离，血量充足且成型后再挑战精英"
        )

    def _effect_value(self, ctx, text):
        effect = parse_effect_text(text)
        missing = max(0.0, ctx.max_hp - ctx.hp)
        return (
            min(missing, effect.heal) * (1.7 if ctx.hp_ratio < 0.6 else 0.8)
            + effect.max_hp_gain * 1.4
            - effect.max_hp_loss * 1.7
            - effect.hp_loss * (2.8 if ctx.hp_ratio < 0.5 else 1.2)
            + effect.gold_gain * 0.10
            - effect.gold_loss * 0.10
            + effect.upgrade_card * 6.0
            + effect.remove_card * 9.0
            + effect.transform_card * 5.0
            - effect.curse_risk * 14.0
            + effect.obtain_relic * 18.0
            + effect.obtain_potion * (4.0 if ctx.open_potion_slots else 0.0)
            + effect.obtain_card * 1.0
        )

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        ranked = []
        for action in observation.get("legalActions") or []:
            score = -100.0
            if action.get("kind") == "rest_choose":
                params = action.get("params") or {}
                label = str(classify_rest_action(action)).lower() + " " + _text(params)
                score = self._effect_value(ctx, _text(params))
                if _has(label, "heal", "rest", "休息", "睡眠", "治疗"):
                    missing = ctx.max_hp - ctx.hp
                    score = min(missing, ctx.max_hp * 0.3) * (
                        1.6 if ctx.hp_ratio < 0.55 else 0.5
                    )
                elif _has(label, "upgrade", "smith", "锻造", "升级"):
                    score = 10.0 if ctx.hp_ratio >= 0.55 else 5.0
                elif _has(label, "remove", "purge", "移除", "净化"):
                    score = 9.0
            ranked.append((action, score))
        return self._pick(
            observation, ranked, "低血量优先恢复，安全时升级集中、冰霜和核心效率牌"
        )

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        ranked = []
        for action in observation.get("legalActions") or []:
            score = -100.0
            if action.get("kind") == "event_choose":
                params = action.get("params") or {}
                text = _text(params)
                score = self._effect_value(ctx, text)
                if _has(text, "leave", "proceed", "continue", "离开", "继续", "前进"):
                    score += 0.5
                if _has(text, "fight", "combat", "战斗", "挑战"):
                    score += 3.0 if ctx.hp_ratio >= 0.75 else -10.0
            ranked.append((action, score))
        return self._remembered_pick(
            observation,
            ctx,
            "event",
            ranked,
            "权衡事件收益与生命代价，同一选项无进展时切换合法选择",
        )

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        intent = (
            str(classify_selection_intent(scope)).lower()
            + " "
            + str(scope.get("prompt") or "").lower()
        )
        remove = _has(intent, "remove", "purge", "移除", "删除", "净化")
        discard = _has(intent, "discard", "丢弃", "弃置")
        exhaust = _has(intent, "exhaust", "消耗")
        upgrade = _has(intent, "upgrade", "升级")
        transform = _has(intent, "transform", "变化", "转化")
        ranked = []

        for candidate in scope.get("candidates") or []:
            index = candidate.get("index")
            if not isinstance(index, int):
                continue
            card = candidate
            nested = candidate.get("card")
            if isinstance(nested, dict):
                card = nested
            value = self._card_value(ctx, card)

            bundle = candidate.get("cards")
            if isinstance(bundle, (list, tuple)):
                value = sum(self._card_value(ctx, item) for item in bundle)

            f = parse_card_features(card)
            if remove or transform:
                score = -value
                if f.is_curse_or_status:
                    score += 25.0
            elif discard or exhaust:
                score = -value
                if f.is_curse_or_status or f.unplayable:
                    score += 25.0
                if f.energy_cost > ctx.energy:
                    score += 5.0
                if f.ethereal and not f.is_curse_or_status:
                    score -= 2.0
            elif upgrade:
                score = value - (40.0 if f.upgraded else 0.0)
                text = _text(card)
                if _has(text, "focus", "集中", "defragment", "碎片整理"):
                    score += 9.0
                if f.energy_cost >= 2:
                    score += 1.0
            else:
                score = value
                if ctx.in_combat and f.energy_cost > ctx.energy:
                    score -= 4.0
            ranked.append((index, score))

        ranked.sort(key=lambda row: (-row[1], row[0]))
        return make_selection_decision(
            scope,
            [index for index, _ in ranked],
            prefer_cancel=False,
            prefer_min=remove or discard or exhaust or transform,
            summary="按提示选择：移除或弃置低效牌，获取与升级优先集中、冰霜和抽牌",
        )

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return self._pick(
            observation,
            [
                (action, 10.0 if action.get("kind") == "treasure_open" else 0.0)
                for action in observation.get("legalActions") or []
            ],
            "开启宝箱，获取遗物强化后续战斗",
        )

    def decide_act(self, observation: dict) -> AgentDecision:
        return self._pick(
            observation,
            [
                (action, 10.0 if action.get("kind") == "act_proceed" else 0.0)
                for action in observation.get("legalActions") or []
            ],
            "完成当前阶段，继续下一幕",
        )

    def decide_other(self, observation: dict) -> AgentDecision:
        actions = observation.get("legalActions") or []
        kinds = {action.get("kind") for action in actions}
        # Handle ordinary awaiting="none" screens using their actual legal actions.
        for kind, handler in (
            ("play_card", self.decide_combat),
            ("end_turn", self.decide_combat),
            ("card_take", self.decide_card_reward),
            ("card_alternative", self.decide_card_reward),
            ("reward_take", self.decide_reward),
            ("reward_skip", self.decide_reward),
            ("shop_buy", self.decide_shop),
            ("shop_leave", self.decide_shop),
            ("event_choose", self.decide_event),
            ("rest_choose", self.decide_rest),
            ("map_go", self.decide_map),
            ("treasure_open", self.decide_treasure),
            ("act_proceed", self.decide_act),
        ):
            if kind in kinds:
                return handler(observation)
        if "use_potion" in kinds:
            return self.decide_combat(observation)
        return self._pick(
            observation,
            [(action, -float(position)) for position, action in enumerate(actions)],
            "依据当前合法动作继续流程",
        )


ALGORITHMS = {
    "defect_a0_gpt61sol": (
        lambda params: DefectA0GPT61SolBot(),
        {
            "display_name": "故障A0 · GPT-6.1-Sol",
            "family": "Defect-A0",
            "color": "#f59e0b",
            "version": "1.0.0",
            "description": (
                "故障A0：以集中与冰霜构建防御，结合闪电被动、激发顺序、"
                "风险路线规划和奖励防循环策略。"
            ),
        },
    ),
}
