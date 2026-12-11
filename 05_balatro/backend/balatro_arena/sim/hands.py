"""Classify a selection using public card attributes. Indices are zero-based."""

from collections import defaultdict
from dataclasses import dataclass

SUITS = ("Spades", "Hearts", "Clubs", "Diamonds")
HAND_TYPES = (
    "Flush Five", "Flush House", "Five of a Kind", "Straight Flush",
    "Four of a Kind", "Full House", "Flush", "Straight", "Three of a Kind",
    "Two Pair", "Pair", "High Card",
)


def is_debuffed(card):
    return bool(card.get("debuff") or card.get("debuffed"))


def enhancement(card):
    return card.get("enhancement", card.get("key"))


def is_unknown(card):
    return card.get("facing") == "back" or (
        card.get("rank") not in range(2, 15) and enhancement(card) != "m_stone"
    )


def active_jokers(jokers):
    return {card.get("key") for card in jokers
            if card.get("facing") != "back" and not is_debuffed(card)}


def matches_suit(card, suit, modifiers, *, classifying=False):
    if is_unknown(card) or enhancement(card) == "m_stone":
        return False
    if is_debuffed(card) and not classifying:
        return False
    if enhancement(card) == "m_wild" and not is_debuffed(card):
        return True
    base = card.get("suit")
    return base == suit or (
        "j_smeared" in modifiers and any(base in group and suit in group for group in (
            ("Spades", "Clubs"), ("Hearts", "Diamonds"),
        ))
    )


@dataclass(frozen=True)
class HandResult:
    hand_type: str | None
    scoring_indices: tuple[int, ...]
    patterns: frozenset[str]
    unknown_indices: tuple[int, ...]


def classify_hand(cards, jokers=()) -> HandResult:
    """Return the best visible hand and all qualifying 'contains hand' patterns."""
    modifiers = active_jokers(jokers)
    unknown = tuple(i for i, card in enumerate(cards) if is_unknown(card))
    groups = defaultdict(list)
    stones = []
    for i, card in enumerate(cards):
        if i in unknown:
            continue
        if enhancement(card) == "m_stone":
            stones.append(i)
        else:
            groups[card["rank"]].append(i)

    ranked = [groups[rank] for rank in sorted(groups, reverse=True)]
    same = {size: [group for group in ranked if len(group) == size]
            for size in range(2, 6)}
    minimum = 4 if "j_four_fingers" in modifiers else 5
    flush = ()
    straight = ()
    if minimum <= len(cards) <= 5:
        for suit in SUITS:
            matches = tuple(i for i, card in enumerate(cards)
                            if matches_suit(card, suit, modifiers, classifying=True))
            if len(matches) >= minimum:
                flush = matches
                break
        # Ace can start or end a run. Shortcut allows a single missing rank
        # between each pair of consecutive present ranks.
        run = []
        gap = 0
        for rank in range(1, 15):
            found = groups.get(14 if rank == 1 else rank)
            if found:
                run.append(found)
                gap = 0
                if len(run) >= minimum:
                    straight = tuple(i for group in run for i in group)
            elif "j_shortcut" in modifiers and gap == 0:
                gap = 1
            else:
                if straight:
                    break
                run = []
                gap = 0

    five, four, three, pair = (same[size] for size in (5, 4, 3, 2))
    house = three[0] + pair[0] if three and pair else ()
    two_pair = pair[0] + pair[1] if len(pair) >= 2 else house
    selections = {
        "Flush Five": five[0] if five and flush else (),
        "Flush House": house if flush else (),
        "Five of a Kind": five[0] if five else (),
        "Straight Flush": (*flush, *straight) if flush and straight else (),
        "Four of a Kind": four[0] if four else (),
        "Full House": house,
        "Flush": flush,
        "Straight": straight,
        "Three of a Kind": three[0] if three else (),
        "Two Pair": two_pair,
        "Pair": pair[0] if pair else (),
        "High Card": ranked[0][:1] if ranked else (),
    }
    hand_type = next((name for name in HAND_TYPES if selections[name]), None)
    if hand_type is None and stones:
        hand_type = "High Card"
    patterns = {name for name, indices in selections.items() if indices}
    if four or five:
        patterns.update(("Four of a Kind", "Three of a Kind", "Pair"))
    if three:
        patterns.add("Pair")
    scoring = set(selections.get(hand_type, ())) | set(stones)
    if "j_splash" in modifiers:
        scoring.update(set(range(len(cards))) - set(unknown))
    return HandResult(hand_type, tuple(sorted(scoring)), frozenset(patterns), unknown)
