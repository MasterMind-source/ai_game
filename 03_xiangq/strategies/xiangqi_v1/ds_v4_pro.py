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

MATE = 100000
MATE_BOUND = 90000
INF = 1000000
MAX_PLY = 64

PIECE_ORDER = (0, 100000, 220, 220, 420, 900, 450, 100)


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt = {}
        self._history = [0] * 8100
        self._killers = [[0, 0] for _ in range(MAX_PLY)]
        self._path_counts = {}
        self._check_stack = []
        self._deadline = 0.0
        self._stop = False
        self._nodes = 0
        self._red_attackers = 0
        self._black_attackers = 0

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt.clear()
        self._history = [0] * 8100
        self._killers = [[0, 0] for _ in range(MAX_PLY)]
        self._path_counts = {}
        self._check_stack = []
        self._deadline = 0.0
        self._stop = False
        self._nodes = 0
        self._red_attackers = 0
        self._black_attackers = 0

    def _count_attackers(self, board: StandardBoard) -> tuple[int, int]:
        red = 0
        black = 0
        for p in board.squares:
            if p == 0:
                continue
            t = p if p > 0 else -p
            if t == R_HORSE or t == R_ROOK or t == R_CANNON or t == R_PAWN:
                if p > 0:
                    red += 1
                else:
                    black += 1
        return red, black

    def _evaluate(self, board: StandardBoard) -> int:
        squares = board.squares
        score = 0
        for sq in range(90):
            p = squares[sq]
            if p == 0:
                continue
            r = sq // 9
            c = sq - r * 9
            if p > 0:
                t = p
                rr = r
                sign = 1
            else:
                t = -p
                rr = 9 - r
                sign = -1

            if t == R_KING:
                v = 0
                if rr == 9:
                    v += 8
                elif rr == 8:
                    v += 4
                cc = c - 4
                if cc < 0:
                    cc = -cc
                v += (4 - cc) * 2
            elif t == R_ADVISOR:
                v = 220
                if rr >= 8:
                    v += 12
            elif t == R_ELEPHANT:
                v = 220
                if rr >= 7:
                    v += 12
                cc = c - 4
                if cc < 0:
                    cc = -cc
                v += (4 - cc) * 2
            elif t == R_HORSE:
                v = 420
                cc = c - 4
                if cc < 0:
                    cc = -cc
                v += (4 - cc) * 8
                v += (9 - rr) * 2
                if rr <= 4:
                    v += 10
                if c == 0 or c == 8:
                    v -= 18
            elif t == R_ROOK:
                v = 900
                cc = c - 4
                if cc < 0:
                    cc = -cc
                v += (4 - cc) * 5
                v += (9 - rr) * 4
                if rr <= 3:
                    v += 15
            elif t == R_CANNON:
                v = 450
                cc = c - 4
                if cc < 0:
                    cc = -cc
                v += (4 - cc) * 7
                v += (9 - rr) * 3
                if rr <= 4:
                    v += 10
            else:
                v = 100
                cc = c - 4
                if cc < 0:
                    cc = -cc
                v += (4 - cc) * 3
                if rr < 6:
                    v += (6 - rr) * 8
                if rr <= 4:
                    v += 55
                if rr <= 2:
                    v += 20

            if sign > 0:
                score += v
            else:
                score -= v

        if board.side_to_move == RED:
            score += 4
        else:
            score -= 4
        return score

    def _order_moves(
        self,
        board: StandardBoard,
        moves: tuple[int, ...] | list[int],
        ply: int,
        tt_move: int,
    ) -> list[int]:
        squares = board.squares
        hist = self._history
        k0 = 0
        k1 = 0
        if 0 <= ply < MAX_PLY:
            k0 = self._killers[ply][0]
            k1 = self._killers[ply][1]

        pairs = []
        for move in moves:
            if move == tt_move:
                sc = 1073741824
            else:
                f = move & 127
                t = (move >> 7) & 127
                target = squares[t]
                if target != 0:
                    vt = target if target > 0 else -target
                    attacker = squares[f]
                    at = attacker if attacker > 0 else -attacker
                    sc = 1048576 + PIECE_ORDER[vt] * 16 - PIECE_ORDER[at]
                elif move == k0:
                    sc = 500000
                elif move == k1:
                    sc = 400000
                else:
                    key = f * 90 + t
                    base = hist[key]
                    piece = squares[f]
                    typ = piece if piece > 0 else -piece
                    tr = t // 9
                    tc = t - tr * 9
                    if piece > 0:
                        rr = tr
                    else:
                        rr = 9 - tr
                    cc = tc - 4
                    if cc < 0:
                        cc = -cc
                    pos = (4 - cc) * 4 + (9 - rr) * 2
                    if typ == R_PAWN:
                        pos += (9 - rr) * 4
                        if rr <= 4:
                            pos += 30
                    elif typ == R_HORSE:
                        pos += (4 - cc) * 4
                    elif typ == R_CANNON:
                        pos += (4 - cc) * 3
                    elif typ == R_KING:
                        pos -= 40
                    elif typ == R_ADVISOR or typ == R_ELEPHANT:
                        pos -= 20
                    sc = base + pos
            pairs.append((sc, move))

        pairs.sort(reverse=True)
        result = []
        for _, move in pairs:
            result.append(move)
        return result

    def _order_captures(self, board: StandardBoard, moves: list[int]) -> list[int]:
        squares = board.squares
        pairs = []
        for move in moves:
            f = move & 127
            t = (move >> 7) & 127
            target = squares[t]
            vt = target if target > 0 else -target
            attacker = squares[f]
            at = attacker if attacker > 0 else -attacker
            sc = PIECE_ORDER[vt] * 16 - PIECE_ORDER[at]
            pairs.append((sc, move))
        pairs.sort(reverse=True)
        result = []
        for _, move in pairs:
            result.append(move)
        return result

    def _repetition_score(self, board: StandardBoard, ply: int) -> int:
        flags = self._check_stack
        n = len(flags)
        if n >= 4 and flags[n - 2] and flags[n - 4]:
            return -MATE + ply
        if n >= 3 and flags[n - 1] and flags[n - 3]:
            return MATE - ply
        return 0

    def _negamax(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
        in_check: bool,
    ) -> int:
        self._nodes += 1
        if self._stop:
            return 0
        if (self._nodes & 127) == 0:
            if time.monotonic() >= self._deadline:
                self._stop = True
                return 0

        if self._red_attackers == 0 and self._black_attackers == 0:
            return 0

        h = board.zobrist_hash
        count = self._path_counts.get(h, 0)
        if count >= 3:
            return self._repetition_score(board, ply)

        if board.no_capture_plies >= 120:
            moves = board.generate_legal_moves()
            if not moves:
                return -MATE + ply
            return 0

        if depth <= 0:
            return self._quiescence(board, alpha, beta, ply, 0, in_check)

        alpha_orig = alpha
        tt_move = 0
        entry = self._tt.get(h)
        if entry is not None:
            e_depth, e_score, e_flag, e_move = entry
            tt_move = e_move
            if e_depth >= depth:
                if e_score > MATE_BOUND:
                    e_score -= ply
                elif e_score < -MATE_BOUND:
                    e_score += ply
                if e_flag == 0:
                    return e_score
                if e_flag == 1 and e_score >= beta:
                    return e_score
                if e_flag == 2 and e_score <= alpha:
                    return e_score

        moves = board.generate_legal_moves()
        if not moves:
            return -MATE + ply

        ordered = self._order_moves(board, moves, ply, tt_move)
        best = -INF
        best_move = 0
        first = True
        squares = board.squares

        for move in ordered:
            if self._stop:
                return 0

            f = move & 127
            t = (move >> 7) & 127
            target = squares[t]
            dec = 0
            if target != 0:
                typ = target if target > 0 else -target
                if typ == R_HORSE or typ == R_ROOK or typ == R_CANNON or typ == R_PAWN:
                    if target > 0:
                        self._red_attackers -= 1
                        dec = 1
                    else:
                        self._black_attackers -= 1
                        dec = -1

            token = board.make_move(move)
            h2 = board.zobrist_hash
            old_count = self._path_counts.get(h2, 0)
            self._path_counts[h2] = old_count + 1
            child_check = board.is_in_check(board.side_to_move)
            self._check_stack.append(1 if child_check else 0)

            if first:
                score = -self._negamax(
                    board, depth - 1, -beta, -alpha, ply + 1, child_check
                )
            else:
                score = -self._negamax(
                    board, depth - 1, -alpha - 1, -alpha, ply + 1, child_check
                )
                if score > alpha and score < beta and not self._stop:
                    score = -self._negamax(
                        board, depth - 1, -beta, -alpha, ply + 1, child_check
                    )

            self._check_stack.pop()
            self._path_counts[h2] = old_count
            if dec == 1:
                self._red_attackers += 1
            elif dec == -1:
                self._black_attackers += 1

            board.undo_move(token)

            if self._stop:
                return 0

            if score > best:
                best = score
                best_move = move
            if score > alpha:
                alpha = score
            if alpha >= beta:
                if target == 0:
                    key = f * 90 + t
                    hv = self._history[key] + depth * depth
                    if hv > 200000:
                        hv = 200000
                    self._history[key] = hv
                    if ply < MAX_PLY:
                        if self._killers[ply][0] != move:
                            self._killers[ply][1] = self._killers[ply][0]
                            self._killers[ply][0] = move
                break
            first = False

        if best > -INF:
            if best <= alpha_orig:
                flag = 2
            elif best >= beta:
                flag = 1
            else:
                flag = 0

            stored = best
            if stored > MATE_BOUND:
                stored += ply
            elif stored < -MATE_BOUND:
                stored -= ply
            self._tt[h] = (depth, stored, flag, best_move)

        return best

    def _quiescence(
        self,
        board: StandardBoard,
        alpha: int,
        beta: int,
        ply: int,
        qply: int,
        in_check: bool,
    ) -> int:
        self._nodes += 1
        if self._stop:
            return 0
        if (self._nodes & 127) == 0:
            if time.monotonic() >= self._deadline:
                self._stop = True
                return 0

        if self._red_attackers == 0 and self._black_attackers == 0:
            return 0

        h = board.zobrist_hash
        count = self._path_counts.get(h, 0)
        if count >= 3:
            return self._repetition_score(board, ply)

        if board.no_capture_plies >= 120:
            if in_check:
                moves = board.generate_legal_moves()
                if not moves:
                    return -MATE + ply
            return 0

        side = board.side_to_move
        if qply >= 10:
            return self._evaluate(board) * side

        squares = board.squares

        if in_check:
            moves = board.generate_legal_moves()
            if not moves:
                return -MATE + ply

            ordered = self._order_moves(board, moves, ply, 0)
            best = -INF

            for move in ordered:
                if self._stop:
                    return 0

                f = move & 127
                t = (move >> 7) & 127
                target = squares[t]
                dec = 0
                if target != 0:
                    typ = target if target > 0 else -target
                    if typ == R_HORSE or typ == R_ROOK or typ == R_CANNON or typ == R_PAWN:
                        if target > 0:
                            self._red_attackers -= 1
                            dec = 1
                        else:
                            self._black_attackers -= 1
                            dec = -1

                token = board.make_move(move)
                h2 = board.zobrist_hash
                old_count = self._path_counts.get(h2, 0)
                self._path_counts[h2] = old_count + 1
                child_check = board.is_in_check(board.side_to_move)
                self._check_stack.append(1 if child_check else 0)

                score = -self._quiescence(
                    board, -beta, -alpha, ply + 1, qply + 1, child_check
                )

                self._check_stack.pop()
                self._path_counts[h2] = old_count
                if dec == 1:
                    self._red_attackers += 1
                elif dec == -1:
                    self._black_attackers += 1

                board.undo_move(token)

                if self._stop:
                    return 0
                if score > best:
                    best = score
                if score > alpha:
                    alpha = score
                if alpha >= beta:
                    break

            return best

        stand = self._evaluate(board) * side
        if stand >= beta:
            return stand
        if stand > alpha:
            alpha = stand

        captures = board.generate_capture_moves()
        if not captures:
            return stand

        ordered = self._order_captures(board, captures)
        best = stand

        for move in ordered:
            if self._stop:
                return 0

            f = move & 127
            t = (move >> 7) & 127
            target = squares[t]
            dec = 0
            if target != 0:
                typ = target if target > 0 else -target
                if typ == R_HORSE or typ == R_ROOK or typ == R_CANNON or typ == R_PAWN:
                    if target > 0:
                        self._red_attackers -= 1
                        dec = 1
                    else:
                        self._black_attackers -= 1
                        dec = -1

            token = board.make_move(move)
            h2 = board.zobrist_hash
            old_count = self._path_counts.get(h2, 0)
            self._path_counts[h2] = old_count + 1
            child_check = board.is_in_check(board.side_to_move)
            self._check_stack.append(1 if child_check else 0)

            score = -self._quiescence(
                board, -beta, -alpha, ply + 1, qply + 1, child_check
            )

            self._check_stack.pop()
            self._path_counts[h2] = old_count
            if dec == 1:
                self._red_attackers += 1
            elif dec == -1:
                self._black_attackers += 1

            board.undo_move(token)

            if self._stop:
                return 0
            if score > best:
                best = score
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break

        return best

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal = observation.legal_moves
        if len(legal) <= 1:
            return DecisionResult(move=legal[0], search_depth=0, nodes_searched=0)

        now = time.monotonic()
        if now >= deadline_monotonic - 0.004:
            return DecisionResult(move=legal[0], search_depth=0, nodes_searched=0)

        board = board_from_observation(observation)

        self._path_counts = position_count_map(observation)
        h0 = board.zobrist_hash
        if self._path_counts.get(h0, 0) < 1:
            self._path_counts[h0] = 1
        self._check_stack = []
        self._killers = [[0, 0] for _ in range(MAX_PLY)]
        self._stop = False
        self._nodes = 0

        red_att, black_att = self._count_attackers(board)
        self._red_attackers = red_att
        self._black_attackers = black_att

        if len(self._tt) > 180000:
            self._tt.clear()

        soft = observation.time_budget_ms * 0.001
        if soft <= 0.0:
            soft = 0.1
        target = now + soft * 0.94
        safe = deadline_monotonic - 0.006
        if target > safe:
            target = safe
        if target <= now:
            target = now + 0.001
        self._deadline = target

        initial_order = self._order_moves(board, legal, 0, 0)
        best = initial_order[0]

        if self._red_attackers == 0 and self._black_attackers == 0:
            return DecisionResult(
                move=best,
                search_depth=0,
                nodes_searched=0,
                eval_cp=0,
            )

        completed_depth = 0
        best_score = 0
        root_side = observation.side_to_move
        root_in_check = bool(observation.in_check)

        for depth in range(1, 15):
            if self._stop or time.monotonic() >= self._deadline:
                break

            ordered = self._order_moves(
                board, legal, 0, best if completed_depth > 0 else 0
            )
            alpha = -INF
            beta = INF
            depth_best = 0
            depth_score = -INF
            first = True

            for move in ordered:
                if self._stop:
                    break
                if time.monotonic() >= self._deadline:
                    self._stop = True
                    break

                f = move & 127
                t = (move >> 7) & 127
                target = board.squares[t]
                dec = 0
                if target != 0:
                    typ = target if target > 0 else -target
                    if typ == R_HORSE or typ == R_ROOK or typ == R_CANNON or typ == R_PAWN:
                        if target > 0:
                            self._red_attackers -= 1
                            dec = 1
                        else:
                            self._black_attackers -= 1
                            dec = -1

                token = board.make_move(move)
                h2 = board.zobrist_hash
                old_count = self._path_counts.get(h2, 0)
                self._path_counts[h2] = old_count + 1
                child_check = board.is_in_check(board.side_to_move)
                self._check_stack.append(1 if child_check else 0)

                if first:
                    score = -self._negamax(
                        board, depth - 1, -beta, -alpha, 1, child_check
                    )
                else:
                    score = -self._negamax(
                        board, depth - 1, -alpha - 1, -alpha, 1, child_check
                    )
                    if score > alpha and score < beta and not self._stop:
                        score = -self._negamax(
                            board, depth - 1, -beta, -alpha, 1, child_check
                        )

                self._check_stack.pop()
                self._path_counts[h2] = old_count
                if dec == 1:
                    self._red_attackers += 1
                elif dec == -1:
                    self._black_attackers += 1

                board.undo_move(token)

                if self._stop:
                    break

                if score > depth_score:
                    depth_score = score
                    depth_best = move
                if score > alpha:
                    alpha = score
                first = False

            if self._stop:
                break

            if depth_best != 0:
                best = depth_best
                best_score = depth_score
                completed_depth = depth
                if best_score > MATE_BOUND:
                    break

            if time.monotonic() >= self._deadline - 0.001:
                break

        if best not in legal:
            best = initial_order[0]

        eval_cp = None
        if completed_depth > 0 and -MATE_BOUND < best_score < MATE_BOUND:
            if root_side == RED:
                eval_cp = best_score
            else:
                eval_cp = -best_score

        if eval_cp is None:
            return DecisionResult(
                move=best,
                search_depth=completed_depth,
                nodes_searched=self._nodes,
            )
        return DecisionResult(
            move=best,
            search_depth=completed_depth,
            nodes_searched=self._nodes,
            eval_cp=eval_cp,
        )
