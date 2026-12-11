from __future__ import annotations

import json
import random
from pathlib import Path

from xiangqi.core.board import StandardBoard, ucci_to_move
from xiangqi.core.constants import BLACK, RED, move_to_sq
from xiangqi.core.perft import divide, perft

FIXTURE_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "perft_reference.json"


def _brute_force_is_in_check(board: StandardBoard, side: int) -> bool:
    """Reference O(N) check detector verifying O(1)-ray is_in_check has zero discrepancy."""
    king_sq = board.king_sq[side]
    if king_sq < 0:
        return True
    # Check flying general directly
    enemy_king = board.king_sq[-side]
    if enemy_king >= 0 and (king_sq % 9) == (enemy_king % 9):
        step = 9 if enemy_king > king_sq else -9
        cur = king_sq + step
        clear = True
        while cur != enemy_king:
            if board.squares[cur] != 0:
                clear = False
                break
            cur += step
        if clear:
            return True
    saved = board.side_to_move
    board.side_to_move = -side
    try:
        for mv in board.generate_pseudo_legal_moves():
            if move_to_sq(mv) == king_sq:
                return True
        return False
    finally:
        board.side_to_move = saved


def test_perft_matches_reference_fixture() -> None:
    ref = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    board = StandardBoard.from_fen(ref["fen"])
    assert perft(board, 1) == 44
    assert perft(board, 2) == 1920
    assert perft(board, 3) == 79666
    assert divide(board, 2) == ref["divide_depth_2"]


def test_fen_roundtrip_and_make_undo_zobrist() -> None:
    board = StandardBoard()
    initial_fen = board.to_fen()
    initial_hash = board.zobrist_hash
    for mv in board.generate_legal_moves():
        tok = board.make_move(mv)
        assert board.zobrist_hash != initial_hash
        board.undo_move(tok)
        assert board.zobrist_hash == initial_hash
        assert board.to_fen() == initial_fen


def test_flying_general_is_illegal() -> None:
    # Red king e0, Black king e9, only Red rook at e5 blocking them
    board = StandardBoard.from_fen("4k4/9/9/9/4R4/9/9/9/9/4K4 w - - 0 1")
    # Moving rook off the e-file exposes flying general -> must be illegal
    assert not board.is_legal_move(ucci_to_move("e5d5"))
    # Moving rook along the e-file keeps kings separated -> legal
    assert board.is_legal_move(ucci_to_move("e5e6"))


def test_horse_leg_and_elephant_eye_blocking() -> None:
    # Red horse on b0, own pawn on b1 blocks forward jumps a2/c2 (Black king on d9 avoids flying general)
    board = StandardBoard.from_fen("3k5/9/9/9/9/9/9/9/1P7/1N2K4 w - - 0 1")
    assert not board.is_legal_move(ucci_to_move("b0c2"))
    assert not board.is_legal_move(ucci_to_move("b0a2"))
    assert board.is_legal_move(ucci_to_move("b0d1"))

    # Red elephant on c0, piece on d1 blocks e2
    board2 = StandardBoard.from_fen("3k5/9/9/9/9/9/9/9/3P5/2B1K4 w - - 0 1")
    assert not board2.is_legal_move(ucci_to_move("c0e2"))
    assert board2.is_legal_move(ucci_to_move("c0a2"))


def test_ray_is_in_check_matches_bruteforce_on_50_random_positions() -> None:
    rng = random.Random(20261201)
    board = StandardBoard()
    for _ in range(50):
        assert board.is_in_check(RED) == _brute_force_is_in_check(board, RED)
        assert board.is_in_check(BLACK) == _brute_force_is_in_check(board, BLACK)
        legal = board.generate_legal_moves()
        if not legal:
            board = StandardBoard()
            continue
        board.make_move(rng.choice(legal))
