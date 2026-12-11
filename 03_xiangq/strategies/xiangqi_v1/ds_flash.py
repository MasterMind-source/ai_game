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

INF = 10**9
MATE = 10**7


class SearchTimeout(Exception):
    pass


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    VAL = (0, 60000, 200, 200, 400, 900, 450, 100)

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tt: dict[int, tuple[int, int, int, int]] = {}
        self.history = [0] * 8100
        self.killers = [[0, 0] for _ in range(128)]
        self.base_counts: dict[int, int] = {}
        self.path_counts: dict[int, int] = {}
        self.nodes = 0
        self.stop_time = 0.0

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.tt.clear()
        self.history = [0] * 8100
        self.killers = [[0, 0] for _ in range(128)]
        self.base_counts = {}
        self.path_counts = {}
        self.nodes = 0
        self.stop_time = 0.0

    def _piece_value(self, pc: int) -> int:
        if pc == 0:
            return 0
        if pc < 0:
            pc = -pc
        return self.VAL[pc]

    def _eval_red(self, board: StandardBoard) -> int:
        score = 0
        attack = 0
        squares = board.squares

        for sq in range(90):
            pc = squares[sq]
            if pc == 0:
                continue

            side = 1 if pc > 0 else -1
            typ = pc if pc > 0 else -pc
            r = sq // 9
            c = sq % 9
            rr = r if side > 0 else 9 - r

            if typ == R_ROOK or typ == R_HORSE or typ == R_CANNON or typ == R_PAWN:
                attack += 1

            bonus = 0

            if typ == R_PAWN:
                if rr <= 4:
                    bonus = 30 + (4 - rr) * 8
                else:
                    bonus = (6 - rr) * 3
                if c == 4:
                    bonus += 12
                elif c == 2 or c == 6:
                    bonus += 6

            elif typ == R_HORSE:
                bonus = 8 - abs(c - 4) * 2 - abs(rr - 5) * 2
                if rr <= 5:
                    bonus += 10

            elif typ == R_ROOK:
                bonus = 4
                if rr <= 5:
                    bonus += 8
                if c == 4:
                    bonus += 4

            elif typ == R_CANNON:
                bonus = 6 - abs(c - 4) * 2
                if rr <= 5:
                    bonus += 4

            elif typ == R_KING:
                if rr >= 8:
                    bonus = 20

            elif typ == R_ADVISOR or typ == R_ELEPHANT:
                bonus = 4

            score += side * (self.VAL[typ] + bonus)

        if attack == 0:
            return 0
        return score

    def _eval_side(self, board: StandardBoard) -> int:
        red_score = self._eval_red(board)
        if board.side_to_move > 0:
            return red_score
        return -red_score

    def _move_score(self, board: StandardBoard, move: int, tt_move: int, ply: int) -> int:
        if move == tt_move:
            return 10**9

        fs = move & 127
        ts = (move >> 7) & 127
        cap = board.squares[ts]

        if cap:
            att = board.squares[fs]
            return 1000000 + self._piece_value(cap) * 10 - self._piece_value(att)

        if ply < len(self.killers):
            k1, k2 = self.killers[ply]
            if move == k1:
                return 900000
            if move == k2:
                return 800000

        return self.history[fs * 90 + ts]

    def _negamax(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
    ) -> int:
        self.nodes += 1
        if (self.nodes & 511) == 0:
            if time.monotonic() >= self.stop_time:
                raise SearchTimeout()

        h = board.zobrist_hash
        total = self.base_counts.get(h, 0) + self.path_counts.get(h, 0)

        if total >= 3:
            if board.is_in_check(board.side_to_move):
                return MATE - ply
            return 0

        if board.no_capture_plies >= 120 and not board.is_in_check(board.side_to_move):
            return 0

        tt_move = 0
        entry = self.tt.get(h)
        if entry is not None:
            ed, es, ef, em = entry
            tt_move = em
            if ed >= depth:
                if ef == 0:
                    return es
                if ef == 1:
                    if es > alpha:
                        alpha = es
                elif ef == 2:
                    if es < beta:
                        beta = es
                if alpha >= beta:
                    return es

        if depth <= 0:
            return self._quiesce(board, alpha, beta, ply, 0)

        in_check = board.is_in_check(board.side_to_move)
        if in_check and depth < 10:
            depth += 1

        moves = board.generate_legal_moves()
        if not moves:
            return -MATE + ply

        moves.sort(
            key=lambda m: self._move_score(board, m, tt_move, ply),
            reverse=True,
        )

        orig_alpha = alpha
        best = -INF
        best_move = 0

        for move in moves:
            token = board.make_move(move)
            nh = board.zobrist_hash

            self.path_counts[nh] = self.path_counts.get(nh, 0) + 1
            score = -self._negamax(board, depth - 1, -beta, -alpha, ply + 1)
            self.path_counts[nh] -= 1
            if self.path_counts[nh] == 0:
                del self.path_counts[nh]

            board.undo_move(token)

            if score > best:
                best = score
                best_move = move

            if score > alpha:
                alpha = score

            if alpha >= beta:
                fs = move & 127
                ts = (move >> 7) & 127
                if board.squares[ts] == 0:
                    if ply < len(self.killers):
                        k = self.killers[ply]
                        if move != k[0]:
                            k[1] = k[0]
                            k[0] = move
                    idx = fs * 90 + ts
                    self.history[idx] += depth * depth
                    if self.history[idx] > 1000000:
                        self.history[idx] = 1000000
                break

        if len(self.tt) < 300000:
            flag = 0
            if best <= orig_alpha:
                flag = 2
            elif best >= beta:
                flag = 1

            old = self.tt.get(h)
            if old is None or old[0] <= depth:
                self.tt[h] = (depth, best, flag, best_move)

        return best

    def _quiesce(
        self,
        board: StandardBoard,
        alpha: int,
        beta: int,
        ply: int,
        qply: int,
    ) -> int:
        self.nodes += 1
        if (self.nodes & 511) == 0:
            if time.monotonic() >= self.stop_time:
                raise SearchTimeout()

        h = board.zobrist_hash
        total = self.base_counts.get(h, 0) + self.path_counts.get(h, 0)

        if total >= 3:
            if board.is_in_check(board.side_to_move):
                return MATE - ply
            return 0

        in_check = board.is_in_check(board.side_to_move)

        if board.no_capture_plies >= 120 and not in_check:
            return 0

        stand = self._eval_side(board)

        if qply >= 12:
            return stand

        if not in_check:
            if qply >= 8:
                return stand
            if stand >= beta:
                return beta
            if stand > alpha:
                alpha = stand

            moves = board.generate_capture_moves()
            best = stand
        else:
            moves = board.generate_legal_moves()
            best = -INF
            if not moves:
                return -MATE + ply

        if not moves:
            return best

        moves.sort(
            key=lambda m: self._move_score(board, m, 0, min(ply, 127)),
            reverse=True,
        )

        for move in moves:
            token = board.make_move(move)
            nh = board.zobrist_hash

            self.path_counts[nh] = self.path_counts.get(nh, 0) + 1
            score = -self._quiesce(board, -beta, -alpha, ply + 1, qply + 1)
            self.path_counts[nh] -= 1
            if self.path_counts[nh] == 0:
                del self.path_counts[nh]

            board.undo_move(token)

            if score > best:
                best = score

            if score > alpha:
                alpha = score

            if alpha >= beta:
                break

        return best

    def _root_search(
        self,
        board: StandardBoard,
        root_moves: tuple[int, ...],
        depth: int,
        prev_best: int,
    ) -> tuple[int, int]:
        alpha = -INF
        beta = INF
        best_score = -INF
        best_move = prev_best if prev_best in root_moves else root_moves[0]

        entry = self.tt.get(board.zobrist_hash)
        tt_move = entry[3] if entry is not None else prev_best

        ordered = list(root_moves)
        ordered.sort(
            key=lambda m: self._move_score(board, m, tt_move, 0),
            reverse=True,
        )

        for move in ordered:
            if time.monotonic() >= self.stop_time:
                raise SearchTimeout()

            token = board.make_move(move)
            nh = board.zobrist_hash

            self.path_counts[nh] = self.path_counts.get(nh, 0) + 1
            score = -self._negamax(board, depth - 1, -beta, -alpha, 1)
            self.path_counts[nh] -= 1
            if self.path_counts[nh] == 0:
                del self.path_counts[nh]

            board.undo_move(token)

            if score > best_score:
                best_score = score
                best_move = move

            if score > alpha:
                alpha = score

        return best_score, best_move

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        start = time.monotonic()

        legal = tuple(observation.legal_moves)
        if not legal:
            return DecisionResult(move=0, utterance=None)

        board = board_from_observation(observation)
        initial_eval = self._eval_red(board)

        if len(legal) == 1:
            return DecisionResult(
                move=legal[0],
                utterance=None,
                search_depth=0,
                nodes_searched=0,
                eval_cp=initial_eval,
                pv=[],
            )

        if len(self.tt) > 300000:
            self.tt.clear()

        self.base_counts = position_count_map(observation)
        self.path_counts = {}
        self.nodes = 0
        self.killers = [[0, 0] for _ in range(128)]

        budget = observation.time_budget_ms / 1000.0
        margin = 0.008 if budget >= 0.08 else 0.005
        stop = start + max(0.003, budget - margin)

        if stop > deadline_monotonic - 0.003:
            stop = deadline_monotonic - 0.003
        if stop <= start:
            stop = deadline_monotonic - 0.002
        if stop <= start:
            stop = start + 0.001

        self.stop_time = stop

        best_move = legal[0]
        best_score = 0
        last_depth = 0
        prev_best = 0

        for depth in range(1, 32):
            if time.monotonic() >= self.stop_time:
                break

            try:
                score, move = self._root_search(board, legal, depth, prev_best)
            except SearchTimeout:
                break

            best_move = move
            best_score = score
            prev_best = move
            last_depth = depth

            if score > MATE - 1000:
                break
            if time.monotonic() >= self.stop_time - 0.001:
                break

        if best_move not in legal:
            best_move = legal[0]

        return DecisionResult(
            move=best_move,
            utterance=None,
            search_depth=last_depth,
            nodes_searched=self.nodes,
            eval_cp=initial_eval,
            pv=[],
        )