"""Hand evaluation: win checks, decompositions, seven pairs (strict/dragon), gen count, tenpai, and shanten."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from majiang.core.tiles import (
    SUIT_CODES,
    SUITED_TILE_TYPES,
    count_all_visible_tiles,
    is_suited_tile,
    tile_rank,
    tile_suit,
)


@dataclass(frozen=True)
class MeldUnit:
    """One decomposed group from a concealed hand."""

    kind: str  # "triplet" | "sequence"
    tiles: tuple[str, str, str]


@dataclass(frozen=True)
class HandDecomposition:
    """One complete 3n+2 decomposition of a concealed hand."""

    pair: str
    melds: tuple[MeldUnit, ...]


def _decompose_suit_melds(
    suit: str, counts: list[int], start_idx: int = 0
) -> list[list[MeldUnit]]:
    idx = start_idx
    while idx < 9 and counts[idx] == 0:
        idx += 1
    if idx == 9:
        return [[]]

    results: list[list[MeldUnit]] = []

    if counts[idx] >= 3:
        counts[idx] -= 3
        tile = f"{idx + 1}{suit}"
        unit = MeldUnit("triplet", (tile, tile, tile))
        for sub in _decompose_suit_melds(suit, counts, idx):
            results.append([unit, *sub])
        counts[idx] += 3

    if idx <= 6 and counts[idx] >= 1 and counts[idx + 1] >= 1 and counts[idx + 2] >= 1:
        counts[idx] -= 1
        counts[idx + 1] -= 1
        counts[idx + 2] -= 1
        unit = MeldUnit(
            "sequence", (f"{idx + 1}{suit}", f"{idx + 2}{suit}", f"{idx + 3}{suit}")
        )
        for sub in _decompose_suit_melds(suit, counts, idx):
            results.append([unit, *sub])
        counts[idx] += 1
        counts[idx + 1] += 1
        counts[idx + 2] += 1

    return results


def _can_decompose_suit_melds(counts: list[int], start_idx: int = 0) -> bool:
    idx = start_idx
    while idx < 9 and counts[idx] == 0:
        idx += 1
    if idx == 9:
        return True

    if counts[idx] >= 3:
        counts[idx] -= 3
        if _can_decompose_suit_melds(counts, idx):
            counts[idx] += 3
            return True
        counts[idx] += 3

    if idx <= 6 and counts[idx] >= 1 and counts[idx + 1] >= 1 and counts[idx + 2] >= 1:
        counts[idx] -= 1
        counts[idx + 1] -= 1
        counts[idx + 2] -= 1
        if _can_decompose_suit_melds(counts, idx):
            counts[idx] += 1
            counts[idx + 1] += 1
            counts[idx + 2] += 1
            return True
        counts[idx] += 1
        counts[idx + 1] += 1
        counts[idx + 2] += 1

    return False


def is_seven_pairs(
    hand: list[str],
    melds: list[dict[str, Any]] | None = None,
    *,
    allow_four_as_two_pairs: bool = True,
) -> bool:
    """Return True if hand is 14 concealed tiles forming 7 pairs.

    When allow_four_as_two_pairs=True (Sichuan / Chinese rules), 4 identical tiles count as 2 pairs
    (enabling 龙七对 / 双龙七对 / 三龙七对). When False, 7 distinct tile types are required.
    """
    if melds and len(melds) > 0:
        return False
    if len(hand) != 14:
        return False
    counts = Counter(hand)
    if not allow_four_as_two_pairs:
        return len(counts) == 7 and all(cnt == 2 for cnt in counts.values())
    return all(cnt in (2, 4) for cnt in counts.values()) and sum(
        cnt // 2 for cnt in counts.values()
    ) == 7


def is_standard_win(hand: list[str]) -> bool:
    """Fast check for standard 3n+2 winning shape on concealed hand tiles."""
    if len(hand) % 3 != 2:
        return False

    by_suit: dict[str, list[int]] = {s: [0] * 9 for s in SUIT_CODES}
    honors: Counter[str] = Counter()

    for tile in hand:
        if is_suited_tile(tile):
            by_suit[tile_suit(tile)][tile_rank(tile) - 1] += 1
        else:
            honors[tile] += 1

    pair_candidates: list[str] = []
    for s in SUIT_CODES:
        rem = sum(by_suit[s]) % 3
        if rem == 1:
            return False
        if rem == 2:
            pair_candidates.append(s)

    honor_pair_tiles = [t for t, c in honors.items() if c % 3 == 2]
    if any(c % 3 == 1 for c in honors.values()):
        return False
    if len(pair_candidates) + len(honor_pair_tiles) != 1:
        return False

    for s in SUIT_CODES:
        if s not in pair_candidates and not _can_decompose_suit_melds(by_suit[s]):
            return False

    if honor_pair_tiles:
        return True

    pair_suit = pair_candidates[0]
    arr = by_suit[pair_suit]
    for idx in range(9):
        if arr[idx] >= 2:
            arr[idx] -= 2
            ok = _can_decompose_suit_melds(arr)
            arr[idx] += 2
            if ok:
                return True
    return False


def enumerate_standard_decompositions(hand: list[str]) -> list[HandDecomposition]:
    """Enumerate all valid 3n+2 decompositions of a concealed hand."""
    if len(hand) % 3 != 2:
        return []

    by_suit: dict[str, list[int]] = {s: [0] * 9 for s in SUIT_CODES}
    honors: Counter[str] = Counter()

    for tile in hand:
        if is_suited_tile(tile):
            by_suit[tile_suit(tile)][tile_rank(tile) - 1] += 1
        else:
            honors[tile] += 1

    pair_suits: list[str] = []
    for s in SUIT_CODES:
        rem = sum(by_suit[s]) % 3
        if rem == 1:
            return []
        if rem == 2:
            pair_suits.append(s)

    if any(c % 3 == 1 for c in honors.values()):
        return []
    honor_pairs = [t for t, c in honors.items() if c % 3 == 2]
    if len(pair_suits) + len(honor_pairs) != 1:
        return []

    fixed_honor_melds: list[MeldUnit] = []
    for t, c in honors.items():
        for _ in range(c // 3):
            fixed_honor_melds.append(MeldUnit("triplet", (t, t, t)))

    suit_meld_options: dict[str, list[list[MeldUnit]]] = {}
    for s in SUIT_CODES:
        if s not in pair_suits:
            opts = _decompose_suit_melds(s, by_suit[s])
            if not opts:
                return []
            suit_meld_options[s] = opts

    decompositions: list[HandDecomposition] = []

    def _combine(pair_tile: str, pair_suit_opts: list[list[MeldUnit]]) -> None:
        other_suits = [s for s in SUIT_CODES if s not in pair_suits]
        lists: list[list[list[MeldUnit]]] = [pair_suit_opts] + [
            suit_meld_options[s] for s in other_suits
        ]

        def _cartesian(i: int, acc: list[MeldUnit]) -> None:
            if i == len(lists):
                decompositions.append(
                    HandDecomposition(pair=pair_tile, melds=tuple(acc + fixed_honor_melds))
                )
                return
            for part in lists[i]:
                _cartesian(i + 1, acc + part)

        _cartesian(0, [])

    if honor_pairs:
        _combine(honor_pairs[0], [[]])
    else:
        ps = pair_suits[0]
        arr = by_suit[ps]
        for idx in range(9):
            if arr[idx] >= 2:
                arr[idx] -= 2
                opts = _decompose_suit_melds(ps, arr)
                arr[idx] += 2
                if opts:
                    _combine(f"{idx + 1}{ps}", opts)

    return decompositions


def has_missing_suit_tile(
    hand: Iterable[str],
    melds: Iterable[dict[str, Any]],
    missing_suit: str | None,
) -> bool:
    """Return True if player still holds or melded any tile of their declared missing suit."""
    if not missing_suit:
        return False
    for t in hand:
        if t != "BACK" and tile_suit(t) == missing_suit:
            return True
    for m in melds:
        for t in m.get("tiles", ()):
            if t != "BACK" and tile_suit(t) == missing_suit:
                return True
    return False


def count_gens(hand: Iterable[str], melds: Iterable[dict[str, Any]]) -> int:
    """Count number of 4-of-a-kind sets ('根') across concealed hand and melds."""
    counts = count_all_visible_tiles(hand, melds)
    return sum(1 for t, c in counts.items() if t != "BACK" and c >= 4)


def can_win_hand(
    hand: list[str],
    melds: list[dict[str, Any]] | None = None,
    *,
    missing_suit: str | None = None,
    allow_seven_pairs: bool = True,
    allow_dragon_seven_pairs: bool = True,
) -> bool:
    """Check whether hand + melds forms a winning hand under optional constraints."""
    melds = melds or []
    if has_missing_suit_tile(hand, melds, missing_suit):
        return False
    if allow_seven_pairs and is_seven_pairs(
        hand, melds, allow_four_as_two_pairs=allow_dragon_seven_pairs
    ):
        return True
    return is_standard_win(hand)


def find_waiting_tiles(
    hand: list[str],
    melds: list[dict[str, Any]] | None = None,
    *,
    candidate_tiles: Iterable[str] = SUITED_TILE_TYPES,
    missing_suit: str | None = None,
    allow_seven_pairs: bool = True,
    allow_dragon_seven_pairs: bool = True,
) -> list[str]:
    """Return all tile codes that complete a winning hand when added to `hand` (3n+1 tiles)."""
    melds = melds or []
    if len(hand) % 3 != 1:
        return []
    if has_missing_suit_tile(hand, melds, missing_suit):
        return []

    owned = count_all_visible_tiles(hand, melds)
    waiting: list[str] = []
    for tile in candidate_tiles:
        if missing_suit and tile_suit(tile) == missing_suit:
            continue
        if owned[tile] >= 4:
            continue
        if can_win_hand(
            [*hand, tile],
            melds,
            missing_suit=missing_suit,
            allow_seven_pairs=allow_seven_pairs,
            allow_dragon_seven_pairs=allow_dragon_seven_pairs,
        ):
            waiting.append(tile)
    return waiting


def _suit_meld_taatsu_bounds(
    counts: list[int], idx: int, melds: int, taatsu: int, best: list[tuple[int, int]]
) -> None:
    while idx < 9 and counts[idx] == 0:
        idx += 1
    if idx == 9:
        best.append((melds, taatsu))
        return

    if counts[idx] >= 3:
        counts[idx] -= 3
        _suit_meld_taatsu_bounds(counts, idx, melds + 1, taatsu, best)
        counts[idx] += 3

    if idx <= 6 and counts[idx] >= 1 and counts[idx + 1] >= 1 and counts[idx + 2] >= 1:
        counts[idx] -= 1
        counts[idx + 1] -= 1
        counts[idx + 2] -= 1
        _suit_meld_taatsu_bounds(counts, idx, melds + 1, taatsu, best)
        counts[idx] += 1
        counts[idx + 1] += 1
        counts[idx + 2] += 1

    if counts[idx] >= 2:
        counts[idx] -= 2
        _suit_meld_taatsu_bounds(counts, idx, melds, taatsu + 1, best)
        counts[idx] += 2

    if idx <= 7 and counts[idx] >= 1 and counts[idx + 1] >= 1:
        counts[idx] -= 1
        counts[idx + 1] -= 1
        _suit_meld_taatsu_bounds(counts, idx, melds, taatsu + 1, best)
        counts[idx] += 1
        counts[idx + 1] += 1

    if idx <= 6 and counts[idx] >= 1 and counts[idx + 2] >= 1:
        counts[idx] -= 1
        counts[idx + 2] -= 1
        _suit_meld_taatsu_bounds(counts, idx, melds, taatsu + 1, best)
        counts[idx] += 1
        counts[idx + 2] += 1

    _suit_meld_taatsu_bounds(counts, idx + 1, melds, taatsu, best)


@lru_cache(maxsize=65536)
def _suit_best_meld_taatsu(counts_tuple: tuple[int, ...]) -> tuple[int, int]:
    """Cached best (melds, taatsu) for a 9-rank single-suit count tuple."""
    arr = list(counts_tuple)
    res: list[tuple[int, int]] = []
    _suit_meld_taatsu_bounds(arr, 0, 0, 0, res)
    return max(res, key=lambda x: (x[0] * 2 + x[1], x[0]))


def estimate_shanten(
    hand: list[str],
    melds: list[dict[str, Any]] | None = None,
    *,
    missing_suit: str | None = None,
    allow_seven_pairs: bool = True,
    allow_dragon_seven_pairs: bool = True,
) -> int:
    """Estimate shanten (-1 = won, 0 = tenpai, 1 = 1-shanten, ...).

    Accounts for missing-suit tiles in both concealed hand AND open melds.
    """
    melds = melds or []
    if len(hand) % 3 == 2 and can_win_hand(
        hand,
        melds,
        missing_suit=missing_suit,
        allow_seven_pairs=allow_seven_pairs,
        allow_dragon_seven_pairs=allow_dragon_seven_pairs,
    ):
        return -1

    # Missing suit inside open melds cannot be discarded -> permanently un-winnable penalty
    meld_missing_count = 0
    if missing_suit:
        for m in melds:
            for t in m.get("tiles", ()):
                if t != "BACK" and tile_suit(t) == missing_suit:
                    meld_missing_count += 1

    missing_penalty = 0
    filtered_hand = list(hand)
    if missing_suit:
        missing_penalty = sum(1 for t in hand if t != "BACK" and tile_suit(t) == missing_suit)
        filtered_hand = [t for t in hand if t != "BACK" and tile_suit(t) != missing_suit]

    if meld_missing_count > 0:
        return 10 + missing_penalty + meld_missing_count

    open_melds = len(melds)

    # 1. Seven pairs shanten (only when no open melds)
    seven_shanten = 99
    if allow_seven_pairs and open_melds == 0:
        cnt = Counter(filtered_hand)
        if allow_dragon_seven_pairs:
            pairs = sum(c // 2 for c in cnt.values())
            seven_shanten = (6 - min(pairs, 7)) + missing_penalty
        else:
            distinct_pairs = sum(1 for c in cnt.values() if c >= 2)
            distinct_types = len(cnt)
            seven_shanten = (6 - distinct_pairs + max(0, 7 - distinct_types)) + missing_penalty

    # 2. Standard shanten over filtered_hand
    by_suit: dict[str, list[int]] = {s: [0] * 9 for s in SUIT_CODES}
    honors: Counter[str] = Counter()
    for t in filtered_hand:
        if is_suited_tile(t):
            by_suit[tile_suit(t)][tile_rank(t) - 1] += 1
        else:
            honors[t] += 1

    def _eval_no_pair() -> int:
        total_m = open_melds
        total_t = 0
        for s in SUIT_CODES:
            best_m, best_t = _suit_best_meld_taatsu(tuple(by_suit[s]))
            total_m += best_m
            total_t += best_t
        for c in honors.values():
            if c >= 3:
                total_m += 1
            elif c == 2:
                total_t += 1
        usable_t = min(total_t, max(0, 4 - total_m))
        return 8 - 2 * min(total_m, 4) - usable_t

    best_std = _eval_no_pair()

    for s in SUIT_CODES:
        arr = by_suit[s]
        for idx in range(9):
            if arr[idx] >= 2:
                arr[idx] -= 2
                score = _eval_no_pair() - 1
                arr[idx] += 2
                best_std = min(best_std, score)

    for h, c in list(honors.items()):
        if c >= 2:
            honors[h] -= 2
            score = _eval_no_pair() - 1
            honors[h] += 2
            best_std = min(best_std, score)

    std_shanten = max(0, best_std) + missing_penalty
    return min(std_shanten, seven_shanten)
