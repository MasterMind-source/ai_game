from __future__ import annotations

from xiangqi.core.adjudication import Adjudicator, ReasonCode, StepEvidence
from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import BLACK, RED


def test_checkmate_and_stalemate_are_both_losses() -> None:
    adj = Adjudicator()
    # Classic double-rook checkmate: Black king on e9 checked by d9 rook (protected by d8 rook), e8 rook seals rank 8
    mate_board = StandardBoard.from_fen("3Rk4/3RR4/9/9/9/9/9/9/9/4K4 b - - 0 1")
    res = adj.adjudicate(mate_board)
    assert res.terminal and res.reason_code == ReasonCode.CHECKMATE and res.winner == RED

    # Stalemate: Black king at d9 (col 3, row 0), NOT in check, but d8/e9 controlled by Red rooks
    # Red rook on c8 controls row 1 (d8), Red rook on e7 controls col 4 (e9), Red king on f0 avoids flying general
    stale_board = StandardBoard.from_fen("3k5/2R6/4R4/9/9/9/9/9/9/5K3 b - - 0 1")
    assert not stale_board.is_in_check(BLACK)
    assert len(stale_board.generate_legal_moves()) == 0
    res_stale = adj.adjudicate(stale_board)
    assert res_stale.terminal and res_stale.reason_code == ReasonCode.STALEMATE_LOSS
    assert res_stale.winner == RED


def test_perpetual_check_loses_for_checking_side() -> None:
    adj = Adjudicator(repetition_limit=3)
    board = StandardBoard()
    h = board.zobrist_hash
    # Simulate 3 occurrences of hash h with RED checking every turn, BLACK never checking
    history = [
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED, is_check=False),
        StepEvidence(zobrist_hash=111, side=RED, side_to_move_after=BLACK, is_check=True),
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED, is_check=False),
        StepEvidence(zobrist_hash=111, side=RED, side_to_move_after=BLACK, is_check=True),
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED, is_check=False),
    ]
    res = adj.adjudicate(board, history)
    assert res.terminal
    assert res.reason_code == ReasonCode.PERPETUAL_CHECK_LOSS
    assert res.winner == BLACK  # RED was the violator -> BLACK wins!


def test_perpetual_chase_and_mutual_repetition_draw() -> None:
    adj = Adjudicator(repetition_limit=3)
    board = StandardBoard()
    h = board.zobrist_hash
    # RED continuously chases unprotected target (10), BLACK does not
    chase_history = [
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED),
        StepEvidence(zobrist_hash=222, side=RED, side_to_move_after=BLACK, attacked_unprotected_targets=(10,)),
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED),
        StepEvidence(zobrist_hash=222, side=RED, side_to_move_after=BLACK, attacked_unprotected_targets=(10,)),
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED),
    ]
    res = adj.adjudicate(board, chase_history)
    assert res.terminal and res.reason_code == ReasonCode.PERPETUAL_CHASE_LOSS
    assert res.winner == BLACK

    # Idle repetition -> REPETITION_DRAW
    idle_history = [
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED),
        StepEvidence(zobrist_hash=333, side=RED, side_to_move_after=BLACK),
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED),
        StepEvidence(zobrist_hash=333, side=RED, side_to_move_after=BLACK),
        StepEvidence(zobrist_hash=h, side=BLACK, side_to_move_after=RED),
    ]
    res_draw = adj.adjudicate(board, idle_history)
    assert res_draw.terminal and res_draw.reason_code == ReasonCode.REPETITION_DRAW
    assert res_draw.winner is None


def test_natural_limit_and_insufficient_material() -> None:
    adj = Adjudicator(natural_limit_plies=120)
    b_limit = StandardBoard.from_fen("4k4/9/9/9/9/9/9/9/4R4/4K4 w - - 120 61")
    res = adj.adjudicate(b_limit)
    assert res.terminal and res.reason_code == ReasonCode.NATURAL_LIMIT_DRAW

    b_dead = StandardBoard.from_fen("3ak4/9/4b4/9/9/9/9/4B4/9/3AK4 w - - 0 1")
    res_dead = adj.adjudicate(b_dead)
    assert res_dead.terminal and res_dead.reason_code == ReasonCode.INSUFFICIENT_MATERIAL_DRAW
