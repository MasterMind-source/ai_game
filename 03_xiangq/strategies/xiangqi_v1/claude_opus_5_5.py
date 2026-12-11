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

_INF = 1 << 20
_MATE = 1 << 18
_MATE_B = _MATE - 1000
_MAX_PLY = 64
_DRAW_PLIES = 120


class _Timeout(Exception):
    pass


def _pst(ptype: int, sq: int) -> int:
    r = sq // 9
    c = sq % 9
    if ptype == R_PAWN:
        if r > 4:
            return (6 - r) * 6
        return 34 + (4 - r) * 14 + (4 - abs(c - 4)) * 5
    if ptype == R_HORSE:
        v = 12 - abs(c - 4) * 4 - abs(r - 5) * 2
        if r <= 4:
            v += 10
        return v
    if ptype == R_CANNON:
        v = 12 - abs(c - 4) * 2
        if r <= 4:
            v += 10
        return v
    if ptype == R_ROOK:
        v = (4 - abs(c - 4)) * 2
        if r <= 2:
            v += 18
        elif r <= 4:
            v += 9
        return v
    if ptype == R_ADVISOR or ptype == R_ELEPHANT:
        if r >= 7:
            return 10
        return 0
    if ptype == R_KING:
        if r >= 8:
            return 8
        return 0
    return 0


def _build_tables():
    val = (0, 10000, 210, 210, 430, 1000, 480, 105)
    tbl = [[0] * 90 for _ in range(15)]
    for p in range(1, 8):
        base = val[p]
        row_r = tbl[p + 7]
        row_b = tbl[7 - p]
        for i in range(90):
            row_r[i] = base + _pst(p, i)
            m = (9 - i // 9) * 9 + (i % 9)
            row_b[i] = -(base + _pst(p, m))
    return tbl


_TBL = _build_tables()


def _eval_board(board) -> int:
    sq = board.squares
    tbl = _TBL
    s = 0
    for i in range(90):
        p = sq[i]
        if p:
            s += tbl[p + 7][i]
    return s


def _ucci(mv: int) -> str:
    f = mv & 0x7F
    t = (mv >> 7) & 0x7F
    return (
        chr(97 + f % 9)
        + str(9 - f // 9)
        + chr(97 + t % 9)
        + str(9 - t // 9)
    )


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt = {}
        self._tt_cap = 120000
        self._hist = [0] * 8100
        self._killers = [[0, 0] for _ in range(_MAX_PLY)]
        self._nodes = 0
        self._deadline = 0.0
        self._path_map = {}
        self._path_mover = [0] * (_MAX_PLY + 2)
        self._path_chk = [0] * (_MAX_PLY + 2)
        self._rng = random.Random(0x5EED)

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt = {}
        self._hist = [0] * 8100
        self._killers = [[0, 0] for _ in range(_MAX_PLY)]
        self._nodes = 0
        self._path_map = {}
        self._path_mover = [0] * (_MAX_PLY + 2)
        self._path_chk = [0] * (_MAX_PLY + 2)
        self._rng = random.Random(0 if seed is None else seed)

    # ------------------------------------------------------------------
    # 长将 / 三次重复判定
    # ------------------------------------------------------------------
    def _perpetual(self, j: int, p: int, stm: int) -> int:
        span = p - j
        if span < 4 or span > 40:
            return 0
        rm = 0
        bm = 0
        rc = 0
        bc = 0
        for k in range(j + 1, p + 1):
            s = self._path_mover[k]
            if s > 0:
                rm += 1
                if self._path_chk[k]:
                    rc += 1
            elif s < 0:
                bm += 1
                if self._path_chk[k]:
                    bc += 1
        chk = 0
        if rm >= 2 and rc == rm and bc == 0:
            chk = 1
        elif bm >= 2 and bc == bm and rc == 0:
            chk = -1
        if chk == 0:
            return 0
        if chk == stm:
            return -_MATE + p
        return _MATE - p

    # ------------------------------------------------------------------
    # 静态搜索
    # ------------------------------------------------------------------
    def _quiesce(self, board, alpha, beta, ply, ev):
        self._nodes += 1
        if not (self._nodes & 1023):
            if time.monotonic() >= self._deadline:
                raise _Timeout()
        stm = board.side_to_move
        stand = ev * stm
        if stand >= beta:
            return stand
        if stand > alpha:
            alpha = stand
        if ply >= 40:
            return alpha
        squares = board.squares
        caps = board.generate_capture_moves()
        if not caps:
            return alpha
        scored = []
        for mv in caps:
            f = mv & 0x7F
            t = (mv >> 7) & 0x7F
            v = squares[t]
            a = squares[f]
            scored.append(
                ((v if v > 0 else -v) * 64 - (a if a > 0 else -a), mv)
            )
        scored.sort(reverse=True)
        tbl = _TBL
        for _, mv in scored:
            f = mv & 0x7F
            t = (mv >> 7) & 0x7F
            pc = squares[f]
            vic = squares[t]
            tok = board.make_move(mv)
            if board.is_in_check(stm):
                board.undo_move(tok)
                continue
            tp = tbl[pc + 7]
            ev2 = ev - tp[f] + tp[t] - tbl[vic + 7][t]
            val = -self._quiesce(board, -beta, -alpha, ply + 1, ev2)
            board.undo_move(tok)
            if val >= beta:
                return val
            if val > alpha:
                alpha = val
        return alpha

    # ------------------------------------------------------------------
    # 主搜索
    # ------------------------------------------------------------------
    def _negamax(self, board, depth, alpha, beta, ply, ev):
        self._nodes += 1
        if not (self._nodes & 1023):
            if time.monotonic() >= self._deadline:
                raise _Timeout()
        if board.no_capture_plies >= _DRAW_PLIES:
            return 0
        if ply >= _MAX_PLY - 2:
            return ev * board.side_to_move
        h = board.zobrist_hash
        j = self._path_map.get(h)
        if j is not None:
            if j < 0:
                return 0
            return self._perpetual(j, ply, board.side_to_move)
        if depth <= 0:
            return self._quiesce(board, alpha, beta, ply, ev)

        stm = board.side_to_move
        alpha0 = alpha
        tt_move = 0
        e = self._tt.get(h)
        if e is not None:
            tt_move = e[3]
            if e[0] >= depth:
                fl = e[1]
                sc = e[2]
                if sc > _MATE_B:
                    sc -= ply
                elif sc < -_MATE_B:
                    sc += ply
                if fl == 0:
                    return sc
                if fl == 1:
                    if sc >= beta:
                        return sc
                elif sc <= alpha:
                    return sc

        self._path_map[h] = ply
        squares = board.squares
        k1 = 0
        k2 = 0
        if ply < _MAX_PLY:
            kk = self._killers[ply]
            k1 = kk[0]
            k2 = kk[1]
        hist = self._hist
        scored = []
        for mv in board.generate_pseudo_legal_moves():
            f = mv & 0x7F
            t = (mv >> 7) & 0x7F
            vic = squares[t]
            if mv == tt_move:
                sc = 1 << 30
            elif vic:
                a = squares[f]
                sc = (1 << 24) + (vic if vic > 0 else -vic) * 64 - (a if a > 0 else -a)
            elif mv == k1:
                sc = 1 << 23
            elif mv == k2:
                sc = 1 << 22
            else:
                sc = hist[f * 90 + t]
            scored.append((sc, mv))
        scored.sort(reverse=True)

        tbl = _TBL
        best = -_INF
        best_mv = 0
        legal_cnt = 0
        for _, mv in scored:
            f = mv & 0x7F
            t = (mv >> 7) & 0x7F
            pc = squares[f]
            vic = squares[t]
            tok = board.make_move(mv)
            if board.is_in_check(stm):
                board.undo_move(tok)
                continue
            legal_cnt += 1
            chk = board.is_in_check(-stm)
            if ply + 1 < _MAX_PLY:
                self._path_mover[ply + 1] = stm
                self._path_chk[ply + 1] = 1 if chk else 0
            tp = tbl[pc + 7]
            ev2 = ev - tp[f] + tp[t] - tbl[vic + 7][t]
            ext = 1 if (chk and ply < 16 and depth <= 6) else 0
            val = -self._negamax(board, depth - 1 + ext, -beta, -alpha, ply + 1, ev2)
            board.undo_move(tok)
            if val > best:
                best = val
                best_mv = mv
            if val > alpha:
                alpha = val
            if alpha >= beta:
                if vic == 0:
                    hist[f * 90 + t] += depth * depth + 1
                    if ply < _MAX_PLY:
                        kk = self._killers[ply]
                        if kk[0] != mv:
                            kk[1] = kk[0]
                            kk[0] = mv
                break

        del self._path_map[h]

        if legal_cnt == 0:
            return -_MATE + ply

        if best <= alpha0:
            fl = 2
        elif best >= beta:
            fl = 1
        else:
            fl = 0
        st = best
        if st > _MATE_B:
            st += ply
        elif st < -_MATE_B:
            st -= ply
        if len(self._tt) < self._tt_cap:
            self._tt[h] = (depth, fl, st, best_mv)
        return best

    # ------------------------------------------------------------------
    # 入口
    # ------------------------------------------------------------------
    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        t0 = time.monotonic()
        legal = list(observation.legal_moves)
        if not legal:
            return DecisionResult(move=0)
        if len(legal) == 1:
            return DecisionResult(
                move=legal[0], search_depth=1, nodes_searched=0, eval_cp=0, pv=[]
            )

        soft = observation.time_budget_ms / 1000.0
        hard = observation.hard_timeout_ms / 1000.0
        budget = soft * 0.82
        cap = hard * 0.55
        if budget > cap:
            budget = cap
        if budget < 0.006:
            budget = 0.006
        dl = t0 + budget
        limit = deadline_monotonic - 0.008
        if dl > limit:
            dl = limit
        if dl < t0:
            dl = t0
        self._deadline = dl
        self._nodes = 0

        board = board_from_observation(observation)
        side = board.side_to_move
        squares = board.squares
        ev = _eval_board(board)

        self._path_map = {board.zobrist_hash: 0}
        self._path_mover[0] = 0
        self._path_chk[0] = 0
        for hh, cnt in observation.position_counts:
            if cnt >= 2 and hh not in self._path_map:
                self._path_map[hh] = -1

        order = []
        for mv in legal:
            f = mv & 0x7F
            t = (mv >> 7) & 0x7F
            vic = squares[t]
            if vic:
                a = squares[f]
                sc = (vic if vic > 0 else -vic) * 64 - (a if a > 0 else -a)
            else:
                sc = 0
            order.append((sc, mv))
        self._rng.shuffle(order)
        order.sort(reverse=True)

        legal_set = set(legal)
        best_move = order[0][1]
        best_score = 0
        depth_done = 0

        tbl = _TBL
        try:
            depth = 1
            while depth <= 32:
                alpha = -_INF
                cur_best = 0
                cur_score = -_INF
                first = True
                for _, mv in order:
                    f = mv & 0x7F
                    t = (mv >> 7) & 0x7F
                    pc = squares[f]
                    vic = squares[t]
                    tok = board.make_move(mv)
                    if board.is_in_check(side):
                        board.undo_move(tok)
                        continue
                    self._path_mover[1] = side
                    self._path_chk[1] = 1 if board.is_in_check(-side) else 0
                    tp = tbl[pc + 7]
                    ev2 = ev - tp[f] + tp[t] - tbl[vic + 7][t]
                    v = -self._negamax(board, depth - 1, -_INF, -alpha, 1, ev2)
                    board.undo_move(tok)
                    if first and cur_best == 0:
                        cur_score = v
                        cur_best = mv
                        first = False
                    elif v > cur_score:
                        cur_score = v
                        cur_best = mv
                    if v > alpha:
                        alpha = v
                if cur_best == 0:
                    break
                best_move = cur_best
                best_score = cur_score
                depth_done = depth
                for idx in range(len(order)):
                    if order[idx][1] == best_move:
                        if idx:
                            item = order.pop(idx)
                            order.insert(0, item)
                        break
                if best_score > _MATE_B or best_score < -_MATE_B:
                    break
                if time.monotonic() > self._deadline - 0.004:
                    break
                depth += 1
        except _Timeout:
            pass

        if best_move not in legal_set:
            best_move = legal[0]

        if best_score > _MATE_B:
            eval_cp = 20000
        elif best_score < -_MATE_B:
            eval_cp = -20000
        else:
            eval_cp = int(best_score * side)

        return DecisionResult(
            move=best_move,
            search_depth=depth_done,
            nodes_searched=self._nodes,
            eval_cp=eval_cp,
            pv=[_ucci(best_move)],
        )
