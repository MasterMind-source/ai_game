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
    move_to_ucci,
)

MATE = 100000
INF = 999999
MAX_DEPTH = 20
CHECK_INTERVAL = 500

PIECE_VALUE = {
    R_KING: 100000,
    R_ADVISOR: 200,
    R_ELEPHANT: 200,
    R_HORSE: 400,
    R_ROOK: 900,
    R_CANNON: 450,
    R_PAWN: 100,
    B_KING: -100000,
    B_ADVISOR: -200,
    B_ELEPHANT: -200,
    B_HORSE: -400,
    B_ROOK: -900,
    B_CANNON: -450,
    B_PAWN: -100,
}
PIECE_ABS_VALUE = {k: abs(v) for k, v in PIECE_VALUE.items()}


def build_pawn_table() -> list[int]:
    table = [0] * 90
    for sq in range(90):
        row = row_of(sq)
        col = col_of(sq)
        if row > 4:
            table[sq] = (6 - row) * 10
        else:
            forward = 4 - row
            center = 4 - abs(col - 4)
            table[sq] = 100 + forward * 20 + center * 10
    return table


def build_horse_table() -> list[int]:
    table = [0] * 90
    for sq in range(90):
        row = row_of(sq)
        col = col_of(sq)
        center_row_dist = abs(row - 4.5)
        center_col_dist = abs(col - 4)
        score = 50 - int(center_row_dist * 5) - int(center_col_dist * 5)
        if col == 0 or col == 8:
            score -= 20
        if row == 0 or row == 9:
            score -= 20
        table[sq] = max(0, score)
    return table


R_PAWN_TABLE = build_pawn_table()
R_HORSE_TABLE = build_horse_table()


def evaluate(board: StandardBoard) -> int:
    score = 0
    squares = board.squares
    for sq in range(90):
        piece = squares[sq]
        if piece == EMPTY:
            continue
        score += PIECE_VALUE[piece]
        if piece == R_PAWN:
            score += R_PAWN_TABLE[sq]
        elif piece == B_PAWN:
            mirror_sq = (9 - row_of(sq)) * 9 + col_of(sq)
            score -= R_PAWN_TABLE[mirror_sq]
        elif piece == R_HORSE:
            score += R_HORSE_TABLE[sq]
        elif piece == B_HORSE:
            mirror_sq = (9 - row_of(sq)) * 9 + col_of(sq)
            score -= R_HORSE_TABLE[mirror_sq]
    return score


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tt: dict[int, tuple[int, int, int, int]] = {}
        self.history: list[list[int]] = [[0] * 90 for _ in range(90)]
        self.killers: list[list[int]] = [[0, 0] for _ in range(MAX_DEPTH)]
        self.stop_search = False
        self.nodes = 0
        self.deadline = 0.0
        self.check_interval = CHECK_INTERVAL

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.tt.clear()
        for i in range(90):
            for j in range(90):
                self.history[i][j] = 0
        self.killers = [[0, 0] for _ in range(MAX_DEPTH)]
        self.stop_search = False
        self.nodes = 0

    def sort_captures(self, board: StandardBoard, moves: list[int]) -> None:
        squares = board.squares

        def score_move(move: int) -> int:
            from_sq = move & 0x7F
            to_sq = (move >> 7) & 0x7F
            attacker = squares[from_sq]
            captured = squares[to_sq]
            return PIECE_ABS_VALUE[captured] * 100 - PIECE_ABS_VALUE[attacker]

        moves.sort(key=score_move, reverse=True)

    def sort_moves(
        self,
        board: StandardBoard,
        moves: list[int],
        depth: int,
        ply: int,
        tt_move: int,
    ) -> None:
        squares = board.squares

        def score_move(move: int) -> int:
            if move == tt_move:
                return 1_000_000
            to_sq = (move >> 7) & 0x7F
            captured = squares[to_sq]
            if captured != EMPTY:
                from_sq = move & 0x7F
                attacker = squares[from_sq]
                return 900_000 + PIECE_ABS_VALUE[captured] * 100 - PIECE_ABS_VALUE[attacker]
            else:
                if ply < MAX_DEPTH:
                    if move == self.killers[ply][0]:
                        return 800_000
                    if move == self.killers[ply][1]:
                        return 700_000
                from_sq = move & 0x7F
                return self.history[from_sq][to_sq]

        moves.sort(key=score_move, reverse=True)

    def quiescence(self, board: StandardBoard, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if self.nodes % self.check_interval == 0:
            if time.monotonic() >= self.deadline:
                self.stop_search = True
                return 0
        if self.stop_search:
            return 0

        side = board.side_to_move
        in_check = board.is_in_check(side)

        if not in_check:
            stand_pat = evaluate(board)
            if side == BLACK:
                stand_pat = -stand_pat
            if stand_pat >= beta:
                return beta
            if stand_pat > alpha:
                alpha = stand_pat

        if in_check:
            moves = board.generate_legal_moves()
            if not moves:
                return -MATE + ply
            squares = board.squares

            def score_move(m: int) -> int:
                to_sq = (m >> 7) & 0x7F
                cap = squares[to_sq]
                if cap != EMPTY:
                    return 1000 + PIECE_ABS_VALUE[cap]
                return 0

            moves.sort(key=score_move, reverse=True)
        else:
            moves = board.generate_capture_moves()
            if not moves:
                return alpha
            self.sort_captures(board, moves)

        for move in moves:
            token = board.make_move(move)
            score = -self.quiescence(board, -beta, -alpha, ply + 1)
            board.undo_move(token)

            if self.stop_search:
                return 0

            if score >= beta:
                return beta
            if score > alpha:
                alpha = score

        return alpha

    def alphabeta(self, board: StandardBoard, depth: int, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if self.nodes % self.check_interval == 0:
            if time.monotonic() >= self.deadline:
                self.stop_search = True
                return 0
        if self.stop_search:
            return 0

        if board.no_capture_plies >= 120:
            return 0

        orig_alpha = alpha
        hash_key = board.zobrist_hash
        tt_entry = self.tt.get(hash_key)
        tt_move = 0
        if tt_entry is not None:
            tt_depth, tt_score, tt_flag, tt_move = tt_entry
            if tt_depth >= depth:
                if tt_flag == 0:
                    return tt_score
                elif tt_flag == 1:
                    if tt_score > alpha:
                        alpha = tt_score
                elif tt_flag == 2:
                    if tt_score < beta:
                        beta = tt_score
                if alpha >= beta:
                    return tt_score

        if depth <= 0:
            return self.quiescence(board, alpha, beta, ply)

        moves = board.generate_legal_moves()
        if not moves:
            return -MATE + ply

        self.sort_moves(board, moves, depth, ply, tt_move)

        best_score = -INF
        best_move = 0
        for move in moves:
            token = board.make_move(move)
            score = -self.alphabeta(board, depth - 1, -beta, -alpha, ply + 1)
            board.undo_move(token)

            if self.stop_search:
                return 0

            if score > best_score:
                best_score = score
                best_move = move
                if score > alpha:
                    alpha = score
                    if alpha >= beta:
                        to_sq = (move >> 7) & 0x7F
                        if board.squares[to_sq] == EMPTY:
                            if ply < MAX_DEPTH and self.killers[ply][0] != move:
                                self.killers[ply][1] = self.killers[ply][0]
                                self.killers[ply][0] = move
                            from_sq = move & 0x7F
                            self.history[from_sq][to_sq] += depth * depth
                        break

        if not self.stop_search:
            flag = 0
            if best_score <= orig_alpha:
                flag = 2
            elif best_score >= beta:
                flag = 1
            else:
                flag = 0
            self.tt[hash_key] = (depth, best_score, flag, best_move)

        return best_score

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        self.deadline = deadline_monotonic - 0.008
        self.stop_search = False
        self.nodes = 0
        board = board_from_observation(observation)
        side = observation.side_to_move
        legal_moves = list(observation.legal_moves)
        if not legal_moves:
            return DecisionResult(move=0)

        best_move = legal_moves[0]
        best_score = -INF
        search_depth = 0

        for depth in range(1, MAX_DEPTH + 1):
            if time.monotonic() >= self.deadline:
                break

            current_best_move = best_move
            current_best_score = -INF
            alpha = -INF
            beta = INF

            self.sort_moves(board, legal_moves, depth, 0, best_move)

            for move in legal_moves:
                token = board.make_move(move)
                score = -self.alphabeta(board, depth - 1, -beta, -alpha, 1)
                board.undo_move(token)

                if self.stop_search:
                    break

                if score > current_best_score:
                    current_best_score = score
                    current_best_move = move
                    if score > alpha:
                        alpha = score

            if self.stop_search:
                break

            best_move = current_best_move
            best_score = current_best_score
            search_depth = depth

            if abs(best_score) >= MATE - 100:
                break

        if side == RED:
            eval_cp = best_score
        else:
            eval_cp = -best_score

        pv = [move_to_ucci(best_move)] if best_move else []

        return DecisionResult(
            move=best_move,
            search_depth=search_depth,
            nodes_searched=self.nodes,
            eval_cp=eval_cp,
            pv=pv,
        )
