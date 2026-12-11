"""Ironclad A0 specialized arena bot: Gemini-4-Neon.

Character & Ascension Specialization (IRONCLAD, Ascension 0):
- Starting relic & sustain: Accounts for Burning Blood (+6 HP post-combat).
  Tolerates small unavoidable chip damage in normal hallways to accelerate kills
  and avoid larger future turns, while strictly preventing lethal damage and
  respecting HP thresholds before Elites and Bosses.
- Damage vs. block economy: Prioritizes full-combat lethal and single-target
  kills that remove incoming attacks. Against unavoidable attacks, values block
  up to unblocked damage (scaling sharply with low HP or lethal threat) and
  avoids over-blocking unless Barricade/Body Slam synergies apply.
- Synergy & scaling: Orders 0-cost draw/energy and Vulnerable/Strength setups
  before attacks, values Weak against multi-hit/heavy attackers, respects
  Gremlin Nob Enrage / Thorns penalties, and builds around Strength, Exhaust,
  AoE, and efficient block/draw engines.
- Deck discipline: Dynamically profiles the master deck (size, attack/skill
  ratio, AoE, scaling, draw, curses/strikes) to decide card takes, shop buys,
  removals, and upgrades without bloating the deck.
- Act routing: Uses MapGraph over the full reachable DAG, balancing Elite and
  Treasure value against current HP, gold, potions, and RestSite proximity.
- Potion discipline: Preserves potions for lethal prevention, Elites, Bosses,
  or full-slot overflow.
- Intent-aware selections: Uses selection intent, screen type, and prompt
  context to rank upgrades, removals, transforms, discards, exhausts, retains,
  returns, and bundles while strictly obeying selection constraints.
"""

from __future__ import annotations

import math
from typing import Any

from sl2_arena.agents.sdk import (
    AgentDecision,
    BaseArenaBot,
    GameContext,
    MapGraph,
    card_for_action,
    choose_action,
    classify_card_alternative,
    classify_rest_action,
    classify_reward_action,
    classify_selection_intent,
    classify_shop_action,
    deterministic_rng,
    effective_hp,
    enemy_attack_hits,
    enemy_incoming_damage,
    enemy_intent_tags,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    total_incoming_damage,
    unblocked_damage,
)

# Card value priors (uppercase ID substrings) tailored for Ironclad A0.
_CARD_ID_BONUS: dict[str, float] = {
    # S-tier scaling, draw, energy, defense
    "OFFERING": 34.0,
    "CORRUPTION": 32.0,
    "FEEL_NO_PAIN": 28.0,
    "DARK_EMBRACE": 28.0,
    "IMPERVIOUS": 28.0,
    "BATTLE_TRANCE": 26.0,
    "SHOCKWAVE": 26.0,
    "IMMOLATE": 28.0,
    "FEED": 27.0,
    "REAPER": 26.0,
    "FIEND_FIRE": 26.0,
    "SHRUG_IT_OFF": 22.0,
    "FLAME_BARRIER": 22.0,
    "INFLAME": 22.0,
    "SPOT_WEAKNESS": 21.0,
    "LIMIT_BREAK": 20.0,
    "DEMON_FORM": 20.0,
    "WHIRLWIND": 24.0,
    "DISARM": 20.0,
    # A-tier frontload, utility, synergy
    "UPPERCUT": 19.0,
    "POMMEL_STRIKE": 18.0,
    "CARNAGE": 18.0,
    "HEMOKINESIS": 19.0,
    "BLOODLETTING": 18.0,
    "SEEING_RED": 16.0,
    "BURNING_PACT": 19.0,
    "TRUE_GRIT": 16.0,
    "SECOND_WIND": 18.0,
    "POWER_THROUGH": 17.0,
    "TWIN_STRIKE": 15.0,
    "SWORD_BOOMERANG": 15.0,
    "HEAVY_BLADE": 15.0,
    "BLUDGEON": 17.0,
    "CLEAVE": 14.0,
    "ANGER": 14.0,
    "HEADBUTT": 14.0,
    "CLOTHESLINE": 13.0,
    "PUMMEL": 15.0,
    "BLOOD_FOR_BLOOD": 16.0,
    "BARRICADE": 16.0,
    "METALLICIZE": 15.0,
    "ARMAMENTS": 15.0,
    "EXHUME": 16.0,
    "DROPKICK": 14.0,
    "BODY_SLAM": 13.0,
    "DUAL_WIELD": 12.0,
    "DOUBLE_TAP": 15.0,
    "COMBUST": 13.0,
    "FIRE_BREATHING": 12.0,
    "BRUTALITY": 14.0,
    "EVOLVE": 14.0,
    "JUGGERNAUT": 13.0,
    "ENTRENCH": 11.0,
    # Low-priority / situational
    "CLASH": -10.0,
    "SEARING_BLOW": -6.0,
    "WILD_STRIKE": -4.0,
    "RECKLESS_CHARGE": -3.0,
    "PERFECTED_STRIKE": -2.0,
    "RAMPAGE": -2.0,
}

_HIGH_UPGRADE_IDS: dict[str, float] = {
    "WHIRLWIND": 24.0,
    "ARMAMENTS": 24.0,
    "TRUE_GRIT": 22.0,
    "UPPERCUT": 22.0,
    "SHOCKWAVE": 21.0,
    "IMMOLATE": 20.0,
    "BASH": 19.0,
    "INFLAME": 18.0,
    "LIMIT_BREAK": 20.0,
    "POMMEL_STRIKE": 18.0,
    "SHRUG_IT_OFF": 16.0,
    "FLAME_BARRIER": 16.0,
    "CARNAGE": 17.0,
    "HEMOKINESIS": 17.0,
    "DISARM": 17.0,
    "BATTLE_TRANCE": 16.0,
    "BURNING_PACT": 16.0,
    "DARK_EMBRACE": 18.0,
    "CORRUPTION": 18.0,
    "FEEL_NO_PAIN": 16.0,
    "FEED": 16.0,
    "FIEND_FIRE": 17.0,
    "OFFERING": 16.0,
    "BODY_SLAM": 20.0,
    "BLOODLETTING": 16.0,
    "SEEING_RED": 15.0,
    "TWIN_STRIKE": 13.0,
    "SWORD_BOOMERANG": 14.0,
    "HEAVY_BLADE": 15.0,
    "CLEAVE": 13.0,
}

_ELITE_OR_BOSS_ROOMS = {"elite", "boss", "secondboss"}


def _norm_id(obj: dict[str, Any] | None) -> str:
    if not isinstance(obj, dict):
        return ""
    raw = (
        obj.get("id")
        or obj.get("cardId")
        or obj.get("modelId")
        or obj.get("name")
        or ""
    )
    return str(raw).upper()


def _is_starter_strike(card: dict[str, Any]) -> bool:
    cid = _norm_id(card)
    if "STRIKE" not in cid:
        return False
    # Exclude non-starter strike cards
    for non_starter in (
        "POMMEL",
        "TWIN",
        "WILD",
        "PERFECTED",
        "METEOR",
        "SNEAKY",
        "QUICK",
        "SWIFT",
        "THUNDER",
        "WINDMILL",
    ):
        if non_starter in cid:
            return False
    rarity = str(card.get("rarity") or "").lower()
    if rarity in ("basic", "starter", ""):
        return True
    return cid in ("STRIKE", "STRIKE_R", "STRIKE_IRONCLAD")


def _is_starter_defend(card: dict[str, Any]) -> bool:
    cid = _norm_id(card)
    if "DEFEND" not in cid:
        return False
    rarity = str(card.get("rarity") or "").lower()
    if rarity in ("basic", "starter", ""):
        return True
    return cid in ("DEFEND", "DEFEND_R", "DEFEND_IRONCLAD")


def _power_amount(entity: dict[str, Any] | None, *keywords: str) -> int:
    if not isinstance(entity, dict):
        return 0
    powers = entity.get("powers")
    if not isinstance(powers, list):
        return 0
    total = 0
    lowered = tuple(k.lower() for k in keywords)
    for p in powers:
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or p.get("name") or "").lower()
        if any(k in pid for k in lowered):
            amt = p.get("amount", 1)
            try:
                total += int(amt)
            except (TypeError, ValueError):
                total += 1
    return total


def _has_power(entity: dict[str, Any] | None, *keywords: str) -> bool:
    return _power_amount(entity, *keywords) > 0


def _card_id_prior(card: dict[str, Any]) -> float:
    cid = _norm_id(card)
    if not cid:
        return 0.0
    for key, bonus in _CARD_ID_BONUS.items():
        if key in cid:
            return bonus
    return 0.0


class IroncladA0Gemini4NeonBot(BaseArenaBot):
    """Deterministic Ironclad A0 bot with lethal search, deck profiling, and anti-loop guards."""

    def __init__(self) -> None:
        super().__init__()
        self._seed: str = ""
        self._skipped_card_reward_floors: set[tuple[int, int]] = set()
        self._shop_attempts_by_floor: dict[tuple[int, int], int] = {}
        self._shop_tried_handles: dict[tuple[int, int, int], set[str]] = {}
        self._event_tried_handles: dict[tuple[int, int, str], set[str]] = {}
        self._combat_state_seen: dict[
            tuple[int, int, int, int, int, int, int, str], int
        ] = {}

    def on_run_start(self, seed: str) -> None:
        self._seed = str(seed or "")
        self._skipped_card_reward_floors.clear()
        self._shop_attempts_by_floor.clear()
        self._shop_tried_handles.clear()
        self._event_tried_handles.clear()
        self._combat_state_seen.clear()

    # ------------------------------------------------------------------
    # Core action selection helper (strictly enforces scored top-3 format)
    # ------------------------------------------------------------------

    def _pick_scored(
        self,
        observation: dict,
        scored_pairs: list[tuple[dict, float]],
        summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        legal_actions = observation.get("legalActions") or []
        if not legal_actions:
            return safe_fallback_decision(observation, reason="无合法动作可执行")

        legal_by_id: dict[int, dict] = {}
        for act in legal_actions:
            if isinstance(act, dict) and isinstance(act.get("actionId"), int):
                legal_by_id[act["actionId"]] = act

        if not legal_by_id:
            return safe_fallback_decision(
                observation, reason="合法动作缺少有效 actionId"
            )

        score_by_id: dict[int, float] = {}
        for act, sc in scored_pairs:
            if not isinstance(act, dict):
                continue
            aid = act.get("actionId")
            if aid not in legal_by_id:
                continue
            val = (
                float(sc)
                if isinstance(sc, (int, float)) and math.isfinite(sc)
                else -9999.0
            )
            if aid not in score_by_id or val > score_by_id[aid]:
                score_by_id[aid] = val

        for aid in legal_by_id:
            if aid not in score_by_id:
                score_by_id[aid] = -9999.0

        # Deterministic tie-breaking using decisionSeq when scores are identical
        dec_seq = int(observation.get("decisionSeq") or 0)
        rng = deterministic_rng(self._seed, dec_seq, "tiebreak")
        tie_order = {aid: rng.random() * 1e-6 for aid in legal_by_id}

        ranked_ids = sorted(
            score_by_id.keys(),
            key=lambda aid: (-(score_by_id[aid] + tie_order[aid]), aid),
        )
        top_count = min(3, len(ranked_ids))
        top_scored = [
            (legal_by_id[aid], round(score_by_id[aid], 4))
            for aid in ranked_ids[:top_count]
        ]
        best_action = top_scored[0][0]
        return choose_action(
            best_action, summary=summary, thinking=thinking, scored=top_scored
        )

    # ------------------------------------------------------------------
    # Deck & card evaluation helpers
    # ------------------------------------------------------------------

    def _analyze_deck(self, ctx: GameContext) -> dict[str, Any]:
        deck = ctx.master_deck or ()
        profile: dict[str, Any] = {
            "size": len(deck),
            "attacks": 0,
            "skills": 0,
            "powers": 0,
            "curses_statuses": 0,
            "strikes": 0,
            "defends": 0,
            "aoe": 0,
            "strength": 0,
            "vulnerable": 0,
            "weak": 0,
            "draw": 0,
            "energy": 0,
            "exhaust_cards": 0,
            "exhaust_payoff": 0,
            "block_payoff": 0,
            "id_counts": {},
        }
        id_counts: dict[str, int] = profile["id_counts"]
        for card in deck:
            if not isinstance(card, dict):
                continue
            cid = _norm_id(card)
            id_counts[cid] = id_counts.get(cid, 0) + 1
            feat = parse_card_features(card)
            ctype = (feat.card_type or "").lower()
            if feat.is_curse_or_status or ctype in ("curse", "status"):
                profile["curses_statuses"] += 1
            elif ctype == "attack":
                profile["attacks"] += 1
            elif ctype == "skill":
                profile["skills"] += 1
            elif ctype == "power":
                profile["powers"] += 1

            if _is_starter_strike(card):
                profile["strikes"] += 1
            elif _is_starter_defend(card):
                profile["defends"] += 1

            if feat.is_aoe:
                profile["aoe"] += 1
            if (
                feat.gain_strength > 0
                or "SPOT_WEAKNESS" in cid
                or "LIMIT_BREAK" in cid
                or "DEMON_FORM" in cid
            ):
                profile["strength"] += 1
            if feat.apply_vulnerable > 0:
                profile["vulnerable"] += 1
            if feat.apply_weak > 0:
                profile["weak"] += 1
            if feat.draw > 0:
                profile["draw"] += 1
            if feat.energy_gain > 0:
                profile["energy"] += 1
            if feat.exhausts:
                profile["exhaust_cards"] += 1
            if any(
                k in cid
                for k in ("FEEL_NO_PAIN", "DARK_EMBRACE", "CORRUPTION", "CHARONS")
            ):
                profile["exhaust_payoff"] += 1
            if any(
                k in cid for k in ("BARRICADE", "BODY_SLAM", "ENTRENCH", "JUGGERNAUT")
            ):
                profile["block_payoff"] += 1
        return profile

    def _score_card_for_deck(
        self, card: dict[str, Any], profile: dict[str, Any], ctx: GameContext
    ) -> float:
        if not isinstance(card, dict) or not card:
            return -20.0
        feat = parse_card_features(card)
        cid = _norm_id(card)
        if feat.is_curse_or_status or feat.unplayable:
            return -50.0

        score = _card_id_prior(card)
        cost = max(0, feat.energy_cost)
        eff_cost = max(0.8, float(cost)) if not feat.is_x_cost else 1.5

        # Feature-based value (handles both known Ironclad cards and novel SL2 cards)
        if feat.total_damage > 0:
            score += (feat.total_damage / eff_cost) * 1.45
            if feat.hits >= 2:
                score += 4.5 + profile["strength"] * 3.0
            if feat.is_aoe:
                aoe_need = (
                    11.0
                    if profile["aoe"] == 0
                    else (5.0 if profile["aoe"] == 1 else 1.5)
                )
                score += aoe_need
        if feat.block > 0:
            score += (feat.block / eff_cost) * 1.25
            if profile["block_payoff"] > 0:
                score += 3.5
        if feat.draw > 0:
            score += feat.draw * (7.5 if profile["draw"] < 3 else 4.5)
        if feat.energy_gain > 0:
            score += feat.energy_gain * 9.0
        if feat.gain_strength > 0:
            score += feat.gain_strength * 5.5 + (
                6.0 if profile["strength"] < 2 else 2.0
            )
        if feat.gain_dexterity > 0:
            score += feat.gain_dexterity * 5.0
        if feat.apply_vulnerable > 0:
            score += feat.apply_vulnerable * (4.0 if profile["vulnerable"] < 2 else 2.0)
        if feat.apply_weak > 0:
            score += feat.apply_weak * (4.5 if profile["weak"] < 2 else 2.0)
        if feat.heal > 0:
            score += feat.heal * 1.6
        if feat.upgraded:
            score += 7.5
        if feat.has_enchantment:
            score += 6.0
        if feat.has_affliction:
            score -= 10.0

        # Exhaust synergy
        if feat.exhausts and profile["exhaust_payoff"] > 0:
            score += 6.0
        if (
            any(k in cid for k in ("FEEL_NO_PAIN", "DARK_EMBRACE", "CORRUPTION"))
            and profile["exhaust_cards"] >= 3
        ):
            score += 8.0

        # Act & deck-composition shaping
        ctype = (feat.card_type or "").lower()
        if ctx.act_index <= 1 and ctx.total_floor <= 7:
            if ctype == "attack" and feat.total_damage >= 10:
                score += 7.5
            elif (
                ctype == "skill"
                and feat.block > 0
                and feat.draw == 0
                and feat.apply_weak == 0
            ):
                score -= 2.5
        elif ctx.act_index >= 2:
            if (
                ctype == "power"
                or feat.gain_strength > 0
                or feat.draw > 0
                or feat.block >= 10
            ):
                score += 4.5

        # Rarity subtle nudge
        rarity = (feat.rarity or "").lower()
        if rarity == "rare":
            score += 4.0
        elif rarity == "uncommon":
            score += 2.0

        # Cost clunkiness penalty when deck lacks energy
        if (
            cost >= 3
            and profile["energy"] == 0
            and "BLUDGEON" not in cid
            and "DEMON_FORM" not in cid
        ):
            score -= 6.0

        # Duplicate diminishing returns
        copies = profile["id_counts"].get(cid, 0)
        if copies >= 1:
            if ctype == "power":
                score -= 9.0 * copies
            elif cost >= 2:
                score -= 7.0 * copies
            elif (
                "SHRUG_IT_OFF" not in cid
                and "POMMEL_STRIKE" not in cid
                and "OFFERING" not in cid
            ):
                score -= 4.0 * copies

        # Deck bloat discipline
        if profile["size"] >= 20:
            score -= (profile["size"] - 19) * 1.1

        return score

    def _upgrade_value(self, card: dict[str, Any]) -> float:
        if not isinstance(card, dict) or not card:
            return -100.0
        feat = parse_card_features(card)
        if feat.upgraded or feat.is_curse_or_status or feat.unplayable:
            return -80.0
        cid = _norm_id(card)
        val = 10.0
        for key, bonus in _HIGH_UPGRADE_IDS.items():
            if key in cid:
                val += bonus
                break
        if _is_starter_strike(card):
            val -= 14.0
        elif _is_starter_defend(card):
            val -= 12.0
        else:
            if feat.is_aoe:
                val += 7.0
            if feat.hits >= 2:
                val += 5.0
            if feat.draw > 0 or feat.energy_gain > 0:
                val += 6.0
            if (
                feat.gain_strength > 0
                or feat.apply_vulnerable > 0
                or feat.apply_weak > 0
            ):
                val += 6.0
            if feat.energy_cost >= 2:
                val += 4.0
            if (feat.rarity or "").lower() == "rare":
                val += 4.0
        return val

    def _removal_value(self, card: dict[str, Any]) -> float:
        """Higher score = better candidate to remove or transform."""
        if not isinstance(card, dict) or not card:
            return 0.0
        feat = parse_card_features(card)
        ctype = (feat.card_type or "").lower()
        if ctype == "curse" or feat.is_curse_or_status:
            return 100.0
        if _is_starter_strike(card):
            return 62.0 - (12.0 if feat.upgraded else 0.0)
        if _is_starter_defend(card):
            return 48.0 - (10.0 if feat.upgraded else 0.0)
        if feat.unplayable:
            return 80.0
        return 20.0 - _card_id_prior(card) - (10.0 if feat.upgraded else 0.0)

    # ------------------------------------------------------------------
    # Combat decision hook
    # ------------------------------------------------------------------

    def _enemy_threat(self, enemy: dict[str, Any]) -> float:
        inc = enemy_incoming_damage(enemy)
        tags = enemy_intent_tags(enemy)
        hp = max(1, effective_hp(enemy))
        threat = inc * 2.4
        if any(t in ("buff", "strong_debuff", "debuff", "summon") for t in tags):
            threat += 14.0
        if _has_power(enemy, "ritual", "enrage", "strength", "demon"):
            threat += 18.0
        if _has_power(enemy, "minion"):
            threat -= 8.0
        # Slight preference for finishing low-HP enemies
        threat += max(0.0, 22.0 - hp * 0.45)
        return threat

    def _score_play_card(
        self,
        ctx: GameContext,
        observation: dict,
        action: dict,
        unblocked: int,
        total_inc: int,
        is_tough_fight: bool,
        player_strength: int,
        has_barricade: bool,
        has_body_slam: bool,
        has_nob_enrage: bool,
        hand_attacks_count: int,
        hand_unupgraded_count: int,
        hand_size: int,
    ) -> float:
        card = card_for_action(ctx, action)
        feat = parse_card_features(card)
        cid = _norm_id(card)
        if feat.unplayable:
            return -80.0

        cost = max(0, feat.energy_cost)
        rem_energy = max(0, ctx.energy - cost)
        ctype = (feat.card_type or "").lower()
        living = ctx.living_enemies
        hittable = ctx.hittable_enemies or living
        target = target_enemy_for_action(ctx, action)

        # Estimate damage & kill potential
        score = 0.0
        kills_all = False
        killed_enemies: list[dict[str, Any]] = []

        if feat.total_damage > 0 or (feat.is_x_cost and "WHIRLWIND" in cid):
            dmg_est = feat.total_damage
            if feat.is_x_cost and dmg_est == 0 and ctx.energy > 0:
                dmg_est = max(5, 5 + player_strength) * ctx.energy
            if feat.is_aoe:
                targets = list(hittable)
            elif target is not None:
                targets = [target]
            else:
                targets = []

            total_effective_dmg = 0.0
            for e in targets:
                ehp = max(1, effective_hp(e))
                # Use SDK can_kill when available, fallback to dmg_est
                can_kill_e = (
                    feat.can_kill(e) if not feat.is_x_cost else (dmg_est >= ehp)
                )
                if can_kill_e:
                    killed_enemies.append(e)
                    e_inc = enemy_incoming_damage(e)
                    score += 85.0 + e_inc * 6.5
                    if "FEED" in cid and not _has_power(e, "minion"):
                        score += 55.0
                else:
                    dealt = min(dmg_est, ehp)
                    threat_mult = 1.0 + min(0.8, self._enemy_threat(e) / 60.0)
                    total_effective_dmg += dealt * threat_mult

            if living and len(killed_enemies) >= len(living):
                kills_all = True
                score += 600.0
            else:
                # Damage value scales down slightly if we face lethal unblocked damage and this doesn't kill attacker
                dmg_weight = 2.35
                if unblocked >= ctx.hp and not killed_enemies:
                    dmg_weight = 0.6
                elif unblocked > 12 and ctx.hp_ratio < 0.50 and not killed_enemies:
                    dmg_weight = 1.45
                score += total_effective_dmg * dmg_weight

                # Thorns / Sharp Hide awareness
                for e in targets:
                    if e not in killed_enemies and _has_power(
                        e, "thorns", "sharp_hide", "spiky"
                    ):
                        hits = max(1, feat.hits)
                        score -= hits * 6.5

        # Block value
        if feat.block > 0 and not kills_all:
            useful_block = min(feat.block, unblocked)
            over_block = max(0, feat.block - unblocked)
            if unblocked >= ctx.hp:
                block_weight = 18.0
                if ctx.block + feat.block > total_inc - ctx.hp:
                    score += 90.0  # Survives lethal!
            elif ctx.hp_ratio < 0.42:
                block_weight = 5.2
            elif ctx.hp_ratio < 0.68 or is_tough_fight:
                block_weight = 3.6
            elif unblocked <= 6:
                # Burning Blood covers <=6 chip damage in normal hallways
                block_weight = 1.65
            else:
                block_weight = 3.1

            score += useful_block * block_weight
            if over_block > 0:
                if has_barricade or has_body_slam:
                    score += over_block * 1.4
                else:
                    score += over_block * 0.05

            # Flame Barrier reflects damage against multi-hitters
            if "FLAME_BARRIER" in cid:
                total_hits = sum(enemy_attack_hits(e) for e in living)
                score += total_hits * 7.5

        # Vulnerable / Weak debuffs
        if feat.apply_vulnerable > 0 and not kills_all:
            vuln_targets = (
                list(hittable)
                if feat.is_aoe
                else ([target] if target is not None else [])
            )
            for e in vuln_targets:
                if e in killed_enemies:
                    continue
                if not _has_power(e, "artifact") and not _has_power(e, "vulnerable"):
                    follow_up = (
                        1.0 if (rem_energy > 0 and hand_attacks_count >= 1) else 0.45
                    )
                    score += 18.0 * follow_up + (10.0 if is_tough_fight else 0.0)

        if feat.apply_weak > 0 and not kills_all:
            weak_targets = (
                list(hittable)
                if feat.is_aoe
                else ([target] if target is not None else [])
            )
            for e in weak_targets:
                if e in killed_enemies:
                    continue
                if not _has_power(e, "artifact") and not _has_power(e, "weak"):
                    e_inc = enemy_incoming_damage(e)
                    prevented = int(e_inc * 0.25)
                    score += prevented * (4.2 if ctx.hp_ratio < 0.65 else 2.8) + 4.0

        if "DISARM" in cid and target is not None and target not in killed_enemies:
            if not _has_power(target, "artifact"):
                hits = max(1, enemy_attack_hits(target))
                score += 14.0 + hits * 8.0 + (12.0 if is_tough_fight else 0.0)

        # Strength / Dexterity / Powers
        if feat.gain_strength > 0 and not kills_all:
            turn_factor = 1.35 if ctx.turn <= 2 else (1.0 if ctx.turn <= 5 else 0.65)
            fight_mult = 1.45 if is_tough_fight else 1.0
            attack_bonus = 10.0 if (rem_energy > 0 and hand_attacks_count >= 1) else 0.0
            score += feat.gain_strength * 10.5 * turn_factor * fight_mult + attack_bonus

        if feat.gain_dexterity > 0 and not kills_all:
            score += feat.gain_dexterity * (11.0 if is_tough_fight else 7.5)

        if ctype == "power" and not kills_all:
            if ctx.turn <= 3:
                score += 24.0 + (16.0 if is_tough_fight else 0.0)
            else:
                score += 12.0
            if unblocked >= ctx.hp:
                score -= 90.0  # Don't play a slow power if dying this turn

        # Draw & Energy gain (prioritize early in the turn before spending energy)
        if feat.energy_gain > 0 and not kills_all:
            score += feat.energy_gain * 22.0 + 10.0
        if feat.draw > 0 and not kills_all:
            draw_mult = 11.5 if rem_energy > 0 else 3.5
            score += feat.draw * draw_mult

        # Healing
        if feat.heal > 0:
            missing_hp = max(0, ctx.max_hp - ctx.hp)
            score += min(feat.heal, missing_hp) * 3.5

        # Special card adjustments
        if "OFFERING" in cid:
            if ctx.hp <= 8:
                score -= 120.0
            elif ctx.hp > 18:
                score += 28.0
        elif "BLOODLETTING" in cid and ctx.hp <= 5:
            score -= 80.0
        elif "ARMAMENTS" in cid:
            score += min(4, hand_unupgraded_count) * 5.0
        elif "BURNING_PACT" in cid or "TRUE_GRIT" in cid:
            if hand_size <= 1:
                score -= 14.0
        elif "SPOT_WEAKNESS" in cid and target is not None:
            if enemy_incoming_damage(target) <= 0:
                score -= 45.0  # Only works if target intends to attack
            else:
                score += 28.0
        elif "LIMIT_BREAK" in cid:
            if player_strength <= 0:
                score -= 35.0
            else:
                score += player_strength * 10.0
        elif "BODY_SLAM" in cid:
            if ctx.block <= 0:
                score -= 18.0
            else:
                score += ctx.block * 1.4
        elif feat.is_x_cost and ctx.energy == 0:
            score -= 25.0

        # Gremlin Nob Enrage penalty for Skills
        if has_nob_enrage and ctype == "skill" and not kills_all:
            if unblocked < ctx.hp and not (feat.block >= 12 and ctx.hp_ratio < 0.45):
                score -= 32.0

        # Efficiency & ordering polish
        if cost == 0 and score > 0:
            score += 4.5
        elif cost >= 2 and not kills_all:
            score -= 1.5

        # Avoid pointless self-harm or zero-value plays
        if feat.is_curse_or_status:
            score = -12.0 if ctx.energy == 0 else -3.0

        return score

    def _score_potion(
        self,
        ctx: GameContext,
        action: dict,
        unblocked: int,
        is_tough_fight: bool,
    ) -> float:
        params = action.get("params") or {}
        slot = params.get("slot")
        potion_obj: dict[str, Any] = {}
        if isinstance(slot, int) and 0 <= slot < len(ctx.potions):
            potion_obj = (
                ctx.potions[slot] if isinstance(ctx.potions[slot], dict) else {}
            )
        if not potion_obj:
            potion_obj = params
        desc = str(
            potion_obj.get("renderedDesc") or potion_obj.get("description") or ""
        )
        pid = _norm_id(potion_obj)
        eff = parse_effect_text(desc)

        # Determine urgency
        lethal_threat = unblocked >= ctx.hp
        low_hp_danger = (ctx.hp - unblocked) <= max(12, int(ctx.max_hp * 0.25))
        slots_full = not bool(ctx.open_potion_slots)

        if not lethal_threat and not low_hp_danger and not is_tough_fight:
            if not slots_full:
                return -25.0  # Save potions for Elites/Bosses/emergencies
            if unblocked < 12:
                return -10.0

        score = -5.0
        target = target_enemy_for_action(ctx, action)

        if lethal_threat:
            if (
                eff.block > 0
                or eff.heal > 0
                or "FAIRY" in pid
                or "BLOCK" in pid
                or "REGEN" in pid
            ):
                score += 180.0
            if (
                eff.damage > 0
                and target is not None
                and eff.damage >= effective_hp(target)
            ):
                score += 200.0
            if "WEAK" in pid or "SMOKE" in pid:
                score += 140.0
            score += 60.0
        elif is_tough_fight:
            if ctx.turn <= 2 and any(
                k in pid
                for k in (
                    "STRENGTH",
                    "DEXTERITY",
                    "CULTIST",
                    "POWER",
                    "ENERGY",
                    "DRAW",
                    "LIQUID",
                    "DUPLICATION",
                    "VULNERABLE",
                )
            ):
                score += 42.0
            elif unblocked >= 18 and (eff.block > 0 or eff.heal > 0 or "WEAK" in pid):
                score += 36.0
            elif (
                eff.damage > 0
                and target is not None
                and eff.damage >= effective_hp(target)
            ):
                score += 55.0
            else:
                score += 8.0
        elif low_hp_danger:
            if eff.block > 0 or eff.heal > 0:
                score += 55.0
            elif eff.damage > 0 and target is not None:
                score += 35.0
        elif slots_full and unblocked >= 12:
            score += 18.0

        return score

    def decide_combat(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        player = observation.get("player") or {}
        living = ctx.living_enemies
        total_inc = total_incoming_damage(living)
        unblocked = unblocked_damage(player, living)
        is_tough_fight = (
            (ctx.room_type or "").lower() in _ELITE_OR_BOSS_ROOMS
            or len(living) >= 3
            or total_inc >= 22
        )

        player_strength = _power_amount(player, "strength")
        has_barricade = _has_power(player, "barricade", "blur")
        has_nob_enrage = any(_has_power(e, "enrage") for e in living)

        hand_attacks_count = 0
        hand_unupgraded_count = 0
        has_body_slam = False
        for c in ctx.hand:
            if not isinstance(c, dict):
                continue
            cf = parse_card_features(c)
            if (cf.card_type or "").lower() == "attack":
                hand_attacks_count += 1
            if not cf.upgraded and not cf.is_curse_or_status:
                hand_unupgraded_count += 1
            if "BODY_SLAM" in _norm_id(c):
                has_body_slam = True

        enemy_hp_sum = sum(effective_hp(e) for e in living)
        scored: list[tuple[dict, float]] = []

        for act in legal:
            kind = str(act.get("kind") or "")
            handle = str(act.get("handle") or "")
            if kind == "play_card":
                sc = self._score_play_card(
                    ctx=ctx,
                    observation=observation,
                    action=act,
                    unblocked=unblocked,
                    total_inc=total_inc,
                    is_tough_fight=is_tough_fight,
                    player_strength=player_strength,
                    has_barricade=has_barricade,
                    has_body_slam=has_body_slam,
                    has_nob_enrage=has_nob_enrage,
                    hand_attacks_count=hand_attacks_count,
                    hand_unupgraded_count=hand_unupgraded_count,
                    hand_size=len(ctx.hand),
                )
                # Loop guard for non-advancing combat actions
                state_key = (
                    ctx.act_index,
                    ctx.total_floor,
                    ctx.turn,
                    ctx.energy,
                    ctx.block,
                    enemy_hp_sum,
                    len(ctx.hand),
                    handle,
                )
                seen = self._combat_state_seen.get(state_key, 0)
                if seen >= 2:
                    sc = -500.0
            elif kind == "use_potion":
                sc = self._score_potion(ctx, act, unblocked, is_tough_fight)
            elif kind == "end_turn":
                sc = 0.0
            elif kind == "drop_potion":
                sc = -200.0
            else:
                sc = -50.0
            scored.append((act, sc))

        # Record chosen state if it's a play_card to prevent infinite non-advancing loops
        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        if best_act and best_act.get("kind") == "play_card":
            b_handle = str(best_act.get("handle") or "")
            state_key = (
                ctx.act_index,
                ctx.total_floor,
                ctx.turn,
                ctx.energy,
                ctx.block,
                enemy_hp_sum,
                len(ctx.hand),
                b_handle,
            )
            self._combat_state_seen[state_key] = (
                self._combat_state_seen.get(state_key, 0) + 1
            )

        # Build concise Chinese summary
        summary = "战斗决策：执行最优动作"
        if best_act:
            bkind = best_act.get("kind")
            if bkind == "play_card":
                c = card_for_action(ctx, best_act)
                cname = c.get("name") or c.get("id") or "手牌"
                if unblocked >= ctx.hp:
                    summary = f"战斗保命：打出 {cname} 化解致命伤害(未格挡{unblocked})"
                elif max(sc for _, sc in scored) >= 500.0:
                    summary = f"战斗斩杀：打出 {cname} 终结全部敌人"
                else:
                    summary = f"战斗出牌：打出 {cname}（剩余能量{ctx.energy}，未格挡{unblocked}）"
            elif bkind == "use_potion":
                summary = f"战斗用药：危急/强敌回合使用药水（未格挡{unblocked}）"
            elif bkind == "end_turn":
                summary = (
                    f"结束回合：无更优出牌（当前格挡{ctx.block}，来袭{total_inc}）"
                )

        return self._pick_scored(observation, scored, summary=summary)

    # ------------------------------------------------------------------
    # Card reward & reward screen (with Anti-Loop Rule #1)
    # ------------------------------------------------------------------

    def decide_card_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        profile = self._analyze_deck(ctx)

        # Skip threshold rises as deck grows
        skip_threshold = 17.5 + max(0, profile["size"] - 15) * 1.15
        if ctx.act_index <= 1 and ctx.total_floor <= 5:
            skip_threshold -= 5.0  # Be willing to add early Act 1 attacks

        scored: list[tuple[dict, float]] = []
        for act in legal:
            kind = str(act.get("kind") or "")
            if kind == "card_take":
                card = card_for_action(ctx, act)
                sc = self._score_card_for_deck(card, profile, ctx)
            elif kind == "card_alternative":
                alt = classify_card_alternative(act)
                if alt == "bowl":
                    sc = skip_threshold + 8.0
                else:
                    sc = skip_threshold
            else:
                sc = -50.0
            scored.append((act, sc))

        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        summary = "选牌决策：评估卡组契合度"
        if best_act:
            if best_act.get("kind") == "card_take":
                c = card_for_action(ctx, best_act)
                cname = c.get("name") or c.get("id") or "卡牌"
                summary = (
                    f"选择卡牌：{cname} 补强铁甲卡组（当前牌库{profile['size']}张）"
                )
            else:
                # Anti-Loop Rule #1: mark this floor's card reward as skipped
                self._skipped_card_reward_floors.add((ctx.act_index, ctx.total_floor))
                alt = classify_card_alternative(best_act)
                if alt == "bowl":
                    summary = "选牌替代：放弃卡牌并获取生命上限"
                else:
                    summary = (
                        f"跳过选牌：候选牌低于阈值，保持牌库精简（{profile['size']}张）"
                    )

        return self._pick_scored(observation, scored, summary=summary)

    def decide_reward(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        floor_key = (ctx.act_index, ctx.total_floor)
        skipped_cards = floor_key in self._skipped_card_reward_floors
        has_potion_slot = bool(ctx.open_potion_slots)

        scored: list[tuple[dict, float]] = []
        for act in legal:
            rtype = classify_reward_action(act)
            if rtype == "relic":
                sc = 100.0
            elif rtype == "gold":
                sc = 90.0
            elif rtype == "potion":
                sc = 72.0 if has_potion_slot else -40.0
            elif rtype == "card":
                sc = -60.0 if skipped_cards else 60.0
            elif rtype == "skip":
                sc = 10.0
            else:
                # Other takeable rewards (e.g. key/special)
                sc = 50.0 if act.get("kind") == "reward_take" else 5.0
            scored.append((act, sc))

        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        summary = "战利品界面：领取最优奖励"
        if best_act:
            rtype = classify_reward_action(best_act)
            if rtype == "relic":
                summary = "领取遗物：优先获取战利品遗物"
            elif rtype == "gold":
                summary = "领取金币：收集战斗金币"
            elif rtype == "potion":
                summary = "领取药水：空药水栏位收入药水"
            elif rtype == "card":
                summary = "打开选牌：查看战斗卡牌奖励"
            elif rtype == "skip":
                summary = "离开奖励：已领取所有需要奖励并跳过其余项"

        return self._pick_scored(observation, scored, summary=summary)

    # ------------------------------------------------------------------
    # Map routing (MapGraph DAG evaluation)
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        graph = MapGraph.from_observation(observation)
        profile = self._analyze_deck(ctx)

        hp_ratio = ctx.hp_ratio
        potions_held = sum(
            1
            for p in ctx.potions
            if isinstance(p, dict) and not p.get("empty") and p.get("id")
        )
        deck_ready = (
            profile["attacks"] >= 6 or profile["aoe"] >= 1 or profile["strength"] >= 1
        ) and hp_ratio >= 0.62

        # Canonical node weights for MapGraph
        elite_w = (
            22.0
            if (deck_ready and hp_ratio >= 0.68)
            else (10.0 if hp_ratio >= 0.55 else -22.0)
        )
        if potions_held >= 2 and hp_ratio >= 0.58:
            elite_w += 6.0
        rest_w = 28.0 if hp_ratio < 0.55 else (19.0 if hp_ratio < 0.72 else 13.0)
        shop_w = 20.0 if ctx.gold >= 180 else (11.0 if ctx.gold >= 110 else 2.5)
        monster_w = 12.0 if (ctx.act_index <= 1 and ctx.total_floor <= 6) else 9.0
        unknown_w = 11.0 if hp_ratio >= 0.45 else 6.0

        weights = {
            "Treasure": 20.0,
            "Elite": elite_w,
            "RestSite": rest_w,
            "Shop": shop_w,
            "Monster": monster_w,
            "Unknown": unknown_w,
            "Boss": 6.0,
            "SecondBoss": 6.0,
        }

        scored: list[tuple[dict, float]] = []
        for act in legal:
            if act.get("kind") != "map_go":
                scored.append((act, -50.0))
                continue
            params = act.get("params") or {}
            col = params.get("col")
            row = params.get("row")
            ntype = str(params.get("type") or "")

            imm = weights.get(ntype, 8.0)
            future = 0.0
            if isinstance(col, int) and isinstance(row, int):
                try:
                    future = graph.best_path_score(col, row, weights)
                    # Bonus for nearby RestSite when low HP
                    if hp_ratio < 0.55:
                        dist_rest = graph.distance_to_next(col, row, "RestSite")
                        if dist_rest is not None and dist_rest <= 2:
                            imm += (3 - dist_rest) * 7.0
                    # Bonus for nearby Shop when rich
                    if ctx.gold >= 240:
                        dist_shop = graph.distance_to_next(col, row, "Shop")
                        if dist_shop is not None and dist_shop <= 2:
                            imm += (3 - dist_shop) * 4.5
                except Exception:
                    future = 0.0

            # Extra safety penalty for stepping directly into Elite at low HP
            if ntype == "Elite" and hp_ratio < 0.48:
                imm -= 24.0

            sc = imm + 0.72 * future
            scored.append((act, sc))

        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        summary = "路线规划：综合全图收益选择下一节点"
        if best_act and best_act.get("kind") == "map_go":
            ntype = (best_act.get("params") or {}).get("type") or "节点"
            summary = (
                f"路线选择：前往 {ntype}（血量{ctx.hp}/{ctx.max_hp}，金币{ctx.gold}）"
            )

        return self._pick_scored(observation, scored, summary=summary)

    # ------------------------------------------------------------------
    # Shop (with Anti-Loop Rule #3)
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        floor_key = (ctx.act_index, ctx.total_floor)
        gold_key = (ctx.act_index, ctx.total_floor, ctx.gold)
        attempts = self._shop_attempts_by_floor.get(floor_key, 0)
        tried_handles = self._shop_tried_handles.get(gold_key, set())

        profile = self._analyze_deck(ctx)
        has_potion_slot = bool(ctx.open_potion_slots)
        force_leave = attempts >= 10

        scored: list[tuple[dict, float]] = []
        for act in legal:
            stype = classify_shop_action(act)
            handle = str(act.get("handle") or "")
            if stype == "leave":
                sc = 500.0 if force_leave else 16.0
                scored.append((act, sc))
                continue

            if force_leave or handle in tried_handles:
                scored.append((act, -500.0))
                continue

            params = act.get("params") or {}
            cost = int(params.get("cost") or 0)
            if cost > ctx.gold:
                scored.append((act, -400.0))
                continue

            if stype == "card_removal":
                has_junk = profile["curses_statuses"] > 0 or profile["strikes"] > 0
                if not has_junk:
                    sc = 5.0
                else:
                    sc = (
                        44.0
                        + (32.0 if profile["curses_statuses"] > 0 else 0.0)
                        - cost * 0.14
                    )
            elif stype == "relic":
                desc = str(
                    params.get("renderedDesc") or params.get("description") or ""
                )
                eff = parse_effect_text(desc)
                sc = (
                    42.0
                    - cost * 0.11
                    + (
                        8.0
                        if (eff.heal > 0 or eff.energy_gain > 0 or eff.draw > 0)
                        else 0.0
                    )
                )
            elif stype == "card":
                card = card_for_action(ctx, act)
                cval = self._score_card_for_deck(card, profile, ctx)
                sc = cval - cost * 0.30
            elif stype == "potion":
                if not has_potion_slot:
                    sc = -300.0
                else:
                    sc = (30.0 if ctx.hp_ratio < 0.65 else 21.0) - cost * 0.24
            else:
                sc = 12.0 - cost * 0.20

            scored.append((act, sc))

        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        if best_act and classify_shop_action(best_act) != "leave":
            self._shop_attempts_by_floor[floor_key] = attempts + 1
            self._shop_tried_handles.setdefault(gold_key, set()).add(
                str(best_act.get("handle") or "")
            )

        summary = "商店决策：评估性价比与删牌优先度"
        if best_act:
            stype = classify_shop_action(best_act)
            if stype == "leave":
                summary = f"离开商店：保留 {ctx.gold} 金币"
            elif stype == "card_removal":
                summary = "商店删牌：移除诅咒或初始打击精简牌库"
            elif stype == "relic":
                summary = "商店购遗物：高性价比遗物提升战力"
            elif stype == "card":
                c = card_for_action(ctx, best_act)
                cname = c.get("name") or c.get("id") or "卡牌"
                summary = f"商店购牌：买入 {cname} 强化卡组"
            elif stype == "potion":
                summary = "商店购药水：补充关键战斗药水"

        return self._pick_scored(observation, scored, summary=summary)

    # ------------------------------------------------------------------
    # Rest Site
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        best_upgrade = max(
            (self._upgrade_value(c) for c in ctx.master_deck), default=-80.0
        )
        profile = self._analyze_deck(ctx)

        # Ironclad Burning Blood reduces rest urgency slightly at healthy HP
        near_boss = (ctx.total_floor % 16) >= 13
        need_heal = ctx.hp_ratio < (0.66 if near_boss else 0.56) or ctx.hp <= 28

        scored: list[tuple[dict, float]] = []
        for act in legal:
            rtype = classify_rest_action(act)
            if rtype == "rest":
                if need_heal:
                    sc = 85.0 + (1.0 - ctx.hp_ratio) * 40.0
                else:
                    sc = 20.0 + (1.0 - ctx.hp_ratio) * 25.0
            elif rtype == "smith":
                if best_upgrade <= -50.0:
                    sc = -20.0
                else:
                    sc = (
                        58.0
                        + best_upgrade * 0.7
                        - (45.0 if ctx.hp_ratio < 0.42 else 0.0)
                    )
            elif rtype == "dig":
                sc = 62.0 if not need_heal else 30.0
            elif rtype == "lift":
                sc = 64.0 if not need_heal else 28.0
            elif rtype == "toke":
                sc = (
                    60.0
                    if (
                        not need_heal
                        and (profile["curses_statuses"] > 0 or profile["strikes"] >= 3)
                    )
                    else 25.0
                )
            elif rtype == "recall":
                sc = 12.0
            else:
                sc = 15.0
            scored.append((act, sc))

        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        summary = "火堆决策：权衡回血与锻造收益"
        if best_act:
            rtype = classify_rest_action(best_act)
            if rtype == "rest":
                summary = f"火堆休息：当前血量偏低({ctx.hp}/{ctx.max_hp})，优先恢复"
            elif rtype == "smith":
                summary = f"火堆锻造：血量健康({ctx.hp}/{ctx.max_hp})，升级核心牌"
            else:
                summary = f"火堆操作：选择 {rtype}"

        return self._pick_scored(observation, scored, summary=summary)

    # ------------------------------------------------------------------
    # Event (with Anti-Loop Rule #3)
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict) -> AgentDecision:
        ctx = extract_context(observation)
        legal = observation.get("legalActions") or []
        event_data = ctx.event_data or {}
        event_sig = f"{event_data.get('id') or ''}:{str(event_data.get('description') or '')[:48]}"
        ev_key = (ctx.act_index, ctx.total_floor, event_sig)
        tried = self._event_tried_handles.get(ev_key, set())
        profile = self._analyze_deck(ctx)
        has_potion_slot = bool(ctx.open_potion_slots)

        scored: list[tuple[dict, float]] = []
        for act in legal:
            handle = str(act.get("handle") or "")
            if handle in tried:
                scored.append((act, -500.0))
                continue

            params = act.get("params") or {}
            text = " ".join(
                str(params.get(k) or "")
                for k in ("title", "label", "name", "description", "renderedDesc")
            )
            eff = parse_effect_text(text)

            sc = 6.0  # Neutral baseline (e.g., leave/proceed)
            if eff.obtain_relic:
                sc += 46.0
            if eff.upgrade_card:
                sc += 26.0
            if eff.remove_card:
                sc += (
                    26.0
                    if (profile["curses_statuses"] > 0 or profile["strikes"] > 0)
                    else 10.0
                )
            if eff.transform_card:
                sc += 16.0
            if eff.max_hp_gain > 0:
                sc += eff.max_hp_gain * 3.5
            if eff.heal > 0:
                sc += min(eff.heal, max(0, ctx.max_hp - ctx.hp)) * 1.9
            if eff.gold_gain > 0:
                sc += eff.gold_gain * 0.24
            if eff.obtain_potion and has_potion_slot:
                sc += 15.0
            if eff.obtain_card:
                sc += 9.0

            # Costs & risks
            if eff.hp_loss > 0:
                if eff.hp_loss >= ctx.hp:
                    sc -= 600.0
                elif ctx.hp - eff.hp_loss <= int(ctx.max_hp * 0.25):
                    sc -= 95.0 + eff.hp_loss * 2.5
                else:
                    sc -= eff.hp_loss * (1.5 if ctx.hp_ratio >= 0.72 else 2.6)
            if eff.max_hp_loss > 0:
                sc -= eff.max_hp_loss * 4.5
            if eff.gold_loss > 0:
                if eff.gold_loss > ctx.gold:
                    sc -= 300.0
                else:
                    sc -= eff.gold_loss * 0.22
            if eff.curse_risk:
                sc -= 38.0

            scored.append((act, sc))

        best_act = max(scored, key=lambda x: x[1])[0] if scored else None
        if best_act:
            self._event_tried_handles.setdefault(ev_key, set()).add(
                str(best_act.get("handle") or "")
            )

        summary = "事件决策：综合收益与血量风险选择最优项"
        if best_act:
            label = (
                (best_act.get("params") or {}).get("title")
                or (best_act.get("params") or {}).get("label")
                or "选项"
            )
            summary = f"事件选择：{label}"

        return self._pick_scored(observation, scored, summary=summary)

    # ------------------------------------------------------------------
    # Treasure, Act, and Other hooks
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict) -> AgentDecision:
        legal = observation.get("legalActions") or []
        scored = [
            (act, 100.0 if act.get("kind") == "treasure_open" else 10.0)
            for act in legal
        ]
        return self._pick_scored(
            observation, scored, summary="宝箱房间：开启宝箱获取遗物"
        )

    def decide_act(self, observation: dict) -> AgentDecision:
        legal = observation.get("legalActions") or []
        scored = [
            (act, 100.0 if act.get("kind") == "act_proceed" else 10.0) for act in legal
        ]
        return self._pick_scored(observation, scored, summary="章节推进：进入下一阶段")

    def decide_other(self, observation: dict) -> AgentDecision:
        legal = observation.get("legalActions") or []
        scored = [(act, 10.0 - idx * 0.1) for idx, act in enumerate(legal)]
        return self._pick_scored(observation, scored, summary="通用阶段：执行合法动作")

    # ------------------------------------------------------------------
    # Selection screen hook (intent-aware across all 5 screen families)
    # ------------------------------------------------------------------

    def decide_selection(self, observation: dict, scope: dict) -> AgentDecision:
        ctx = extract_context(observation)
        intent = classify_selection_intent(scope)
        candidates = scope.get("candidates") or []
        screen = str(scope.get("screen") or "")
        profile = self._analyze_deck(ctx)

        scored_indices: list[tuple[int, float]] = []
        for cand in candidates:
            if not isinstance(cand, dict) or not isinstance(cand.get("index"), int):
                continue
            idx = cand["index"]
            if screen == "NChooseABundleSelectionScreen" or intent == "bundle":
                desc = str(
                    cand.get("renderedDesc")
                    or cand.get("description")
                    or cand.get("title")
                    or ""
                )
                eff = parse_effect_text(desc)
                val = (
                    (40.0 if eff.obtain_relic else 0.0)
                    + (22.0 if eff.upgrade_card else 0.0)
                    + (20.0 if eff.remove_card else 0.0)
                    + eff.gold_gain * 0.25
                    + eff.max_hp_gain * 3.0
                    + eff.heal * 1.5
                    - (35.0 if eff.curse_risk else 0.0)
                    - eff.hp_loss * 2.0
                )
            elif intent == "upgrade":
                val = self._upgrade_value(cand)
            elif intent in ("remove", "transform"):
                val = self._removal_value(cand)
            elif intent in ("discard", "exhaust"):
                # Prefer discarding/exhausting curses, statuses, unplayable, or weak/unaffordable cards
                feat = parse_card_features(cand)
                val = self._removal_value(cand)
                if ctx.in_combat and feat.energy_cost > ctx.energy:
                    val += 22.0
                if feat.exhausts:
                    val += 6.0
                if (feat.card_type or "").lower() == "power":
                    val -= 25.0
            elif intent in ("retain", "return", "choose", "play", "copy"):
                val = self._score_card_for_deck(cand, profile, ctx)
                if ctx.in_combat:
                    feat = parse_card_features(cand)
                    val += feat.total_damage * 0.8 + feat.block * 0.7 + feat.draw * 6.0
            else:
                val = self._score_card_for_deck(cand, profile, ctx)

            scored_indices.append((idx, val))

        scored_indices.sort(key=lambda item: (-item[1], item[0]))
        ranked = [idx for idx, _ in scored_indices]

        prefer_min = intent in ("remove", "transform", "discard", "exhaust")
        prefer_cancel = False
        if (
            scope.get("cancelable")
            and intent in ("remove", "discard", "exhaust")
            and scored_indices
        ):
            if scored_indices[0][1] < 15.0:
                prefer_cancel = True

        intent_zh = {
            "upgrade": "升级",
            "remove": "移除",
            "transform": "变化",
            "discard": "弃置",
            "exhaust": "消耗",
            "retain": "保留",
            "return": "取回",
            "choose": "选择",
            "bundle": "组合奖励",
        }.get(intent, "筛选")

        return make_selection_decision(
            scope,
            ranked,
            prefer_cancel=prefer_cancel,
            prefer_min=prefer_min,
            summary=f"选择界面({intent_zh})：按铁甲A0价值排序选取目标",
        )


ALGORITHMS = {
    "ironclad_a0_gemini_4_neon": (
        lambda params: IroncladA0Gemini4NeonBot(),
        {
            "display_name": "铁甲A0 · Gemini-4-Neon",
            "family": "Ironclad-A0",
            "color": "#22d3ee",
            "version": "1.0.0",
            "description": "铁甲战士A0专用策略：融合斩杀与格挡经济、燃烧之血续航评估、卡组画像构筑、全图DAG路线规划与反死循环状态机。",
        },
    ),
}
