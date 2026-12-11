"""SL2 Arena bot for REGENT at Ascension 0 (regent_a0_gemini_4_neon).

===============================================================================
REGENT A0 SPECIALIZATION SPECIFICATION
===============================================================================
Character       : REGENT (储君)
Ascension       : 0 (standard enemy HP/damage, 3 potion slots, no Ascender's Bane)
Starting Relic  : Divine Right (神圣权利) — grants opening Stars at combat start.

Combat Economy (In-Combat):
- Dual-resource tracking: Energy resets every turn ("use it or lose it"),
  whereas Stars (`ctx.stars`) persist across turns and act as a tactical bank.
- Turn 1 Divine Right tempo: actively convert opening Stars into immediate
  value (early Vulnerable/Weak, key Forge/Power setup, or immediate kills).
- Mid-fight Star discipline: apply a carry-over opportunity cost to Star-cost
  cards when the fight is not ending this turn and Stars are scarce; never
  waste Stars on zero-value block when `unblocked == 0` (prefer `end_turn`).
- Star generation priority: boost Star-generating cards whenever our Star bank
  is low or when playing them immediately unlocks a Star spender in hand.

Scaling Plan (In-Combat):
- Fight-length evaluation from room type + total living enemy effective HP:
  * Short hallways (< 95 EHP): prioritize frontloaded damage, lethal lines,
    and clean HP preservation over slow setup.
  * Medium/Elite fights (95-179 EHP): invest in Forge / Powers / Star engine
    on Turns 1-3, then pivot to kill speed and mitigation.
  * Long/Boss fights (>= 180 EHP or Boss room): strongly prioritize Forge,
    Sovereign Blade creation/scaling, Strength/Dexterity/Star Powers early.
- Intra-turn sequencing:
  1. Energy gain & card draw (when hand is not full and not immediate lethal).
  2. Star generation when it unlocks a Star card in hand.
  3. Vulnerable / Strength / Forge BEFORE Attacks / Sovereign Blade;
     Dexterity BEFORE Block cards; Weak against heavy enemy attacks.
  4. Exact kills on threatening enemies before chip damage or excess block.

Out-of-Combat Priorities:
- Deckbuilding & Card Rewards:
  * Act 1: frontloaded damage, 1-2 Star generators/payoffs, early Forge core,
    and efficient block; avoid bloating beyond ~22 cards early.
  * Act 2: add AOE, card draw, strong defense, and coherent Forge/Star scaling.
  * Act 3: tighten consistency; raise skip threshold on large decks (>= 26).
- Route Appetite (MapGraph):
  * Early Act 1 (floors 1-3): prefer Monster/Unknown to secure initial attacks.
  * Healthy (HP >= 70%): seek Elites and RestSites (for Upgrades) + Treasure.
  * Mid HP (45%-69%): balance Unknown, RestSites, and Shops with gold >= 160.
  * Low HP (< 45%): strongly avoid Elites; path toward nearest RestSite.
- Healing / Upgrade / Removal Priorities:
  * Rest Sites: Heal below 45% HP (or < 62% with Boss within 2 floors);
    otherwise Smith/Upgrade key Forge, Sovereign Blade, Star-engine, or high-
    impact attacks/powers.
  * Shops: prioritize removing Curses first, then basic Strikes (or excess
    Defends), alongside high-impact relics, synergistic cards, and clutch
    potions when potion slots are open.
- Consumable Policy (Potions):
  * Save potions in routine hallways unless facing lethal/heavy unblocked HP
    loss (>= 18 HP) or slots are full and a minor potion saves >= 10 HP.
  * Deploy scaling/burst potions proactively on Turn 1-2 of tough Elites and
    Bosses, and spend remaining potions aggressively on the Act 3 Boss.
- Selection-Screen Intent (All 5 Screen Families):
  * Negative intents (discard/exhaust/remove/transform): choose Curses,
    unplayable Statuses, unaffordable cards (in-combat), then basic Strikes/
    Defends according to current combat or deck balance.
  * Positive intents (upgrade/retain/retrieve/add/duplicate/bundle): choose
    highest-value Regent scaling (Sovereign Blade, Forge, Star engine, key
    Powers/AOE/defenses) or immediate lethal/survival cards in combat.
===============================================================================
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

from sl2_arena.agents.sdk import (
    Agent,
    AgentDecision,
    BaseArenaBot,
    CardFeatures,
    EffectFeatures,
    GameContext,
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
    enemy_intent_tags,
    extract_context,
    group_actions,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# Precompiled patterns & keyword tables (English + Chinese)
# ---------------------------------------------------------------------------

_RE_FORGE_AMOUNT = re.compile(r"(?:forge|锻造)\s*(\d+)", re.IGNORECASE)
_RE_STAR_GAIN_TEXT = re.compile(
    r"(?:gain|获得)\s*(\d+)\s*(?:stars?|星辰|颗星|点星)", re.IGNORECASE
)
_RE_HP_SELF_LOSS = re.compile(
    r"(?:lose|失去)\s*(\d+)\s*(?:hp|生命|点生命)", re.IGNORECASE
)

_FORGE_KEYWORDS = ("forge", "锻造")
_BLADE_KEYWORDS = (
    "sovereign blade",
    "sovereign_blade",
    "sovereignblade",
    "君王之刃",
    "王刃",
)
_STAR_KEYWORDS = ("star", "stars", "星辰", "星能")
_LEAVE_EVENT_KEYWORDS = (
    "leave",
    "continue",
    "proceed",
    "depart",
    "walk away",
    "ignore",
    "decline",
    "nothing",
    "离开",
    "继续",
    "前进",
    "无视",
    "拒绝",
    "放弃",
    "算了",
)
_NEGATIVE_SELECT_KEYWORDS = (
    "discard",
    "exhaust",
    "remove",
    "purge",
    "transform",
    "lose",
    "burn",
    "banish",
    "弃置",
    "丢弃",
    "消耗",
    "移除",
    "删除",
    "变化",
    "转化",
    "失去",
)
_UPGRADE_SELECT_KEYWORDS = ("upgrade", "smith", "锻造", "升级")
_RETAIN_SELECT_KEYWORDS = ("retain", "保留")
_RETRIEVE_SELECT_KEYWORDS = (
    "return",
    "retrieve",
    "fetch",
    "put into your hand",
    "draw pile",
    "exhume",
    "寻回",
    "放入手牌",
    "回到手牌",
    "置入牌堆顶",
)


@dataclass(frozen=True)
class _CardMeta:
    """Regent-enriched card assessment layered on top of SDK CardFeatures."""

    card: dict[str, Any]
    features: CardFeatures
    name: str
    card_id: str
    is_forge: bool
    forge_amount: int
    is_sovereign_blade: bool
    is_star_generator: bool
    is_star_spender: bool
    is_star_synergy: bool
    is_basic_strike: bool
    is_basic_defend: bool
    is_starter: bool
    self_hp_loss: int
    star_gain_est: int


@dataclass(frozen=True)
class _DeckProfile:
    """Aggregate summary of master_deck used for synergy & curve decisions."""

    size: int
    strikes: int
    defends: int
    curses_or_statuses: int
    attacks: int
    skills: int
    powers: int
    aoe_cards: int
    block_cards: int
    draw_cards: int
    energy_cards: int
    star_generators: int
    star_spenders: int
    forge_cards: int
    sovereign_blades: int
    upgradable_good: int
    has_divine_right: bool


@dataclass(frozen=True)
class _CombatState:
    """Per-decision analytical snapshot of combat state and hand synergies."""

    incoming_damage: int
    unblocked: int
    total_enemy_ehp: int
    fight_length: str  # "short" | "medium" | "long"
    is_boss: bool
    is_elite: bool
    has_playable_attack: bool
    has_playable_block: bool
    has_sovereign_blade_in_hand: bool
    has_unaffordable_star_card: bool
    playable_blade_after_forge: bool
    playable_attack_after_cost: int  # max energy of a playable attack in hand
    player_strength: int
    player_dexterity: int
    player_weak: int
    player_frail: int
    player_retains_block: bool


# ---------------------------------------------------------------------------
# Pure helper functions
# ---------------------------------------------------------------------------


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or isinstance(value, bool):
            return default
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _lower_text(*parts: Any) -> str:
    return " ".join(str(p).strip().lower() for p in parts if p)


def _card_display_name(card: dict[str, Any]) -> str:
    name = card.get("name") or card.get("title") or card.get("id") or "卡牌"
    return str(name)


def _power_amount(entity: dict[str, Any] | None, *keywords: str) -> int:
    if not isinstance(entity, dict):
        return 0
    powers = entity.get("powers")
    if not isinstance(powers, list):
        return 0
    total = 0
    for power in powers:
        if not isinstance(power, dict):
            continue
        blob = _lower_text(power.get("id"), power.get("name"), power.get("title"))
        if any(kw in blob for kw in keywords):
            amt = _safe_int(power.get("amount"), 1)
            total += amt if amt != 0 else 1
    return total


def _has_relic(ctx: GameContext, *keywords: str) -> bool:
    for relic in ctx.relics:
        if not isinstance(relic, dict):
            continue
        blob = _lower_text(
            relic.get("id"),
            relic.get("name"),
            relic.get("title"),
            relic.get("renderedDesc"),
        )
        if any(kw in blob for kw in keywords):
            return True
    return False


def _analyze_card(card: dict[str, Any] | None) -> _CardMeta:
    raw = card if isinstance(card, dict) else {}
    feats = parse_card_features(raw)
    card_id = str(raw.get("id") or "").strip()
    name = _card_display_name(raw)
    desc = str(raw.get("renderedDesc") or raw.get("description") or "")
    id_low = card_id.lower()
    name_low = name.lower()
    desc_low = desc.lower()
    full_low = f"{id_low} {name_low} {desc_low}"

    forge_match = _RE_FORGE_AMOUNT.search(desc)
    is_forge = bool(forge_match) or any(k in full_low for k in _FORGE_KEYWORDS)
    forge_amount = (
        _safe_int(forge_match.group(1), 0) if forge_match else (4 if is_forge else 0)
    )

    is_sovereign_blade = any(k in id_low or k in name_low for k in _BLADE_KEYWORDS)
    mentions_blade = is_sovereign_blade or any(k in desc_low for k in _BLADE_KEYWORDS)
    if mentions_blade and not is_sovereign_blade and not is_forge:
        # Card creates or interacts with Sovereign Blade directly
        is_forge = True
        forge_amount = max(forge_amount, 3)

    star_gain_est = max(0, _safe_int(feats.star_gain, 0))
    if star_gain_est == 0:
        sg_match = _RE_STAR_GAIN_TEXT.search(desc)
        if sg_match:
            star_gain_est = _safe_int(sg_match.group(1), 0)
        elif "venerate" in id_low or "venerate" in name_low or "尊崇" in name_low:
            star_gain_est = 2

    is_star_generator = star_gain_est > 0
    is_star_spender = _safe_int(feats.star_cost, 0) > 0
    is_star_synergy = (
        is_star_generator
        or is_star_spender
        or any(k in desc_low for k in _STAR_KEYWORDS)
    )

    rarity_low = str(feats.rarity or raw.get("rarity") or "").lower()
    is_basic_rarity = rarity_low in ("basic", "starter", "基础", "初始")
    is_basic_strike = ("strike" in id_low or "打击" in name_low) and (
        is_basic_rarity or id_low.startswith("strike_") or id_low == "strike"
    )
    is_basic_defend = ("defend" in id_low or "防御" in name_low) and (
        is_basic_rarity or id_low.startswith("defend_") or id_low == "defend"
    )
    is_starter = is_basic_strike or is_basic_defend or is_basic_rarity

    hp_loss_match = _RE_HP_SELF_LOSS.search(desc)
    self_hp_loss = _safe_int(hp_loss_match.group(1), 0) if hp_loss_match else 0

    return _CardMeta(
        card=raw,
        features=feats,
        name=name,
        card_id=card_id,
        is_forge=is_forge,
        forge_amount=forge_amount,
        is_sovereign_blade=is_sovereign_blade,
        is_star_generator=is_star_generator,
        is_star_spender=is_star_spender,
        is_star_synergy=is_star_synergy,
        is_basic_strike=is_basic_strike,
        is_basic_defend=is_basic_defend,
        is_starter=is_starter,
        self_hp_loss=self_hp_loss,
        star_gain_est=star_gain_est,
    )


def _build_deck_profile(ctx: GameContext) -> _DeckProfile:
    deck = ctx.master_deck or ()
    strikes = 0
    defends = 0
    curses = 0
    attacks = 0
    skills = 0
    powers = 0
    aoe = 0
    blocks = 0
    draws = 0
    energies = 0
    star_gens = 0
    star_spends = 0
    forges = 0
    blades = 0
    upgradable_good = 0

    for card in deck:
        if not isinstance(card, dict):
            continue
        meta = _analyze_card(card)
        f = meta.features
        ctype = str(f.card_type or "").lower()
        if f.is_curse_or_status or ctype in ("curse", "status", "诅咒", "状态"):
            curses += 1
            continue
        if meta.is_basic_strike:
            strikes += 1
        if meta.is_basic_defend:
            defends += 1
        if "attack" in ctype or "攻击" in ctype:
            attacks += 1
        elif "power" in ctype or "能力" in ctype:
            powers += 1
        else:
            skills += 1
        if f.is_aoe:
            aoe += 1
        if f.block >= 6 and not meta.is_basic_defend:
            blocks += 1
        if f.draw >= 1:
            draws += 1
        if f.energy_gain >= 1:
            energies += 1
        if meta.is_star_generator:
            star_gens += 1
        if meta.is_star_spender:
            star_spends += 1
        if meta.is_forge:
            forges += 1
        if meta.is_sovereign_blade:
            blades += 1
        if not f.upgraded and not meta.is_basic_strike and not meta.is_basic_defend:
            upgradable_good += 1

    has_divine = _has_relic(ctx, "divine right", "divine_right", "神圣权利", "君权神授")
    return _DeckProfile(
        size=len(deck),
        strikes=strikes,
        defends=defends,
        curses_or_statuses=curses,
        attacks=attacks,
        skills=skills,
        powers=powers,
        aoe_cards=aoe,
        block_cards=blocks,
        draw_cards=draws,
        energy_cards=energies,
        star_generators=star_gens,
        star_spenders=star_spends,
        forge_cards=forges,
        sovereign_blades=blades,
        upgradable_good=upgradable_good,
        has_divine_right=has_divine,
    )


def _room_is_boss(ctx: GameContext) -> bool:
    rt = str(ctx.room_type or "").lower()
    return "boss" in rt


def _room_is_elite(ctx: GameContext) -> bool:
    rt = str(ctx.room_type or "").lower()
    return "elite" in rt


def _normalize_node_type(raw_type: Any) -> str:
    text = str(raw_type or "").strip()
    low = text.lower()
    if low in ("monster", "combat", "enemy", "normal", "怪物", "战斗"):
        return "Monster"
    if low in ("elite", "精英"):
        return "Elite"
    if low in ("restsite", "rest", "campfire", "fire", "休息", "营地"):
        return "RestSite"
    if low in ("shop", "merchant", "store", "商店"):
        return "Shop"
    if low in ("treasure", "chest", "宝箱"):
        return "Treasure"
    if low in ("unknown", "event", "?", "未知", "事件"):
        return "Unknown"
    if low in ("secondboss", "second_boss"):
        return "SecondBoss"
    if low in ("boss", "首领"):
        return "Boss"
    return text or "Unknown"


def _evaluate_card_for_deck(
    meta: _CardMeta,
    profile: _DeckProfile,
    ctx: GameContext,
    *,
    in_combat_pick: bool = False,
) -> float:
    """Score adding/picking a card for REGENT A0 given deck curve and Act."""
    f = meta.features
    if f.is_curse_or_status:
        return -60.0

    score = 0.0
    act = _safe_int(ctx.act_index, 0)
    ctype = str(f.card_type or "").lower()
    eff_energy = max(0, _safe_int(f.energy_cost, 1)) if not f.is_x_cost else 1
    star_cost = max(0, _safe_int(f.star_cost, 0))
    cost_denom = 1.0 + 0.45 * eff_energy + 0.35 * star_cost

    # 1. Core output efficiency (damage / block / AOE)
    dmg = max(0, _safe_int(f.total_damage, f.damage))
    if dmg > 0:
        dmg_weight = 1.35 if act == 0 else (1.05 if act == 1 else 0.90)
        if profile.attacks < 5:
            dmg_weight += 0.30
        score += (dmg * dmg_weight) / cost_denom
        if f.hits >= 2:
            score += 3.5 * (f.hits - 1)
        if f.is_aoe:
            aoe_bonus = (
                11.0
                if profile.aoe_cards == 0
                else (5.5 if profile.aoe_cards == 1 else 2.0)
            )
            if act >= 1:
                aoe_bonus += 3.5
            score += aoe_bonus

    if f.block > 0:
        blk_weight = 1.15 if act == 0 else 1.35
        if profile.block_cards < 3:
            blk_weight += 0.35
        score += (f.block * blk_weight) / cost_denom

    # 2. Utility, debuffs & scaling
    score += f.draw * (6.5 if profile.draw_cards < 4 else 4.2)
    score += f.energy_gain * 8.0
    score += f.heal * 1.4
    score += f.apply_vulnerable * (4.5 if act == 0 else 3.2)
    score += f.apply_weak * 3.8
    score += f.apply_poison * 2.0
    score += f.gain_strength * 7.5
    score += f.gain_dexterity * 8.0
    score += f.gain_focus * 4.0

    # 3. REGENT-specific mechanics: Stars, Forge, Sovereign Blade
    if meta.is_star_generator:
        # Divine Right covers Turn 1; extra Star generation fuels mid-long fights
        gen_need = 1.35 if profile.star_spenders >= profile.star_generators else 0.95
        if profile.star_generators < 2:
            gen_need += 0.30
        score += (4.5 + 3.2 * meta.star_gain_est) * gen_need

    if meta.is_star_spender:
        # Ensure we have Star supply before taking heavy Star spenders
        supply = profile.star_generators + (1 if profile.has_divine_right else 0)
        if supply >= profile.star_spenders:
            score += 4.5
        elif star_cost >= 2:
            score -= 4.5 * (star_cost - 1)

    if meta.is_forge:
        forge_base = 8.5 + 1.15 * meta.forge_amount
        if profile.forge_cards == 0:
            forge_base += 4.5  # Unlocks Sovereign Blade scaling engine
        elif profile.forge_cards <= 3:
            forge_base += 3.0  # Strong Forge density
        else:
            forge_base -= 2.0  # Avoid over-indexing on slow Forge
        if act == 0 and profile.attacks < 5 and dmg == 0 and f.block == 0:
            forge_base -= 3.5  # Need early frontload before pure slow Forge
        score += forge_base

    if meta.is_sovereign_blade:
        score += 11.0 + 3.0 * min(4, profile.forge_cards)

    if meta.is_star_synergy and not meta.is_star_generator and not meta.is_star_spender:
        score += 4.5 + 1.2 * min(4, profile.star_generators)

    # 4. Card properties & rarity
    if "power" in ctype or "能力" in ctype:
        if profile.powers < 5:
            score += 6.5 if act >= 1 else 4.5
        else:
            score += 1.5
    if f.upgraded:
        score += 6.0
    if f.retains:
        score += 3.2
    if f.innate and (
        f.draw > 0 or meta.is_star_generator or meta.is_forge or "power" in ctype
    ):
        score += 2.8
    if f.has_enchantment:
        score += 4.5
    if f.has_affliction:
        score -= 7.0
    if f.unplayable and not meta.is_star_synergy:
        score -= 12.0
    if meta.self_hp_loss > 0:
        score -= meta.self_hp_loss * (1.8 if ctx.hp_ratio < 0.55 else 0.9)

    rarity_low = str(f.rarity or "").lower()
    if rarity_low in ("rare", "稀有", "金"):
        score += 6.5
    elif rarity_low in ("uncommon", "罕见", "蓝"):
        score += 3.0

    # 5. Penalize starters & deck bloat
    if meta.is_basic_strike or meta.is_basic_defend:
        score -= 18.0
    if not in_combat_pick:
        if eff_energy >= 3 and profile.energy_cards == 0 and ctx.max_energy <= 3:
            score -= 5.5
        if profile.size >= 24:
            score -= (profile.size - 23) * 0.75

    return score


def _upgrade_gain_score(meta: _CardMeta, profile: _DeckProfile) -> float:
    """Estimate permanent run value gained from upgrading a card in master_deck."""
    f = meta.features
    if f.upgraded or f.is_curse_or_status:
        return -50.0
    score = 10.0
    ctype = str(f.card_type or "").lower()
    if meta.is_sovereign_blade:
        score += 26.0
    if meta.is_forge:
        score += 20.0 + meta.forge_amount * 1.2
    if meta.is_star_generator:
        score += 17.0 + meta.star_gain_est * 2.0
    if meta.is_star_spender:
        score += 14.0
    if "power" in ctype or "能力" in ctype:
        score += 15.0
    if f.is_aoe:
        score += 13.0
    if f.apply_vulnerable > 0 or f.apply_weak > 0:
        score += 11.0
    if f.draw > 0 or f.energy_gain > 0:
        score += 11.0
    if f.hits >= 2:
        score += 9.0
    if f.total_damage >= 10:
        score += 7.0
    if f.block >= 8:
        score += 7.0
    if f.energy_cost >= 2:
        score += 4.0  # Often reduces cost or scales heavily on upgrade
    rarity_low = str(f.rarity or "").lower()
    if rarity_low in ("rare", "稀有"):
        score += 7.0
    elif rarity_low in ("uncommon", "罕见"):
        score += 3.5
    if meta.is_basic_strike:
        score -= 14.0
    if meta.is_basic_defend:
        score -= 13.0
    if profile.attacks <= 4 and f.total_damage >= 8 and not meta.is_basic_strike:
        score += 4.0
    return score


def _removal_priority_score(meta: _CardMeta, profile: _DeckProfile) -> float:
    """Higher score = better candidate to REMOVE or TRANSFORM out of deck."""
    f = meta.features
    if f.is_curse_or_status:
        return 120.0
    if f.has_affliction:
        return 85.0
    score = 0.0
    if meta.is_basic_strike:
        # Strikes are top removal target once we have better attacks
        score = 62.0 if profile.attacks >= 5 else 46.0
        if f.upgraded:
            score -= 16.0
        return score
    if meta.is_basic_defend:
        score = 54.0 if profile.defends > profile.strikes + 1 else 44.0
        if f.upgraded:
            score -= 16.0
        return score
    if f.unplayable:
        return 50.0
    # Otherwise, avoid removing good Regent cards
    score = 10.0
    if meta.is_sovereign_blade or meta.is_forge or meta.is_star_generator:
        score -= 45.0
    if f.upgraded:
        score -= 18.0
    rarity_low = str(f.rarity or "").lower()
    if rarity_low in ("rare", "稀有"):
        score -= 30.0
    elif rarity_low in ("uncommon", "罕见"):
        score -= 15.0
    if f.draw > 0 or f.energy_gain > 0 or f.is_aoe:
        score -= 20.0
    return score


def _score_relic_text(
    relic_text: str, profile: _DeckProfile, ctx: GameContext
) -> float:
    eff: EffectFeatures = parse_effect_text(relic_text)
    low = relic_text.lower()
    score = 26.0  # Relics provide permanent passive value
    score += eff.energy_gain * 24.0
    score += eff.draw * 12.0
    score += eff.block * 1.8
    score += eff.damage * 1.4
    score += eff.heal * 1.6
    score += eff.max_hp_gain * 1.5
    score += eff.gold_gain * 0.15
    score += eff.upgrade_card * 14.0
    score += eff.remove_card * 14.0
    if any(k in low for k in _STAR_KEYWORDS):
        score += 18.0 + 2.0 * min(4, profile.star_spenders)
    if any(k in low for k in _FORGE_KEYWORDS) or any(k in low for k in _BLADE_KEYWORDS):
        score += 18.0 + 2.5 * min(4, profile.forge_cards)
    if any(
        k in low
        for k in ("strength", "dexterity", "力量", "敏捷", "vulnerable", "易伤")
    ):
        score += 14.0
    if any(
        k in low
        for k in (
            "every turn",
            "start of each turn",
            "start of combat",
            "每回合",
            "战斗开始",
        )
    ):
        score += 10.0
    if ctx.hp_ratio < 0.55 and (eff.heal > 0 or "rest" in low or "恢复" in low):
        score += 12.0
    return score


def _score_potion_item(potion_text: str, ctx: GameContext) -> float:
    eff = parse_effect_text(potion_text)
    low = potion_text.lower()
    score = 14.0
    score += eff.damage * 0.9
    score += eff.block * 1.1
    score += eff.heal * 1.5
    score += eff.draw * 4.5
    score += eff.energy_gain * 7.0
    if eff.aoe:
        score += 6.0
    if any(
        k in low
        for k in (
            "strength",
            "dexterity",
            "力量",
            "敏捷",
            "intangible",
            "无实体",
            "fairy",
            "精灵",
        )
    ):
        score += 15.0
    if any(k in low for k in _STAR_KEYWORDS) or any(k in low for k in _FORGE_KEYWORDS):
        score += 11.0
    if ctx.hp_ratio < 0.55 and (eff.heal > 0 or eff.block > 0):
        score += 8.0
    return score


# ---------------------------------------------------------------------------
# Main Bot Implementation
# ---------------------------------------------------------------------------


class RegentA0Gemini4NeonBot(BaseArenaBot):
    """Deterministic, high-speed REGENT Ascension 0 bot for SL2 Arena."""

    def __init__(self) -> None:
        super().__init__()
        self._reset_state("")

    def on_run_start(self, seed: str) -> None:
        self._reset_state(seed)

    def _reset_state(self, seed: str) -> None:
        self._run_seed: str = str(seed or "")
        # Anti-loop Rule 1: track skipped CardReward floors by (act_index, total_floor)
        self._skipped_card_reward_floors: set[tuple[int, int]] = set()
        self._card_reward_opens_on_floor: dict[tuple[int, int], int] = {}
        # Anti-loop Rule 3: track non-advancing shop/event/reward screens
        self._last_shop_trace: tuple[tuple[int, int], tuple[Any, ...], str] | None = (
            None
        )
        self._blocked_shop_keys: dict[tuple[int, int], set[str]] = {}
        self._shop_item_attempts: dict[tuple[tuple[int, int], str], int] = {}
        self._shop_floor_steps: dict[tuple[int, int], int] = {}

        self._event_page_attempts: dict[tuple[str, str], int] = {}
        self._event_floor_steps: dict[tuple[int, int], int] = {}

        self._last_reward_trace: tuple[tuple[int, int], tuple[Any, ...], str] | None = (
            None
        )
        self._blocked_reward_handles: dict[tuple[int, int], set[str]] = {}

        self._combat_turn_steps: dict[tuple[int, int, int], int] = {}

    # -----------------------------------------------------------------------
    # Action decision finalization (enforces top-3 distinct scored candidates)
    # -----------------------------------------------------------------------

    def _finalize_action_decision(
        self,
        observation: dict[str, Any],
        scored_pairs: Iterable[tuple[dict[str, Any], float, str]],
        *,
        default_summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(
                observation, reason="无合法行动，启用安全兜底"
            )

        by_id: dict[int, tuple[dict[str, Any], float, str]] = {}
        for action, raw_score, reason in scored_pairs:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if aid is None:
                continue
            aid_int = _safe_int(aid, -1)
            if aid_int < 0:
                continue
            score = round(_safe_float(raw_score, 0.0), 4)
            existing = by_id.get(aid_int)
            if existing is None or score > existing[1]:
                by_id[aid_int] = (action, score, reason)

        for action in legal_actions:
            if not isinstance(action, dict):
                continue
            aid = action.get("actionId")
            if aid is None:
                continue
            aid_int = _safe_int(aid, -1)
            if aid_int >= 0 and aid_int not in by_id:
                by_id[aid_int] = (action, -999.0, default_summary)

        if not by_id:
            return safe_fallback_decision(
                observation, reason="合法行动列表异常，启用安全兜底"
            )

        ordered = sorted(
            by_id.values(),
            key=lambda item: (-item[1], _safe_int(item[0].get("actionId"), 0)),
        )
        best_action, _, best_reason = ordered[0]
        top_count = 3 if len(ordered) >= 3 else len(ordered)
        top_scored = [(act, sc) for act, sc, _ in ordered[:top_count]]

        return choose_action(
            best_action,
            summary=best_reason or default_summary,
            thinking=thinking,
            scored=top_scored,
        )

    # -----------------------------------------------------------------------
    # Combat phase
    # -----------------------------------------------------------------------

    def _build_combat_state(
        self,
        ctx: GameContext,
        play_actions: list[dict[str, Any]],
        card_metas: dict[int, _CardMeta],
    ) -> _CombatState:
        player = ctx.observation.get("player") or {}
        living = list(ctx.living_enemies)
        incoming = total_incoming_damage(living)
        unblocked = unblocked_damage(player, living)
        total_ehp = sum(effective_hp(e) for e in living)

        is_boss = _room_is_boss(ctx)
        is_elite = _room_is_elite(ctx)
        if is_boss or total_ehp >= 180:
            fight_length = "long"
        elif is_elite or total_ehp >= 95:
            fight_length = "medium"
        else:
            fight_length = "short"

        energy = _safe_int(ctx.energy, 0)
        stars = _safe_int(ctx.stars, 0)

        has_playable_attack = False
        has_playable_block = False
        has_blade_in_hand = False
        playable_blade_after_forge = False
        max_playable_attack_cost = -1

        playable_ids: set[str] = set()
        for act in play_actions:
            aid = _safe_int(act.get("actionId"), -1)
            meta = card_metas.get(aid)
            if meta is None:
                continue
            cid = str((act.get("params") or {}).get("cardInstanceId") or "")
            if cid:
                playable_ids.add(cid)
            f = meta.features
            if f.total_damage > 0:
                has_playable_attack = True
                max_playable_attack_cost = max(
                    max_playable_attack_cost, _safe_int(f.energy_cost, 0)
                )
            if f.block > 0:
                has_playable_block = True
            if meta.is_sovereign_blade:
                has_blade_in_hand = True

        # Check if hand holds a Star-cost card we currently lack Stars to play
        has_unaffordable_star_card = False
        for hcard in ctx.hand:
            if not isinstance(hcard, dict):
                continue
            hmeta = _analyze_card(hcard)
            if hmeta.is_sovereign_blade:
                has_blade_in_hand = True
            if hmeta.is_star_spender and hmeta.features.star_cost > stars:
                if hmeta.features.energy_cost <= energy:
                    has_unaffordable_star_card = True

        # Check if we can play both a Forge card and Sovereign Blade this turn
        if has_blade_in_hand:
            blade_min_e = 99
            blade_min_s = 99
            for act in play_actions:
                meta = card_metas.get(_safe_int(act.get("actionId"), -1))
                if meta and meta.is_sovereign_blade:
                    blade_min_e = min(
                        blade_min_e, max(0, _safe_int(meta.features.energy_cost, 0))
                    )
                    blade_min_s = min(
                        blade_min_s, max(0, _safe_int(meta.features.star_cost, 0))
                    )
            if blade_min_e < 99:
                for act in play_actions:
                    meta = card_metas.get(_safe_int(act.get("actionId"), -1))
                    if meta and meta.is_forge and not meta.is_sovereign_blade:
                        fe = max(0, _safe_int(meta.features.energy_cost, 0))
                        fs = max(0, _safe_int(meta.features.star_cost, 0))
                        if fe + blade_min_e <= energy and fs + blade_min_s <= stars:
                            playable_blade_after_forge = True
                            break

        return _CombatState(
            incoming_damage=incoming,
            unblocked=unblocked,
            total_enemy_ehp=total_ehp,
            fight_length=fight_length,
            is_boss=is_boss,
            is_elite=is_elite,
            has_playable_attack=has_playable_attack,
            has_playable_block=has_playable_block,
            has_sovereign_blade_in_hand=has_blade_in_hand,
            has_unaffordable_star_card=has_unaffordable_star_card,
            playable_blade_after_forge=playable_blade_after_forge,
            playable_attack_after_cost=max_playable_attack_cost,
            player_strength=_power_amount(player, "strength", "力量"),
            player_dexterity=_power_amount(player, "dexterity", "敏捷"),
            player_weak=_power_amount(player, "weak", "虚弱"),
            player_frail=_power_amount(player, "frail", "脆弱"),
            player_retains_block=_power_amount(
                player, "barricade", "blur", "calipers", "壁垒", "残影"
            )
            > 0,
        )

    def _enemy_threat_score(self, enemy: dict[str, Any]) -> float:
        inc = enemy_incoming_damage(enemy)
        hits = enemy_attack_hits(enemy)
        tags = set(enemy_intent_tags(enemy))
        threat = inc * 1.4 + max(0, hits - 1) * 2.5
        if any(t in tags for t in ("summon", "buff", "strong_debuff", "debuff")):
            threat += 10.0
        if _power_amount(enemy, "minion", "爪牙") > 0:
            threat -= 3.0
        return threat

    def _star_opportunity_cost(
        self,
        ctx: GameContext,
        cstate: _CombatState,
        profile: _DeckProfile,
        *,
        kills_all: bool,
    ) -> float:
        if kills_all:
            return 0.0
        stars = _safe_int(ctx.stars, 0)
        turn = _safe_int(ctx.turn, 1)
        # Divine Right opening tempo: spend Turn 1 Stars freely on impact plays
        if turn == 1 and stars >= 3 and profile.has_divine_right:
            base = 2.0
        elif stars <= 2:
            base = 4.6
        elif stars <= 4:
            base = 3.0
        else:
            base = 1.4
        if cstate.fight_length == "long" and turn <= 3:
            base += 0.6
        if cstate.has_sovereign_blade_in_hand:
            base += 0.5
        return base

    def _score_play_card(
        self,
        ctx: GameContext,
        action: dict[str, Any],
        meta: _CardMeta,
        cstate: _CombatState,
        profile: _DeckProfile,
        play_actions: list[dict[str, Any]],
        card_metas: dict[int, _CardMeta],
    ) -> tuple[float, str]:
        f = meta.features
        living = list(ctx.living_enemies)
        hittable = list(ctx.hittable_enemies) or living
        target = target_enemy_for_action(ctx, action)
        energy = _safe_int(ctx.energy, 0)
        stars = _safe_int(ctx.stars, 0)
        turn = _safe_int(ctx.turn, 1)

        eff_energy = energy if f.is_x_cost else max(0, _safe_int(f.energy_cost, 0))
        eff_stars = max(0, _safe_int(f.star_cost, 0))

        # Guard against self-lethal HP loss cards
        if meta.self_hp_loss >= max(1, _safe_int(ctx.hp, 1)):
            return -250.0, f"跳过{meta.name}以避免自伤致死"

        # Status / Curse cards
        if f.is_curse_or_status:
            if f.exhausts and cstate.unblocked == 0 and eff_energy <= energy:
                return 2.5, f"利用剩余能量消耗负面牌{meta.name}"
            return -25.0, f"避免浪费资源打出负面牌{meta.name}"

        score = 0.0
        reasons: list[str] = []

        # --- 1. Damage & Kill Evaluation ---
        kills_all = False
        killed_count = 0
        killed_incoming = 0
        raw_dmg = max(0, _safe_int(f.total_damage, f.damage))
        if f.is_x_cost and raw_dmg > 0 and energy > 1:
            raw_dmg = raw_dmg * energy

        if raw_dmg > 0:
            affected = (
                hittable
                if f.is_aoe
                else ([target] if target is not None else hittable[:1])
            )
            dmg_score = 0.0
            for enemy in affected:
                if not isinstance(enemy, dict):
                    continue
                ehp = max(1, effective_hp(enemy))
                e_block = max(0, _safe_int(enemy.get("block"), 0))
                intangible = _power_amount(enemy, "intangible", "无实体") > 0
                thorns = _power_amount(enemy, "thorns", "荆棘")
                hits = max(1, _safe_int(f.hits, 1))
                est_dmg = hits if intangible else raw_dmg

                if f.can_kill(enemy) or est_dmg >= ehp:
                    killed_count += 1
                    killed_incoming += enemy_incoming_damage(enemy)
                    dmg_score += 36.0 + enemy_incoming_damage(enemy) * 2.2
                else:
                    hp_dealt = max(0, est_dmg - e_block)
                    block_broken = min(est_dmg, e_block)
                    dmg_score += hp_dealt * 1.45 + block_broken * 0.45
                    # Focus-fire bonus: prefer finishing lower-HP threatening targets
                    dmg_score += self._enemy_threat_score(enemy) * 0.22
                    if ehp <= 30:
                        dmg_score += (30 - ehp) * 0.22

                if thorns > 0:
                    thorn_dmg = thorns * hits
                    if thorn_dmg >= _safe_int(ctx.hp, 1):
                        dmg_score -= 180.0
                    else:
                        dmg_score -= thorn_dmg * (2.6 if ctx.hp_ratio < 0.5 else 1.4)

            if living and killed_count >= len(living):
                kills_all = True
                dmg_score += 420.0
                reasons.append("直接终结战斗")
            elif killed_count > 0:
                dmg_score += 28.0
                reasons.append("击杀威胁目标")

            # Avoid wasting a high-cost finisher on a tiny sliver when a cheap kill exists
            if (
                killed_count > 0
                and not kills_all
                and (eff_energy >= 2 or eff_stars >= 2)
            ):
                if target is not None and effective_hp(target) <= 6:
                    dmg_score -= 6.0

            # Delay attacks slightly if we can apply Vulnerable/Strength/Forge first this turn
            if not kills_all and killed_count == 0:
                if meta.is_sovereign_blade and cstate.playable_blade_after_forge:
                    dmg_score -= 22.0  # Play Forge before Sovereign Blade!
                for other_act in play_actions:
                    ometa = card_metas.get(_safe_int(other_act.get("actionId"), -1))
                    if ometa is None or ometa is meta:
                        continue
                    of = ometa.features
                    oe = max(0, _safe_int(of.energy_cost, 0))
                    os = max(0, _safe_int(of.star_cost, 0))
                    if oe + eff_energy <= energy and os + eff_stars <= stars:
                        if of.apply_vulnerable > 0 and target is not None:
                            if _power_amount(target, "vulnerable", "易伤") == 0:
                                dmg_score -= 10.0
                                break
                        if of.gain_strength > 0:
                            dmg_score -= 9.0
                            break

            score += dmg_score

        # --- 2. Block & Survival Evaluation ---
        if f.block > 0:
            est_block = f.block * energy if (f.is_x_cost and energy > 1) else f.block
            useful_block = min(est_block, max(0, cstate.unblocked))
            excess_block = max(0, est_block - useful_block)
            if cstate.unblocked > 0:
                if cstate.unblocked >= _safe_int(ctx.hp, 1):
                    blk_mult = 5.5  # Prevent lethal!
                    reasons.append("格挡致命伤害")
                elif ctx.hp_ratio < 0.38:
                    blk_mult = 3.6
                    reasons.append("低血量优先保血")
                elif ctx.hp_ratio < 0.65:
                    blk_mult = 2.45
                    reasons.append("格挡来袭伤害")
                else:
                    blk_mult = 1.85
                    reasons.append("减伤稳血")
                score += useful_block * blk_mult
            if cstate.player_retains_block:
                score += excess_block * 1.15
            else:
                score += excess_block * 0.04

        # --- 3. Enablers: Energy, Draw, Star Generation ---
        if f.energy_gain > eff_energy:
            net_e = f.energy_gain - eff_energy
            score += 22.0 + net_e * 12.0
            reasons.append("获取额外能量")

        if f.draw > 0:
            hand_space = max(0, 10 - len(ctx.hand))
            actual_draw = min(
                f.draw, hand_space, max(1, ctx.draw_pile_count + len(ctx.discard_pile))
            )
            if actual_draw > 0 and not kills_all:
                # Draw early in the turn when we still have resources to spend
                rem_res = (energy - eff_energy) + 0.5 * (stars - eff_stars)
                draw_mult = 8.0 if rem_res >= 1 else 3.2
                score += actual_draw * draw_mult
                if rem_res >= 1:
                    reasons.append("优先过牌找最优解")
            elif hand_space == 0:
                score -= 4.0

        if meta.is_star_generator:
            star_val = 6.5 if stars <= 2 else (4.2 if stars <= 4 else 2.2)
            # Huge bonus if this unlocks a currently unaffordable Star card in hand
            if cstate.has_unaffordable_star_card and (energy - eff_energy) >= 0:
                star_val += 8.0
                reasons.append("补充星辰解锁手牌爆发")
            elif turn == 1:
                star_val += 2.0
                reasons.append("积累星辰资源")
            else:
                reasons.append("补充持久星辰")
            score += meta.star_gain_est * star_val

        # --- 4. Debuffs (Vulnerable / Weak / Poison) ---
        if f.apply_vulnerable > 0 and not kills_all:
            vuln_targets = (
                hittable
                if f.is_aoe
                else ([target] if target is not None else hittable[:1])
            )
            for enemy in vuln_targets:
                if not isinstance(enemy, dict):
                    continue
                if _power_amount(enemy, "artifact", "人工制品") > 0:
                    score += 3.5
                    continue
                already = _power_amount(enemy, "vulnerable", "易伤")
                v_val = 14.0 if already == 0 else 4.0
                if cstate.has_playable_attack and (energy - eff_energy) >= 1:
                    v_val += 10.0  # Sequence Vulnerable before attacks!
                    reasons.append("先挂易伤放大输出")
                if cstate.fight_length in ("medium", "long"):
                    v_val += 3.5
                score += v_val

        if f.apply_weak > 0 and not kills_all:
            weak_targets = (
                hittable
                if f.is_aoe
                else ([target] if target is not None else hittable[:1])
            )
            for enemy in weak_targets:
                if not isinstance(enemy, dict):
                    continue
                if _power_amount(enemy, "artifact", "人工制品") > 0:
                    score += 3.0
                    continue
                e_inc = enemy_incoming_damage(enemy)
                already = _power_amount(enemy, "weak", "虚弱")
                if e_inc > 0:
                    saved = max(1, int(e_inc * 0.25))
                    w_val = saved * (2.6 if cstate.unblocked > 0 else 0.6)
                    if already == 0:
                        w_val += 6.0
                        reasons.append("挂虚弱削减敌方伤害")
                    score += w_val
                elif already == 0 and cstate.fight_length in ("medium", "long"):
                    score += 3.0

        if f.apply_poison > 0 and not kills_all:
            p_mult = (
                2.6
                if cstate.fight_length == "long"
                else (1.8 if cstate.fight_length == "medium" else 1.1)
            )
            score += f.apply_poison * p_mult

        # --- 5. Scaling: Forge, Sovereign Blade, Strength, Dexterity, Powers ---
        if meta.is_forge and not kills_all:
            if cstate.fight_length == "long":
                forge_mult = 3.2 if turn <= 4 else 1.8
            elif cstate.fight_length == "medium":
                forge_mult = 2.4 if turn <= 3 else 1.3
            else:
                forge_mult = 1.2 if cstate.total_enemy_ehp >= 35 else 0.45

            forge_score = (6.0 + meta.forge_amount * 1.4) * forge_mult
            if cstate.playable_blade_after_forge:
                forge_score += 24.0  # Play Forge right before Sovereign Blade!
                reasons.append("先锻造强化手中君王之刃")
            elif cstate.fight_length in ("medium", "long"):
                reasons.append("锻造提升君王之刃长线成长")
            score += forge_score

        if f.gain_strength > 0 and not kills_all:
            s_mult = (
                7.5
                if cstate.fight_length == "long"
                else (5.5 if cstate.fight_length == "medium" else 3.2)
            )
            if cstate.has_playable_attack and (energy - eff_energy) >= 1:
                s_mult += 3.5
            score += f.gain_strength * s_mult
            reasons.append("提升力量放大后续输出")

        if f.gain_dexterity > 0 and not kills_all:
            d_mult = (
                7.2
                if cstate.fight_length == "long"
                else (5.2 if cstate.fight_length == "medium" else 3.0)
            )
            if (
                cstate.has_playable_block
                and cstate.unblocked > 0
                and (energy - eff_energy) >= 1
            ):
                d_mult += 3.5
            score += f.gain_dexterity * d_mult
            reasons.append("提升敏捷强化防线")

        if f.gain_focus > 0 and not kills_all:
            score += f.gain_focus * 4.0

        ctype = str(f.card_type or "").lower()
        if ("power" in ctype or "能力" in ctype) and not kills_all:
            p_bonus = (
                18.0
                if (cstate.fight_length == "long" and turn <= 3)
                else (12.0 if (cstate.fight_length == "medium" and turn <= 2) else 5.5)
            )
            # Don't play a slow Power if it leaves us taking lethal damage
            if cstate.unblocked >= _safe_int(ctx.hp, 1) and f.block == 0:
                p_bonus -= 45.0
            score += p_bonus
            if p_bonus > 0:
                reasons.append("尽早展开能力牌构建长线收益")

        if f.heal > 0:
            missing_hp = max(0, _safe_int(ctx.max_hp, 1) - _safe_int(ctx.hp, 0))
            score += min(f.heal, missing_hp) * 2.8

        # --- 6. Resource Costs (Energy vs Persistent Stars) ---
        # Energy resets each turn -> light cost; Stars persist -> real opportunity cost
        if not kills_all:
            score -= eff_energy * 0.75
            if eff_stars > 0:
                star_opp = self._star_opportunity_cost(
                    ctx, cstate, profile, kills_all=False
                )
                score -= eff_stars * star_opp
            if meta.self_hp_loss > 0:
                score -= meta.self_hp_loss * (3.2 if ctx.hp_ratio < 0.5 else 1.6)
            if f.ethereal and score > -2.0:
                score += 1.5  # Play ethereal cards before they exhaust
            if f.triggers_selection and len(ctx.hand) <= 1 and f.draw == 0:
                score -= 2.5

        # Build concise Chinese tactical summary
        reason_text = (
            reasons[0]
            if reasons
            else (
                "输出压低敌方血线"
                if raw_dmg > 0
                else ("稳健发挥牌效" if score > 0 else "收益偏低")
            )
        )
        target_suffix = ""
        if target is not None and not f.is_aoe and raw_dmg > 0:
            tname = str(target.get("name") or target.get("id") or "目标")
            target_suffix = f"（目标:{tname}）"
        summary = f"打出{meta.name}{target_suffix}：{reason_text}"
        return score, summary

    def _score_use_potion(
        self,
        ctx: GameContext,
        action: dict[str, Any],
        cstate: _CombatState,
    ) -> tuple[float, str]:
        params = action.get("params") or {}
        slot = params.get("slot")
        potion_obj: dict[str, Any] = {}
        for p in ctx.potions:
            if not isinstance(p, dict) or p.get("empty"):
                continue
            if slot is not None and p.get("slot") == slot:
                potion_obj = p
                break
            if params.get("id") and p.get("id") == params.get("id"):
                potion_obj = p
                break
        if not potion_obj:
            potion_obj = params

        pname = str(potion_obj.get("name") or potion_obj.get("id") or "药水")
        pdesc = str(
            potion_obj.get("renderedDesc") or potion_obj.get("description") or ""
        )
        low = _lower_text(pname, potion_obj.get("id"), pdesc)
        eff = parse_effect_text(pdesc)
        target = target_enemy_for_action(ctx, action)
        hp = _safe_int(ctx.hp, 1)
        turn = _safe_int(ctx.turn, 1)

        # Smoke Bomb / escape potion: only if facing lethal in non-boss fight
        if "smoke" in low or "escape" in low or "烟雾" in low or "逃跑" in low:
            if not cstate.is_boss and cstate.unblocked >= hp:
                return 160.0, f"面临致命伤害，使用{pname}脱战保命"
            return -60.0, f"保留{pname}"

        # Base conservation threshold (higher in hallways, lower on Boss/Act 3 Boss)
        final_boss = cstate.is_boss and _safe_int(ctx.act_index, 0) >= 2
        if final_boss:
            threshold = 6.0
        elif cstate.is_boss:
            threshold = 18.0
        elif cstate.is_elite:
            threshold = 24.0
        else:
            # Hallway: conserve unless slots are full or danger is high
            slots_full = not bool(ctx.open_potion_slots)
            threshold = 30.0 if slots_full else 42.0

        value = 0.0
        reason = f"关键节点使用{pname}"

        # Emergency survival
        if cstate.unblocked >= hp:
            if eff.block > 0 or eff.heal > 0 or "intangible" in low or "无实体" in low:
                value += 220.0
                reason = f"使用{pname}化解本回合致命伤害"
        elif cstate.unblocked >= 14 and (eff.block > 0 or eff.heal > 0):
            mitigated = min(cstate.unblocked, eff.block + eff.heal)
            value += mitigated * (3.2 if ctx.hp_ratio < 0.45 else 2.0)
            reason = f"使用{pname}大幅减少本回合失血"

        # Healing potion when hurt
        if eff.heal > 0:
            missing = max(0, _safe_int(ctx.max_hp, hp) - hp)
            if ctx.hp_ratio < 0.45 or final_boss:
                value += min(eff.heal, missing) * 2.5

        # Offensive kill / burst
        if eff.damage > 0:
            targets = (
                list(ctx.hittable_enemies)
                if eff.aoe
                else ([target] if target else list(ctx.hittable_enemies)[:1])
            )
            for e in targets:
                if not isinstance(e, dict):
                    continue
                if eff.damage >= effective_hp(e):
                    value += 28.0 + enemy_incoming_damage(e) * 1.8
                    if len(ctx.living_enemies) == 1:
                        value += 25.0
                    reason = f"使用{pname}直接斩杀关键敌人"
                else:
                    value += eff.damage * 0.9

        # Scaling / Resource potions on Turn 1-2 of Boss or Elite
        is_scaling = any(
            k in low
            for k in (
                "strength",
                "dexterity",
                "power",
                "forge",
                "star",
                "力量",
                "敏捷",
                "能力",
                "锻造",
                "星辰",
            )
        )
        if is_scaling and (cstate.is_boss or cstate.is_elite) and turn <= 2:
            value += 42.0 if cstate.is_boss else 32.0
            reason = f"首领/精英开局使用{pname}抢占长线优势"
        elif (eff.energy_gain > 0 or eff.draw > 0) and (
            cstate.is_boss or cstate.is_elite
        ):
            value += 14.0 + eff.energy_gain * 8.0 + eff.draw * 4.5
            reason = f"在高压战斗中使用{pname}加速展开"

        if final_boss and value > 0:
            value += 16.0

        return value - threshold, reason

    def decide_combat(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(
                    observation, reason="战斗中无合法行动，启用兜底"
                )

            turn_key = (ctx.act_index, ctx.total_floor, _safe_int(ctx.turn, 1))
            steps = self._combat_turn_steps.get(turn_key, 0) + 1
            self._combat_turn_steps[turn_key] = steps

            grouped = group_actions(legal_actions)
            play_actions = grouped.get("play_card", [])
            profile = _build_deck_profile(ctx)

            # Pre-analyze all playable cards once via card_for_action
            card_metas: dict[int, _CardMeta] = {}
            for act in play_actions:
                aid = _safe_int(act.get("actionId"), -1)
                card = card_for_action(ctx, act)
                card_metas[aid] = _analyze_card(card)

            cstate = self._build_combat_state(ctx, play_actions, card_metas)
            scored: list[tuple[dict[str, Any], float, str]] = []

            for act in legal_actions:
                kind = str(act.get("kind") or "")
                aid = _safe_int(act.get("actionId"), -1)
                if kind == "play_card":
                    meta = card_metas.get(aid) or _analyze_card(
                        card_for_action(ctx, act)
                    )
                    sc, reason = self._score_play_card(
                        ctx, act, meta, cstate, profile, play_actions, card_metas
                    )
                    if steps > 45:
                        sc -= 500.0
                    scored.append((act, sc, reason))
                elif kind == "use_potion":
                    sc, reason = self._score_use_potion(ctx, act, cstate)
                    if steps > 45:
                        sc -= 500.0
                    scored.append((act, sc, reason))
                elif kind == "drop_potion":
                    scored.append((act, -150.0, "战斗中不主动丢弃药水"))
                elif kind == "end_turn":
                    end_score = 500.0 if steps > 45 else 0.0
                    stars = _safe_int(ctx.stars, 0)
                    if stars > 0 and cstate.unblocked == 0:
                        end_reason = f"本回合无未格挡威胁，保留{stars}点星辰结束回合"
                    else:
                        end_reason = "当前无更高收益出牌，结束本回合"
                    scored.append((act, end_score, end_reason))
                else:
                    scored.append((act, -10.0, "执行战斗常规操作"))

            return self._finalize_action_decision(
                observation,
                scored,
                default_summary="执行战斗最优战术动作",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="战斗决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Card reward phase (Anti-loop Rule 1 tracking)
    # -----------------------------------------------------------------------

    def decide_card_reward(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="选牌界面无合法行动")

            profile = _build_deck_profile(ctx)
            act = _safe_int(ctx.act_index, 0)
            floor = _safe_int(ctx.total_floor, 0)
            floor_key = (act, floor)

            # Dynamic skip threshold for REGENT A0
            if act == 0 and floor <= 6 and profile.size <= 14:
                skip_threshold = 11.0
            elif profile.size <= 20:
                skip_threshold = 16.5
            elif profile.size <= 25:
                skip_threshold = 21.0
            else:
                skip_threshold = 24.0 + (profile.size - 25) * 1.1

            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                if kind == "card_take":
                    card = card_for_action(ctx, action)
                    meta = _analyze_card(card)
                    sc = _evaluate_card_for_deck(meta, profile, ctx)
                    tag = (
                        "强化锻造/君王之刃核心"
                        if (meta.is_forge or meta.is_sovereign_blade)
                        else (
                            "补充星辰经济"
                            if meta.is_star_generator
                            else "补强当前曲线与战力"
                        )
                    )
                    scored.append((action, sc, f"选取{meta.name}：{tag}"))
                elif kind == "card_alternative":
                    alt = classify_card_alternative(action)
                    if alt in ("bowl", "max_hp", "heal"):
                        sc = skip_threshold + 6.0
                        reason = "候选牌收益一般，选择额外生命上限/回复替代项"
                    elif alt in ("gold",):
                        sc = skip_threshold + 4.5
                        reason = "候选牌收益一般，选择金币替代项"
                    else:
                        sc = skip_threshold
                        reason = f"候选牌低于当前构筑阈值（牌库{profile.size}张），跳过选牌保持抓牌质量"
                    scored.append((action, sc, reason))
                else:
                    scored.append((action, -50.0, "执行选牌界面默认操作"))

            decision = self._finalize_action_decision(
                observation,
                scored,
                default_summary="完成奖励选牌评估",
            )

            # Anti-loop Rule 1: record skipped CardReward on this (act_index, total_floor)
            chosen_id = decision.action_id
            for action in legal_actions:
                if _safe_int(action.get("actionId"), -1) == chosen_id:
                    if str(action.get("kind") or "") == "card_alternative":
                        self._skipped_card_reward_floors.add(floor_key)
                    break

            return decision
        except Exception:
            return safe_fallback_decision(
                observation, reason="选牌决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Reward screen (Anti-loop Rule 1 enforcement)
    # -----------------------------------------------------------------------

    def decide_reward(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="奖励界面无合法行动")

            floor_key = (ctx.act_index, ctx.total_floor)
            has_open_potion = bool(ctx.open_potion_slots)
            non_empty_potions = sum(
                1 for p in ctx.potions if isinstance(p, dict) and not p.get("empty")
            )
            snapshot = (
                ctx.gold,
                len(ctx.master_deck),
                len(ctx.relics),
                non_empty_potions,
                tuple(str(a.get("handle") or a.get("actionId")) for a in legal_actions),
            )
            if self._last_reward_trace is not None:
                prev_floor, prev_snap, prev_handle = self._last_reward_trace
                if prev_floor == floor_key and prev_snap == snapshot:
                    self._blocked_reward_handles.setdefault(floor_key, set()).add(
                        prev_handle
                    )

            blocked = self._blocked_reward_handles.get(floor_key, set())
            card_already_skipped = floor_key in self._skipped_card_reward_floors
            card_opens = self._card_reward_opens_on_floor.get(floor_key, 0)

            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                handle = str(action.get("handle") or f"aid:{action.get('actionId')}")
                rtype = classify_reward_action(action)

                if kind == "reward_skip" or rtype == "skip":
                    scored.append(
                        (action, 5.0, "所需奖励已处理完毕，跳过并离开奖励界面")
                    )
                    continue

                if handle in blocked:
                    scored.append(
                        (action, -400.0, "该奖励项未推进界面，跳过以防死循环")
                    )
                    continue

                if kind == "reward_take":
                    if rtype == "relic":
                        scored.append((action, 110.0, "优先领取遗物奖励提升长期战力"))
                    elif rtype == "gold":
                        scored.append((action, 100.0, "优先领取金币奖励"))
                    elif rtype == "potion":
                        if has_open_potion:
                            scored.append((action, 88.0, "药水栏有空位，领取药水备用"))
                        else:
                            scored.append(
                                (action, -120.0, "药水栏已满，不重复领取药水")
                            )
                    elif rtype == "card":
                        if card_already_skipped or card_opens >= 3:
                            scored.append(
                                (action, -500.0, "本层已跳过选牌奖励，避免重复打开")
                            )
                        else:
                            scored.append(
                                (action, 75.0, "打开选牌奖励评估储君补强卡牌")
                            )
                    elif rtype in ("key", "emerald_key", "sapphire_key"):
                        scored.append((action, 65.0, "领取关键奖励项"))
                    else:
                        scored.append((action, 70.0, "领取战斗战利品"))
                elif kind == "drop_potion":
                    scored.append((action, -200.0, "奖励界面保留现有药水"))
                else:
                    scored.append((action, 1.0, "执行奖励界面合法操作"))

            decision = self._finalize_action_decision(
                observation,
                scored,
                default_summary="处理战利品奖励",
            )

            chosen_id = decision.action_id
            for action in legal_actions:
                if _safe_int(action.get("actionId"), -1) == chosen_id:
                    handle = str(action.get("handle") or f"aid:{chosen_id}")
                    self._last_reward_trace = (floor_key, snapshot, handle)
                    if classify_reward_action(action) == "card":
                        self._card_reward_opens_on_floor[floor_key] = card_opens + 1
                    break

            return decision
        except Exception:
            return safe_fallback_decision(
                observation, reason="奖励决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Map navigation (MapGraph route planning for REGENT A0)
    # -----------------------------------------------------------------------

    def _map_node_weights(
        self, ctx: GameContext, profile: _DeckProfile
    ) -> dict[str, float]:
        hp_ratio = _safe_float(ctx.hp_ratio, 1.0)
        gold = _safe_int(ctx.gold, 0)
        floor = _safe_int(ctx.total_floor, 0)
        act = _safe_int(ctx.act_index, 0)
        potions_held = sum(
            1 for p in ctx.potions if isinstance(p, dict) and not p.get("empty")
        )

        # RestSite: critical when hurt, still strong for Regent Forge/Blade upgrades
        if hp_ratio < 0.45:
            w_rest = 42.0
        elif hp_ratio < 0.65:
            w_rest = 26.0
        else:
            w_rest = 19.0 if profile.upgradable_good >= 2 else 13.0

        # Elite: Regent A0 has strong Divine Right burst when healthy after early floors
        if hp_ratio < 0.42:
            w_elite = -34.0
        elif hp_ratio < 0.60:
            w_elite = -4.0
        elif act == 0 and floor <= 3:
            w_elite = 6.0  # Grab 1-2 attacks first
        else:
            w_elite = 27.0 + (3.0 if potions_held >= 2 else 0.0)

        # Shop: valuable with gold or a Curse to purge
        if gold >= 240 or (gold >= 100 and profile.curses_or_statuses > 0):
            w_shop = 24.0
        elif gold >= 150:
            w_shop = 17.0
        else:
            w_shop = 3.0

        # Monster vs Unknown
        w_monster = 16.5 if (act == 0 and floor <= 5) else 11.5
        if hp_ratio < 0.45:
            w_monster -= 5.0
        w_unknown = 14.5 if act == 0 else 16.0

        return {
            "Monster": w_monster,
            "Elite": w_elite,
            "RestSite": w_rest,
            "Shop": w_shop,
            "Treasure": 25.0,
            "Unknown": w_unknown,
            "Boss": 15.0,
            "SecondBoss": 15.0,
        }

    def decide_map(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="地图界面无合法路径")

            profile = _build_deck_profile(ctx)
            weights = self._map_node_weights(ctx, profile)
            graph = MapGraph.from_observation(observation)
            hp_ratio = _safe_float(ctx.hp_ratio, 1.0)

            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                if str(action.get("kind") or "") != "map_go":
                    scored.append((action, -50.0, "执行地图默认操作"))
                    continue
                params = action.get("params") or {}
                node_type = _normalize_node_type(params.get("type"))
                col = params.get("col")
                row = params.get("row")

                imm = weights.get(node_type, 10.0)
                future = 0.0
                rest_bonus = 0.0
                if col is not None and row is not None:
                    c_int = _safe_int(col, 0)
                    r_int = _safe_int(row, 0)
                    try:
                        future = _safe_float(
                            graph.best_path_score(c_int, r_int, weights), 0.0
                        )
                        if hp_ratio < 0.55:
                            dist_rest = graph.distance_to_next(c_int, r_int, "RestSite")
                            if dist_rest is not None:
                                rest_bonus = max(0.0, 14.0 - dist_rest * 3.5)
                        if hp_ratio < 0.45 and node_type == "Elite":
                            imm -= 22.0
                    except Exception:
                        future = 0.0

                total_score = imm + future * 0.35 + rest_bonus
                label_map = {
                    "Elite": "精英节点（争取遗物与高收益）",
                    "RestSite": "营地节点（休整或升级核心牌）",
                    "Shop": "商店节点（精简牌库或补强）",
                    "Monster": "普通战斗（发育构筑与金币）",
                    "Unknown": "未知事件（灵活控险）",
                    "Treasure": "宝箱节点（稳定拿遗物）",
                    "Boss": "首领战",
                    "SecondBoss": "次级首领战",
                }
                desc = label_map.get(node_type, node_type)
                scored.append(
                    (action, total_score, f"选择前往{desc}，综合路线期望最优")
                )

            return self._finalize_action_decision(
                observation,
                scored,
                default_summary="按路线期望推进地图",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="地图决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Shop phase (Anti-loop Rule 3 + Regent gold economy)
    # -----------------------------------------------------------------------

    def _shop_item_key(self, action: dict[str, Any]) -> str:
        params = action.get("params") or {}
        return "|".join(
            [
                str(action.get("kind") or ""),
                str(action.get("handle") or ""),
                str(params.get("entryType") or ""),
                str(params.get("id") or ""),
                str(params.get("cost") or ""),
            ]
        )

    def decide_shop(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="商店无合法行动")

            floor_key = (ctx.act_index, ctx.total_floor)
            non_empty_potions = sum(
                1 for p in ctx.potions if isinstance(p, dict) and not p.get("empty")
            )
            snapshot = (
                ctx.gold,
                len(ctx.master_deck),
                len(ctx.relics),
                non_empty_potions,
                len(legal_actions),
            )
            if self._last_shop_trace is not None:
                prev_floor, prev_snap, prev_key = self._last_shop_trace
                if prev_floor == floor_key and prev_snap == snapshot:
                    self._blocked_shop_keys.setdefault(floor_key, set()).add(prev_key)

            blocked = self._blocked_shop_keys.get(floor_key, set())
            floor_steps = self._shop_floor_steps.get(floor_key, 0)
            profile = _build_deck_profile(ctx)
            gold = _safe_int(ctx.gold, 0)
            has_open_potion = bool(ctx.open_potion_slots)

            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                sclass = classify_shop_action(action)
                if sclass == "leave" or str(action.get("kind") or "") == "shop_leave":
                    scored.append(
                        (action, 0.0, "商店暂无更高性价比必买项，保留金币离开")
                    )
                    continue

                item_key = self._shop_item_key(action)
                attempts = self._shop_item_attempts.get((floor_key, item_key), 0)
                if item_key in blocked or attempts >= 2 or floor_steps >= 10:
                    scored.append((action, -500.0, "避免重复尝试无效商店项，转向离开"))
                    continue

                params = action.get("params") or {}
                entry_type = str(params.get("entryType") or sclass or "other").lower()
                cost = max(0, _safe_int(params.get("cost"), 0))
                if cost > gold:
                    scored.append((action, -300.0, "金币不足无法购买"))
                    continue

                gold_penalty = cost * 0.24
                if entry_type == "card_removal" or sclass == "remove":
                    if profile.curses_or_statuses > 0:
                        val = 68.0 - gold_penalty
                        reason = f"花费{cost}金币优先移除诅咒牌净化牌库"
                    elif profile.strikes > 0 or profile.defends > 2:
                        val = 42.0 - gold_penalty
                        reason = f"花费{cost}金币移除基础冗余牌精简牌库"
                    else:
                        val = 12.0 - gold_penalty
                        reason = "牌库已较精简，暂缓删牌"
                    scored.append((action, val, reason))
                elif entry_type == "relic":
                    rtext = " ".join(
                        str(params.get(k) or "")
                        for k in ("name", "title", "id", "renderedDesc", "description")
                    )
                    val = _score_relic_text(rtext, profile, ctx) - cost * 0.19
                    rname = str(
                        params.get("name")
                        or params.get("title")
                        or params.get("id")
                        or "遗物"
                    )
                    scored.append((action, val, f"花费{cost}金币购买强力遗物{rname}"))
                elif entry_type == "card":
                    card = card_for_action(ctx, action)
                    meta = _analyze_card(card)
                    card_ev = _evaluate_card_for_deck(meta, profile, ctx)
                    # Require cards in shop to clearly exceed average draft quality
                    val = (card_ev - 12.0) - cost * 0.22
                    scored.append(
                        (action, val, f"花费{cost}金币购入高协同牌{meta.name}")
                    )
                elif entry_type == "potion":
                    if not has_open_potion:
                        scored.append((action, -200.0, "药水栏已满，不购买药水"))
                    else:
                        ptext = " ".join(
                            str(params.get(k) or "")
                            for k in (
                                "name",
                                "title",
                                "id",
                                "renderedDesc",
                                "description",
                            )
                        )
                        val = _score_potion_item(ptext, ctx) - cost * 0.26
                        pname = str(
                            params.get("name")
                            or params.get("title")
                            or params.get("id")
                            or "药水"
                        )
                        scored.append(
                            (action, val, f"花费{cost}金币补充实用药水{pname}")
                        )
                else:
                    otext = " ".join(
                        str(params.get(k) or "")
                        for k in ("title", "name", "renderedDesc")
                    )
                    eff = parse_effect_text(otext)
                    val = (
                        eff.obtain_relic * 35.0
                        + eff.upgrade_card * 20.0
                        + eff.remove_card * 22.0
                    ) - gold_penalty
                    scored.append((action, val, "评估商店特殊服务项"))

            decision = self._finalize_action_decision(
                observation,
                scored,
                default_summary="完成商店购物决策",
            )

            chosen_id = decision.action_id
            for action in legal_actions:
                if _safe_int(action.get("actionId"), -1) == chosen_id:
                    if classify_shop_action(action) != "leave":
                        ikey = self._shop_item_key(action)
                        self._shop_item_attempts[(floor_key, ikey)] = (
                            self._shop_item_attempts.get((floor_key, ikey), 0) + 1
                        )
                        self._shop_floor_steps[floor_key] = floor_steps + 1
                        self._last_shop_trace = (floor_key, snapshot, ikey)
                    break

            return decision
        except Exception:
            return safe_fallback_decision(
                observation, reason="商店决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Rest site phase
    # -----------------------------------------------------------------------

    def decide_rest(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="营地无合法行动")

            profile = _build_deck_profile(ctx)
            hp_ratio = _safe_float(ctx.hp_ratio, 1.0)
            boss_close = False
            try:
                graph = MapGraph.from_observation(observation)
                if graph.current_coord is not None:
                    d_boss = graph.distance_to_next(
                        graph.current_coord[0], graph.current_coord[1], "Boss"
                    )
                    if d_boss is not None and d_boss <= 2:
                        boss_close = True
            except Exception:
                boss_close = False

            need_heal = hp_ratio < 0.48 or (boss_close and hp_ratio < 0.65)
            scored: list[tuple[dict[str, Any], float, str]] = []

            for action in legal_actions:
                rclass = classify_rest_action(action)
                params = action.get("params") or {}
                blob = _lower_text(
                    rclass,
                    params.get("id"),
                    params.get("title"),
                    params.get("description"),
                    params.get("renderedDesc"),
                )

                if rclass in ("heal", "rest") or any(
                    k in blob for k in ("rest", "heal", "休息", "回复")
                ):
                    if need_heal:
                        sc = 75.0 + (1.0 - hp_ratio) * 50.0
                        reason = (
                            f"当前生命比例{int(hp_ratio * 100)}%，优先休息回复确保续航"
                        )
                    elif hp_ratio >= 0.92:
                        sc = -10.0
                        reason = "当前接近满血，无需休息"
                    else:
                        sc = 28.0 + (1.0 - hp_ratio) * 25.0
                        reason = "适度休息稳固血线"
                elif rclass in ("smith", "upgrade") or any(
                    k in blob for k in ("smith", "upgrade", "锻造", "升级")
                ):
                    if profile.upgradable_good > 0:
                        sc = 64.0 if not need_heal else 38.0
                        reason = "血量可控，优先升级锻造/星辰/核心战力牌"
                    else:
                        sc = 24.0
                        reason = "选择升级提升牌组质量"
                elif rclass in ("dig",) or "dig" in blob or "挖掘" in blob:
                    sc = 58.0 if not need_heal else 30.0
                    reason = "血量安全，选择挖掘获取额外遗物"
                elif rclass in ("lift",) or "lift" in blob or "举重" in blob:
                    sc = 60.0 if not need_heal else 28.0
                    reason = "血量安全，选择举重永久提升力量"
                elif rclass in ("toke", "remove") or "toke" in blob or "移除" in blob:
                    sc = (
                        (66.0 if profile.curses_or_statuses > 0 else 50.0)
                        if not need_heal
                        else 26.0
                    )
                    reason = "利用营地精简冗余牌"
                elif rclass in ("recall",) or "recall" in blob or "回忆" in blob:
                    sc = 15.0 if _safe_int(ctx.act_index, 0) >= 2 else 4.0
                    reason = "评估营地回忆选项"
                else:
                    eff = parse_effect_text(blob)
                    sc = (
                        22.0
                        + eff.heal * 1.2
                        + eff.upgrade_card * 20.0
                        + eff.obtain_relic * 30.0
                    )
                    reason = "执行营地可用行动"

                scored.append((action, sc, reason))

            return self._finalize_action_decision(
                observation,
                scored,
                default_summary="完成营地休整决策",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="营地决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Event phase (Anti-loop Rule 3 + bilingual effect evaluation)
    # -----------------------------------------------------------------------

    def _event_page_signature(
        self, ctx: GameContext, legal_actions: list[dict[str, Any]]
    ) -> str:
        ev = ctx.event_data if isinstance(ctx.event_data, dict) else {}
        handles = tuple(
            (
                str(a.get("handle") or ""),
                str((a.get("params") or {}).get("id") or ""),
                str((a.get("params") or {}).get("title") or ""),
            )
            for a in legal_actions
        )
        return (
            f"{ctx.act_index}:{ctx.total_floor}:"
            f"{ev.get('id') or ''}:{ev.get('title') or ''}:"
            f"{str(ev.get('description') or '')[:80]}:{handles}"
        )

    def decide_event(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="事件界面无合法选项")

            profile = _build_deck_profile(ctx)
            floor_key = (ctx.act_index, ctx.total_floor)
            page_sig = self._event_page_signature(ctx, legal_actions)
            floor_steps = self._event_floor_steps.get(floor_key, 0)
            ev = ctx.event_data if isinstance(ctx.event_data, dict) else {}
            ev_finished = bool(ev.get("finished", False))

            hp = _safe_int(ctx.hp, 1)
            max_hp = max(1, _safe_int(ctx.max_hp, hp))
            gold = _safe_int(ctx.gold, 0)
            has_open_potion = bool(ctx.open_potion_slots)

            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                params = action.get("params") or {}
                choice_key = (
                    f"{action.get('kind')}|{action.get('handle')}|"
                    f"{params.get('id')}|{params.get('index')}|{params.get('title')}"
                )
                attempts = self._event_page_attempts.get((page_sig, choice_key), 0)
                text_parts = [
                    params.get("title"),
                    params.get("label"),
                    params.get("text"),
                    params.get("description"),
                    params.get("renderedDesc"),
                ]
                raw_text = " ".join(str(x) for x in text_parts if x)
                low = raw_text.lower()
                is_leave = any(k in low for k in _LEAVE_EVENT_KEYWORDS) or ev_finished

                eff = parse_effect_text(raw_text)
                sc = 0.0
                reason = "综合事件收益与风险做出选择"

                if (
                    is_leave
                    and eff.obtain_relic == 0
                    and eff.upgrade_card == 0
                    and eff.gold_gain == 0
                ):
                    sc = 4.0 + (20.0 if floor_steps >= 12 else 0.0)
                    reason = "稳妥离开事件避免不必要风险"
                else:
                    sc += eff.obtain_relic * 38.0
                    sc += eff.upgrade_card * (
                        24.0 if profile.upgradable_good > 0 else 12.0
                    )
                    sc += eff.remove_card * (
                        34.0
                        if profile.curses_or_statuses > 0
                        else (24.0 if profile.strikes > 0 else 10.0)
                    )
                    sc += eff.transform_card * (
                        16.0 if (profile.strikes > 0 or profile.defends > 0) else 6.0
                    )
                    sc += eff.max_hp_gain * 2.2
                    sc += eff.gold_gain * 0.22
                    sc += eff.obtain_card * 7.0
                    if eff.obtain_potion > 0 and has_open_potion:
                        sc += eff.obtain_potion * 18.0
                    if eff.heal > 0:
                        missing = max(0, max_hp - hp)
                        sc += min(eff.heal, missing) * (
                            2.6 if ctx.hp_ratio < 0.6 else 1.1
                        )

                    # Risks & costs
                    hp_cost = max(eff.hp_loss, eff.damage)
                    if hp_cost >= max(1, hp - 2):
                        sc -= 250.0
                        reason = "规避可能致命的事件扣血选项"
                    elif hp_cost > 0:
                        sc -= hp_cost * (3.0 if ctx.hp_ratio < 0.5 else 1.45)

                    sc -= eff.max_hp_loss * 2.6
                    if eff.gold_loss > gold and gold > 0:
                        sc -= 120.0
                    else:
                        sc -= eff.gold_loss * 0.19

                    if eff.curse_risk:
                        sc -= 28.0 if eff.obtain_relic == 0 else 16.0

                    if sc > 10.0:
                        reason = f"事件净收益显著（{str(params.get('title') or '优选方案')[:16]}）"

                # Anti-loop Rule 3: heavily penalize repeating an un-advancing choice
                if attempts > 0:
                    sc -= 300.0 * attempts
                    reason = "规避重复无效事件选项"
                if floor_steps >= 15 and is_leave:
                    sc += 80.0
                    reason = "强制推进离开当前事件界面"

                scored.append((action, sc, reason))

            decision = self._finalize_action_decision(
                observation,
                scored,
                default_summary="完成事件抉择",
            )

            chosen_id = decision.action_id
            for action in legal_actions:
                if _safe_int(action.get("actionId"), -1) == chosen_id:
                    params = action.get("params") or {}
                    ckey = (
                        f"{action.get('kind')}|{action.get('handle')}|"
                        f"{params.get('id')}|{params.get('index')}|{params.get('title')}"
                    )
                    self._event_page_attempts[(page_sig, ckey)] = (
                        self._event_page_attempts.get((page_sig, ckey), 0) + 1
                    )
                    self._event_floor_steps[floor_key] = floor_steps + 1
                    break

            return decision
        except Exception:
            return safe_fallback_decision(
                observation, reason="事件决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Treasure, Act transition, and fallback router
    # -----------------------------------------------------------------------

    def decide_treasure(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="宝箱房无合法行动")
            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                if kind == "treasure_open":
                    scored.append((action, 100.0, "开启宝箱获取遗物奖励"))
                elif kind == "reward_take":
                    scored.append((action, 90.0, "领取宝箱战利品"))
                elif kind in ("act_proceed", "reward_skip"):
                    scored.append((action, 10.0, "继续前进离开宝箱房"))
                else:
                    scored.append((action, 5.0, "执行宝箱房合法行动"))
            return self._finalize_action_decision(
                observation, scored, default_summary="开启宝箱并领取奖励"
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="宝箱决策异常，启用安全兜底"
            )

    def decide_act(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="幕间界面无合法行动")
            scored: list[tuple[dict[str, Any], float, str]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                if kind == "act_proceed":
                    scored.append((action, 100.0, "推进进入下一幕"))
                else:
                    scored.append((action, 10.0, "执行幕间合法操作"))
            return self._finalize_action_decision(
                observation, scored, default_summary="推进至下一幕"
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="幕间决策异常，启用安全兜底"
            )

    def decide_other(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            legal_actions = observation.get("legalActions") or []
            if not legal_actions:
                return safe_fallback_decision(observation, reason="未知阶段无合法行动")

            grouped = group_actions(legal_actions)
            if "play_card" in grouped or "end_turn" in grouped:
                return self.decide_combat(observation)
            if "card_take" in grouped:
                return self.decide_card_reward(observation)
            if "reward_take" in grouped or "reward_skip" in grouped:
                return self.decide_reward(observation)
            if "map_go" in grouped:
                return self.decide_map(observation)
            if "shop_buy" in grouped or "shop_leave" in grouped:
                return self.decide_shop(observation)
            if "rest_choose" in grouped:
                return self.decide_rest(observation)
            if "event_choose" in grouped:
                return self.decide_event(observation)
            if "treasure_open" in grouped:
                return self.decide_treasure(observation)
            if "act_proceed" in grouped:
                return self.decide_act(observation)

            scored = [
                (act, 10.0 - idx * 0.1, "执行当前阶段合法行动")
                for idx, act in enumerate(legal_actions)
            ]
            return self._finalize_action_decision(
                observation, scored, default_summary="执行默认合法行动"
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="常规兜底决策异常，启用安全兜底"
            )

    # -----------------------------------------------------------------------
    # Selection screens (all 5 screen families)
    # -----------------------------------------------------------------------

    def _infer_selection_mode(self, scope: dict[str, Any]) -> str:
        raw_intent = str(classify_selection_intent(scope) or "").lower()
        prompt_low = _lower_text(scope.get("prompt"), scope.get("title"))
        screen = str(scope.get("screen") or "")

        if screen == "NChooseABundleSelectionScreen":
            return "bundle"
        if raw_intent in (
            "discard",
            "exhaust",
            "remove",
            "purge",
            "transform",
            "burn",
            "lose",
        ):
            return raw_intent
        if raw_intent in ("upgrade", "smith"):
            return "upgrade"
        if raw_intent in ("retain",):
            return "retain"
        if raw_intent in ("retrieve", "fetch", "seek", "exhume", "return"):
            return "retrieve"
        if raw_intent in ("duplicate", "copy", "add", "pick", "choose", "play", "keep"):
            return "pick"

        # Bilingual prompt fallback
        if any(k in prompt_low for k in _NEGATIVE_SELECT_KEYWORDS):
            if any(k in prompt_low for k in ("remove", "purge", "移除", "删除")):
                return "remove"
            if any(k in prompt_low for k in ("transform", "变化", "转化")):
                return "transform"
            return "discard"
        if any(k in prompt_low for k in _UPGRADE_SELECT_KEYWORDS):
            return "upgrade"
        if any(k in prompt_low for k in _RETAIN_SELECT_KEYWORDS):
            return "retain"
        if any(k in prompt_low for k in _RETRIEVE_SELECT_KEYWORDS):
            return "retrieve"
        return "pick"

    def _score_selection_candidate(
        self,
        cand: dict[str, Any],
        mode: str,
        ctx: GameContext,
        profile: _DeckProfile,
        incoming: int,
        unblocked: int,
    ) -> float:
        # Bundle screen: aggregate contained cards + text effects
        if mode == "bundle":
            cards = cand.get("cards") or cand.get("items") or cand.get("bundle") or []
            total = 0.0
            if isinstance(cards, list) and cards:
                for sub in cards:
                    if isinstance(sub, dict):
                        total += _evaluate_card_for_deck(
                            _analyze_card(sub), profile, ctx
                        )
            btext = _lower_text(
                cand.get("name"),
                cand.get("title"),
                cand.get("description"),
                cand.get("renderedDesc"),
            )
            eff = parse_effect_text(btext)
            total += (
                eff.obtain_relic * 32.0
                + eff.gold_gain * 0.2
                + eff.heal * 1.5
                + eff.upgrade_card * 18.0
                + eff.remove_card * 20.0
                - eff.curse_risk * 25.0
            )
            return total

        meta = _analyze_card(cand)
        f = meta.features
        energy = _safe_int(ctx.energy, 0)
        stars = _safe_int(ctx.stars, 0)

        # Negative intents: higher score = MORE eager to discard/exhaust/remove
        if mode in ("remove", "purge", "transform"):
            sc = _removal_priority_score(meta, profile)
            if mode == "transform" and f.is_curse_or_status:
                sc += 10.0
            return sc

        if mode in ("discard", "exhaust", "burn", "lose"):
            if f.is_curse_or_status:
                return 130.0
            if f.unplayable:
                return 95.0
            sc = 0.0
            # Cards we cannot afford right now are preferred discard targets
            if not f.is_x_cost and (f.energy_cost > energy or f.star_cost > stars):
                sc += 26.0
            if meta.is_basic_strike:
                sc += 34.0 if unblocked >= 8 else 24.0
            elif meta.is_basic_defend:
                sc += 38.0 if incoming == 0 else 16.0
            # Protect key Regent win-conditions & immediate survival
            if meta.is_sovereign_blade:
                sc -= 55.0
            if meta.is_forge:
                sc -= 34.0
            if meta.is_star_generator:
                sc -= 26.0
            if f.block > 0 and unblocked > 0:
                sc -= min(f.block, unblocked) * 2.4
            if f.total_damage > 0 and unblocked == 0:
                sc -= f.total_damage * 1.1
            if f.draw > 0 or f.energy_gain > 0:
                sc -= 24.0
            if f.retains:
                sc -= 14.0
            if mode == "exhaust" and meta.is_starter:
                sc += 20.0  # Exhausting Strikes/Defends improves deck cycle!
            return sc

        # Positive intents: higher score = BETTER to upgrade/retain/retrieve/pick
        if mode == "upgrade":
            return _upgrade_gain_score(meta, profile)

        if mode == "retain":
            if f.is_curse_or_status:
                return -90.0
            sc = 5.0
            if meta.is_sovereign_blade:
                sc += 42.0
            if meta.is_forge:
                sc += 22.0
            if f.block >= 6:
                sc += f.block * 1.6  # Great insurance for next turn
            if f.total_damage >= 10:
                sc += f.total_damage * 1.1
            if meta.is_star_generator or f.energy_gain > 0 or f.draw > 0:
                sc += 18.0
            if meta.is_starter:
                sc -= 18.0
            return sc

        if mode == "retrieve":
            if f.is_curse_or_status:
                return -100.0
            sc = _evaluate_card_for_deck(meta, profile, ctx, in_combat_pick=True)
            affordable = f.is_x_cost or (
                f.energy_cost <= energy and f.star_cost <= stars
            )
            if ctx.in_combat:
                if affordable:
                    sc += 18.0
                if unblocked > 0 and f.block > 0:
                    sc += min(f.block, unblocked) * 2.5
                if meta.is_sovereign_blade:
                    sc += 25.0
                if f.energy_gain > 0 or f.draw > 0:
                    sc += 14.0
            return sc

        # Default "pick" / NChooseACardSelectionScreen / duplicate / play
        sc = _evaluate_card_for_deck(meta, profile, ctx, in_combat_pick=ctx.in_combat)
        if ctx.in_combat:
            affordable = f.is_x_cost or (
                f.energy_cost <= energy and f.star_cost <= stars
            )
            if affordable:
                sc += 8.0
            if unblocked > 0 and f.block > 0:
                sc += min(f.block, unblocked) * 1.8
        return sc

    def decide_selection(
        self, observation: dict[str, Any], scope: dict[str, Any]
    ) -> AgentDecision:
        try:
            if not isinstance(scope, dict):
                return safe_fallback_decision(
                    observation, reason="选择界面范围缺失，启用安全兜底"
                )

            ctx = extract_context(observation)
            profile = _build_deck_profile(ctx)
            candidates = [
                c
                for c in (scope.get("candidates") or [])
                if isinstance(c, dict) and isinstance(c.get("index"), int)
            ]
            min_pick = max(0, _safe_int(scope.get("min"), 0))
            max_pick = _safe_int(scope.get("max"), len(candidates))
            if max_pick < min_pick:
                max_pick = min_pick
            allow_empty = bool(scope.get("allowEmpty", False))
            cancelable = bool(scope.get("cancelable", False))

            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=cancelable,
                    prefer_min=True,
                    summary="当前选择界面无候选项，安全退出",
                )

            mode = self._infer_selection_mode(scope)
            player = ctx.observation.get("player") or {}
            living = list(ctx.living_enemies)
            incoming = total_incoming_damage(living) if ctx.in_combat else 0
            unblocked = unblocked_damage(player, living) if ctx.in_combat else 0

            scored_cands: list[tuple[int, float, dict[str, Any]]] = []
            seen_indices: set[int] = set()
            for cand in candidates:
                idx = int(cand["index"])
                if idx in seen_indices:
                    continue
                seen_indices.add(idx)
                sc = _safe_float(
                    self._score_selection_candidate(
                        cand, mode, ctx, profile, incoming, unblocked
                    ),
                    0.0,
                )
                scored_cands.append((idx, sc, cand))

            scored_cands.sort(key=lambda item: (-item[1], item[0]))
            all_ranked = [idx for idx, _, _ in scored_cands]
            top_name = _card_display_name(scored_cands[0][2])

            mode_summary = {
                "remove": f"移除低价值/诅咒牌（首选{top_name}）精简牌库",
                "purge": f"净化低价值/诅咒牌（首选{top_name}）",
                "transform": f"转化基础冗余牌（首选{top_name}）博取更高上限",
                "discard": f"弃置当前最低收益手牌（首选{top_name}）",
                "exhaust": f"消耗冗余或负面牌（首选{top_name}）优化循环",
                "upgrade": f"升级高成长核心牌（首选{top_name}）",
                "retain": f"保留关键收益牌（首选{top_name}）备战下回合",
                "retrieve": f"从牌堆寻回当前最需要卡牌（首选{top_name}）",
                "bundle": f"综合收益评估选择最优奖励包（首选{top_name}）",
                "pick": f"按储君构筑协同选择最优卡牌（首选{top_name}）",
            }
            summary = mode_summary.get(mode, f"选择最优目标（{top_name}）")

            # Optional positive threshold for multi-pick or cancelable screens
            if mode in ("remove", "purge", "transform"):
                good_threshold = 28.0
            elif mode in ("discard", "exhaust", "burn", "lose"):
                good_threshold = 18.0
            elif mode == "upgrade":
                good_threshold = 5.0
            elif mode == "retain":
                good_threshold = 8.0
            else:
                good_threshold = 10.0

            good_indices = [idx for idx, sc, _ in scored_cands if sc >= good_threshold]

            # If selection is optional and nothing is worthwhile, cancel or pick empty
            if not good_indices:
                if min_pick == 0 and allow_empty:
                    return make_selection_decision(
                        scope,
                        all_ranked,
                        prefer_cancel=False,
                        prefer_min=True,
                        summary="当前无正收益目标，选择不选取任何卡牌",
                    )
                if cancelable and mode in (
                    "pick",
                    "remove",
                    "transform",
                    "upgrade",
                    "retain",
                ):
                    return make_selection_decision(
                        scope,
                        all_ranked,
                        prefer_cancel=True,
                        prefer_min=True,
                        summary="候选目标均无足够收益，取消本次选择",
                    )
                return make_selection_decision(
                    scope,
                    all_ranked,
                    prefer_cancel=False,
                    prefer_min=True,
                    summary=summary,
                )

            # Select exact beneficial count when min_pick < len(good) <= max_pick
            if min_pick < len(good_indices) <= max_pick:
                return make_selection_decision(
                    scope,
                    good_indices,
                    prefer_cancel=False,
                    prefer_min=False,
                    summary=summary,
                )
            if len(good_indices) > max_pick:
                return make_selection_decision(
                    scope,
                    all_ranked,
                    prefer_cancel=False,
                    prefer_min=False,
                    summary=summary,
                )
            return make_selection_decision(
                scope,
                all_ranked,
                prefer_cancel=False,
                prefer_min=True,
                summary=summary,
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="选择界面决策异常，启用安全兜底"
            )


def _build_bot(params: dict[str, Any] | None = None) -> Agent:
    return RegentA0Gemini4NeonBot()


ALGORITHMS = {
    "regent_a0_gemini_4_neon": (
        _build_bot,
        {
            "display_name": "储君A0 · Gemini-4-Neon",
            "family": "Regent-A0",
            "color": "#22d3ee",
            "version": "1.0.0",
            "description": (
                "面向储君(REGENT)进阶0的专用战术算法：能量与持久星辰双轨调度、"
                "利用神圣权利开局星辰抢节奏、按战局长度权衡锻造与君王之刃成长，"
                "并内置路径期望规划、选牌与全五类选择界面评估及防死循环状态机。"
            ),
        },
    ),
}
