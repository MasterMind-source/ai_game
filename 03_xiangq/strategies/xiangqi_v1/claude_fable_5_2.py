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

MATE = 30000
INF = 100000
WIN_BOUND = MATE - 200

# ---------------------------------------------------------------------------
# 位置价值表（红方视角：row 0 为黑方底线，row 9 为红方底线，索引 = row * 9 + col）
# 黑方通过 89 - sq 做 180 度镜像取用。
# ---------------------------------------------------------------------------

_PAWN_PST = (
    20, 30, 30, 40, 40, 40, 30, 30, 20,
    60, 70, 80, 90, 100, 90, 80, 70, 60,
    50, 60, 70, 85, 95, 85, 70, 60, 50,
    45, 55, 65, 80, 90, 80, 65, 55, 45,
    40, 50, 60, 70, 80, 70, 60, 50, 40,
    20, 25, 30, 40, 45, 40, 30, 25, 20,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
)

_ROOK_PST = (
    12, 14, 14, 16, 16, 16, 14, 14, 12,
    14, 16, 16, 18, 18, 18, 16, 16, 14,
    12, 14, 14, 16, 16, 16, 14, 14, 12,
    12, 14, 14, 16, 16, 16, 14, 14, 12,
    14, 16, 16, 18, 18, 18, 16, 16, 14,
    14, 16, 16, 18, 18, 18, 16, 16, 14,
    12, 14, 14, 16, 16, 16, 14, 14, 12,
    8, 10, 10, 12, 12, 12, 10, 10, 8,
    6, 8, 8, 10, 10, 10, 8, 8, 6,
    4, 6, 6, 8, 8, 8, 6, 6, 4,
)

_HORSE_PST = (
    4, 8, 12, 8, 4, 8, 12, 8, 4,
    4, 10, 24, 14, 8, 14, 24, 10, 4,
    12, 14, 16, 20, 18, 20, 16, 14, 12,
    8, 22, 16, 22, 18, 22, 16, 22, 8,
    6, 14, 12, 16, 14, 16, 12, 14, 6,
    4, 10, 14, 12, 10, 12, 14, 10, 4,
    2, 6, 8, 6, 8, 6, 8, 6, 2,
    4, 2, 8, 6, 4, 6, 8, 2, 4,
    0, 2, 4, 4, -2, 4, 4, 2, 0,
    0, -4, 0, 0, 0, 0, 0, -4, 0,
)

_CANNON_PST = (
    6, 4, 0, -8, -10, -8, 0, 4, 6,
    2, 2, 0, -4, -12, -4, 0, 2, 2,
    2, 2, 0, -8, -6, -8, 0, 2, 2,
    0, 0, -2, 4, 8, 4, -2, 0, 0,
    0, 0, 0, 2, 6, 2, 0, 0, 0,
    -2, 0, 4, 2, 6, 2, 4, 0, -2,
    0, 0, 0, 2, 4, 2, 0, 0, 0,
    4, 0, 8, 6, 10, 6, 8, 0, 4,
    0, 2, 4, 6, 6, 6, 4, 2, 0,
    0, 0, 2, 6, 6, 6, 2, 0, 0,
)

_ADVISOR_PST = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 3, 0, 0, 0, 0,
    0, 0, 0, 2, 5, 2, 0, 0, 0,
    0, 0, 0, 1, 1, 1, 0, 0, 0,
)

_ELEPHANT_PST = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 2, 0, 0, 0, 2, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    2, 0, 0, 0, 3, 0, 0, 0, 2,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 2, 0, 0, 0, 2, 0, 0,
)

_KING_PST = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, -2, -4, -2, 0, 0, 0,
    0, 0, 0, -2, -4, -2, 0, 0, 0,
    0, 0, 0, 1, 2, 1, 0, 0, 0,
)

_CODES = (R_KING, R_ADVISOR, R_ELEPHANT, R_HORSE, R_ROOK, R_CANNON, R_PAWN)
_VALUES = (6000, 120, 120, 420, 900, 450, 100)
_PSTS = (_KING_PST, _ADVISOR_PST, _ELEPHANT_PST, _HORSE_PST, _ROOK_PST, _CANNON_PST, _PAWN_PST)


def _build_tbl():
    """tbl[p + 7][sq] = 该子对 (红分 - 黑分) 的有符号贡献。"""
    tbl = [None] * 15
    for i in range(7):
        code = _CODES[i]
        base = [0] * 90
        pst = _PSTS[i]
        base_val = _VALUES[i]
        for s in range(90):
            base[s] = base_val + pst[s]
        tbl[code + 7] = base
        mirror = [0] * 90
        for s in range(90):
            mirror[s] = -base[89 - s]
        tbl[7 - code] = mirror
    return tbl


def _build_pval():
    pv = [0] * 15
    for i in range(7):
        code = _CODES[i]
        pv[code + 7] = _VALUES[i]
        pv[7 - code] = _VALUES[i]
    return pv


class _TimeUp(Exception):
    pass


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tbl = _build_tbl()
        self.pval = _build_pval()
        self.tt = {}
        self.killers = [[0, 0] for _ in range(64)]
        self.history = {}
        self.nodes = 0
        self.deadline = 0.0
        self.ps = 0
        self.stack = []
        self.path_count = {}
        self.obs_counts = {}

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.tt = {}
        self.killers = [[0, 0] for _ in range(64)]
        self.history = {}
        self.nodes = 0
        self.deadline = 0.0
        self.ps = 0
        self.stack = []
        self.path_count = {}
        self.obs_counts = {}

    # ------------------------------------------------------------------
    # 走子 / 撤销（增量维护红黑分差）
    # ------------------------------------------------------------------
    def _push(self, board, move: int) -> None:
        sq = board.squares
        f = move & 0x7F
        t = (move >> 7) & 0x7F
        tbl = self.tbl
        moved = sq[f]
        delta = tbl[moved + 7][t] - tbl[moved + 7][f]
        victim = sq[t]
        if victim:
            delta -= tbl[victim + 7][t]
        self.ps += delta
        tok = board.make_move(move)
        h = board.zobrist_hash
        self.stack.append((tok, delta, h))
        pc = self.path_count
        pc[h] = pc.get(h, 0) + 1

    def _pop(self, board) -> None:
        tok, delta, h = self.stack.pop()
        board.undo_move(tok)
        self.ps -= delta
        pc = self.path_count
        c = pc[h] - 1
        if c:
            pc[h] = c
        else:
            del pc[h]

    def _evaluate(self, board) -> int:
        if board.side_to_move == RED:
            return self.ps
        return -self.ps

    # ------------------------------------------------------------------
    # 走法排序：吃子 MVV-LVA > 置换表着法 > 杀手着法 > 历史启发
    # ------------------------------------------------------------------
    def _order(self, board, moves, tt_move: int, ply: int):
        sq = board.squares
        pv = self.pval
        hist = self.history
        if ply < 64:
            k = self.killers[ply]
        else:
            k = self.killers[63]
        k0 = k[0]
        k1 = k[1]
        scored = []
        append = scored.append
        for m in moves:
            f = m & 0x7F
            t = (m >> 7) & 0x7F
            v = sq[t]
            if v:
                s = 1048576 + pv[v + 7] * 16 - pv[sq[f] + 7]
            elif m == tt_move:
                s = 524288
            elif m == k0 or m == k1:
                s = 262144
            else:
                s = hist.get(m, 0)
            append((s, m))
        scored.sort(reverse=True)
        out = []
        for item in scored:
            out.append(item[1])
        return out

    # ------------------------------------------------------------------
    # 静态搜索（被将军时展开全部应将着法，可检测杀棋）
    # ------------------------------------------------------------------
    def _quiesce(self, board, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if not (self.nodes & 1023):
            if time.monotonic() >= self.deadline:
                raise _TimeUp()

        if ply >= 56:
            return self._evaluate(board)

        if board.is_in_check(board.side_to_move):
            moves = board.generate_legal_moves()
            if not moves:
                return -MATE + ply
            best = -INF
        else:
            stand = self.ps if board.side_to_move == RED else -self.ps
            if stand >= beta:
                return stand
            if stand > alpha:
                alpha = stand
            moves = board.generate_capture_moves()
            if not moves:
                return alpha
            best = alpha

        moves = self._order(board, moves, 0, ply if ply < 64 else 63)
        for m in moves:
            self._push(board, m)
            sc = -self._quiesce(board, -beta, -alpha, ply + 1)
            self._pop(board)
            if sc > best:
                best = sc
            if sc > alpha:
                alpha = sc
                if alpha >= beta:
                    break
        return best

    # ------------------------------------------------------------------
    # 主搜索：PVS + 置换表 + 迭代加深
    # ------------------------------------------------------------------
    def _negamax(self, board, depth: int, alpha: int, beta: int, ply: int) -> int:
        self.nodes += 1
        if not (self.nodes & 1023):
            if time.monotonic() >= self.deadline:
                raise _TimeUp()

        key = board.zobrist_hash
        if key in self.path_count:
            return 0
        if key in self.obs_counts:
            return 0

        tt = self.tt
        entry = tt.get(key)
        tt_move = 0
        if entry is not None:
            tt_move = entry[3]
            if entry[0] >= depth:
                sc0 = entry[1]
                flag = entry[2]
                if flag == 0:
                    return sc0
                if flag == 1:
                    if sc0 >= beta:
                        return sc0
                else:
                    if sc0 <= alpha:
                        return sc0

        if board.no_capture_plies >= 118:
            return 0

        in_check = board.is_in_check(board.side_to_move)
        if in_check and ply < 40:
            depth += 1

        if depth <= 0:
            return self._quiesce(board, alpha, beta, ply)

        moves = board.generate_legal_moves()
        if not moves:
            return -MATE + ply

        moves = self._order(board, moves, tt_move, ply)

        best = -INF
        best_move = moves[0]
        old_alpha = alpha
        first = True
        for m in moves:
            self._push(board, m)
            if first:
                sc = -self._negamax(board, depth - 1, -beta, -alpha, ply + 1)
                first = False
            else:
                sc = -self._negamax(board, depth - 1, -alpha - 1, -alpha, ply + 1)
                if alpha < sc < beta:
                    sc = -self._negamax(board, depth - 1, -beta, -alpha, ply + 1)
            quiet = board.squares[(m >> 7) & 0x7F] == 0
            self._pop(board)

            if sc > best:
                best = sc
                best_move = m
            if sc > alpha:
                alpha = sc
                if alpha >= beta:
                    if quiet:
                        if ply < 64:
                            kk = self.killers[ply]
                            if kk[0] != m:
                                kk[1] = kk[0]
                                kk[0] = m
                            else:
                                kk[1] = k1_placeholder = m
                        hv = self.history.get(m, 0) + depth * depth
                        if hv > 262144:
                            hv = 262144
                        self.history[m] = hv
                    break

        if best_move:
            if best >= beta:
                flag = 1
            elif best <= old_alpha:
                flag = 2
            else:
                flag = 0
            prev = tt.get(key)
            if prev is None or prev[0] <= depth:
                tt[key] = (depth, best, flag, best_move)
                if len(tt) > 400000:
                    tt.clear()
        return best

    # ------------------------------------------------------------------
    # 根节点
    # ------------------------------------------------------------------
    def _root(self, board, moves, depth: int, prev_best: int):
        ordered = self._order(board, moves, prev_best, 0)
        alpha = -INF
        best = -INF
        best_move = ordered[0]
        first = True
        for m in ordered:
            if time.monotonic() >= self.deadline:
                raise _TimeUp()
            self._push(board, m)
            if first:
                sc = -self._negamax(board, depth - 1, -INF, -alpha, 1)
                first = False
            else:
                sc = -self._negamax(board, depth - 1, -alpha - 1, -alpha, 1)
                if sc > alpha:
                    sc = -self._negamax(board, depth - 1, -INF, -alpha, 1)
            self._pop(board)
            if sc > best:
                best = sc
                best_move = m
            if sc > alpha:
                alpha = sc
        return best, best_move

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------
    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        t0 = time.monotonic()
        board = board_from_observation(observation)
        legal = list(observation.legal_moves)

        tbl = self.tbl
        sq = board.squares
        total = 0
        for i in range(90):
            p = sq[i]
            if p:
                total += tbl[p + 7][i]
        self.ps = total
        self.stack = []
        self.nodes = 0
        self.path_count = {board.zobrist_hash: 1}
        self.obs_counts = {}
        for item in observation.position_counts:
            if item[1] >= 2:
                self.obs_counts[item[0]] = item[1]

        root_side = board.side_to_move

        if not legal:
            return DecisionResult(move=0, pv=[])

        if len(legal) == 1:
            ev = self.ps if root_side == RED else -self.ps
            return DecisionResult(
                move=legal[0],
                search_depth=1,
                nodes_searched=1,
                eval_cp=ev,
                pv=[],
            )

        budget = observation.time_budget_ms
        if not budget or budget <= 0.0:
            budget = 100.0
        hard = observation.hard_timeout_ms
        if not hard or hard <= 0.0:
            hard = 500.0
        span = budget * 0.9
        cap = hard * 0.5
        if cap < span:
            span = cap
        limit = t0 + span * 0.001
        safety = deadline_monotonic - 0.012
        if limit > safety:
            limit = safety
        if limit < t0 + 0.004:
            limit = t0 + 0.004
        self.deadline = limit

        ordered = self._order(board, legal, 0, 0)
        best_move = ordered[0]
        best_score = 0
        depth_done = 0
        depth = 1
        while depth <= 32:
            try:
                scored, mv = self._root(board, legal, depth, best_move)
            except _TimeUp:
                break
            best_score = scored
            best_move = mv
            depth_done = depth
            if scored > WIN_BOUND or scored < -WIN_BOUND:
                break
            if time.monotonic() >= self.deadline:
                break
            depth += 1

        ev = best_score if root_side == RED else -best_score
        return DecisionResult(
            move=best_move,
            search_depth=depth_done,
            nodes_searched=self.nodes,
            eval_cp=ev,
            pv=[],
        )
