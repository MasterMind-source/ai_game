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
INF = 32000

# index by abs(piece): 0 unused, 1 K, 2 A, 3 E, 4 H, 5 R, 6 C, 7 P
_VAL = (0, 6000, 220, 220, 450, 1000, 500, 100)

_MIRROR = tuple((9 - (s // 9)) * 9 + (s % 9) for s in range(90))


def _build_pst():
    """Piece-square tables from RED's point of view (row 9 = red back rank)."""
    pst = [[0] * 90 for _ in range(8)]
    for sq in range(90):
        r = sq // 9
        c = sq % 9
        dc = c if c <= 4 else 8 - c   # 0..4, distance from centre file
        pr = 9 - r                    # 0 at red back rank, 9 at black back rank

        if pr <= 4:
            pawn = 0
        elif pr == 5:
            pawn = 14
        elif pr == 6:
            pawn = 34
        elif pr == 7:
            pawn = 58
        elif pr == 8:
            pawn = 78
        else:
            pawn = 58
        if pr >= 5:
            pawn += (4 - dc) * 6
        pst[7][sq] = pawn

        pst[4][sq] = (4 - dc) * 8          # horse: centralisation
        pst[6][sq] = (4 - dc) * 5          # cannon: centralisation
        pst[5][sq] = (4 - dc) * 3          # rook: slight centralisation
    return pst


_PST = _build_pst()


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt: dict[int, tuple] = {}
        self._hist = [0] * 16384
        self._killers = [[0, 0] for _ in range(128)]
        self._nodes = 0
        self._deadline = 0.0
        self._abort = False
        self._path: list[int] = []
        self._pathcount: dict[int, int] = {}
        self._prior: dict[int, int] = {}
        self._root_tt = 0

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt = {}
        self._hist = [0] * 16384
        self._killers = [[0, 0] for _ in range(128)]
        self._nodes = 0
        self._abort = False
        self._path = []
        self._pathcount = {}
        self._prior = {}
        self._root_tt = 0

    # ------------------------------------------------------------------ #
    #  incremental evaluation helpers
    # ------------------------------------------------------------------ #
    def _static(self, board) -> int:
        s = 0
        sq = board.squares
        pst = _PST
        val = _VAL
        for i in range(90):
            p = sq[i]
            if p > 0:
                s += val[p] + pst[p][i]
            elif p < 0:
                q = -p
                s -= val[q] + pst[q][_MIRROR[i]]
        return s

    def _apply(self, board, move: int, ceval: int):
        """make_move + maintain a red-perspective incremental eval."""
        frm = move & 0x7F
        to = (move >> 7) & 0x7F
        sq = board.squares
        pf = sq[frm]
        pt = sq[to]
        pst = _PST
        val = _VAL
        d = 0
        if pf > 0:
            d += val[pf] + pst[pf][to] - val[pf] - pst[pf][frm]
        else:
            q = -pf
            d += val[q] + pst[q][_MIRROR[frm]] - val[q] - pst[q][_MIRROR[to]]
        if pt > 0:
            d -= val[pt] + pst[pt][to]
        elif pt < 0:
            q = -pt
            d += val[q] + pst[q][_MIRROR[to]]
        token = board.make_move(move)
        return token, ceval + d

    def _push(self, board) -> None:
        h = board.zobrist_hash
        self._path.append(h)
        self._pathcount[h] = self._pathcount.get(h, 0) + 1

    def _pop(self) -> None:
        h = self._path.pop()
        c = self._pathcount[h] - 1
        if c <= 0:
            del self._pathcount[h]
        else:
            self._pathcount[h] = c

    # ------------------------------------------------------------------ #
    #  main entry
    # ------------------------------------------------------------------ #
    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal = observation.legal_moves
        n_legal = len(legal)
        if n_legal <= 0:
            return DecisionResult(
                move=0, search_depth=0, nodes_searched=0, eval_cp=0, pv=[], utterance=None
            )
        if n_legal == 1:
            return DecisionResult(
                move=legal[0], search_depth=0, nodes_searched=1, eval_cp=0, pv=[], utterance=None
            )

        now = time.monotonic()
        if deadline_monotonic - now < 0.004:
            return DecisionResult(
                move=legal[0], search_depth=0, nodes_searched=1, eval_cp=0, pv=[], utterance=None
            )

        budget = observation.time_budget_ms * 0.001
        if budget <= 0.0:
            budget = 0.05
        limit = now + budget * 0.82
        hard = deadline_monotonic - 0.015
        if limit > hard:
            limit = hard
        if limit <= now:
            limit = now + 0.002

        self._deadline = limit
        self._abort = False
        self._nodes = 0
        self._path = []
        self._pathcount = {}
        self._root_tt = 0

        best_move = legal[0]
        best_score = 0
        depth_done = 0

        try:
            board = board_from_observation(observation)
            self._prior = position_count_map(observation)
            root_eval = self._static(board)

            if len(self._tt) > 250000:
                self._tt = {}

            self._push(board)
            move_list = list(legal)
            prev = 0
            d = 1
            while d <= 40:
                self._root_tt = prev
                mv, sc = self._root(board, move_list, d, root_eval)
                if mv:
                    best_move = mv
                    best_score = sc
                    prev = mv
                    if not self._abort:
                        depth_done = d
                if self._abort:
                    break
                if sc > MATE - 300 or sc < -MATE + 300:
                    break
                if time.monotonic() >= self._deadline:
                    break
                d += 1
        except Exception:
            pass

        red_score = best_score if observation.side_to_move == RED else -best_score
        return DecisionResult(
            move=best_move,
            search_depth=depth_done,
            nodes_searched=self._nodes,
            eval_cp=red_score,
            pv=[],
            utterance=None,
        )

    # ------------------------------------------------------------------ #
    #  root
    # ------------------------------------------------------------------ #
    def _root(self, board, moves, depth: int, base_eval: int):
        alpha = -INF
        beta = INF
        best = 0
        best_score = -INF - 1
        sq = board.squares
        val = _VAL
        lst = []
        for m in moves:
            if m == self._root_tt:
                lst.append((1 << 24, m))
                continue
            v = sq[(m >> 7) & 0x7F]
            if v:
                a = sq[m & 0x7F]
                s = (1 << 20) + (val[v] if v > 0 else val[-v]) * 16 - (
                    val[a] if a > 0 else val[-a]
                )
            else:
                s = self._hist[m & 16383]
            lst.append((s, m))
        lst.sort(reverse=True)

        first = True
        for _, m in lst:
            mover = board.side_to_move
            token, ne = self._apply(board, m, base_eval)
            if board.is_in_check(mover):
                board.undo_move(token)
                continue
            self._push(board)
            if first:
                sc = -self._search(board, depth - 1, -beta, -alpha, 1, ne)
            else:
                sc = -self._search(board, depth - 1, -alpha - 1, -alpha, 1, ne)
                if sc > alpha and not self._abort:
                    sc = -self._search(board, depth - 1, -beta, -alpha, 1, ne)
            self._pop()
            board.undo_move(token)
            if self._abort:
                break
            if sc > best_score:
                best_score = sc
                best = m
                if sc > alpha:
                    alpha = sc
            first = False

        if best == 0:
            return 0, 0
        return best, best_score

    # ------------------------------------------------------------------ #
    #  alpha-beta
    # ------------------------------------------------------------------ #
    def _search(self, board, depth: int, alpha: int, beta: int, ply: int, ceval: int) -> int:
        self._nodes += 1
        if not (self._nodes & 511):
            if time.monotonic() > self._deadline:
                self._abort = True
                return 0
        if self._abort:
            return 0
        if ply >= 120:
            return ceval if board.side_to_move == RED else -ceval

        h = board.zobrist_hash
        if self._pathcount.get(h, 0):
            return 0
        pc = self._prior.get(h)
        if pc is not None and pc >= 2:
            return 0
        if board.no_capture_plies >= 120:
            return 0

        incheck = board.is_in_check(board.side_to_move)
        if incheck:
            depth += 1
        if depth <= 0:
            return self._quiesce(board, alpha, beta, ply, ceval, 5)

        key = h
        tt_move = 0
        ent = self._tt.get(key)
        if ent is not None:
            ed, ef, es, em = ent
            tt_move = em
            if ed >= depth:
                s = es
                if s > MATE - 500:
                    s -= ply
                elif s < -MATE + 500:
                    s += ply
                if ef == 0:
                    return s
                if ef == 1:
                    if s >= beta:
                        return s
                elif ef == 2:
                    if s <= alpha:
                        return s

        moves = board.generate_pseudo_legal_moves()
        if not moves:
            return -MATE + ply

        sq = board.squares
        val = _VAL
        hist = self._hist
        killers = self._killers[ply]

        lst = []
        for m in moves:
            if m == tt_move:
                lst.append((1 << 24, m))
                continue
            v = sq[(m >> 7) & 0x7F]
            if v:
                a = sq[m & 0x7F]
                lst.append(
                    (
                        (1 << 20)
                        + (val[v] if v > 0 else val[-v]) * 16
                        - (val[a] if a > 0 else val[-a]),
                        m,
                    )
                )
            elif m == killers[0]:
                lst.append((1 << 19, m))
            elif m == killers[1]:
                lst.append((1 << 18, m))
            else:
                lst.append((hist[m & 16383], m))
        lst.sort(reverse=True)

        orig_alpha = alpha
        best = 0
        best_score = -MATE - 1
        legal_n = 0

        for s, m in lst:
            mover = board.side_to_move
            token, ne = self._apply(board, m, ceval)
            if board.is_in_check(mover):
                board.undo_move(token)
                continue
            legal_n += 1
            self._push(board)

            if legal_n == 1:
                sc = -self._search(board, depth - 1, -beta, -alpha, ply + 1, ne)
            else:
                r = 0
                if depth >= 3 and legal_n > 3 and s < (1 << 18):
                    r = 1
                    if legal_n > 8 and depth >= 5:
                        r = 2
                if r:
                    sc = -self._search(board, depth - 1 - r, -alpha - 1, -alpha, ply + 1, ne)
                    if sc > alpha and not self._abort:
                        sc = -self._search(board, depth - 1, -alpha - 1, -alpha, ply + 1, ne)
                        if sc > alpha and sc < beta and not self._abort:
                            sc = -self._search(board, depth - 1, -beta, -alpha, ply + 1, ne)
                else:
                    sc = -self._search(board, depth - 1, -alpha - 1, -alpha, ply + 1, ne)
                    if sc > alpha and sc < beta and not self._abort:
                        sc = -self._search(board, depth - 1, -beta, -alpha, ply + 1, ne)

            self._pop()
            board.undo_move(token)

            if self._abort:
                return 0
            if sc > best_score:
                best_score = sc
                best = m
                if sc > alpha:
                    alpha = sc
                    if alpha >= beta:
                        if s < (1 << 18):
                            killers[1] = killers[0]
                            killers[0] = m
                            idx = m & 16383
                            hv = hist[idx] + depth * depth
                            hist[idx] = hv if hv < (1 << 20) else (1 << 20)
                        break

        if legal_n == 0:
            # xiangqi: no legal move = loss, checkmated or stalemated alike
            return -MATE + ply

        if not self._abort:
            if best_score >= beta:
                flag = 1
            elif best_score > orig_alpha:
                flag = 0
            else:
                flag = 2
            st = best_score
            if st > MATE - 500:
                st += ply
            elif st < -MATE + 500:
                st -= ply
            self._tt[key] = (depth, flag, st, best)

        return best_score

    # ------------------------------------------------------------------ #
    #  quiescence
    # ------------------------------------------------------------------ #
    def _quiesce(self, board, alpha: int, beta: int, ply: int, ceval: int, qd: int) -> int:
        self._nodes += 1
        if not (self._nodes & 511):
            if time.monotonic() > self._deadline:
                self._abort = True
                return 0
        if self._abort:
            return 0

        side = board.side_to_move
        stand = ceval if side == RED else -ceval
        incheck = board.is_in_check(side)

        if not incheck:
            if stand >= beta:
                return stand
            if stand > alpha:
                alpha = stand

        if qd <= 0:
            return stand

        h = board.zobrist_hash
        if self._pathcount.get(h, 0):
            return 0

        if incheck:
            moves = board.generate_legal_moves()
        else:
            moves = board.generate_capture_moves()

        if not moves:
            if incheck:
                return -MATE + ply
            return stand

        sq = board.squares
        val = _VAL
        lst = []
        for m in moves:
            v = sq[(m >> 7) & 0x7F]
            if v:
                a = sq[m & 0x7F]
                lst.append(
                    (
                        (val[v] if v > 0 else val[-v]) * 16
                        - (val[a] if a > 0 else val[-a]),
                        m,
                    )
                )
            else:
                lst.append((0, m))
        lst.sort(reverse=True)

        best = stand if not incheck else (-MATE - 1)

        for _, m in lst:
            mover = board.side_to_move
            token, ne = self._apply(board, m, ceval)
            if board.is_in_check(mover):
                board.undo_move(token)
                continue
            self._push(board)
            sc = -self._quiesce(board, -beta, -alpha, ply + 1, ne, qd - 1)
            self._pop()
            board.undo_move(token)
            if self._abort:
                return 0
            if sc > best:
                best = sc
                if sc > alpha:
                    alpha = sc
                    if alpha >= beta:
                        break

        return best
