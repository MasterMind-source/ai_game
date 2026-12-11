"""Pure objective rule toolkit exposed to scripted strategies (ZERO eval/PST/search code)."""
from __future__ import annotations

from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import (
    BLACK,
    RED,
    col_of,
    encode_move,
    move_from_sq,
    move_to_sq,
    move_to_ucci,
    row_of,
    side_of,
    sq,
    sq_to_ucci,
    ucci_to_sq,
)
from xiangqi.core.notation import move_to_chinese
from xiangqi.players.base import FairObservation


def board_from_observation(observation: FairObservation) -> StandardBoard:
    """Create a fresh, isolated StandardBoard copy from a FairObservation."""
    return StandardBoard(
        squares=list(observation.squares),
        side_to_move=observation.side_to_move,
        no_capture_plies=observation.no_capture_plies,
    )


def position_count_map(observation: FairObservation) -> dict[int, int]:
    """Return a mutable dict copy of (zobrist_hash -> count) for repetition awareness."""
    return dict(observation.position_counts)


def is_crossed_river(square: int, side: int) -> bool:
    r = row_of(square)
    return r <= 4 if side == RED else r >= 5


def is_in_palace(square: int, side: int) -> bool:
    r, c = row_of(square), col_of(square)
    if not (3 <= c <= 5):
        return False
    return (7 <= r <= 9) if side == RED else (0 <= r <= 2)


__all__ = [
    "BLACK",
    "RED",
    "StandardBoard",
    "board_from_observation",
    "col_of",
    "encode_move",
    "is_crossed_river",
    "is_in_palace",
    "move_from_sq",
    "move_to_chinese",
    "move_to_sq",
    "move_to_ucci",
    "position_count_map",
    "row_of",
    "side_of",
    "sq",
    "sq_to_ucci",
    "ucci_to_sq",
]
