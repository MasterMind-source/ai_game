"""Regent A0 arena bot (algorithm id: regent_a0_kimi_k3).

Specialization summary:
- Character / Ascension: REGENT, ascension 0. Starting relic: Divine Right
  (grants opening Stars).
- Combat economy: energy drives tempo plays while Stars are managed as a
  separate spend/gain resource; star-gain cards are rated higher when the
  Star pool is low, and star-cost cards are spent when they convert into
  damage or block.
- Scaling plan: Strength/Dexterity/Focus and star-based scaling (Forge /
  Sovereign Blade style) is rated by fight length; long elite/boss fights
  justify slow scaling cards.
- Route appetite: prefers Elites while HP ratio > 0.7, values RestSites when
  hurt, enters Shops when gold >= 150, treats Unknown nodes cautiously at
  low HP.
- Healing / removal priorities: rest over smith below roughly 75% HP;
  card removal is a top shop buy when curses/statuses are present.
- Consumable policy: potions are held for dangerous fights (large incoming
  damage or low HP); potions are only bought when a potion slot is open.
- Selection intent: discard/exhaust prompts rank junk (curses/statuses)
  first; upgrade/choose prompts rank high-value cards first; count bounds,
  candidate indices and ordering rules are honored.
- In-combat priority: lethal > emergency block > damage efficiency >
  debuffs > scaling > resource gain.
- Out-of-combat priority: relics > gold > useful cards; skipped card rewards
  are never reopened on the same floor (anti-loop state machine).
"""

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    extract_context,
    card_for_action,
    parse_card_features,
    parse_effect_text,
    effective_hp,
    unblocked_damage,
    target_enemy_for_action,
    classify_shop_action,
    classify_reward_action,
    classify_rest_action,
    classify_card_alternative,
    classify_selection_intent,
    make_selection_decision,
    MapGraph,
    choose_action,
    safe_fallback_decision,
)


class RegentA0K3Bot(BaseArenaBot):
    """REGENT A0 bot: star-economy aware combat plus route/reward planning."""

    _state_ready = False
    _skipped_card_rewards = frozenset()
    _shop_floor = -1
    _shop_tried = frozenset()
    _event_key = None
    _event_counts = None

    # ------------------------------------------------------------------
    # Run lifecycle / anti-loop state
    # ------------------------------------------------------------------
    def on_run_start(self, seed: str) -> None:
        self._reset_run_state()

    def _reset_run_state(self):
        self._state_ready = True
        self._skipped_card_rewards = set()
        self._shop_floor = -1
        self._shop_tried = set()
        self._event_key = None
        self._event_counts = {}

    def _ensure_state(self):
        if not getattr(self, "_state_ready", False) or self._event_counts is None:
            self._reset_run_state()

    @staticmethod
    def _legal_actions(observation):
        rows = observation.get("legalActions") or []
        return [a for a in rows if isinstance(a, dict)]

    # ------------------------------------------------------------------
    # Shared heuristics
    # ------------------------------------------------------------------
    @staticmethod
    def _has_power(entity, key):
        if not isinstance(entity, dict):
            return False
        for p in entity.get("powers") or []:
            blob = "{0}{1}".format(p.get("id") or "", p.get("name") or "").lower()
            if key.lower() in blob:
                return True
        return False

    @staticmethod
    def _deck_counts(ctx):
        counts = {}
        for c in ctx.master_deck or []:
            if not isinstance(c, dict):
                continue
            key = c.get("id") or c.get("name") or c.get("cardInstanceId")
            if key:
                counts[key] = counts.get(key, 0) + 1
        return counts

    def _deck_has_junk(self, ctx):
        for c in ctx.master_deck or []:
            if not isinstance(c, dict):
                continue
            try:
                feats = parse_card_features(c)
                if feats.is_curse_or_status:
                    return True
            except Exception:
                t = str(c.get("type") or c.get("cardType") or "").lower()
                if "curse" in t or "status" in t:
                    return True
        return False

    def _has_upgradable(self, ctx):
        for c in ctx.master_deck or []:
            if not isinstance(c, dict):
                continue
            t = str(c.get("type") or c.get("cardType") or "").lower()
            if "curse" in t or "status" in t or "relic" in t:
                continue
            up = c.get("upgraded")
            if up is None:
                up = c.get("upgrade", 0)
            if not up:
                return True
        return False

    def _fight_length_bonus(self, ctx):
        total = 0.0
        enemies = ctx.living_enemies or ctx.enemies or []
        for e in enemies:
            try:
                total += effective_hp(e)
            except Exception:
                if isinstance(e, dict):
                    total += e.get("hp") or 0
        if total >= 80:
            return 20.0
        if total >= 40:
            return 12.0
        return 6.0

    def _card_value(self, cand):
        if not isinstance(cand, dict):
            return 5.0
        if isinstance(cand.get("cards"), list) and cand["cards"]:
            vals = [self._card_value(c) for c in cand["cards"]]
            return sum(vals) / float(len(vals)) + 5.0
        try:
            feats = parse_card_features(cand)
        except Exception:
            feats = None
        if feats is None:
            return 5.0
        if feats.is_curse_or_status:
            return -60.0
        v = 10.0
        v += (feats.total_damage or 0) * 0.5
        v += (feats.block or 0) * 0.5
        v += (feats.draw or 0) * 5.0
        v += (feats.energy_gain or 0) * 6.0
        v += (feats.heal or 0) * 0.3
        if feats.gain_strength or feats.gain_dexterity or feats.gain_focus:
            v += 8.0
        if feats.apply_vulnerable:
            v += 6.0
        if feats.apply_weak:
            v += 4.0
        if feats.star_gain:
            v += 5.0
        if feats.unplayable and not feats.is_curse_or_status:
            v -= 5.0
        return v

    def _card_pick_score(self, ctx, action):
        try:
            card = card_for_action(ctx, action) or {}
        except Exception:
            card = action.get("params") or {}
        try:
            feats = parse_card_features(card)
        except Exception:
            return 8.0
        if feats.is_curse_or_status:
            return -100.0
        score = 22.0
        score += (feats.total_damage or 0) * 0.5
        score += (feats.block or 0) * 0.7
        score += (feats.heal or 0) * 0.4
        score += (feats.draw or 0) * 6.0
        score += (feats.energy_gain or 0) * 8.0
        if feats.apply_vulnerable:
            score += 10.0
        if feats.apply_weak:
            score += 8.0
        if feats.apply_poison:
            score += 6.0
        if feats.gain_strength or feats.gain_dexterity or feats.gain_focus:
            score += 12.0
        if feats.star_gain:
            score += 8.0
        if feats.is_x_cost:
            score += 4.0
        if feats.exhausts and not feats.total_damage and not feats.block:
            score -= 6.0
        if (feats.energy_cost or 0) >= 3:
            score -= 5.0
        counts = self._deck_counts(ctx)
        key = card.get("id") or card.get("name")
        if key and counts.get(key, 0) >= 2:
            score -= 10.0
        if len(ctx.master_deck or []) >= 20:
            score -= 4.0
        return float(score)

    # ------------------------------------------------------------------
    # Combat
    # ------------------------------------------------------------------
    def _score_play(self, ctx, action, unblocked):
        score = 6.0
        try:
            card = card_for_action(ctx, action) or {}
        except Exception:
            card = {}
        feats = None
        try:
            feats = parse_card_features(card)
        except Exception:
            feats = None
        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        if feats is not None:
            dmg = feats.total_damage or 0
            eff_dmg = dmg
            if dmg > 0 and target is not None:
                if self._has_power(target, "vulnerable"):
                    eff_dmg = dmg * 1.5
                if self._has_power(target, "weak"):
                    eff_dmg = eff_dmg * 0.75
                try:
                    if feats.can_kill(target):
                        score += 120.0
                except Exception:
                    pass
            if eff_dmg > 0:
                cost = max(feats.energy_cost or 0, 1)
                score += eff_dmg * 1.2 + (eff_dmg / cost) * 6.0
                if feats.is_aoe:
                    score += 12.0
            blk = feats.block or 0
            if blk > 0:
                need = max(float(unblocked), 1.0)
                score += min(blk, need) * 2.0
                if blk > need * 1.5:
                    score -= 8.0
                if unblocked >= (ctx.hp or 1) * 0.6:
                    score += 25.0
            heal = feats.heal or 0
            if heal:
                ratio = ctx.hp_ratio if ctx.hp_ratio is not None else 1.0
                score += heal * (1.0 if ratio < 0.55 else 0.3)
            score += (feats.draw or 0) * 6.0
            score += (feats.energy_gain or 0) * 8.0
            sg = feats.star_gain or 0
            if sg:
                stars = ctx.stars or 0
                score += sg * (6.0 if stars < 6 else 2.0)
            if feats.apply_vulnerable:
                score += 18.0
            if feats.apply_weak:
                score += 15.0 if unblocked > 12 else 8.0
            if feats.apply_poison:
                score += 10.0
            if feats.gain_strength or feats.gain_dexterity or feats.gain_focus:
                score += self._fight_length_bonus(ctx)
            if feats.exhausts and not dmg and not blk:
                score -= 6.0
            if feats.is_x_cost and not dmg and not blk:
                score -= 4.0
            sc = feats.star_cost or 0
            if sc and (ctx.stars or 0) <= sc:
                score -= 3.0
        return float(score)

    def _score_potion(self, ctx, action, unblocked):
        params = action.get("params") or {}
        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        text = ""
        for key in ("renderedDesc", "desc", "description", "text"):
            val = params.get(key)
            if val:
                text = str(val)
                break
        if not text:
            text = str(params.get("id") or params.get("name") or "")
        eff = None
        if text:
            try:
                eff = parse_effect_text(text)
            except Exception:
                eff = None
        score = 16.0
        if eff is not None:
            dmg = getattr(eff, "damage", 0) or 0
            if dmg and target is not None:
                try:
                    if dmg >= effective_hp(target):
                        score += 110.0
                except Exception:
                    pass
                score += dmg * 1.0
            blk = getattr(eff, "block", 0) or 0
            if blk:
                score += min(blk, max(float(unblocked), 1.0)) * 1.3
            heal = getattr(eff, "heal", 0) or 0
            if heal:
                ratio = ctx.hp_ratio if ctx.hp_ratio is not None else 1.0
                score += heal * (1.0 if ratio < 0.55 else 0.3)
            score += (getattr(eff, "draw", 0) or 0) * 5.0
            score += (getattr(eff, "energy_gain", 0) or 0) * 8.0
            if getattr(eff, "aoe", 0):
                score += 8.0
        threat = 0.0
        for e in ctx.living_enemies or ctx.enemies or []:
            try:
                threat += effective_hp(e)
            except Exception:
                if isinstance(e, dict):
                    threat += e.get("hp") or 0
        if threat < 25:
            score -= 8.0
        ratio = ctx.hp_ratio if ctx.hp_ratio is not None else 1.0
        if ratio < 0.35 and unblocked > 0:
            score += 10.0
        return float(score)

    def _combat_summary(self, ctx, action, unblocked):
        kind = str(action.get("kind") or "")
        if kind == "play_card":
            try:
                card = card_for_action(ctx, action) or {}
            except Exception:
                card = {}
            name = (
                card.get("name") or (action.get("params") or {}).get("name") or "卡牌"
            )
            try:
                feats = parse_card_features(card)
            except Exception:
                feats = None
            reason = "高效利用费用"
            try:
                tgt = target_enemy_for_action(ctx, action)
                if feats is not None and tgt is not None and feats.can_kill(tgt):
                    reason = "击杀「{0}」终结威胁".format(tgt.get("name") or "敌人")
            except Exception:
                pass
            if reason == "高效利用费用" and feats is not None:
                if feats.block and unblocked > 0:
                    reason = "补足格挡抵御约{0}点来袭伤害".format(unblocked)
                elif feats.is_aoe and feats.total_damage:
                    reason = "群体伤害清场"
                elif feats.apply_vulnerable:
                    reason = "施加易伤放大后续输出"
                elif feats.apply_weak:
                    reason = "施加虚弱降低敌方威胁"
                elif feats.gain_strength or feats.gain_dexterity or feats.gain_focus:
                    reason = "获取成长，利于长线作战"
                elif feats.star_gain:
                    reason = "补充星辰资源"
            return "打出「{0}」：{1}".format(name, reason)
        if kind == "use_potion":
            params = action.get("params") or {}
            name = params.get("name") or params.get("id") or "药水"
            return "饮用「{0}」：关键时刻转化资源".format(name)
        if kind == "end_turn":
            return "结束回合：无更优出牌，保留手牌应对攻势"
        if kind == "drop_potion":
            return "丢弃药水：腾出槽位"
        return "执行动作：{0}".format(kind)

    def decide_combat(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无合法战斗动作")
        player = observation.get("player") or {}
        enemies = list(ctx.enemies or [])
        try:
            unblocked = unblocked_damage(player, enemies)
        except Exception:
            unblocked = 0
        scored = []
        for a in actions:
            kind = str(a.get("kind") or "")
            try:
                if kind == "play_card":
                    s = self._score_play(ctx, a, unblocked)
                elif kind == "use_potion":
                    s = self._score_potion(ctx, a, unblocked)
                elif kind == "drop_potion":
                    s = -60.0
                elif kind == "end_turn":
                    s = 2.0 - min(float(unblocked), 30.0) * 0.25
                else:
                    s = 4.0
            except Exception:
                s = 3.0
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        best_action = scored[0][0]
        return choose_action(
            best_action,
            summary=self._combat_summary(ctx, best_action, unblocked),
            scored=scored[:3],
        )

    # ------------------------------------------------------------------
    # Card reward screen
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无卡牌奖励动作")
        scored = []
        best_card = None
        best_card_score = -999.0
        for a in actions:
            if str(a.get("kind") or "") == "card_take":
                s = self._card_pick_score(ctx, a)
                scored.append((a, s))
                if s > best_card_score:
                    best_card_score = s
                    best_card = a
        skip_score = 35.0 if (best_card is None or best_card_score < 25.0) else 3.0
        for a in actions:
            kind = str(a.get("kind") or "")
            if kind == "card_alternative":
                try:
                    cat = classify_card_alternative(a)
                except Exception:
                    cat = ""
                s = skip_score if cat == "skip" else 6.0
                scored.append((a, float(s)))
            elif kind != "card_take":
                scored.append((a, 0.0))
        scored.sort(key=lambda pair: -pair[1])
        best = scored[0][0]
        if str(best.get("kind") or "") == "card_alternative":
            try:
                cat = classify_card_alternative(best)
            except Exception:
                cat = ""
            if cat == "skip":
                # Anti-loop: remember this floor's card reward was skipped.
                self._skipped_card_rewards.add((ctx.act_index, ctx.total_floor))
                summary = "跳过本次卡牌奖励：候选卡质量不足"
            else:
                summary = "选择卡牌奖励的替代选项"
        else:
            try:
                card = card_for_action(ctx, best) or {}
            except Exception:
                card = best.get("params") or {}
            name = card.get("name") or card.get("name") or "卡牌"
            summary = "拿取「{0}」：补充卡组强度".format(name)
        return choose_action(best, summary=summary, scored=scored[:3])

    # ------------------------------------------------------------------
    # Reward screen
    # ------------------------------------------------------------------
    @staticmethod
    def _reward_category(action):
        try:
            cat = str(classify_reward_action(action) or "").lower()
        except Exception:
            cat = ""
        if cat in ("gold", "card", "potion", "relic", "skip"):
            return cat
        p = str((action.get("params") or {}).get("type") or "").lower()
        if "gold" in p:
            return "gold"
        if "relic" in p:
            return "relic"
        if "potion" in p:
            return "potion"
        if "card" in p:
            return "card"
        return "other"

    def decide_reward(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无可用奖励动作")
        key = (ctx.act_index, ctx.total_floor)
        slots = ctx.open_potion_slots or ()
        scored = []
        for a in actions:
            kind = str(a.get("kind") or "")
            if kind == "reward_skip":
                s = 1.0
            elif kind == "reward_take":
                cat = self._reward_category(a)
                if cat == "card":
                    # Anti-loop: never reopen a card reward skipped this floor.
                    s = -500.0 if key in self._skipped_card_rewards else 45.0
                elif cat == "relic":
                    s = 95.0
                elif cat == "potion":
                    s = 65.0 if slots else 18.0
                elif cat == "gold":
                    g = (a.get("params") or {}).get("gold") or 0
                    s = 70.0 + min(g, 150) * 0.1
                else:
                    s = 40.0
            else:
                s = 0.0
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        best = scored[0][0]
        cat = self._reward_category(best)
        summary_map = {
            "relic": "拾取遗物：提升战力与容错",
            "gold": "拾取金币：为商店与移除服务蓄力",
            "potion": "拾取药水：留给关键战斗",
            "card": "查看卡牌奖励：挑选补强卡",
            "skip": "跳过剩余奖励",
        }
        summary = summary_map.get(cat, "处理奖励界面")
        return choose_action(best, summary=summary, scored=scored[:3])

    # ------------------------------------------------------------------
    # Map
    # ------------------------------------------------------------------
    def decide_map(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无路线动作")
        map_actions = [a for a in actions if str(a.get("kind") or "") == "map_go"]
        if not map_actions:
            map_actions = actions
        hp = ctx.hp_ratio if ctx.hp_ratio is not None else 1.0
        weights = {
            "Monster": 8.0,
            "Elite": 22.0 if hp > 0.7 else (6.0 if hp > 0.45 else -12.0),
            "RestSite": 32.0 if hp < 0.5 else 10.0,
            "Shop": 15.0 if (ctx.gold or 0) >= 150 else 6.0,
            "Treasure": 12.0,
            "Unknown": 3.0 if hp > 0.6 else -5.0,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }
        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None
        scored = []
        for a in map_actions:
            p = a.get("params") or {}
            col = p.get("col")
            row = p.get("row")
            ntype = str(p.get("type") or "")
            s = 0.0
            if graph is not None and col is not None and row is not None:
                try:
                    s += graph.best_path_score(col, row, weights)
                except Exception:
                    pass
            s += weights.get(ntype, 0.0) * 0.4
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        best = scored[0][0]
        ntype = str((best.get("params") or {}).get("type") or "下一")
        summary = "前往{0}节点（HP {1}/{2}，金币 {3}）".format(
            ntype, ctx.hp, ctx.max_hp, ctx.gold
        )
        return choose_action(best, summary=summary, scored=scored[:3])

    # ------------------------------------------------------------------
    # Shop
    # ------------------------------------------------------------------
    def decide_shop(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店无可用动作")
        if ctx.total_floor != self._shop_floor:
            self._shop_floor = ctx.total_floor
            self._shop_tried = set()
        gold = ctx.gold or 0
        junk = self._deck_has_junk(ctx)
        slots = ctx.open_potion_slots or ()
        scored = []
        for a in actions:
            kind = str(a.get("kind") or "")
            handle = str(a.get("handle") or a.get("actionId"))
            if kind == "shop_leave":
                scored.append((a, 0.0))
                continue
            if handle in self._shop_tried:
                scored.append((a, -2000.0))
                continue
            try:
                cat = str(classify_shop_action(a) or "").lower()
            except Exception:
                cat = "other"
            p = a.get("params") or {}
            cost = p.get("cost")
            cost = float(cost) if isinstance(cost, (int, float)) else 9999.0
            if cat == "card_removal":
                if junk and gold >= cost:
                    s = 85.0
                elif gold >= cost + 50:
                    s = 55.0
                elif gold >= cost:
                    s = 30.0
                else:
                    s = -1.0
            elif cat == "relic":
                if gold >= cost:
                    s = 78.0 if gold - cost >= 30 else 45.0
                else:
                    s = -1.0
            elif cat == "card":
                s = self._card_pick_score(ctx, a) + 12.0 if gold >= cost else -1.0
            elif cat == "potion":
                s = 55.0 if (slots and gold >= cost) else -1.0
            else:
                s = 20.0 if gold >= cost else -1.0
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        best = scored[0][0]
        if str(best.get("kind") or "") == "shop_buy":
            self._shop_tried.add(str(best.get("handle") or best.get("actionId")))
        try:
            cat = str(classify_shop_action(best) or "").lower()
        except Exception:
            cat = ""
        summary_map = {
            "card_removal": "购买卡牌移除服务：净化卡组",
            "relic": "购买遗物：长期战力投资",
            "card": "购买卡牌：补强卡组",
            "potion": "购买药水：存入空槽备用",
        }
        summary = summary_map.get(cat, "离开商店：无划算商品或金币不足")
        return choose_action(best, summary=summary, scored=scored[:3])

    # ------------------------------------------------------------------
    # Rest site
    # ------------------------------------------------------------------
    def decide_rest(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无休息点选项")
        hp = ctx.hp_ratio if ctx.hp_ratio is not None else 1.0
        upgradable = self._has_upgradable(ctx)
        scored = []
        for a in actions:
            try:
                cat = str(classify_rest_action(a) or "").lower()
            except Exception:
                cat = ""
            if "leave" in cat:
                s = 0.0
            elif "rest" in cat or "sleep" in cat:
                s = 40.0 + (1.0 - hp) * 130.0
            elif "smith" in cat or "upgrade" in cat:
                s = 72.0 if upgradable else -1.0
            elif "dig" in cat or "lift" in cat or "key" in cat:
                s = 45.0
            else:
                s = 35.0
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        best = scored[0][0]
        try:
            cat = str(classify_rest_action(best) or "").lower()
        except Exception:
            cat = ""
        if "rest" in cat or "sleep" in cat:
            summary = "休息：回复生命，保障续航（HP {0}/{1}）".format(
                ctx.hp, ctx.max_hp
            )
        elif "smith" in cat or "upgrade" in cat:
            summary = "锻造：升级核心卡牌提升战力"
        else:
            summary = "选择营地选项"
        return choose_action(best, summary=summary, scored=scored[:3])

    # ------------------------------------------------------------------
    # Event
    # ------------------------------------------------------------------
    def _score_event_choice(self, action):
        params = action.get("params") or {}
        text = " ".join(
            str(params.get(k) or "")
            for k in ("title", "description", "renderedDesc", "text", "desc")
        )
        s = 40.0
        if text.strip():
            try:
                eff = parse_effect_text(text)
            except Exception:
                eff = None
            if eff is not None:
                s += (getattr(eff, "gold_gain", 0) or 0) * 0.5
                s += (getattr(eff, "heal", 0) or 0) * 0.4
                s += (getattr(eff, "max_hp_gain", 0) or 0) * 0.6
                s += (getattr(eff, "draw", 0) or 0) * 5.0
                s += (getattr(eff, "energy_gain", 0) or 0) * 5.0
                if getattr(eff, "obtain_relic", 0):
                    s += 25.0
                if getattr(eff, "obtain_card", 0):
                    s += 10.0
                if getattr(eff, "obtain_potion", 0):
                    s += 8.0
                if getattr(eff, "upgrade_card", 0):
                    s += 12.0
                if getattr(eff, "remove_card", 0):
                    s += 15.0
                s -= (getattr(eff, "curse_risk", 0) or 0) * 25.0
                s -= (getattr(eff, "hp_loss", 0) or 0) * 0.5
                s -= (getattr(eff, "gold_loss", 0) or 0) * 0.4
                s -= (getattr(eff, "max_hp_loss", 0) or 0) * 0.8
        low = text.lower()
        if "leave" in low or "exit" in low or "离开" in text:
            s = max(s, 28.0)
        return float(s)

    def decide_event(self, observation: dict):
        self._ensure_state()
        ctx = extract_context(observation)
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无事件选项")
        key = (
            ctx.act_index,
            ctx.total_floor,
            str(ctx.encounter_id or observation.get("encounterId") or ""),
        )
        if key != self._event_key:
            self._event_key = key
            self._event_counts = {}
        scored = []
        for a in actions:
            if str(a.get("kind") or "") != "event_choose":
                scored.append((a, 25.0))
                continue
            h = str(a.get("handle") or a.get("actionId"))
            if self._event_counts.get(h, 0) >= 2:
                scored.append((a, -2000.0))
                continue
            scored.append((a, self._score_event_choice(a)))
        scored.sort(key=lambda pair: -pair[1])
        best = scored[0][0]
        if str(best.get("kind") or "") == "event_choose":
            h = str(best.get("handle") or best.get("actionId"))
            self._event_counts[h] = self._event_counts.get(h, 0) + 1
        title = (best.get("params") or {}).get("title") or "事件选项"
        summary = "选择事件选项「{0}」：收益与风险权衡".format(title)
        return choose_action(best, summary=summary, scored=scored[:3])

    # ------------------------------------------------------------------
    # Treasure / act transition
    # ------------------------------------------------------------------
    def decide_treasure(self, observation: dict):
        self._ensure_state()
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无宝箱动作")
        scored = []
        for i, a in enumerate(actions):
            if str(a.get("kind") or "") == "treasure_open":
                s = 100.0
            else:
                s = 10.0 - i * 0.1
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        return choose_action(
            scored[0][0], summary="开启宝箱：获取额外资源", scored=scored[:3]
        )

    def decide_act(self, observation: dict):
        self._ensure_state()
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无推进动作")
        scored = []
        for i, a in enumerate(actions):
            if str(a.get("kind") or "") == "act_proceed":
                s = 100.0
            else:
                s = 10.0 - i * 0.1
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        return choose_action(
            scored[0][0], summary="继续推进：进入下一阶段", scored=scored[:3]
        )

    # ------------------------------------------------------------------
    # Fallback phase
    # ------------------------------------------------------------------
    def decide_other(self, observation: dict):
        self._ensure_state()
        actions = self._legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation)
        scored = []
        for i, a in enumerate(actions):
            kind = str(a.get("kind") or "")
            s = 50.0 - i
            if kind in (
                "act_proceed",
                "treasure_open",
                "shop_leave",
                "reward_skip",
                "map_go",
                "event_choose",
            ):
                s += 10.0
            scored.append((a, float(s)))
        scored.sort(key=lambda pair: -pair[1])
        return choose_action(
            scored[0][0], summary="选择推进类动作以继续流程", scored=scored[:3]
        )

    # ------------------------------------------------------------------
    # Selection screens (hand / grid / pile / choose-one / bundle)
    # ------------------------------------------------------------------
    def decide_selection(self, observation: dict, scope: dict = None):
        scope = scope or observation.get("selectionScope") or {}
        candidates = scope.get("candidates") or []
        lo = scope.get("min")
        hi = scope.get("max")
        if not isinstance(lo, int) or lo < 0:
            lo = 1
        if not isinstance(hi, int) or hi < 0:
            hi = len(candidates)
        intent = ""
        try:
            intent = str(classify_selection_intent(scope) or "")
        except Exception:
            intent = ""
        text = (str(scope.get("prompt") or "") + " " + intent).lower()
        discard_mode = any(k in text for k in ("弃置", "弃牌", "discard"))
        exhaust_mode = any(k in text for k in ("消耗", "exhaust"))
        vals = []
        for c in candidates:
            if isinstance(c, dict):
                vals.append((c.get("index"), self._card_value(c)))
            else:
                vals.append((None, 5.0))
        if discard_mode or exhaust_mode:
            order = sorted(vals, key=lambda x: (x[1], x[0] if x[0] is not None else 0))
        else:
            order = sorted(vals, key=lambda x: (-x[1], x[0] if x[0] is not None else 0))
        ranked = [i for i, _ in order if i is not None]
        n = lo
        if lo == 0:
            if discard_mode or exhaust_mode:
                n = sum(1 for _, v in order if v <= -30.0)
            else:
                n = 1 if any(v > 0.0 for _, v in order) else 0
        n = max(0, min(n, hi, len(ranked)))
        picked = ranked[:n]
        mode_txt = (
            "丢弃/消耗低价值牌"
            if (discard_mode or exhaust_mode)
            else "优先保留/获取高价值牌"
        )
        summary = "选择{0}张：{1}".format(len(picked), mode_txt)
        return make_selection_decision(
            scope, picked, prefer_cancel=False, prefer_min=True, summary=summary
        )


ALGORITHMS = {
    "regent_a0_kimi_k3": (
        lambda params: RegentA0K3Bot(),
        {
            "display_name": "储君A0 · Kimi-K3",
            "family": "Regent-A0",
            "color": "#f472b6",
            "version": "1.0.0",
            "description": "储君A0策略Bot：星辰资源管理、格挡时机判断、精英路线规划与防循环奖励处理。",
        },
    ),
}
