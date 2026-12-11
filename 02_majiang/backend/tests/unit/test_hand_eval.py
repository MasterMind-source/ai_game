"""Unit tests for tile helpers, win detection, gen counting, tenpai, and shanten."""

from majiang.core.hand_eval import (
    can_win_hand,
    count_gens,
    enumerate_standard_decompositions,
    estimate_shanten,
    find_waiting_tiles,
    is_seven_pairs,
    is_standard_win,
)
from majiang.core.tiles import SUITED_TILE_TYPES, sort_tiles, tile_display_zh


def test_standard_win_and_decompositions() -> None:
    hand = [
        "1W", "2W", "3W",
        "4W", "5W", "6W",
        "7T", "8T", "9T",
        "2B", "2B", "2B",
        "5B", "5B",
    ]
    assert is_standard_win(hand)
    assert can_win_hand(hand, missing_suit=None)
    decomps = enumerate_standard_decompositions(hand)
    assert len(decomps) >= 1
    assert any(d.pair == "5B" for d in decomps)


def test_standard_win_with_open_melds() -> None:
    # 2 open melds -> 8 concealed tiles (2 melds + 1 pair)
    melds = [
        {"type": "peng", "tiles": ["3W", "3W", "3W"]},
        {"type": "gang_ming", "tiles": ["8T", "8T", "8T", "8T"]},
    ]
    hand = ["1W", "2W", "3W", "5T", "5T", "5T", "9T", "9T"]
    assert can_win_hand(hand, melds, missing_suit="B")
    # Missing suit violation in hand blocks win
    assert not can_win_hand(hand, melds, missing_suit="W")
    # Missing suit violation in meld also blocks win
    assert not can_win_hand(["5T", "5T"], melds, missing_suit="T")


def test_seven_pairs_and_dragon_seven_pairs() -> None:
    seven_pairs = [
        "1W", "1W", "3W", "3W", "5W", "5W",
        "2T", "2T", "4T", "4T", "6T", "6T",
        "9T", "9T",
    ]
    assert is_seven_pairs(seven_pairs)
    assert count_gens(seven_pairs, []) == 0

    dragon_seven = [
        "1W", "1W", "1W", "1W", "5W", "5W",
        "2T", "2T", "4T", "4T", "6T", "6T",
        "9T", "9T",
    ]
    assert is_seven_pairs(dragon_seven)
    assert count_gens(dragon_seven, []) == 1
    # Open meld disables seven pairs
    assert not is_seven_pairs(dragon_seven, melds=[{"type": "peng", "tiles": ["1W"] * 3}])


def test_find_waiting_tiles_and_shanten() -> None:
    # Pure two-sided wait on 3W and 6W
    hand = [
        "4W", "5W",
        "1T", "2T", "3T",
        "4T", "5T", "6T",
        "7T", "8T", "9T",
        "2W", "2W",
    ]
    waits = find_waiting_tiles(hand, [], candidate_tiles=SUITED_TILE_TYPES, missing_suit="B")
    assert set(waits) == {"3W", "6W"}
    assert estimate_shanten(hand, [], missing_suit="B") == 0
    assert estimate_shanten([*hand, "3W"], [], missing_suit="B") == -1

    # Missing-suit tile prevents tenpai
    bad_hand = ["1B", *hand[1:]]
    assert find_waiting_tiles(bad_hand, [], candidate_tiles=SUITED_TILE_TYPES, missing_suit="B") == []
    assert estimate_shanten(bad_hand, [], missing_suit="B") >= 1


def test_tile_sort_and_zh() -> None:
    assert sort_tiles(["9B", "1W", "3T", "2W"]) == ["1W", "2W", "3T", "9B"]
    assert tile_display_zh("1W") == "一万"
    assert tile_display_zh("9B") == "九筒"
