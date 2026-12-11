from sl2_arena.agents.sdk import (
    BaseArenaBot,
    AgentDecision,
    GameContext,
    extract_context,
    card_for_action,
    parse_card_features,
    parse_effect_text,
    unblocked_damage,
    target_enemy_for_action,
    classify_shop_action,
    classify_rest_action,
    classify_card_alternative,
    make_selection_decision,
    MapGraph,
    choose_action,
    safe_fallback_decision,
)


class DefectA0KimiK3Bot(BaseArenaBot):
    """Defect A0 bot: steady orb scaling, defensive Frost priority, route-safe ascension play."""

    _skipped_card_rewards = None
    _shop_attempts = None
    _event_attempts = None
    _last_event_action = None

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._shop_attempts = {}
        self._event_attempts = {}
        self._last_event_action = {}

    def _ensure_state(self) -> None:
        if self._skipped_card_rewards is None:
            self._skipped_card_rewards = set()
        if self._shop_attempts is None:
            self._shop_attempts = {}
        if self._event_attempts is None:
            self._event_attempts = {}
        if self._last_event_action is None:
            self._last_event_action = {}

    # ---------- helpers ----------
    @staticmethod
    def _legal(observation: dict):
        actions = observation.get("legalActions") or []
        return [a for a in actions if isinstance(a, dict)]

    @staticmethod
    def _key(ctx: GameContext):
        act_index = 0
        total_floor = 0
        try:
            act_index = ctx.act_index or 0
        except Exception:
            act_index = 0
        try:
            total_floor = ctx.total_floor or 0
        except Exception:
            total_floor = 0
        return (act_index, total_floor)

    @staticmethod
    def _hp_ratio(ctx: GameContext) -> float:
        try:
            value = ctx.hp_ratio
        except Exception:
            return 1.0
        if value is None:
            return 1.0
        try:
            return float(value)
        except Exception:
            return 1.0

    def _scored_decision(self, actions, ranked, summary: str) -> AgentDecision:
        """Return a scored action decision with the chosen action first."""
        seen = set()
        scored = []
        for action, score in ranked:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if aid is None or aid in seen:
                continue
            if action not in actions:
                matching = next((a for a in actions if a.get("actionId") == aid), None)
                if matching is not None:
                    action = matching
                else:
                    continue
            seen.add(aid)
            try:
                numeric = float(score)
            except Exception:
                numeric = 0.0
            if numeric != numeric or numeric in (float("inf"), float("-inf")):
                numeric = 0.0
            scored.append((action, numeric))
            if len(scored) >= 3:
                break

        if not scored:
            action = actions[0]
            scored = [(action, 0.0)]

        return choose_action(scored[0][0], summary=summary, scored=scored)

    def _safe_action_decision(self, observation: dict, reason: str) -> AgentDecision:
        """Never emit an empty-candidate fallback when a legal action exists."""
        try:
            actions = self._legal(observation)
        except Exception:
            actions = []
        if not actions:
            return safe_fallback_decision(observation, reason=reason)
        ranked = [(a, 0.0) for a in actions]
        return self._scored_decision(actions, ranked, reason)

    @staticmethod
    def _action_text(action: dict) -> str:
        try:
            params = action.get("params") or {}
        except Exception:
            params = {}
        parts = []
        for key in (
            "title",
            "name",
            "id",
            "description",
            "renderedDesc",
            "text",
            "type",
        ):
            value = params.get(key)
            if isinstance(value, str):
                parts.append(value)
        return " ".join(parts)

    def _card_general_value(self, card, combat: bool = False) -> float:
        try:
            f = parse_card_features(card)
        except Exception:
            f = None

        score = 0.0
        if f:
            score += f.total_damage * 1.4
            score += f.block * 1.2
            score += f.draw * 4.0
            score += f.energy_gain * 3.0
            score += f.heal * 5.0
            score += f.apply_vulnerable * 2.0
            score += f.apply_weak * 1.5
            score += f.apply_poison * 2.0
            score += f.gain_strength * 8.0
            score += f.gain_dexterity * 7.0
            score += f.gain_focus * 12.0
            score += f.star_gain * 0.5
            score += f.is_aoe * 2.0
            if f.is_curse_or_status:
                score -= 35.0
            if f.unplayable:
                score -= 25.0
            if f.ethereal:
                score += 1.0
            if f.exhausts:
                score += 1.0
            if f.innate:
                score += 1.5
            if f.retains:
                score += 1.5

            if combat and f.total_damage > 0:
                score += 2.0

        if isinstance(card, dict):
            text = " ".join(
                str(card.get(k) or "")
                for k in ("name", "renderedDesc", "description", "id")
            )
        else:
            text = str(card)

        lowered = text.lower()
        if "focus" in lowered:
            score += 10.0
        if "channel" in lowered or "orb" in lowered:
            score += 5.0
        if "frost" in lowered:
            score += 4.0
        if "lightning" in lowered:
            score += 3.0
        if "dark" in lowered:
            score += 3.0
        if "plasma" in lowered:
            score += 4.0
        if "glacier" in lowered:
            score += 5.0
        if "electrodynamics" in lowered:
            score += 8.0
        if "echo" in lowered:
            score += 8.0
        if "creative ai" in lowered:
            score += 8.0
        if "defragment" in lowered:
            score += 8.0
        if "coolheaded" in lowered or "skim" in lowered:
            score += 4.0
        if "hologram" in lowered:
            score += 4.0
        return score

    # ---------- combat ----------
    def _score_end_turn(self, ctx: GameContext) -> float:
        incoming = 0.0
        try:
            player = ctx.player or {}
            incoming = float(unblocked_damage(player, ctx.living_enemies or []))
        except Exception:
            incoming = 0.0

        hp_ratio = self._hp_ratio(ctx)
        score = 18.0 - incoming * 0.08
        if hp_ratio < 0.3:
            score += 5.0
        try:
            if not ctx.hand:
                score += 20.0
        except Exception:
            pass
        try:
            if (ctx.energy or 0) <= 0:
                score += 20.0
        except Exception:
            pass
        return score

    def _score_play_card(self, ctx: GameContext, action: dict) -> float:
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = action.get("params") or {}
        if not isinstance(card, dict):
            card = action.get("params") or {}

        value = self._card_general_value(card, combat=True)
        try:
            f = parse_card_features(card)
        except Exception:
            f = None

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        if target and f:
            try:
                if f.can_kill(target):
                    value += 100.0
            except Exception:
                pass

        try:
            if f and f.is_aoe and len(ctx.living_enemies or []) > 1:
                value += 8.0
        except Exception:
            pass

        cost = None
        if f:
            cost = f.energy_cost
        if cost is None and isinstance(card, dict):
            cost = card.get("energyCost")
            if cost is None:
                cost = card.get("cost")
        try:
            cost = int(cost or 1)
        except Exception:
            cost = 1

        value -= max(0, cost * 0.35)
        try:
            if f and f.is_x_cost:
                value -= (ctx.energy or 0) * 0.5
        except Exception:
            pass

        if f and f.block > 0:
            incoming = 0.0
            try:
                player = ctx.player or {}
                incoming = float(unblocked_damage(player, ctx.living_enemies or []))
            except Exception:
                incoming = 0.0
            if incoming > 0:
                value += min(incoming, f.block) * 1.5

        return value

    def _score_use_potion(self, ctx: GameContext) -> float:
        score = 5.0
        incoming = 0.0
        try:
            player = ctx.player or {}
            incoming = float(unblocked_damage(player, ctx.living_enemies or []))
        except Exception:
            incoming = 0.0
        hp_ratio = self._hp_ratio(ctx)
        if hp_ratio < 0.3:
            score += 25.0
        if incoming > 0:
            score += min(20.0, incoming * 0.2)
        return score

    def decide_combat(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无战斗动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None

            def scorer(action):
                if ctx is None:
                    return 0.0
                try:
                    kind = action.get("kind")
                    if kind == "end_turn":
                        return self._score_end_turn(ctx)
                    if kind == "play_card":
                        return self._score_play_card(ctx, action)
                    if kind == "use_potion":
                        return self._score_use_potion(ctx)
                    if kind == "drop_potion":
                        return -5.0
                    return 0.0
                except Exception:
                    return 0.0

            ranked = sorted(
                ((a, scorer(a)) for a in actions), key=lambda x: x[1], reverse=True
            )
            return self._scored_decision(
                actions, ranked, "战斗决策：优先击杀/格挡，兼顾球位与费用效率"
            )
        except Exception:
            return self._safe_action_decision(observation, "combat fallback")

    # ---------- card reward ----------
    def decide_card_reward(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无卡牌奖励动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None
            key = self._key(ctx) if ctx is not None else (0, 0)

            ranked = []
            for action in actions:
                score = 0.0
                try:
                    kind = action.get("kind")
                    if kind == "card_take":
                        try:
                            card = card_for_action(ctx, action)
                        except Exception:
                            card = action.get("params") or {}
                        score = 20.0 + self._card_general_value(card, combat=False)
                    elif kind == "card_alternative":
                        try:
                            alt = classify_card_alternative(action)
                        except Exception:
                            alt = ""
                        if alt == "skip":
                            score = -20.0 if key in self._skipped_card_rewards else -2.0
                except Exception:
                    score = 0.0
                ranked.append((action, score))

            ranked.sort(key=lambda x: x[1], reverse=True)

            if ranked:
                top = ranked[0][0]
                try:
                    if (
                        top.get("kind") == "card_alternative"
                        and classify_card_alternative(top) == "skip"
                    ):
                        self._skipped_card_rewards.add(key)
                except Exception:
                    pass

            return self._scored_decision(
                actions, ranked, "卡牌奖励：选择对故障机器人最有价值的卡牌"
            )
        except Exception:
            return self._safe_action_decision(observation, "card reward fallback")

    # ---------- reward ----------
    def decide_reward(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无奖励动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None
            key = self._key(ctx) if ctx is not None else (0, 0)

            has_card_reward = False
            has_other_reward = False
            for a in actions:
                if a.get("kind") == "reward_take":
                    rtype = (a.get("params") or {}).get("type")
                    if rtype == "CardReward":
                        has_card_reward = True
                    else:
                        has_other_reward = True

            open_slots = False
            if ctx is not None:
                try:
                    open_slots = bool(ctx.open_potion_slots)
                except Exception:
                    open_slots = False

            ranked = []
            for action in actions:
                score = 0.0
                try:
                    kind = action.get("kind")
                    if kind == "reward_skip":
                        if (
                            key in self._skipped_card_rewards
                            and has_card_reward
                            and not has_other_reward
                        ):
                            score = 100.0
                        else:
                            score = 5.0
                    elif kind == "reward_take":
                        params = action.get("params") or {}
                        rtype = params.get("type", "")
                        if rtype == "CardReward":
                            if key in self._skipped_card_rewards:
                                score = -50.0
                            else:
                                score = 55.0
                        elif rtype in ("RelicReward", "Relic"):
                            score = 85.0
                        elif rtype in ("PotionReward", "Potion"):
                            score = 65.0 if open_slots else 35.0
                        elif rtype in ("GoldReward", "Gold"):
                            try:
                                gold = float(params.get("gold", 0) or 0)
                            except Exception:
                                gold = 0.0
                            score = 25.0 + min(gold, 60.0) * 0.3
                        else:
                            score = 30.0
                except Exception:
                    score = 0.0
                ranked.append((action, score))

            ranked.sort(key=lambda x: x[1], reverse=True)
            return self._scored_decision(
                actions, ranked, "奖励选择：优先遗物/药水/卡牌，跳过已放弃的卡牌奖励"
            )
        except Exception:
            return self._safe_action_decision(observation, "reward fallback")

    # ---------- map ----------
    def _score_map_node(self, col, row, graph, ctx: GameContext) -> float:
        node_type = ""
        if graph is not None:
            try:
                for node in graph.nodes or []:
                    if node.get("col") == col and node.get("row") == row:
                        node_type = node.get("type", "")
                        break
            except Exception:
                node_type = ""

        hp_ratio = self._hp_ratio(ctx) if ctx is not None else 1.0

        gold = 0
        if ctx is not None:
            try:
                gold = int(ctx.gold or 0)
            except Exception:
                gold = 0

        immediate = 30.0
        node_lower = (node_type or "").lower()

        if node_lower == "elite":
            immediate = 70.0 if hp_ratio > 0.6 else 30.0
        elif node_lower in ("monster", "combat"):
            immediate = 35.0
        elif node_lower in ("restsite", "rest"):
            immediate = 60.0 if hp_ratio < 0.6 else 25.0
        elif node_lower == "shop":
            immediate = 45.0 if gold >= 150 else 30.0
        elif node_lower == "treasure":
            immediate = 55.0
        elif node_lower in ("unknown", "event", "?"):
            immediate = 40.0
        elif node_lower in ("boss", "secondboss"):
            immediate = 0.0

        weights = {
            "Monster": 0.4,
            "Elite": 0.8 if hp_ratio > 0.6 else 0.3,
            "RestSite": 0.7 if hp_ratio < 0.6 else 0.3,
            "Shop": 0.5 if gold >= 150 else 0.4,
            "Treasure": 0.6,
            "Unknown": 0.5,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

        future = 0.0
        if graph is not None:
            try:
                future = float(graph.best_path_score(col, row, weights))
            except Exception:
                future = 0.0
            if future != future or future in (float("inf"), float("-inf")):
                future = 0.0

        return immediate + future * 0.1

    def decide_map(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无路径动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None
            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            ranked = []
            for action in actions:
                score = -100.0
                try:
                    if action.get("kind") == "map_go":
                        params = action.get("params") or {}
                        col = params.get("col")
                        row = params.get("row")
                        score = self._score_map_node(col, row, graph, ctx)
                except Exception:
                    score = 0.0
                ranked.append((action, score))

            ranked.sort(key=lambda x: x[1], reverse=True)
            return self._scored_decision(
                actions, ranked, "路线选择：评估未来节点收益、精英风险与回复需求"
            )
        except Exception:
            return self._safe_action_decision(observation, "map fallback")

    # ---------- shop ----------
    def _score_shop_buy(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        entry_type = params.get("entryType") or ""
        try:
            cost = int(params.get("cost", 0) or 0)
        except Exception:
            cost = 0

        gold = 0
        if ctx is not None:
            try:
                gold = int(ctx.gold or 0)
            except Exception:
                gold = 0

        if cost > gold:
            return -50.0

        if entry_type == "card_removal":
            return 90.0 - cost * 0.2
        if entry_type == "relic":
            return 80.0 - cost * 0.15
        if entry_type == "potion":
            has_slot = False
            if ctx is not None:
                try:
                    has_slot = bool(ctx.open_potion_slots)
                except Exception:
                    has_slot = False
            if has_slot:
                return 70.0 - cost * 0.2
            return 15.0 - cost * 0.2
        if entry_type == "card":
            try:
                card = card_for_action(ctx, action) if ctx is not None else params
            except Exception:
                card = params
            return (
                30.0 + self._card_general_value(card, combat=False) * 1.1 - cost * 0.15
            )
        return 35.0 - cost * 0.2

    def decide_shop(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无商店动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None
            key = self._key(ctx) if ctx is not None else (0, 0)
            self._shop_attempts[key] = self._shop_attempts.get(key, 0) + 1

            if self._shop_attempts.get(key, 0) > 4:
                ranked = []
                for a in actions:
                    score = -10.0
                    try:
                        if classify_shop_action(a) == "leave":
                            score = 100.0
                    except Exception:
                        pass
                    ranked.append((a, score))
                ranked.sort(key=lambda x: x[1], reverse=True)
                return self._scored_decision(
                    actions, ranked, "商店选择：已多次选择，离开商店避免停滞"
                )

            ranked = []
            for action in actions:
                score = 0.0
                try:
                    is_leave = False
                    try:
                        is_leave = classify_shop_action(action) == "leave"
                    except Exception:
                        is_leave = False
                    if is_leave:
                        score = 30.0
                    elif action.get("kind") == "shop_buy":
                        score = self._score_shop_buy(ctx, action)
                except Exception:
                    score = 0.0
                ranked.append((action, score))

            ranked.sort(key=lambda x: x[1], reverse=True)
            return self._scored_decision(
                actions, ranked, "商店选择：优先移除/遗物/药水，控制金币效率"
            )
        except Exception:
            return self._safe_action_decision(observation, "shop fallback")

    # ---------- rest ----------
    def decide_rest(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无休息动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None
            hp_ratio = self._hp_ratio(ctx) if ctx is not None else 1.0

            ranked = []
            for action in actions:
                score = 25.0
                try:
                    cls = ""
                    try:
                        cls = classify_rest_action(action) or ""
                    except Exception:
                        cls = ""
                    text = (cls + " " + self._action_text(action)).lower()
                    if (
                        "upgrade" in text
                        or "smith" in text
                        or "升级" in text
                        or "锻造" in text
                    ):
                        score = 55.0 if hp_ratio >= 0.6 else 15.0
                    elif (
                        "rest" in text
                        or "heal" in text
                        or "休息" in text
                        or "回复" in text
                    ):
                        score = 75.0 if hp_ratio < 0.6 else 25.0
                    elif "toke" in text or "dig" in text:
                        score = 30.0
                    else:
                        score = 25.0
                except Exception:
                    score = 25.0
                ranked.append((action, score))

            ranked.sort(key=lambda x: x[1], reverse=True)
            return self._scored_decision(
                actions, ranked, "休息选择：低血量休息，健康时升级"
            )
        except Exception:
            return self._safe_action_decision(observation, "rest fallback")

    # ---------- event ----------
    def _score_event_action(self, ctx: GameContext, action: dict) -> float:
        text = self._action_text(action)
        score = 3.0
        try:
            eff = parse_effect_text(text)
        except Exception:
            eff = None

        if eff:
            score += eff.gold_gain * 0.2
            score += eff.max_hp_gain * 2.0
            score += eff.heal * 1.2
            score += eff.draw * 0.5
            score += eff.obtain_relic * 20.0
            score += eff.obtain_potion * 12.0
            score += eff.obtain_card * 8.0
            score += eff.upgrade_card * 6.0
            score += eff.remove_card * 7.0
            score += eff.transform_card * 4.0
            score -= eff.hp_loss * 1.5
            score -= eff.max_hp_loss * 2.0
            score -= eff.gold_loss * 0.5
            score -= eff.curse_risk * 8.0
            score -= eff.damage * 1.5
            score -= eff.aoe * 2.0

        lowered = text.lower()
        if "relic" in lowered:
            score += 8.0
        if "card" in lowered or "牌" in text:
            score += 3.0
        if "curse" in lowered or "诅咒" in text:
            score -= 5.0
        return score

    def decide_event(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无事件动作")
            try:
                ctx = extract_context(observation)
            except Exception:
                ctx = None
            key = self._key(ctx) if ctx is not None else (0, 0)
            self._event_attempts[key] = self._event_attempts.get(key, 0) + 1
            last_action_id = self._last_event_action.get(key)

            ranked = []
            for action in actions:
                score = -10.0
                try:
                    if action.get("kind") == "event_choose":
                        score = self._score_event_action(ctx, action)
                        if (
                            last_action_id is not None
                            and action.get("actionId") == last_action_id
                            and len(actions) > 1
                        ):
                            score -= 10.0
                except Exception:
                    score = 0.0
                ranked.append((action, score))

            ranked.sort(key=lambda x: x[1], reverse=True)
            if ranked:
                self._last_event_action[key] = ranked[0][0].get("actionId")
            return self._scored_decision(
                actions, ranked, "事件选择：综合收益与诅咒/扣血风险"
            )
        except Exception:
            return self._safe_action_decision(observation, "event fallback")

    # ---------- treasure ----------
    def decide_treasure(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无宝箱动作")
            ranked = [(a, 1.0) for a in actions]
            return self._scored_decision(actions, ranked, "开启宝箱")
        except Exception:
            return self._safe_action_decision(observation, "treasure fallback")

    # ---------- act ----------
    def decide_act(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无幕间动作")
            ranked = [(a, 1.0) for a in actions]
            return self._scored_decision(actions, ranked, "进入下一幕")
        except Exception:
            return self._safe_action_decision(observation, "act fallback")

    # ---------- selection ----------
    @staticmethod
    def _selection_candidate_score(candidate: dict) -> float:
        cid = candidate.get("id") or candidate.get("name") or ""
        text = " ".join(
            str(candidate.get(k) or "")
            for k in ("renderedDesc", "description", "name", "id")
        )
        score = 0.0

        name_upper = str(cid).upper()
        if any(
            curse in name_upper
            for curse in (
                "CURSE",
                "INJURY",
                "DOUBT",
                "PAIN",
                "REGRET",
                "SHAME",
                "WRITHE",
                "NECRONOMICURSE",
                "PARASITE",
            )
        ):
            score -= 50.0

        try:
            f = parse_card_features(candidate)
        except Exception:
            f = None

        if f:
            score += f.total_damage * 1.4
            score += f.block * 1.2
            score += f.draw * 4.0
            score += f.energy_gain * 3.0
            score += f.heal * 5.0
            score += f.gain_focus * 12.0
            score += f.gain_strength * 8.0
            score += f.gain_dexterity * 7.0
            score += f.apply_vulnerable * 2.0
            score += f.apply_weak * 1.5
            score += f.apply_poison * 2.0
            if f.is_curse_or_status:
                score -= 40.0
            if f.unplayable:
                score -= 25.0

        lowered = text.lower()
        if "focus" in lowered:
            score += 10.0
        if "channel" in lowered or "orb" in lowered:
            score += 5.0
        if "frost" in lowered:
            score += 4.0
        if "lightning" in lowered:
            score += 3.0
        if "curse" in lowered or "诅咒" in text:
            score -= 8.0

        return score

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        try:
            scope = scope or {}
            candidates = scope.get("candidates") or []
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    prefer_min=True,
                    summary="无候选",
                )

            ranked = []
            for candidate in candidates:
                index = candidate.get("index")
                if not isinstance(index, int):
                    continue
                score = self._selection_candidate_score(candidate)
                ranked.append((index, score))

            prompt = str(scope.get("prompt") or "")
            screen = str(scope.get("screen") or "")
            low_better = any(
                term in prompt.lower()
                for term in ("discard", "exhaust", "弃置", "丢弃", "消耗", "移除")
            )

            if low_better or screen == "NPlayerHand":
                ranked.sort(key=lambda x: x[1])
            else:
                ranked.sort(key=lambda x: x[1], reverse=True)

            indices = [index for index, _ in ranked]
            return make_selection_decision(
                scope,
                indices,
                prefer_cancel=(
                    int(scope.get("min", 1) or 0) == 0 and bool(scope.get("cancelable"))
                ),
                prefer_min=True,
                summary="依据卡牌价值排序做出选择",
            )
        except Exception:
            try:
                scope = scope or {}
                candidates = scope.get("candidates") or []
                count = 1
                try:
                    count = max(int(scope.get("min") or 1), 1)
                except Exception:
                    count = 1
                indices = [
                    c.get("index")
                    for c in candidates[:count]
                    if isinstance(c.get("index"), int)
                ]
                return make_selection_decision(
                    scope, indices, prefer_min=True, summary="安全选择"
                )
            except Exception:
                return safe_fallback_decision(observation, reason="selection fallback")

    # ---------- other ----------
    def decide_other(self, observation: dict) -> AgentDecision:
        try:
            actions = self._legal(observation)
            if not actions:
                return safe_fallback_decision(observation, reason="无其他动作")
            priority = {
                "treasure_open": 10.0,
                "act_proceed": 10.0,
                "shop_leave": 5.0,
                "end_turn": 3.0,
            }
            ranked = sorted(
                ((a, priority.get(a.get("kind"), 0.0)) for a in actions),
                key=lambda x: x[1],
                reverse=True,
            )
            return self._scored_decision(actions, ranked, "兜底动作选择")
        except Exception:
            return self._safe_action_decision(observation, "other fallback")


ALGORITHMS = {
    "defect_a0_kimi_k3": (
        lambda params: DefectA0KimiK3Bot(),
        {
            "display_name": "故障A0 · Kimi-K3",
            "family": "Defect-A0",
            "color": "#f472b6",
            "version": "1.0.0",
            "description": "Defect A0 路线与战斗决策：重视充能球、冰霜防御与球位效率，低血量回血，高血量升级。",
        },
    ),
}
