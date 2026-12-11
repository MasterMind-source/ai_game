from __future__ import annotations

import math
from typing import Any

from sl2_arena.agents.sdk import (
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
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
)


# ---------------------------------------------------------------------------
# Small protocol-safe helpers
# ---------------------------------------------------------------------------


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _text_of(obj: Any) -> str:
    if isinstance(obj, str):
        return obj.lower()
    if not isinstance(obj, dict):
        return ""
    parts: list[str] = []
    for key in (
        "name",
        "id",
        "title",
        "renderedDesc",
        "description",
        "text",
        "prompt",
        "type",
        "entryType",
        "rewardType",
    ):
        value = obj.get(key)
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict):
                    parts.append(_text_of(item))
    return " ".join(parts).lower()


def _features(card: Any):
    try:
        return parse_card_features(card)
    except Exception:
        return None


def _legal_actions(observation: dict) -> list[dict]:
    rows = observation.get("legalActions") or []
    result: list[dict] = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("actionId"), int):
            result.append(row)
    return result


def _action_key(action: dict) -> tuple[str, str]:
    return (
        str(action.get("kind") or ""),
        str(action.get("handle") or action.get("actionId") or ""),
    )


def _screen_signature(actions: list[dict]) -> tuple[str, ...]:
    return tuple(
        sorted(
            f"{action.get('kind')}:{action.get('handle') or action.get('actionId')}"
            for action in actions
        )
    )


def _canonical_node_type(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in ("monster", "combat", "fight", "enemy"):
        return "Monster"
    if text in ("elite", "elites"):
        return "Elite"
    if text in ("rest", "restsite", "rest_site", "camp", "campfire"):
        return "RestSite"
    if text in ("shop", "merchant", "store"):
        return "Shop"
    if text in ("treasure", "chest"):
        return "Treasure"
    if text in ("unknown", "event", "question", "questionmark"):
        return "Unknown"
    if text in ("boss",):
        return "Boss"
    if text in ("secondboss", "second_boss", "boss2"):
        return "SecondBoss"
    return str(value or "")


_MAP_NAMES = {
    "Monster": "普通战斗",
    "Elite": "精英",
    "RestSite": "休息处",
    "Shop": "商店",
    "Treasure": "宝箱",
    "Unknown": "未知",
    "Boss": "Boss",
    "SecondBoss": "第二Boss",
}


def _potion_count(ctx) -> int:
    count = 0
    for potion in getattr(ctx, "potions", ()) or ():
        if isinstance(potion, dict) and not potion.get("empty") and potion.get("id"):
            count += 1
    return count


def _summon_alive(ctx) -> bool:
    if ctx is None:
        return False
    for ally in getattr(ctx, "allies", ()) or ():
        if not isinstance(ally, dict):
            continue
        if ally.get("dead") or ally.get("isDead"):
            continue
        if _finite(ally.get("hp"), 1.0) <= 0:
            continue
        return True
    return False


def _summon_low(ctx) -> bool:
    if ctx is None:
        return False
    for ally in getattr(ctx, "allies", ()) or ():
        if not isinstance(ally, dict):
            continue
        if ally.get("dead") or ally.get("isDead"):
            continue
        hp = _finite(ally.get("hp"), 1.0)
        max_hp = _finite(ally.get("maxHp") or ally.get("max_hp"), 0.0)
        if hp > 0 and max_hp > 0 and hp / max_hp < 0.4:
            return True
    return False


def _power_amount(entity: Any, keywords: tuple[str, ...]) -> float:
    if not isinstance(entity, dict):
        return 0.0
    direct = entity.get("doom")
    if direct is not None:
        return _finite(direct)
    for key in ("powers", "statuses", "status", "debuffs", "buffs", "intents"):
        rows = entity.get(key)
        if not isinstance(rows, (list, tuple)):
            continue
        for row in rows:
            text = _text_of(row)
            if not any(keyword in text for keyword in keywords):
                continue
            if isinstance(row, dict):
                amount = (
                    row.get("amount")
                    or row.get("stacks")
                    or row.get("value")
                    or row.get("count")
                    or row.get("damage")
                )
                return _finite(amount, 1.0)
            return 1.0
    return 0.0


def _doom_pressure(ctx) -> bool:
    if ctx is None:
        return False
    pressure = False
    for enemy in getattr(ctx, "living_enemies", ()) or ():
        doom = _power_amount(enemy, ("doom", "厄运", "末日"))
        if doom <= 0:
            continue
        pressure = True
        try:
            if doom >= effective_hp(enemy):
                return True
        except Exception:
            return True
    return pressure


def _is_basic_text(text: str) -> bool:
    return any(keyword in text for keyword in ("strike", "defend", "打击", "防御"))


def _is_skip_like(action: dict) -> bool:
    try:
        label = str(classify_card_alternative(action)).lower()
    except Exception:
        label = ""
    text = _text_of(action.get("params") or {})
    return (
        "skip" in label
        or "cancel" in label
        or "leave" in label
        or "skip" in text
        or "跳过" in text
    )


def _is_card_reward_action(action: dict) -> bool:
    if action.get("kind") != "reward_take":
        return False
    params = action.get("params") or {}
    text = _text_of(params)
    return (
        "cardreward" in text
        or ("card" in text and "reward" in text)
        or bool(params.get("cardReward"))
        or isinstance(params.get("cards"), list)
        or isinstance(params.get("cardChoices"), list)
    )


def _effect_value(effect, *, include_combat: bool = True) -> float:
    if effect is None:
        return 0.0
    score = 0.0
    if include_combat:
        score += _finite(getattr(effect, "damage", 0)) * 1.3
        score += _finite(getattr(effect, "block", 0)) * 1.0
        score += _finite(getattr(effect, "aoe", 0)) * 0.8
    score += _finite(getattr(effect, "heal", 0)) * 1.4
    score += _finite(getattr(effect, "max_hp_gain", 0)) * 3.0
    score += _finite(getattr(effect, "gold_gain", 0)) * 0.25
    score += _finite(getattr(effect, "draw", 0)) * 2.0
    score += _finite(getattr(effect, "energy_gain", 0)) * 3.0
    score += _finite(getattr(effect, "upgrade_card", 0)) * 2.0
    score += _finite(getattr(effect, "remove_card", 0)) * 2.0
    score += _finite(getattr(effect, "transform_card", 0)) * 1.5
    score += _finite(getattr(effect, "obtain_relic", 0)) * 8.0
    score += _finite(getattr(effect, "obtain_potion", 0)) * 2.5
    score += _finite(getattr(effect, "obtain_card", 0)) * 2.0
    score -= _finite(getattr(effect, "max_hp_loss", 0)) * 3.0
    score -= _finite(getattr(effect, "hp_loss", 0)) * 2.0
    score -= _finite(getattr(effect, "gold_loss", 0)) * 0.25
    score -= _finite(getattr(effect, "curse_risk", 0)) * 8.0
    return score


def _card_quality(card: Any, ctx=None) -> float:
    features = _features(card)
    text = _text_of(card)
    if features is None:
        score = 1.0
        if any(keyword in text for keyword in ("summon", "osty", "召唤", "奥斯蒂")):
            score += 6.0
        if any(keyword in text for keyword in ("doom", "厄运", "末日")):
            score += 4.0
        return score

    if features.is_curse_or_status:
        return -60.0
    if features.unplayable:
        return -35.0

    score = 0.0
    damage = _finite(features.total_damage)
    if damage > 0.0:
        score += damage * 1.8
        if features.is_aoe:
            score += damage * 0.7 + 3.0
        if _finite(features.hits) > 1:
            score += _finite(features.hits) * 0.6

    score += _finite(features.block) * 1.05
    heal = _finite(features.heal)
    score += heal * (2.2 if ctx is not None and ctx.hp_ratio < 0.55 else 1.2)
    score += _finite(features.draw) * 3.0
    score += _finite(features.energy_gain) * 4.5
    score += _finite(features.star_gain) * 0.6
    score += _finite(features.apply_vulnerable) * 2.3
    score += _finite(features.apply_weak) * 2.1
    score += _finite(features.apply_poison) * 1.5
    score += _finite(features.gain_strength) * 4.5
    score += _finite(features.gain_dexterity) * 3.5
    score += _finite(features.gain_focus) * 3.5

    if features.exhausts:
        score -= 1.0
    if features.ethereal:
        score -= 1.5
    if features.retains:
        score += 0.5
    if features.has_enchantment:
        score += 0.5
    if features.upgraded:
        score += 0.8

    card_type = str(features.card_type or "").lower()
    if "power" in card_type:
        score += 3.0
    elif "skill" in card_type:
        score += 1.0

    cost = _finite(features.energy_cost, 0.0)
    if features.is_x_cost:
        score += 2.0 + (
            min(3.0, _finite(getattr(ctx, "energy", 0))) * 0.8 if ctx else 0.0
        )
    elif cost >= 0.0:
        score -= cost * 0.75

    star_cost = _finite(features.star_cost, 0.0)
    if star_cost > 0.0:
        score -= star_cost * 0.6

    if any(keyword in text for keyword in ("summon", "osty", "召唤", "奥斯蒂")):
        score += 7.5 if not _summon_alive(ctx) else 3.0
        if _summon_low(ctx):
            score += 1.5
    if any(keyword in text for keyword in ("doom", "厄运", "末日")):
        score += 5.0
    if any(keyword in text for keyword in ("sacrifice", "献祭")) and not _summon_alive(
        ctx
    ):
        score -= 1.5

    try:
        effect = parse_effect_text(text)
        score -= _finite(effect.hp_loss) * 2.5
        score -= _finite(effect.max_hp_loss) * 3.0
        score -= _finite(effect.curse_risk) * 6.0
        if effect.heal and not features.heal:
            score += _finite(effect.heal) * 0.8
        if effect.draw and not features.draw:
            score += _finite(effect.draw) * 2.0
    except Exception:
        pass

    rarity = str(features.rarity or "").lower()
    if "rare" in rarity:
        score += 4.0
    elif "uncommon" in rarity:
        score += 1.5

    return score


def _deck_profile(ctx) -> dict:
    profile = {
        "size": 0,
        "attacks": 0,
        "skills": 0,
        "powers": 0,
        "aoe": 0,
        "draw": 0,
        "curses": 0,
        "basics": 0,
        "upgradeable": [],
        "ids": {},
    }
    if ctx is None:
        return profile
    for card in getattr(ctx, "master_deck", ()) or ():
        if not isinstance(card, dict):
            continue
        profile["size"] += 1
        text = _text_of(card)
        card_id = str(card.get("id") or card.get("name") or "").upper()
        if card_id:
            profile["ids"][card_id] = profile["ids"].get(card_id, 0) + 1

        features = _features(card)
        if features is None:
            if _is_basic_text(text):
                profile["basics"] += 1
            continue

        card_type = str(features.card_type or "").lower()
        if "attack" in card_type:
            profile["attacks"] += 1
        if "skill" in card_type:
            profile["skills"] += 1
        if "power" in card_type:
            profile["powers"] += 1
        if features.is_aoe:
            profile["aoe"] += 1
        if features.draw:
            profile["draw"] += 1
        if features.is_curse_or_status:
            profile["curses"] += 1
        if _is_basic_text(text):
            profile["basics"] += 1
        if not features.upgraded and not features.is_curse_or_status:
            profile["upgradeable"].append(card)
    return profile


def _best_upgrade_value(profile: dict) -> float:
    best = 0.0
    for card in profile.get("upgradeable", ()):
        features = _features(card)
        if features is None:
            continue
        quality = _card_quality(card)
        value = 2.0 + min(8.0, max(0.0, quality) / 5.0)
        card_type = str(features.card_type or "").lower()
        if "power" in card_type:
            value += 2.0
        if features.total_damage or features.block:
            value += 1.0
        if value > best:
            best = value
    return best


def _card_reward_score(card: Any, ctx, profile: dict) -> float:
    features = _features(card)
    score = _card_quality(card, ctx)
    if features is None:
        return score
    if features.is_curse_or_status:
        return score

    card_id = str((card.get("id") if isinstance(card, dict) else "") or "").upper()
    copies = profile.get("ids", {}).get(card_id, 0) if card_id else 0
    score -= copies * 4.0

    card_type = str(features.card_type or "").lower()
    if "attack" in card_type and profile.get("attacks", 0) < 4:
        score += 3.0
    if "skill" in card_type and profile.get("skills", 0) < 4:
        score += 3.0
    if "power" in card_type and profile.get("powers", 0) == 0:
        score += 4.0
    if features.is_aoe and profile.get("aoe", 0) == 0:
        score += 4.0
    if features.draw and profile.get("draw", 0) == 0:
        score += 3.0
    if features.block and ctx is not None and ctx.hp_ratio < 0.6:
        score += 2.0
    if _finite(features.energy_cost) >= 3.0:
        score -= 1.0
    if profile.get("size", 0) > 35:
        score -= 3.0
    if profile.get("size", 0) < 12:
        score += 1.5

    text = _text_of(card)
    if any(keyword in text for keyword in ("summon", "osty", "召唤", "奥斯蒂")):
        score += 3.0
    if any(keyword in text for keyword in ("doom", "厄运", "末日")):
        score += 2.5
    return score


def _selection_candidate_score(
    candidate: dict,
    context_text: str,
    prefer_bad: bool,
    ctx,
) -> float:
    bundle = (
        candidate.get("cards")
        or candidate.get("bundle")
        or candidate.get("cardChoices")
    )
    if isinstance(bundle, dict):
        bundle = bundle.get("cards") or bundle.get("items") or []
    if isinstance(bundle, (list, tuple)) and bundle:
        bundle_score = sum(_card_quality(card, ctx) for card in bundle)
        return bundle_score

    features = _features(candidate)
    quality = _card_quality(candidate, ctx)
    text = _text_of(candidate) + " " + context_text

    if prefer_bad:
        score = -quality
        if features is not None and features.is_curse_or_status:
            score += 65.0
        elif any(keyword in text for keyword in ("curse", "诅咒", "status", "状态")):
            score += 45.0
        if features is not None and _is_basic_text(text):
            score += 18.0
        if features is not None:
            rarity = str(features.rarity or "").lower()
            card_type = str(features.card_type or "").lower()
            if "rare" in rarity or "power" in card_type:
                score -= 18.0
            if features.upgraded:
                score -= 8.0
        return score

    if any(
        keyword in context_text
        for keyword in ("upgrade", "smith", "升级", "锻造", "强化")
    ):
        if features is not None:
            if features.upgraded:
                return -100.0
            if features.is_curse_or_status:
                return -80.0
            score = quality * 1.4 + _finite(features.energy_cost) * 1.2
            if "power" in str(features.card_type or "").lower():
                score += 5.0
            if any(
                keyword in text
                for keyword in ("summon", "osty", "召唤", "奥斯蒂", "doom", "厄运")
            ):
                score += 4.0
            return score
        return quality

    if features is not None:
        rarity = str(features.rarity or "").lower()
        if "rare" in rarity:
            quality += 3.0
        elif "uncommon" in rarity:
            quality += 1.0
        if any(keyword in text for keyword in ("summon", "osty", "召唤", "奥斯蒂")):
            quality += 2.0
        if any(keyword in text for keyword in ("doom", "厄运", "末日")):
            quality += 1.5
    return quality


def _decision_with_scores(
    action: dict,
    scored: list[tuple[dict, float]],
    summary: str,
    thinking: str = "",
):
    chosen_id = action.get("actionId")
    chosen_score = None
    by_id: dict[int, tuple[dict, float]] = {}

    for item in scored:
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            continue
        candidate, raw_score = item
        if not isinstance(candidate, dict):
            continue
        action_id = candidate.get("actionId")
        if not isinstance(action_id, int):
            continue
        score = _finite(raw_score)
        if action_id == chosen_id:
            if chosen_score is None or score > chosen_score:
                chosen_score = score
        else:
            previous = by_id.get(action_id)
            if previous is None or score > previous[1]:
                by_id[action_id] = (candidate, score)

    if chosen_score is None:
        chosen_score = 0.0

    others = sorted(
        by_id.values(),
        key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)),
    )
    rows = [(action, chosen_score)] + others[:2]
    return choose_action(
        action,
        summary=summary,
        thinking=thinking,
        scored=rows,
    )


def _map_graph(observation: dict):
    try:
        return MapGraph.from_observation(observation)
    except Exception:
        return None


def _map_weights(ctx) -> dict[str, float]:
    hp = _finite(getattr(ctx, "hp_ratio", 0.0))
    gold = _finite(getattr(ctx, "gold", 0.0))
    elite_weight = 2.0 if hp > 0.75 else (-2.0 if hp < 0.55 else 0.5)
    rest_weight = 3.0 if hp < 0.6 else 1.0
    shop_weight = 2.0 if gold >= 150 else 0.6
    return {
        "Monster": 1.0,
        "Elite": elite_weight,
        "RestSite": rest_weight,
        "Shop": shop_weight,
        "Treasure": 2.5,
        "Unknown": 1.0,
        "Boss": 1.0,
        "SecondBoss": 1.0,
    }


def _map_immediate_score(node_type: str, ctx) -> float:
    hp = _finite(getattr(ctx, "hp_ratio", 0.0))
    gold = _finite(getattr(ctx, "gold", 0.0))
    if node_type == "RestSite":
        return 5.5 if hp < 0.55 else 2.2
    if node_type == "Shop":
        if gold >= 120:
            return 4.5
        return 2.0 if gold >= 70 else 0.8
    if node_type == "Elite":
        if hp > 0.78 and (_potion_count(ctx) > 0 or hp > 0.9):
            return 5.5
        if hp > 0.65:
            return 2.0
        return -5.0
    if node_type == "Treasure":
        return 6.0
    if node_type == "Unknown":
        return 3.2 if hp > 0.45 else 1.0
    if node_type == "Monster":
        return 2.0 if hp > 0.35 else 0.5
    if node_type in ("Boss", "SecondBoss"):
        return 2.0
    return 1.0


class NecrobinderA0Bot(BaseArenaBot):
    """Necrobinder A0 bot focused on Osty summons, Doom pressure and safe routes."""

    def __init__(self):
        super().__init__()
        self._skipped_card_rewards: set[tuple[Any, Any]] = set()
        self._shop_attempts: set[tuple[str, str]] = set()
        self._event_attempts: set[tuple[str, str]] = set()
        self._last_shop_signature = None
        self._last_event_signature = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def on_run_start(self, seed: str) -> None:
        try:
            super().on_run_start(seed)
        except Exception:
            pass
        self._skipped_card_rewards = set()
        self._shop_attempts = set()
        self._event_attempts = set()
        self._last_shop_signature = None
        self._last_event_signature = None

    def _decide(self, observation: dict):
        try:
            return super()._decide(observation)
        except Exception:
            return safe_fallback_decision(observation, "决策异常，安全兜底")

    # ------------------------------------------------------------------
    # Combat
    # ------------------------------------------------------------------

    def _score_potion(
        self,
        ctx,
        action: dict,
        incoming: int,
        unblocked: int,
        lethal_incoming: bool,
        doom_pressure: bool,
    ) -> float:
        params = action.get("params") or {}
        slot = (
            params.get("slot")
            if params.get("slot") is not None
            else params.get("slotIndex")
            if params.get("slotIndex") is not None
            else params.get("potionSlot")
        )
        potion = None
        for item in getattr(ctx, "potions", ()) or ():
            if not isinstance(item, dict) or item.get("empty"):
                continue
            if slot is not None and (
                item.get("slot") == slot or item.get("slotIndex") == slot
            ):
                potion = item
                break
        if potion is None:
            potion_id = params.get("potionId") or params.get("id")
            if potion_id is not None:
                for item in getattr(ctx, "potions", ()) or ():
                    if not isinstance(item, dict) or item.get("empty"):
                        continue
                    if item.get("id") == potion_id:
                        potion = item
                        break
        if potion is None:
            for item in getattr(ctx, "potions", ()) or ():
                if isinstance(item, dict) and not item.get("empty") and item.get("id"):
                    potion = item
                    break

        text = _text_of(potion or {}) + " " + _text_of(params)
        if any(
            keyword in text
            for keyword in ("would die", "死亡时", "自动使用", "automatic")
        ):
            return -20.0

        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None

        target = None
        try:
            target = target_enemy_for_action(ctx, action)
        except Exception:
            target = None

        base = _effect_value(effect, include_combat=True)
        if effect is not None and target is not None:
            potion_damage = _finite(effect.damage)
            if potion_damage > 0 and potion_damage >= effective_hp(target):
                base += 70.0

        emergency = (
            lethal_incoming
            or _finite(ctx.hp_ratio) < 0.32
            or (
                str(getattr(ctx, "room_type", "")) in ("Boss", "SecondBoss")
                and _finite(ctx.hp_ratio) < 0.6
            )
        )
        if doom_pressure and effect is not None and effect.block:
            base += 8.0

        if base <= 0.0:
            return 4.0 if emergency else -10.0
        if emergency:
            return 8.0 + base * 1.2
        if str(getattr(ctx, "room_type", "")) in ("Elite", "Boss", "SecondBoss"):
            return 1.0 + base * 0.6
        return base * 0.15 - 6.0

    def _score_combat_action(
        self,
        ctx,
        action: dict,
        incoming: int,
        unblocked: int,
        lethal_incoming: bool,
        doom_pressure: bool,
    ) -> float:
        kind = str(action.get("kind") or "")

        if kind == "end_turn":
            if unblocked <= 0:
                return 1.0
            if lethal_incoming:
                return -40.0
            return -min(18.0, unblocked * 0.7)

        if kind == "drop_potion":
            return -50.0

        if kind == "use_potion":
            return self._score_potion(
                ctx,
                action,
                incoming,
                unblocked,
                lethal_incoming,
                doom_pressure,
            )

        if kind != "play_card":
            return 0.0

        card = card_for_action(ctx, action)
        features = _features(card)
        if not card or features is None:
            return -100.0
        if features.is_curse_or_status or features.unplayable:
            return -100.0

        target = target_enemy_for_action(ctx, action)
        text = _text_of(card)
        enemies = list(getattr(ctx, "hittable_enemies", ()) or ())
        enemy_count = max(1, len(enemies))
        score = 0.0

        damage = _finite(features.total_damage)
        if damage > 0.0:
            if target is not None:
                if features.can_kill(target):
                    score += 75.0
                    score += min(35.0, max(0.0, enemy_incoming_damage(target)))
                else:
                    score += damage * 2.0
                    score += min(15.0, max(0.0, enemy_incoming_damage(target))) * 0.5
                if damage > effective_hp(target) * 2.0 and not features.is_aoe:
                    score -= 3.0
            else:
                score += damage * 1.8 * (enemy_count if features.is_aoe else 1)
                if features.is_aoe:
                    kills = sum(1 for enemy in enemies if features.can_kill(enemy))
                    score += kills * 38.0
                    if enemies and kills >= len(enemies):
                        score += 80.0

        block = _finite(features.block)
        if block > 0.0:
            if incoming > 0 or doom_pressure:
                effective = max(0.0, float(unblocked))
                score += min(block, effective) * 2.2
                score += max(0.0, block - effective) * 0.25
                if lethal_incoming and block >= effective:
                    score += 55.0
            else:
                score += block * 0.35
            if doom_pressure:
                score += block * 0.7

        heal = _finite(features.heal)
        if heal > 0.0:
            ratio = _finite(ctx.hp_ratio)
            if ratio < 0.35:
                score += heal * 3.0
            elif ratio < 0.6:
                score += heal * 2.0
            else:
                score += heal * 0.7
            if lethal_incoming and (ctx.hp + heal - unblocked) > 0:
                score += 35.0

        score += _finite(features.draw) * 3.2
        score += _finite(features.energy_gain) * 4.0
        score += _finite(features.star_gain) * 0.5
        score += _finite(features.apply_vulnerable) * 2.2
        score += _finite(features.apply_weak) * 2.0
        score += _finite(features.apply_poison) * 1.4

        scaling_multiplier = (
            1.3
            if str(getattr(ctx, "room_type", "")) in ("Elite", "Boss", "SecondBoss")
            else 1.0
        )
        score += _finite(features.gain_strength) * 4.0 * scaling_multiplier
        score += _finite(features.gain_dexterity) * 3.2 * scaling_multiplier
        score += _finite(features.gain_focus) * 3.2 * scaling_multiplier

        if any(keyword in text for keyword in ("summon", "osty", "召唤", "奥斯蒂")):
            score += 7.0 if not _summon_alive(ctx) else 2.5
            if _summon_low(ctx):
                score += 2.0
        if any(keyword in text for keyword in ("doom", "厄运", "末日")):
            score += 4.5
            if doom_pressure:
                score += 5.0
        if any(keyword in text for keyword in ("sacrifice", "献祭")):
            if not _summon_alive(ctx):
                score -= 8.0
            else:
                score += 1.0

        try:
            effect = parse_effect_text(text)
            score -= _finite(effect.hp_loss) * 2.5
            score -= _finite(effect.max_hp_loss) * 3.0
            score -= _finite(effect.curse_risk) * 6.0
        except Exception:
            pass

        cost = _finite(features.energy_cost, 0.0)
        if features.is_x_cost:
            score += 2.0 + _finite(ctx.energy) * 0.8
        elif cost > 0.0:
            score -= cost * 0.9
            if (
                ctx.energy - cost <= 0
                and score < 8.0
                and not features.draw
                and not features.energy_gain
                and not features.is_aoe
            ):
                score -= 0.5

        if features.exhausts:
            score -= 0.8
        if features.ethereal:
            score -= 1.2
        if features.retains:
            score += 0.4
        if features.has_enchantment:
            score += 0.4
        if features.upgraded:
            score += 0.5
        if features.triggers_selection:
            score += 1.0

        return score

    def decide_combat(self, observation: dict):
        ctx = extract_context(observation)
        if not ctx.in_combat:
            return self.decide_other(observation)

        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "战斗阶段无合法动作")

        incoming = total_incoming_damage(ctx.living_enemies)
        unblocked = max(0, incoming - ctx.block)
        lethal_incoming = unblocked >= ctx.hp and ctx.hp > 0
        doom_pressure = _doom_pressure(ctx)

        scored: list[tuple[dict, float]] = []
        for action in actions:
            score = self._score_combat_action(
                ctx,
                action,
                incoming,
                unblocked,
                lethal_incoming,
                doom_pressure,
            )
            scored.append((action, score))

        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        kind = str(chosen.get("kind") or "")

        if kind == "play_card":
            card = card_for_action(ctx, chosen) or {}
            features = _features(card)
            target = target_enemy_for_action(ctx, chosen)
            card_name = str(card.get("name") or card.get("id") or "卡牌")
            if (
                features is not None
                and target is not None
                and features.can_kill(target)
            ):
                reason = "完成击杀"
            elif (
                features is not None and _finite(features.block) > 0 and lethal_incoming
            ):
                reason = "阻挡致命伤害"
            elif features is not None and any(
                keyword in _text_of(card)
                for keyword in ("summon", "osty", "召唤", "奥斯蒂")
            ):
                reason = "召唤奥斯蒂建立场面"
            elif features is not None and any(
                keyword in _text_of(card) for keyword in ("doom", "厄运", "末日")
            ):
                reason = "施加厄运压力"
            elif features is not None and _finite(features.total_damage) > 0:
                reason = "输出伤害处理威胁"
            else:
                reason = "优化当前节奏"
            summary = f"打出「{card_name}」：{reason}。"
        elif kind == "use_potion":
            summary = "使用药水化解当前战斗威胁。"
        elif kind == "end_turn":
            if lethal_incoming:
                summary = "无法完全化解伤害，保留资源结束回合。"
            else:
                summary = "当前手牌收益不足，结束回合保留防御节奏。"
        elif kind == "drop_potion":
            summary = "丢弃低价值药水，为后续腾出空间。"
        else:
            summary = "选择当前战斗中最优动作。"

        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Card reward
    # ------------------------------------------------------------------

    def _score_card_alternative(self, ctx, action: dict, profile: dict) -> float:
        if _is_skip_like(action):
            return 0.8
        params = action.get("params") or {}
        text = _text_of(params)
        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None
        score = _effect_value(effect, include_combat=False)
        if any(keyword in text for keyword in ("relic", "遗物")):
            score += 6.0
        if any(keyword in text for keyword in ("curse", "诅咒")):
            score -= 7.0
        return 2.0 + score

    def decide_card_reward(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "卡牌奖励阶段无合法动作")

        key = (ctx.act_index, ctx.total_floor)
        profile = _deck_profile(ctx)
        scored: list[tuple[dict, float]] = []
        card_actions: list[tuple[dict, float, dict]] = []
        has_card_reward = any(a.get("kind") == "card_take" for a in actions)

        for action in actions:
            kind = str(action.get("kind") or "")
            if kind == "card_take":
                card = card_for_action(ctx, action)
                score = _card_reward_score(card, ctx, profile)
                scored.append((action, score))
                card_actions.append((action, score, card or {}))
            elif kind == "card_alternative":
                score = self._score_card_alternative(ctx, action, profile)
                if _is_skip_like(action) and key in self._skipped_card_rewards:
                    score -= 50.0
                scored.append((action, score))
            elif kind == "reward_skip":
                score = (
                    1.0 if key in self._skipped_card_rewards or has_card_reward else 0.5
                )
                scored.append((action, score))
            else:
                scored.append((action, 0.0))

        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        chosen_kind = str(chosen.get("kind") or "")

        if chosen_kind == "card_take":
            card = card_for_action(ctx, chosen) or {}
            features = _features(card)
            card_name = str(card.get("name") or card.get("id") or "卡牌")
            text = _text_of(card)
            if features is not None and any(
                keyword in text for keyword in ("summon", "osty", "召唤", "奥斯蒂")
            ):
                reason = "补强召唤体系"
            elif features is not None and any(
                keyword in text for keyword in ("doom", "厄运", "末日")
            ):
                reason = "补强厄运体系"
            elif features is not None and features.block and ctx.hp_ratio < 0.6:
                reason = "补充防御能力"
            elif features is not None and features.total_damage > 0:
                reason = "补充输出能力"
            else:
                reason = "优化牌组结构"
            summary = f"选取「{card_name}」：{reason}。"
        elif _is_skip_like(chosen):
            self._skipped_card_rewards.add(key)
            summary = "跳过卡牌奖励：当前选项收益不足。"
        else:
            summary = "选择当前卡牌奖励中的最优收益。"

        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Reward
    # ------------------------------------------------------------------

    def _score_reward_action(
        self,
        ctx,
        action: dict,
        profile: dict,
        key: tuple[Any, Any],
    ) -> float:
        params = action.get("params") or {}
        try:
            label = str(classify_reward_action(action)).lower()
        except Exception:
            label = ""
        if label == "skip":
            return 0.5

        text = _text_of(params)
        reward_type = str(
            params.get("type") or params.get("rewardType") or params.get("id") or ""
        ).lower()

        if _is_card_reward_action(action):
            if key in self._skipped_card_rewards:
                return -200.0
            cards = params.get("cards") or params.get("cardChoices") or []
            if isinstance(cards, (list, tuple)) and cards:
                best = max(
                    (_card_reward_score(card, ctx, profile) for card in cards),
                    default=0.0,
                )
                if best < -8.0:
                    return -1.0
                return 8.0 + max(0.0, best) * 0.4
            return 9.0

        if params.get("relic") is not None or "relic" in reward_type:
            return (
                18.0 + _effect_value(self._safe_effect(text), include_combat=True) * 0.5
            )
        if params.get("potion") is not None or "potion" in reward_type:
            return 7.0 if ctx.open_potion_slots else 0.5
        if "gold" in reward_type or params.get("gold") is not None:
            return 10.0 + _finite(params.get("gold")) * 0.2
        if "key" in reward_type:
            return 4.0

        card = params.get("card")
        if isinstance(card, dict):
            return 5.0 + _card_reward_score(card, ctx, profile) * 0.6

        effect = self._safe_effect(text)
        score = _effect_value(effect, include_combat=False)
        if any(keyword in text for keyword in ("relic", "遗物")):
            score += 6.0
        if any(keyword in text for keyword in ("curse", "诅咒")):
            score -= 8.0
        return 2.0 + score

    @staticmethod
    def _safe_effect(text: str):
        try:
            return parse_effect_text(text)
        except Exception:
            return None

    def decide_reward(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "奖励阶段无合法动作")

        key = (ctx.act_index, ctx.total_floor)
        profile = _deck_profile(ctx)
        card_reward_present = any(_is_card_reward_action(a) for a in actions)
        scored: list[tuple[dict, float]] = []

        for action in actions:
            kind = str(action.get("kind") or "")
            if kind == "reward_take":
                score = self._score_reward_action(ctx, action, profile, key)
            elif kind == "reward_skip":
                score = (
                    1.0
                    if card_reward_present and key in self._skipped_card_rewards
                    else 0.5
                )
            elif kind == "card_take":
                card = card_for_action(ctx, action)
                score = _card_reward_score(card, ctx, profile)
            else:
                score = 0.0
            scored.append((action, score))

        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        chosen_kind = str(chosen.get("kind") or "")

        if chosen_kind == "reward_skip":
            if card_reward_present:
                self._skipped_card_rewards.add(key)
            summary = "跳过当前奖励，避免牌组被低价值选项稀释。"
        elif chosen_kind == "reward_take":
            params = chosen.get("params") or {}
            reward_type = str(
                params.get("type") or params.get("rewardType") or params.get("id") or ""
            ).lower()
            if "gold" in reward_type:
                summary = "领取金币，保持商店与删牌预算。"
            elif "relic" in reward_type or params.get("relic") is not None:
                summary = "领取遗物，补强长线能力。"
            elif "potion" in reward_type or params.get("potion") is not None:
                summary = "领取药水，保留应急手段。"
            elif _is_card_reward_action(chosen):
                summary = "打开卡牌奖励，按牌组需求筛选。"
            else:
                summary = "领取当前奖励中收益最高的选项。"
        else:
            summary = "选择当前奖励阶段的最优动作。"

        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Map
    # ------------------------------------------------------------------

    def _score_map_action(self, ctx, action: dict, graph) -> float:
        params = action.get("params") or {}
        node_type = _canonical_node_type(params.get("type"))
        base = _map_immediate_score(node_type, ctx)

        future = 0.0
        if graph is not None:
            col = params.get("col")
            row = params.get("row")
            if col is not None and row is not None:
                try:
                    future = graph.best_path_score(
                        int(col),
                        int(row),
                        _map_weights(ctx),
                    )
                except Exception:
                    future = 0.0

        score = base + _finite(future) * 0.35
        if node_type == "RestSite" and ctx.hp_ratio < 0.4:
            score += 1.5
        if node_type == "Elite" and ctx.hp_ratio < 0.5:
            score -= 2.0
        return score

    def decide_map(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "地图阶段无合法动作")

        graph = _map_graph(observation)
        scored = [
            (action, self._score_map_action(ctx, action, graph)) for action in actions
        ]
        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]

        params = chosen.get("params") or {}
        node_type = _canonical_node_type(params.get("type"))
        node_name = _MAP_NAMES.get(node_type, node_type or "下一节点")
        hp = ctx.hp_ratio
        if node_type == "RestSite":
            reason = "血量偏低，优先休整"
        elif node_type == "Shop":
            reason = "金币充足，补强或删牌"
        elif node_type == "Elite":
            reason = "状态良好，争取精英奖励"
        elif node_type == "Treasure":
            reason = "低风险获取遗物"
        elif node_type == "Unknown":
            reason = "探索事件与额外收益"
        elif node_type == "Monster":
            reason = "稳健推进路线"
        elif node_type in ("Boss", "SecondBoss"):
            reason = "推进Boss路线"
        else:
            reason = f"当前血量 {hp:.0%}，选择更稳路线"
        summary = f"前往「{node_name}」：{reason}。"

        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Shop
    # ------------------------------------------------------------------

    def _score_shop_action(self, ctx, action: dict, profile: dict) -> float:
        try:
            label = str(classify_shop_action(action)).lower()
        except Exception:
            label = ""
        if label == "leave" or action.get("kind") == "shop_leave":
            return 0.6
        if action.get("kind") != "shop_buy":
            return 0.0

        params = action.get("params") or {}
        text = _text_of(params)
        cost = _finite(params.get("cost"), 9999.0)
        if cost > ctx.gold:
            return -500.0

        entry = str(params.get("entryType") or params.get("type") or "").lower()
        score = 0.0

        if "removal" in entry or "remove" in entry or "移除" in text or "删除" in text:
            score = 9.0 + profile.get("curses", 0) * 11.0
            score += max(0, profile.get("basics", 0) - 3) * 1.6
            if cost > ctx.gold * 0.8:
                score -= 2.0
            if profile.get("size", 0) < 18:
                score -= 3.0
            if profile.get("curses", 0) == 0 and profile.get("basics", 0) <= 3:
                score -= 4.0
        elif params.get("relic") is not None or "relic" in entry:
            score = 11.0 + self._safe_effect_value(text) * 0.6
            if cost > ctx.gold * 0.85:
                score -= 3.0
            if any(
                keyword in text for keyword in ("boss", "elite", "boss遗物", "精英")
            ):
                score += 1.0
        elif params.get("potion") is not None or "potion" in entry:
            if not ctx.open_potion_slots:
                score = -1.0
            else:
                score = 4.5 + self._safe_effect_value(text) * 0.4
                if ctx.hp_ratio < 0.4:
                    score += 2.0
        elif "card" in entry or params.get("card") is not None:
            card = card_for_action(ctx, action) or params
            quality = _card_reward_score(card, ctx, profile)
            score = 4.0 + quality * 0.75 - cost * 0.025
            if profile.get("size", 0) > 35:
                score -= 3.0
        else:
            score = self._safe_effect_value(text) * 0.4

        score -= cost * 0.02
        if ctx.gold - cost < 40 and score < 8.0:
            score -= 2.0
        return score

    @staticmethod
    def _safe_effect_value(text: str) -> float:
        try:
            effect = parse_effect_text(text)
        except Exception:
            effect = None
        return _effect_value(effect, include_combat=True)

    def decide_shop(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "商店阶段无合法动作")

        signature = (
            ctx.act_index,
            ctx.total_floor,
            _screen_signature(actions),
        )
        if signature != self._last_shop_signature:
            self._last_shop_signature = signature
            self._shop_attempts = set()

        profile = _deck_profile(ctx)
        scored: list[tuple[dict, float]] = []
        for action in actions:
            score = self._score_shop_action(ctx, action, profile)
            if _action_key(action) in self._shop_attempts:
                score -= 50.0
            scored.append((action, score))

        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        chosen_kind = str(chosen.get("kind") or "")

        if chosen_kind == "shop_buy":
            self._shop_attempts.add(_action_key(chosen))
            params = chosen.get("params") or {}
            entry = str(params.get("entryType") or params.get("type") or "")
            title = str(
                params.get("title")
                or params.get("name")
                or params.get("id")
                or entry
                or "商品"
            )
            if "removal" in entry or "remove" in entry:
                reason = "精简牌组"
            elif "relic" in entry:
                reason = "补强遗物"
            elif "potion" in entry:
                reason = "补充应急药水"
            elif "card" in entry:
                reason = "补强牌组"
            else:
                reason = "获取当前收益"
            summary = f"购买「{title}」：{reason}。"
        elif chosen_kind == "shop_leave":
            summary = "离开商店：当前商品性价比不足。"
        else:
            summary = "选择当前商店中的最优动作。"

        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Rest site
    # ------------------------------------------------------------------

    @staticmethod
    def _rest_choice_kind(action: dict) -> str:
        try:
            label = str(classify_rest_action(action)).lower()
        except Exception:
            label = ""
        text = _text_of(action.get("params") or {})
        if "rest" in label or "heal" in label or "回复" in text or "休息" in text:
            return "rest"
        if "smith" in label or "upgrade" in label or "锻造" in text or "升级" in text:
            return "smith"
        if "recall" in label or "boss" in text or "回忆" in text:
            return "recall"
        return "other"

    def _score_rest_action(self, ctx, action: dict, profile: dict) -> float:
        kind = self._rest_choice_kind(action)
        hp = ctx.hp_ratio
        if kind == "rest":
            if hp < 0.65:
                return 10.0 + (0.65 - hp) * 30.0
            return 1.0
        if kind == "smith":
            value = _best_upgrade_value(profile)
            score = 2.0 + value
            if not profile.get("upgradeable"):
                score -= 7.0
            if hp < 0.4:
                score -= 7.0
            if hp > 0.8:
                score += 4.0
            return score
        if kind == "recall":
            return 3.0
        text = _text_of(action.get("params") or {})
        return 1.0 + self._safe_effect_value(text) * 0.5

    def decide_rest(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "休息阶段无合法动作")

        profile = _deck_profile(ctx)
        scored = [
            (action, self._score_rest_action(ctx, action, profile))
            for action in actions
        ]
        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        kind = self._rest_choice_kind(chosen)

        if kind == "rest":
            summary = f"休息恢复生命：当前血量 {ctx.hp_ratio:.0%}。"
        elif kind == "smith":
            summary = "锻造升级关键牌，补强长线战力。"
        elif kind == "recall":
            summary = "选择回忆/推进效果。"
        else:
            summary = "选择当前休息阶段的最优收益。"
        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Event
    # ------------------------------------------------------------------

    def _score_event_action(self, ctx, action: dict) -> float:
        params = action.get("params") or {}
        text = _text_of(params)
        effect = self._safe_effect(text)
        score = _effect_value(effect, include_combat=False) * 0.7

        if any(keyword in text for keyword in ("curse", "诅咒")):
            score -= 8.0
        if any(keyword in text for keyword in ("lose", "失去", " sacrifice", "献祭")):
            score -= 2.0
        if any(
            keyword in text for keyword in ("fight", "combat", "战斗", "elite", "精英")
        ):
            if ctx.hp_ratio < 0.5:
                score -= 8.0
            else:
                score += 1.0
        if any(keyword in text for keyword in ("leave", "离开")):
            score = max(score, 2.0)
        if any(keyword in text for keyword in ("relic", "遗物")):
            score += 5.0
        if any(keyword in text for keyword in ("heal", "回复", "恢复")):
            score += 2.0
        return score

    def decide_event(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "事件阶段无合法动作")

        signature = (
            ctx.act_index,
            ctx.total_floor,
            _screen_signature(actions),
        )
        if signature != self._last_event_signature:
            self._last_event_signature = signature
            self._event_attempts = set()

        scored: list[tuple[dict, float]] = []
        for action in actions:
            score = self._score_event_action(ctx, action)
            if _action_key(action) in self._event_attempts:
                score -= 40.0
            scored.append((action, score))

        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        kind = str(chosen.get("kind") or "")

        if kind == "event_choose":
            self._event_attempts.add(_action_key(chosen))

        params = chosen.get("params") or {}
        title = str(
            params.get("title") or params.get("name") or params.get("id") or "事件选项"
        )
        score = scored[0][1]
        if score >= 0:
            summary = f"选择「{title}」：争取正向收益并控制风险。"
        else:
            summary = f"权衡后选择「{title}」：避免更高风险。"
        return _decision_with_scores(chosen, scored, summary)

    # ------------------------------------------------------------------
    # Treasure / act
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict):
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "宝箱阶段无合法动作")
        scored = [
            (action, 10.0 if action.get("kind") == "treasure_open" else 1.0)
            for action in actions
        ]
        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        summary = "开启宝箱，获取遗物与资源。"
        return _decision_with_scores(scored[0][0], scored, summary)

    def decide_act(self, observation: dict):
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "幕间阶段无合法动作")
        scored = [
            (action, 10.0 if action.get("kind") == "act_proceed" else 1.0)
            for action in actions
        ]
        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        summary = "推进至下一幕，继续路线规划。"
        return _decision_with_scores(scored[0][0], scored, summary)

    # ------------------------------------------------------------------
    # Selection screens
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict):
        scope = scope or observation.get("selectionScope") or {}
        candidates = [
            candidate
            for candidate in (scope.get("candidates") or [])
            if isinstance(candidate, dict) and isinstance(candidate.get("index"), int)
        ]
        if not candidates:
            if scope.get("cancelable"):
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=True,
                    prefer_min=True,
                    summary="无可选目标，取消选择。",
                )
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=False,
                prefer_min=True,
                summary="无可选目标，按最小选择处理。",
            )

        try:
            ctx = extract_context(observation)
        except Exception:
            ctx = None

        try:
            intent = str(classify_selection_intent(scope) or "").lower()
        except Exception:
            intent = ""
        prompt = str(scope.get("prompt") or "").lower()
        screen = str(scope.get("screen") or "").lower()
        context_text = " ".join((intent, prompt, screen))

        prefer_bad = any(
            keyword in context_text
            for keyword in (
                "discard",
                "exhaust",
                "remove",
                "transform",
                "lose",
                "sacrifice",
                "弃置",
                "丢弃",
                "消耗",
                "移除",
                "删除",
                "变化",
                "失去",
                "献祭",
            )
        )

        rows: list[tuple[int, float]] = []
        for candidate in candidates:
            score = _selection_candidate_score(
                candidate,
                context_text,
                prefer_bad,
                ctx,
            )
            rows.append((candidate["index"], float(score)))
        rows.sort(key=lambda pair: (-pair[1], pair[0]))

        ranked_indices = [index for index, _ in rows]
        best_score = rows[0][1]
        min_count = int(scope.get("min") or 0)
        max_count = int(scope.get("max") or 0)
        allow_empty = bool(scope.get("allowEmpty"))
        cancelable = bool(scope.get("cancelable"))

        prefer_min = True
        if max_count > min_count:
            if prefer_bad:
                clearly_bad = sum(1 for _, score in rows if score > 5.0)
                prefer_min = clearly_bad < max_count
            else:
                prefer_min = False

        prefer_cancel = bool(allow_empty and cancelable and best_score < -8.0)

        if prefer_cancel:
            summary = "选项收益不足，取消本次选择。"
        elif prefer_bad:
            summary = "优先处理低价值/诅咒牌，精简牌组。"
        elif any(keyword in context_text for keyword in ("upgrade", "升级", "锻造")):
            summary = "优先升级高价值关键牌。"
        else:
            summary = "按卡牌质量与当前牌组需求排序选择。"

        return make_selection_decision(
            scope,
            ranked_indices,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=summary,
        )

    # ------------------------------------------------------------------
    # Other / generic fallback phase
    # ------------------------------------------------------------------

    def decide_other(self, observation: dict):
        ctx = extract_context(observation)
        actions = _legal_actions(observation)
        if not actions:
            return safe_fallback_decision(observation, "通用阶段无合法动作")

        profile = _deck_profile(ctx)
        graph = (
            _map_graph(observation)
            if any(action.get("kind") == "map_go" for action in actions)
            else None
        )
        incoming = total_incoming_damage(ctx.living_enemies) if ctx.in_combat else 0
        unblocked = max(0, incoming - ctx.block) if ctx.in_combat else 0
        lethal_incoming = ctx.in_combat and unblocked >= ctx.hp and ctx.hp > 0
        doom_pressure = _doom_pressure(ctx) if ctx.in_combat else False
        key = (ctx.act_index, ctx.total_floor)
        card_reward_present = any(_is_card_reward_action(action) for action in actions)

        scored: list[tuple[dict, float]] = []
        for action in actions:
            kind = str(action.get("kind") or "")
            if kind == "act_proceed":
                score = 10.0
            elif kind == "treasure_open":
                score = 9.0
            elif kind == "map_go":
                score = self._score_map_action(ctx, action, graph)
            elif kind == "reward_take":
                score = self._score_reward_action(ctx, action, profile, key)
            elif kind == "reward_skip":
                score = 0.5
            elif kind == "shop_buy":
                score = self._score_shop_action(ctx, action, profile)
            elif kind == "shop_leave":
                score = 1.0
            elif kind == "rest_choose":
                score = self._score_rest_action(ctx, action, profile)
            elif kind == "event_choose":
                score = self._score_event_action(ctx, action)
            elif kind == "card_take":
                card = card_for_action(ctx, action)
                score = _card_reward_score(card, ctx, profile)
            elif kind == "card_alternative":
                score = self._score_card_alternative(ctx, action, profile)
            elif kind == "play_card":
                score = self._score_combat_action(
                    ctx,
                    action,
                    incoming,
                    unblocked,
                    lethal_incoming,
                    doom_pressure,
                )
            elif kind == "use_potion":
                score = self._score_potion(
                    ctx,
                    action,
                    incoming,
                    unblocked,
                    lethal_incoming,
                    doom_pressure,
                )
            elif kind == "end_turn":
                score = 0.5
            elif kind == "drop_potion":
                score = -20.0
            else:
                score = 0.1
            scored.append((action, score))

        scored.sort(key=lambda pair: (-pair[1], int(pair[0].get("actionId") or 0)))
        chosen = scored[0][0]
        chosen_kind = str(chosen.get("kind") or "")

        if chosen_kind == "reward_skip" and card_reward_present:
            self._skipped_card_rewards.add(key)

        if chosen_kind == "map_go":
            params = chosen.get("params") or {}
            node_type = _canonical_node_type(params.get("type"))
            node_name = _MAP_NAMES.get(node_type, node_type or "下一节点")
            summary = f"前往「{node_name}」：继续推进当前路线。"
        elif chosen_kind == "event_choose":
            params = chosen.get("params") or {}
            title = str(
                params.get("title")
                or params.get("name")
                or params.get("id")
                or "事件选项"
            )
            summary = f"选择「{title}」：按事件收益与风险排序。"
        elif chosen_kind == "rest_choose":
            summary = "选择当前休息阶段的最优收益。"
        elif chosen_kind == "shop_buy":
            summary = "购买当前商店中收益最高的商品。"
        elif chosen_kind == "shop_leave":
            summary = "离开商店，保留金币。"
        elif chosen_kind == "reward_skip":
            summary = "跳过当前奖励，避免低价值收益。"
        elif chosen_kind == "card_take":
            summary = "选取当前卡牌奖励中的最优牌。"
        elif chosen_kind == "act_proceed":
            summary = "推进至下一幕。"
        elif chosen_kind == "treasure_open":
            summary = "开启宝箱。"
        else:
            summary = "选择当前通用阶段中最优动作。"
        return _decision_with_scores(chosen, scored, summary)


ALGORITHMS = {
    "necrobinder_a0_kimi_k3": (
        lambda params: NecrobinderA0Bot(),
        {
            "display_name": "亡灵A0 · Kimi-K3",
            "family": "Necrobinder-A0",
            "color": "#f472b6",
            "version": "1.0.0",
            "description": "亡灵A0专用：围绕缚魂瓮与奥斯蒂的召唤/厄运节奏，稳健交换与路线规划。",
        },
    ),
}
