"""Necrobinder A0 bot: Osty / Doom scaling with careful economy."""

import math

from sl2_arena.agents.sdk import (
    BaseArenaBot,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_selection_intent,
    effective_hp,
    extract_context,
    make_selection_decision,
    parse_card_features,
    safe_fallback_decision,
    target_enemy_for_action,
    unblocked_damage,
)


_NODE_ALIASES = {
    "monster": "Monster",
    "combat": "Monster",
    "elite": "Elite",
    "rest": "RestSite",
    "restsite": "RestSite",
    "shop": "Shop",
    "treasure": "Treasure",
    "unknown": "Unknown",
    "event": "Unknown",
    "boss": "Boss",
    "secondboss": "SecondBoss",
}


class NecrobinderA0DeepSeekFlashBot(BaseArenaBot):
    """Necrobinder, Ascension 0.

    Plan:
    - Treat Bound Phylactery / Osty summons as a free damage and block engine.
    - Value Doom effects when they can close out a target this turn.
    - Keep the deck lean: cut curses and filler, prefer high-impact rares.
    - Route toward elites only when healthy; otherwise heal and upgrade.
    - Hold potions as emergency lethal / survival buttons.
    """

    def __init__(self):
        self._skipped_card_rewards = set()
        self._shop_attempts = {}
        self._event_attempts = {}
        try:
            super().__init__()
        except TypeError:
            pass

    def on_run_start(self, seed: str) -> None:
        self._skipped_card_rewards = set()
        self._shop_attempts = {}
        self._event_attempts = {}

    # ------------------------------------------------------------------
    # Small helpers
    # ------------------------------------------------------------------
    def _int(self, value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _ctx(self, observation):
        if not isinstance(observation, dict):
            return None
        try:
            return extract_context(observation)
        except Exception:
            return None

    def _features(self, card):
        try:
            return parse_card_features(card)
        except Exception:
            return None

    def _actions(self, observation):
        if not isinstance(observation, dict):
            return []
        actions = observation.get("legalActions")
        if not isinstance(actions, list):
            return []
        return [
            a
            for a in actions
            if isinstance(a, dict) and isinstance(a.get("actionId"), int)
        ]

    def _card_text(self, card):
        if not isinstance(card, dict):
            return ""
        parts = []
        for key in (
            "name",
            "id",
            "renderedDesc",
            "description",
            "text",
            "type",
            "cardType",
            "rarity",
        ):
            value = card.get(key)
            if value:
                parts.append(str(value))
        return " ".join(parts).lower()

    def _action_text(self, action):
        if not isinstance(action, dict):
            return ""
        params = action.get("params")
        if not isinstance(params, dict):
            params = {}
        parts = []
        for key in (
            "id",
            "name",
            "title",
            "description",
            "renderedDesc",
            "text",
            "prompt",
            "type",
            "entryType",
            "potionId",
        ):
            value = params.get(key)
            if value:
                parts.append(str(value))
        return " ".join(parts).lower()

    def _action_ident(self, action):
        if not isinstance(action, dict):
            return ""
        params = action.get("params")
        if not isinstance(params, dict):
            params = {}
        for key in ("id", "potionId", "title", "name", "index"):
            value = params.get(key)
            if value is not None and value != "":
                return str(value)
        handle = action.get("handle")
        if handle:
            return str(handle)
        return str(action.get("actionId") or "")

    def _hp_ratio(self, ctx):
        if ctx is None:
            return 0.6
        try:
            ratio = float(ctx.hp_ratio)
        except (TypeError, ValueError):
            ratio = 0.6
        if ratio > 1.5:
            ratio = ratio / 100.0
        return max(0.0, min(1.0, ratio))

    def _incoming(self, ctx):
        if ctx is None:
            return 0
        try:
            player = (ctx.observation or {}).get("player") or {}
            return max(0, int(unblocked_damage(player, ctx.living_enemies)))
        except Exception:
            total = 0
            for enemy in getattr(ctx, "living_enemies", ()) or ():
                if isinstance(enemy, dict):
                    total += self._int(enemy.get("intentDamage"), 0)
            return max(0, total - self._int(getattr(ctx, "block", 0), 0))

    def _enemy_hp(self, enemy):
        if not isinstance(enemy, dict):
            return None
        try:
            return int(effective_hp(enemy))
        except Exception:
            hp = enemy.get("hp")
            if hp is None:
                return None
            return self._int(hp, 0)

    def _safe_target(self, ctx, action):
        try:
            return target_enemy_for_action(ctx, action)
        except Exception:
            return None

    def _run_key(self, ctx):
        if ctx is None:
            return (0, 0)
        return (
            self._int(getattr(ctx, "act_index", 0), 0),
            self._int(getattr(ctx, "total_floor", 0), 0),
        )

    def _is_curse_or_status(self, card):
        if not isinstance(card, dict):
            return False
        ctype = str(card.get("type") or card.get("cardType") or "").lower()
        if ctype in ("curse", "status"):
            return True
        features = self._features(card)
        return bool(features is not None and features.is_curse_or_status)

    # ------------------------------------------------------------------
    # Ranked decision builder
    # ------------------------------------------------------------------
    def _ordered(self, pairs):
        cleaned = []
        seen = set()
        for item in pairs or ():
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                continue
            action, raw_score = item
            if not isinstance(action, dict):
                continue
            action_id = action.get("actionId")
            if not isinstance(action_id, int) or action_id in seen:
                continue
            seen.add(action_id)
            try:
                score = float(raw_score)
            except (TypeError, ValueError):
                score = 0.0
            if not math.isfinite(score):
                score = 0.0
            cleaned.append((action, score))
        cleaned.sort(key=lambda pair: (-pair[1], pair[0].get("actionId", 0)))
        return cleaned

    def _finalize(self, observation, pairs, summary, thinking=""):
        ordered = self._ordered(pairs)
        if not ordered:
            return safe_fallback_decision(
                observation if isinstance(observation, dict) else {},
                "无合法动作，安全兜底",
            )
        best_action = ordered[0][0]
        scored = tuple(ordered[:3])
        return choose_action(
            best_action,
            summary=summary,
            thinking=thinking,
            scored=scored,
        )

    # ------------------------------------------------------------------
    # Card valuation
    # ------------------------------------------------------------------
    def _card_keep_value(self, card):
        if not isinstance(card, dict) or not card:
            return -50.0
        ctype_raw = str(card.get("type") or card.get("cardType") or "").lower()
        if ctype_raw in ("curse", "status"):
            return -100.0
        features = self._features(card)
        if features is None:
            return 0.0
        if features.is_curse_or_status:
            return -100.0

        text = self._card_text(card)
        score = 0.0
        score += (features.total_damage or 0) * 1.0
        if features.is_aoe:
            score += 4.0
        score += (features.block or 0) * 0.8
        score += (features.heal or 0) * 1.2
        score += (features.draw or 0) * 2.6
        score += (features.energy_gain or 0) * 3.6
        score += (features.star_gain or 0) * 1.0
        score += (features.apply_vulnerable or 0) * 3.0
        score += (features.apply_weak or 0) * 2.6
        score += (features.apply_poison or 0) * 2.6
        score += (features.gain_strength or 0) * 6.0
        score += (features.gain_dexterity or 0) * 4.0
        score += (features.gain_focus or 0) * 4.0

        card_type = str(features.card_type or "").lower()
        if "power" in card_type:
            score += 8.0
        rarity = str(features.rarity or "").lower()
        if "rare" in rarity:
            score += 6.0
        elif "uncommon" in rarity:
            score += 3.0
        if features.upgraded:
            score += 1.5
        if "osty" in text or "summon" in text or "召唤" in text:
            score += 8.0
        if "doom" in text or "厄运" in text:
            score += 8.0
        if features.unplayable:
            score -= 30.0
        return score

    def _score_card_reward(self, ctx, card):
        if not isinstance(card, dict) or not card:
            return -60.0
        if self._is_curse_or_status(card):
            return -80.0
        features = self._features(card)
        base = self._card_keep_value(card)
        if features is None:
            return base

        text = self._card_text(card)
        score = base
        card_type = str(features.card_type or "").lower()
        deck = list(getattr(ctx, "master_deck", None) or ())

        attacks = 0
        skills = 0
        powers = 0
        for entry in deck:
            entry_features = self._features(entry)
            if entry_features is None:
                continue
            entry_type = str(entry_features.card_type or "").lower()
            if "attack" in entry_type:
                attacks += 1
            elif "skill" in entry_type:
                skills += 1
            elif "power" in entry_type:
                powers += 1

        if "attack" in card_type:
            if attacks < 5:
                score += 6.0
            elif attacks > 14:
                score -= 6.0
        elif "skill" in card_type:
            if skills < 4:
                score += 6.0
            elif skills > 15:
                score -= 6.0
        elif "power" in card_type:
            score += 8.0
            if powers >= 4:
                score -= 3.0

        if len(deck) > 25:
            score -= 4.0
        if "厄运" in text or "doom" in text:
            score += 5.0
        if "召唤" in text or "osty" in text or "summon" in text:
            score += 6.0

        rarity = str(features.rarity or "").lower()
        if "rare" in rarity:
            score += 6.0
        elif "uncommon" in rarity:
            score += 3.0
        return score

    # ------------------------------------------------------------------
    # Combat
    # ------------------------------------------------------------------
    def decide_combat(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗无合法动作")
        if ctx is None:
            return self._finalize(
                observation,
                [(action, 1.0) for action in actions],
                "战斗状态解析失败，保底出牌",
            )
        incoming = self._incoming(ctx)
        pairs = [
            (action, self._score_combat_action(ctx, action, incoming))
            for action in actions
        ]
        return self._finalize(observation, pairs, "按斩杀与减伤优先级出牌")

    def _score_combat_action(self, ctx, action, incoming):
        kind = action.get("kind")
        if kind == "play_card":
            try:
                card = card_for_action(ctx, action)
            except Exception:
                return 1.0
            features = self._features(card)
            if features is None:
                return 1.0
            return self._score_play(ctx, action, features, card, incoming)
        if kind == "end_turn":
            return self._score_end_turn(ctx, incoming)
        if kind == "use_potion":
            return self._score_potion(ctx, action, incoming)
        if kind == "drop_potion":
            return -40.0
        return 0.0

    def _score_play(self, ctx, action, features, card, incoming):
        if features.is_curse_or_status or features.unplayable:
            return -250.0

        living = list(getattr(ctx, "living_enemies", None) or ())
        living_count = len(living)
        target = self._safe_target(ctx, action)
        target_hp = self._enemy_hp(target)
        damage = features.total_damage or 0
        block = features.block or 0
        score = 0.0

        if damage > 0:
            if target is None and not features.is_aoe:
                return -60.0
            if features.is_aoe:
                score += damage * 1.05 * max(1, min(living_count, 4))
                if target_hp is not None and damage >= target_hp:
                    score += 30.0
                    if living_count == 1:
                        score += 220.0
            else:
                score += damage * 1.2
                if target_hp is not None:
                    if damage >= target_hp:
                        score += 45.0
                        if living_count == 1:
                            score += 220.0
                    elif damage >= target_hp * 0.65:
                        score += 3.0

        if block > 0:
            current_block = self._int(getattr(ctx, "block", 0), 0)
            unblocked = max(0, incoming - current_block)
            effective = min(block, unblocked)
            score += effective * 1.25
            score += max(0, block - effective) * 0.15
            if effective > 0 and self._hp_ratio(ctx) < 0.4:
                score += effective * 0.35

        score += (features.draw or 0) * 3.2
        score += (features.energy_gain or 0) * 5.0
        score += (features.star_gain or 0) * 0.9
        heal_multiplier = 2.4 if self._hp_ratio(ctx) < 0.6 else 1.4
        score += (features.heal or 0) * heal_multiplier
        score += (features.apply_vulnerable or 0) * 3.6
        score += (features.apply_weak or 0) * 3.2
        score += (features.apply_poison or 0) * 2.6
        if features.gain_strength:
            turn = self._int(getattr(ctx, "turn", 1), 1)
            score += features.gain_strength * (4.0 + max(0, 4 - turn) * 1.5)
        if features.gain_dexterity:
            score += features.gain_dexterity * 2.8
        if features.gain_focus:
            score += features.gain_focus * 3.0

        text = self._card_text(card)
        if "osty" in text or "summon" in text or "召唤" in text:
            score += 6.0
        if "doom" in text or "厄运" in text:
            score += 5.0

        if not features.is_x_cost:
            cost = features.energy_cost or 0
            score -= cost * 0.4
        return score

    def _score_end_turn(self, ctx, incoming):
        energy = self._int(getattr(ctx, "energy", 0), 0)
        score = 0.0
        if energy <= 0:
            score += 80.0
        playable = 0
        for card in getattr(ctx, "hand", None) or ():
            features = self._features(card)
            if features is None:
                continue
            if features.unplayable or features.is_curse_or_status:
                continue
            if (features.energy_cost or 0) <= energy:
                playable += 1
        score -= playable * 6.0
        if incoming <= 0:
            score += 4.0
        if incoming >= self._int(getattr(ctx, "hp", 0), 0) and incoming > 0:
            score -= 40.0
        return score

    def _score_potion(self, ctx, action, incoming):
        text = self._action_text(action)
        score = 0.5
        heals = ("heal", "治疗", "回复", "恢复生命")
        blocks = ("block", "格挡", "护盾")
        hurts = ("damage", "伤害", "打击")
        if any(word in text for word in heals) and self._hp_ratio(ctx) < 0.5:
            score += 30.0
        if any(word in text for word in blocks):
            if incoming > 0 and self._hp_ratio(ctx) < 0.6:
                score += 15.0
        if any(word in text for word in hurts):
            living = list(getattr(ctx, "living_enemies", None) or ())
            if len(living) == 1:
                hp = self._enemy_hp(living[0])
                if hp is not None and hp <= 25:
                    score += 30.0
        hp_now = self._int(getattr(ctx, "hp", 0), 0)
        if incoming >= hp_now and incoming > 0:
            if any(word in text for word in blocks) or any(
                word in text for word in heals
            ):
                score += 20.0
        if self._hp_ratio(ctx) > 0.7 and not any(word in text for word in hurts):
            score -= 2.0
        return score

    # ------------------------------------------------------------------
    # Card reward
    # ------------------------------------------------------------------
    def decide_card_reward(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无选牌动作")
        key = self._run_key(ctx)
        deck = list(getattr(ctx, "master_deck", None) or ())
        skip_score = 0.5
        if len(deck) >= 26:
            skip_score += 3.0

        pairs = []
        for action in actions:
            kind = action.get("kind")
            if kind == "card_take":
                try:
                    card = card_for_action(ctx, action)
                except Exception:
                    card = action.get("params") or {}
                pairs.append((action, self._score_card_reward(ctx, card)))
            elif kind == "card_alternative":
                try:
                    alternative = str(classify_card_alternative(action) or "").lower()
                except Exception:
                    alternative = ""
                if alternative == "skip":
                    pairs.append((action, skip_score))
                else:
                    pairs.append((action, -5.0))
            else:
                pairs.append((action, -5.0))

        ordered = self._ordered(pairs)
        if not ordered:
            return safe_fallback_decision(observation, "无合法选牌动作")
        best_action, best_score = ordered[0]
        if best_action.get("kind") == "card_alternative" and best_score <= skip_score:
            self._skipped_card_rewards.add(key)
        scored = tuple(ordered[:3])
        return choose_action(
            best_action,
            summary="评估卡组构成后选择或跳过卡牌",
            scored=scored,
        )

    # ------------------------------------------------------------------
    # Rewards
    # ------------------------------------------------------------------
    def decide_reward(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励阶段无合法动作")
        key = self._run_key(ctx)
        open_slots = tuple(getattr(ctx, "open_potion_slots", ()) or ()) if ctx else ()

        pairs = []
        for action in actions:
            kind = action.get("kind")
            params = action.get("params")
            if not isinstance(params, dict):
                params = {}
            score = 0.0
            if kind == "reward_skip":
                score = 0.0
            elif kind == "reward_take":
                reward_type = str(params.get("type") or "").lower()
                if "gold" in reward_type:
                    gold = self._int(params.get("gold"), 0)
                    score = 20.0 + min(15.0, gold * 0.2)
                elif "relic" in reward_type:
                    score = 60.0
                elif "potion" in reward_type:
                    score = 30.0 if open_slots else -5.0
                elif "card" in reward_type:
                    score = -50.0 if key in self._skipped_card_rewards else 35.0
                elif "key" in reward_type or "sapphire" in reward_type:
                    score = 40.0
                else:
                    score = 15.0
            else:
                score = -10.0
            pairs.append((action, score))
        return self._finalize(observation, pairs, "领取有用奖励，跳过风险选项")

    # ------------------------------------------------------------------
    # Map
    # ------------------------------------------------------------------
    def decide_map(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "地图阶段无合法动作")
        weights = self._map_weights(ctx)
        graph = None
        try:
            graph = MapGraph.from_observation(observation)
        except Exception:
            graph = None

        pairs = []
        for action in actions:
            if action.get("kind") != "map_go":
                pairs.append((action, -30.0))
                continue
            params = action.get("params")
            if not isinstance(params, dict):
                params = {}
            node_type = str(params.get("type") or "")
            score = self._node_weight(weights, node_type)
            if graph is not None:
                col = self._int(params.get("col"), -1)
                row = self._int(params.get("row"), -1)
                if col >= 0 and row >= 0:
                    try:
                        future = float(graph.best_path_score(col, row, weights))
                    except Exception:
                        future = 0.0
                    if math.isfinite(future):
                        score += future * 0.35
            pairs.append((action, score))
        return self._finalize(observation, pairs, "结合血量与资源选择下一节点")

    def _node_weight(self, weights, node_type):
        if not node_type:
            return 1.0
        if node_type in weights:
            return weights[node_type]
        key = node_type.replace(" ", "").replace("_", "").lower()
        canonical = _NODE_ALIASES.get(key)
        if canonical is not None and canonical in weights:
            return weights[canonical]
        return 1.0

    def _map_weights(self, ctx):
        hp_ratio = self._hp_ratio(ctx)
        gold = self._int(getattr(ctx, "gold", 0), 0) if ctx is not None else 0
        act_index = self._int(getattr(ctx, "act_index", 0), 0) if ctx is not None else 0
        weights = {
            "Monster": 1.2,
            "Elite": 3.4,
            "RestSite": 2.2,
            "Shop": 2.0,
            "Treasure": 3.2,
            "Unknown": 2.0,
            "Boss": 6.0,
            "SecondBoss": 6.5,
        }
        if hp_ratio < 0.42:
            weights["Elite"] = -2.0
            weights["RestSite"] = 6.0
            weights["Shop"] = 3.0
            weights["Unknown"] = 1.2
        elif hp_ratio < 0.62:
            weights["Elite"] = 1.2
            weights["RestSite"] = 4.0
        elif hp_ratio < 0.8:
            weights["Elite"] = 3.0
        else:
            weights["Elite"] = 4.6
        if gold >= 220:
            weights["Shop"] = max(weights["Shop"], 3.4)
        elif gold < 90:
            weights["Shop"] = min(weights["Shop"], 1.2)
        if act_index >= 1:
            weights["Elite"] += 0.6
        return weights

    # ------------------------------------------------------------------
    # Shop
    # ------------------------------------------------------------------
    def decide_shop(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店阶段无合法动作")
        if ctx is None:
            return self._finalize(
                observation,
                [(action, 1.0) for action in actions],
                "商店状态解析失败，保底离开",
            )

        key = self._run_key(ctx)
        attempts = self._shop_attempts.setdefault(key, [])
        gold = self._int(getattr(ctx, "gold", 0), 0)

        pairs = []
        for action in actions:
            kind = action.get("kind")
            if kind == "shop_leave":
                pairs.append((action, 0.8))
            elif kind == "shop_buy":
                pairs.append(
                    (action, self._score_shop_buy(ctx, action, gold, attempts))
                )
            else:
                pairs.append((action, -20.0))

        ordered = self._ordered(pairs)
        if not ordered:
            return safe_fallback_decision(observation, "商店无合法动作")
        best_action = ordered[0][0]
        if best_action.get("kind") == "shop_buy":
            attempts.append(self._action_ident(best_action))
            if len(attempts) > 20:
                del attempts[:-10]
        scored = tuple(ordered[:3])
        return choose_action(
            best_action,
            summary="按金币性价比购买，保留退出弹性",
            scored=scored,
        )

    def _shop_buy(self_ctx_guard, *args, **kwargs):
        raise NotImplementedError

    def _removal_value(self, ctx):
        deck = list(getattr(ctx, "master_deck", None) or ())
        curses = sum(1 for card in deck if self._is_curse_or_status(card))
        filler = 0
        for card in deck:
            ident = str(card.get("id") or card.get("name") or "").lower()
            if (
                "strike" in ident
                or "defend" in ident
                or "打击" in ident
                or "防御" in ident
            ):
                filler += 1
        return min(12.0 + curses * 14.0 + min(filler, 6) * 3.4, 55.0)

    def _score_shop_buy(self, ctx, action, gold, attempts):
        params = action.get("params")
        if not isinstance(params, dict):
            params = {}
        entry_type = str(params.get("entryType") or "other").lower()
        cost = self._int(params.get("cost"), 0)
        if cost > gold:
            return -30.0

        if entry_type == "card_removal":
            value = self._removal_value(ctx)
        elif entry_type == "relic":
            value = 34.0
        elif entry_type == "potion":
            open_slots = tuple(getattr(ctx, "open_potion_slots", ()) or ())
            value = 10.0 if open_slots else -25.0
        elif entry_type == "card":
            try:
                card = card_for_action(ctx, action)
            except Exception:
                card = params
            value = self._score_card_reward(ctx, card) * 0.55
        else:
            value = 4.0

        identifier = self._action_ident(action)
        if identifier in attempts:
            value -= 30.0
        if len(attempts) > 10:
            value -= 40.0

        score = value - cost * 0.22
        if score > 0:
            score += 1.0
        return score

    # ------------------------------------------------------------------
    # Rest site
    # ------------------------------------------------------------------
    def decide_rest(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "休息处无合法动作")

        hp_ratio = self._hp_ratio(ctx)
        upgradable = 0
        if ctx is not None:
            for card in getattr(ctx, "master_deck", None) or ():
                if self._is_curse_or_status(card):
                    continue
                if not card.get("upgrade"):
                    upgradable += 1

        pairs = []
        for action in actions:
            kind = action.get("kind")
            score = 0.0
            if kind == "rest_choose":
                try:
                    option = str(classify_rest_action(action) or "").lower()
                except Exception:
                    option = ""
                text = self._action_text(action)
                is_smith = (
                    "smith" in option
                    or "upgrade" in option
                    or "锻造" in text
                    or "升级" in text
                )
                is_rest = (
                    "rest" in option
                    or "heal" in option
                    or "sleep" in option
                    or "休息" in text
                    or "回复" in text
                    or "治疗" in text
                )
                if is_smith:
                    if upgradable <= 0:
                        score = -15.0
                    elif hp_ratio >= 0.58:
                        score = 26.0
                    else:
                        score = 12.0
                elif is_rest:
                    if hp_ratio < 0.5:
                        score = 40.0
                    elif hp_ratio < 0.72:
                        score = 18.0
                    else:
                        score = 4.0
                else:
                    score = 3.0
            pairs.append((action, score))
        return self._finalize(observation, pairs, "在回血与升级之间权衡")

    # ------------------------------------------------------------------
    # Event
    # ------------------------------------------------------------------
    def decide_event(self, observation):
        ctx = self._ctx(observation)
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件阶段无合法动作")

        key = self._run_key(ctx)
        history = self._event_attempts.setdefault(key, [])
        hp_ratio = self._hp_ratio(ctx)

        pairs = []
        for action in actions:
            if action.get("kind") != "event_choose":
                pairs.append((action, 0.0))
                continue
            text = self._action_text(action)
            score = 5.0
            if "诅咒" in text or "curse" in text:
                score -= 16.0
            if "失去" in text or "lose" in text:
                score -= 5.0
            if "伤害" in text or "damage" in text:
                score -= 3.0 if hp_ratio > 0.5 else 8.0
            if "遗物" in text or "relic" in text:
                score += 18.0
            if "金币" in text or "gold" in text:
                score += 7.0
            if "最大生命" in text or "max hp" in text:
                score += 12.0
            if "治疗" in text or "回复" in text or "heal" in text:
                score += 9.0 * (1.6 if hp_ratio < 0.55 else 1.0)
            if "升级" in text or "upgrade" in text:
                score += 7.0
            if "移除" in text or "remove" in text:
                score += 6.0
            if "离开" in text or "leave" in text or "继续" in text:
                score += 1.5
            if self._action_ident(action) in history:
                score -= 45.0
            pairs.append((action, score))

        ordered = self._ordered(pairs)
        if not ordered:
            return safe_fallback_decision(observation, "事件无合法动作")
        best_action = ordered[0][0]
        if best_action.get("kind") == "event_choose":
            history.append(self._action_ident(best_action))
            if len(history) > 20:
                del history[:-10]
        scored = tuple(ordered[:3])
        return choose_action(
            best_action,
            summary="权衡事件收益与风险后选择",
            scored=scored,
        )

    # ------------------------------------------------------------------
    # Treasure / Act
    # ------------------------------------------------------------------
    def decide_treasure(self, observation):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "宝箱阶段无合法动作")
        pairs = []
        for action in actions:
            score = 100.0 if action.get("kind") == "treasure_open" else 0.0
            pairs.append((action, score))
        return self._finalize(observation, pairs, "开启宝箱获取资源")

    def decide_act(self, observation):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "章节推进无合法动作")
        pairs = []
        for action in actions:
            score = 100.0 if action.get("kind") == "act_proceed" else 0.0
            pairs.append((action, score))
        return self._finalize(observation, pairs, "推进到下一章节")

    # ------------------------------------------------------------------
    # Selection screens
    # ------------------------------------------------------------------
    def decide_selection(self, observation, scope=None):
        if not isinstance(scope, dict):
            scope = {}
            if isinstance(observation, dict):
                scope = observation.get("selectionScope") or {}
        try:
            ctx = self._ctx(observation)
            candidates = scope.get("candidates")
            if not isinstance(candidates, list):
                candidates = []
            ranked = self._rank_candidates(ctx, scope, candidates)
            if not ranked:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    summary="无候选卡牌，取消选择",
                )
            intent = self._selection_intent(scope)
            min_count = self._int(scope.get("min"), 0)
            beneficial = intent in ("discard", "exhaust", "remove", "transform")
            prefer_min = True
            if beneficial and min_count <= 0:
                prefer_min = False
            return make_selection_decision(
                scope,
                ranked,
                prefer_min=prefer_min,
                summary="按卡牌价值排序完成选择",
            )
        except Exception:
            return safe_fallback_decision(
                observation if isinstance(observation, dict) else {},
                "选择阶段兜底",
            )

    def _selection_intent(self, scope):
        try:
            raw = classify_selection_intent(scope)
        except Exception:
            raw = ""
        intent = str(raw or "").lower()
        prompt = str(scope.get("prompt") or "").lower()
        blob = intent + " " + prompt
        if "exhaust" in blob or "消耗" in blob:
            return "exhaust"
        if "discard" in blob or "弃置" in blob or "丢弃" in blob:
            return "discard"
        if "remove" in blob or "移除" in blob:
            return "remove"
        if "transform" in blob or "转化" in blob or "变形" in blob:
            return "transform"
        if "upgrade" in blob or "升级" in blob:
            return "upgrade"
        if "duplicate" in blob or "复制" in blob:
            return "duplicate"
        return intent or "choose"

    def _rank_candidates(self, ctx, scope, candidates):
        intent = self._selection_intent(scope)
        scored = []
        for position, candidate in enumerate(candidates):
            if not isinstance(candidate, dict):
                continue
            index = candidate.get("index")
            if not isinstance(index, int):
                index = position
            card = self._resolve_candidate_card(ctx, candidate)
            scored.append((index, self._card_keep_value(card)))
        if not scored:
            return []

        unique = {}
        for index, value in scored:
            if index not in unique:
                unique[index] = value
        items = list(unique.items())
        want_low = intent in ("discard", "exhaust", "remove", "transform")
        if want_low:
            items.sort(key=lambda pair: (pair[1], pair[0]))
        else:
            items.sort(key=lambda pair: (-pair[1], pair[0]))
        return [index for index, _ in items]

    def _resolve_candidate_card(self, ctx, candidate):
        if not isinstance(candidate, dict):
            return {}
        card = dict(candidate)
        if ctx is not None:
            handle = candidate.get("handle")
            card_id = candidate.get("id")
            hand_by_id = getattr(ctx, "hand_by_id", None)
            if isinstance(hand_by_id, dict):
                for key in (handle, card_id):
                    if key is None:
                        continue
                    try:
                        found = hand_by_id.get(key)
                    except Exception:
                        found = None
                    if isinstance(found, dict):
                        return found
            for entry in getattr(ctx, "hand", None) or ():
                if not isinstance(entry, dict):
                    continue
                if handle and entry.get("handle") == handle:
                    return entry
                if handle and entry.get("cardInstanceId") == handle:
                    return entry
                if card_id and entry.get("id") == card_id:
                    return entry
            for entry in getattr(ctx, "master_deck", None) or ():
                if not isinstance(entry, dict):
                    continue
                if card_id and entry.get("id") == card_id:
                    return entry
        return card

    # ------------------------------------------------------------------
    # Other
    # ------------------------------------------------------------------
    def decide_other(self, observation):
        actions = self._actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "无合法动作")
        priority = {
            "act_proceed": 100.0,
            "treasure_open": 90.0,
            "map_go": 80.0,
            "reward_take": 70.0,
            "card_take": 60.0,
            "rest_choose": 50.0,
            "event_choose": 50.0,
            "shop_buy": 30.0,
            "end_turn": 5.0,
            "shop_leave": 10.0,
        }
        pairs = [(action, priority.get(action.get("kind"), 20.0)) for action in actions]
        return self._finalize(observation, pairs, "执行当前可用动作")


ALGORITHMS = {
    "necrobinder_a0_deepseek_flash": (
        lambda params: NecrobinderA0DeepSeekFlashBot(),
        {
            "display_name": "亡灵A0 · DeepSeek-Flash",
            "family": "Necrobinder-A0",
            "color": "#38bdf8",
            "version": "1.0.0",
            "description": (
                "亡灵契约者 A0 机器人：以缚魂者与奥斯提召唤为核心，"
                "稳健运营厄运斩杀、卡组精简与路线风险控制。"
            ),
        },
    ),
}
