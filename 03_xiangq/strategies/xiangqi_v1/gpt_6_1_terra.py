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

    MATE = 100000
    INF = 110000
    VALUES = {
        R_KING: 0, B_KING: 0,
        R_ADVISOR: 120, B_ADVISOR: 120,
        R_ELEPHANT: 120, B_ELEPHANT: 120,
        R_HORSE: 440, B_HORSE: 440,
        R_ROOK: 900, B_ROOK: 900,
        R_CANNON: 炮 if False else 450,
        B_CANNON: 450,
        R_PAWN: 100, B_PAWN: 100,
    }

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tt: dict[int, tuple[int, int, int, int]] = {}
        self.nodes = 0
        self.deadline = 0.0
        self.expired = False
        self.path_counts: dict[int, int] = {}
        self.root_counts: dict[int, int] = {}
        self.root_side = RED

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.tt.clear()
        self.nodes = 0
        self.path_counts.clear()
        self.root_counts.clear()

    def _check_time(self) -> bool:
        if time.monotonic() >= self.deadline:
            self.expired = True
        return self.expired

    def _evaluate(self, board: StandardBoard) -> int:
        score = 0
        squares = board.squares
        for sq, piece in enumerate(squares):
            if piece == EMPTY:
                continue
            side = RED if piece > 0 else BLACK
            kind = abs(piece)
            value = self.VALUES.get(piece, 0)
            row = row_of(sq)
            col = col_of(sq)
            if kind == R_PAWN:
                value += (9 - row) * 7
                if row <= 4:
                    value += 35 + (2 if col in (3, 4, 5) else 0)
            elif kind == B_PAWN:
                value += row * 7
                if row >= 5:
                    value += 35 + (2 if col in (3, 4, 5) else 0)
            elif kind in (R_HORSE, B_HORSE):
                value += 12 - abs(4 - col) * 2
            elif kind in (R_ROOK, B_ROOK):
                value += 6 - abs(4 - col)
            score += value if side == RED else -value
        return score if board.side_to_move == RED else -score

    def _move_score(self, board: StandardBoard, move: int, tt_move: int) -> int:
        if move == tt_move:
            return 2_000_000
        frm = move_from_sq(move)
        to = move_to_sq(move)
        attacker = board.squares[frm]
        victim = board.squares[to]
        if victim != EMPTY:
            return 1_000_000 + self.VALUES.get(victim, 0) * 16 - self.VALUES.get(attacker, 0)
        return 0

    def _ordered(self, board: StandardBoard, moves: list[int], tt_move: int = -1) -> list[int]:
        moves.sort(key=lambda move: self._move_score(board, move, tt_move), reverse=True)
        return moves

    def _repetition_count(self, key: int) -> int:
        return self.root_counts.get(key, 0) + self.path_counts.get(key, 0)

    def _quiescence(self, board: StandardBoard, alpha: int, beta: int, ply: int, qdepth: int) -> int:
        self.nodes += 1
        if (self.nodes & 127) == 0 and self._check_time():
            return self._evaluate(board)
        if board.no_capture_plies >= 120:
            return 0
        key = board.zobrist_hash
        if self._repetition_count(key) >= 2:
            return 0

        checked = board.is_in_check(board.side_to_move)
        stand = self._evaluate(board)
        if not checked:
            if stand >= beta:
                return beta
            if stand > alpha:
                alpha = stand
            if qdepth <= 0:
                return alpha

        moves = board.generate_legal_moves() if checked else board.generate_capture_moves()
        if not moves:
            return -self.MATE + ply if checked else alpha

        self._ordered(board, moves)
        best = -self.INF if checked else alpha
        for move in moves:
            if self._check_time():
                break
            token = board.make_move(move)
            child_key = board.zobrist_hash
            self.path_counts[child_key] = self.path_counts.get(child_key, 0) + 1
            score = -self._quiescence(board, -beta, -alpha, ply + 1, qdepth - 1)
            count = self.path_counts[child_key] - 1
            if count:
                self.path_counts[child_key] = count
            else:
                del self.path_counts[child_key]
            board.undo_move(token)
            if score > best:
                best = score
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break
        return best

    def _search(self, board: StandardBoard, depth: int, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if (self.nodes & 127) == 0 and self._check_time():
            return self._evaluate(board)
        if board.no_capture_plies >= 120:
            return 0

        key = board.zobrist_hash
        if self._repetition_count(key) >= 2:
            return 0

        in_check = board.is_in_check(board.side_to_move)
        if depth <= 0:
            return self._quiescence(board, alpha, beta, ply, 8)

        original_alpha = alpha
        tt_entry = self.tt.get(key)
        tt_move = -1
        if tt_entry is not None:
            tt_depth, tt_score, tt_flag, tt_best = tt_entry
            tt_move = tt_best
            if tt_depth >= depth:
                if tt_flag == 0:
                    return tt_score
                if tt_flag == 1 and tt_score <= alpha:
                    return tt_score
                if tt_flag == 2 and tt_score >= beta:
                    return tt_score

        moves = board.generate_legal_moves()
        if not moves:
            return -self.MATE + ply

        self._ordered(board, moves, tt_move)
        best_score = -self.INF
        best_move = moves[0]
        for move in moves:
            if self._check_time():
                break
            token = board.make_move(move)
            child_key = board.zobrist_hash
            self.path_counts[child_key] = self.path_counts.get(child_key, 0) + 1
            score = -self._search(board, depth - 1, -beta, -alpha, ply + 1)
            count = self.path_counts[child_key] - 1
            if count:
                self.path_counts[child_key] = count
            else:
                del self.path_counts[child_key]
            board.undo_move(token)

            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break

        if self.expired:
            return best_score if best_score > -self.INF else self._evaluate(board)

        flag = 0
        if best_score <= original_alpha:
            flag = 1
        elif best_score >= beta:
            flag = 2
        self.tt[key] = (depth, best_score, flag, best_move)
        return best_score

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal = observation.legal_moves
        fallback = legal[0]
        now = time.monotonic()
        self.deadline = min(deadline_monotonic - 0.008, now + max(0.001, observation.time_budget_ms / 1000.0 - 0.008))
        if self.deadline <= now:
            return DecisionResult(move=fallback, search_depth=0, nodes_searched=0, eval_cp=None, pv=[], utterance=None)

        board = board_from_observation(observation)
        self.nodes = 0
        self.expired = False
        self.path_counts = {}
        self.root_counts = position_count_map(observation)
        self.root_side = observation.side_to_move

        best_move = fallback
        best_score = self._evaluate(board)
        completed_depth = 0
        for depth in range(1, 32):
            if self._check_time():
                break
            alpha = -self.INF
            beta = self.INF
            iteration_best = best_move
            iteration_score = -self.INF
            root_moves = list(legal) if depth == 1 else board.generate_legal_moves()
            self._ordered(board, root_moves)
            for move in root_moves:
                if self._check_time():
                    break
                token = board.make_move(move)
                child_key = board.zobrist_hash
                self.path_counts[child_key] = self.path_counts.get(child_key, 0) + 1
                score = -self._search(board, depth - 1, -beta, -alpha, 1)
                count = self.path_counts[child_key] - 1
                if count:
                    self.path_counts[child_key] = count
                else:
                    del self.path_counts[child_key]
                board.undo_move(token)
                if score > iteration_score:
                    iteration_score = score
                    iteration_best = move
                if score > alpha:
                    alpha = score
            if self.expired:
                break
            best_move = iteration_best
            best_score = iteration_score
            completed_depth = depth
            if abs(best_score) >= self.MATE - 100:
                break

        return DecisionResult(
            move=best_move,
            search_depth=completed_depth,
            nodes_searched=self.nodes,
            eval_cp=best_score if observation.side_to_move == RED else -best_score,
            pv=[],
            utterance=None,
        )