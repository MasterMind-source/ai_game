from __future__ import annotations

import random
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

MATE = 30000
MATE_LIMIT = 29000
INF = 32000
MAX_PLY = 64
DRAW_PLIES = 120

# index = piece + 7 ; order: B_PAWN..B_KING, EMPTY, R_KING..R_PAWN
VAL = [100, 450, 900, 450, 200, 200, 10000, 0, 10000, 200, 200, 450, 900, 450, 100]

_PAWN_ROW = (5, 30, 45, 40, 26, 8, 0, 0, 0, 0)
_HORSE_ROW = (5, 12, 20, 22, 20, 18, 15, 12, 0, 0)
_CANNON_ROW = (2, 4, 6, 8, 12, 10, 10, 15, 0, 0)
_ROOK_ROW = (5, 8, 12, 15, 15, 12, 10, 5, 0, 0)


def _build_psq() -> list[int]:
    psq = [0] * 720
    for sq in range(90):
        r = sq // 9
        c = sq % 9
        cc = c - 4
        if cc < 0:
            cc = -cc
        if cc == 0:
            f_pawn = 8
            f_horse = 8
            f_cannon = 12
            f_rook = 5
        elif cc == 1:
            f_pawn = 5
            f_horse = 4
            f_cannon = 6
            f_rook = 3
        elif cc == 2:
            f_pawn = 2
            f_horse = 0
            f_cannon = 0
            f_rook = 0
        elif cc == 3:
            f_pawn = 0
            f_horse = -6
            f_cannon = 0
            f_rook = 0
        else:
            f_pawn = 0
            f_horse = -12
            f_cannon = 0
            f_rook = 0
        psq[R_PAWN * 90 + sq] = _PAWN_ROW[r] + f_pawn
        psq[R_HORSE * 90 + sq] = _HORSE_ROW[r] + f_horse
        psq[R_CANNON * 90 + sq] = _CANNON_ROW[r] + f_cannon
        psq[R_ROOK * 90 + sq] = _ROOK_ROW[r] + f_rook
    for sq, v in ((84, 10), (86, 10), (76, 20), (66, 15), (68, 15)):
        psq[R_ADVISOR * 90 + sq] = v
    for sq, v in ((83, 8), (87, 8), (63, 6), (67, 22), (71, 6), (47, 16), (51, 16)):
        psq[R_ELEPHANT * 90 + sq] = v
    for sq, v in ((85, 6), (84, 2), (86, 2), (76, -6), (66, -16), (67, -20), (68, -16)):
        psq[R_KING * 90 + sq] = v
    return psq


_PSQ = _build_psq()


def _build_ct() -> list[int]:
    ct = [0] * 720
    for k in range(1, 8):
        b = k * 90
        v = VAL[k + 7]
        for s in range(90):
            ct[b + s] = v + _PSQ[b + s]
    return ct


CT = _build_ct()


def _pc(p: int, sq: int) -> int:
    if p > 0:
        return CT[p * 90 + sq]
    return -CT[-p * 90 + 89 - sq]


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tt: dict[int, tuple[int, int, int, int]] = {}
        self.killers: list[list[int]] = [[0, 0] for _ in range(MAX_PLY + 4)]
        self.history: dict[int, int] = {}
        self.hpath: list[int] = []
        self.rep_base: dict[int, int] = {}
        self.nodes = 0
        self.stop_time = 0.0
        self.stopped = False
        self.score = 0
        self.rng = random.Random(20240101)

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.tt.clear()
        self.history.clear()
        for k in self.killers:
            k[0] = 0
            k[1] = 0
        self.hpath = []
        self.rep_base = {}
        self.nodes = 0
        self.stopped = False
        self.score = 0
        if seed is not None:
            self.rng = random.Random(seed)

    # ---------------------------------------------------------------- static eval
    def _static(self, board: StandardBoard) -> int:
        if board.side_to_move == RED:
            return self.score
        return -self.score

    # ---------------------------------------------------------------- quiescence
    def _quiesce(self, board: StandardBoard, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if (self.nodes & 255) == 0 and time.monotonic() > self.stop_time:
            self.stopped = True
        if self.stopped:
            return 0
        if board.no_capture_plies >= DRAW_PLIES:
            return 0
        if ply >= 58:
            return self._static(board)
        side = board.side_to_move
        if board.is_in_check(side):
            raw = board.generate_pseudo_legal_moves()
            best = -INF
            searched = 0
            for m in raw:
                if self.stopped:
                    return 0
                sq = board.squares
                frm = m & 0x7F
                to = (m >> 7) & 0x7F
                p = sq[frm]
                cap = sq[to]
                dp = _pc(p, to) - _pc(p, frm)
                if cap:
                    dp -= _pc(cap, to)
                token = board.make_move(m)
                if board.is_in_check(side):
                    board.undo_move(token)
                    continue
                searched += 1
                self.score += dp
                val = -self._quiesce(board, -beta, -alpha, ply + 1)
                self.score -= dp
                board.undo_move(token)
                if self.stopped:
                    return 0
                if val > best:
                    best = val
                    if val > alpha:
                        alpha = val
                        if alpha >= beta:
                            break
            if searched == 0:
                return -(MATE - ply)
            return best
        stand = self._static(board)
        if stand >= beta:
            return stand
        if stand > alpha:
            alpha = stand
        raw = board.generate_capture_moves()
        if not raw:
            return alpha
        sq = board.squares
        scored = []
        for m in raw:
            frm = m & 0x7F
            to = (m >> 7) & 0x7F
            victim = sq[to]
            scored.append((VAL[victim + 7] * 16 - VAL[sq[frm] + 7], m))
        scored.sort(reverse=True)
        for _, m in scored:
            if self.stopped:
                return alpha
            sq = board.squares
            frm = m & 0x7F
            to = (m >> 7) & 0x7F
            p = sq[frm]
            cap = sq[to]
            if cap == 0:
                continue
            dp = _pc(p, to) - _pc(p, frm) - _pc(cap, to)
            token = board.make_move(m)
            if board.is_in_check(side):
                board.undo_move(token)
                continue
            self.score += dp
            val = -self._quiesce(board, -beta, -alpha, ply + 1)
            self.score -= dp
            board.undo_move(token)
            if self.stopped:
                return alpha
            if val > alpha:
                alpha = val
                if alpha >= beta:
                    break
        return alpha

    # ---------------------------------------------------------------- negamax
    def _negamax(self, board: StandardBoard, depth: int, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if (self.nodes & 255) == 0 and time.monotonic() > self.stop_time:
            self.stopped = True
        if self.stopped:
            return 0
        if board.no_capture_plies >= DRAW_PLIES:
            return 0
        if ply >= 58:
            return self._static(board)
        side = board.side_to_move
        in_check = board.is_in_check(side)
        if in_check and ply < 36:
            depth += 1
        if depth <= 0:
            return self._quiesce(board, alpha, beta, ply)

        h = board.zobrist_hash
        entry = self.tt.get(h)
        ttm = 0
        if entry is not None:
            td = entry[0]
            ttm = entry[3]
            if td >= depth:
                ts = entry[1]
                if ts > MATE_LIMIT:
                    ts -= ply
                elif ts < -MATE_LIMIT:
                    ts += ply
                tf = entry[2]
                if tf == 0:
                    return ts
                if tf == 1:
                    if ts >= beta:
                        return ts
                else:
                    if ts <= alpha:
                        return ts

        sq = board.squares
        raw = board.generate_pseudo_legal_moves()
        kl = self.killers[ply]
        hist = self.history
        scored = []
        for m in raw:
            frm = m & 0x7F
            to = (m >> 7) & 0x7F
            victim = sq[to]
            if m == ttm:
                s = 1 << 22
            elif victim != 0:
                s = (1 << 20) + VAL[victim + 7] * 16 - VAL[sq[frm] + 7]
            elif m == kl[0]:
                s = 1 << 19
            elif m == kl[1]:
                s = (1 << 19) - 1
            else:
                s = hist.get(m, 0)
            scored.append((s, m))
        scored.sort(reverse=True)

        best = -INF
        bestm = 0
        alpha0 = alpha
        nd = depth - 1
        idx = 0
        for _, m in scored:
            if self.stopped:
                return 0
            sq = board.squares
            frm = m & 0x7F
            to = (m >> 7) & 0x7F
            p = sq[frm]
            cap = sq[to]
            dp = _pc(p, to) - _pc(p, frm)
            if cap:
                dp -= _pc(cap, to)
            token = board.make_move(m)
            if board.is_in_check(side):
                board.undo_move(token)
                continue
            self.score += dp
            h2 = board.zobrist_hash
            if h2 in self.hpath or self.rep_base.get(h2, 0) >= 2:
                val = 0
            else:
                self.hpath.append(h2)
                if idx == 0:
                    val = -self._negamax(board, nd, -beta, -alpha, ply + 1)
                else:
                    red = 0
                    if nd >= 3 and idx >= 5 and cap == 0 and not in_check:
                        red = 1
                        if idx >= 12 and nd >= 6:
                            red = 2
                    if red:
                        val = -self._negamax(board, nd - red, -alpha - 1, -alpha, ply + 1)
                        if val > alpha and not self.stopped:
                            val = -self._negamax(board, nd, -beta, -alpha, ply + 1)
                    else:
                        val = -self._negamax(board, nd, -alpha - 1, -alpha, ply + 1)
                        if val > alpha and val < beta and not self.stopped:
                            val = -self._negamax(board, nd, -beta, -alpha, ply + 1)
                self.hpath.pop()
            self.score -= dp
            board.undo_move(token)
            if self.stopped:
                return 0
            idx += 1
            if val > best:
                best = val
                bestm = m
                if val > alpha:
                    alpha = val
                    if alpha >= beta:
                        if cap == 0:
                            if kl[0] != m:
                                kl[1] = kl[0]
                                kl[0] = m
                            hv = hist.get(m, 0) + depth * depth
                            if hv > (1 << 18):
                                hv = 1 << 18
                            hist[m] = hv
                        break

        if bestm == 0:
            return -(MATE - ply)

        flag = 0
        if best <= alpha0:
            flag = 2
        elif best >= beta:
            flag = 1
        st = best
        if st > MATE_LIMIT:
            st += ply
        elif st < -MATE_LIMIT:
            st -= ply
        self.tt[h] = (depth, st, flag, bestm)
        return best

    # ---------------------------------------------------------------- root
    def _root(self, board: StandardBoard, depth: int, order: list[int]):
        alpha = -INF
        beta = INF
        best = -INF
        bestm = 0
        side = board.side_to_move
        for m in order:
            if self.stopped:
                break
            sq = board.squares
            frm = m & 0x7F
            to = (m >> 7) & 0x7F
            p = sq[frm]
            cap = sq[to]
            dp = _pc(p, to) - _pc(p, frm)
            if cap:
                dp -= _pc(cap, to)
            token = board.make_move(m)
            if board.is_in_check(side):
                board.undo_move(token)
                continue
            self.score += dp
            h2 = board.zobrist_hash
            if h2 in self.hpath or self.rep_base.get(h2, 0) >= 2:
                val = 0
            else:
                self.hpath.append(h2)
                if bestm == 0:
                    val = -self._negamax(board, depth - 1, -beta, -alpha, 1)
                else:
                    val = -self._negamax(board, depth - 1, -alpha - 1, -alpha, 1)
                    if val > alpha and val < beta and not self.stopped:
                        val = -self._negamax(board, depth - 1, -beta, -alpha, 1)
                self.hpath.pop()
            self.score -= dp
            board.undo_move(token)
            if self.stopped:
                break
            if val > best:
                best = val
                bestm = m
                if val > alpha:
                    alpha = val
        return bestm, best

    # ---------------------------------------------------------------- entry
    def choose_move(self, observation: FairObservation, deadline_monotonic: float) -> DecisionResult:
        t0 = time.monotonic()
        legal = observation.legal_moves
        if not legal:
            return DecisionResult(move=0)
        if len(legal) == 1:
            return DecisionResult(move=legal[0], search_depth=0, nodes_searched=0, eval_cp=0, pv=[])
        budget = deadline_monotonic - t0
        if budget <= 0.002:
            return DecisionResult(move=legal[0], search_depth=0, nodes_searched=0, eval_cp=0, pv=[])
        if budget > 0.12:
            margin = 0.012
        elif budget > 0.055:
            margin = 0.008
        else:
            margin = budget * 0.15
        self.stop_time = deadline_monotonic - margin
        if self.stop_time <= t0:
            self.stop_time = t0 + budget * 0.5

        board = board_from_observation(observation)
        self.nodes = 0
        self.stopped = False
        for k in range(MAX_PLY + 4):
            self.killers[k][0] = 0
            self.killers[k][1] = 0
        self.rep_base = position_count_map(observation)
        self.hpath = [board.zobrist_hash]
        if len(self.tt) > 400000:
            self.tt.clear()

        sq = board.squares
        s = 0
        for i in range(90):
            p = sq[i]
            if p:
                s += _pc(p, i)
        self.score = s

        order = list(legal)
        if len(order) > 1:
            self.rng.shuffle(order)

        best_move = order[0]
        best_score = 0
        done_depth = 0
        depth = 1
        while depth <= 32:
            if time.monotonic() >= self.stop_time:
                break
            bm, bs = self._root(board, depth, order)
            if self.stopped:
                if bm:
                    best_move = bm
                    best_score = bs
                    done_depth = depth
                break
            if bm:
                best_move = bm
                best_score = bs
                done_depth = depth
                if order[0] != bm:
                    order.remove(bm)
                    order.insert(0, bm)
            if best_score > MATE_LIMIT or best_score < -MATE_LIMIT:
                break
            if time.monotonic() > self.stop_time - 0.0015:
                break
            depth += 1

        if best_move not in legal:
            best_move = legal[0]
        eval_cp = best_score if observation.side_to_move == RED else -best_score
        return DecisionResult(
            move=best_move,
            search_depth=done_depth,
            nodes_searched=self.nodes,
            eval_cp=int(eval_cp),
            pv=[],
        )
