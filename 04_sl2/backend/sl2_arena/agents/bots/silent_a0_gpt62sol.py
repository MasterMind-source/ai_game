"""猎手 A0 · GPT-6.2-Sol

猎手在 A0 以 70 点生命和蛇之戒开局。蛇之戒在首回合额外抽两张牌，
战后没有固有治疗。

战斗中按当前费用安排攻防。用零费中和施加虚弱，用生存者和敏捷提高防御效率，
并按剩余能量和弃牌收益处理生存者的选牌。优先击杀能减少来袭伤害的敌人，
同时评估毒杀、小刀及其联动。药水用于斩杀、避免重伤或争取关键回合。

战斗外优先选择有休息和补给余地的路线，血量与牌组强度充足时才挑战精英。
营火根据生命缺口在治疗和升级间取舍，商店优先移除低效基础牌。
选牌按提示处理弃牌、消耗、移除、变换、升级、取回和选牌包。
"""

from math import isfinite

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_selection_intent,
    classify_shop_action,
    effective_hp,
    enemy_attack_hits,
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
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return number if isfinite(number) else default


def _label(entry):
    return " ".join(
        str(entry.get(field) or "")
        for field in ("id", "name", "title", "description", "renderedDesc")
    ).lower()


def _has(text, *terms):
    return any(term in text for term in terms)


def _neutral_id(card):
    return str(card.get("id") or "").lower().removeprefix("card.")


def _basic(card):
    card_id = _neutral_id(card)
    return card_id in {"strike", "strike_silent", "defend", "defend_silent"}


def _pick(observation, evaluate):
    ranked = []
    seen = set()
    for action in observation.get("legalActions") or ():
        action_id = action["actionId"]
        if action_id in seen:
            continue
        seen.add(action_id)
        score, summary = evaluate(action)
        ranked.append((_number(score, -10000.0), action_id, action, summary))

    if not ranked:
        return safe_fallback_decision(observation, reason="当前没有可评分的行动")

    ranked.sort(key=lambda row: (-row[0], row[1]))
    _, _, action, summary = ranked[0]
    return choose_action(
        action,
        summary=summary,
        scored=[(candidate, score) for score, _, candidate, _ in ranked[:3]],
    )


def _poison_stacks(enemy):
    for power in enemy.get("powers") or ():
        if isinstance(power, dict) and _has(_label(power), "poison", "中毒"):
            return max(0.0, _number(power.get("amount", power.get("stacks"))))
    return 0.0


def _weak_prevention(enemy, weak):
    if not weak:
        return 0.0
    for power in enemy.get("powers") or ():
        if isinstance(power, dict) and _has(_label(power), "weak", "虚弱"):
            if _number(power.get("amount", power.get("stacks")), 1.0) > 0:
                return 0.0

    incoming = enemy_incoming_damage(enemy)
    hits = max(1, enemy_attack_hits(enemy))
    per_hit = incoming / hits
    return min(incoming, max(0.0, (per_hit - int(0.75 * per_hit)) * hits))


def _deck_profile(ctx):
    poison = shivs = attacks = defense = 0
    for card in ctx.master_deck:
        features = parse_card_features(card)
        text = _label(card)
        poison += bool(features.apply_poison)
        shivs += _has(text, "shiv", "小刀", "飞刀")
        attacks += features.card_type.lower() == "attack" and not _basic(card)
        defense += bool(features.block >= 7 or features.gain_dexterity)
    return poison, shivs, attacks, defense


def _card_value(ctx, card, profile):
    features = parse_card_features(card)
    if features.is_curse_or_status or features.unplayable:
        return -15.0
    if _basic(card):
        return -8.0

    poison, shivs, attacks, defense = profile
    text = _label(card)
    cost = max(0.0, features.energy_cost)
    early = ctx.act_index <= 1
    value = -3.5 - 2.1 * cost
    value += min(26, features.total_damage) * (0.66 if early else 0.50)
    value += min(20, features.block) * (0.80 if defense < 4 else 0.64)
    value += min(12, features.heal) * 0.85
    value += min(4, features.draw) * 2.6 + min(3, features.energy_gain) * 3.2
    value += min(5, features.apply_weak) * 1.4
    value += min(4, features.apply_vulnerable) * (1.2 if attacks >= 3 else 0.8)
    value += min(10, features.apply_poison) * (2.0 + min(4, poison) * 0.32)
    value += min(5, features.gain_dexterity) * 4.0
    value += min(5, features.gain_strength) * (3.0 if shivs else 2.0)

    if features.is_aoe:
        value += 3.5
    if features.upgraded:
        value += 1.8
    if features.ethereal:
        value -= 0.7
    if features.is_x_cost:
        value -= 1.2
    if _has(text, "shiv", "小刀", "飞刀"):
        if _has(text, "create", "add", "生成", "加入", "获得"):
            value += 4.5 + min(4, shivs) * 0.9
        else:
            value += min(5, shivs) * 2.0 - 3.0
    if _has(text, "double the poison", "triple the poison", "中毒翻倍", "中毒层数翻倍"):
        value += min(5, poison) * 2.7 - 5.0
    if _has(text, "discard", "弃置", "弃牌"):
        if _has(text, "whenever", "when you discard", "每当", "被弃置时"):
            value += (
                min(
                    4,
                    sum(
                        _has(_label(other), "discard", "弃置", "弃牌")
                        for other in ctx.master_deck
                    ),
                )
                * 1.5
            )
        elif features.draw == 0:
            value -= 0.8
    return value


def _tactical_damage(enemies, damage, poison):
    score = 0.0
    prevented = 0.0
    kills = 0
    for enemy in enemies:
        hp = max(0.0, _number(enemy.get("hp")))
        durability = effective_hp(enemy)
        existing_poison = _poison_stacks(enemy)
        if hp <= 0 or existing_poison >= hp:
            continue

        remaining_hp = hp - max(0.0, damage - max(0.0, durability - hp))
        direct_kill = damage >= durability
        poison_kill = poison > 0 and existing_poison + poison >= remaining_hp
        if direct_kill or poison_kill:
            kills += 1
            prevented += enemy_incoming_damage(enemy) * (1.0 if direct_kill else 0.85)
            score += 5.5 if direct_kill else 4.5
        score += min(damage, durability) * 0.61
        score += min(poison, max(0.0, remaining_hp - existing_poison)) * 1.75
    return score, prevented, kills


def _potion_data(ctx, action):
    params = action.get("params") or {}
    slot = params.get("slot")
    if slot is None:
        return params
    return next(
        (
            potion
            for potion in ctx.potions
            if potion.get("slot") == slot and not potion.get("empty")
        ),
        params,
    )


def _potion_value(ctx, potion):
    text = _label(potion)
    effects = parse_effect_text(text)
    features = parse_card_features(text)
    value = 3.0 + min(25, effects.damage) * 0.24
    value += min(25, effects.block) * 0.25 + min(30, effects.heal) * 0.30
    value += min(4, effects.draw) + min(4, effects.energy_gain) * 1.6
    value += min(10, features.apply_poison) * 0.55
    if ctx.hp_ratio < 0.5 and (effects.heal or effects.block):
        value += 2.0
    return value


class SilentA0Bot(BaseArenaBot):
    def __init__(self):
        super().__init__()
        self.on_run_start("")

    def on_run_start(self, seed: str) -> None:
        self._opened_card_rewards = set()
        self._skipped_card_rewards = set()
        self._attempted_choices = {}

    def _guard_screen(self, ctx, scope, evaluate, advances):
        observation = ctx.observation
        tries = self._attempted_choices.setdefault(scope, {})
        sequence = observation.get("decisionSeq")

        def key(action):
            return action.get("handle") or (
                action["kind"],
                repr(sorted((action.get("params") or {}).items())),
            )

        def guarded(action):
            score, summary = evaluate(action)
            attempt = key(action)
            if attempt in tries and (sequence is None or tries[attempt] != sequence):
                return score - 1000.0, "优先改选当前界面的其他行动"
            return score, summary

        decision = _pick(observation, guarded)
        for action in observation.get("legalActions") or ():
            if action["actionId"] == decision.action_id and not advances(action):
                tries.setdefault(key(action), sequence)
                break
        return decision

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        enemies = tuple(
            enemy
            for enemy in ctx.living_enemies
            if _poison_stacks(enemy) < _number(enemy.get("hp"))
        )
        incoming = total_incoming_damage(enemies)
        exposed = max(0.0, incoming - ctx.block)
        defense_weight = 1.65 if ctx.hp_ratio <= 0.45 else 1.20
        urgency = 3.4 if exposed >= ctx.hp and exposed > 0 else defense_weight
        long_fight = any(effective_hp(enemy) >= 32 for enemy in enemies)
        hand_size = len(ctx.hand)
        best_play_safety = 0.0
        results = {}

        for action in observation.get("legalActions") or ():
            if action["kind"] != "play_card":
                continue
            card = card_for_action(ctx, action)
            features = parse_card_features(card)
            target = target_enemy_for_action(ctx, action)
            victims = (
                ctx.hittable_enemies if features.is_aoe else (target,) if target else ()
            )
            damage_value, prevented, kills = _tactical_damage(
                victims, features.total_damage, features.apply_poison
            )
            weak_saved = 0.0
            if target and not kills:
                weak_saved = _weak_prevention(target, features.apply_weak)
            elif features.is_aoe and not kills:
                weak_saved = sum(
                    _weak_prevention(enemy, features.apply_weak) for enemy in victims
                )

            safety = min(exposed, prevented + weak_saved + features.block)
            best_play_safety = max(best_play_safety, safety)
            cost = ctx.energy if features.is_x_cost else max(0.0, features.energy_cost)
            energy_left = max(0.0, ctx.energy - cost + features.energy_gain)
            block_left = min(features.block, max(0.0, exposed - prevented - weak_saved))
            score = damage_value + safety * urgency - cost * 1.65
            score += min(features.heal, max(0, ctx.max_hp - ctx.hp)) * 1.7
            score += min(3, features.draw) * (2.2 if energy_left > 0 else 0.35)
            score += min(3, features.energy_gain) * (2.8 if hand_size > 1 else 0.6)
            score += min(3, features.star_gain) * 0.5
            score += min(3, features.gain_dexterity) * (4.5 if long_fight else 1.6)
            score += min(3, features.gain_strength) * (3.2 if long_fight else 1.3)
            if features.apply_weak and not kills:
                score += min(3, features.apply_weak) * (1.2 if long_fight else 0.3)
            if features.apply_vulnerable and not kills:
                score += min(3, features.apply_vulnerable) * (
                    1.2 if energy_left else 0.6
                )

            text = _label(card)
            makes_shivs = _has(text, "shiv", "小刀", "飞刀") and _has(
                text, "create", "add", "生成", "加入", "获得"
            )
            if makes_shivs:
                score += 5.0
            if features.triggers_selection and _has(text, "discard", "弃置", "弃牌"):
                score -= 1.1 if energy_left > 0 and hand_size > 2 else 0.2
                if any(
                    _has(_label(other), "reflex", "tactician", "被弃置时")
                    for other in ctx.hand
                ):
                    score += 2.0
            if features.exhausts and cost > 0 and safety == 0 and not kills:
                score -= 0.8

            if kills and kills == len(enemies):
                score += 32.0
                summary = "完成本场斩杀"
            elif kills:
                summary = "击杀目标，减少敌方行动"
            elif block_left > 0:
                summary = "补足当前回合的有效格挡"
            elif weak_saved > 0:
                summary = "施加虚弱，降低来袭伤害"
            elif features.apply_poison:
                summary = "叠加中毒，建立持续伤害"
            elif makes_shivs:
                summary = "生成零费小刀，保留出牌能量"
            elif features.draw and energy_left > 0:
                summary = "利用剩余能量转化抽牌收益"
            elif features.gain_dexterity or features.gain_strength:
                summary = "提前建立后续回合的能力收益"
            else:
                summary = "按当前费用兑现出牌收益"
            results[action["actionId"]] = (score, summary)

        def evaluate(action):
            kind = action["kind"]
            if kind == "play_card":
                return results[action["actionId"]]
            if kind == "end_turn":
                return 0.0, "结束回合，保留低收益资源"
            if kind == "use_potion":
                potion = _potion_data(ctx, action)
                text = _label(potion)
                effects = parse_effect_text(text)
                features = parse_card_features(text)
                target = target_enemy_for_action(ctx, action)
                victims = (
                    ctx.hittable_enemies if effects.aoe else (target,) if target else ()
                )
                damage = max(effects.damage, features.total_damage)
                value, prevented, kills = _tactical_damage(
                    victims, damage, features.apply_poison
                )
                weak_saved = (
                    _weak_prevention(target, features.apply_weak)
                    if target and not kills
                    else 0
                )
                safety = min(exposed, effects.block + prevented + weak_saved)
                healing = min(effects.heal, max(0, ctx.max_hp - ctx.hp))
                score = value * 0.72 + safety * urgency * 0.9 + healing * 1.5 - 12.0
                score += min(3, effects.draw) * (1.8 if ctx.energy else 0.3)
                score += min(3, effects.energy_gain) * (2.0 if hand_size else 0.0)
                if long_fight:
                    score += (
                        min(4, features.gain_dexterity + features.gain_strength) * 2.5
                    )
                if not ctx.open_potion_slots:
                    score += 2.0
                if kills and kills == len(enemies):
                    return score + 55.0, "用药水立即结束战斗"
                if exposed >= ctx.hp and (safety or healing):
                    if (
                        exposed - safety < ctx.hp + healing
                        and exposed - best_play_safety >= ctx.hp
                    ):
                        return score + 70.0, "用药水化解当前致命伤害"
                    score += 8.0
                return score, "用药水减少失血或争取关键输出"
            if kind == "drop_potion":
                return -35.0, "腾出药水槽位"
            return self._progress(action)

        return _pick(observation, evaluate)

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        floor = (ctx.act_index, ctx.total_floor)
        profile = _deck_profile(ctx)
        threshold = 3.2 + max(0, len(ctx.master_deck) - 17) * 0.18
        threshold += 1.0 if ctx.act_index > 1 else 0.0

        def evaluate(action):
            if action["kind"] == "card_take":
                card = card_for_action(ctx, action)
                return _card_value(
                    ctx, card, profile
                ) - threshold, "选取能改善牌组攻防或联动的牌"
            if action["kind"] == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                text = _label(action.get("params") or {})
                if _has(
                    alternative + " " + text, "bowl", "max_hp", "max hp", "生命上限"
                ):
                    return 2.0, "领取生命上限，保持牌组精简"
                return 0.0, "跳过收益不足的卡牌奖励"
            return self._progress(action)

        decision = _pick(observation, evaluate)
        if floor in self._opened_card_rewards:
            for action in observation.get("legalActions") or ():
                if (
                    action["actionId"] == decision.action_id
                    and action["kind"] == "card_alternative"
                ):
                    self._skipped_card_rewards.add(floor)
                    break
        return decision

    @staticmethod
    def _reward_type(action):
        params = action.get("params") or {}
        return (
            str(classify_reward_action(action)).lower()
            + " "
            + str(params.get("type") or "").lower()
        )

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        floor = (ctx.act_index, ctx.total_floor)
        potion_rewards = [
            _potion_value(ctx, action.get("params") or {})
            for action in observation.get("legalActions") or ()
            if action["kind"] == "reward_take" and "potion" in self._reward_type(action)
        ]

        def evaluate(action):
            kind = action["kind"]
            if kind == "reward_skip":
                return 0.0, "离开奖励界面"
            if kind == "drop_potion":
                value = _potion_value(ctx, _potion_data(ctx, action))
                if (
                    not ctx.open_potion_slots
                    and max(potion_rewards, default=0.0) > value + 2.0
                ):
                    return 2.0, "替换收益较低的药水"
                return -20.0, "腾出药水槽位"
            if kind != "reward_take":
                return self._progress(action)
            reward_type = self._reward_type(action)
            if "card" in reward_type:
                if floor in self._skipped_card_rewards:
                    return -1000.0, "本层卡牌奖励已跳过"
                return 7.0, "查看本层卡牌奖励"
            if "gold" in reward_type:
                return 15.0, "领取金币，为商店补强储备资源"
            if "relic" in reward_type:
                return 20.0, "领取遗物，获得持续收益"
            if "potion" in reward_type:
                if ctx.open_potion_slots:
                    return 9.0, "补充可用药水"
                return -10.0, "药水槽已满"
            return 5.0, "领取可用奖励"

        decision = _pick(observation, evaluate)
        for action in observation.get("legalActions") or ():
            if (
                action["actionId"] == decision.action_id
                and action["kind"] == "reward_take"
            ):
                if "card" in self._reward_type(action):
                    self._opened_card_rewards.add(floor)
                break
        return decision

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        _, _, attacks, defense = _deck_profile(ctx)
        ready = ctx.hp_ratio >= 0.76 and (attacks >= 3 or defense >= 3)
        weights = {
            "Monster": 1.8 if ctx.act_index <= 1 else 0.7,
            "Elite": 3.3 if ready else -5.5 if ctx.hp_ratio < 0.52 else -2.5,
            "RestSite": 2.1 + (1.0 - ctx.hp_ratio) * 6.5,
            "Shop": 3.6 if ctx.gold >= 150 else 1.6 if ctx.gold >= 75 else -0.8,
            "Treasure": 3.5,
            "Unknown": 1.9 if ctx.hp_ratio < 0.60 or ctx.act_index > 1 else 1.1,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

        def evaluate(action):
            if action["kind"] != "map_go":
                return self._progress(action)
            params = action.get("params") or {}
            col, row = params.get("col"), params.get("row")
            node_type = params.get("type")
            score = weights.get(node_type, 0.0)
            if isinstance(col, int) and isinstance(row, int):
                future = _number(graph.best_path_score(col, row, weights))
                score += max(-12.0, min(12.0, future)) * 0.5
                rest = graph.distance_to_next(col, row, "RestSite")
                if rest is not None and ctx.hp_ratio < 0.65:
                    score += 3.0 / (1.0 + max(0, rest))
            if node_type == "Elite":
                summary = "血量和牌组支持从这条路线挑战精英"
                if not ready:
                    summary = "选择后续补给条件更好的可达精英路线"
            elif node_type == "RestSite":
                summary = "前往营火恢复生命或强化核心牌"
            elif node_type == "Shop":
                summary = "利用商店补强牌组或移除基础牌"
            elif node_type in ("Boss", "SecondBoss"):
                summary = "前往首领房间"
            else:
                summary = "选择后续战斗压力和补给条件更合适的路线"
            return score, summary

        return _pick(observation, evaluate)

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        profile = _deck_profile(ctx)

        def leaves(action):
            return (
                action["kind"] == "shop_leave"
                or classify_shop_action(action) == "leave"
            )

        def evaluate(action):
            if leaves(action):
                return 0.0, "离开商店，保留金币"
            if action["kind"] != "shop_buy":
                return self._progress(action)
            params = action.get("params") or {}
            entry = str(params.get("entryType") or classify_shop_action(action)).lower()
            cost = max(0.0, _number(params.get("cost")))
            if cost > ctx.gold:
                return -100.0, "保留金币"
            price_penalty = cost / (19.0 if ctx.gold < 170 else 25.0)
            if entry == "card_removal":
                has_removal = any(
                    _basic(card) or parse_card_features(card).is_curse_or_status
                    for card in ctx.master_deck
                )
                return (
                    11.0 if has_removal else 1.0
                ) - price_penalty, "移除诅咒或低效基础牌"
            if entry == "card":
                card = card_for_action(ctx, action)
                return _card_value(
                    ctx, card, profile
                ) - 4.0 - price_penalty, "购买能改善牌组的关键牌"
            if entry == "relic":
                text = _label(params)
                fit = (
                    2.0
                    if _has(text, "draw", "dexterity", "block", "抽", "敏捷", "格挡")
                    else 0.0
                )
                return 10.0 + fit - price_penalty, "购买可持续提供收益的遗物"
            if entry == "potion":
                if ctx.open_potion_slots:
                    reserve = 2.5 if ctx.hp_ratio < 0.55 else 0.0
                    return _potion_value(
                        ctx, params
                    ) + reserve - price_penalty - 3.5, "购买急需的战斗药水"
                return -20.0, "药水槽已满"
            return -4.0 - price_penalty, "评估商店的其他服务"

        return self._guard_screen(
            ctx, ("shop", ctx.act_index, ctx.total_floor), evaluate, leaves
        )

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        missing = max(0, ctx.max_hp - ctx.hp)
        profile = _deck_profile(ctx)
        upgrade_value = max(
            (
                _card_value(ctx, card, profile)
                for card in ctx.master_deck
                if not _basic(card) and not parse_card_features(card).upgraded
            ),
            default=0.0,
        )

        def evaluate(action):
            if action["kind"] != "rest_choose":
                return self._progress(action)
            params = action.get("params") or {}
            text = str(classify_rest_action(action)).lower() + " " + _label(params)
            effects = parse_effect_text(text)
            if effects.heal or _has(text, "heal", "rest", "休息", "治疗"):
                restored = min(missing, effects.heal or ctx.max_hp * 0.30)
                score = restored * (0.66 if ctx.hp_ratio <= 0.60 else 0.34)
                return score, "在营火恢复生命，降低后续战斗风险"
            if effects.upgrade_card or _has(text, "smith", "upgrade", "锻造", "升级"):
                return 6.3 + min(
                    3.0, max(0.0, upgrade_value) * 0.22
                ), "在营火升级能反复提供收益的牌"
            if effects.remove_card or _has(text, "remove", "移除"):
                return 7.0, "移除低效牌，提高抽牌质量"
            return 1.0, "选择可用的营火服务"

        return _pick(observation, evaluate)

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        event = ctx.event_data or {}

        def leaves(action):
            if action["kind"] == "act_proceed":
                return True
            params = action.get("params") or {}
            name = " ".join(
                str(params.get(field) or "") for field in ("id", "title")
            ).lower()
            return _has(name, "leave", "proceed", "continue", "离开", "继续", "返回")

        def evaluate(action):
            if action["kind"] != "event_choose":
                return self._progress(action)
            params = action.get("params") or {}
            text = _label(params)
            effects = parse_effect_text(text)
            danger = 1.1 if ctx.hp_ratio < 0.55 else 0.62
            if effects.hp_loss >= ctx.hp and effects.hp_loss:
                return -500.0, "避开会耗尽当前生命的选项"
            score = min(effects.heal, max(0, ctx.max_hp - ctx.hp)) * danger
            score += effects.max_hp_gain * 0.85 + effects.gold_gain * 0.045
            score -= effects.hp_loss * danger + effects.max_hp_loss * 0.95
            score -= effects.gold_loss * (0.075 if ctx.gold < 110 else 0.046)
            score += 8.0 * bool(effects.obtain_relic)
            score += 5.5 * bool(effects.remove_card) + 5.2 * bool(effects.upgrade_card)
            score += 3.2 * bool(effects.transform_card) + 1.2 * bool(
                effects.obtain_card
            )
            score += 2.3 * bool(effects.obtain_potion and ctx.open_potion_slots)
            score -= 8.5 * bool(effects.curse_risk)
            if leaves(action):
                return score + 0.5, "推进事件，保留生命和资源"
            if effects.remove_card or effects.upgrade_card or effects.obtain_relic:
                return score, "换取牌组或遗物的长期收益"
            if effects.heal:
                return score, "利用事件补充当前缺失的生命"
            return score, "按生命、金币与长期收益选择事件选项"

        scope = (
            "event",
            ctx.act_index,
            ctx.total_floor,
            event.get("id") or event.get("title"),
        )
        return self._guard_screen(
            ctx, scope, evaluate, lambda action: action["kind"] == "act_proceed"
        )

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        profile = _deck_profile(ctx)
        screen = str(scope.get("screen") or "").lower()
        intent = (
            str(classify_selection_intent(scope)).lower()
            + " "
            + str(scope.get("prompt") or "").lower()
        )
        discard = _has(intent, "discard", "弃置", "弃牌")
        remove = _has(intent, "remove", "purge", "移除", "删除")
        transform = _has(intent, "transform", "变换", "转化", "变形")
        upgrade = _has(intent, "upgrade", "smith", "升级", "强化")
        exhaust = _has(intent, "exhaust", "消耗", "耗竭")
        retrieve = _has(intent, "retrieve", "return", "取回", "拿回", "加入手牌")
        if retrieve:
            discard = False

        sources = (*ctx.hand, *ctx.master_deck, *ctx.discard_pile, *ctx.exhaust_pile)
        by_instance = {
            card["cardInstanceId"]: card
            for card in sources
            if card.get("cardInstanceId")
        }
        by_id = {}
        for card in sources:
            if card.get("id"):
                by_id.setdefault(card["id"], card)

        exposed = max(0.0, total_incoming_damage(ctx.living_enemies) - ctx.block)

        def value(candidate):
            base = by_instance.get(
                candidate.get("cardInstanceId") or candidate.get("handle")
            )
            if base is None:
                base = by_id.get(candidate.get("id"), {})
            card = {**base, **candidate}
            features = parse_card_features(card)
            score = _card_value(ctx, card, profile)
            text = _label(card)
            if remove or transform:
                if features.is_curse_or_status:
                    return 35.0
                if _basic(card):
                    prefer_defend = profile[3] >= 4 and profile[2] < 2
                    preferred = "defend" if prefer_defend else "strike"
                    return 20.0 + (2.0 if preferred in _neutral_id(card) else 0.0)
                return -score
            if upgrade:
                if features.upgraded or features.is_curse_or_status:
                    return -30.0
                if _basic(card):
                    return -5.0
                return (
                    score + min(4, features.draw) + 1.5 * bool(features.gain_dexterity)
                )
            if discard or exhaust:
                if features.is_curse_or_status or features.unplayable:
                    return 26.0
                if discard and _has(
                    text,
                    "reflex",
                    "tactician",
                    "if this card is discarded",
                    "被弃置时",
                    "弃置此牌时",
                ):
                    return 29.0 if ctx.energy > 0 else 22.0
                if exhaust:
                    return -score + (6.0 if _basic(card) else 0.0)
                if features.energy_cost > ctx.energy and not features.is_x_cost:
                    return 12.0 - 2.0 * bool(features.retains)
                turn_value = (
                    min(features.block, exposed) * 1.4 + features.total_damage * 0.6
                )
                turn_value += features.draw * (2.0 if ctx.energy > 0 else 0.4)
                turn_value += features.apply_poison * 1.5 + features.energy_gain * 2.4
                return 5.0 - turn_value - (1.5 if features.retains else 0.0)
            if retrieve or screen == "ncombatpilecardselectscreen":
                score += min(features.block, exposed) * 0.7
                if features.energy_cost > ctx.energy and not features.is_x_cost:
                    score -= 5.0
            return score

        candidates = scope.get("candidates") or ()
        ranked = []
        for candidate in candidates:
            bundle = (
                candidate.get("cards")
                if screen == "nchooseabundleselectionscreen"
                else None
            )
            score = (
                sum(value(card) for card in bundle if isinstance(card, dict))
                if bundle
                else value(candidate)
            )
            ranked.append((score, candidate["index"]))
        ranked.sort(key=lambda row: (-row[0], row[1]))

        if discard:
            summary = "弃置本回合价值最低或能触发收益的牌"
        elif remove or transform:
            summary = "优先处理诅咒和低效基础牌"
        elif upgrade:
            summary = "升级能反复提供攻防收益的牌"
        elif exhaust:
            summary = "消耗本场战斗中作用较低的牌"
        elif retrieve or screen == "ncombatpilecardselectscreen":
            summary = "取回当前费用下更有帮助的牌"
        elif screen == "nchooseabundleselectionscreen":
            summary = "选择与当前牌组配合最好的牌包"
        else:
            summary = "按提示选择攻防与联动收益更高的牌"

        optional_pick = not (discard or exhaust or remove or transform or upgrade)
        prefer_cancel = bool(
            optional_pick and scope.get("cancelable") and ranked and ranked[0][0] < 0
        )
        return make_selection_decision(
            scope,
            (index for _, index in ranked),
            prefer_cancel=prefer_cancel,
            prefer_min=True,
            summary="取消本次低收益选牌" if prefer_cancel else summary,
        )

    @staticmethod
    def _progress(action):
        kind = action["kind"]
        if kind == "treasure_open":
            return 12.0, "打开宝箱，领取遗物"
        if kind == "act_proceed":
            return 10.0, "推进到下一阶段"
        if kind in {"reward_skip", "shop_leave"}:
            return 0.0, "离开当前界面"
        if kind == "drop_potion":
            return -35.0, "腾出药水槽位"
        return -10.0, "选择当前可用行动"

    def decide_treasure(self, observation: dict) -> AgentDecision:
        return _pick(observation, self._progress)

    def decide_act(self, observation: dict) -> AgentDecision:
        return _pick(observation, self._progress)

    def decide_other(self, observation: dict) -> AgentDecision:
        return _pick(observation, self._progress)


ALGORITHMS = {
    "silent_a0_gpt62sol": (
        lambda params: SilentA0Bot(),
        {
            "display_name": "猎手A0 · GPT-6.2-Sol",
            "family": "Silent-A0",
            "color": "#fb923c",
            "version": "1.0.0",
            "description": "以虚弱、敏捷和高效格挡保护生命，通过中毒与小刀联动建立输出。",
        },
    ),
}
