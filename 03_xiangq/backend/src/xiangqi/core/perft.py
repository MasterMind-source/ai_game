"""Perft (performance & move-generation correctness test) utilities."""
from __future__ import annotations

from .board import StandardBoard
from .constants import move_to_ucci


def perft(board: StandardBoard, depth: int) -> int:
    """Count legal leaf nodes at *depth* from *board*."""
    if depth <= 0:
        return 1
    moves = board.generate_legal_moves()
    if depth == 1:
        return len(moves)
    total = 0
    for move in moves:
        token = board.make_move(move)
        total += perft(board, depth - 1)
        board.undo_move(token)
    return total


def divide(board: StandardBoard, depth: int) -> dict[str, int]:
    """Return UCCI-keyed perft node counts for each legal root move."""
    result: dict[str, int] = {}
    for move in board.generate_legal_moves():
        token = board.make_move(move)
        result[move_to_ucci(move)] = perft(board, max(0, depth - 1))
        board.undo_move(token)
    return dict(sorted(result.items()))
