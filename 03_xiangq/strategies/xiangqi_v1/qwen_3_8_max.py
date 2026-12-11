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

    _PIECE_VAL = (0, 10000, 200, 200, 450, 900, 450, 100)
    _MVV_LVA = [
        [0, 0, 0, 0, 0, 0, 0, 0],
        [0, 0, 0, 0, 0, 0, 0, 0],
        [0, 7, 1, 2, 3, 5, 4, 6],
        [0, 7, 1, 2, 3, 5, 4, 6],
        [0, 7, 1, 2, 3, 5, 4, 6],
        [0, 7, 1, 2, 3, 5, 4, 6],
        [0, 7, 1, 2, 3, 5, 4, 6],
        [0, 7, 1, 2, 3, 5, 4, 6],
    ]

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt: dict[int, tuple] = {}
        self._history: list[list[int]] = [[0] * 90 for _ in range(90)]
        self._killers: list[tuple[int, int]] = [(0, 0) for _ in range(128)]
        self._nodes = 0
        self._stop_time = 0.0
        self._pos_counts: dict[int, int] = {}
        self._path_hashes: list[int] = []

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt.clear()
        self._history = [[0] * 90 for _ in range(90)]
        self._killers = [(0, 0) for _ in range(128)]
        self._nodes = 0
        self._pos_counts.clear()
        self._path_hashes.clear()

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal_moves = observation.legal_moves
        if not legal_moves:
            return DecisionResult(move=0, search_depth=0, nodes_searched=0)
        if len(legal_moves) == 1:
            return DecisionResult(
                move=legal_moves[0], search_depth=1, nodes_searched=1
            )

        self._stop_time = deadline_monotonic - 0.008
        self._nodes = 0
        self._pos_counts = dict(position_count_map(observation))
        self._path_hashes.clear()

        board = board_from_observation(observation)
        stm = observation.side_to_move

        best_move = legal_moves[0]
        depth = 1
        max_depth = 64

        while depth <= max_depth:
            if time.monotonic() >= self._stop_time:
                break
            try:
                score, move = self._search_root(board, depth, stm)
                if move is not None and move in legal_moves:
                    best_move = move
            except TimeoutError:
                break
            depth += 1

        return DecisionResult(
            move=best_move,
            search_depth=depth - 1,
            nodes_searched=self._nodes,
            eval_cp=None,
            pv=[],
        )

    def _search_root(self, board: StandardBoard, depth: int, stm: int):
        moves = list(board.generate_legal_moves())
        if not moves:
            return -100000, None
        self._sort_moves(moves, board, 0, stm)
        alpha = -100000
        beta = 100000
        best_move = moves[0]
        best_score = -100000

        for i, move in enumerate(moves):
            if time.monotonic() >= self._stop_time:
                raise TimeoutError()
            token = board.make_move(move)
            self._path_hashes.append(board.zobrist_hash)
            if i == 0:
                score = -self._pvs(board, depth - 1, -beta, -alpha, 1, -stm)
            else:
                score = -self._pvs(board, depth - 1, -alpha - 1, -alpha, 1, -stm)
                if alpha < score < beta:
                    score = -self._pvs(board, depth - 1, -beta, -score, 1, -stm)
            self._path_hashes.pop()
            board.undo_move(token)
            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score
        return best_score, best_move

    def _pvs(self, board: StandardBoard, depth: int, alpha: int, beta: int, ply: int, stm: int) -> int:
        if time.monotonic() >= self._stop_time:
            raise TimeoutError()
        self._nodes += 1

        zhash = board.zobrist_hash
        count = self._pos_counts.get(zhash, 0) + self._path_hashes.count(zhash)
        if count >= 3:
            return 0

        if depth <= 0:
            return self._quiesce(board, alpha, beta, ply, stm)

        entry = self._tt.get(zhash)
        if entry is not None and entry[0] >= depth:
            tt_val = entry[1]
            tt_flag = entry[2]
            if tt_flag == 0:
                return tt_val
            if tt_flag == 1 and tt_val >= beta:
                return tt_val
            if tt_flag == -1 and tt_val <= alpha:
                return tt_val

        moves = list(board.generate_legal_moves())
        if not moves:
            return -99999 + ply

        self._sort_moves(moves, board, ply, stm)

        orig_alpha = alpha
        best_score = -100000
        best_move = moves[0]

        for i, move in enumerate(moves):
            token = board.make_move(move)
            self._path_hashes.append(board.zobrist_hash)
            if i == 0:
                score = -self._pvs(board, depth - 1, -beta, -alpha, ply + 1, -stm)
            else:
                score = -self._pvs(board, depth - 1, -alpha - 1, -alpha, ply + 1, -stm)
                if alpha < score < beta:
                    score = -self._pvs(board, depth - 1, -beta, -alpha, ply + 1, -stm)
            self._path_hashes.pop()
            board.undo_move(token)

            if score > best_score:
                best_score = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                fr = move & 0x7F
                to = (move >> 7) & 0x7F
                cap = board.squares[to]
                if cap == EMPTY:
                    self._history[fr][to] += depth * depth
                    k1, k2 = self._killers[ply]
                    if move != k1:
                        self._killers[ply] = (move, k1)
                break

        flag = 0
        if best_score <= orig_alpha:
            flag = -1
        elif best_score >= beta:
            flag = 1
        self._tt[zhash] = (depth, best_score, flag, best_move)
        return best_score

    def _quiesce(self, board: StandardBoard, alpha: int, beta: int, ply: int, stm: int) -> int:
        self._nodes += 1
        stand_pat = self._evaluate(board, stm)
        if stand_pat >= beta:
            return beta
        if stand_pat > alpha:
            alpha = stand_pat

        captures = list(board.generate_capture_moves())
        if not captures:
            return alpha

        self._sort_captures(captures, board)

        for move in captures:
            fr = move & 0x7F
            to = (move >> 7) & 0x7F
            victim_type = abs(board.squares[to])
            attacker_type = abs(board.squares[fr])
            if self._PIECE_VAL[victim_type] + 200 < self._PIECE_VAL[attacker_type]:
                continue

            token = board.make_move(move)
            score = -self._quiesce(board, -beta, -alpha, ply + 1, -stm)
            board.undo_move(token)

            if score >= beta:
                return beta
            if score > alpha:
                alpha = score
        return alpha

    def _evaluate(self, board: StandardBoard, stm: int) -> int:
        squares = board.squares
        red_mat = 0
        black_mat = 0
        red_pos = 0
        black_pos = 0
        red_pawn_count = 0
        black_pawn_count = 0

        for sq in range(90):
            p = squares[sq]
            if p == EMPTY:
                continue
            r = sq // 9
            c = sq % 9
            ap = abs(p)
            val = self._PIECE_VAL[ap]

            if p > 0:
                red_mat += val
                if ap == 7:
                    red_pawn_count += 1
                    if r <= 4:
                        red_pos += 70
                        if 3 <= c <= 5:
                            red_pos += 20
                    else:
                        red_pos += 30
                elif ap == 4:
                    red_pos += (4 - abs(c - 4)) * 5
                    if r <= 5:
                        red_pos += 10
                elif ap == 5:
                    if r <= 4:
                        red_pos += 15
                elif ap == 6:
                    if 3 <= r <= 6:
                        red_pos += 10
            else:
                black_mat += val
                if ap == 7:
                    black_pawn_count += 1
                    if r >= 5:
                        black_pos += 70
                        if 3 <= c <= 5:
                            black_pos += 20
                    else:
                        black_pos += 30
                elif ap == 4:
                    black_pos += (4 - abs(c - 4)) * 5
                    if r >= 4:
                        black_pos += 10
                elif ap == 5:
                    if r >= 5:
                        black_pos += 15
                elif ap == 6:
                    if 3 <= r <= 6:
                        black_pos += 10

        total_red = red_mat + red_pos
        total_black = black_mat + black_pos

        if stm == RED:
            score = total_red - total_black
        else:
            score = total_black - total_red

        if red_mat < 11000 or black_mat < 11000:
            return 0

        return score

    def _sort_moves(self, moves: list[int], board: StandardBoard, ply: int, stm: int) -> None:
        scores = []
        zhash = board.zobrist_hash
        entry = self._tt.get(zhash)
        tt_move = entry[3] if entry is not None and len(entry) > 3 else 0
        k1, k2 = self._killers[ply] if ply < 128 else (0, 0)
        squares = board.squares

        for move in moves:
            if move == tt_move:
                scores.append((move, 10000000))
                continue
            fr = move & 0x7F
            to = (move >> 7) & 0x7F
            victim = squares[to]
            if victim != EMPTY:
                vt = abs(victim)
                at = abs(squares[fr])
                mvv_lva = self._MVV_LVA[vt][at] if vt < 8 and at < 8 else 0
                scores.append((move, 5000000 + mvv_lva * 1000))
                continue
            if move == k1:
                scores.append((move, 4000000))
                continue
            if move == k2:
                scores.append((move, 3000000))
                continue
            h = self._history[fr][to]
            scores.append((move, h))

        scores.sort(key=lambda x: x[1], reverse=True)
        moves[:] = [m for m, s in scores]

    def _sort_captures(self, captures: list[int], board: StandardBoard) -> None:
        squares = board.squares
        scored = []
        for move in captures:
            fr = move & 0x7F
            to = (move >> 7) & 0x7F
            vt = abs(squares[to])
            at = abs(squares[fr])
            mvv_lva = self._MVV_LVA[vt][at] if vt < 8 and at < 8 else 0
            scored.append((move, mvv_lva))
        scored.sort(key=lambda x: x[1], reverse=True)
        captures[:] = [m for m, s in scored]
