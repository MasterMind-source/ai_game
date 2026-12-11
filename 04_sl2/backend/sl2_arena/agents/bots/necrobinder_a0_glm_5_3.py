"""Necrobinder A0 bot — GLM-5.3.

Character      : Necrobinder (亡灵)
Ascension      : 0
Starting relic : Bound Phylactery (绑定魂匣) — summons Osty at combat start.
Combat economy : Spend energy on the highest marginal damage / block-per-energy
                 play, keep Osty alive as a free damage+block engine, and stack
                 Doom on high-HP targets so it pays out at end of turn.
Scaling plan   : Powers (strength / dexterity / focus) and Doom stacks early,
                 summon cards only when Osty is missing.
Route appetite : Elites while healthy, RestSites when chipped, Shops when rich,
                 Treasure always, Unknown as a flexible filler.
Healing / remov: Rest when HP ratio < 0.55, otherwise upgrade; buy card removal
                 when the deck still holds Strikes/Defends/curses.
Consumables    : Potions are held for emergencies (lethal incoming, near-death,
                 elite/boss rooms) or for closing out a kill.
Selections     : Prompt-driven — discard/exhaust/remove screens dump the lowest
                 value card, upgrade/copy/gain screens take the highest value.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)


# --------------------------------------------------------------------------- #
# small numeric helpers
# --------------------------------------------------------------------------- #


def _num(obj: Any, name: str, default: float = 0.0) -> float:
    value = getattr(obj, name, default)
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        try:
            out = float(value)
        except Exception:
            return default
        return out if math.isfinite(out) else default
    return default


def _flag(obj: Any, name: str) -> bool:
    try:
        return bool(getattr(obj, name, False))
    except Exception:
        return False


class NecrobinderA0Bot(BaseArenaBot):
    """Ascension 0 Necrobinder: Osty + Doom attrition with greedy energy use."""

    # ------------------------------------------------------------------ #
    # lifecycle / state
    # ------------------------------------------------------------------ #

    def on_run_start(self, seed: str) -> None:
        self._seed = seed or ""
        self._skipped_card_rewards = set()
        self._shop_tried: Dict[Tuple[int, int], set] = {}
        self._event_tried: Dict[Tuple[int, int], set] = {}

    def _ensure_state(self) -> None:
        if not hasattr(self, "_skipped_card_rewards"):
            self._skipped_card_rewards = set()
        if not hasattr(self, "_shop_tried"):
            self._shop_tried = {}
        if not hasattr(self, "_event_tried"):
            self._event_tried = {}
        if not hasattr(self, "_seed"):
            self._seed = ""

    # ------------------------------------------------------------------ #
    # generic plumbing
    # ------------------------------------------------------------------ #

    @staticmethod
    def _actions(observation: dict) -> List[dict]:
        raw = observation.get("legalActions")
        if not isinstance(raw, list):
            return []
        return [a for a in raw if isinstance(a, dict)]

    @staticmethod
    def _key(ctx: GameContext) -> Tuple[int, int]:
        act = getattr(ctx, "act_index", 0)
        floor = getattr(ctx, "total_floor", 0)
        act = act if isinstance(act, int) else 0
        floor = floor if isinstance(floor, int) else 0
        return (act, floor)

    def _rank(self, scored) -> List[Tuple[dict, float]]:
        entries: List[Tuple[dict, float]] = []
        seen = set()
        for pair in scored or ():
            try:
                action, value = pair
            except Exception:
                continue
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if not isinstance(aid, int) or isinstance(aid, bool):
                continue
            if aid in seen:
                continue
            try:
                v = float(value)
            except Exception:
                v = 0.0
            if not math.isfinite(v):
                v = 0.0
            seen.add(aid)
            entries.append((action, v))
        entries.sort(key=lambda p: p[1], reverse=True)
        return entries

    @staticmethod
    def _emit(
        entries: List[Tuple[dict, float]], summary: str, thinking: str = ""
    ) -> AgentDecision:
        top = entries[0][0]
        candidates = tuple(entries[:3]) if len(entries) >= 3 else tuple(entries)
        return choose_action(top, summary=summary, thinking=thinking, scored=candidates)

    # ------------------------------------------------------------------ #
    # card valuation (rewards, shops, selections, upgrades)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _text(card: Any) -> str:
        if not isinstance(card, dict):
            return ""
        parts = []
        for key in ("renderedDesc", "description", "text", "name"):
            value = card.get(key)
            if isinstance(value, str):
                parts.append(value)
        return " ".join(parts).lower()

    def _card_value(self, card: Any) -> float:
        try:
            feats = parse_card_features(card)
        except Exception:
            return 0.0

        value = 0.0
        value += _num(feats, "total_damage") * 0.55
        value += _num(feats, "block") * 0.45
        value += _num(feats, "draw") * 2.2
        value += _num(feats, "energy_gain") * 3.5
        value += _num(feats, "star_gain") * 1.0
        value += _num(feats, "apply_vulnerable") * 2.4
        value += _num(feats, "apply_weak") * 1.8
        value += _num(feats, "apply_poison") * 1.8
        value += _num(feats, "gain_strength") * 3.2
        value += _num(feats, "gain_dexterity") * 3.0
        value += _num(feats, "gain_focus") * 3.2
        value += _num(feats, "heal") * 0.6

        cost = _num(feats, "energy_cost")
        if _flag(feats, "is_x_cost"):
            value += 2.0
        elif cost > 0:
            value -= cost * 0.5

        if _flag(feats, "is_curse_or_status"):
            value -= 25.0
        if _flag(feats, "unplayable"):
            value -= 6.0
        if _flag(feats, "exhausts"):
            value -= 0.5

        text = self._text(card)
        if "doom" in text or "末日" in text:
            value += 3.5
        if "osty" in text or "召唤" in text or "summon" in text:
            value += 3.0
        if "soul" in text or "灵魂" in text:
            value += 1.2

        if isinstance(card, dict):
            rarity = str(card.get("rarity") or "").lower()
            if rarity in ("rare", "special"):
                value += 2.0
            elif rarity == "uncommon":
                value += 1.0
            if card.get("upgraded"):
                value += 0.5
        return value

    def _candidate_value(self, cand: dict) -> float:
        cards = cand.get("cards")
        if isinstance(cards, list) and cards:
            total = 0.0
            for entry in cards:
                total += self._card_value(entry)
            return total
        return self._card_value(cand)

    def _is_junk(self, card: Any) -> bool:
        try:
            feats = parse_card_features(card)
        except Exception:
            return False
        if _flag(feats, "is_curse_or_status"):
            return True
        return self._card_value(card) < 3.5

    @staticmethod
    def _osty_alive(ctx: GameContext) -> bool:
        allies = getattr(ctx, "allies", ()) or ()
        for ally in allies:
            if not isinstance(ally, dict):
                continue
            if ally.get("dead") is True:
                continue
            hp = ally.get("hp")
            if isinstance(hp, (int, float)) and hp <= 0:
                continue
            return True
        return False

    # ------------------------------------------------------------------ #
    # combat
    # ------------------------------------------------------------------ #

    def _score_combat_card(self, ctx: GameContext, action: dict) -> float:
        try:
            card = card_for_action(ctx, action)
        except Exception:
            card = None
        if not isinstance(card, dict):
            return 1.0
        try:
            feats = parse_card_features(card)
        except Exception:
            return 1.0
        if _flag(feats, "is_curse_or_status") or _flag(feats, "unplayable"):
            return -30.0

        living = list(getattr(ctx, "living_enemies", ()) or ())
        hittable = list(getattr(ctx, "hittable_enemies", ()) or ())
        try:
            incoming = float(total_incoming_damage(living))
        except Exception:
            incoming = 0.0
        try:
            unblocked = float(unblocked_damage(ctx.player, living))
        except Exception:
            unblocked = incoming
        hp = _num(ctx, "hp")
        turn = max(1.0, _num(ctx, "turn", 1.0))

        cost = _num(feats, "energy_cost")
        if cost < 0:
            cost = 0.0

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None
        if not isinstance(target, dict):
            if hittable:
                try:
                    target = min(hittable, key=lambda e: effective_hp(e))
                except Exception:
                    target = hittable[0]
            else:
                target = None

        target_hp = 999.0
        if isinstance(target, dict):
            try:
                target_hp = float(effective_hp(target))
            except Exception:
                target_hp = _num(target, "hp", 999.0)

        score = 0.0

        damage = _num(feats, "total_damage")
        if damage > 0:
            if isinstance(target, dict) and 0 < target_hp <= damage:
                score += 55.0
                if len(living) <= 1:
                    score += 30.0
            score += min(damage, target_hp + 10.0) * 0.85
            if _flag(feats, "is_aoe"):
                score += 3.0 * max(0, len(living) - 1)

        block = _num(feats, "block")
        if block > 0:
            need = max(0.0, unblocked)
            useful = min(block, need)
            score += useful * 1.0 + max(0.0, block - need) * 0.12
            if hp > 0 and unblocked >= hp:
                score += 15.0

        score += _num(feats, "draw") * 2.2
        score += _num(feats, "energy_gain") * 4.0
        score += _num(feats, "star_gain") * 1.0
        score += _num(feats, "heal") * 0.8

        score += _num(feats, "apply_vulnerable") * 2.8
        score += _num(feats, "apply_weak") * 2.2
        score += _num(feats, "apply_poison") * 2.2

        early = max(0.0, 4.0 - turn)
        score += _num(feats, "gain_strength") * (2.0 + early)
        score += _num(feats, "gain_dexterity") * (1.8 + early * 0.8)
        score += _num(feats, "gain_focus") * (2.2 + early)

        text = self._text(card)
        if "doom" in text or "末日" in text:
            score += 6.0
            if target_hp > 40:
                score += 3.0
        if "osty" in text or "召唤" in text or "summon" in text:
            score += 2.0 if self._osty_alive(ctx) else 10.0
        if "soul" in text or "灵魂" in text:
            score += 1.5

        score -= cost * 0.6
        if cost <= 0 and (damage + block) > 0:
            score += 1.2
        if _flag(feats, "exhausts"):
            score -= 0.4
        return score

    def _score_combat_potion(self, ctx: GameContext, action: dict) -> float:
        params = action.get("params") or {}
        text = " ".join(
            str(params.get(k) or "")
            for k in ("renderedDesc", "description", "name", "title")
        ).lower()

        hp = _num(ctx, "hp")
        hp_ratio = _num(ctx, "hp_ratio", 1.0)
        living = list(getattr(ctx, "living_enemies", ()) or ())
        try:
            unblocked = float(unblocked_damage(ctx.player, living))
        except Exception:
            unblocked = 0.0

        score = 1.0
        eff = None
        if text:
            try:
                eff = parse_effect_text(text)
            except Exception:
                eff = None

        if eff is not None:
            dmg = _num(eff, "damage")
            if dmg > 0:
                score += min(dmg, 20.0) * 0.6
                target = None
                try:
                    target = target_enemy_for_action(ctx, action)
                except Exception:
                    target = None
                if isinstance(target, dict):
                    try:
                        if dmg >= float(effective_hp(target)):
                            score += 45.0
                    except Exception:
                        pass
            blk = _num(eff, "block")
            if blk > 0:
                score += min(blk, max(0.0, unblocked)) * 0.9
            score += _num(eff, "heal") * 0.8

        if hp > 0 and unblocked >= hp:
            score += 12.0
        room = str(getattr(ctx, "room_type", "") or "").lower()
        if room in ("elite", "boss", "secondboss"):
            score += 4.0
        if hp_ratio < 0.35:
            score += 6.0
        return score

    def decide_combat(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._actions(observation)
            scored: List[Tuple[dict, float]] = []
            for action in actions:
                kind = action.get("kind")
                if kind == "play_card":
                    scored.append((action, self._score_combat_card(ctx, action)))
                elif kind == "use_potion":
                    scored.append((action, self._score_combat_potion(ctx, action)))
                elif kind == "end_turn":
                    scored.append((action, 0.0))
                elif kind == "drop_potion":
                    scored.append((action, -2.0))
                else:
                    scored.append((action, -3.0))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "战斗阶段没有可用动作")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "战斗决策安全兜底")

    # ------------------------------------------------------------------ #
    # rewards
    # ------------------------------------------------------------------ #

    def decide_reward(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            ctx = extract_context(observation)
            key = self._key(ctx)
            skipped = key in self._skipped_card_rewards
            has_slot = len(getattr(ctx, "open_potion_slots", ()) or ()) > 0
            actions = self._actions(observation)

            scored: List[Tuple[dict, float]] = []
            for action in actions:
                kind = action.get("kind")
                if kind == "reward_take":
                    params = action.get("params") or {}
                    rtype = str(params.get("type") or "")
                    low = rtype.lower()
                    if "card" in low:
                        scored.append((action, -50.0 if skipped else 8.0))
                    elif "gold" in low:
                        scored.append((action, 10.0))
                    elif "relic" in low:
                        scored.append((action, 12.0))
                    elif "potion" in low:
                        scored.append((action, 9.0 if has_slot else -5.0))
                    else:
                        scored.append((action, 6.0))
                elif kind == "reward_skip":
                    scored.append((action, -1.0))
                else:
                    scored.append((action, 0.0))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "奖励阶段没有可用动作")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "奖励决策安全兜底")

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            ctx = extract_context(observation)
            key = self._key(ctx)
            actions = self._actions(observation)

            takes = [a for a in actions if a.get("kind") == "card_take"]
            alternatives = [a for a in actions if a.get("kind") == "card_alternative"]

            scored: List[Tuple[dict, float]] = []
            best_value = -1e9
            for action in takes:
                try:
                    card = card_for_action(ctx, action)
                except Exception:
                    card = action.get("params") or {}
                value = self._card_value(card if isinstance(card, dict) else {})
                if value > best_value:
                    best_value = value
                scored.append((action, value))

            deck_size = len(getattr(ctx, "master_deck", ()) or ())
            threshold = 2.0 if deck_size < 30 else 3.0
            take_it = best_value >= threshold

            skip_actions = []
            for action in alternatives:
                try:
                    cls = classify_card_alternative(action)
                except Exception:
                    cls = ""
                if cls == "skip":
                    skip_actions.append(action)
                else:
                    scored.append((action, 1.0))

            if skip_actions:
                if take_it:
                    for action in skip_actions:
                        scored.append((action, -100.0))
                else:
                    self._skipped_card_rewards.add(key)
                    for action in skip_actions:
                        scored.append((action, 5.0))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "卡牌奖励没有可用动作")
            summary = self._summarize(ctx, entries[0][0])
            return self._emit(entries, summary)
        except Exception:
            return safe_fallback_decision(observation, "卡牌奖励安全兜底")

    # ------------------------------------------------------------------ #
    # map
    # ------------------------------------------------------------------ #

    def _route_weights(self, ctx: GameContext) -> dict:
        hp_ratio = _num(ctx, "hp_ratio", 1.0)
        gold = _num(ctx, "gold")
        return {
            "Monster": 1.0,
            "Elite": 2.4 if hp_ratio > 0.7 else 0.3,
            "RestSite": 2.6 if hp_ratio < 0.55 else 1.1,
            "Shop": 1.8 if gold >= 90 else 0.7,
            "Treasure": 2.2,
            "Unknown": 1.2,
            "Boss": 0.0,
            "SecondBoss": 0.0,
        }

    def _node_score(self, node_type: str, ctx: GameContext) -> float:
        hp_ratio = _num(ctx, "hp_ratio", 1.0)
        gold = _num(ctx, "gold")
        node = str(node_type or "")
        if node == "Elite":
            return 3.0 if hp_ratio > 0.7 else -1.0
        if node == "RestSite":
            return 3.0 if hp_ratio < 0.55 else 1.0
        if node == "Shop":
            return 2.0 if gold >= 90 else 0.4
        if node == "Treasure":
            return 2.5
        if node == "Unknown":
            return 1.2
        if node == "Monster":
            return 1.0
        return 0.0

    def decide_map(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            actions = self._actions(observation)
            weights = self._route_weights(ctx)

            graph = None
            try:
                graph = MapGraph.from_observation(observation)
            except Exception:
                graph = None

            scored: List[Tuple[dict, float]] = []
            for action in actions:
                if action.get("kind") != "map_go":
                    scored.append((action, -5.0))
                    continue
                params = action.get("params") or {}
                node_type = str(params.get("type") or "")
                score = self._node_score(node_type, ctx)
                col = params.get("col")
                row = params.get("row")
                if graph is not None and isinstance(col, int) and isinstance(row, int):
                    try:
                        score += float(graph.best_path_score(col, row, weights))
                    except Exception:
                        pass
                scored.append((action, score))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "地图阶段没有可用路线")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "地图决策安全兜底")

    # ------------------------------------------------------------------ #
    # shop
    # ------------------------------------------------------------------ #

    def decide_shop(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            ctx = extract_context(observation)
            key = self._key(ctx)
            tried = self._shop_tried.setdefault(key, set())

            gold = _num(ctx, "gold")
            reserve = 25.0
            deck = list(getattr(ctx, "master_deck", ()) or ())
            deck_size = len(deck)
            has_junk = any(self._is_junk(card) for card in deck)
            has_slot = len(getattr(ctx, "open_potion_slots", ()) or ()) > 0

            scored: List[Tuple[dict, float]] = []
            for action in self._actions(observation):
                kind = action.get("kind")
                if kind == "shop_leave":
                    scored.append((action, 0.0))
                    continue
                if kind != "shop_buy":
                    scored.append((action, -5.0))
                    continue

                handle = action.get("handle")
                if handle in tried:
                    continue

                params = action.get("params") or {}
                try:
                    entry_type = classify_shop_action(action)
                except Exception:
                    entry_type = str(params.get("entryType") or "other")

                cost_raw = params.get("cost")
                cost = float(cost_raw) if isinstance(cost_raw, (int, float)) else 999.0
                if cost > gold:
                    continue

                if entry_type == "card_removal":
                    value = 40.0 if has_junk else 6.0
                elif entry_type == "relic":
                    value = 22.0
                elif entry_type == "card":
                    try:
                        card = card_for_action(ctx, action)
                    except Exception:
                        card = None
                    if not isinstance(card, dict):
                        card = params
                    value = self._card_value(card) * 1.4
                    if deck_size > 32:
                        value -= 6.0
                elif entry_type == "potion":
                    value = 10.0 if has_slot else -10.0
                else:
                    value = 3.0

                value -= cost * 0.10
                remaining = gold - cost
                if remaining < reserve:
                    value -= (reserve - remaining) * 0.25
                scored.append((action, value))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "商店没有可负担的商品")
            chosen = entries[0][0]
            if chosen.get("kind") == "shop_buy":
                handle = chosen.get("handle")
                if handle is not None:
                    tried.add(handle)
            return self._emit(entries, self._summarize(ctx, chosen))
        except Exception:
            return safe_fallback_decision(observation, "商店决策安全兜底")

    # ------------------------------------------------------------------ #
    # rest site
    # ------------------------------------------------------------------ #

    def decide_rest(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            hp_ratio = _num(ctx, "hp_ratio", 1.0)
            scored: List[Tuple[dict, float]] = []

            for action in self._actions(observation):
                if action.get("kind") != "rest_choose":
                    scored.append((action, -5.0))
                    continue
                params = action.get("params") or {}
                try:
                    cls = classify_rest_action(action)
                except Exception:
                    cls = ""
                text = " ".join(
                    str(params.get(k) or "")
                    for k in ("id", "title", "name", "description", "renderedDesc")
                ).lower()

                heal_hint = (
                    cls in ("rest", "heal", "sleep")
                    or "休息" in text
                    or "rest" in text
                    or "回复" in text
                    or "heal" in text
                )
                smith_hint = (
                    cls in ("smith", "upgrade")
                    or "锻造" in text
                    or "升级" in text
                    or "upgrade" in text
                )

                if heal_hint:
                    score = 6.0 + (10.0 if hp_ratio < 0.55 else -1.0)
                elif smith_hint:
                    score = 5.0 + (4.0 if hp_ratio >= 0.6 else -2.0)
                else:
                    score = 2.0
                scored.append((action, score))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "休息点没有可用选项")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "休息决策安全兜底")

    # ------------------------------------------------------------------ #
    # event
    # ------------------------------------------------------------------ #

    def decide_event(self, observation: dict) -> AgentDecision:
        try:
            self._ensure_state()
            ctx = extract_context(observation)
            key = self._key(ctx)
            tried = self._event_tried.setdefault(key, set())
            actions = self._actions(observation)

            choose_actions = [a for a in actions if a.get("kind") == "event_choose"]
            untried_exists = any(a.get("handle") not in tried for a in choose_actions)

            seed = getattr(self, "_seed", "") or ""
            seq = observation.get("decisionSeq")
            seq = seq if isinstance(seq, int) else 0
            try:
                rng = deterministic_rng(seed, seq, "event")
                jitter = rng.random() * 0.05
            except Exception:
                jitter = 0.0

            scored: List[Tuple[dict, float]] = []
            for action in actions:
                if action.get("kind") != "event_choose":
                    scored.append((action, -5.0))
                    continue
                params = action.get("params") or {}
                text = " ".join(
                    str(params.get(k) or "")
                    for k in ("title", "description", "renderedDesc", "text")
                ).lower()

                score = 1.0
                eff = None
                if text:
                    try:
                        eff = parse_effect_text(text)
                    except Exception:
                        eff = None
                if eff is not None:
                    score += _num(eff, "heal") * 0.3
                    score += _num(eff, "max_hp_gain") * 2.0
                    score += _num(eff, "gold_gain") * 0.08
                    score += _num(eff, "obtain_relic") * 6.0
                    score += _num(eff, "remove_card") * 4.0
                    score += _num(eff, "upgrade_card") * 3.0
                    score += _num(eff, "obtain_potion") * 2.0
                    score += _num(eff, "obtain_card") * 1.0
                    score -= _num(eff, "hp_loss") * 0.4
                    score -= _num(eff, "max_hp_loss") * 1.5
                    score -= _num(eff, "gold_loss") * 0.06
                    score -= _num(eff, "curse_risk") * 3.0
                    if _num(eff, "hp_loss") > _num(ctx, "hp"):
                        score -= 50.0

                if untried_exists and action.get("handle") in tried:
                    score -= 30.0
                if (
                    "离开" in text
                    or "leave" in text
                    or "继续" in text
                    or "continue" in text
                ):
                    score += 1.0

                scored.append((action, score + jitter))

            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "事件没有可用选项")
            chosen = entries[0][0]
            if chosen.get("kind") == "event_choose":
                handle = chosen.get("handle")
                if handle is not None:
                    tried.add(handle)
            return self._emit(entries, self._summarize(ctx, chosen))
        except Exception:
            return safe_fallback_decision(observation, "事件决策安全兜底")

    # ------------------------------------------------------------------ #
    # treasure / act / other
    # ------------------------------------------------------------------ #

    def decide_treasure(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            scored: List[Tuple[dict, float]] = []
            for action in self._actions(observation):
                if action.get("kind") == "treasure_open":
                    scored.append((action, 10.0))
                else:
                    scored.append((action, 0.0))
            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "宝箱没有可用动作")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "宝箱决策安全兜底")

    def decide_act(self, observation: dict) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            scored: List[Tuple[dict, float]] = []
            for action in self._actions(observation):
                if action.get("kind") == "act_proceed":
                    scored.append((action, 10.0))
                else:
                    scored.append((action, 0.0))
            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "幕间没有可用动作")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "幕间决策安全兜底")

    def decide_other(self, observation: dict) -> AgentDecision:
        try:
            actions = self._actions(observation)
            kinds = {a.get("kind") for a in actions}
            if "play_card" in kinds or "end_turn" in kinds:
                return self.decide_combat(observation)
            if "map_go" in kinds:
                return self.decide_map(observation)
            if "shop_buy" in kinds or "shop_leave" in kinds:
                return self.decide_shop(observation)
            if "rest_choose" in kinds:
                return self.decide_rest(observation)
            if "event_choose" in kinds:
                return self.decide_event(observation)
            if "card_take" in kinds or "card_alternative" in kinds:
                return self.decide_card_reward(observation)
            if "reward_take" in kinds or "reward_skip" in kinds:
                return self.decide_reward(observation)
            if "treasure_open" in kinds:
                return self.decide_treasure(observation)
            if "act_proceed" in kinds:
                return self.decide_act(observation)

            ctx = extract_context(observation)
            scored = [
                (
                    action,
                    1.0
                    if action.get("kind") not in ("reward_skip", "shop_leave")
                    else 0.0,
                )
                for action in actions
            ]
            entries = self._rank(scored)
            if not entries:
                return safe_fallback_decision(observation, "没有可执行的通用动作")
            return self._emit(entries, self._summarize(ctx, entries[0][0]))
        except Exception:
            return safe_fallback_decision(observation, "通用决策安全兜底")

    # ------------------------------------------------------------------ #
    # selection screens
    # ------------------------------------------------------------------ #

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        try:
            if not isinstance(scope, dict):
                return safe_fallback_decision(observation, "选择范围缺失")

            candidates = [
                c for c in (scope.get("candidates") or []) if isinstance(c, dict)
            ]
            if not candidates:
                return make_selection_decision(
                    scope, [], prefer_cancel=True, summary="没有候选，取消选择"
                )

            prompt = str(scope.get("prompt") or "")
            low = prompt.lower()

            raw_min = scope.get("min")
            raw_max = scope.get("max")
            mn = (
                int(raw_min)
                if isinstance(raw_min, (int, float)) and not isinstance(raw_min, bool)
                else 0
            )
            mx = (
                int(raw_max)
                if isinstance(raw_max, (int, float)) and not isinstance(raw_max, bool)
                else len(candidates)
            )
            mn = max(0, mn)
            mx = max(0, mx)
            if mx == 0:
                return make_selection_decision(
                    scope, [], prefer_cancel=True, summary="无需选择，取消"
                )

            want_worst = any(
                key in low
                for key in (
                    "弃置",
                    "丢弃",
                    "discard",
                    "消耗",
                    "exhaust",
                    "移除",
                    "remove",
                    "变形",
                    "transform",
                )
            )
            if any(
                key in low
                for key in (
                    "升级",
                    "upgrade",
                    "复制",
                    "copy",
                    "获得",
                    "gain",
                    "添加",
                    "add",
                )
            ):
                want_worst = False

            indexed = []
            for pos, cand in enumerate(candidates):
                idx = cand.get("index")
                if not isinstance(idx, int) or isinstance(idx, bool):
                    idx = pos
                indexed.append((idx, cand))

            indexed.sort(
                key=lambda pair: self._candidate_value(pair[1]), reverse=not want_worst
            )

            count = mn if mn > 0 else min(mx, len(indexed))
            count = max(1, min(count, mx, len(indexed)))
            ranked = [idx for idx, _ in indexed[:count]]

            verb = "弃置" if want_worst else "选择"
            summary = f"{verb} {len(ranked)} 张候选（按卡牌价值排序）"
            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=False,
                prefer_min=(count == mn),
                summary=summary,
                thinking="低价值优先弃置，高价值优先保留",
            )
        except Exception:
            return safe_fallback_decision(observation, "选择界面安全兜底")

    # ------------------------------------------------------------------ #
    # summaries for the HUD
    # ------------------------------------------------------------------ #

    def _summarize(self, ctx: GameContext, action: dict) -> str:
        try:
            kind = action.get("kind") or ""
            params = action.get("params") or {}

            if kind == "play_card":
                card = card_for_action(ctx, action) or {}
                name = card.get("name") or params.get("id") or "卡牌"
                target_name = None
                try:
                    target = target_enemy_for_action(ctx, action)
                except Exception:
                    target = None
                if isinstance(target, dict):
                    target_name = target.get("name")
                if target_name:
                    return f"打出「{name}」，目标 {target_name}"
                return f"打出「{name}」"
            if kind == "end_turn":
                return "结束回合，保留剩余手牌"
            if kind == "use_potion":
                return f"使用药水「{params.get('name') or params.get('id') or '药水'}」"
            if kind == "drop_potion":
                return "丢弃多余药水腾出槽位"
            if kind == "card_take":
                return f"选择卡牌「{params.get('name') or params.get('id') or '卡牌'}」"
            if kind == "card_alternative":
                return "跳过该卡牌奖励"
            if kind == "reward_take":
                return f"领取奖励 {params.get('type') or ''}".strip()
            if kind == "reward_skip":
                return "跳过当前奖励"
            if kind == "shop_buy":
                label = (
                    params.get("title") or params.get("name") or params.get("id") or ""
                )
                return f"购买 {params.get('entryType') or '物品'}「{label}」".strip()
            if kind == "shop_leave":
                return "离开商店，保留金币"
            if kind == "treasure_open":
                return "打开宝箱"
            if kind == "act_proceed":
                return "前往下一幕"
            if kind == "map_go":
                return f"前往 {params.get('type') or '下一节点'}"
            if kind == "event_choose":
                return (
                    f"选择「{params.get('title') or params.get('id') or '事件选项'}」"
                )
            if kind == "rest_choose":
                return (
                    f"选择「{params.get('title') or params.get('id') or '休息选项'}」"
                )
            return kind or "执行行动"
        except Exception:
            return "执行行动"


ALGORITHMS = {
    "necrobinder_a0_glm_5_3": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · GLM-5.3",
            "family": "Necrobinder-A0",
            "color": "#34d399",
            "version": "1.0.0",
            "description": "亡灵 A0 机器人：围绕 Osty 与末日叠层构建消耗战，兼顾斩杀、格挡与路线收益。",
        },
    ),
}
