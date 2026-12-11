from math import isfinite

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    choose_action,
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


class RegentA0Bot(BaseArenaBot):
    """储君 A0，初始遗物 Divine Right 提供开局星力。

    战斗中分别管理能量和星力，短战优先斩杀与格挡，长战投资锻造和君王之剑。
    药水用于防止重伤、完成斩杀或提高关键战斗的胜算。
    战斗外根据血量与牌组强度选择精英，低血休息，优先移除诅咒和低效基础牌。
    选择界面按提示区分移除、弃置、消耗、升级和获取，并遵守候选与数量限制。
    """

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._pending_card_reward = None
        self._shop_screen = None
        self._shop_attempts = set()
        self._event_screen = None
        self._event_attempts = set()

    @staticmethod
    def _floor_key(observation):
        return observation.get("actIndex", 0), observation.get("totalFloor", 0)

    @staticmethod
    def _params(action):
        return action.get("params") or {}

    @staticmethod
    def _text(record):
        return " ".join(
            str(record.get(field) or "")
            for field in ("id", "name", "title", "renderedDesc", "description")
        )

    @staticmethod
    def _number(value, default=0.0):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        return number if isfinite(number) else default

    def _ranked_choice(self, observation, score_action):
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation, "当前没有可选动作")

        ranked = []
        seen_ids = set()
        for action in actions:
            action_id = action["actionId"]
            if action_id in seen_ids:
                continue
            seen_ids.add(action_id)
            score, summary = score_action(action)
            ranked.append((action, self._number(score, -1e6), summary))
        ranked.sort(key=lambda row: (-row[1], row[0]["actionId"]))
        chosen, _, summary = ranked[0]
        return choose_action(
            chosen,
            summary=summary,
            scored=[(action, score) for action, score, _ in ranked[:3]],
        )

    def _chosen_action(self, observation, decision):
        return next(
            (
                action
                for action in observation.get("legalActions") or []
                if action["actionId"] == decision.action_id
            ),
            None,
        )

    def _card_value(self, card, act_index):
        features = parse_card_features(card)
        text = self._text(card).lower().replace("_", " ")
        value = (
            features.total_damage * (0.66 if act_index <= 1 else 0.47)
            + features.block * 0.58
            + features.heal * 0.8
            + features.draw * 2.0
            + features.energy_gain * 2.6
            + features.star_gain * 1.5
            + features.apply_vulnerable * 1.6
            + features.apply_weak * 1.4
            + features.apply_poison * 1.2
            + features.gain_strength * 2.0
            + features.gain_dexterity * 2.0
            - max(0, features.energy_cost) * 2.0
            - max(0, features.star_cost) * 1.05
        )
        if features.is_aoe:
            value += 2.5
        if any(word in text for word in ("forge", "锻造", "鍛造")):
            value += 4.0
        if any(word in text for word in ("sovereign blade", "君王之剑", "君王之劍")):
            value += 2.5
        if features.is_curse_or_status or features.unplayable:
            value -= 12.0
        return value

    def decide_selection(self, observation, scope):
        ctx = extract_context(observation)
        intent = " ".join(
            (
                str(classify_selection_intent(scope)),
                str(scope.get("prompt") or ""),
            )
        ).lower()

        def selection_score(candidate):
            value = self._card_value(candidate, ctx.act_index)
            candidate_id = str(candidate.get("id") or "").lower()
            features = parse_card_features(candidate)
            if any(word in intent for word in ("remove", "transform", "移除", "转化")):
                value = -value
                if candidate_id.startswith(("strike", "defend")):
                    value += 5.0
                if features.is_curse_or_status:
                    value += 15.0
                return value
            if any(word in intent for word in ("discard", "exhaust", "弃置", "消耗")):
                return -value + (10.0 if features.is_curse_or_status else 0.0)
            if any(word in intent for word in ("upgrade", "升级")):
                return value + (3.0 if features.card_type.lower() == "power" else 0.0)
            cards = candidate.get("cards")
            if isinstance(cards, list):
                return sum(
                    self._card_value(card, ctx.act_index)
                    for card in cards
                    if isinstance(card, dict)
                )
            return value

        ranked = sorted(
            (scope.get("candidates") or []),
            key=lambda candidate: (-selection_score(candidate), candidate["index"]),
        )
        return make_selection_decision(
            scope,
            (candidate["index"] for candidate in ranked),
            prefer_min=True,
            summary="按选择提示评估候选，并遵守数量和顺序要求",
        )

    def decide_combat(self, observation):
        ctx = extract_context(observation)
        incoming = total_incoming_damage(ctx.living_enemies)
        exposed = max(0, incoming - ctx.block)
        lethal = ctx.hp > 0 and exposed >= ctx.hp
        missing_hp = max(0, ctx.max_hp - ctx.hp)
        enemy_hp = sum(effective_hp(enemy) for enemy in ctx.living_enemies)
        long_fight = enemy_hp >= 45
        boss_fight = "boss" in str(ctx.room_type).lower()
        elite_fight = "elite" in str(ctx.room_type).lower()
        defense_weight = 2.4 if lethal else 1.25 if ctx.hp_ratio < 0.55 else 0.92
        potions_by_slot = {
            potion["slot"]: potion
            for potion in ctx.potions
            if isinstance(potion, dict) and "slot" in potion and not potion.get("empty")
        }

        def score_action(action):
            kind = action["kind"]
            params = self._params(action)
            if kind == "play_card":
                card = card_for_action(ctx, action) or {}
                target = target_enemy_for_action(ctx, action)
                features = parse_card_features(card)
                text = self._text(card).lower().replace("_", " ")
                if features.is_aoe:
                    targets = ctx.hittable_enemies
                else:
                    targets = (target,) if target is not None else ()
                damage = sum(
                    min(features.total_damage, effective_hp(enemy)) for enemy in targets
                )
                killed = tuple(enemy for enemy in targets if features.can_kill(enemy))
                prevented = min(
                    exposed, sum(enemy_incoming_damage(enemy) for enemy in killed)
                )
                blocked = min(max(0, exposed - prevented), features.block)
                value = 0.82 * damage + defense_weight * (prevented + blocked)
                value += 6.0 * len(killed)
                value += min(missing_hp, features.heal) * 1.25
                value += features.draw * (
                    2.1 if ctx.energy > features.energy_cost else 0.7
                )
                value += features.energy_gain * 2.8
                value += features.star_gain * (1.6 if ctx.stars <= 2 else 0.8)
                if target is not None and not killed:
                    value += features.apply_vulnerable * (2.2 if long_fight else 1.1)
                    value += features.apply_weak * (
                        2.1 if enemy_incoming_damage(target) else 0.7
                    )
                    value += features.apply_poison * (1.7 if long_fight else 0.65)
                scaling_weight = 2.9 if long_fight else 0.85
                value += scaling_weight * (
                    features.gain_strength + features.gain_dexterity
                )
                cost = (
                    ctx.energy if features.is_x_cost else max(0, features.energy_cost)
                )
                value -= cost * (1.2 if ctx.energy <= 2 else 0.85)
                value -= max(0, features.star_cost) * (1.0 if ctx.stars <= 2 else 0.52)
                forge = any(word in text for word in ("forge", "锻造", "鍛造"))
                blade = any(
                    word in text for word in ("sovereign blade", "君王之剑", "君王之劍")
                )
                if forge or (blade and features.total_damage == 0):
                    value += 5.0 if long_fight else 0.8
                if killed and len(killed) == len(ctx.living_enemies):
                    return value + 80.0, "立即结束战斗，避免继续承伤"
                if prevented:
                    return value, "斩杀正在攻击的敌人，减少本回合承伤"
                if blocked:
                    return value, "用格挡抵消本回合可见伤害"
                if forge or blade:
                    return value, "按剩余敌方生命评估锻造与君王之剑的收益"
                if features.star_cost or features.star_gain:
                    return value, "结合当前星力和能量分配本回合资源"
                if killed:
                    return value, "优先击倒当前目标，减少后续威胁"
                return value, "按伤害、抽牌和资源收益安排出牌"

            if kind == "use_potion":
                slot = params.get("slot", params.get("potionSlot"))
                potion = potions_by_slot.get(slot, params)
                effect = parse_effect_text(self._text(potion))
                target = target_enemy_for_action(ctx, action)
                targets = (
                    ctx.hittable_enemies
                    if effect.aoe
                    else ((target,) if target else ())
                )
                killed = tuple(
                    enemy for enemy in targets if effect.damage >= effective_hp(enemy)
                )
                prevented = min(
                    exposed, sum(enemy_incoming_damage(enemy) for enemy in killed)
                )
                blocked = min(max(0, exposed - prevented), effect.block)
                healed = min(missing_hp, effect.heal)
                value = -17.0 + 1.45 * healed + features_for_potion(effect)
                value += (prevented + blocked) * (2.8 if lethal else 0.8)
                value += (
                    sum(min(effect.damage, effective_hp(enemy)) for enemy in targets)
                    * 0.62
                )
                value += 5.0 * len(killed)
                if boss_fight or elite_fight:
                    value += 5.0
                if killed and len(killed) == len(ctx.living_enemies):
                    value += 12.0 if exposed else 3.0
                if lethal and prevented + blocked + healed >= exposed - ctx.hp + 1:
                    return value + 25.0, "用药水化解本回合的致命伤害"
                if killed:
                    return value, "用药水完成斩杀，减少接下来的威胁"
                if healed:
                    return value, "在生命缺口较大时使用治疗药水"
                return value, "衡量药水对当前战斗的即时收益"

            if kind == "end_turn":
                return 0.0, "结束回合，保留暂时收益较低的消耗品"
            if kind == "drop_potion":
                return -100.0, "保留现有药水供后续战斗使用"
            return -50.0, "按当前战斗的合法选项推进"

        def features_for_potion(effect):
            return effect.draw * (2.0 if ctx.energy else 0.5) + effect.energy_gain * 2.8

        return self._ranked_choice(observation, score_action)

    def decide_card_reward(self, observation):
        ctx = extract_context(observation)
        key = self._floor_key(observation)
        threshold = 4.0 + max(0, len(ctx.master_deck) - 13) * 0.22

        def score_action(action):
            kind = action["kind"]
            if kind == "card_take":
                card = card_for_action(ctx, action) or {}
                return self._card_value(
                    card, ctx.act_index
                ), "补足牌组的输出、防御或星力成长"
            if kind == "card_alternative":
                alternative = str(classify_card_alternative(action)).lower()
                if alternative == "skip":
                    return threshold, "跳过收益不足的卡牌，保持牌组精简"
                return threshold - 1.0, "选择当前卡牌奖励提供的替代收益"
            return -50.0, "按当前卡牌奖励的合法选项推进"

        decision = self._ranked_choice(observation, score_action)
        chosen = self._chosen_action(observation, decision)
        if chosen is not None:
            if (
                self._pending_card_reward == key
                and chosen["kind"] == "card_alternative"
                and str(classify_card_alternative(chosen)).lower() == "skip"
            ):
                self._skipped_card_rewards.add(key)
            self._pending_card_reward = None
        return decision

    @staticmethod
    def _is_card_reward(params):
        reward_type = str(params.get("type") or params.get("rewardType") or "").lower()
        return "card" in reward_type

    def decide_reward(self, observation):
        ctx = extract_context(observation)
        key = self._floor_key(observation)

        def score_action(action):
            kind = action["kind"]
            params = self._params(action)
            if kind == "reward_skip":
                return 0.0, "领取有用奖励后离开，避免重复打开已跳过的卡牌奖励"
            if kind != "reward_take":
                return -50.0, "按当前奖励的合法选项推进"
            reward_type = str(
                params.get("type") or params.get("rewardType") or ""
            ).lower()
            if self._is_card_reward(params):
                if key in self._skipped_card_rewards:
                    return -100.0, "本层卡牌奖励已跳过"
                return 13.0, "查看可补强牌组的卡牌奖励"
            if "relic" in reward_type:
                return 35.0, "领取能持续提供收益的遗物"
            if "gold" in reward_type:
                return 18.0 + self._number(
                    params.get("gold")
                ) * 0.05, "领取金币保留商店选择"
            if "potion" in reward_type:
                if ctx.open_potion_slots:
                    return 16.0, "用空药水槽补充战斗资源"
                return -10.0, "药水槽已满，优先处理其他奖励"
            return 5.0, "领取当前可用奖励"

        decision = self._ranked_choice(observation, score_action)
        chosen = self._chosen_action(observation, decision)
        self._pending_card_reward = (
            key
            if chosen is not None
            and chosen["kind"] == "reward_take"
            and self._is_card_reward(self._params(chosen))
            else None
        )
        return decision

    def decide_map(self, observation):
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        attacks = sum(
            parse_card_features(card).card_type.lower() == "attack"
            for card in ctx.master_deck
        )
        ready_for_elite = ctx.hp_ratio >= 0.75 and (
            attacks >= 6
            or any(potion and not potion.get("empty") for potion in ctx.potions)
        )
        weights = {
            "Monster": 1.8 if ctx.hp_ratio >= 0.6 else -0.6,
            "Elite": 3.4 if ready_for_elite else -4.0,
            "RestSite": 3.8 if ctx.hp_ratio < 0.65 else 1.9,
            "Shop": 2.6 if ctx.gold >= 90 else 0.4,
            "Treasure": 3.0,
            "Unknown": 1.3 if ctx.hp_ratio < 0.6 else 0.8,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

        def score_action(action):
            if action["kind"] != "map_go":
                return -50.0, "按当前地图的合法选项推进"
            params = self._params(action)
            col, row = params.get("col"), params.get("row")
            node_type = params.get("type")
            if not isinstance(col, int) or not isinstance(row, int):
                return -20.0, "选择当前可达的地图节点"
            value = graph.best_path_score(col, row, weights)
            value += 0.25 * weights.get(node_type, 0.0)
            if ctx.hp_ratio < 0.65:
                distance = graph.distance_to_next(col, row, "RestSite")
                if distance is not None:
                    value += 2.0 / (1.0 + distance)
            if node_type == "Elite" and ready_for_elite:
                return value, "血量与战斗资源充足，争取精英遗物"
            if node_type == "RestSite":
                return value, "把近期休息或升级机会纳入路线选择"
            return value, "比较可达路线的遗物、商店和生存机会"

        return self._ranked_choice(observation, score_action)

    def _choice_key(self, action):
        params = self._params(action)
        return (
            action["kind"],
            str(params.get("entryType") or ""),
            params.get("index"),
            str(params.get("id") or ""),
            str(action.get("handle") or params.get("title") or action["actionId"]),
        )

    def decide_shop(self, observation):
        ctx = extract_context(observation)
        screen = self._floor_key(observation), ctx.gold
        if self._shop_screen != screen:
            self._shop_screen = screen
            self._shop_attempts.clear()

        def score_action(action):
            kind = action["kind"]
            params = self._params(action)
            if kind == "shop_leave":
                return 0.0, "当前购买收益有限，保留金币并离开商店"
            if kind != "shop_buy":
                return -50.0, "按当前商店的合法选项推进"
            if self._choice_key(action) in self._shop_attempts:
                return -200.0, "改选其他商品或离开商店"
            cost = self._number(params.get("cost"))
            if cost > ctx.gold:
                return -100.0, "金币不足，优先考虑其他选项"
            entry_type = str(params.get("entryType") or "").lower()
            if entry_type == "card_removal":
                curse_present = any(
                    parse_card_features(card).is_curse_or_status
                    for card in ctx.master_deck
                )
                value = 24.0 if curse_present else 14.0
                return value - cost * 0.15, "优先移除诅咒或低效基础牌"
            if entry_type == "relic":
                return 28.0 - cost * 0.16, "用金币换取能持续发挥作用的遗物"
            if entry_type == "card":
                card = card_for_action(ctx, action) or {}
                return (
                    self._card_value(card, ctx.act_index) - 2.0 - cost * 0.11,
                    "购买能明确补强牌组的卡牌",
                )
            if entry_type == "potion" and ctx.open_potion_slots:
                effect = parse_effect_text(self._text(params))
                value = effect.damage * 0.4 + effect.block * 0.5 + effect.heal * 0.7
                return value - cost * 0.13, "用空药水槽补充关键战斗的应急资源"
            return -20.0, "保留金币给收益更高的商品"

        decision = self._ranked_choice(observation, score_action)
        chosen = self._chosen_action(observation, decision)
        if chosen is not None and chosen["kind"] == "shop_buy":
            self._shop_attempts.add(self._choice_key(chosen))
        return decision

    def decide_rest(self, observation):
        ctx = extract_context(observation)

        def score_action(action):
            if action["kind"] != "rest_choose":
                return -50.0, "按当前休息点的合法选项推进"
            params = self._params(action)
            category = str(classify_rest_action(action)).lower()
            text = self._text(params).lower()
            if category in ("rest", "heal") or any(
                word in text for word in ("heal", "rest", "休息", "恢复")
            ):
                return min(
                    24.0, (1.0 - ctx.hp_ratio) * 36.0
                ), "恢复生命，为后续战斗留出余量"
            if category in ("smith", "upgrade") or any(
                word in text for word in ("smith", "upgrade", "升级")
            ):
                return 14.0, "血量允许时升级常用输出、防御或成长牌"
            return 1.0, "选择当前休息点提供的其他收益"

        return self._ranked_choice(observation, score_action)

    def decide_event(self, observation):
        ctx = extract_context(observation)
        event = observation.get("event") or {}
        screen = (
            self._floor_key(observation),
            event.get("id"),
            event.get("title"),
            event.get("description"),
            event.get("finished"),
        )
        if self._event_screen != screen:
            self._event_screen = screen
            self._event_attempts.clear()

        def score_action(action):
            if action["kind"] in ("act_proceed", "reward_skip", "shop_leave"):
                return 0.0, "离开当前事件并继续行程"
            if action["kind"] != "event_choose":
                return -50.0, "按当前事件的合法选项推进"
            if self._choice_key(action) in self._event_attempts:
                return -200.0, "改用可推进事件的其他选项"
            effect = parse_effect_text(self._text(self._params(action)))
            hp_weight = 1.8 if ctx.hp_ratio < 0.6 else 0.95
            value = (
                effect.gold_gain * 0.06
                - effect.gold_loss * 0.055
                + effect.max_hp_gain * 1.25
                - effect.max_hp_loss * 1.7
                + min(max(0, ctx.max_hp - ctx.hp), effect.heal) * hp_weight
                - effect.hp_loss * hp_weight
                + effect.obtain_relic * 11.0
                + effect.obtain_potion * (3.0 if ctx.open_potion_slots else 0.0)
                + effect.obtain_card * 1.5
                + effect.upgrade_card * 5.0
                + effect.remove_card * 6.0
                + effect.transform_card * 3.0
                - effect.curse_risk * 8.0
            )
            if ctx.hp > 0 and effect.hp_loss >= ctx.hp:
                value -= 100.0
            return value, "比较事件的生命代价、牌组变化与长期收益"

        decision = self._ranked_choice(observation, score_action)
        chosen = self._chosen_action(observation, decision)
        if chosen is not None and chosen["kind"] == "event_choose":
            self._event_attempts.add(self._choice_key(chosen))
        return decision

    def decide_treasure(self, observation):
        return self._ranked_choice(
            observation,
            lambda action: (
                (10.0, "开启宝箱获取遗物")
                if action["kind"] == "treasure_open"
                else (-1.0, "按当前宝箱的合法选项推进")
            ),
        )

    def decide_act(self, observation):
        return self._ranked_choice(
            observation,
            lambda action: (
                (10.0, "前往下一幕")
                if action["kind"] == "act_proceed"
                else (-1.0, "按当前幕末的合法选项推进")
            ),
        )

    def decide_other(self, observation):
        scope = observation.get("selectionScope")
        if scope is not None:
            return self.decide_selection(observation, scope)
        priorities = {
            "act_proceed": 3.0,
            "treasure_open": 3.0,
            "shop_leave": 2.0,
            "reward_skip": 1.0,
            "end_turn": 1.0,
        }
        return self._ranked_choice(
            observation,
            lambda action: (priorities.get(action["kind"], 0.0), "按当前合法选项推进"),
        )


ALGORITHMS = {
    "regent_a0_gpt62sol": (
        lambda params: RegentA0Bot(),
        {
            "display_name": "储君A0 · GPT-6.2-Sol",
            "family": "Regent-A0",
            "color": "#fb923c",
            "version": "1.0.0",
            "description": "分开管理星力与能量，按战斗长度评估锻造，按生命与牌组强度选择路线。",
        },
    ),
}
