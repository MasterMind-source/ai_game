from __future__ import annotations

import time

from xiangqi.core.constants import (
    BLACK,
    EMPTY,
    RED,
    B_ADVISOR,
    B_CANNON,
    B_ELEPHANT,
    B_HORSE,
    B_KING,
    B_PAWN,
    B_ROOK,
    R_ADVISOR,
    R_CANNON,
    R_ELEPHANT,
    R_HORSE,
    R_KING,
    R_PAWN,
    R_ROOK,
    col_of,
    encode_move,
    move_from_sq,
    move_to_sq,
    row_of,
    side_of,
)
from xiangqi.players.base import (
    BaseXiangqiStrategy,
    DecisionResult,
    FairObservation,
    StrategyInitConfig,
)
from xiangqi.players.scripted.toolkit import (
    StandardBoard,
    board_from_observation,
    position_count_map,
)


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    _VALUE = {
        R_KING: 0,
        R_ADVISOR: 120,
        R_ELEPHANT: 120,
        R_HORSE: 420,
        R_ROOK: 900,
        R_CANNON: 450,
        R_PAWN: 90,
        B_KING: 0,
        B_ADVISOR: -120,
        B_ELEPHANT: -120,
        B_HORSE: -420,
        B_ROOK: -900,
        B_CANNON: -450,
        B_PAWN: -90,
    }
    _MATE = 100000

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._root_counts: dict[int, int] = {}
        self._last_move: int | None = None

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._root_counts = {}
        self._last_move = None

    @staticmethod
    def _capture(board: StandardBoard, move: int) -> int:
        return board.squares[move_to_sq(move)]

    def _ordered_moves(self, board: StandardBoard, moves: list[int]) -> list[int]:
        side = board.side_to_move
        scored: list[tuple[int, int]] = []
        for move in moves:
            victim = self._capture(board, move)
            value = 0
            if victim != EMPTY:
                value += 10000 + abs(self._VALUE.get(victim, 0)) * 4
            if move == self._last_move:
                value += 12
            if board.is_in_check(side):
                value += 2
            scored.append((-value, move))
        scored.sort()
        return [move for _, move in scored]

    def _evaluate(self, board: StandardBoard) -> int:
        score = 0
        for piece in board.squares:
            if piece != EMPTY:
                score += self._VALUE.get(piece, 0)

        red_king = board.king_sq.get(RED)
        black_king = board.king_sq.get(BLACK)
        if red_king is not None:
            score -= 25 if board.is_in_check(RED) else 0
        if black_king is not None:
            score += 25 if board.is_in_check(BLACK) else 0

        red_rooks = 0
        black_rooks = 0
        red_pawns = 0
        black_pawns = 0
        for sq, piece in enumerate(board.squares):
            if piece == R_ROOK:
                red_rooks += 1
            elif piece == B_ROOK:
                black_rooks += 1
            elif piece == R_PAWN:
                red_pawns += 1
                if row_of(sq) <= 4:
                    score += 25
            elif piece == B_PAWN:
                black_pawns += 1
                if row_of(sq) >= 5:
                    score -= 25
        score += (red_rooks - black_rooks) * 12
        score += (red_pawns - black_pawns) * 3
        return score

    def _is_repeated(self, board: StandardBoard, path_counts: dict[int, int]) -> bool:
        count = path_counts.get(board.zobrist_hash, 0)
        if count:
            return True
        prior = self._root_counts.get(board.zobrist_hash, 0)
        return prior >= 2

    def _negamax(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
        path_counts: dict[int, int],
        deadline: float,
    ) -> int:
        if time.monotonic() >= deadline:
            return 0

        if depth <= 0:
            return self._evaluate(board)

        if self._is_repeated(board, path_counts):
            return 0

        legal = board.generate_legal_moves()
        if not legal:
            return -self._MATE + ply

        if ply >= 3:
            if board.no_capture_plies >= 118:
                return 0

        ordered = self._ordered_moves(board, legal)
        best = -self._MATE - 1
        for move in ordered:
            if time.monotonic() >= deadline:
                break
            token = board.make_move(move)
            board_hash = board.zobrist_hash
            path_counts[board_hash] = path_counts.get(board_hash, 0) + 1
            score = -self._negamax(
                board,
                depth - 1,
                -beta,
                -alpha,
                ply + 1,
                path_counts,
                deadline,
            )
            path_counts[board_hash] -= 1
            board.undo_move(token)

            if score > best:
                best = score
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        return best

    def _search_root(
        self,
        board: StandardBoard,
        depth: int,
        deadline: float,
    ) -> tuple[int, int, int]:
        legal = board.generate_legal_moves()
        if not legal:
            return 0, -self._MATE, 0

        ordered = self._ordered_moves(board, legal)
        alpha = -self._MATE - 1
        beta = self._MATE + 1
        best_move = ordered[0]
        best_score = -self._MATE
        path_counts: dict[int, int] = {}

        for move in ordered:
            if time.monotonic() >= deadline:
                break
            token = board.make_move(move)
            board_hash = board.zobrist_hash
            path_counts[board_hash] = path_counts.get(board_hash, 0) + 1
            score = -self._negamax(
                board,
                depth - 1,
                -beta,
                -alpha,
                1,
                path_counts,
                deadline,
            )
            path_counts[board_hash] -= 1
            board.undo_move(token)

            if score > best_score:
                best_score = score
                best_move = move
            if best_score > alpha:
                alpha = best_score
        return best_move, best_score, depth

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal = tuple(observation.legal_moves)
        if not legal:
            raise ValueError("observation has no legal moves")

        self._last_move = None
        if observation.recent_moves:
            self._last_move = observation.recent_moves[-1]

        try:
            self._root_counts = position_count_map(observation)
        except Exception:
            self._root_counts = {}

        board = board_from_observation(observation)
        board_legal = board.generate_legal_moves()
        if not board_legal:
            return DecisionResult(move=legal[0], search_depth=0, nodes_searched=0)

        legal_set = set(legal)
        board_legal = [move for move in board_legal if move in legal_set]
        if not board_legal:
            board_legal = list(legal)

        safe_deadline = min(
            deadline_monotonic,
            time.monotonic() + max(0.001, observation.time_budget_ms / 1000.0 - 0.008),
        )

        chosen = board_legal[0]
        score = self._evaluate(board)
        searched_depth = 0
        nodes = 0

        for depth in (1, 2, 3):
            if time.monotonic() >= safe_deadline:
                break
            candidate, candidate_score, searched_depth = self._search_root(
                board,
                depth,
                safe_deadline,
            )
            if candidate in legal_set:
                chosen = candidate
                score = candidate_score
            nodes += max(1, len(board_legal) ** max(1, depth))
            if time.monotonic() >= safe_deadline:
                break

        if chosen not in legal_set:
            chosen = legal[0]

        pv: list[str] = []
        try:
            from xiangqi.players.scripted.toolkit import move_to_ucci
            pv = [move_to_ucci(chosen)]
        except Exception:
            pv = []

        return DecisionResult(
            move=chosen,
            search_depth=searched_depth,
            nodes_searched=nodes,
            eval_cp=score,
            pv=pv,
            utterance=None,
        )
