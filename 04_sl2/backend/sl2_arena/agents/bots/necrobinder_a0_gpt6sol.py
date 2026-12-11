from __future__ import annotations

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


def _number(value, default=0.0):
    try:
        result = float(value)
        return result if result == result and abs(result) < 1e12 else default
    except (TypeError, ValueError):
        return default


def _text(value):
    return str(value or "").lower()


def _description(item):
    return " ".join(
        str(item.get(key) or "")
        for key in ("name", "title", "id", "renderedDesc", "description")
    )


class NecrobinderA0Bot(BaseArenaBot):
    """Necrobinder A0: Bound Phylactery, Osty, and a measured Doom plan.

    Combat prioritizes preventing lethal damage, efficient Osty summons, and
    damage or Doom that finishes enemies before their next dangerous attack.
    Outside combat, the bot takes manageable elite routes, heals when exposed,
    removes weak cards and curses, and upgrades useful scaling cards. Potions
    are spent for survival, valuable fights, or when slots are full. Selection
    prompts determine whether strong or weak cards should be selected.
    """

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._pending_card_reward = None
        self._screen_attempts = {}
        self._screen_order = []

    def _floor(self, ctx):
        return (ctx.act_index, ctx.total_floor)

    def _actions(self, observation):
        return [
            action
            for action in (observation.get("legalActions") or [])
            if isinstance(action, dict)
            and isinstance(action.get("actionId"), int)
            and isinstance(action.get("kind"), str)
        ]

    def _choose(self, observation, scores, summary):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, reason="当前没有可用动作")
        ranked = sorted(
            actions,
            key=lambda action: (
                -_number(scores.get(action["actionId"], -100.0), -100.0),
                action["actionId"],
            ),
        )
        scored = [
            (action, _number(scores.get(action["actionId"], -100.0), -100.0))
            for action in ranked[:3]
        ]
        return choose_action(ranked[0], summary=summary, scored=scored)

    def _card_value(self, card, ctx):
        features = parse_card_features(card or {})
        name = _text(_description(card or {}))
        value = (
            features.total_damage * 0.48
            + features.block * 0.48
            + features.draw * 3.2
            + features.energy_gain * 4.0
            + features.star_gain * 2.0
            + features.heal * (0.55 if ctx.hp_ratio < 0.7 else 0.18)
            + features.apply_vulnerable * 2.8
            + features.apply_weak * 2.5
            + features.apply_poison * 1.0
            + features.gain_strength * 5.0
            + features.gain_dexterity * 4.0
            + features.gain_focus * 2.0
        )
        if features.is_aoe and len(ctx.living_enemies) > 1:
            value += features.total_damage * 0.25 * (len(ctx.living_enemies) - 1)
        if any(word in name for word in ("osty", "summon", "召唤", "奥斯蒂")):
            value += 7.0 if not ctx.allies else 2.5
        if "doom" in name or "末日" in name:
            value += 3.0
        if features.is_curse_or_status or features.unplayable:
            value -= 25.0
        if features.upgraded:
            value += 1.5
        if features.has_affliction:
            value -= 2.0
        value -= max(0.0, _number(features.energy_cost)) * 2.0
        value -= max(0.0, _number(features.star_cost)) * 1.2
        return value

    def _potion_value(self, action, ctx):
        params = action.get("params") or {}
        description = _text(_description(params))
        incoming = total_incoming_damage(ctx.living_enemies)
        threat = max(0, incoming - ctx.block)
        urgent = threat >= ctx.hp or (threat >= 12 and ctx.hp_ratio < 0.55)
        boss = "boss" in _text(ctx.room_type) or "boss" in _text(ctx.encounter_id)
        elite = "elite" in _text(ctx.room_type)
        value = 2.0
        if urgent:
            value += 16.0
        elif boss or elite:
            value += 6.0
        if any(word in description for word in ("heal", "治疗", "回复生命")):
            value += min(max(0, ctx.max_hp - ctx.hp), 25) * 0.55
            if ctx.hp >= ctx.max_hp:
                value -= 15.0
        if any(word in description for word in ("block", "格挡")):
            value += min(threat, 15) * 0.65
            if not threat:
                value -= 9.0
        if any(word in description for word in ("damage", "伤害", "fire", "火焰")):
            value += 5.0 if ctx.living_enemies else -12.0
        if not ctx.open_potion_slots:
            value += 1.5
        return value

    def decide_combat(self, observation):
        ctx = extract_context(observation)
        incoming = total_incoming_damage(ctx.living_enemies)
        threat = max(0, incoming - ctx.block)
        urgent = threat >= ctx.hp and threat > 0
        scores = {}
        for action in self._actions(observation):
            kind = action["kind"]
            score = -30.0
            if kind == "end_turn":
                score = -2.0 if not urgent else -80.0
            elif kind == "play_card":
                card = card_for_action(ctx, action)
                features = parse_card_features(card or {})
                target = target_enemy_for_action(ctx, action)
                target_hp = effective_hp(target) if target else 0
                damage = features.total_damage
                kills = bool(target and damage >= target_hp and target_hp > 0)
                blocked = min(features.block, threat)
                score = (
                    1.0
                    + damage * 0.6
                    + blocked * (1.4 if urgent else 0.8)
                    + features.draw * 3.2
                    + features.energy_gain * 3.5
                    + features.star_gain * 2.0
                    + features.apply_vulnerable * 2.0
                    + features.apply_weak * (2.5 if threat else 1.0)
                    + features.apply_poison * 1.0
                    + features.gain_strength * 3.0
                    + features.gain_dexterity * 2.5
                    - max(0.0, _number(features.energy_cost)) * 1.2
                    - max(0.0, _number(features.star_cost))
                )
                if features.is_aoe:
                    score += damage * 0.3 * max(0, len(ctx.living_enemies) - 1)
                if kills:
                    score += 8.0 + min(enemy_incoming_damage(target), threat) * 1.5
                elif target and damage > target_hp:
                    score -= (damage - target_hp) * 0.2
                if urgent and not kills and not blocked:
                    score -= 8.0

                name = _text(_description(card or {}))
                if any(word in name for word in ("osty", "summon", "召唤", "奥斯蒂")):
                    score += 8.0 if not ctx.allies else 1.0
                    if ctx.allies:
                        ally_hp = min(
                            (_number(ally.get("hp"), 99) for ally in ctx.allies),
                            default=99,
                        )
                        if ally_hp < 5:
                            score += 3.0
                if "doom" in name or "末日" in name:
                    score += 3.0 if not kills else -2.0
                    if target and enemy_incoming_damage(target) >= threat > 0:
                        score -= 3.0
                if features.heal:
                    score += min(features.heal, max(0, ctx.max_hp - ctx.hp)) * 0.8
                if features.unplayable:
                    score -= 50.0
            elif kind == "use_potion":
                score = self._potion_value(action, ctx)
            elif kind == "drop_potion":
                score = -45.0
            scores[action["actionId"]] = score
        return self._choose(
            observation,
            scores,
            "优先避免致命伤害，并用奥斯蒂、末日与有效击杀控制战斗。",
        )

    def decide_card_reward(self, observation):
        ctx = extract_context(observation)
        floor = self._floor(ctx)
        scores = {}
        for action in self._actions(observation):
            kind = action["kind"]
            score = -30.0
            if kind == "card_take":
                card = card_for_action(ctx, action)
                score = self._card_value(card, ctx) - 1.5
                if len(ctx.master_deck) >= 27:
                    score -= 3.0
            elif kind == "card_alternative":
                label = _text(_description(action.get("params") or {}))
                score = 0.0 if "skip" in label or "跳过" in label else 2.0
            elif kind == "reward_skip":
                score = 0.0
            scores[action["actionId"]] = score
        actions = self._actions(observation)
        if actions:
            best = max(actions, key=lambda a: (scores[a["actionId"]], -a["actionId"]))
            if best["kind"] == "card_alternative":
                label = _text(_description(best.get("params") or {}))
                if (
                    "skip" in label or "跳过" in label
                ) and self._pending_card_reward == floor:
                    self._skipped_card_rewards.add(floor)
                    self._pending_card_reward = None
        return self._choose(observation, scores, "只拿能改善牌组的牌，避免低收益添牌。")

    def decide_reward(self, observation):
        ctx = extract_context(observation)
        floor = self._floor(ctx)
        scores = {}
        for action in self._actions(observation):
            params = action.get("params") or {}
            kind = action["kind"]
            reward_type = _text(params.get("type"))
            score = -20.0
            if kind == "reward_take":
                if "card" in reward_type:
                    score = 5.0 if floor not in self._skipped_card_rewards else -100.0
                elif "relic" in reward_type:
                    score = 22.0
                elif "potion" in reward_type:
                    score = 11.0 if ctx.open_potion_slots else 1.0
                elif "gold" in reward_type:
                    score = 8.0 + min(_number(params.get("gold")), 100) * 0.08
                else:
                    score = 9.0
            elif kind == "reward_skip":
                score = -5.0
                if floor in self._skipped_card_rewards:
                    score = 0.0
            scores[action["actionId"]] = score
        actions = self._actions(observation)
        if actions:
            best = max(actions, key=lambda a: (scores[a["actionId"]], -a["actionId"]))
            if best["kind"] == "reward_take":
                reward_type = _text((best.get("params") or {}).get("type"))
                self._pending_card_reward = floor if "card" in reward_type else None
        return self._choose(
            observation, scores, "先领取可靠奖励，跳过已放弃的卡牌奖励。"
        )

    def decide_map(self, observation):
        ctx = extract_context(observation)
        graph = MapGraph.from_observation(observation)
        hp = ctx.hp_ratio
        weights = {
            "Monster": 1.2 if hp > 0.55 else -2.0,
            "Elite": 5.0 if hp > 0.78 else (-2.0 if hp > 0.52 else -9.0),
            "RestSite": 1.0 if hp > 0.8 else 7.0,
            "Shop": 3.0 if ctx.gold >= 120 else 0.3,
            "Treasure": 4.0,
            "Unknown": 2.0 if hp > 0.55 else 0.3,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        scores = {}
        for action in self._actions(observation):
            params = action.get("params") or {}
            if action["kind"] != "map_go":
                score = -30.0
            else:
                node_type = str(params.get("type") or "")
                score = weights.get(node_type, 0.0)
                try:
                    score += (
                        graph.best_path_score(
                            int(params.get("col")), int(params.get("row")), weights
                        )
                        * 0.55
                    )
                except (TypeError, ValueError, KeyError):
                    pass
            scores[action["actionId"]] = score
        return self._choose(observation, scores, "按当前血量选择精英、休息和后续路线。")

    def _screen_key(self, observation, ctx):
        event = observation.get("event") or {}
        if not isinstance(event, dict):
            event = {}
        return (
            ctx.awaiting,
            ctx.act_index,
            ctx.total_floor,
            str(event.get("id") or event.get("eventId") or event.get("title") or ""),
        )

    def _avoid_stall(self, observation, ctx, scores, advancing):
        key = self._screen_key(observation, ctx)
        attempted = self._screen_attempts.setdefault(key, set())
        if key not in self._screen_order:
            self._screen_order.append(key)
            if len(self._screen_order) > 16:
                old = self._screen_order.pop(0)
                self._screen_attempts.pop(old, None)
        for action in self._actions(observation):
            if (
                action["kind"] not in advancing
                and str(action.get("handle")) in attempted
            ):
                scores[action["actionId"]] -= 100.0
        actions = self._actions(observation)
        if actions:
            best = max(actions, key=lambda a: (scores[a["actionId"]], -a["actionId"]))
            if best["kind"] not in advancing:
                attempted.add(str(best.get("handle")))
        return scores

    def decide_shop(self, observation):
        ctx = extract_context(observation)
        scores = {}
        for action in self._actions(observation):
            params = action.get("params") or {}
            entry = _text(params.get("entryType"))
            cost = _number(params.get("cost"))
            score = -20.0
            if action["kind"] == "shop_leave":
                score = 0.0
            elif action["kind"] == "shop_buy":
                if entry == "card":
                    score = self._card_value(card_for_action(ctx, action), ctx) - 2.0
                elif entry == "relic":
                    score = 14.0
                elif entry == "card_removal":
                    score = 12.0 if len(ctx.master_deck) > 12 else 8.0
                elif entry == "potion":
                    score = 6.0 if ctx.open_potion_slots else -8.0
                else:
                    score = 3.0
                score -= cost * (0.045 if ctx.gold < 150 else 0.025)
                if cost > ctx.gold:
                    score = -100.0
            scores[action["actionId"]] = score
        self._avoid_stall(observation, ctx, scores, {"shop_leave"})
        return self._choose(
            observation, scores, "优先购入遗物、有效牌或移除弱牌，保留必要金币。"
        )

    def decide_rest(self, observation):
        ctx = extract_context(observation)
        missing = max(0, ctx.max_hp - ctx.hp)
        scores = {}
        for action in self._actions(observation):
            params = action.get("params") or {}
            label = _text(_description(params))
            score = 1.0
            if any(word in label for word in ("heal", "rest", "休息", "治疗")):
                score = min(missing, 30) * (0.75 if ctx.hp_ratio < 0.55 else 0.35)
            elif any(word in label for word in ("upgrade", "smith", "锻造", "升级")):
                score = 11.0 if ctx.hp_ratio > 0.55 else 5.0
            elif any(word in label for word in ("remove", "移除")):
                score = 9.0
            elif any(word in label for word in ("recall", "回忆")):
                score = 4.0
            scores[action["actionId"]] = score
        return self._choose(observation, scores, "危险血线先回复，否则升级核心牌。")

    def decide_event(self, observation):
        ctx = extract_context(observation)
        scores = {}
        for action in self._actions(observation):
            params = action.get("params") or {}
            label = _text(_description(params))
            effects = parse_effect_text(_description(params))
            score = (
                effects.heal * (0.85 if ctx.hp_ratio < 0.7 else 0.3)
                + effects.max_hp_gain * 1.5
                - effects.max_hp_loss * 2.0
                - effects.hp_loss * (2.0 if ctx.hp_ratio < 0.5 else 0.8)
                + effects.gold_gain * 0.11
                - effects.gold_loss * 0.09
                + effects.obtain_relic * 13.0
                + effects.remove_card * 8.0
                + effects.upgrade_card * 7.0
                + effects.obtain_potion * (5.0 if ctx.open_potion_slots else 0.0)
                - effects.curse_risk * 11.0
            )
            if any(word in label for word in ("leave", "离开", "离去")):
                score = max(score, 0.0)
            scores[action["actionId"]] = score
        self._avoid_stall(observation, ctx, scores, set())
        return self._choose(observation, scores, "比较事件的生命、遗物与诅咒代价。")

    def decide_selection(self, observation, scope):
        ctx = extract_context(observation)
        candidates = [
            candidate
            for candidate in (scope.get("candidates") or [])
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        intent = _text(classify_selection_intent(scope))
        prompt = _text(scope.get("prompt"))
        negative = any(
            word in intent + " " + prompt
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
        ranked = sorted(
            candidates,
            key=lambda candidate: (
                self._card_value(candidate, ctx) * (1 if negative else -1),
                candidate["index"],
            ),
        )
        indices = [candidate["index"] for candidate in ranked]
        return make_selection_decision(
            scope,
            indices,
            prefer_cancel=False,
            prefer_min=True,
            summary="按选择要求处理牌：弃除弱牌，获取或升级强牌。",
        )

    def decide_treasure(self, observation):
        return self._choose(
            observation,
            {
                action["actionId"]: (10.0 if action["kind"] == "treasure_open" else 0.0)
                for action in self._actions(observation)
            },
            "开启宝箱获取奖励。",
        )

    def decide_act(self, observation):
        return self._choose(
            observation,
            {
                action["actionId"]: (10.0 if action["kind"] == "act_proceed" else 0.0)
                for action in self._actions(observation)
            },
            "进入下一幕。",
        )

    def decide_other(self, observation):
        return self._choose(
            observation,
            {action["actionId"]: 0.0 for action in self._actions(observation)},
            "选择当前可执行的推进动作。",
        )


ALGORITHMS = {
    "necrobinder_a0_gpt6sol": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · GPT-6-Sol",
            "family": "Necrobinder-A0",
            "color": "#f97316",
            "version": "1.0.0",
            "description": "围绕奥斯蒂与末日制定战斗、路线和资源决策的亡灵使者 A0。",
        },
    ),
}
