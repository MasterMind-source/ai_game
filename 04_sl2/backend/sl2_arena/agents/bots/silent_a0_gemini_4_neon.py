"""Silent A0 arena bot: 猎手A0 · Gemini-4-Neon.

Character & Ascension Specialization:
- Character: SILENT, Ascension: 0 (70 Max HP, no innate post-combat healing).
- Starting Relic: RING_OF_THE_SNAKE (+2 cards drawn on turn 1 -> strong turn-1 setup).
- Combat Economy:
  - Play 0-cost utility/Weak (Neutralize) and energy/draw accelerators (Adrenaline) early.
  - Prioritize lethal on attacking enemies to save HP, then efficient Weak + Dexterity block.
  - Evaluate Poison lethal/Catalyst scaling, Shiv synergies (Accuracy/After Image), and
    discard payoffs (Reflex/Tactician/Eviscerate/Sneaky Strike) including Survivor hand timing.
- Out-of-Combat Economy:
  - Protect HP in routing (RestSite/Shop/Unknown when HP < 55%, controlled Elites when healthy).
  - Prioritize Strike/Curse removals, high-leverage upgrades (Neutralize, Footwork, Noxious
    Fumes, Catalyst, Well-Laid Plans, Adrenaline, Blade Dance), and disciplined deck size.
  - Use potions proactively to prevent heavy HP loss or swing Elite/Boss fights.
- Selection Screens:
  - Tailored ranking across NPlayerHand (discard/retain/exhaust), NCardGridSelectionScreen
    (upgrade/remove/transform/duplicate), NCombatPileCardSelectScreen,
    NChooseACardSelectionScreen, and NChooseABundleSelectionScreen.
"""

from __future__ import annotations

import math
from typing import Any

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    CardFeatures,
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
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# Silent A0 card knowledge & synergy tables
# ---------------------------------------------------------------------------

BASIC_STRIKES = frozenset({"STRIKE_SILENT", "STRIKE", "STRIKE_G"})
BASIC_DEFENDS = frozenset({"DEFEND_SILENT", "DEFEND", "DEFEND_G"})

POISON_CARDS = frozenset(
    {
        "DEADLY_POISON",
        "POISONED_STAB",
        "NOXIOUS_FUMES",
        "BOUNCING_FLASK",
        "CRIPPLING_CLOUD",
        "CRIPPLING_POISON",
        "CATALYST",
        "CORPSE_EXPLOSION",
        "ENVENOM",
        "BANE",
    }
)

SHIV_CARDS = frozenset(
    {
        "BLADE_DANCE",
        "CLOAK_AND_DAGGER",
        "INFINITE_BLADES",
        "STORM_OF_STEEL",
        "ACCURACY",
        "FINISHER",
        "SHIV",
    }
)

DISCARD_ENABLERS = frozenset(
    {
        "SURVIVOR",
        "ACROBATICS",
        "PREPARED",
        "DAGGER_THROW",
        "CALCULATED_GAMBLE",
        "TOOLS_OF_THE_TRADE",
        "CONCENTRATE",
        "STORM_OF_STEEL",
        "UNLOAD",
        "ALL_OUT_ATTACK",
    }
)

DISCARD_PAYOFFS = frozenset(
    {
        "REFLEX",
        "TACTICIAN",
        "EVISCERATE",
        "SNEAKY_STRIKE",
    }
)

SILENT_CARD_SCORES: dict[str, float] = {
    # S-tier Silent staples
    "ADRENALINE": 96.0,
    "WRAITH_FORM": 94.0,
    "FOOTWORK": 93.0,
    "AFTER_IMAGE": 92.0,
    "WELL_LAID_PLANS": 90.0,
    "MALAISE": 89.0,
    "CORPSE_EXPLOSION": 88.0,
    "ALCHEMIZE": 86.0,
    "PIERCING_WAIL": 85.0,
    "BACKFLIP": 84.0,
    "LEG_SWEEP": 84.0,
    "BLADE_DANCE": 83.0,
    "NOXIOUS_FUMES": 83.0,
    "GLASS_KNIFE": 82.0,
    "DASH": 82.0,
    "ACROBATICS": 81.0,
    "CALCULATED_GAMBLE": 81.0,
    # A-tier strong cards
    "DIE_DIE_DIE": 79.0,
    "PREDATOR": 78.0,
    "TERROR": 78.0,
    "CRIPPLING_CLOUD": 77.0,
    "CRIPPLING_POISON": 77.0,
    "BOUNCING_FLASK": 76.0,
    "BLUR": 76.0,
    "CLOAK_AND_DAGGER": 75.0,
    "DEADLY_POISON": 74.0,
    "CATALYST": 74.0,
    "DAGGER_SPRAY": 73.0,
    "DAGGER_THROW": 72.0,
    "BACKSTAB": 72.0,
    "EVISCERATE": 72.0,
    "SKEWER": 71.0,
    "ACCURACY": 71.0,
    "DODGE_AND_ROLL": 70.0,
    "POISONED_STAB": 70.0,
    "BURST": 70.0,
    "NIGHTMARE": 69.0,
    "PHANTASMAL_KILLER": 69.0,
    "A_THOUSAND_CUTS": 68.0,
    "THOUSAND_CUTS": 68.0,
    # B-tier solid/situational
    "SUCKER_PUNCH": 66.0,
    "SNEAKY_STRIKE": 66.0,
    "ALL_OUT_ATTACK": 66.0,
    "PREPARED": 65.0,
    "TOOLS_OF_THE_TRADE": 65.0,
    "ESCAPE_PLAN": 64.0,
    "DEFLECT": 63.0,
    "SLICE": 62.0,
    "FLYING_KNEE": 62.0,
    "QUICK_SLASH": 61.0,
    "FINISHER": 61.0,
    "FLECHETTES": 60.0,
    "ENVENOM": 60.0,
    "INFINITE_BLADES": 59.0,
    "REFLEX": 58.0,
    "TACTICIAN": 58.0,
    "BULLET_TIME": 58.0,
    "ENDLESS_AGONY": 57.0,
    "MASTERFUL_STAB": 57.0,
    "UNLOAD": 56.0,
    "BANE": 56.0,
    "CHOKE": 55.0,
    "EXPERTISE": 55.0,
    "CONCENTRATE": 54.0,
    "OUTMANEUVER": 53.0,
    "STORM_OF_STEEL": 52.0,
    # Lower-tier / situational
    "HEEL_HOOK": 48.0,
    "RIDDLE_WITH_HOLES": 47.0,
    "CALTROPS": 52.0,
    "DISTRACTION": 44.0,
    "DOPPELGANGER": 52.0,
    "GRAND_FINALE": 34.0,
    "SETUP": 40.0,
    "PHANTOM_BLADES": 55.0,
    # Colorless standouts
    "APOTHEOSIS": 95.0,
    "MASTER_OF_STRATEGY": 86.0,
    "FINESSE": 80.0,
    "FLASH_OF_STEEL": 76.0,
    "PANIC_BUTTON": 74.0,
    "DARK_SHACKLES": 78.0,
    # Starters
    "NEUTRALIZE": 68.0,
    "SURVIVOR": 62.0,
    "STRIKE_SILENT": 22.0,
    "DEFEND_SILENT": 30.0,
}

UPGRADE_PRIORITY: dict[str, float] = {
    "APOTHEOSIS": 100.0,
    "NEUTRALIZE": 92.0,
    "FOOTWORK": 91.0,
    "WELL_LAID_PLANS": 90.0,
    "NOXIOUS_FUMES": 89.0,
    "CATALYST": 88.0,
    "WRAITH_FORM": 87.0,
    "AFTER_IMAGE": 86.0,
    "MALAISE": 85.0,
    "BLADE_DANCE": 84.0,
    "ACCURACY": 83.0,
    "GLASS_KNIFE": 82.0,
    "DASH": 81.0,
    "LEG_SWEEP": 80.0,
    "BACKFLIP": 79.0,
    "PIERCING_WAIL": 78.0,
    "ACROBATICS": 78.0,
    "CALCULATED_GAMBLE": 78.0,
    "CLOAK_AND_DAGGER": 77.0,
    "PREPARED": 77.0,
    "DEADLY_POISON": 76.0,
    "BOUNCING_FLASK": 76.0,
    "CRIPPLING_CLOUD": 76.0,
    "CRIPPLING_POISON": 76.0,
    "TERROR": 75.0,
    "ADRENALINE": 75.0,
    "PREDATOR": 74.0,
    "SKEWER": 74.0,
    "DIE_DIE_DIE": 74.0,
    "DAGGER_SPRAY": 73.0,
    "EVISCERATE": 73.0,
    "BLUR": 72.0,
    "BURST": 72.0,
    "PHANTASMAL_KILLER": 72.0,
    "SURVIVOR": 66.0,
    "DAGGER_THROW": 64.0,
    "POISONED_STAB": 64.0,
    "DEFEND_SILENT": 34.0,
    "STRIKE_SILENT": 28.0,
}

PREMIUM_RELIC_KEYWORDS = (
    "KUNAI",
    "SHURIKEN",
    "ORNAMENTAL_FAN",
    "TOUGH_BANDAGES",
    "TINGSHA",
    "SNECKO_SKULL",
    "THE_SPECIMEN",
    "WRIST_BLADE",
    "PAPER_KRANE",
    "BAG_OF_PREPARATION",
    "GAMBLING_CHIP",
    "INCENSE_BURNER",
    "TORII",
    "TUNGSTEN_ROD",
    "ORICHALCUM",
    "ANCHOR",
    "HORN_CLEAT",
    "CAPTAINS_WHEEL",
    "ODDLY_SMOOTH_STONE",
    "VAJRA",
    "PEN_NIB",
    "PRESERVED_INSECT",
    "MEAT_ON_THE_BONE",
    "ETERNAL_FEATHER",
    "REGAL_PILLOW",
    "MEMBERSHIP_CARD",
    "COURIER",
    "MUMMIFIED_HAND",
    "DEAD_BRANCH",
    "TOXIC_EGG",
    "MOLTEN_EGG",
    "FROZEN_EGG",
)


# ---------------------------------------------------------------------------
# Pure helper utilities
# ---------------------------------------------------------------------------


def _norm_key(raw: Any) -> str:
    if not raw:
        return ""
    s = str(raw).strip().upper()
    for prefix in ("CARD.", "RELIC.", "POTION.", "POWER.", "ENEMY."):
        if s.startswith(prefix):
            s = s[len(prefix) :]
    s = s.rstrip("+").replace(" ", "_").replace("-", "_")
    return s


def _card_key(card: dict | None) -> str:
    if not isinstance(card, dict):
        return ""
    cid = card.get("id") or card.get("cardId") or card.get("name") or ""
    return _norm_key(cid)


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _power_amount(entity: dict | None, *keywords: str) -> int:
    if not isinstance(entity, dict):
        return 0
    powers = entity.get("powers") or []
    total = 0
    lowered = tuple(k.lower() for k in keywords)
    for p in powers:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or p.get("name") or "").lower()
        if any(k in pid for k in lowered):
            total += _safe_int(p.get("amount"), 1)
    return total


def _has_relic(ctx: GameContext, *keywords: str) -> bool:
    lowered = tuple(k.lower() for k in keywords)
    for r in ctx.relics:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or r.get("name") or "").lower()
        if any(k in rid for k in lowered):
            return True
    return False


def _is_curse_or_status(card: dict, feat: CardFeatures | None = None) -> bool:
    if feat is not None and feat.is_curse_or_status:
        return True
    ctype = str(card.get("type") or card.get("cardType") or "").lower()
    return ctype in ("curse", "status")


def _is_basic_strike(card: dict) -> bool:
    key = _card_key(card)
    return key in BASIC_STRIKES or (
        key.startswith("STRIKE") and "SNEAKY" not in key and "WILD" not in key
    )


def _is_basic_defend(card: dict) -> bool:
    key = _card_key(card)
    return key in BASIC_DEFENDS or key == "DEFEND"


def _is_upgraded(card: dict) -> bool:
    upg = card.get("upgrade")
    if isinstance(upg, bool):
        return upg
    if _safe_int(upg, 0) > 0:
        return True
    if card.get("upgraded"):
        return True
    name = str(card.get("name") or "")
    return name.endswith("+")


def _sanitize_score(score: float) -> float:
    try:
        val = float(score)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(val):
        return 0.0
    return round(val, 3)


def _analyze_deck(ctx: GameContext) -> dict[str, int]:
    deck = ctx.master_deck or ()
    stats = {
        "size": len(deck),
        "attacks": 0,
        "skills": 0,
        "powers": 0,
        "curses": 0,
        "strikes": 0,
        "defends": 0,
        "poison": 0,
        "shiv": 0,
        "discard_enablers": 0,
        "discard_payoffs": 0,
        "draw": 0,
        "block_cards": 0,
        "aoe": 0,
        "upgraded": 0,
        "upgradeable": 0,
    }
    for card in deck:
        if not isinstance(card, dict):
            continue
        key = _card_key(card)
        feat = parse_card_features(card)
        ctype = (
            feat.card_type or str(card.get("type") or card.get("cardType") or "")
        ).lower()
        if _is_curse_or_status(card, feat):
            stats["curses"] += 1
        elif ctype == "attack":
            stats["attacks"] += 1
        elif ctype == "skill":
            stats["skills"] += 1
        elif ctype == "power":
            stats["powers"] += 1

        if _is_basic_strike(card):
            stats["strikes"] += 1
        if _is_basic_defend(card):
            stats["defends"] += 1
        if key in POISON_CARDS or feat.apply_poison > 0:
            stats["poison"] += 1
        if key in SHIV_CARDS:
            stats["shiv"] += 1
        if key in DISCARD_ENABLERS:
            stats["discard_enablers"] += 1
        if key in DISCARD_PAYOFFS:
            stats["discard_payoffs"] += 1
        if feat.draw > 0:
            stats["draw"] += 1
        if feat.block > 0 or key in (
            "FOOTWORK",
            "AFTER_IMAGE",
            "WRAITH_FORM",
            "PIERCING_WAIL",
            "MALAISE",
        ):
            stats["block_cards"] += 1
        if feat.is_aoe or key in (
            "CORPSE_EXPLOSION",
            "CRIPPLING_CLOUD",
            "DIE_DIE_DIE",
            "DAGGER_SPRAY",
            "ALL_OUT_ATTACK",
        ):
            stats["aoe"] += 1
        if _is_upgraded(card):
            stats["upgraded"] += 1
        elif not _is_curse_or_status(card, feat):
            stats["upgradeable"] += 1
    return stats


# ---------------------------------------------------------------------------
# Main Bot Class
# ---------------------------------------------------------------------------


class SilentA0Gemini4NeonBot(BaseArenaBot):
    """Deterministic SILENT A0 bot optimized for HP preservation and scaling."""

    def __init__(self) -> None:
        super().__init__()
        self._seed: str = ""
        self._skipped_card_floors: set[tuple[int, int]] = set()
        self._shop_attempted: dict[tuple[Any, ...], int] = {}
        self._event_attempted: dict[tuple[Any, ...], int] = {}

    def on_run_start(self, seed: str) -> None:
        self._seed = str(seed or "")
        self._skipped_card_floors.clear()
        self._shop_attempted.clear()
        self._event_attempted.clear()

    # ------------------------------------------------------------------
    # Unified action scoring & contract enforcement
    # ------------------------------------------------------------------

    def _choose_scored(
        self,
        observation: dict,
        scored_pairs: list[tuple[dict, float]],
        summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        """Return choose_action with 3 distinct ranked legal actions (or all if < 3)."""
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="无合法动作")

        legal_by_id: dict[int, dict] = {}
        for act in legal_actions:
            if isinstance(act, dict) and "actionId" in act:
                aid = _safe_int(act.get("actionId"), -1)
                if aid >= 0:
                    legal_by_id[aid] = act

        if not legal_by_id:
            return safe_fallback_decision(observation, reason="合法动作缺失有效ID")

        best_score_by_id: dict[int, float] = {}
        for act, raw_score in scored_pairs:
            if not isinstance(act, dict) or "actionId" not in act:
                continue
            aid = _safe_int(act.get("actionId"), -1)
            if aid not in legal_by_id:
                continue
            s = _sanitize_score(raw_score)
            if aid not in best_score_by_id or s > best_score_by_id[aid]:
                best_score_by_id[aid] = s

        floor_score = (
            min(best_score_by_id.values()) - 10.0 if best_score_by_id else -100.0
        )
        for idx, aid in enumerate(sorted(legal_by_id.keys())):
            if aid not in best_score_by_id:
                best_score_by_id[aid] = _sanitize_score(floor_score - idx * 0.01)

        ranked: list[tuple[dict, float]] = [
            (legal_by_id[aid], score)
            for aid, score in sorted(
                best_score_by_id.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ]

        top_k = ranked[:3] if len(ranked) >= 3 else ranked
        chosen = top_k[0][0]
        return choose_action(
            chosen,
            summary=summary,
            thinking=thinking,
            scored=top_k,
        )

    # ------------------------------------------------------------------
    # Combat phase
    # ------------------------------------------------------------------

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="战斗中无合法动作")

        player = observation.get("player") or {}
        living = ctx.living_enemies
        hittable = ctx.hittable_enemies or living
        incoming = total_incoming_damage(living)
        unblocked = unblocked_damage(player, living)

        player_dex = _power_amount(player, "dexterity")
        player_str = _power_amount(player, "strength")
        player_weak = _power_amount(player, "weak")
        player_intangible = _power_amount(player, "intangible")
        player_blur = _power_amount(player, "blur", "barricade")
        has_calipers = _has_relic(ctx, "calipers")
        has_kunai = _has_relic(ctx, "kunai")
        has_shuriken = _has_relic(ctx, "shuriken")
        has_fan = _has_relic(ctx, "ornamental_fan", "fan")
        has_bandages = _has_relic(ctx, "tough_bandages")
        has_tingsha = _has_relic(ctx, "tingsha")
        has_wrist_blade = _has_relic(ctx, "wrist_blade")
        has_snecko_skull = _has_relic(ctx, "snecko_skull")

        is_elite_or_boss = str(ctx.room_type).lower() in ("elite", "boss") or any(
            effective_hp(e) >= 85 for e in living
        )

        # Inspect hand for sequencing cues
        hand_cards = list(ctx.hand or ())
        discard_fodder_count = 0
        other_playable_attacks = 0
        for hc in hand_cards:
            if not isinstance(hc, dict):
                continue
            hkey = _card_key(hc)
            hfeat = parse_card_features(hc)
            if _is_curse_or_status(hc, hfeat) or hkey in ("REFLEX", "TACTICIAN"):
                discard_fodder_count += 1
            if (
                (hfeat.card_type or "").lower() == "attack"
                and hkey != "FINISHER"
                and not hfeat.unplayable
                and hfeat.energy_cost <= ctx.energy
            ):
                other_playable_attacks += 1

        max_block_in_hand = 0
        for hc in hand_cards:
            if isinstance(hc, dict):
                hf = parse_card_features(hc)
                if hf.block > 0 and hf.energy_cost <= ctx.energy:
                    max_block_in_hand += max(0, hf.block + player_dex)

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}

        for act in legal_actions:
            kind = str(act.get("kind") or "")
            aid = _safe_int(act.get("actionId"), -1)

            if kind == "play_card":
                score, reason = self._score_combat_play_card(
                    ctx=ctx,
                    action=act,
                    living=living,
                    hittable=hittable,
                    incoming=incoming,
                    unblocked=unblocked,
                    player_dex=player_dex,
                    player_str=player_str,
                    player_weak=player_weak,
                    player_intangible=player_intangible,
                    player_blur=player_blur,
                    has_calipers=has_calipers,
                    has_kunai=has_kunai,
                    has_shuriken=has_shuriken,
                    has_fan=has_fan,
                    has_bandages=has_bandages,
                    has_tingsha=has_tingsha,
                    has_wrist_blade=has_wrist_blade,
                    has_snecko_skull=has_snecko_skull,
                    is_elite_or_boss=is_elite_or_boss,
                    discard_fodder_count=discard_fodder_count,
                    other_playable_attacks=other_playable_attacks,
                    hand_size=len(hand_cards),
                )
                scored.append((act, score))
                reason_by_id[aid] = reason

            elif kind == "use_potion":
                score, reason = self._score_combat_potion(
                    ctx=ctx,
                    action=act,
                    living=living,
                    unblocked=unblocked,
                    max_block_in_hand=max_block_in_hand,
                    is_elite_or_boss=is_elite_or_boss,
                )
                scored.append((act, score))
                reason_by_id[aid] = reason

            elif kind == "end_turn":
                scored.append((act, 0.0))
                reason_by_id[aid] = "结束回合，保留药水与手牌资源"

            elif kind == "drop_potion":
                scored.append((act, -200.0))
                reason_by_id[aid] = "丢弃药水（尽量避免）"

            else:
                scored.append((act, -50.0))
                reason_by_id[aid] = f"执行动作 {kind}"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        summary = reason_by_id.get(best_id, "执行战斗最优动作")
        return self._choose_scored(observation, scored, summary=summary)

    def _estimate_damage(
        self,
        feat: CardFeatures,
        target: dict | None,
        player_str: int,
        player_weak: int,
        has_wrist_blade: bool,
    ) -> int:
        if feat.damage <= 0 and feat.total_damage <= 0:
            return 0
        hits = max(1, feat.hits)
        base_per_hit = (
            feat.damage if feat.damage > 0 else max(1, feat.total_damage // hits)
        )
        dmg = base_per_hit + player_str
        if has_wrist_blade and feat.energy_cost == 0:
            dmg += 4
        if player_weak > 0:
            dmg = int(dmg * 0.75)
        if target is not None:
            if _power_amount(target, "vulnerable") > 0:
                dmg = int(dmg * 1.5)
            if _power_amount(target, "intangible") > 0:
                dmg = min(dmg, 1)
        return max(0, dmg) * hits

    def _score_combat_play_card(
        self,
        *,
        ctx: GameContext,
        action: dict,
        living: tuple[dict, ...],
        hittable: tuple[dict, ...],
        incoming: int,
        unblocked: int,
        player_dex: int,
        player_str: int,
        player_weak: int,
        player_intangible: int,
        player_blur: int,
        has_calipers: bool,
        has_kunai: bool,
        has_shuriken: bool,
        has_fan: bool,
        has_bandages: bool,
        has_tingsha: bool,
        has_wrist_blade: bool,
        has_snecko_skull: bool,
        is_elite_or_boss: bool,
        discard_fodder_count: int,
        other_playable_attacks: int,
        hand_size: int,
    ) -> tuple[float, str]:
        card = card_for_action(ctx, action)
        feat = parse_card_features(card)
        key = _card_key(card)
        name = str(card.get("name") or key or "卡牌")
        target = target_enemy_for_action(ctx, action)
        ctype = (
            feat.card_type or str(card.get("type") or card.get("cardType") or "")
        ).lower()

        if _is_curse_or_status(card, feat):
            if feat.exhausts and "BURN" not in key and "DECAY" not in key:
                return 2.0, f"消耗状态牌 {name}"
            return -60.0, f"避免打出负面牌 {name}"

        score = 4.0
        reasons: list[str] = []

        # 1. Energy & draw accelerators (Adrenaline, Acrobatics, Backflip, Escape Plan)
        if feat.energy_gain > 0:
            score += 38.0 * feat.energy_gain
            if feat.energy_cost == 0:
                score += 45.0
            reasons.append("获取能量")

        if feat.draw > 0:
            draw_val = 14.0 * feat.draw
            if ctx.energy - max(0, feat.energy_cost) >= 1 or feat.energy_cost == 0:
                draw_val += 8.0
            score += draw_val
            reasons.append("过牌")

        # 2. Special high-impact Silent cards
        if key == "ADRENALINE":
            return 145.0, "优先打出肾上腺素获取能量与过牌"

        if key == "APOTHEOSIS":
            return 135.0, "优先打出神化升级全牌组"

        if key == "CATALYST":
            t_poison = _power_amount(target, "poison") if target is not None else 0
            if t_poison <= 0:
                return -85.0, "目标无中毒，保留催化剂"
            mult = 3 if _is_upgraded(card) else 2
            new_poison = t_poison * mult
            t_hp = effective_hp(target) if target is not None else 999
            score += 32.0 + t_poison * (4.5 if mult == 3 else 3.0)
            if new_poison >= t_hp:
                score += 90.0
                reasons.append("催化剂毒杀目标")
            else:
                reasons.append(f"催化剂翻倍中毒至{new_poison}")

        if key == "WRAITH_FORM":
            if unblocked >= ctx.hp:
                score += 130.0
                reasons.append("幽魂形态规避致命伤害")
            elif unblocked >= 16:
                score += 82.0
                reasons.append("幽魂形态抵御高额伤害")
            elif incoming >= 12 and ctx.turn >= 2:
                score += 55.0
                reasons.append("幽魂形态稳固防御")
            elif incoming == 0 and is_elite_or_boss and ctx.turn == 1:
                score -= 22.0
                reasons.append("暂缓幽魂形态")
            else:
                score += 30.0

        if key in ("PIERCING_WAIL", "DARK_SHACKLES"):
            str_down = 8 if (_is_upgraded(card) and key == "PIERCING_WAIL") else 6
            if key == "DARK_SHACKLES":
                str_down = 15 if _is_upgraded(card) else 9
            saved = 0
            affected = (
                living if key == "PIERCING_WAIL" else ((target,) if target else ())
            )
            for e in affected:
                e_dmg = enemy_incoming_damage(e)
                if e_dmg > 0:
                    hits = max(1, enemy_attack_hits(e))
                    per_hit = e_dmg // hits
                    saved += min(per_hit, str_down) * hits
            if saved > 0:
                eff_saved = min(saved, unblocked)
                score += eff_saved * 4.2 + 12.0
                if unblocked >= ctx.hp and unblocked - eff_saved < ctx.hp:
                    score += 80.0
                reasons.append(f"降攻减少{eff_saved}点伤害")
            else:
                return -35.0, f"敌人未攻击，保留 {name}"

        if key == "MALAISE":
            if ctx.energy <= 0:
                return -40.0, "能量不足，保留萎靡"
            if target is not None:
                e_dmg = enemy_incoming_damage(target)
                hits = max(1, enemy_attack_hits(target))
                x_val = ctx.energy + (1 if _is_upgraded(card) else 0)
                if e_dmg > 0:
                    score += min(e_dmg, x_val * hits) * 3.8 + x_val * 12.0
                elif is_elite_or_boss:
                    score += x_val * 18.0
                reasons.append("萎靡大幅削弱敌方攻击")

        # 3. Powers & scaling setup
        if ctype == "power":
            power_val = 46.0
            if key in ("FOOTWORK", "AFTER_IMAGE", "NOXIOUS_FUMES", "WELL_LAID_PLANS"):
                power_val = 68.0
            elif key in (
                "ACCURACY",
                "A_THOUSAND_CUTS",
                "THOUSAND_CUTS",
                "TOOLS_OF_THE_TRADE",
                "ENVENOM",
            ):
                power_val = 54.0
            if is_elite_or_boss:
                power_val += 14.0
            if ctx.turn <= 2:
                power_val += 10.0
            if unblocked >= ctx.hp:
                power_val -= 55.0
            score += power_val
            reasons.append("尽早展开能力成长")

        # 4. Block & defense valuation
        if feat.block > 0:
            est_block = max(0, feat.block + player_dex)
            eff_unblocked = (
                min(unblocked, len(living)) if player_intangible > 0 else unblocked
            )
            useful_block = min(est_block, eff_unblocked)
            over_block = max(0, est_block - useful_block)

            block_mult = 3.5
            if ctx.hp_ratio < 0.55:
                block_mult = 4.4
            if unblocked >= ctx.hp:
                block_mult = 6.2

            score += useful_block * block_mult
            if over_block > 0:
                if player_blur > 0 or key == "BLUR" or has_calipers:
                    score += over_block * 1.4
                elif key == "DODGE_AND_ROLL":
                    score += est_block * 1.5
                else:
                    if (
                        useful_block == 0
                        and feat.damage <= 0
                        and feat.draw <= 0
                        and feat.apply_weak <= 0
                        and feat.apply_poison <= 0
                        and key
                        not in (
                            "CLOAK_AND_DAGGER",
                            "BLUR",
                            "DODGE_AND_ROLL",
                            "LEG_SWEEP",
                        )
                        and not (feat.energy_cost == 0 and (has_fan or has_kunai))
                    ):
                        return -18.0, f"无待格挡伤害，保留 {name}"
            if useful_block > 0:
                reasons.append(f"格挡{useful_block}点伤害")

        # 5. Weak application
        if feat.apply_weak > 0:
            weak_targets = (
                hittable if feat.is_aoe else ((target,) if target is not None else ())
            )
            weak_bonus = 0.0
            for e in weak_targets:
                e_dmg = enemy_incoming_damage(e)
                e_weak = _power_amount(e, "weak")
                e_art = _power_amount(e, "artifact")
                if e_art > 0 and feat.energy_cost == 0:
                    weak_bonus += 14.0
                elif e_dmg > 0 and e_weak == 0:
                    saved = max(1, int(e_dmg * 0.25))
                    weak_bonus += saved * 3.8 + 14.0
                elif e_dmg > 0 and e_weak == 1:
                    weak_bonus += 5.0
            if weak_bonus > 0:
                score += weak_bonus
                reasons.append("施加虚弱减伤")

        # 6. Vulnerable / Terror
        if feat.apply_vulnerable > 0 or key == "TERROR":
            if target is not None:
                t_vuln = _power_amount(target, "vulnerable")
                if t_vuln == 0:
                    t_hp = effective_hp(target)
                    score += min(45.0, 16.0 + t_hp * 0.35)
                    if other_playable_attacks > 0:
                        score += 18.0
                    reasons.append("施加易伤放大输出")
                elif key == "TERROR":
                    score -= 20.0

        # 7. Poison application
        if feat.apply_poison > 0 or key in (
            "BOUNCING_FLASK",
            "CRIPPLING_CLOUD",
            "CRIPPLING_POISON",
            "CORPSE_EXPLOSION",
        ):
            poison_amt = feat.apply_poison + (
                1 if has_snecko_skull and feat.apply_poison > 0 else 0
            )
            if key == "BOUNCING_FLASK":
                poison_amt = max(poison_amt, 12 if _is_upgraded(card) else 9)
            elif key in ("CRIPPLING_CLOUD", "CRIPPLING_POISON"):
                poison_amt = max(poison_amt, 7 if _is_upgraded(card) else 4)
            elif key == "CORPSE_EXPLOSION":
                poison_amt = max(poison_amt, 9 if _is_upgraded(card) else 6)

            if feat.is_aoe or key in (
                "BOUNCING_FLASK",
                "CRIPPLING_CLOUD",
                "CRIPPLING_POISON",
            ):
                score += poison_amt * 3.0 * min(3, len(hittable))
                reasons.append("群体叠毒")
            elif target is not None:
                t_hp = effective_hp(target)
                cur_p = _power_amount(target, "poison")
                score += poison_amt * (3.6 if t_hp >= 35 else 2.2)
                if cur_p + poison_amt >= t_hp and cur_p < t_hp:
                    score += 40.0
                    reasons.append("叠毒达成斩杀")
                else:
                    reasons.append(f"施加{poison_amt}层中毒")
            if key == "CORPSE_EXPLOSION" and len(living) >= 2:
                score += 28.0
                reasons.append("尸爆群伤")

        # 8. Direct damage & lethal checks
        if feat.damage > 0 or feat.total_damage > 0:
            if feat.is_aoe:
                total_dmg = 0
                kills = 0
                saved_from_kills = 0
                for e in hittable:
                    d = self._estimate_damage(
                        feat, e, player_str, player_weak, has_wrist_blade
                    )
                    ehp = effective_hp(e)
                    total_dmg += min(d, ehp)
                    if d >= ehp and ehp > 0:
                        kills += 1
                        saved_from_kills += enemy_incoming_damage(e)
                score += total_dmg * 1.65
                if kills > 0:
                    score += kills * 44.0 + saved_from_kills * 3.4
                    reasons.append(f"群攻击杀{kills}个敌人")
                elif total_dmg > 0:
                    reasons.append(f"群体输出{total_dmg}")
            elif target is not None:
                d = self._estimate_damage(
                    feat, target, player_str, player_weak, has_wrist_blade
                )
                ehp = effective_hp(target)
                e_dmg = enemy_incoming_damage(target)
                thorns = _power_amount(target, "thorns", "sharp hide")
                if thorns > 0 and d < ehp:
                    score -= thorns * max(1, feat.hits) * 3.5

                eff_dmg = min(d, ehp)
                score += eff_dmg * 1.55
                if e_dmg > 0:
                    score += min(16.0, e_dmg * 0.6)
                if ehp > 0 and d >= ehp:
                    kill_bonus = 46.0 + e_dmg * 3.5
                    kill_bonus -= max(0, feat.energy_cost) * 3.0
                    score += kill_bonus
                    reasons.append(
                        f"击杀目标免受{e_dmg}伤害" if e_dmg > 0 else "直接击杀目标"
                    )
                elif eff_dmg > 0:
                    reasons.append(f"输出{eff_dmg}伤害")

                if key == "BANE" and _power_amount(target, "poison") > 0:
                    score += 18.0

        # 9. Shiv generation & relic synergies
        if key in ("BLADE_DANCE", "CLOAK_AND_DAGGER"):
            shiv_count = (
                (4 if _is_upgraded(card) else 3)
                if key == "BLADE_DANCE"
                else (2 if _is_upgraded(card) else 1)
            )
            space = max(0, 10 - (hand_size - 1))
            usable_shivs = min(shiv_count, space)
            shiv_val = (
                7.5
                + (3.0 if has_kunai or has_shuriken or has_fan else 0.0)
                + (4.0 if has_wrist_blade else 0.0)
            )
            score += usable_shivs * shiv_val
            reasons.append(f"生成{usable_shivs}张小刀")

        if ctype == "attack" and (has_kunai or has_shuriken or has_fan):
            score += 4.5

        # 10. Sequencing adjustments
        if feat.energy_cost == 0:
            score += 10.0
            if key == "NEUTRALIZE":
                score += 14.0

        if key == "FINISHER" and other_playable_attacks > 0:
            score -= 28.0

        if key == "SURVIVOR":
            if discard_fodder_count > 0 or has_bandages or has_tingsha:
                score += 12.0
            elif hand_size <= 2 and ctx.energy >= 2:
                score -= 10.0

        if (
            key in ("CALCULATED_GAMBLE", "STORM_OF_STEEL")
            and hand_size >= 4
            and ctx.energy >= 2
        ):
            score -= 12.0

        if feat.energy_cost >= 2 and not feat.is_x_cost:
            score -= feat.energy_cost * 1.5

        reason_text = f"打出 {name}" + (
            f"（{'，'.join(reasons[:2])}）" if reasons else ""
        )
        return score, reason_text

    def _score_combat_potion(
        self,
        *,
        ctx: GameContext,
        action: dict,
        living: tuple[dict, ...],
        unblocked: int,
        max_block_in_hand: int,
        is_elite_or_boss: bool,
    ) -> tuple[float, str]:
        params = action.get("params") or {}
        pid = _norm_key(
            params.get("potionId") or params.get("id") or params.get("name")
        )
        desc = str(params.get("renderedDesc") or params.get("description") or "")
        eff = parse_effect_text(desc)
        target = target_enemy_for_action(ctx, action)
        slots_full = not bool(ctx.open_potion_slots)

        if eff.max_hp_gain > 0 or "FRUIT_JUICE" in pid:
            return 115.0, "立即饮用提升生命上限药水"

        if eff.heal > 0 or "REGEN" in pid or "BLOOD" in pid:
            if ctx.hp_ratio < 0.55 or (is_elite_or_boss and ctx.hp_ratio < 0.72):
                return 88.0, "血量偏低，使用回复药水稳住血线"
            return -30.0, "血量健康，保留回复药水"

        if unblocked >= ctx.hp and max_block_in_hand < unblocked:
            return 140.0, "面临致命伤害，紧急使用药水保命"

        expected_leak = max(0, unblocked - max_block_in_hand)
        if expected_leak >= 16:
            return 72.0, f"预计失血{expected_leak}点，使用药水止损"

        if is_elite_or_boss and ctx.turn <= 2:
            if any(
                k in pid
                for k in (
                    "DEXTERITY",
                    "CULTIST",
                    "STRENGTH",
                    "GHOST",
                    "DUPLICATION",
                    "ANCIENT",
                    "SPEED",
                    "FLEX",
                )
            ):
                return 68.0, "精英/首领战尽早使用增益药水"
            if eff.damage > 0 or eff.block > 0 or eff.energy_gain > 0 or eff.draw > 0:
                return 42.0, "精英/首领战使用战斗药水抢节奏"

        if slots_full:
            if expected_leak >= 10:
                return 38.0, "药水槽已满，使用药水减少失血"
            if (
                target is not None
                and eff.damage > 0
                and eff.damage >= effective_hp(target)
            ):
                return 45.0, "药水槽已满，用药水收割敌人"

        return -35.0, "保留药水应对精英或首领战"

    # ------------------------------------------------------------------
    # Card reward phase (with anti-loop skip tracking)
    # ------------------------------------------------------------------

    def _score_card_addition(
        self, card: dict, ctx: GameContext, deck: dict[str, int]
    ) -> float:
        key = _card_key(card)
        feat = parse_card_features(card)
        if _is_curse_or_status(card, feat):
            return -100.0

        base = SILENT_CARD_SCORES.get(key)
        if base is None:
            base = 48.0
            if feat.damage > 0:
                base += min(18.0, feat.total_damage * 1.1)
            if feat.block > 0:
                base += min(18.0, feat.block * 1.3)
            if feat.draw > 0:
                base += feat.draw * 8.0
            if feat.energy_gain > 0:
                base += feat.energy_gain * 14.0
            if feat.apply_poison > 0:
                base += feat.apply_poison * 3.0
            if feat.apply_weak > 0:
                base += feat.apply_weak * 5.0
            if feat.gain_dexterity > 0:
                base += feat.gain_dexterity * 18.0
            if feat.is_aoe:
                base += 8.0
            if (feat.rarity or "").lower() == "rare":
                base += 6.0
            elif (feat.rarity or "").lower() == "uncommon":
                base += 3.0

        score = base
        if _is_upgraded(card):
            score += 9.0

        if ctx.act_index == 0 and ctx.total_floor <= 10:
            if (feat.card_type or "").lower() == "attack" and feat.total_damage >= 9:
                score += 10.0
            if key in (
                "DASH",
                "GLASS_KNIFE",
                "PREDATOR",
                "BLADE_DANCE",
                "DAGGER_SPRAY",
                "BACKSTAB",
                "DIE_DIE_DIE",
            ):
                score += 8.0
            if key == "CATALYST" and deck["poison"] == 0:
                score -= 22.0

        if key == "CATALYST":
            score += min(28.0, deck["poison"] * 9.0) if deck["poison"] >= 1 else -24.0
        elif key in POISON_CARDS and deck["poison"] >= 2:
            score += 8.0

        if key == "ACCURACY":
            score += min(26.0, deck["shiv"] * 10.0) if deck["shiv"] >= 1 else -22.0
        elif key in SHIV_CARDS and deck["shiv"] >= 2:
            score += 7.0
            if _has_relic(ctx, "kunai", "shuriken", "ornamental_fan", "wrist_blade"):
                score += 10.0

        if key in DISCARD_PAYOFFS:
            score += (
                min(22.0, deck["discard_enablers"] * 6.0)
                if deck["discard_enablers"] >= 2
                else -14.0
            )
        elif key in DISCARD_ENABLERS and deck["discard_payoffs"] >= 1:
            score += 8.0

        if (
            ctx.act_index >= 1
            and deck["aoe"] == 0
            and (
                feat.is_aoe
                or key
                in (
                    "CORPSE_EXPLOSION",
                    "CRIPPLING_CLOUD",
                    "DIE_DIE_DIE",
                    "DAGGER_SPRAY",
                )
            )
        ):
            score += 12.0

        if deck["block_cards"] < 5 and (
            feat.block >= 7
            or key
            in ("FOOTWORK", "AFTER_IMAGE", "LEG_SWEEP", "BACKFLIP", "PIERCING_WAIL")
        ):
            score += 9.0

        if deck["size"] >= 26:
            score -= (deck["size"] - 25) * 2.2
        elif deck["size"] >= 20 and score < 68.0:
            score -= 6.0

        if key in (
            "WELL_LAID_PLANS",
            "INFINITE_BLADES",
            "TOOLS_OF_THE_TRADE",
            "ENVENOM",
            "CALTROPS",
        ):
            copies = sum(1 for c in ctx.master_deck if _card_key(c) == key)
            if copies >= 1:
                score -= 26.0 * copies

        return score

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="选牌界面无合法动作")

        deck = _analyze_deck(ctx)
        skip_threshold = 54.0 + max(0, deck["size"] - 16) * 1.4
        if ctx.act_index == 0 and ctx.total_floor <= 6:
            skip_threshold = 46.0

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}
        skip_action_ids: set[int] = set()

        for act in legal_actions:
            kind = str(act.get("kind") or "")
            aid = _safe_int(act.get("actionId"), -1)
            if kind == "card_take":
                card = card_for_action(ctx, act)
                cname = str(card.get("name") or _card_key(card) or "卡牌")
                s = self._score_card_addition(card, ctx, deck)
                scored.append((act, s))
                reason_by_id[aid] = f"选择卡牌 {cname}（契合猎手牌组）"
            elif kind == "card_alternative":
                alt = classify_card_alternative(act)
                if alt == "bowl":
                    scored.append((act, skip_threshold + 8.0))
                    reason_by_id[aid] = "选择颂钵提升最大生命"
                    skip_action_ids.add(aid)
                else:
                    scored.append((act, skip_threshold))
                    reason_by_id[aid] = "跳过选牌，避免稀释牌库"
                    skip_action_ids.add(aid)
            else:
                scored.append((act, -10.0))
                reason_by_id[aid] = f"执行选牌动作 {kind}"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        if best_id in skip_action_ids:
            self._skipped_card_floors.add((ctx.act_index, ctx.total_floor))

        return self._choose_scored(
            observation, scored, summary=reason_by_id.get(best_id, "完成选牌决策")
        )

    # ------------------------------------------------------------------
    # Reward phase (anti-loop aware)
    # ------------------------------------------------------------------

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="奖励界面无合法动作")

        floor_key = (ctx.act_index, ctx.total_floor)
        skipped_card_here = floor_key in self._skipped_card_floors
        has_potion_slot = bool(ctx.open_potion_slots)

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}

        for act in legal_actions:
            kind = str(act.get("kind") or "")
            aid = _safe_int(act.get("actionId"), -1)
            cat = classify_reward_action(act)
            params = act.get("params") or {}
            rtype = str(params.get("type") or "").lower()

            if kind == "reward_skip" or cat == "skip":
                scored.append((act, 0.0))
                reason_by_id[aid] = "离开奖励界面继续前进"
            elif kind == "reward_take":
                if "gold" in rtype or cat == "gold":
                    scored.append((act, 110.0))
                    reason_by_id[aid] = "拾取金币奖励"
                elif "relic" in rtype or cat == "relic":
                    scored.append((act, 120.0))
                    reason_by_id[aid] = "拾取遗物奖励"
                elif "potion" in rtype or cat == "potion":
                    if has_potion_slot:
                        scored.append((act, 85.0))
                        reason_by_id[aid] = "拾取药水补充消耗品"
                    else:
                        scored.append((act, -35.0))
                        reason_by_id[aid] = "药水槽已满，跳过药水"
                elif "card" in rtype or cat == "card":
                    if skipped_card_here:
                        scored.append((act, -60.0))
                        reason_by_id[aid] = "本层已跳过选牌，避免重复打开"
                    else:
                        scored.append((act, 70.0))
                        reason_by_id[aid] = "查看卡牌奖励"
                elif "key" in rtype:
                    scored.append((act, 55.0))
                    reason_by_id[aid] = "拾取钥匙奖励"
                else:
                    scored.append((act, 45.0))
                    reason_by_id[aid] = "拾取战利品奖励"
            else:
                scored.append((act, -20.0))
                reason_by_id[aid] = f"执行奖励动作 {kind}"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        return self._choose_scored(
            observation, scored, summary=reason_by_id.get(best_id, "处理战利品奖励")
        )

    # ------------------------------------------------------------------
    # Map routing phase
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="地图界面无合法动作")

        graph = MapGraph.from_observation(observation)
        deck = _analyze_deck(ctx)
        hp_ratio = ctx.hp_ratio

        deck_ready_for_elite = (
            ctx.act_index == 0 and ctx.total_floor >= 5 and deck["attacks"] >= 7
        ) or (ctx.act_index >= 1 and deck["size"] >= 16)

        weights: dict[str, float] = {
            "Monster": 6.0,
            "Elite": 11.0
            if (hp_ratio >= 0.72 and deck_ready_for_elite)
            else (-14.0 if hp_ratio < 0.55 else 2.0),
            "RestSite": 15.0 if hp_ratio < 0.62 else 9.0,
            "Shop": 14.0 if ctx.gold >= 200 else (8.0 if ctx.gold >= 130 else 3.0),
            "Treasure": 12.0,
            "Unknown": 7.5 if hp_ratio < 0.65 else 6.5,
            "Boss": 10.0,
            "SecondBoss": 10.0,
        }

        if ctx.act_index == 0 and ctx.total_floor <= 3:
            weights["Monster"] = 11.0
            weights["Elite"] = -10.0

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}

        for act in legal_actions:
            aid = _safe_int(act.get("actionId"), -1)
            params = act.get("params") or {}
            col = _safe_int(params.get("col"), -1)
            row = _safe_int(params.get("row"), -1)
            ntype = str(params.get("type") or "Unknown")

            immediate = weights.get(ntype, 5.0)
            path_score = (
                graph.best_path_score(col, row, weights)
                if col >= 0 and row >= 0
                else 0.0
            )
            total_score = immediate * 1.35 + path_score * 0.65

            if hp_ratio < 0.55 and col >= 0 and row >= 0:
                dist_rest = graph.distance_to_next(col, row, "RestSite")
                if dist_rest is not None:
                    total_score += max(0.0, 10.0 - dist_rest * 2.5)
                if ntype == "Elite":
                    total_score -= 18.0

            if ntype == "Shop" and ctx.gold < 95:
                total_score -= 6.0

            scored.append((act, total_score))
            reason_by_id[aid] = f"前往 {ntype}（综合路线收益最优，兼顾血线与成长）"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        return self._choose_scored(
            observation, scored, summary=reason_by_id.get(best_id, "选择最优地图路线")
        )

    # ------------------------------------------------------------------
    # Shop phase (with anti-loop guard)
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="商店界面无合法动作")

        deck = _analyze_deck(ctx)
        state_key = (
            ctx.act_index,
            ctx.total_floor,
            ctx.gold,
            len(ctx.master_deck),
            len(ctx.relics),
            len(ctx.open_potion_slots),
        )

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}

        for act in legal_actions:
            aid = _safe_int(act.get("actionId"), -1)
            cat = classify_shop_action(act)
            handle = str(act.get("handle") or f"id:{aid}")
            params = act.get("params") or {}
            cost = _safe_int(params.get("cost"), 0)

            if cat == "leave" or act.get("kind") == "shop_leave":
                scored.append((act, 0.0))
                reason_by_id[aid] = "离开商店保留金币"
                continue

            if self._shop_attempted.get((state_key, handle), 0) >= 1:
                scored.append((act, -200.0))
                reason_by_id[aid] = "已尝试该商店选项，避免循环"
                continue

            if cost > ctx.gold:
                scored.append((act, -150.0))
                reason_by_id[aid] = "金币不足"
                continue

            entry_type = str(params.get("entryType") or cat).lower()
            if entry_type == "card_removal" or cat == "card_removal":
                if deck["curses"] > 0:
                    s = 95.0 - cost * 0.15
                    reason = "移除诅咒净化牌组"
                elif deck["strikes"] >= 2:
                    s = 72.0 - cost * 0.2
                    reason = "移除基础打击精简牌库"
                elif deck["defends"] >= 4:
                    s = 45.0 - cost * 0.2
                    reason = "移除基础防御精简牌库"
                else:
                    s = -10.0
                    reason = "暂无需删牌"
                scored.append((act, s))
                reason_by_id[aid] = reason

            elif entry_type == "relic" or cat == "relic":
                rkey = _norm_key(params.get("id") or params.get("name"))
                rname = str(params.get("name") or rkey or "遗物")
                base_val = (
                    92.0 if any(k in rkey for k in PREMIUM_RELIC_KEYWORDS) else 58.0
                )
                s = base_val - cost * 0.22
                scored.append((act, s))
                reason_by_id[aid] = f"购买遗物 {rname}"

            elif entry_type == "card" or cat == "card":
                card = card_for_action(ctx, act)
                cname = str(card.get("name") or _card_key(card) or "卡牌")
                cval = self._score_card_addition(card, ctx, deck)
                s = (cval - 62.0) * 1.4 - cost * 0.18
                scored.append((act, s))
                reason_by_id[aid] = f"购买核心卡牌 {cname}"

            elif entry_type == "potion" or cat == "potion":
                if bool(ctx.open_potion_slots) and cost <= 85:
                    s = 28.0 - cost * 0.25 + (15.0 if ctx.hp_ratio < 0.65 else 0.0)
                    scored.append((act, s))
                    reason_by_id[aid] = "购买药水增强容错"
                else:
                    scored.append((act, -25.0))
                    reason_by_id[aid] = "药水槽已满或性价比不足"

            else:
                scored.append((act, -15.0))
                reason_by_id[aid] = "跳过其他商店条目"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        if best_act.get("kind") == "shop_buy":
            bhandle = str(best_act.get("handle") or f"id:{best_id}")
            self._shop_attempted[(state_key, bhandle)] = (
                self._shop_attempted.get((state_key, bhandle), 0) + 1
            )

        return self._choose_scored(
            observation, scored, summary=reason_by_id.get(best_id, "完成商店决策")
        )

    # ------------------------------------------------------------------
    # Rest site phase
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="篝火界面无合法动作")

        deck = _analyze_deck(ctx)
        hp_ratio = ctx.hp_ratio
        near_boss = False
        if ctx.map_data:
            graph = MapGraph.from_observation(observation)
            if graph.current_coord is not None:
                c, r = graph.current_coord
                db = graph.distance_to_next(c, r, "Boss")
                if db is not None and db <= 2:
                    near_boss = True

        need_heal = hp_ratio < 0.56 or (near_boss and hp_ratio < 0.72)

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}

        for act in legal_actions:
            aid = _safe_int(act.get("actionId"), -1)
            cat = classify_rest_action(act)

            if cat in ("rest", "heal"):
                if need_heal:
                    s = 95.0 + (1.0 - hp_ratio) * 40.0
                    reason = "血量偏低，优先休息回复生命"
                elif hp_ratio < 0.78:
                    s = 48.0
                    reason = "适度回复生命"
                else:
                    s = 12.0
                    reason = "血量充足，休息收益较低"
                scored.append((act, s))
                reason_by_id[aid] = reason

            elif cat in ("smith", "upgrade"):
                if deck["upgradeable"] > 0:
                    s = 82.0 if not need_heal else 45.0
                    reason = "血线安全，锻造升级核心卡牌"
                else:
                    s = -20.0
                    reason = "无可升级卡牌"
                scored.append((act, s))
                reason_by_id[aid] = reason

            elif cat == "dig":
                scored.append((act, 78.0 if not need_heal else 40.0))
                reason_by_id[aid] = "挖掘获取遗物"

            elif cat == "lift":
                scored.append((act, 72.0 if not need_heal else 35.0))
                reason_by_id[aid] = "举重提升力量"

            elif cat == "toke":
                s = (
                    76.0
                    if (deck["curses"] > 0 or deck["strikes"] >= 3) and not need_heal
                    else 35.0
                )
                scored.append((act, s))
                reason_by_id[aid] = "焚烧精简牌库"

            elif cat == "recall":
                scored.append((act, 30.0))
                reason_by_id[aid] = "回忆获取红宝石钥匙"

            else:
                scored.append((act, 25.0))
                reason_by_id[aid] = f"选择篝火动作 {cat}"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        return self._choose_scored(
            observation, scored, summary=reason_by_id.get(best_id, "完成篝火决策")
        )

    # ------------------------------------------------------------------
    # Event phase (with anti-loop guard)
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="事件界面无合法动作")

        event_id = str(
            (ctx.event_data or {}).get("id")
            or (ctx.event_data or {}).get("title")
            or "event"
        )
        state_key = (
            ctx.act_index,
            ctx.total_floor,
            event_id,
            ctx.hp,
            ctx.gold,
            len(ctx.master_deck),
        )
        deck = _analyze_deck(ctx)

        scored: list[tuple[dict, float]] = []
        reason_by_id: dict[int, str] = {}

        for act in legal_actions:
            aid = _safe_int(act.get("actionId"), -1)
            handle = str(act.get("handle") or f"id:{aid}")
            if self._event_attempted.get((state_key, handle), 0) >= 1:
                scored.append((act, -200.0))
                reason_by_id[aid] = "已尝试该事件选项，避免循环"
                continue

            params = act.get("params") or {}
            title = str(
                params.get("title") or params.get("label") or params.get("text") or ""
            )
            desc = str(params.get("renderedDesc") or params.get("description") or "")
            text = f"{title} {desc}".strip()
            eff = parse_effect_text(text)

            s = 10.0
            if eff.obtain_relic:
                s += 42.0
            if eff.remove_card:
                s += 34.0 if (deck["curses"] > 0 or deck["strikes"] >= 2) else 18.0
            if eff.upgrade_card:
                s += 30.0
            if eff.transform_card:
                s += 22.0 if deck["strikes"] >= 2 else 10.0
            if eff.max_hp_gain > 0:
                s += eff.max_hp_gain * 3.5
            if eff.heal > 0:
                missing_hp = max(0, ctx.max_hp - ctx.hp)
                s += min(eff.heal, missing_hp) * (2.6 if ctx.hp_ratio < 0.65 else 1.1)
            if eff.gold_gain > 0:
                s += eff.gold_gain * 0.25
            if eff.obtain_potion and bool(ctx.open_potion_slots):
                s += 18.0
            if eff.obtain_card:
                s += 6.0

            if eff.hp_loss > 0:
                if ctx.hp - eff.hp_loss <= 14:
                    s -= 95.0
                else:
                    s -= eff.hp_loss * (3.2 if ctx.hp_ratio < 0.65 else 1.8)
            if eff.max_hp_loss > 0:
                s -= eff.max_hp_loss * 3.8
            if eff.gold_loss > 0:
                s -= eff.gold_loss * 0.22
            if eff.curse_risk:
                s -= 48.0

            lower = text.lower()
            if any(
                k in lower
                for k in ("leave", "ignore", "continue", "离开", "继续", "忽略")
            ):
                s += 4.0

            scored.append((act, s))
            label = title[:16] if title else f"选项{aid}"
            reason_by_id[aid] = f"事件选择：{label}"

        best_act = max(
            scored, key=lambda pair: (pair[1], -_safe_int(pair[0].get("actionId"), 0))
        )[0]
        best_id = _safe_int(best_act.get("actionId"), -1)
        bhandle = str(best_act.get("handle") or f"id:{best_id}")
        self._event_attempted[(state_key, bhandle)] = (
            self._event_attempted.get((state_key, bhandle), 0) + 1
        )

        return self._choose_scored(
            observation, scored, summary=reason_by_id.get(best_id, "完成事件决策")
        )

    # ------------------------------------------------------------------
    # Treasure, Act, Other phases
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        scored = [
            (act, 100.0 if act.get("kind") == "treasure_open" else 10.0)
            for act in legal_actions
        ]
        return self._choose_scored(observation, scored, summary="开启宝箱获取遗物")

    def decide_act(self, observation: dict) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        scored = [
            (act, 100.0 if act.get("kind") == "act_proceed" else 10.0)
            for act in legal_actions
        ]
        return self._choose_scored(observation, scored, summary="进入下一幕")

    def decide_other(self, observation: dict) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        scored = [(act, 10.0 - idx * 0.1) for idx, act in enumerate(legal_actions)]
        return self._choose_scored(observation, scored, summary="执行当前阶段合法动作")

    # ------------------------------------------------------------------
    # Selection screen phase (all 5 screen families)
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        candidates = scope.get("candidates") or []
        if not candidates:
            return make_selection_decision(
                scope,
                [],
                prefer_cancel=bool(scope.get("cancelable")),
                prefer_min=True,
                summary="无可选项，按协议结束选择",
            )

        intent = classify_selection_intent(scope)
        screen = str(scope.get("screen") or "")
        prompt = str(scope.get("prompt") or "").lower()
        deck = _analyze_deck(ctx)
        player = observation.get("player") or {}
        unblocked = unblocked_damage(player, ctx.living_enemies) if ctx.in_combat else 0

        if intent in ("", "other", "unknown"):
            if any(k in prompt for k in ("discard", "弃置", "丢弃")):
                intent = "discard"
            elif any(k in prompt for k in ("retain", "保留")):
                intent = "retain"
            elif any(k in prompt for k in ("exhaust", "消耗")):
                intent = "exhaust"
            elif any(k in prompt for k in ("upgrade", "升级")):
                intent = "upgrade"
            elif any(k in prompt for k in ("remove", "purge", "移除", "删除")):
                intent = "remove"
            elif any(k in prompt for k in ("transform", "变化", "转化")):
                intent = "transform"
            elif any(k in prompt for k in ("duplicate", "copy", "复制")):
                intent = "duplicate"

        scored_indices: list[tuple[int, float]] = []
        for cand in candidates:
            if not isinstance(cand, dict) or "index" not in cand:
                continue
            idx = _safe_int(cand.get("index"), -1)
            if idx < 0:
                continue
            s = self._score_selection_candidate(
                cand=cand,
                intent=intent,
                screen=screen,
                ctx=ctx,
                deck=deck,
                unblocked=unblocked,
            )
            scored_indices.append((idx, _sanitize_score(s)))

        scored_indices.sort(key=lambda item: (-item[1], item[0]))
        ranked_indices = [idx for idx, _ in scored_indices]

        prefer_min = True
        prefer_cancel = False
        if intent in ("retain", "duplicate", "choose", "add", "fetch") or screen in (
            "NChooseACardSelectionScreen",
            "NChooseABundleSelectionScreen",
            "NCombatPileCardSelectScreen",
        ):
            if scored_indices and scored_indices[0][1] > 10.0:
                prefer_min = False
            elif (
                bool(scope.get("cancelable"))
                and scored_indices
                and scored_indices[0][1] < -10.0
            ):
                prefer_cancel = True

        summary_map = {
            "discard": "弃置低价值或弃牌收益牌",
            "retain": "保留核心防御或成长牌",
            "exhaust": "消耗负面牌或基础牌",
            "upgrade": "优先升级高收益核心卡牌",
            "remove": "优先移除诅咒或基础打击",
            "transform": "变化基础牌提升牌组质量",
            "duplicate": "复制核心高价值卡牌",
        }
        summary = summary_map.get(intent, "按猎手策略完成卡牌选择")

        return make_selection_decision(
            scope,
            ranked_indices,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=summary,
        )

    def _score_selection_candidate(
        self,
        *,
        cand: dict,
        intent: str,
        screen: str,
        ctx: GameContext,
        deck: dict[str, int],
        unblocked: int,
    ) -> float:
        key = _card_key(cand)
        feat = parse_card_features(cand)
        is_bad = _is_curse_or_status(cand, feat)

        if intent == "discard":
            if key in ("REFLEX", "TACTICIAN"):
                return 140.0
            if is_bad:
                return 125.0
            if feat.unplayable:
                return 115.0
            if feat.energy_cost > ctx.energy:
                return 88.0 + feat.energy_cost * 4.0
            if _is_basic_strike(cand):
                return 72.0 if unblocked > 0 else 56.0
            if _is_basic_defend(cand):
                return 70.0 if unblocked == 0 else 36.0
            keep_val = SILENT_CARD_SCORES.get(key, 50.0)
            if unblocked > 0 and feat.block > 0:
                keep_val += 25.0
            if feat.energy_cost == 0:
                keep_val += 18.0
            return 100.0 - keep_val

        if intent == "retain":
            if is_bad or feat.unplayable:
                return -80.0
            if key in (
                "WRAITH_FORM",
                "PIERCING_WAIL",
                "CATALYST",
                "MALAISE",
                "FOOTWORK",
                "AFTER_IMAGE",
                "BLUR",
                "LEG_SWEEP",
            ):
                return 95.0
            if _is_basic_strike(cand):
                return 10.0
            if _is_basic_defend(cand):
                return 22.0
            return SILENT_CARD_SCORES.get(key, 52.0)

        if intent == "exhaust":
            if is_bad:
                return 130.0
            if _is_basic_strike(cand):
                return 90.0
            if _is_basic_defend(cand):
                return 75.0
            return 90.0 - SILENT_CARD_SCORES.get(key, 50.0)

        if intent == "upgrade":
            if is_bad or _is_upgraded(cand):
                return -50.0
            base = UPGRADE_PRIORITY.get(key)
            if base is not None:
                return base
            return SILENT_CARD_SCORES.get(key, 50.0)

        if intent == "remove":
            if is_bad:
                return 140.0
            if _is_basic_strike(cand):
                return 105.0 if deck["strikes"] >= 2 else 82.0
            if _is_basic_defend(cand):
                return 86.0 if deck["strikes"] <= 1 else 68.0
            return 80.0 - SILENT_CARD_SCORES.get(key, 50.0)

        if intent == "transform":
            if is_bad:
                return 120.0
            if _is_basic_strike(cand):
                return 100.0
            if _is_basic_defend(cand):
                return 80.0
            return 75.0 - SILENT_CARD_SCORES.get(key, 50.0)

        if screen == "NCombatPileCardSelectScreen":
            if is_bad:
                return -80.0
            s = SILENT_CARD_SCORES.get(key, 50.0)
            if unblocked > 0 and (
                feat.block > 0 or key in ("PIERCING_WAIL", "WRAITH_FORM")
            ):
                s += 28.0
            if feat.energy_cost <= ctx.energy:
                s += 15.0
            return s

        if screen == "NChooseABundleSelectionScreen":
            cards = cand.get("cards") or []
            if isinstance(cards, list) and cards:
                return sum(
                    self._score_card_addition(c, ctx, deck)
                    for c in cards
                    if isinstance(c, dict)
                ) / len(cards)
            return self._score_card_addition(cand, ctx, deck)

        return self._score_card_addition(cand, ctx, deck)


ALGORITHMS = {
    "silent_a0_gemini_4_neon": (
        lambda params: SilentA0Gemini4NeonBot(),
        {
            "display_name": "猎手A0 · Gemini-4-Neon",
            "family": "Silent-A0",
            "color": "#22d3ee",
            "version": "1.0.0",
            "description": "面向静默猎手A0的确定性策略算法：强调低血损格挡与虚弱、毒/小刀/弃牌体系协同、稳健路线与反死循环控制。",
        },
    ),
}
