"""Tile encoding, deck constants, sorting, and human-readable formatting."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

SUIT_CODES: tuple[str, ...] = ("W", "T", "B")
ALL_SUIT_ORDER: dict[str, int] = {"W": 0, "T": 1, "B": 2, "F": 3, "Z": 4}

SUITED_TILE_TYPES: tuple[str, ...] = tuple(
    f"{rank}{suit}" for suit in SUIT_CODES for rank in range(1, 10)
)

WIND_TILE_TYPES: tuple[str, ...] = ("EW", "SW", "WW", "NW")
DRAGON_TILE_TYPES: tuple[str, ...] = ("RD", "GD", "WD")
HONOR_TILE_TYPES: tuple[str, ...] = WIND_TILE_TYPES + DRAGON_TILE_TYPES
STANDARD_TILE_TYPES: tuple[str, ...] = SUITED_TILE_TYPES + HONOR_TILE_TYPES

_TILE_INDEX: dict[str, int] = {code: idx for idx, code in enumerate(STANDARD_TILE_TYPES)}

_ZH_NUM = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八", 9: "九"}
_ZH_SUIT = {"W": "万", "T": "条", "B": "筒"}
_ZH_HONOR = {
    "EW": "东风",
    "SW": "南风",
    "WW": "西风",
    "NW": "北风",
    "RD": "红中",
    "GD": "发财",
    "WD": "白板",
}


def tile_suit(code: str) -> str:
    """Return suit code: 'W', 'T', 'B', 'F', or 'Z'."""
    if len(code) == 2 and code[0].isdigit() and code[1] in ("W", "T", "B"):
        return code[1]
    if code in WIND_TILE_TYPES:
        return "F"
    if code in DRAGON_TILE_TYPES:
        return "Z"
    raise ValueError(f"Invalid tile code: {code!r}")


def tile_rank(code: str) -> int:
    """Return 1..9 for suited tiles, or 0 for honor tiles."""
    if len(code) == 2 and code[0].isdigit() and code[1] in ("W", "T", "B"):
        return int(code[0])
    if code in HONOR_TILE_TYPES:
        return 0
    raise ValueError(f"Invalid tile code: {code!r}")


def is_suited_tile(code: str) -> bool:
    return tile_suit(code) in SUIT_CODES


def is_terminal_or_honor(code: str) -> bool:
    if not is_suited_tile(code):
        return True
    rank = tile_rank(code)
    return rank == 1 or rank == 9


def tile_sort_key(code: str) -> int:
    return _TILE_INDEX.get(code, 999)


def sort_tiles(tiles: Iterable[str]) -> list[str]:
    return sorted(tiles, key=tile_sort_key)


def count_by_suit(tiles: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {"W": 0, "T": 0, "B": 0}
    for t in tiles:
        s = tile_suit(t)
        counts[s] = counts.get(s, 0) + 1
    return counts


def tile_display_zh(code: str) -> str:
    if code in _ZH_HONOR:
        return _ZH_HONOR[code]
    return f"{_ZH_NUM[tile_rank(code)]}{_ZH_SUIT[tile_suit(code)]}"


def count_all_visible_tiles(
    hand: Iterable[str], melds: Iterable[dict]
) -> Counter[str]:
    counter: Counter[str] = Counter(hand)
    for meld in melds:
        for t in meld.get("tiles", ()):
            counter[t] += 1
    return counter
