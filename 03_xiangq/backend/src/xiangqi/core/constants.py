"""Frozen Xiangqi coordinates, pieces, and move encoding."""
from __future__ import annotations

EMPTY = 0
RED, BLACK = 1, -1
R_KING, R_ADVISOR, R_ELEPHANT, R_HORSE, R_ROOK, R_CANNON, R_PAWN = range(1, 8)
B_KING, B_ADVISOR, B_ELEPHANT, B_HORSE, B_ROOK, B_CANNON, B_PAWN = range(-1, -8, -1)
STANDARD_INITIAL_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"
INITIAL_FEN = STANDARD_INITIAL_FEN


def sq(row: int, col: int) -> int:
    if not (0 <= row < 10 and 0 <= col < 9):
        raise ValueError("square out of range")
    return row * 9 + col


def row_of(square: int) -> int:
    return square // 9


def col_of(square: int) -> int:
    return square % 9


def encode_move(from_sq: int, to_sq: int) -> int:
    if not (0 <= from_sq < 90 and 0 <= to_sq < 90) or from_sq == to_sq:
        raise ValueError("invalid move squares")
    return from_sq | (to_sq << 7)


def move_from_sq(move: int) -> int:
    return move & 0x7F


def move_to_sq(move: int) -> int:
    return (move >> 7) & 0x7F


def sq_to_ucci(square: int) -> str:
    return f"{chr(97 + col_of(square))}{9 - row_of(square)}"


def ucci_to_sq(value: str) -> int:
    if len(value) != 2 or not ("a" <= value[0] <= "i") or not value[1].isdigit():
        raise ValueError("invalid UCCI square")
    row = 9 - int(value[1])
    if not 0 <= row < 10:
        raise ValueError("invalid UCCI rank")
    return sq(row, ord(value[0]) - 97)


def move_to_ucci(move: int) -> str:
    return sq_to_ucci(move_from_sq(move)) + sq_to_ucci(move_to_sq(move))


def side_of(piece: int) -> int:
    return RED if piece > 0 else BLACK
