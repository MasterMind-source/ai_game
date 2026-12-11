"""Estimate immediate points from an Arena observation.

The modeled subset is explicit; unsupported effects can change a partial estimate
in either direction. No randomness or hidden state is consulted.
"""

from dataclasses import dataclass, field
from functools import partial
from math import floor
from typing import Literal

from .hands import active_jokers, classify_hand, enhancement, is_debuffed, is_unknown, matches_suit

BASE_HANDS = {
    "High Card": (5, 1), "Pair": (10, 2), "Two Pair": (20, 2),
    "Three of a Kind": (30, 3), "Straight": (30, 4), "Flush": (35, 4),
    "Full House": (40, 4), "Four of a Kind": (60, 7), "Straight Flush": (100, 8),
    "Five of a Kind": (120, 12), "Flush House": (140, 14), "Flush Five": (160, 16),
}
TYPE_MULT = {
    "j_jolly": ("Pair", 8), "j_zany": ("Three of a Kind", 12),
    "j_mad": ("Two Pair", 10), "j_crazy": ("Straight", 12), "j_droll": ("Flush", 10),
}
TYPE_CHIPS = {
    "j_sly": ("Pair", 50), "j_wily": ("Three of a Kind", 100),
    "j_clever": ("Two Pair", 80), "j_devious": ("Straight", 100), "j_crafty": ("Flush", 80),
}
TYPE_XMULT = {
    "j_duo": ("Pair", 2), "j_trio": ("Three of a Kind", 3), "j_family": ("Four of a Kind", 4),
    "j_order": ("Straight", 3), "j_tribe": ("Flush", 2),
}
SUIT_MULT = dict(zip(
    ("j_greedy_joker", "j_lusty_joker", "j_wrathful_joker", "j_gluttenous_joker"),
    ("Diamonds", "Hearts", "Spades", "Clubs"),
))
STATIC_MULT = {"j_joker": 4, "j_popcorn": 20, "j_mystic_summit": 15}
CARD_JOKERS = {
    *SUIT_MULT, "j_even_steven", "j_odd_todd", "j_scary_face", "j_smiley", "j_photograph",
}
HELD_JOKERS = {"j_baron", "j_raised_fist"}
PASSIVE = {"j_four_fingers", "j_shortcut", "j_splash", "j_smeared", "j_pareidolia"}
COPY = {"j_blueprint", "j_brainstorm"}
ENHANCEMENTS = {
    None, "c_base", "m_bonus", "m_mult", "m_wild", "m_glass", "m_steel", "m_stone",
    "m_gold", "m_lucky",
}


@dataclass(frozen=True)
class ScoreEstimate:
    hand_type: str | None
    scoring_indices: tuple[int, ...]
    chips: float
    mult: float
    total: int
    coverage: Literal["exact", "partial", "unsupported"]
    notes: list[str] = field(default_factory=list)


def base_chips(card):
    return card.get("baseChips", 11 if card.get("rank") == 14 else min(card.get("rank", 0), 10))


def edition_bonus(card):
    edition = card.get("edition") or {}
    if isinstance(edition, str):
        edition = {edition: True}
    return (
        edition.get("chips", 50 if edition.get("foil") else 0),
        edition.get("mult", 10 if edition.get("holo") else 0),
        edition.get("x_mult", 1.5 if edition.get("polychrome") else 1),
    )


def ability_value(card, name, default, *, extra=False):
    ability = card.get("ability") or {}
    source = ability.get("extra", {}) if extra else ability
    value = source.get(name, default) if isinstance(source, dict) else source
    return value if type(value) in (int, float) else default


def copy_target(jokers, index):
    """Resolve active Blueprint/Brainstorm chains, stopping on a cycle."""
    seen = set()
    while 0 <= index < len(jokers) and index not in seen:
        card = jokers[index]
        if card.get("facing") == "back" or is_debuffed(card):
            break
        key = card.get("key")
        if key not in COPY:
            return card
        seen.add(index)
        index = index + 1 if key == "j_blueprint" else 0
    return None


def _main_bonus(joker, result, size, held, obs, notes, *, copied):
    key = joker.get("key")
    info = obs.get("roundInfo", {})
    level = obs.get("handLevels", {}).get(result.hand_type, {})
    extra = partial(ability_value, joker, extra=True)
    if key in TYPE_MULT:
        pattern, value = TYPE_MULT[key]
        return 0, ability_value(joker, "t_mult", value) if pattern in result.patterns else 0, 1
    if key in TYPE_CHIPS:
        pattern, value = TYPE_CHIPS[key]
        return ability_value(joker, "t_chips", value) if pattern in result.patterns else 0, 0, 1
    if key in TYPE_XMULT:
        pattern, value = TYPE_XMULT[key]
        return 0, 0, ability_value(joker, "Xmult", ability_value(joker, "x_mult", value)) if pattern in result.patterns else 1
    if key in STATIC_MULT:
        if key == "j_popcorn" and "mult" not in (joker.get("ability") or {}):
            notes.add("Popcorn's current Mult is absent")
        if key == "j_mystic_summit":
            return 0, extra("mult", 15) if info.get("discardsLeft") == 0 else 0, 1
        return 0, ability_value(joker, "mult", STATIC_MULT[key]), 1
    if key == "j_half":
        return 0, extra("mult", 20) if size <= extra("size", 3) else 0, 1
    if key == "j_banner":
        return extra("chips", 30) * info.get("discardsLeft", 0), 0, 1
    if key == "j_abstract":
        return 0, extra("mult", 3) * len(obs.get("jokers", [])), 1
    if key == "j_stuntman":
        return extra("chip_mod", 250), 0, 1
    if key == "j_ice_cream":
        if ability_value(joker, "chips", None, extra=True) is None:
            notes.add("Ice Cream's current Chips are absent")
        return extra("chips", 100), 0, 1
    if key == "j_blue_joker":
        return extra("chips", 2) * obs.get("deckPublic", {}).get("count", 0), 0, 1
    if key == "j_gros_michel":
        return 0, extra("mult", 15), 1
    if key == "j_cavendish":
        return 0, 0, extra("Xmult", 3)
    if key == "j_card_sharp":
        return 0, 0, extra("Xmult", 3) if level.get("playedThisRound", 0) else 1
    if key == "j_supernova":
        return 0, level.get("played", 0) + 1, 1
    if key == "j_blackboard":
        # Blackboard calls is_suit, which also handles Wild and Smeared.
        modifiers = active_jokers(obs.get("jokers", []))
        eligible = all(matches_suit(card, "Clubs", modifiers, classifying=True)
                       or matches_suit(card, "Spades", modifiers, classifying=True) for card in held)
        return 0, 0, extra("Xmult", 3) if eligible else 1
    if key == "j_misprint":
        notes.add("Misprint uses random Mult")
        return 0, (extra("min", 0) + extra("max", 23)) / 2, 1
    if key not in PASSIVE | CARD_JOKERS | HELD_JOKERS:
        notes.add(f"Unmodeled Joker: {key or 'unknown'}")
        if not copied:
            return (ability_value(joker, "chips", 0), ability_value(joker, "mult", 0),
                    ability_value(joker, "Xmult", ability_value(joker, "x_mult", 1)))
    return 0, 0, 1


def blind_blocks(info, size, hand):
    if info.get("blindDisabled"):
        return False
    key = info.get("blindKey")
    minimum = info.get("blindMinCards") or (5 if key == "bl_psychic" else 0)
    maximum = info.get("blindMaxCards") or 5
    if not minimum <= size <= maximum:
        return True
    return bool(hand.hand_type and (
        info.get("blindDebuffHand") in hand.patterns
        or key == "bl_mouth" and info.get("onlyHand") and hand.hand_type != info["onlyHand"]
    ))


def estimate_score(obs, hand_uids=None, *, jokers=None) -> ScoreEstimate:
    """Score the specified UIDs (or all observed cards), in public hand order.

    scoring_indices address the original observation's hand array.
    """
    uids = None if hand_uids is None else tuple(hand_uids)
    selected = None if uids is None else set(uids)
    entries = [(i, card) for i, card in enumerate(obs.get("hand", []))
               if selected is None or card["uid"] in selected]
    played = [card for _, card in entries]
    held = [card for card in obs.get("hand", []) if selected is not None and card["uid"] not in selected]
    jokers = obs.get("jokers", []) if jokers is None else jokers
    modifiers = active_jokers(jokers)
    result = classify_hand(played, jokers)
    name = result.hand_type
    indices = tuple(entries[i][0] for i in result.scoring_indices)
    notes = set()
    if not 1 <= len(played) <= 5 or uids is not None and len(entries) != len(uids):
        return ScoreEstimate(None, (), 0, 0, 0, "unsupported", ["Invalid play selection"])
    info = obs.get("roundInfo", {})
    if (blind_blocks(info, len(played), result) and not result.unknown_indices
            or not info.get("blindDisabled") and info.get("blindKey") == "bl_psychic"
            and len(played) < 5):
        return ScoreEstimate(name, indices, 0, 0, 0, "exact", ["Blind debuffs this play"])
    if name is None:
        return ScoreEstimate(None, (), 0, 0, 0, "unsupported", ["No visible scoring hand"])
    levels = obs.get("handLevels", {})
    level = levels.get(name, {})
    chips, mult = BASE_HANDS[name]
    chips, mult = level.get("chips", chips), level.get("mult", mult)
    if result.unknown_indices or any(is_unknown(card) for card in held):
        notes.add("Face-down or unknown playing cards")
    blind = None if info.get("blindDisabled") else info.get("blindKey")
    if blind == "bl_eye":
        if level.get("playedThisRound", 0) and not result.unknown_indices:
            return ScoreEstimate(name, indices, 0, 0, 0, "exact", ["The Eye blocks repeats"])
    elif blind == "bl_flint":
        chips, mult = floor(chips / 2 + 0.5), max(1, floor(mult / 2 + 0.5))
    elif blind == "bl_arm" and level.get("level", 1) > 1:
        notes.add("The Arm lowers the hand level")
        chips = max(0, chips - level.get("levelChips", 0))
        mult = max(1, mult - level.get("levelMult", 0))
    if blind == "bl_hook" and held:
        notes.add("The Hook can discard held cards before scoring")
    if blind == "bl_tooth" and info.get("chipsDollarCap"):
        notes.add("The Tooth changes the available chip cap")

    resolved = [copy_target(jokers, index) for index in range(len(jokers))]
    first_face = next((i for i in result.scoring_indices if not is_debuffed(played[i])
                       and (played[i].get("rank") in (11, 12, 13) or
                            "j_pareidolia" in modifiers)), None)
    for i in result.scoring_indices:
        card = played[i]
        if is_debuffed(card):
            continue
        kind = enhancement(card)
        ec, em, ex = edition_bonus(card)
        if kind not in ENHANCEMENTS:
            notes.add(f"Unmodeled enhancement: {kind}")
        if kind == "m_lucky":
            notes.add("Lucky Card uses random Mult")
        for _ in range(2 if card.get("seal") == "Red" else 1):
            chips += (50 if kind == "m_stone" else base_chips(card)) + card.get("bonusChips", 0)
            chips += 30 if kind == "m_bonus" else 0
            mult += 4 if kind in {"m_lucky", "m_mult"} else 0
            if kind == "m_glass":
                mult *= 2
            chips += ec
            mult = (mult + em) * ex
            for joker in resolved:
                if joker is None:
                    continue
                key = joker.get("key")
                rank = card.get("rank")
                face = rank in (11, 12, 13) or "j_pareidolia" in modifiers
                if key in SUIT_MULT and matches_suit(card, SUIT_MULT[key], modifiers):
                    mult += ability_value(joker, "s_mult", 3, extra=True)
                elif key == "j_even_steven" and rank in (2, 4, 6, 8, 10):
                    mult += ability_value(joker, "mult", 4, extra=True)
                elif key == "j_odd_todd" and rank in (3, 5, 7, 9, 14):
                    chips += ability_value(joker, "chips", 31, extra=True)
                elif key == "j_scary_face" and face:
                    chips += ability_value(joker, "chips", 30, extra=True)
                elif key == "j_smiley" and face:
                    mult += ability_value(joker, "mult", 5, extra=True)
                elif key == "j_photograph" and i == first_face:
                    mult *= ability_value(joker, "Xmult", 2, extra=True)

    visible_held = [i for i, card in enumerate(held)
                    if not is_unknown(card) and enhancement(card) != "m_stone"]
    lowest = min(visible_held, key=lambda i: (held[i]["rank"], -i), default=None)
    for i, card in enumerate(held):
        if is_unknown(card) or is_debuffed(card):
            continue
        for _ in range(2 if card.get("seal") == "Red" else 1):
            if enhancement(card) == "m_steel":
                mult *= 1.5
            for joker in resolved:
                if joker is not None:
                    if joker.get("key") == "j_baron" and card.get("rank") == 13:
                        mult *= ability_value(joker, "Xmult", 1.5, extra=True)
                    if joker.get("key") == "j_raised_fist" and i == lowest:
                        mult += 2 * base_chips(card)
    for card, joker in zip(jokers, resolved):
        if card.get("facing") == "back":
            notes.add("Face-down Joker")
            continue
        if is_debuffed(card):
            continue
        ec, em, ex = edition_bonus(card)
        chips += ec
        mult += em
        if joker is not None:
            jc, jm, jx = _main_bonus(joker, result, len(played), held, obs, notes,
                                     copied=card is not joker)
            chips += jc
            mult = (mult + jm) * jx
        mult *= ex

    cap = max(info.get("dollars", 0), 0) if info.get("chipsDollarCap") else float("inf")
    chips = min(chips, cap)
    if info.get("deckKey", obs.get("deckKey")) == "b_plasma":
        chips = mult = floor((chips + mult) / 2)
        chips = min(chips, cap)
    return ScoreEstimate(name, indices, chips, mult, floor(chips * mult),
                         "partial" if notes else "exact", sorted(notes))
