"""储君A0 · GLM-5.3 — REGENT Ascension 0 arena bot (regent_a0_glm_5_3).

Character / Ascension specialization:
- Character: REGENT, Ascension 0, starting relic Divine Right (grants opening
  Stars, which are managed as a currency fully separate from energy).
- Combat economy: cheap damage/block first; stockpile Stars early via
  star-gain cards and spend them on high-impact star-cost plays (Sovereign
  Blade style finishers) when damage is decisive or the fight is long.
- Scaling plan: Forge/Sovereign Blade long-fight scaling — Strength and star
  generation are weighted heavily in turns 1-2; Vulnerable is applied before
  damage bursts; lethal checks run on every attack action.
- Route appetite: moderate — value Shop/Treasure/RestSite, engage Elite only
  above ~55% HP, prefer RestSite near the boss.
- Healing/removal priorities: rest-heal below ~70% HP; remove Strikes,
  Defends and curses at shops first; upgrade scaling cards when healthy.
- Consumable policy: potions saved for lethal closes, big blocks or large
  heals; never hoarded when one potion ends a fight.
- Selection intent: discard/exhaust worst cards first, pick best cards on
  choose/keep screens, cancel optional selections when every option hurts.
"""

from __future__ import annotations

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    card_for_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    classify_shop_action,
    choose_action,
    effective_hp,
    extract_context,
    group_actions,
    make_selection_decision,
    MapGraph,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)

_NODE_TYPE_CN = {
    "RestSite": "休息点",
    "Shop": "商店",
    "Treasure": "宝藏",
    "Monster": "普通战斗",
    "Elite": "精英战斗",
    "Unknown": "未知房间",
    "Boss": "首领",
    "SecondBoss": "次级首领",
}

_JUNK_TOKENS = ("strike", "defend", "打击", "防御", "基础", "打击牌")


class RegentA0GLM53Bot(BaseArenaBot):
    """REGENT A0 bot: star-economy aware combat, moderate-risk routing."""

    _OTHER_KIND_SCORE = {
        "act_proceed": 20.0,
        "map_go": 18.0,
        "treasure_open": 18.0,
        "play_card": 10.0,
        "card_take": 10.0,
        "reward_take": 10.0,
        "rest_choose": 10.0,
        "event_choose": 10.0,
        "use_potion": 5.0,
        "shop_buy": 5.0,
        "card_alternative": 2.0,
        "end_turn": 0.0,
        "reward_skip": 1.0,
        "shop_leave": 1.0,
        "drop_potion": -40.0,
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._reset_run_state()

    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._reset_run_state()

    def _reset_run_state(self) -> None:
        self._skipped_card_rewards: set = set()
        self._event_tried: set = set()
        self._shop_attempted: set = set()

    # ------------------------------------------------------------------
    # Generic scoring / selection plumbing
    # ------------------------------------------------------------------

    def _sorted_scored(self, scored):
        cleaned = []
        seen = set()
        for act, sc in scored:
            if not isinstance(act, dict):
                continue
            try:
                val = float(sc)
            except (TypeError, ValueError):
                val = 0.0
            if not math.isfinite(val):
                val = 0.0
            aid = act.get("actionId")
            if aid is not None:
                if aid in seen:
                    continue
                seen.add(aid)
            cleaned.append((act, val))
        cleaned.sort(key=lambda p: (-p[1], p[0].get("actionId") or 0))
        return cleaned

    def _choose_scored(self, observation, scored, summary_fn):
        ranked = self._sorted_scored(scored)
        if not ranked:
            return safe_fallback_decision(observation)
        chosen = ranked[0][0]
        try:
            summary = summary_fn(chosen)
        except Exception:
            summary = "选择当前最优行动"
        return choose_action(chosen, summary=summary, scored=ranked[:3])

    # ------------------------------------------------------------------
    # Card / effect valuation
    # ------------------------------------------------------------------

    def _feats_value(self, f) -> float:
        v = 6.0
        v += (f.total_damage or 0) * 0.5
        v += (f.block or 0) * 0.4
        v += (f.draw or 0) * 3.0
        v += (f.energy_gain or 0) * 5.0
        v += (f.star_gain or 0) * 2.5
        if f.gain_strength:
            v += 8.0
        if f.gain_dexterity:
            v += 6.0
        if f.gain_focus:
            v += 4.0
        if f.apply_vulnerable:
            v += 5.0
        if f.apply_weak:
            v += 4.0
        v += (f.apply_poison or 0) * 0.8
        if f.is_curse_or_status:
            v -= 80.0
        if f.unplayable:
            v -= 15.0
        if (f.energy_cost or 0) >= 3 and not f.is_x_cost:
            v -= 4.0
        return v

    def _card_score(self, card) -> float:
        if not isinstance(card, dict):
            return 0.0
        try:
            f = parse_card_features(card)
        except Exception:
            return 0.0
        v = self._feats_value(f)
        rarity = (f.rarity or "").lower()
        v += {"rare": 22.0, "uncommon": 12.0, "common": 5.0}.get(rarity, 4.0)
        if f.exhausts:
            v -= 3.0
        return v

    def _is_junk(self, card) -> bool:
        if not isinstance(card, dict):
            return False
        try:
            f = parse_card_features(card)
            if f.is_curse_or_status:
                return True
        except Exception:
            pass
        name = str(card.get("name") or card.get("id") or "").lower()
        return any(tok in name for tok in _JUNK_TOKENS)

    def _has_upgrade_target(self, ctx) -> bool:
        for c in ctx.master_deck or ():
            if not isinstance(c, dict) or self._is_junk(c):
                continue
            up = c.get("upgraded") or c.get("upgrade") or 0
            if up in (0, None, False):
                try:
                    if self._card_score(c) >= 12.0:
                        return True
                except Exception:
                    return True
        return False

    def _effect_score(self, eff) -> float:
        v = 0.0
        v += (eff.max_hp_gain or 0) * 3.0
        v += (eff.heal or 0) * 1.2
        v += (eff.gold_gain or 0) * 0.9
        v -= (eff.gold_loss or 0) * 1.0
        v -= (eff.hp_loss or 0) * 2.0
        v -= (eff.max_hp_loss or 0) * 3.0
        v += (eff.draw or 0) * 2.0
        v += (eff.energy_gain or 0) * 6.0
        v += (eff.upgrade_card or 0) * 18.0
        v += (eff.remove_card or 0) * 20.0
        v += (eff.transform_card or 0) * 14.0
        v -= (eff.curse_risk or 0) * 25.0
        if eff.obtain_relic:
            v += 40.0
        if eff.obtain_potion:
            v += 10.0
        if eff.obtain_card:
            v += 8.0
        if eff.aoe or eff.damage:
            v -= 15.0
        return v

    def _potion_for_action(self, ctx, action):
        params = action.get("params") or {}
        pid = params.get("id")
        for pot in ctx.potions or ():
            if not isinstance(pot, dict):
                continue
            if pid is not None and pot.get("id") == pid:
                return pot
            if params.get("slot") is not None and pot.get("slot") == params.get("slot"):
                return pot
        return params

    # ------------------------------------------------------------------
    # Combat
    # ------------------------------------------------------------------

    def decide_combat(self, observation: dict):
        try:
            return self._combat(observation)
        except Exception:
            return safe_fallback_decision(observation)

    def _score_play(self, ctx, action) -> float:
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not card:
            return -100.0
        try:
            f = parse_card_features(card)
        except Exception:
            return -60.0
        if f.unplayable or f.is_curse_or_status:
            return -100.0
        energy = ctx.energy or 0
        stars = ctx.stars or 0
        cost = f.energy_cost or 0
        if f.is_x_cost:
            if energy <= 0:
                return -95.0
            cost = 0
        if cost > energy:
            return -90.0
        if (f.star_cost or 0) > stars:
            return -90.0
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        score = 4.0 - cost
        if f.damage:
            if f.is_aoe:
                try:
                    if any(f.can_kill(e) for e in (ctx.living_enemies or ())):
                        return 210.0 + (f.total_damage or 0)
                except Exception:
                    pass
                score += 14.0 + (f.total_damage or 0) * 0.6 * max(
                    1, len(ctx.living_enemies or ())
                )
            else:
                if target is None:
                    return -85.0
                try:
                    if f.can_kill(target):
                        return 220.0 + (f.total_damage or 0)
                except Exception:
                    pass
                score += 10.0 + (f.total_damage or 0) * 1.1
                try:
                    if (f.total_damage or 0) >= effective_hp(target):
                        score += 25.0
                except Exception:
                    pass
        try:
            incoming = total_incoming_damage(ctx.enemies or ())
        except Exception:
            incoming = 0
        need = max(0, incoming - (ctx.block or 0))
        if f.block:
            score += min(f.block, need) * 2.0
            if need == 0:
                score -= 6.0
            elif f.block > need + 15:
                score -= 4.0
        if f.heal:
            missing = (ctx.max_hp or 0) - (ctx.hp or 0)
            score += min(f.heal, missing) * 0.7
        if f.draw:
            score += min(f.draw, 3) * 5.0
        if f.energy_gain:
            score += f.energy_gain * 8.0
        if f.star_gain:
            score += f.star_gain * (4.0 if stars < 3 else 1.5)
        if f.star_cost:
            if (f.total_damage or 0) >= 12 or (f.block or 0) >= 10:
                score += 6.0
            elif (ctx.turn or 1) < 2:
                score -= 8.0
        if f.gain_strength:
            score += 15.0 if (ctx.turn or 1) <= 2 else 6.0
        if f.gain_dexterity:
            score += 10.0 if (ctx.turn or 1) <= 2 else 5.0
        if f.gain_focus:
            score += 6.0
        if f.apply_vulnerable:
            score += 9.0
        if f.apply_weak:
            score += 7.0 if incoming >= 8 else 3.0
        if f.apply_poison:
            score += f.apply_poison * 1.2
        return score

    def _score_potion(self, ctx, action) -> float:
        potion = self._potion_for_action(ctx, action)
        try:
            eff = parse_effect_text(potion.get("renderedDesc") or "")
        except Exception:
            eff = None
        score = -18.0
        try:
            incoming = total_incoming_damage(ctx.enemies or ())
        except Exception:
            incoming = 0
        need = max(0, incoming - (ctx.block or 0))
        if eff is not None:
            if eff.damage:
                try:
                    if any(
                        effective_hp(e) <= eff.damage
                        for e in (ctx.living_enemies or ())
                    ):
                        return 180.0
                except Exception:
                    pass
                score += eff.damage * 1.2
            if eff.block:
                score += min(eff.block, need) * 1.5
            if eff.heal:
                missing = (ctx.max_hp or 0) - (ctx.hp or 0)
                if missing >= 10:
                    score += min(eff.heal, missing) * 1.0
                else:
                    score -= 10.0
            score += (eff.energy_gain or 0) * 8.0
            score += (eff.draw or 0) * 4.0
            if eff.obtain_card:
                score -= 3.0
            if eff.curse_risk:
                score -= 10.0
        if (ctx.hp_ratio or 1.0) < 0.6 or incoming >= 15:
            score += 4.0
        return score

    def _combat(self, observation):
        ctx = extract_context(observation)
        actions = observation.get("legalActions") or []
        if not actions:
            return safe_fallback_decision(observation)
        try:
            groups = group_actions(actions)
        except Exception:
            groups = {}
        scored = []
        for a in groups.get("play_card", []) or []:
            scored.append((a, self._score_play(ctx, a)))
        for a in groups.get("use_potion", []) or []:
            scored.append((a, self._score_potion(ctx, a)))
        for a in groups.get("drop_potion", []) or []:
            scored.append((a, -60.0))
        for a in groups.get("end_turn", []) or []:
            scored.append((a, -5.0))
        known = ("play_card", "use_potion", "drop_potion", "end_turn")
        for a in actions:
            if a.get("kind") not in known:
                scored.append((a, -40.0))
        if not scored:
            return safe_fallback_decision(observation)

        def summary_fn(chosen):
            kind = chosen.get("kind")
            if kind == "play_card":
                try:
                    card = card_for_action(ctx, chosen) or {}
                except Exception:
                    card = {}
                name = card.get("name") or "卡牌"
                try:
                    f = parse_card_features(card)
                except Exception:
                    f = None
                if f is not None:
                    if f.damage:
                        try:
                            target = target_enemy_for_action(ctx, chosen)
                            if target is not None and f.can_kill(target):
                                return f"打出「{name}」直接斩杀目标敌人"
                        except Exception:
                            pass
                        if f.is_aoe:
                            return f"打出「{name}」对全体敌人造成范围伤害"
                        return f"打出「{name}」施加 {f.total_damage} 点伤害"
                    if f.block:
                        return f"打出「{name}」获取 {f.block} 点格挡抵挡攻击"
                    if f.star_gain:
                        return f"打出「{name}」囤积星辉支撑后续爆发"
                    if f.gain_strength or f.gain_dexterity:
                        return f"打出「{name}」建立长期增益"
                    return f"打出「{name}」获取资源优势"
                return f"打出「{name}」"
            if kind == "use_potion":
                return "使用药水扭转战局"
            if kind == "drop_potion":
                return "丢弃药水腾出槽位"
            return "结束回合，保存资源"

        return self._choose_scored(observation, scored, summary_fn)

    # ------------------------------------------------------------------
    # Card reward screen
    # ------------------------------------------------------------------

    def decide_card_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            scored = []
            for a in actions:
                kind = a.get("kind", "")
                if kind == "card_take":
                    try:
                        card = card_for_action(ctx, a) or (a.get("params") or {})
                    except Exception:
                        card = a.get("params") or {}
                    scored.append((a, self._card_score(card)))
                elif kind == "card_alternative":
                    try:
                        alt = classify_card_alternative(a)
                    except Exception:
                        alt = "other"
                    scored.append((a, 9.0 if alt == "skip" else 4.0))
                else:
                    scored.append((a, -1.0))
            ranked = self._sorted_scored(scored)
            if not ranked:
                return safe_fallback_decision(observation)
            chosen = ranked[0][0]

            def summary_fn(_c):
                if chosen.get("kind") == "card_alternative":
                    return "卡牌奖励质量不足，跳过本次奖励"
                try:
                    card = card_for_action(ctx, chosen) or (chosen.get("params") or {})
                except Exception:
                    card = chosen.get("params") or {}
                return f"选取卡牌「{card.get('name') or chosen.get('params', {}).get('name') or '新卡'}」补充卡组"

            if chosen.get("kind") == "card_alternative":
                try:
                    if classify_card_alternative(chosen) == "skip":
                        self._skipped_card_rewards.add((ctx.act_index, ctx.total_floor))
                except Exception:
                    self._skipped_card_rewards.add((ctx.act_index, ctx.total_floor))
            return choose_action(chosen, summary=summary_fn(chosen), scored=ranked[:3])
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Reward screen
    # ------------------------------------------------------------------

    def decide_reward(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            floor_key = (ctx.act_index, ctx.total_floor)
            scored = []
            for a in actions:
                kind = a.get("kind", "")
                if kind == "reward_take":
                    p = a.get("params") or {}
                    t = str(p.get("type") or "")
                    if "Card" in t:
                        s = -500.0 if floor_key in self._skipped_card_rewards else 25.0
                    elif "Gold" in t or p.get("gold"):
                        try:
                            gold = float(p.get("gold") or 0)
                        except (TypeError, ValueError):
                            gold = 0.0
                        s = min(gold, 40.0) * 0.9 + 8.0
                    elif "Relic" in t:
                        s = 60.0
                    elif "Potion" in t:
                        s = 22.0 if ctx.open_potion_slots else 3.0
                    else:
                        s = 28.0
                elif kind == "reward_skip":
                    s = 0.5
                else:
                    s = -1.0
                scored.append((a, s))

            def summary_fn(chosen):
                if chosen.get("kind") == "reward_skip":
                    return "放弃剩余奖励，继续前进"
                p = chosen.get("params") or {}
                t = str(p.get("type") or "")
                if "Gold" in t:
                    return f"拾取 {p.get('gold', 0)} 金币"
                if "Relic" in t:
                    return "拾取遗物，强化长期战力"
                if "Potion" in t:
                    return "拾取药水，补充消耗品"
                if "Card" in t:
                    return "查看卡牌奖励"
                return "拾取奖励"

            return self._choose_scored(observation, scored, summary_fn)
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Map
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            low_hp = (ctx.hp_ratio or 1.0) < 0.55
            try:
                mg = MapGraph.from_observation(observation)
            except Exception:
                mg = None
            weights = {
                "RestSite": 6.0 if low_hp else 3.0,
                "Shop": 2.0 if (ctx.gold or 0) >= 120 else 1.0,
                "Treasure": 2.5,
                "Monster": 1.0,
                "Elite": -2.0 if low_hp else 1.5,
                "Unknown": 1.0,
                "Boss": 0.0,
            }
            node_bonus = {
                "RestSite": 3.0,
                "Shop": 1.5,
                "Treasure": 2.0,
                "Monster": 1.0,
                "Elite": -1.0 if low_hp else 1.0,
                "Unknown": 0.5,
            }
            scored = []
            for a in actions:
                kind = a.get("kind", "")
                if kind != "map_go":
                    scored.append((a, 0.0))
                    continue
                p = a.get("params") or {}
                col, row = p.get("col"), p.get("row")
                t = str(p.get("type") or "")
                s = 5.0 + node_bonus.get(t, 0.0)
                if mg is not None and col is not None and row is not None:
                    try:
                        s += mg.best_path_score(col, row, weights)
                    except Exception:
                        pass
                scored.append((a, s))

            def summary_fn(chosen):
                p = chosen.get("params") or {}
                t = str(p.get("type") or "")
                return f"前往{_NODE_TYPE_CN.get(t, '下一')}节点"

            return self._choose_scored(observation, scored, summary_fn)
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Shop
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            gold = ctx.gold or 0
            floor_key = (ctx.act_index, ctx.total_floor)
            try:
                junk_count = sum(1 for c in (ctx.master_deck or ()) if self._is_junk(c))
            except Exception:
                junk_count = 0
            scored = []
            for a in actions:
                kind = a.get("kind", "")
                if kind == "shop_buy":
                    p = a.get("params") or {}
                    try:
                        cost = float(p.get("cost") or 0)
                    except (TypeError, ValueError):
                        cost = 0.0
                    key = floor_key + (a.get("actionId"),)
                    if key in self._shop_attempted:
                        scored.append((a, -300.0))
                        continue
                    try:
                        cat = classify_shop_action(a)
                    except Exception:
                        cat = "other"
                    if cost > gold:
                        s = -100.0
                    elif cat == "card_removal":
                        s = (60.0 + 6.0 * min(junk_count, 5)) if junk_count else 8.0
                    elif cat == "relic":
                        s = 55.0 - cost * 0.3
                    elif cat == "potion":
                        s = (24.0 - cost * 0.4) if ctx.open_potion_slots else -60.0
                    elif cat == "card":
                        try:
                            card = card_for_action(ctx, a) or p
                        except Exception:
                            card = p
                        s = self._card_score(card) + 12.0 - cost * 0.3
                    else:
                        s = 3.0
                    if 0 < cost <= gold and gold - cost < 40:
                        s -= 12.0
                elif kind == "shop_leave":
                    s = 2.0
                else:
                    s = 1.0
                scored.append((a, s))
            ranked = self._sorted_scored(scored)
            if not ranked:
                return safe_fallback_decision(observation)
            chosen = ranked[0][0]
            if chosen.get("kind") == "shop_buy":
                self._shop_attempted.add(floor_key + (chosen.get("actionId"),))

            def summary_fn(c):
                if c.get("kind") == "shop_leave":
                    return "离开商店，节省金币"
                p = c.get("params") or {}
                try:
                    cat = classify_shop_action(c)
                except Exception:
                    cat = "other"
                label = p.get("name") or p.get("title") or p.get("id") or ""
                if cat == "card_removal":
                    return "购买卡牌移除服务，精简卡组"
                if cat == "relic":
                    return (
                        f"购买遗物「{label}」".strip("「」 ") if label else "购买遗物"
                    )
                if cat == "potion":
                    return "购买药水，补充消耗品"
                if cat == "card":
                    return f"购买卡牌「{label}」" if label else "购买新卡牌"
                return "购买商店商品"

            return choose_action(chosen, summary=summary_fn(chosen), scored=ranked[:3])
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Rest site
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []

            def rest_score(a):
                kind = a.get("kind", "")
                if kind != "rest_choose":
                    return 1.0
                try:
                    cat = (classify_rest_action(a) or "other").lower()
                except Exception:
                    cat = "other"
                if "rest" in cat or "sleep" in cat or "heal" in cat:
                    missing = (ctx.max_hp or 0) - (ctx.hp or 0)
                    return (
                        12.0
                        + missing * 0.9
                        + (20.0 if (ctx.hp_ratio or 1.0) < 0.7 else 0.0)
                    )
                if "smith" in cat or "upgrade" in cat:
                    return 38.0 if self._has_upgrade_target(ctx) else 14.0
                if "dig" in cat:
                    return 22.0
                if "lift" in cat or "key" in cat:
                    return 12.0
                if "leave" in cat:
                    return 1.0
                return 4.0

            scored = [(a, rest_score(a)) for a in actions]

            def summary_fn(chosen):
                try:
                    cat = (classify_rest_action(chosen) or "").lower()
                except Exception:
                    cat = ""
                if "smith" in cat or "upgrade" in cat:
                    return "锻升级核心卡牌，提升卡组上限"
                if "dig" in cat:
                    return "挖掘营地，寻找额外收益"
                if "rest" in cat or "sleep" in cat or "heal" in cat:
                    return "休息恢复生命值，保持健康血线"
                return "选择休息点行动"

            return self._choose_scored(observation, scored, summary_fn)
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Event
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict):
        try:
            ctx = extract_context(observation)
            actions = observation.get("legalActions") or []
            scored = []
            for a in actions:
                kind = a.get("kind", "")
                if kind == "event_choose":
                    p = a.get("params") or {}
                    text = (
                        p.get("renderedDesc")
                        or p.get("description")
                        or p.get("desc")
                        or ""
                    )
                    s = 6.0
                    if text:
                        try:
                            s = 6.0 + self._effect_score(parse_effect_text(text))
                        except Exception:
                            s = 6.0
                    key = (ctx.act_index, ctx.total_floor, a.get("actionId"))
                    if key in self._event_tried:
                        s -= 200.0
                else:
                    s = -1.0
                scored.append((a, s))
            ranked = self._sorted_scored(scored)
            if not ranked:
                return safe_fallback_decision(observation)
            chosen = ranked[0][0]
            if chosen.get("kind") == "event_choose":
                self._event_tried.add(
                    (ctx.act_index, ctx.total_floor, chosen.get("actionId"))
                )

            def summary_fn(c):
                p = c.get("params") or {}
                label = p.get("title") or p.get("name") or p.get("id") or ""
                return f"选择事件选项「{label}」" if label else "选择收益最稳的事件选项"

            return choose_action(chosen, summary=summary_fn(chosen), scored=ranked[:3])
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Treasure / act transition
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            scored = []
            for a in actions:
                kind = a.get("kind", "")
                if kind == "treasure_open":
                    s = 20.0
                elif kind in ("shop_leave", "reward_skip", "card_alternative"):
                    s = 1.0
                else:
                    s = 3.0
                scored.append((a, s))

            def summary_fn(chosen):
                if chosen.get("kind") == "treasure_open":
                    return "打开宝箱获取奖励"
                return "放弃宝箱，继续前进"

            return self._choose_scored(observation, scored, summary_fn)
        except Exception:
            return safe_fallback_decision(observation)

    def decide_act(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            scored = []
            for a in actions:
                scored.append((a, 20.0 if a.get("kind") == "act_proceed" else 0.0))

            def summary_fn(_c):
                return "进入下一阶段，迎接新挑战"

            return self._choose_scored(observation, scored, summary_fn)
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Selection screens
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict):
        try:
            candidates = scope.get("candidates") or []
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    prefer_min=True,
                    summary="无可选项，取消选择",
                )
            try:
                min_n = int(scope.get("min") or 0)
            except (TypeError, ValueError):
                min_n = 0
            try:
                max_n = int(scope.get("max"))
            except (TypeError, ValueError):
                max_n = len(candidates)
            if max_n <= 0:
                max_n = max(min_n, 1)
            cancelable = bool(scope.get("cancelable"))
            prompt = str(scope.get("prompt") or "")
            try:
                intent = classify_selection_intent(scope)
            except Exception:
                intent = ""
            items = []
            for pos, c in enumerate(candidates):
                if isinstance(c, dict):
                    idx = c.get("index", pos)
                    cid = str(c.get("id") or c.get("name") or "")
                    v = 0.0
                    try:
                        v = self._feats_value(parse_card_features(c))
                    except Exception:
                        v = 0.0
                    if (
                        "CURSE" in cid.upper()
                        or "STATUS" in cid.upper()
                        or "诅咒" in cid
                    ):
                        v -= 30.0
                else:
                    idx = pos
                    v = 0.0
                items.append((idx, v))
            sacrifice = (
                ("弃" in prompt)
                or ("消耗" in prompt)
                or intent in ("discard", "exhaust")
            )
            if sacrifice:
                items.sort(key=lambda t: (t[1], t[0]))
            else:
                items.sort(key=lambda t: (-t[1], t[0]))
            ranked = [idx for idx, _ in items[:max_n]]
            best_val = items[0][1] if items else 0.0
            prefer_cancel = bool(
                cancelable and scope.get("allowEmpty") and min_n == 0 and best_val < 0
            )
            prefer_min = True if (sacrifice or max_n == 1) else False
            if sacrifice:
                summary = "按价值从低到高弃置卡牌"
            else:
                summary = "选取价值最高的选项"
            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(observation)

    # ------------------------------------------------------------------
    # Other / fallback phase
    # ------------------------------------------------------------------

    def decide_other(self, observation: dict):
        try:
            actions = observation.get("legalActions") or []
            scored = [
                (a, float(self._OTHER_KIND_SCORE.get(a.get("kind", ""), 0.0)))
                for a in actions
            ]

            def summary_fn(chosen):
                kind = chosen.get("kind", "")
                names = {
                    "act_proceed": "继续推进",
                    "map_go": "沿路线前进",
                    "treasure_open": "开启宝箱",
                    "end_turn": "结束回合",
                    "play_card": "打出卡牌",
                }
                return names.get(kind, "按通用优先级选择行动")

            return self._choose_scored(observation, scored, summary_fn)
        except Exception:
            return safe_fallback_decision(observation)


ALGORITHMS = {
    "regent_a0_glm_5_3": (
        lambda params: RegentA0GLM53Bot(),
        {
            "display_name": "储君A0 · GLM-5.3",
            "family": "Regent-A0",
            "color": "#34d399",
            "version": "1.0.0",
            "description": (
                "REGENT A0 bot：星辉与能量分开管理，前期囤星、后期爆发；"
                "格挡对齐敌方意图，斩杀优先；路线偏好商店/宝藏/休息点，"
                "血线健康时才挑战精英；商店优先移除打击/防御与诅咒。"
            ),
        },
    ),
}
