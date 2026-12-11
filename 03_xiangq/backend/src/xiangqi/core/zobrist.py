"""Deterministic Zobrist hashing."""
from __future__ import annotations

import random

_rng = random.Random(0xC0FFEE)
PIECE_KEYS = tuple(tuple(_rng.getrandbits(64) for _ in range(15)) for _ in range(90))
SIDE_KEY = _rng.getrandbits(64)


def hash_board(squares: list[int] | tuple[int, ...], side: int) -> int:
    value = 0
    for index, piece in enumerate(squares):
        if piece:
            value ^= PIECE_KEYS[index][piece + 7]
    return value ^ (SIDE_KEY if side == 1 else 0)
