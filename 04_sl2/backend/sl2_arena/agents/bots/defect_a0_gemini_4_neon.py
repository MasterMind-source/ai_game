"""SL2 Arena Bot: DEFECT A0 — Gemini-4-Neon.

Specialization Profile
======================
- Character / Ascension: DEFECT, Ascension 0
- Starting Relic: Cracked Core (channels 1 Lightning orb at the start of combat)
- Combat Economy:
  * Budget 3 base orb slots (expanded via Capacitor/Inserter), passive end-of-turn
    triggers, and FIFO evoke order.
  * Subtract expected Frost passive block (including Focus and Loop stacks) from
    incoming damage before spending energy on manual Block cards.
  * Track frontmost orb value before playing Dualcast, Multi-Cast, Recursion,
    or evoking via channel overflow; avoid wasting evoke cards with 0 orbs.
- Scaling Plan:
  * Primary axis: Focus (Defragment, Biased Cognition, Consume with extra slots)
    paired with Frost generation (Glacier, Coolheaded, Chill, Cold Snap) and
    orb slot / passive amplification (Capacitor, Loop, Echo Form, Electrodynamics).
  * Secondary axis: Efficient draw/energy cycling (Compile Driver, Skim, Seek,
    Hologram, Turbo, Aggregate) and Act 1 frontloaded orb attacks (Ball Lightning,
    Doom and Gloom, Sunder, Sweeping Beam).
- Route Appetite:
  * High HP (>=68%): pursue Elites, RestSites (for high-value Defect upgrades),
    Treasure, and Shops when gold >= 150.
  * Mid HP (45%-68%): balanced path prioritizing RestSites ahead of Elites.
  * Low HP (<45%): prioritize RestSites, Unknown, and Treasure while avoiding Elites.
- Healing / Removal / Upgrade Priorities:
  * Rest when HP < 52% (or < 65% immediately before an Act boss/late elite).
  * Upgrade priority: Zap, Dualcast, Defragment, Biased Cognition, Fission, Seek,
    Coolheaded, Glacier, Hologram, Capacitor, Loop, Echo Form, Ball Lightning.
  * Removal priority: Curses > Statuses > unupgraded Strikes > excess Defends.
- Consumable Policy:
  * Save combat potions for Bosses, Elites, lethal lines, or turns with heavy
    unblocked damage; deploy Focus/Capacity/Power/Dexterity potions early in
    major fights; never drop potions unnecessarily.
- Selection-Screen Intent:
  * Handles NPlayerHand, NCardGridSelectionScreen, NCombatPileCardSelectScreen,
    NChooseACardSelectionScreen, and NChooseABundleSelectionScreen with intent-
    specific ranking (upgrade, remove/exhaust/discard, transform, copy/fetch/choose).

In-Combat vs Out-of-Combat Priorities
-------------------------------------
- In-Combat: Lethal check -> survival/Frost stabilization -> Focus/Power setup
  (respecting Artifact + Biased Cognition and Echo Form ordering) -> high-value
  evokes & orb cycling -> clean turn end without harmful self-sabotage.
- Out-of-Combat: Anti-loop safe progression -> lean deck discipline (skip weak
  cards once deck is established) -> Focus/Frost/Draw synergy -> HP-calibrated
  map routing and shop economy.
"""

from __future__ import annotations

import math
from typing import Any, Iterable

from sl2_arena.agents.sdk import (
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
    deterministic_rng,
    effective_hp,
    enemy_incoming_damage,
    extract_context,
    make_selection_decision,
    parse_card_features,
    parse_effect_text,
    safe_fallback_decision,
    target_enemy_for_action,
    unblocked_damage,
)

# ---------------------------------------------------------------------------
# DEFECT A0 Card, Upgrade, Relic, and Potion Knowledge Tables
# ---------------------------------------------------------------------------

CARD_PICK_TIERS: dict[str, float] = {
    # S-tier Focus, Frost, Scaling, and Premium Utility
    "biased_cognition": 96.0,
    "defragment": 94.0,
    "echo_form": 93.0,
    "seek": 92.0,
    "glacier": 91.0,
    "electrodynamics": 90.0,
    "core_surge": 88.0,
    "fission": 87.0,
    "self_repair": 86.0,
    "capacitor": 85.0,
    "coolheaded": 84.0,
    "ball_lightning": 83.0,
    "cold_snap": 82.0,
    "loop": 82.0,
    "hologram": 81.0,
    "compile_driver": 80.0,
    "skim": 79.0,
    "chill": 79.0,
    "equilibrium": 78.0,
    "charge_battery": 78.0,
    "genetic_algorithm": 78.0,
    "buffer": 77.0,
    "sunder": 76.0,
    "doom_and_gloom": 76.0,
    "go_for_the_eyes": 75.0,
    "reinforced_body": 74.0,
    "sweeping_beam": 73.0,
    "turbo": 72.0,
    "ftl": 72.0,
    "beam_cell": 71.0,
    "boot_sequence": 71.0,
    "consume": 70.0,
    "heatsinks": 70.0,
    "recycle": 70.0,
    "aggregate": 69.0,
    "bullseye": 69.0,
    "static_discharge": 68.0,
    "darkness": 67.0,
    "hyperbeam": 67.0,
    "creative_ai": 66.0,
    "rainbow": 66.0,
    "storm": 66.0,
    "overclock": 65.0,
    "streamline": 65.0,
    "melter": 65.0,
    "reboot": 65.0,
    "tempest": 64.0,
    "multi_cast": 64.0,
    "barrage": 64.0,
    "leap": 63.0,
    "auto_shields": 63.0,
    "steam_barrier": 62.0,
    "recursion": 62.0,
    "fusion": 61.0,
    "double_energy": 61.0,
    "machine_learning": 61.0,
    "white_noise": 60.0,
    "all_for_one": 60.0,
    "rip_and_tear": 59.0,
    "rebound": 59.0,
    "blizzard": 58.0,
    "meteor_strike": 58.0,
    "amplify": 57.0,
    "stack": 55.0,
    "chaos": 55.0,
    "force_field": 55.0,
    "scrape": 52.0,
    "claw": 50.0,
    "hello_world": 50.0,
    "reprogram": 42.0,
    "thunder_strike": 46.0,
    "sundered": 60.0,
    "zap": 64.0,
    "dualcast": 66.0,
    "strike": 18.0,
    "defend": 28.0,
}

UPGRADE_PRIORITY: dict[str, float] = {
    "fission": 98.0,
    "defragment": 95.0,
    "biased_cognition": 94.0,
    "seek": 93.0,
    "zap": 90.0,
    "dualcast": 89.0,
    "coolheaded": 88.0,
    "hologram": 87.0,
    "capacitor": 86.0,
    "loop": 86.0,
    "echo_form": 85.0,
    "glacier": 84.0,
    "electrodynamics": 84.0,
    "self_repair": 83.0,
    "ball_lightning": 82.0,
    "sunder": 82.0,
    "doom_and_gloom": 81.0,
    "recycle": 81.0,
    "chill": 80.0,
    "cold_snap": 79.0,
    "skim": 79.0,
    "compile_driver": 78.0,
    "buffer": 78.0,
    "equilibrium": 77.0,
    "charge_battery": 77.0,
    "consume": 77.0,
    "core_surge": 76.0,
    "darkness": 76.0,
    "sweeping_beam": 75.0,
    "go_for_the_eyes": 75.0,
    "beam_cell": 74.0,
    "turbo": 74.0,
    "hyperbeam": 74.0,
    "streamline": 73.0,
    "bullseye": 73.0,
    "reinforced_body": 73.0,
    "ftl": 72.0,
    "heatsinks": 72.0,
    "static_discharge": 71.0,
    "recursion": 71.0,
    "rainbow": 70.0,
    "melter": 70.0,
    "defend": 34.0,
    "strike": 22.0,
}

FROST_CARDS = {
    "glacier",
    "coolheaded",
    "cold_snap",
    "chill",
    "rainbow",
}

LIGHTNING_CARDS = {
    "ball_lightning",
    "zap",
    "electrodynamics",
    "tempest",
    "storm",
    "static_discharge",
    "rainbow",
}

DARK_CARDS = {
    "darkness",
    "doom_and_gloom",
    "rainbow",
}

FOCUS_OR_SLOT_CARDS = {
    "defragment",
    "biased_cognition",
    "consume",
    "capacitor",
    "loop",
    "echo_form",
    "electrodynamics",
}

EVOKE_CARDS = {
    "dualcast",
    "multi_cast",
    "fission",
    "recursion",
}

PREMIUM_RELIC_KEYWORDS = (
    "focus",
    "orb",
    "slot",
    "frost",
    "lightning",
    "capacitor",
    "data disk",
    "cables",
    "emotion chip",
    "inserter",
    "frozen core",
    "symbiotic",
    "helix",
    "bag of preparation",
    "lantern",
    "orichalcum",
    "incense",
    "horn cleat",
    "captain",
    "mummified",
    "orange pellets",
    "clockwork",
    "energy",
    "集中",
    "充能球",
    "栏位",
    "冰霜",
    "闪电",
    "能量",
)


# ---------------------------------------------------------------------------
# Pure Helper Functions
# ---------------------------------------------------------------------------


def _norm_key(raw: Any) -> str:
    """Normalize an ID or display name into a snake_case lookup key."""
    if not raw:
        return ""
    text = str(raw).strip().lower()
    if ":" in text:
        text = text.split(":")[-1]
    for suffix in ("_defect", "_blue", "+"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    chars = []
    prev_sep = False
    for ch in text:
        if ch.isalnum():
            chars.append(ch)
            prev_sep = False
        else:
            if not prev_sep and chars:
                chars.append("_")
                prev_sep = True
    return "".join(chars).strip("_")


def _card_key(card: dict[str, Any] | None) -> str:
    """Resolve a canonical lookup key from a card dictionary."""
    if not isinstance(card, dict):
        return ""
    for field in ("id", "cardId", "name", "title"):
        val = card.get(field)
        if val:
            key = _norm_key(val)
            if key:
                return key
    return ""


def _card_text(card: dict[str, Any] | None) -> str:
    """Extract lowercase rendered description text from a card dictionary."""
    if not isinstance(card, dict):
        return ""
    parts = [
        str(card.get("renderedDesc") or ""),
        str(card.get("description") or ""),
        str(card.get("name") or ""),
    ]
    return " ".join(parts).lower()


def _is_upgraded(card: dict[str, Any] | None) -> bool:
    if not isinstance(card, dict):
        return False
    upg = card.get("upgrade", card.get("upgrades", card.get("upgraded", 0)))
    if isinstance(upg, bool):
        return upg
    try:
        if int(upg or 0) > 0:
            return True
    except (TypeError, ValueError):
        pass
    name = str(card.get("name") or "")
    return name.endswith("+")


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or isinstance(val, bool):
            return default
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        out = float(val)
        return out if math.isfinite(out) else default
    except (TypeError, ValueError):
        return default


def _extract_powers(entity: dict[str, Any] | None) -> dict[str, int]:
    """Extract normalized power stacks from a player or enemy dictionary."""
    powers: dict[str, int] = {}
    if not isinstance(entity, dict):
        return powers
    raw_powers = entity.get("powers") or ()
    if not isinstance(raw_powers, Iterable):
        return powers
    for item in raw_powers:
        if not isinstance(item, dict):
            continue
        key = _norm_key(item.get("id") or item.get("name") or item.get("powerId"))
        if not key:
            continue
        amount = _safe_int(
            item.get("amount", item.get("stacks", item.get("value", 1))),
            1,
        )
        powers[key] = powers.get(key, 0) + amount
    return powers


def _power_amount(powers: dict[str, int], *names: str) -> int:
    total = 0
    for key, val in powers.items():
        for name in names:
            if name in key:
                total += val
                break
    return total


def _orb_kind(orb: Any) -> str:
    """Classify an orb entry as lightning, frost, dark, plasma, or empty."""
    if not isinstance(orb, dict):
        text = str(orb or "").lower()
        for kind in ("lightning", "frost", "dark", "plasma"):
            if kind in text:
                return kind
        return "empty"
    if orb.get("empty") is True:
        return "empty"
    raw = " ".join(
        str(orb.get(k) or "") for k in ("type", "id", "orbId", "name", "kind")
    ).lower()
    if not raw or "empty" in raw or "空" in raw:
        return "empty"
    if "frost" in raw or "冰霜" in raw:
        return "frost"
    if "lightning" in raw or "闪电" in raw:
        return "lightning"
    if "dark" in raw or "黑暗" in raw:
        return "dark"
    if "plasma" in raw or "等离子" in raw:
        return "plasma"
    return "other"


def _analyze_orbs(ctx: GameContext, focus: int, loop_stacks: int) -> dict[str, Any]:
    """Summarize orb slots, active orbs, evoke order, and passive end-of-turn output."""
    raw_orbs = list(ctx.orbs or ())
    total_slots = len(raw_orbs)
    active: list[tuple[str, dict[str, Any]]] = []
    counts = {"lightning": 0, "frost": 0, "dark": 0, "plasma": 0, "other": 0}
    frost_passive = 0
    lightning_passive = 0

    for orb in raw_orbs:
        kind = _orb_kind(orb)
        if kind == "empty":
            continue
        orb_dict = orb if isinstance(orb, dict) else {}
        active.append((kind, orb_dict))
        counts[kind] = counts.get(kind, 0) + 1
        if kind == "frost":
            passive_amt = _safe_int(
                orb_dict.get("passiveAmount", orb_dict.get("passive")),
                max(0, 2 + focus),
            )
            frost_passive += max(0, passive_amt)
        elif kind == "lightning":
            passive_amt = _safe_int(
                orb_dict.get("passiveAmount", orb_dict.get("passive")),
                max(0, 3 + focus),
            )
            lightning_passive += max(0, passive_amt)

    front_kind = active[0][0] if active else "empty"
    front_orb = active[0][1] if active else {}
    front_evoke_dmg = 0
    front_evoke_block = 0
    front_evoke_energy = 0

    if front_kind == "frost":
        front_evoke_block = max(
            0,
            _safe_int(
                front_orb.get("evokeAmount", front_orb.get("evoke")),
                max(0, 5 + focus),
            ),
        )
        if loop_stacks > 0:
            frost_passive += loop_stacks * max(0, 2 + focus)
    elif front_kind == "lightning":
        front_evoke_dmg = max(
            0,
            _safe_int(
                front_orb.get("evokeAmount", front_orb.get("evoke")),
                max(0, 8 + focus),
            ),
        )
        if loop_stacks > 0:
            lightning_passive += loop_stacks * max(0, 3 + focus)
    elif front_kind == "dark":
        front_evoke_dmg = max(
            0,
            _safe_int(
                front_orb.get("evokeAmount", front_orb.get("evoke")),
                max(6, 6 + focus),
            ),
        )
    elif front_kind == "plasma":
        front_evoke_energy = max(
            1,
            _safe_int(front_orb.get("evokeAmount", front_orb.get("evoke")), 2),
        )

    if total_slots == 0:
        # Fallback if observation omits empty slot entries
        total_slots = max(3, len(active))

    empty_slots = max(0, total_slots - len(active))
    distinct_types = sum(1 for k, v in counts.items() if k != "other" and v > 0)

    return {
        "total_slots": total_slots,
        "active_count": len(active),
        "empty_slots": empty_slots,
        "will_evoke": empty_slots == 0 and len(active) > 0,
        "counts": counts,
        "distinct_types": distinct_types,
        "front_kind": front_kind,
        "front_evoke_dmg": front_evoke_dmg,
        "front_evoke_block": front_evoke_block,
        "front_evoke_energy": front_evoke_energy,
        "frost_passive_block": frost_passive,
        "lightning_passive_dmg": lightning_passive,
    }


def _card_channels(card: dict[str, Any], text: str) -> dict[str, int]:
    """Estimate orb channeling counts for a Defect card."""
    key = _card_key(card)
    out = {"frost": 0, "lightning": 0, "dark": 0, "plasma": 0}
    if key == "glacier":
        out["frost"] = 2
    elif key in ("coolheaded", "cold_snap"):
        out["frost"] = 1
    elif key == "chill":
        out["frost"] = 1
    elif key in ("ball_lightning", "zap"):
        out["lightning"] = 1
    elif key == "electrodynamics":
        out["lightning"] = 3 if _is_upgraded(card) else 2
    elif key == "rainbow":
        out["lightning"] = 1
        out["frost"] = 1
        out["dark"] = 1
    elif key in ("darkness", "doom_and_gloom"):
        out["dark"] = 1
    elif key in ("fusion", "meteor_strike"):
        out["plasma"] = 3 if key == "meteor_strike" else 1
    else:
        if "frost" in text or "冰霜" in text:
            out["frost"] += 1
        if "lightning" in text or "闪电" in text:
            out["lightning"] += 1
        if "dark" in text or "黑暗" in text:
            out["dark"] += 1
        if "plasma" in text or "等离子" in text:
            out["plasma"] += 1
    return out


def _estimate_attack_damage(
    feat: CardFeatures,
    player_powers: dict[str, int],
    target: dict[str, Any] | None,
) -> float:
    """Estimate single-target attack damage accounting for Strength, Weak, and Vulnerable."""
    if feat.total_damage <= 0:
        return 0.0
    hits = max(1, feat.hits)
    base_per_hit = feat.damage if feat.damage > 0 else (feat.total_damage / hits)
    strength = _power_amount(player_powers, "strength")
    dmg = max(0.0, (base_per_hit + strength) * hits)
    if _power_amount(player_powers, "weak") > 0:
        dmg *= 0.75
    if target is not None:
        t_powers = _extract_powers(target)
        if _power_amount(t_powers, "vulnerable") > 0:
            dmg *= 1.5
    return dmg


def _is_boss_or_elite(ctx: GameContext) -> tuple[bool, bool]:
    room = str(ctx.room_type or "").lower()
    enc = str(ctx.encounter_id or "").lower()
    is_boss = "boss" in room or "boss" in enc
    is_elite = "elite" in room or "elite" in enc
    if not is_boss and not is_elite and ctx.living_enemies:
        max_hp = max(
            _safe_int(e.get("maxHp", e.get("hp", 0))) for e in ctx.living_enemies
        )
        if ctx.act_index == 0 and max_hp >= 180:
            is_boss = True
        elif ctx.act_index == 1 and max_hp >= 260:
            is_boss = True
        elif ctx.act_index >= 2 and max_hp >= 300:
            is_boss = True
    return is_boss, is_elite


def _analyze_deck(master_deck: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Compute lightweight composition counts for Defect deck-building decisions."""
    stats = {
        "size": 0,
        "strikes": 0,
        "defends": 0,
        "curses": 0,
        "frost": 0,
        "lightning": 0,
        "dark": 0,
        "focus_slots": 0,
        "aoe": 0,
        "draw": 0,
        "attacks": 0,
        "skills": 0,
        "powers": 0,
        "claws": 0,
    }
    for card in master_deck or ():
        if not isinstance(card, dict):
            continue
        stats["size"] += 1
        key = _card_key(card)
        ctype = str(card.get("type") or card.get("cardType") or "").lower()
        text = _card_text(card)
        if "curse" in ctype or "status" in ctype:
            stats["curses"] += 1
        elif "attack" in ctype:
            stats["attacks"] += 1
        elif "power" in ctype:
            stats["powers"] += 1
        elif "skill" in ctype:
            stats["skills"] += 1

        if key == "strike":
            stats["strikes"] += 1
        elif key == "defend":
            stats["defends"] += 1
        elif key == "claw":
            stats["claws"] += 1

        if key in FROST_CARDS or "frost" in text or "冰霜" in text:
            stats["frost"] += 1
        if key in LIGHTNING_CARDS or "lightning" in text or "闪电" in text:
            stats["lightning"] += 1
        if key in DARK_CARDS or "dark" in text or "黑暗" in text:
            stats["dark"] += 1
        if (
            key in FOCUS_OR_SLOT_CARDS
            or "focus" in text
            or "集中" in text
            or "orb slot" in text
        ):
            stats["focus_slots"] += 1
        if (
            key
            in (
                "electrodynamics",
                "sweeping_beam",
                "doom_and_gloom",
                "hyperbeam",
                "blizzard",
            )
            or "all enemies" in text
            or "所有敌人" in text
        ):
            stats["aoe"] += 1
        if (
            key
            in (
                "skim",
                "coolheaded",
                "compile_driver",
                "seek",
                "overclock",
                "sweeping_beam",
                "ftl",
                "reboot",
            )
            or "draw" in text
            or "抽" in text
        ):
            stats["draw"] += 1
    return stats


# ---------------------------------------------------------------------------
# Bot Implementation
# ---------------------------------------------------------------------------


class DefectA0Gemini4NeonBot(BaseArenaBot):
    """DEFECT Ascension 0 specialist bot focused on Frost, Focus, and evoke tempo."""

    def __init__(self) -> None:
        super().__init__()
        self._seed: str = ""
        self._card_feature_cache: dict[tuple[str, bool, str], CardFeatures] = {}
        self._skipped_card_reward_floors: set[tuple[int, int]] = set()
        self._skipped_card_reward_handles: set[tuple[int, int, str]] = set()
        self._last_opened_card_reward: tuple[int, int, str] | None = None
        self._attempted_screen_actions: dict[tuple[Any, ...], dict[str, int]] = {}
        self._shop_actions_per_floor: dict[tuple[int, int], int] = {}

    def on_run_start(self, seed: str) -> None:
        """Reset all per-run deterministic state cleanly."""
        self._seed = str(seed or "")
        self._card_feature_cache.clear()
        self._skipped_card_reward_floors.clear()
        self._skipped_card_reward_handles.clear()
        self._last_opened_card_reward = None
        self._attempted_screen_actions.clear()
        self._shop_actions_per_floor.clear()

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _features(self, card: dict[str, Any] | None) -> CardFeatures:
        if not isinstance(card, dict):
            return parse_card_features({})
        key = _card_key(card)
        upgraded = _is_upgraded(card)
        desc = str(card.get("renderedDesc") or card.get("description") or "")
        cache_key = (key, upgraded, desc)
        cached = self._card_feature_cache.get(cache_key)
        if cached is not None:
            return cached
        feat = parse_card_features(card)
        if len(self._card_feature_cache) < 512:
            self._card_feature_cache[cache_key] = feat
        return feat

    def _action_key(self, action: dict[str, Any]) -> str:
        handle = action.get("handle")
        if handle:
            return f"{action.get('kind', '')}:{handle}"
        params = action.get("params") or {}
        ident = (
            params.get("id")
            or params.get("choiceId")
            or params.get("entryType")
            or params.get("type")
            or action.get("actionId")
        )
        return f"{action.get('kind', '')}:{ident}"

    def _screen_signature(
        self, ctx: GameContext, legal_actions: list[dict[str, Any]]
    ) -> tuple[Any, ...]:
        event_id = ""
        if isinstance(ctx.event_data, dict):
            event_id = str(
                ctx.event_data.get("id") or ctx.event_data.get("title") or ""
            )
        action_sig = tuple(self._action_key(a) for a in legal_actions[:12])
        return (
            ctx.awaiting,
            ctx.act_index,
            ctx.total_floor,
            ctx.room_type,
            event_id,
            action_sig,
        )

    def _attempts_for(self, sig: tuple[Any, ...], action: dict[str, Any]) -> int:
        return self._attempted_screen_actions.get(sig, {}).get(
            self._action_key(action), 0
        )

    def _record_attempt(self, sig: tuple[Any, ...], action: dict[str, Any]) -> None:
        bucket = self._attempted_screen_actions.setdefault(sig, {})
        key = self._action_key(action)
        bucket[key] = bucket.get(key, 0) + 1

    def _finalize_action(
        self,
        observation: dict[str, Any],
        scored_pairs: list[tuple[dict[str, Any], float]],
        summary: str,
        thinking: str = "",
    ) -> AgentDecision:
        """Rank legal actions descending, keep top 3 distinct candidates, and call choose_action."""
        legal_actions = list(observation.get("legalActions") or ())
        if not legal_actions:
            return safe_fallback_decision(
                observation, reason="无可用合法动作，执行安全兜底"
            )

        decision_seq = _safe_int(observation.get("decisionSeq"), 0)
        rng = deterministic_rng(self._seed, decision_seq, salt="tie_break")

        best_by_id: dict[int, tuple[dict[str, Any], float]] = {}
        for action, raw_score in scored_pairs:
            if not isinstance(action, dict) or "actionId" not in action:
                continue
            aid = _safe_int(action.get("actionId"), -1)
            if aid < 0:
                continue
            score = _safe_float(raw_score, 0.0)
            prev = best_by_id.get(aid)
            if prev is None or score > prev[1]:
                best_by_id[aid] = (action, score)

        # Ensure every legal action is represented so we always supply 3 distinct candidates when >= 3 exist.
        for idx, action in enumerate(legal_actions):
            if not isinstance(action, dict) or "actionId" not in action:
                continue
            aid = _safe_int(action.get("actionId"), -1)
            if aid >= 0 and aid not in best_by_id:
                best_by_id[aid] = (action, -5000.0 - float(idx))

        ranked = sorted(
            best_by_id.values(),
            key=lambda pair: (
                pair[1],
                rng.random() * 1e-6,
                -_safe_int(pair[0].get("actionId"), 0),
            ),
            reverse=True,
        )

        if not ranked:
            return safe_fallback_decision(
                observation, reason="候选动作评分列表为空，执行安全兜底"
            )

        target_count = 3 if len(legal_actions) >= 3 else len(legal_actions)
        top_scored = [
            (a, round(_safe_float(s, 0.0), 3)) for a, s in ranked[:target_count]
        ]
        chosen = top_scored[0][0]
        return choose_action(
            chosen, summary=summary, thinking=thinking, scored=top_scored
        )

    # ------------------------------------------------------------------
    # Combat Hook
    # ------------------------------------------------------------------

    def decide_combat(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="战斗阶段无合法动作")

            player = observation.get("player") or {}
            player_powers = _extract_powers(player)
            focus = _power_amount(player_powers, "focus")
            dexterity = _power_amount(player_powers, "dexterity")
            artifact = _power_amount(player_powers, "artifact")
            loop_stacks = _power_amount(player_powers, "loop")
            echo_active = _power_amount(player_powers, "echo") > 0
            electrodynamics_active = _power_amount(player_powers, "electro") > 0

            orbs = _analyze_orbs(ctx, focus, loop_stacks)
            living = list(ctx.living_enemies or ())
            is_boss, is_elite = _is_boss_or_elite(ctx)

            raw_unblocked = unblocked_damage(player, living)
            effective_unblocked = max(0, raw_unblocked - orbs["frost_passive_block"])
            total_enemy_hp = sum(max(1, effective_hp(e)) for e in living)
            num_enemies = len(living)

            # Check if hand has Core Surge + Biased Cognition synergy or high-value Power for Echo Form
            hand_keys = {_card_key(c) for c in (ctx.hand or ()) if isinstance(c, dict)}
            has_core_surge_in_hand = "core_surge" in hand_keys and ctx.energy >= 2
            has_big_play_in_hand = any(
                _card_key(c)
                in (
                    "echo_form",
                    "defragment",
                    "biased_cognition",
                    "electrodynamics",
                    "glacier",
                    "capacitor",
                    "sunder",
                    "self_repair",
                )
                and _safe_int(c.get("energyCost"), 1) <= ctx.energy
                for c in (ctx.hand or ())
                if isinstance(c, dict)
            )

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                kind = str(action.get("kind") or "")
                aid = _safe_int(action.get("actionId"), -1)

                if kind == "play_card":
                    score, reason = self._score_play_card(
                        ctx=ctx,
                        action=action,
                        player_powers=player_powers,
                        focus=focus,
                        dexterity=dexterity,
                        artifact=artifact,
                        echo_active=echo_active,
                        electrodynamics_active=electrodynamics_active,
                        orbs=orbs,
                        living=living,
                        is_boss=is_boss,
                        is_elite=is_elite,
                        raw_unblocked=raw_unblocked,
                        effective_unblocked=effective_unblocked,
                        total_enemy_hp=total_enemy_hp,
                        num_enemies=num_enemies,
                        has_core_surge_in_hand=has_core_surge_in_hand,
                        has_big_play_in_hand=has_big_play_in_hand,
                    )
                    scored.append((action, score))
                    reasons[aid] = reason

                elif kind == "use_potion":
                    score, reason = self._score_use_potion(
                        ctx=ctx,
                        action=action,
                        living=living,
                        is_boss=is_boss,
                        is_elite=is_elite,
                        effective_unblocked=effective_unblocked,
                        total_enemy_hp=total_enemy_hp,
                    )
                    scored.append((action, score))
                    reasons[aid] = reason

                elif kind == "end_turn":
                    # Slightly positive baseline so harmful or zero-value plays are skipped.
                    end_score = 1.5
                    if ctx.energy == 0:
                        end_score = 3.0
                    scored.append((action, end_score))
                    if orbs["frost_passive_block"] > 0:
                        reasons[aid] = (
                            f"结束回合，依靠冰霜球被动提供 {orbs['frost_passive_block']} 点格挡"
                        )
                    else:
                        reasons[aid] = "无更高收益手牌，结束当前回合"

                elif kind == "drop_potion":
                    scored.append((action, -200.0))
                    reasons[aid] = "战斗中避免丢弃药水"

                else:
                    scored.append((action, -50.0))
                    reasons[aid] = "次优战斗动作"

            best_action = max(scored, key=lambda x: x[1])[0]
            best_aid = _safe_int(best_action.get("actionId"), -1)
            summary = reasons.get(best_aid, "执行当前最优战斗动作")
            thinking = (
                f"HP={ctx.hp}/{ctx.max_hp} E={ctx.energy} Focus={focus} "
                f"Orbs={orbs['active_count']}/{orbs['total_slots']} "
                f"Unblk={effective_unblocked}(raw {raw_unblocked})"
            )
            return self._finalize_action(
                observation, scored, summary=summary, thinking=thinking
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="战斗决策异常，执行安全兜底"
            )

    def _score_play_card(
        self,
        *,
        ctx: GameContext,
        action: dict[str, Any],
        player_powers: dict[str, int],
        focus: int,
        dexterity: int,
        artifact: int,
        echo_active: bool,
        electrodynamics_active: bool,
        orbs: dict[str, Any],
        living: list[dict[str, Any]],
        is_boss: bool,
        is_elite: bool,
        raw_unblocked: int,
        effective_unblocked: int,
        total_enemy_hp: int,
        num_enemies: int,
        has_core_surge_in_hand: bool,
        has_big_play_in_hand: bool,
    ) -> tuple[float, str]:
        card = card_for_action(ctx, action) or {}
        feat = self._features(card)
        key = _card_key(card)
        text = _card_text(card)
        card_name = str(card.get("name") or key or "卡牌")
        target = target_enemy_for_action(ctx, action)

        if feat.unplayable:
            return -100.0, f"跳过不可打出的 {card_name}"

        cost = max(0, feat.energy_cost if not feat.is_x_cost else ctx.energy)
        score = 8.0
        reason = f"打出 {card_name}"

        # --------------------------------------------------------------
        # 1. Special DEFECT Card Rules & Anti-Sabotage Guards
        # --------------------------------------------------------------
        if key == "auto_shields":
            if ctx.block > 0:
                return -25.0, "已有格挡，跳过自动护盾避免浪费费用"

        if key in ("dualcast", "multi_cast", "recursion", "fission"):
            if orbs["active_count"] == 0:
                return -30.0, f"当前无充能球，跳过 {card_name}"

        if key == "barrage" and orbs["active_count"] == 0:
            return -20.0, "当前无充能球，跳过弹幕"

        if key == "consume" and orbs["total_slots"] <= 1:
            return -25.0, "仅剩 1 个球栏，跳过消耗避免失去充能能力"

        if key == "biased_cognition":
            if has_core_surge_in_hand and artifact <= 0:
                # Delay Biased Cognition until Core Surge is played first
                score -= 35.0
                reason = "等待先打出核心电涌获取人工制品再开偏差认知"
            elif artifact > 0:
                score += 85.0
                reason = "配合人工制品打出偏差认知，无副作用获得高额集中"
            elif is_boss and total_enemy_hp > 110 and ctx.turn <= 3:
                # Caution on early turns of long boss fights without Artifact
                score -= 12.0
                reason = "Boss战前期谨慎使用偏差认知以防集中跌落"
            else:
                score += 68.0
                reason = "打出偏差认知爆发集中，快速终结战斗"

        if key == "core_surge" and "biased_cognition" in {
            _card_key(c) for c in (ctx.hand or ()) if isinstance(c, dict)
        }:
            score += 45.0
            reason = "优先打出核心电涌获取人工制品，衔接偏差认知"

        if key == "hyperbeam":
            if (
                num_enemies == 1
                and total_enemy_hp > 45
                and (orbs["active_count"] >= 2 or focus >= 2)
            ):
                score -= 35.0
                reason = "依赖集中与充能球的长线战斗，谨慎使用超能光束"
            elif num_enemies >= 2:
                score += 24.0 * num_enemies
                reason = "打出超能光束清场压低群体血线"

        if key == "go_for_the_eyes":
            if target is not None and enemy_incoming_damage(target) > 0:
                score += 24.0 + min(18.0, enemy_incoming_damage(target) * 0.5)
                reason = "打出目击弱点施加虚弱，显著降低敌方本回合伤害"
            else:
                score -= 6.0

        # --------------------------------------------------------------
        # 2. Damage & Lethal Evaluation
        # --------------------------------------------------------------
        est_dmg = _estimate_attack_damage(feat, player_powers, target)
        if key == "barrage":
            est_dmg = max(
                est_dmg,
                (4 + _power_amount(player_powers, "strength")) * orbs["active_count"],
            )
        elif key == "sunder":
            est_dmg = max(est_dmg, 32.0 if _is_upgraded(card) else 24.0)

        if feat.is_aoe or key in (
            "sweeping_beam",
            "doom_and_gloom",
            "hyperbeam",
            "blizzard",
        ):
            aoe_kills = 0
            aoe_total = 0.0
            for enemy in living:
                e_dmg = _estimate_attack_damage(feat, player_powers, enemy)
                e_hp = effective_hp(enemy)
                aoe_total += min(e_dmg, float(e_hp))
                if e_dmg >= e_hp:
                    aoe_kills += 1
            score += aoe_total * 1.15
            if aoe_kills >= num_enemies and num_enemies > 0:
                score += 220.0
                reason = f"打出群体伤害 {card_name} 直接终结全部敌人"
            elif aoe_kills > 0:
                score += 48.0 * aoe_kills
                reason = f"打出 {card_name} 击杀 {aoe_kills} 名敌人并压低群体血线"
        elif target is not None and est_dmg > 0:
            t_hp = effective_hp(target)
            t_inc = enemy_incoming_damage(target)
            can_kill = feat.can_kill(target) or est_dmg >= t_hp
            score += min(est_dmg, float(t_hp)) * 1.25

            if can_kill:
                if num_enemies == 1:
                    score += 240.0
                    reason = f"打出 {card_name} 完成斩杀"
                else:
                    score += 55.0 + t_inc * 1.8
                    reason = f"打出 {card_name} 击杀目标，消除 {t_inc} 点威胁伤害"
                if key == "sunder":
                    score += 45.0
                    reason = "打出分离击杀目标并返还 3 点能量"
            else:
                # Target priority: prefer high-threat attacker and lower effective HP
                score += min(18.0, t_inc * 0.45)
                score += max(0.0, 12.0 - t_hp * 0.08)
                if key == "melter" and _safe_int(target.get("block"), 0) > 0:
                    score += 18.0 + min(25.0, _safe_int(target.get("block"), 0) * 0.8)
                    reason = "打出熔化清除目标格挡并造成伤害"
                elif key == "bullseye":
                    score += (
                        12.0
                        + orbs["counts"]["lightning"] * 6.0
                        + orbs["counts"]["dark"] * 8.0
                    )
                    reason = "打出靶心施加锁定，放大充能球伤害"

        # --------------------------------------------------------------
        # 3. Block & Survival Evaluation
        # --------------------------------------------------------------
        block_gain = feat.block
        if block_gain > 0:
            block_gain = max(0, block_gain + dexterity)
        if key == "reinforced_body":
            block_gain = (9 if _is_upgraded(card) else 7) * max(0, ctx.energy)

        if block_gain > 0 and effective_unblocked > 0:
            useful_block = min(block_gain, effective_unblocked)
            urgency = (
                2.6
                if effective_unblocked >= ctx.hp
                else (1.9 if ctx.hp_ratio < 0.55 else 1.55)
            )
            score += useful_block * urgency
            if useful_block >= effective_unblocked:
                score += 10.0
                reason = f"打出 {card_name} 补足格挡，完全化解本回合 {effective_unblocked} 点威胁伤害"
            else:
                reason = f"打出 {card_name} 吸收 {useful_block} 点未格挡伤害"
        elif block_gain > 0 and effective_unblocked == 0:
            # Frost passive already covers incoming damage; only small bonus for Retain/Barricade/Genetic Algo
            if key == "genetic_algorithm":
                score += 16.0
                reason = "打出遗传算法永久成长格挡"
            elif key == "charge_battery":
                score += 10.0
                reason = "打出充电为下回合提供额外能量"
            elif key == "equilibrium":
                score += 8.0
            else:
                score -= 6.0

        # --------------------------------------------------------------
        # 4. Orb Channeling, Passive Frost, and Evoke Order
        # --------------------------------------------------------------
        chan = _card_channels(card, text)
        total_chan = sum(chan.values())
        if chan["frost"] > 0:
            frost_amt = chan["frost"] * max(1, 2 + focus)
            if effective_unblocked > 0:
                score += (
                    min(frost_amt, effective_unblocked) * 2.2 + chan["frost"] * 12.0
                )
                reason = f"打出 {card_name} 生成冰霜球稳固防线"
            else:
                score += chan["frost"] * (10.0 + max(0, focus) * 2.5)
        if chan["lightning"] > 0:
            mult = 1.6 if (electrodynamics_active and num_enemies >= 2) else 1.0
            score += chan["lightning"] * (10.0 + max(0, focus) * 2.2) * mult
            if key == "ball_lightning" and effective_unblocked <= 6:
                reason = "打出球状闪电兼具输出与闪电球充能"
        if chan["dark"] > 0:
            score += chan["dark"] * (
                11.0 + max(0, focus) * 2.0 + (8.0 if is_boss else 0.0)
            )
        if chan["plasma"] > 0:
            score += chan["plasma"] * 18.0

        # Evaluate evoke when channeling with full slots
        if total_chan > 0 and orbs["will_evoke"]:
            fk = orbs["front_kind"]
            if fk == "frost":
                useful_evoke_blk = min(orbs["front_evoke_block"], effective_unblocked)
                score += useful_evoke_blk * 2.0 + 4.0
            elif fk == "lightning":
                score += orbs["front_evoke_dmg"] * 1.15
                if num_enemies == 1 and orbs["front_evoke_dmg"] >= total_enemy_hp:
                    score += 160.0
                    reason = f"打出 {card_name} 触发前置闪电球激发完成斩杀"
            elif fk == "dark":
                if orbs["front_evoke_dmg"] >= min(
                    (effective_hp(e) for e in living), default=999
                ):
                    score += 95.0
                    reason = f"打出 {card_name} 激发蓄力黑暗球斩杀低血敌人"
                elif orbs["front_evoke_dmg"] <= 10:
                    score -= 8.0
            elif fk == "plasma":
                score += 22.0

        # Dedicated evoke cards (Dualcast / Multi-Cast / Fission / Recursion)
        if key in ("dualcast", "multi_cast"):
            reps = (
                2
                if key == "dualcast"
                else max(0, ctx.energy + (1 if _is_upgraded(card) else 0))
            )
            fk = orbs["front_kind"]
            if fk == "frost":
                useful = min(orbs["front_evoke_block"] * reps, effective_unblocked)
                score += useful * 2.3 + (6.0 if useful > 0 else -4.0)
                if useful > 0:
                    reason = f"打出 {card_name} 多次激发冰霜球提供高额格挡"
            elif fk == "lightning":
                dmg_total = orbs["front_evoke_dmg"] * reps
                score += dmg_total * 1.15
                if num_enemies == 1 and dmg_total >= total_enemy_hp:
                    score += 190.0
                    reason = f"打出 {card_name} 激发闪电球斩杀敌人"
                else:
                    reason = f"打出 {card_name} 激发闪电球打出 {dmg_total} 点伤害"
            elif fk == "dark":
                dmg_total = orbs["front_evoke_dmg"] * reps
                score += dmg_total * 1.25
                if dmg_total >= min((effective_hp(e) for e in living), default=999):
                    score += 110.0
                    reason = f"打出 {card_name} 激发黑暗球完成关键击杀"
            elif fk == "plasma":
                score += 24.0 * reps
                reason = f"打出 {card_name} 激发等离子球爆发能量"
        elif key == "fission":
            upg_mult = 1.6 if _is_upgraded(card) else 1.0
            score += orbs["active_count"] * 18.0 * upg_mult
            reason = f"打出裂变引爆 {orbs['active_count']} 个充能球换取过牌与能量"
        elif key == "recursion":
            score += 10.0 + (8.0 if orbs["front_kind"] in ("dark", "plasma") else 4.0)

        # --------------------------------------------------------------
        # 5. Scaling Powers, Focus, Draw, Energy, Debuffs, and Heal
        # --------------------------------------------------------------
        if feat.card_type.lower() == "power":
            danger_penalty = 0.0
            if effective_unblocked >= ctx.hp:
                danger_penalty = 90.0
            elif effective_unblocked >= 18 and ctx.hp_ratio < 0.50:
                danger_penalty = 24.0
            power_bonus = 24.0
            if key == "defragment":
                power_bonus = 52.0
                reason = "打出碎片整理提升集中，全面强化冰霜与闪电球"
            elif key == "echo_form":
                power_bonus = (
                    58.0 if (is_boss or is_elite or total_enemy_hp >= 55) else 28.0
                )
                reason = "展开回响形态，后续回合双倍打出核心牌"
            elif key == "electrodynamics":
                power_bonus = 62.0 if num_enemies >= 2 else 34.0
                reason = "打出电动力学使闪电球变为全体攻击"
            elif key == "capacitor":
                power_bonus = (
                    40.0 if (is_boss or is_elite or orbs["empty_slots"] == 0) else 24.0
                )
                reason = "打出扩容增加充能球栏位上限"
            elif key == "loop":
                power_bonus = 42.0
                reason = "打出循环额外触发前置充能球被动"
            elif key == "self_repair":
                power_bonus = 46.0 if ctx.hp_ratio < 0.88 else 14.0
                reason = "打出自我修复在战后回复生命值"
            elif key == "buffer":
                power_bonus = 44.0 if effective_unblocked > 0 else 28.0
                reason = "打出缓冲抵挡一次生命伤害"
            elif key in ("heatsinks", "storm", "static_discharge", "creative_ai"):
                power_bonus = 30.0 if (is_boss or is_elite) else 18.0
            score += power_bonus - danger_penalty

        if feat.gain_focus > 0 and key not in ("defragment", "biased_cognition"):
            score += feat.gain_focus * 18.0
        if feat.gain_dexterity > 0:
            score += feat.gain_dexterity * 12.0
        if feat.gain_strength > 0:
            score += feat.gain_strength * 7.0
        if (
            feat.apply_weak > 0
            and target is not None
            and enemy_incoming_damage(target) > 0
        ):
            score += 14.0 + min(14.0, enemy_incoming_damage(target) * 0.4)
        if feat.apply_vulnerable > 0 and target is not None:
            score += 9.0
        if feat.heal > 0 and ctx.hp < ctx.max_hp:
            score += min(feat.heal, ctx.max_hp - ctx.hp) * 3.0

        # Draw & energy economy
        if feat.energy_gain > 0 or key in ("turbo", "aggregate", "double_energy"):
            score += 18.0 + feat.energy_gain * 10.0
        if key == "compile_driver":
            score += orbs["distinct_types"] * 12.0
            if orbs["distinct_types"] >= 2:
                reason = f"打出编译驱动抽 {orbs['distinct_types']} 张牌"
        elif key == "seek":
            score += 36.0
            reason = "打出搜寻精准检索牌库核心牌"
        elif key == "hologram":
            score += 16.0 if ctx.discard_pile else 4.0
        elif feat.draw > 0:
            draw_val = feat.draw * (8.5 if ctx.energy >= cost + 1 else 4.5)
            score += draw_val

        # Echo Form ordering: avoid wasting double-play on a weak 0-cost card if a big card is playable
        if (
            echo_active
            and cost == 0
            and has_big_play_in_hand
            and key not in ("seek", "core_surge", "biased_cognition")
        ):
            score -= 18.0

        # Cost efficiency adjustment
        if cost == 0 and score > 8.0:
            score += 7.0
        elif cost >= 2:
            score -= cost * 1.5

        if feat.is_curse_or_status:
            score = -18.0 if ctx.energy > 0 else -40.0
            reason = f"尽量避免浪费费用打出状态/诅咒牌 {card_name}"

        return score, reason

    def _score_use_potion(
        self,
        *,
        ctx: GameContext,
        action: dict[str, Any],
        living: list[dict[str, Any]],
        is_boss: bool,
        is_elite: bool,
        effective_unblocked: int,
        total_enemy_hp: int,
    ) -> tuple[float, str]:
        params = action.get("params") or {}
        slot = _safe_int(params.get("slot", params.get("potionSlot", -1)), -1)
        potion: dict[str, Any] = {}
        if 0 <= slot < len(ctx.potions or ()):
            p = ctx.potions[slot]
            if isinstance(p, dict):
                potion = p
        if not potion:
            pid = params.get("id") or params.get("potionId")
            for p in ctx.potions or ():
                if isinstance(p, dict) and (
                    p.get("id") == pid or p.get("handle") == action.get("handle")
                ):
                    potion = p
                    break

        name = str(potion.get("name") or params.get("name") or "药水")
        desc = " ".join(
            str(potion.get(k) or "")
            for k in ("name", "id", "renderedDesc", "description")
        ).lower()
        eff = parse_effect_text(desc)
        target = target_enemy_for_action(ctx, action)

        high_stakes = is_boss or is_elite
        emergency = (
            effective_unblocked >= max(14, int(ctx.hp * 0.30)) or ctx.hp_ratio < 0.35
        )

        # Default: save potions for important moments
        score = -15.0
        reason = f"保留 {name} 以备精英或Boss战"

        if eff.damage > 0:
            if target is not None and eff.damage >= effective_hp(target):
                if (
                    len(living) == 1
                    or enemy_incoming_damage(target) >= 12
                    or high_stakes
                ):
                    score = 135.0
                    reason = f"使用 {name} 斩杀关键目标"
            elif high_stakes and (eff.aoe or eff.damage >= 18):
                score = 32.0
                reason = f"在高压战中使用 {name} 补充爆发伤害"
        elif eff.block > 0 and effective_unblocked >= 10 and (emergency or high_stakes):
            score = 45.0 + min(eff.block, effective_unblocked) * 2.2
            reason = f"使用 {name} 抵御高额未格挡伤害"
        elif eff.heal > 0 and ctx.hp_ratio < 0.45:
            score = 55.0 + min(eff.heal, ctx.max_hp - ctx.hp) * 2.5
            reason = f"血量告急，使用 {name} 回复生命"
        elif any(
            k in desc
            for k in (
                "focus",
                "slot",
                "capacity",
                "dexterity",
                "power",
                "orb",
                "集中",
                "栏位",
                "敏捷",
                "能力",
            )
        ):
            if high_stakes and ctx.turn <= 3:
                score = 58.0
                reason = f"在精英/Boss战前期使用 {name} 拉满成长收益"
            elif emergency:
                score = 35.0
                reason = f"高压回合使用 {name} 稳住局势"
        elif (eff.energy_gain > 0 or eff.draw > 0) and (high_stakes or emergency):
            score = 38.0
            reason = f"使用 {name} 补充关键回合资源"
        elif emergency and len(ctx.open_potion_slots) == 0:
            score = 26.0
            reason = f"药水栏已满且战况吃紧，使用 {name}"

        return score, reason

    # ------------------------------------------------------------------
    # Card Reward & Reward Hooks (with Mandatory Anti-Loop Tracking)
    # ------------------------------------------------------------------

    def _score_card_draft_value(
        self,
        card: dict[str, Any],
        ctx: GameContext,
        deck_stats: dict[str, int],
    ) -> float:
        key = _card_key(card)
        feat = self._features(card)
        text = _card_text(card)

        base = CARD_PICK_TIERS.get(key, 52.0)

        # Fallback heuristic for unfamiliar or SL2-specific cards
        if key not in CARD_PICK_TIERS:
            if feat.gain_focus > 0 or "focus" in text or "集中" in text:
                base += 26.0
            if "orb slot" in text or "充能球栏位" in text:
                base += 20.0
            if "frost" in text or "冰霜" in text:
                base += 16.0
            if "lightning" in text or "闪电" in text:
                base += 12.0
            if feat.draw > 0:
                base += feat.draw * 6.0
            if feat.energy_gain > 0:
                base += 10.0
            if feat.block >= 8:
                base += 8.0
            if feat.total_damage >= 12:
                base += 7.0
            if feat.is_aoe:
                base += 8.0
            if feat.is_curse_or_status:
                base = -50.0

        # Upgrade bonus
        if _is_upgraded(card):
            base += 9.0

        # Act 1 early frontload boost
        if ctx.act_index == 0 and ctx.total_floor <= 7:
            if key in (
                "ball_lightning",
                "cold_snap",
                "doom_and_gloom",
                "sweeping_beam",
                "sunder",
                "streamline",
                "ftl",
                "rip_and_tear",
            ):
                base += 10.0
            if key in ("creative_ai", "blizzard", "barrage", "meteor_strike"):
                base -= 10.0

        # Deck balance synergy adjustments
        if (key in FROST_CARDS or "frost" in text or "冰霜" in text) and deck_stats[
            "frost"
        ] < 4:
            base += 10.0
        if (key in FOCUS_OR_SLOT_CARDS or feat.gain_focus > 0) and deck_stats[
            "focus_slots"
        ] < 4:
            base += 11.0
        if (
            feat.is_aoe or key in ("electrodynamics", "sweeping_beam", "doom_and_gloom")
        ) and deck_stats["aoe"] == 0:
            base += 9.0
        if feat.draw > 0 and deck_stats["draw"] < 4:
            base += 6.0
        if key == "claw":
            base += 18.0 if deck_stats["claws"] >= 2 else -14.0
        if key == "consume" and deck_stats["focus_slots"] == 0:
            base -= 8.0
        if key == "reprogram" and (
            deck_stats["frost"] >= 2 or deck_stats["focus_slots"] >= 1
        ):
            base -= 35.0

        # Diminishing returns for bloated decks
        if deck_stats["size"] >= 22 and base < 82.0:
            base -= (deck_stats["size"] - 21) * 2.4

        return base

    def decide_card_reward(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="选牌界面无合法动作")

            deck_stats = _analyze_deck(ctx.master_deck)
            # Dynamic skip threshold: stricter as deck grows
            skip_threshold = 56.0
            if deck_stats["size"] >= 18:
                skip_threshold = 64.0
            if deck_stats["size"] >= 24:
                skip_threshold = 72.0
            if deck_stats["size"] >= 30:
                skip_threshold = 80.0

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                kind = str(action.get("kind") or "")
                aid = _safe_int(action.get("actionId"), -1)
                if kind == "card_take":
                    card = card_for_action(ctx, action) or {}
                    val = self._score_card_draft_value(card, ctx, deck_stats)
                    cname = str(card.get("name") or _card_key(card) or "卡牌")
                    scored.append((action, val))
                    reasons[aid] = f"选择 {cname}，契合故障机器人充能球与卡组节奏"
                elif kind == "card_alternative":
                    alt = classify_card_alternative(action)
                    if alt == "skip":
                        scored.append((action, skip_threshold))
                        reasons[aid] = (
                            f"当前卡组已达 {deck_stats['size']} 张，跳过低收益选牌保持精简"
                        )
                    elif alt in ("singing_bowl", "max_hp"):
                        scored.append((action, skip_threshold + 10.0))
                        reasons[aid] = "选择提升最大生命值替代选牌"
                    else:
                        scored.append((action, skip_threshold - 2.0))
                        reasons[aid] = "选择选牌替代项"
                else:
                    scored.append((action, 10.0))
                    reasons[aid] = "执行选牌界面动作"

            best_action = max(scored, key=lambda x: x[1])[0]
            if best_action.get("kind") == "card_alternative":
                floor_key = (ctx.act_index, ctx.total_floor)
                self._skipped_card_reward_floors.add(floor_key)
                if (
                    self._last_opened_card_reward is not None
                    and self._last_opened_card_reward[:2] == floor_key
                ):
                    self._skipped_card_reward_handles.add(self._last_opened_card_reward)

            best_aid = _safe_int(best_action.get("actionId"), -1)
            return self._finalize_action(
                observation,
                scored,
                summary=reasons.get(best_aid, "完成选牌决策"),
                thinking=f"deck_size={deck_stats['size']} threshold={skip_threshold:.1f}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="选牌决策异常，执行安全兜底"
            )

    def decide_reward(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="奖励界面无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            has_open_potion_slot = bool(ctx.open_potion_slots)
            sig = self._screen_signature(ctx, legal_actions)

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                kind = str(action.get("kind") or "")
                aid = _safe_int(action.get("actionId"), -1)
                rtype = classify_reward_action(action)
                handle = str(action.get("handle") or aid)
                attempts = self._attempts_for(sig, action)

                if rtype == "skip" or kind == "reward_skip":
                    scored.append((action, 10.0))
                    reasons[aid] = "领取完毕或无需剩余奖励，继续前进"
                elif rtype in ("relic", "boss_relic"):
                    scored.append((action, 100.0 - attempts * 60.0))
                    reasons[aid] = "优先领取遗物提升全局战力"
                elif rtype == "gold":
                    scored.append((action, 92.0 - attempts * 60.0))
                    reasons[aid] = "领取金币扩充商店预算"
                elif rtype == "potion":
                    if has_open_potion_slot:
                        scored.append((action, 80.0 - attempts * 60.0))
                        reasons[aid] = "药水栏有空位，领取药水备战"
                    else:
                        scored.append((action, -50.0))
                        reasons[aid] = "药水栏已满，跳过药水奖励"
                elif rtype == "card":
                    already_skipped = (
                        floor_key in self._skipped_card_reward_floors
                        or (ctx.act_index, ctx.total_floor, handle)
                        in self._skipped_card_reward_handles
                    )
                    if already_skipped:
                        scored.append((action, -5000.0))
                        reasons[aid] = "本层已跳过选牌奖励，避免重复打开"
                    else:
                        scored.append((action, 75.0 - attempts * 60.0))
                        reasons[aid] = "查看卡牌奖励寻找集中或冰霜核心牌"
                else:
                    scored.append((action, 45.0 - attempts * 50.0))
                    reasons[aid] = "领取其他战利品奖励"

            best_action = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best_action)
            if classify_reward_action(best_action) == "card":
                handle = str(best_action.get("handle") or best_action.get("actionId"))
                self._last_opened_card_reward = (ctx.act_index, ctx.total_floor, handle)

            best_aid = _safe_int(best_action.get("actionId"), -1)
            return self._finalize_action(
                observation,
                scored,
                summary=reasons.get(best_aid, "处理战利品奖励"),
                thinking=f"open_potions={len(ctx.open_potion_slots)} skipped_floor={floor_key in self._skipped_card_reward_floors}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="奖励决策异常，执行安全兜底"
            )

    # ------------------------------------------------------------------
    # Map Routing Hook
    # ------------------------------------------------------------------

    def decide_map(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="地图界面无合法路径")

            graph = MapGraph.from_observation(observation)
            deck_stats = _analyze_deck(ctx.master_deck)

            # Calibrate canonical node weights based on HP, gold, and deck strength
            if ctx.hp_ratio >= 0.68:
                weights = {
                    "Elite": 18.0 if deck_stats["size"] >= 11 else 10.0,
                    "RestSite": 15.0,
                    "Treasure": 14.0,
                    "Shop": 13.0 if ctx.gold >= 160 else 4.0,
                    "Unknown": 8.0,
                    "Monster": 7.0,
                    "Boss": 5.0,
                    "SecondBoss": 5.0,
                }
            elif ctx.hp_ratio >= 0.45:
                weights = {
                    "Elite": 6.0,
                    "RestSite": 20.0,
                    "Treasure": 14.0,
                    "Shop": 12.0 if ctx.gold >= 140 else 4.0,
                    "Unknown": 10.0,
                    "Monster": 7.0,
                    "Boss": 5.0,
                    "SecondBoss": 5.0,
                }
            else:
                weights = {
                    "Elite": -24.0,
                    "RestSite": 32.0,
                    "Treasure": 16.0,
                    "Shop": 11.0 if ctx.gold >= 110 else 3.0,
                    "Unknown": 12.0,
                    "Monster": 4.0,
                    "Boss": 0.0,
                    "SecondBoss": 0.0,
                }

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                aid = _safe_int(action.get("actionId"), -1)
                params = action.get("params") or {}
                col = _safe_int(params.get("col"), -1)
                row = _safe_int(params.get("row"), -1)
                ntype = str(params.get("type") or "Monster")

                immediate = weights.get(ntype, 5.0)
                future = 0.0
                rest_dist = None
                if col >= 0 and row >= 0:
                    try:
                        future = graph.best_path_score(col, row, weights)
                        rest_dist = graph.distance_to_next(col, row, "RestSite")
                        counts = graph.reachable_type_counts(col, row)
                        if ctx.hp_ratio >= 0.70 and counts.get("Elite", 0) >= 2:
                            future += 6.0
                    except Exception:
                        future = 0.0

                score = immediate + future * 0.45
                if ctx.hp_ratio < 0.45 and rest_dist is not None:
                    score += max(0.0, 18.0 - rest_dist * 4.5)

                scored.append((action, score))
                reasons[aid] = self._map_reason(ntype, ctx.hp_ratio, ctx.gold)

            best_action = max(scored, key=lambda x: x[1])[0]
            best_aid = _safe_int(best_action.get("actionId"), -1)
            return self._finalize_action(
                observation,
                scored,
                summary=reasons.get(best_aid, "选择综合收益最高的地图路线"),
                thinking=f"hp_ratio={ctx.hp_ratio:.2f} gold={ctx.gold}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="地图路线决策异常，执行安全兜底"
            )

    def _map_reason(self, ntype: str, hp_ratio: float, gold: int) -> str:
        if ntype == "RestSite":
            return (
                "前往营火节点进行休息或强化核心卡牌"
                if hp_ratio < 0.55
                else "前往营火节点强化故障机器人核心牌"
            )
        if ntype == "Elite":
            return "血量健康，挑战精英获取遗物与稀有牌"
        if ntype == "Shop":
            return f"携带 {gold} 金币前往商店购置核心牌或删牌"
        if ntype == "Treasure":
            return "前往宝箱节点无伤获取遗物"
        if ntype == "Unknown":
            return "前往未知事件节点寻求高性价比收益"
        if ntype in ("Boss", "SecondBoss"):
            return "前往首领节点迎接本幕决战"
        return "前往普通战斗节点积累金币与卡组强度"

    # ------------------------------------------------------------------
    # Shop Hook (with Anti-Loop Guard)
    # ------------------------------------------------------------------

    def decide_shop(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="商店界面无合法动作")

            floor_key = (ctx.act_index, ctx.total_floor)
            sig = self._screen_signature(ctx, legal_actions)
            shop_steps = self._shop_actions_per_floor.get(floor_key, 0)
            deck_stats = _analyze_deck(ctx.master_deck)
            has_open_potion_slot = bool(ctx.open_potion_slots)

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                aid = _safe_int(action.get("actionId"), -1)
                stype = classify_shop_action(action)
                params = action.get("params") or {}
                cost = _safe_int(params.get("cost", params.get("price", 0)), 0)
                attempts = self._attempts_for(sig, action)

                if stype == "leave" or action.get("kind") == "shop_leave":
                    leave_score = 40.0 if shop_steps < 10 else 500.0
                    scored.append((action, leave_score))
                    reasons[aid] = "保留剩余金币离开商店"
                    continue

                if attempts > 0 or shop_steps >= 10 or cost > ctx.gold:
                    scored.append((action, -1000.0))
                    reasons[aid] = "跳过已尝试或无法购买的商品"
                    continue

                entry_type = str(params.get("entryType") or stype or "").lower()
                if entry_type == "card_removal":
                    if deck_stats["curses"] > 0:
                        score = 115.0 - cost * 0.15
                        reason = f"花费 {cost} 金币移除诅咒牌"
                    elif deck_stats["strikes"] >= 2 and cost <= 105:
                        score = 84.0 - cost * 0.25
                        reason = f"花费 {cost} 金币移除基础打击精简卡组"
                    else:
                        score = 32.0
                        reason = "当前删牌性价比一般"
                    scored.append((action, score))
                    reasons[aid] = reason

                elif entry_type == "relic":
                    desc = " ".join(
                        str(params.get(k) or "")
                        for k in ("title", "name", "id", "renderedDesc", "description")
                    ).lower()
                    bonus = (
                        28.0 if any(k in desc for k in PREMIUM_RELIC_KEYWORDS) else 8.0
                    )
                    score = 68.0 + bonus - cost * 0.14
                    scored.append((action, score))
                    reasons[aid] = f"花费 {cost} 金币购买高契合度遗物"

                elif entry_type == "card":
                    card = card_for_action(ctx, action) or params
                    draft_val = self._score_card_draft_value(card, ctx, deck_stats)
                    # Only buy strong cards that justify gold spend
                    score = draft_val - cost * 0.28 - 12.0
                    cname = str(card.get("name") or _card_key(card) or "卡牌")
                    scored.append((action, score))
                    reasons[aid] = f"花费 {cost} 金币购买核心牌 {cname}"

                elif entry_type == "potion":
                    if not has_open_potion_slot:
                        score = -80.0
                        reason = "药水栏已满，不购买药水"
                    else:
                        desc = " ".join(
                            str(params.get(k) or "")
                            for k in ("title", "name", "renderedDesc", "description")
                        ).lower()
                        good_pot = any(
                            k in desc
                            for k in (
                                "focus",
                                "slot",
                                "block",
                                "dexterity",
                                "power",
                                "energy",
                                "集中",
                                "格挡",
                                "能量",
                            )
                        )
                        score = (56.0 if good_pot else 34.0) - cost * 0.30
                        reason = f"花费 {cost} 金币补充战备药水"
                    scored.append((action, score))
                    reasons[aid] = reason

                else:
                    scored.append((action, 20.0 - cost * 0.2))
                    reasons[aid] = "评估其他商店项"

            best_action = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best_action)
            if best_action.get("kind") == "shop_buy":
                self._shop_actions_per_floor[floor_key] = shop_steps + 1

            best_aid = _safe_int(best_action.get("actionId"), -1)
            return self._finalize_action(
                observation,
                scored,
                summary=reasons.get(best_aid, "完成商店决策"),
                thinking=f"gold={ctx.gold} steps={shop_steps}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="商店决策异常，执行安全兜底"
            )

    # ------------------------------------------------------------------
    # Rest Site Hook
    # ------------------------------------------------------------------

    def decide_rest(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="营火界面无合法动作")

            sig = self._screen_signature(ctx, legal_actions)
            need_heal = ctx.hp_ratio < 0.52 or (
                ctx.hp_ratio < 0.65 and ctx.total_floor % 17 >= 13
            )
            has_upgrade_target = any(
                not _is_upgraded(c)
                for c in (ctx.master_deck or ())
                if isinstance(c, dict)
            )

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                aid = _safe_int(action.get("actionId"), -1)
                rtype = classify_rest_action(action)
                attempts = self._attempts_for(sig, action)
                penalty = attempts * 200.0

                if rtype in ("rest", "heal"):
                    score = (95.0 if need_heal else 30.0) - penalty
                    reasons[aid] = f"当前生命 {ctx.hp}/{ctx.max_hp}，选择休息恢复血量"
                elif rtype in ("smith", "upgrade"):
                    score = (
                        88.0 if (not need_heal and has_upgrade_target) else 45.0
                    ) - penalty
                    reasons[aid] = "血量安全，选择锻造强化故障机器人核心牌"
                elif rtype == "dig":
                    score = (82.0 if not need_heal else 38.0) - penalty
                    reasons[aid] = "血量健康，选择挖掘获取额外遗物"
                elif rtype == "toke":
                    score = (76.0 if not need_heal else 32.0) - penalty
                    reasons[aid] = "选择移除冗余基础牌精简牌库"
                elif rtype == "lift":
                    score = (62.0 if not need_heal else 28.0) - penalty
                    reasons[aid] = "选择举重提升力量"
                elif rtype == "recall":
                    score = (
                        68.0 if (ctx.act_index >= 2 and not need_heal) else 25.0
                    ) - penalty
                    reasons[aid] = "选择回忆获取红宝石钥匙"
                else:
                    score = 35.0 - penalty
                    reasons[aid] = "执行营火可选动作"
                scored.append((action, score))

            best_action = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best_action)
            best_aid = _safe_int(best_action.get("actionId"), -1)
            return self._finalize_action(
                observation,
                scored,
                summary=reasons.get(best_aid, "完成营火决策"),
                thinking=f"hp_ratio={ctx.hp_ratio:.2f} need_heal={need_heal}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="营火决策异常，执行安全兜底"
            )

    # ------------------------------------------------------------------
    # Event Hook (with Anti-Loop Guard)
    # ------------------------------------------------------------------

    def decide_event(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="事件界面无合法动作")

            sig = self._screen_signature(ctx, legal_actions)
            deck_stats = _analyze_deck(ctx.master_deck)
            has_open_potion_slot = bool(ctx.open_potion_slots)

            scored: list[tuple[dict[str, Any], float]] = []
            reasons: dict[int, str] = {}

            for action in legal_actions:
                aid = _safe_int(action.get("actionId"), -1)
                params = action.get("params") or {}
                attempts = self._attempts_for(sig, action)
                text = " ".join(
                    str(params.get(k) or "")
                    for k in ("title", "label", "description", "renderedDesc", "text")
                )
                eff = parse_effect_text(text)

                score = 15.0 - attempts * 250.0
                if eff.obtain_relic:
                    score += 46.0
                if eff.upgrade_card:
                    score += 26.0
                if eff.remove_card:
                    score += (
                        28.0
                        if (deck_stats["curses"] > 0 or deck_stats["strikes"] >= 2)
                        else 12.0
                    )
                if eff.transform_card:
                    score += 18.0
                if eff.max_hp_gain > 0:
                    score += eff.max_hp_gain * 3.5
                if eff.heal > 0:
                    missing = max(0, ctx.max_hp - ctx.hp)
                    score += min(eff.heal, missing) * (
                        2.6 if ctx.hp_ratio < 0.6 else 1.4
                    )
                if eff.gold_gain > 0:
                    score += eff.gold_gain * 0.22
                if eff.obtain_potion and has_open_potion_slot:
                    score += 14.0
                if eff.obtain_card:
                    score += 7.0

                if eff.hp_loss > 0:
                    if eff.hp_loss >= ctx.hp - 4:
                        score -= 220.0
                    else:
                        hp_weight = 2.6 if ctx.hp_ratio < 0.55 else 1.35
                        score -= eff.hp_loss * hp_weight
                if eff.max_hp_loss > 0:
                    score -= eff.max_hp_loss * 4.5
                if eff.curse_risk:
                    score -= 36.0
                if eff.gold_loss > 0:
                    if eff.gold_loss > ctx.gold:
                        score -= 100.0
                    else:
                        score -= eff.gold_loss * 0.18

                low_text = text.lower()
                if any(
                    k in low_text
                    for k in ("leave", "continue", "proceed", "离开", "继续", "跳过")
                ):
                    score += 4.0

                scored.append((action, score))
                reasons[aid] = self._event_reason(eff, text)

            best_action = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best_action)
            best_aid = _safe_int(best_action.get("actionId"), -1)
            return self._finalize_action(
                observation,
                scored,
                summary=reasons.get(best_aid, "选择收益风险比最优的事件选项"),
                thinking=f"hp={ctx.hp}/{ctx.max_hp} gold={ctx.gold}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="事件决策异常，执行安全兜底"
            )

    def _event_reason(self, eff: EffectFeatures, text: str) -> str:
        if eff.obtain_relic:
            return "事件选择获取遗物以增强中后期战力"
        if eff.upgrade_card:
            return "事件选择强化卡牌提升牌组质量"
        if eff.remove_card:
            return "事件选择移除冗余卡牌精简卡组"
        if eff.heal > 0:
            return "事件选择回复生命值稳住血线"
        if eff.gold_gain > 0:
            return "事件选择获取金币补充经济"
        if eff.curse_risk:
            return "权衡诅咒代价后执行当前最优事件项"
        if any(k in text.lower() for k in ("leave", "continue", "离开", "继续")):
            return "避免高风险代价，稳健离开事件"
        return "选择期望收益最高的事件分支"

    # ------------------------------------------------------------------
    # Treasure, Act, and Other Hooks
    # ------------------------------------------------------------------

    def decide_treasure(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="宝箱界面无合法动作")
            sig = self._screen_signature(ctx, legal_actions)
            scored: list[tuple[dict[str, Any], float]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                attempts = self._attempts_for(sig, action)
                base = (
                    100.0
                    if kind == "treasure_open"
                    else (70.0 if kind == "reward_take" else 30.0)
                )
                scored.append((action, base - attempts * 150.0))
            best = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best)
            return self._finalize_action(
                observation, scored, summary="开启宝箱领取遗物奖励"
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="宝箱决策异常，执行安全兜底"
            )

    def decide_act(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="幕间推进无合法动作")
            sig = self._screen_signature(ctx, legal_actions)
            scored: list[tuple[dict[str, Any], float]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                attempts = self._attempts_for(sig, action)
                base = 100.0 if kind == "act_proceed" else 40.0
                scored.append((action, base - attempts * 150.0))
            best = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best)
            return self._finalize_action(observation, scored, summary="推进至下一幕")
        except Exception:
            return safe_fallback_decision(
                observation, reason="幕间推进异常，执行安全兜底"
            )

    def decide_other(self, observation: dict[str, Any]) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            legal_actions = list(observation.get("legalActions") or ())
            if not legal_actions:
                return safe_fallback_decision(observation, reason="当前阶段无合法动作")
            sig = self._screen_signature(ctx, legal_actions)
            priority = {
                "act_proceed": 95.0,
                "treasure_open": 90.0,
                "reward_take": 80.0,
                "map_go": 75.0,
                "event_choose": 70.0,
                "rest_choose": 65.0,
                "reward_skip": 50.0,
                "shop_leave": 45.0,
                "end_turn": 40.0,
            }
            scored: list[tuple[dict[str, Any], float]] = []
            for action in legal_actions:
                kind = str(action.get("kind") or "")
                attempts = self._attempts_for(sig, action)
                scored.append((action, priority.get(kind, 25.0) - attempts * 120.0))
            best = max(scored, key=lambda x: x[1])[0]
            self._record_attempt(sig, best)
            return self._finalize_action(
                observation, scored, summary="执行当前阶段最稳健推进动作"
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="其他阶段决策异常，执行安全兜底"
            )

    # ------------------------------------------------------------------
    # Selection Screen Hook (All 5 Selection Screen Families)
    # ------------------------------------------------------------------

    def decide_selection(
        self, observation: dict[str, Any], scope: dict[str, Any]
    ) -> AgentDecision:
        try:
            ctx = extract_context(observation)
            candidates = list(scope.get("candidates") or ())
            if not candidates:
                return make_selection_decision(
                    scope,
                    [],
                    prefer_cancel=bool(scope.get("cancelable")),
                    prefer_min=True,
                    summary="无可选候选项目",
                )

            intent = classify_selection_intent(scope)
            screen = str(scope.get("screen") or "")
            deck_stats = _analyze_deck(ctx.master_deck)

            scored_indices: list[tuple[int, float]] = []
            for pos, cand in enumerate(candidates):
                idx = (
                    _safe_int(cand.get("index"), pos) if isinstance(cand, dict) else pos
                )
                val = self._score_selection_candidate(
                    cand, intent, screen, ctx, deck_stats
                )
                scored_indices.append((idx, val))

            scored_indices.sort(key=lambda pair: (pair[1], -pair[0]), reverse=True)
            ranked = [idx for idx, _ in scored_indices]

            prefer_min = intent in (
                "remove",
                "purge",
                "discard",
                "exhaust",
                "transform",
            )
            prefer_cancel = False
            if intent in ("remove", "purge") and bool(scope.get("cancelable")):
                # Only cancel optional removal if every candidate is a strong card
                if scored_indices and scored_indices[0][1] < 10.0:
                    prefer_cancel = True

            summary = self._selection_summary(intent, screen)
            return make_selection_decision(
                scope,
                ranked,
                prefer_cancel=prefer_cancel,
                prefer_min=prefer_min,
                summary=summary,
                thinking=f"screen={screen} intent={intent} count={len(ranked)}",
            )
        except Exception:
            return safe_fallback_decision(
                observation, reason="选择界面决策异常，执行安全兜底"
            )

    def _score_selection_candidate(
        self,
        cand: Any,
        intent: str,
        screen: str,
        ctx: GameContext,
        deck_stats: dict[str, int],
    ) -> float:
        if not isinstance(cand, dict):
            return 0.0

        # Bundle selection screen (NChooseABundleSelectionScreen)
        bundle = cand.get("cards") or cand.get("bundle") or cand.get("items")
        if screen == "NChooseABundleSelectionScreen" or isinstance(bundle, list):
            if isinstance(bundle, list) and bundle:
                vals = [
                    self._score_card_draft_value(c, ctx, deck_stats)
                    for c in bundle
                    if isinstance(c, dict)
                ]
                return sum(vals) / max(1, len(vals))
            eff = parse_effect_text(
                str(
                    cand.get("renderedDesc")
                    or cand.get("description")
                    or cand.get("name")
                    or ""
                )
            )
            return (
                eff.gold_gain * 0.2
                + eff.max_hp_gain * 3.0
                + (30.0 if eff.obtain_relic else 10.0)
            )

        key = _card_key(cand)
        feat = self._features(cand)
        upgraded = _is_upgraded(cand)
        draft_val = self._score_card_draft_value(cand, ctx, deck_stats)

        if intent == "upgrade":
            if feat.is_curse_or_status or upgraded:
                return -100.0
            return UPGRADE_PRIORITY.get(key, draft_val * 0.9)

        if intent in ("remove", "purge"):
            if feat.is_curse_or_status:
                return 200.0
            if key == "strike":
                return 140.0 if not upgraded else 110.0
            if key == "defend":
                return 85.0 if not upgraded else 60.0
            return max(-50.0, 75.0 - draft_val)

        if intent == "transform":
            if feat.is_curse_or_status:
                return 180.0
            if key == "strike":
                return 145.0 if not upgraded else 115.0
            if key == "defend":
                return 90.0 if not upgraded else 65.0
            return max(-40.0, 70.0 - draft_val)

        if intent in ("discard", "exhaust"):
            if feat.is_curse_or_status or feat.unplayable:
                return 190.0
            if key == "strike":
                return 130.0
            if key == "defend":
                return 95.0 if not ctx.in_combat else 70.0
            # In combat, prefer discarding unplayable/high-cost cards we can't afford
            cost = _safe_int(cand.get("energyCost"), feat.energy_cost)
            unaffordable_bonus = 25.0 if (ctx.in_combat and cost > ctx.energy) else 0.0
            return 80.0 - draft_val + unaffordable_bonus

        # Positive selection: fetch, retrieve, copy, retain, choose, put_on_top
        bonus = 0.0
        if ctx.in_combat:
            cost = _safe_int(cand.get("energyCost"), feat.energy_cost)
            if cost <= ctx.energy:
                bonus += 14.0
            if key in (
                "biased_cognition",
                "defragment",
                "glacier",
                "echo_form",
                "electrodynamics",
                "seek",
                "fission",
            ):
                bonus += 18.0
        return draft_val + bonus

    def _selection_summary(self, intent: str, screen: str) -> str:
        mapping = {
            "upgrade": "优先强化故障机器人核心充能球或集中牌",
            "remove": "优先移除诅咒或基础打击精简卡组",
            "purge": "优先净化低价值或诅咒卡牌",
            "transform": "优先变化基础打击提升牌组上限",
            "discard": "优先弃置状态牌或当前低收益手牌",
            "exhaust": "优先消耗冗余牌优化牌库循环",
            "copy": "复制当前卡组最高价值核心牌",
            "fetch": "从牌库检索当前最关键核心牌",
            "retrieve": "从弃牌堆取回高价值关键牌",
            "retain": "保留高收益核心牌至下回合",
        }
        return mapping.get(
            intent, f"在 {screen or '选择界面'} 中选择综合收益最高的候选项"
        )


ALGORITHMS = {
    "defect_a0_gemini_4_neon": (
        lambda params: DefectA0Gemini4NeonBot(),
        {
            "display_name": "故障A0 · Gemini-4-Neon",
            "family": "Defect-A0",
            "color": "#22d3ee",
            "version": "1.0.0",
            "description": "故障机器人 A0 专精策略：围绕裂纹核心、集中成长、冰霜防线与充能球激发顺序构建攻防节奏。",
        },
    ),
}
