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
    move_to_ucci,
    position_count_map,
)

MATE_SCORE = 30000
MATE_THRESHOLD = 28000
INF_SCORE = 32000
MAX_PLY = 64
MAX_QPLY = 8
TT_SIZE = 65536
TT_MASK = TT_SIZE - 1

TT_EXACT = 0
TT_LOWER = 1
TT_UPPER = 2

# Base piece values indexed by abs(piece): 0=EMPTY, 1=K, 2=A, 3=E, 4=H, 5=R, 6=C, 7=P
PIECE_VAL = (0, 10000, 120, 120, 400, 920, 450, 75)
MVV_VAL = (0, 10000, 120, 120, 400, 920, 450, 100)
PHASE_WEIGHT = (0, 0, 0, 0, 2, 4, 2, 0)

# Piece-Square Tables from RED's perspective (row 0 = Black back rank, row 9 = Red back rank)
PST_KING = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, -10, -10, -10, 0, 0, 0,
    0, 0, 0, -5, 0, -5, 0, 0, 0,
    0, 0, 0, 5, 15, 5, 0, 0, 0,
)

PST_ADVISOR = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 16, 0, 0, 0, 0,
    0, 0, 0, 8, 0, 8, 0, 0, 0,
)

PST_ELEPHANT = (
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 6, 0, 0, 0, 6, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 16, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 10, 0, 0, 0, 10, 0, 0,
)

PST_HORSE = (
    -15, -5, 10, 15, 10, 15, 10, -5, -15,
    -5, 20, 30, 30, 20, 30, 30, 20, -5,
    0, 45, 45, 40, 30, 40, 45, 45, 0,
    5, 25, 40, 45, 40, 45, 40, 25, 5,
    5, 20, 35, 35, 35, 35, 35, 20, 5,
    0, 15, 25, 30, 25, 30, 25, 15, 0,
    0, 10, 20, 20, 15, 20, 20, 10, 0,
    -5, 5, 15, 15, 10, 15, 15, 5, -5,
    -10, 0, 10, 10, 5, 10, 10, 0, -10,
    -15, -5, 0, 0, 0, 0, 0, -5, -15,
)

PST_ROOK = (
    15, 25, 25, 30, 25, 30, 25, 25, 15,
    25, 35, 35, 40, 35, 40, 35, 35, 25,
    20, 35, 40, 45, 40, 45, 40, 35, 20,
    25, 35, 40, 45, 45, 45, 40, 35, 25,
    20, 30, 35, 40, 40, 40, 35, 30, 20,
    15, 25, 25, 30, 30, 30, 25, 25, 15,
    10, 20, 20, 25, 25, 25, 20, 20, 10,
    5, 15, 15, 20, 20, 20, 15, 15, 5,
    0, 10, 10, 15, 15, 15, 10, 10, 0,
    -10, 0, 5, 15, 10, 15, 5, 0, -10,
)

PST_CANNON = (
    0, 5, 10, 10, 5, 10, 10, 5, 0,
    5, 10, 15, 20, 15, 20, 15, 10, 5,
    10, 15, 20, 25, 20, 25, 20, 15, 10,
    10, 15, 20, 20, 25, 20, 20, 15, 10,
    5, 10, 15, 20, 25, 20, 15, 10, 5,
    10, 15, 20, 25, 30, 25, 20, 15, 10,
    5, 10, 15, 20, 25, 20, 15, 10, 5,
    5, 5, 10, 15, 25, 15, 10, 5, 5,
    0, 5, 5, 10, 15, 10, 5, 5, 0,
    0, 0, 5, 10, 5, 10, 5, 0, 0,
)

PST_PAWN = (
    10, 20, 30, 40, 40, 40, 30, 20, 10,
    30, 55, 75, 95, 105, 95, 75, 55, 30,
    30, 50, 70, 85, 95, 85, 70, 50, 30,
    25, 40, 55, 65, 75, 65, 55, 40, 25,
    15, 25, 35, 45, 55, 45, 35, 25, 15,
    0, 0, 5, 0, 15, 0, 5, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
    0, 0, 0, 0, 0, 0, 0, 0, 0,
)

PST_TABLES = (
    (),
    PST_KING,
    PST_ADVISOR,
    PST_ELEPHANT,
    PST_HORSE,
    PST_ROOK,
    PST_CANNON,
    PST_PAWN,
)


class _SearchTimeout(Exception):
    pass


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt_key: list[int] = [0] * TT_SIZE
        self._tt_depth: list[int] = [-1] * TT_SIZE
        self._tt_flag: list[int] = [0] * TT_SIZE
        self._tt_score: list[int] = [0] * TT_SIZE
        self._tt_move: list[int] = [0] * TT_SIZE
        self._history: list[int] = [0] * (15 * 90)
        self._killers: list[int] = [0] * (MAX_PLY * 2)
        self._nodes: int = 0
        self._hard_limit: float = 0.0
        self._rep_counts: dict[int, int] = {}
        self._path_hashes: set[int] = set()

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt_key = [0] * TT_SIZE
        self._tt_depth = [-1] * TT_SIZE
        self._tt_flag = [0] * TT_SIZE
        self._tt_score = [0] * TT_SIZE
        self._tt_move = [0] * TT_SIZE
        self._history = [0] * (15 * 90)
        self._killers = [0] * (MAX_PLY * 2)

    def _check_time(self) -> None:
        if (self._nodes & 255) == 0 and time.monotonic() >= self._hard_limit:
            raise _SearchTimeout()

    def _evaluate(self, board: StandardBoard) -> int:
        squares = board.squares
        phase = 0
        r_mat = 0
        b_mat = 0
        r_pst = 0
        b_pst = 0
        r_adv = 0
        b_adv = 0
        r_ele = 0
        b_ele = 0
        r_att = 0
        b_att = 0
        r_rooks: list[int] = []
        b_rooks: list[int] = []
        r_cannons: list[int] = []
        b_cannons: list[int] = []

        for sq, p in enumerate(squares):
            if p == EMPTY:
                continue
            if p > 0:
                ap = p
                r_mat += PIECE_VAL[ap]
                r_pst += PST_TABLES[ap][sq]
                phase += PHASE_WEIGHT[ap]
                if ap == R_ADVISOR:
                    r_adv += 1
                elif ap == R_ELEPHANT:
                    r_ele += 1
                elif ap == R_ROOK:
                    r_att += 1
                    r_rooks.append(sq)
                elif ap == R_CANNON:
                    r_att += 1
                    r_cannons.append(sq)
                elif ap == R_HORSE or ap == R_PAWN:
                    r_att += 1
            else:
                ap = -p
                b_mat += PIECE_VAL[ap]
                b_pst += PST_TABLES[ap][89 - sq]
                phase += PHASE_WEIGHT[ap]
                if ap == R_ADVISOR:
                    b_adv += 1
                elif ap == R_ELEPHANT:
                    b_ele += 1
                elif ap == R_ROOK:
                    b_att += 1
                    b_rooks.append(sq)
                elif ap == R_CANNON:
                    b_att += 1
                    b_cannons.append(sq)
                elif ap == R_HORSE or ap == R_PAWN:
                    b_att += 1

        if r_att == 0 and b_att == 0:
            return 0

        score = (r_mat - b_mat) + (r_pst - b_pst)

        # Full defense (士象全)
        if r_adv == 2 and r_ele == 2:
            score += 30
        if b_adv == 2 and b_ele == 2:
            score -= 30

        # Game phase adjustment (max phase = 16)
        if phase > 16:
            phase = 16
        # Cannons slightly stronger in opening, Horses slightly stronger in endgame
        end_factor = 16 - phase
        if len(r_cannons) != len(b_cannons):
            score += (len(r_cannons) - len(b_cannons)) * (phase * 2 - end_factor * 2)

        r_king_sq = board.king_sq[RED]
        b_king_sq = board.king_sq[BLACK]
        r_king_col = col_of(r_king_sq)
        b_king_col = col_of(b_king_sq)

        # Rook file activity & king-file pressure
        for rsq in r_rooks:
            rc = col_of(rsq)
            if rc == b_king_col:
                score += 20
            rr = row_of(rsq)
            # Check vertical mobility / open file quickly
            open_cnt = 0
            s = rsq - 9
            while s >= 0:
                if squares[s] == EMPTY:
                    open_cnt += 1
                else:
                    if squares[s] < 0:
                        open_cnt += 1
                    break
                s -= 9
            s = rsq + 9
            while s < 90:
                if squares[s] == EMPTY:
                    open_cnt += 1
                else:
                    break
                s += 9
            score += open_cnt * 2
            if rr <= 4:
                score += 8

        for bsq in b_rooks:
            bc = col_of(bsq)
            if bc == r_king_col:
                score -= 20
            br = row_of(bsq)
            open_cnt = 0
            s = bsq + 9
            while s < 90:
                if squares[s] == EMPTY:
                    open_cnt += 1
                else:
                    if squares[s] > 0:
                        open_cnt += 1
                    break
                s += 9
            s = bsq - 9
            while s >= 0:
                if squares[s] == EMPTY:
                    open_cnt += 1
                else:
                    break
                s -= 9
            score -= open_cnt * 2
            if br >= 5:
                score -= 8

        # Center cannon (当头炮 / 空头炮) pressure
        for csq in r_cannons:
            if col_of(csq) == b_king_col and row_of(csq) > row_of(b_king_sq):
                between = 0
                s = b_king_sq + 9
                while s < csq:
                    if squares[s] != EMPTY:
                        between += 1
                    s += 9
                if between == 0:
                    score += 65
                elif between == 1:
                    score += 30
                elif between == 2:
                    score += 15

        for csq in b_cannons:
            if col_of(csq) == r_king_col and row_of(csq) < row_of(r_king_sq):
                between = 0
                s = csq + 9
                while s < r_king_sq:
                    if squares[s] != EMPTY:
                        between += 1
                    s += 9
                if between == 0:
                    score -= 65
                elif between == 1:
                    score -= 30
                elif between == 2:
                    score -= 15

        # Tempo bonus
        if board.side_to_move == RED:
            return score + 10
        return -score + 10

    def _score_move(
        self,
        move: int,
        squares: list[int],
        tt_move: int,
        k1: int,
        k2: int,
    ) -> int:
        if move == tt_move:
            return 10_000_000
        to_sq = (move >> 7) & 0x7F
        victim = squares[to_sq]
        from_sq = move & 0x7F
        attacker = squares[from_sq]
        if victim != EMPTY:
            return 1_000_000 + MVV_VAL[abs(victim)] * 16 - MVV_VAL[abs(attacker)]
        if move == k1:
            return 900_000
        if move == k2:
            return 800_000
        return self._history[(attacker + 7) * 90 + to_sq]

    def _quiescence(
        self,
        board: StandardBoard,
        alpha: int,
        beta: int,
        ply: int,
        qply: int,
    ) -> int:
        self._nodes += 1
        self._check_time()

        if board.no_capture_plies >= 120:
            return 0

        # Mate distance pruning
        alpha = max(alpha, -MATE_SCORE + ply)
        beta = min(beta, MATE_SCORE - ply - 1)
        if alpha >= beta:
            return alpha

        us = board.side_to_move
        in_check = board.is_in_check(us)

        if not in_check:
            stand_pat = self._evaluate(board)
            if stand_pat >= beta:
                return beta
            if stand_pat > alpha:
                alpha = stand_pat
            if qply >= MAX_QPLY:
                return alpha

            captures = board.generate_capture_moves()
            if not captures:
                return alpha

            squares = board.squares
            scored = []
            for m in captures:
                to_sq = (m >> 7) & 0x7F
                from_sq = m & 0x7F
                v_val = MVV_VAL[abs(squares[to_sq])]
                # Delta pruning
                if stand_pat + v_val + 180 < alpha:
                    continue
                a_val = MVV_VAL[abs(squares[from_sq])]
                scored.append((v_val * 16 - a_val, m))

            if not scored:
                return alpha
            scored.sort(key=lambda x: x[0], reverse=True)

            for _, m in scored:
                token = board.make_move(m)
                score = -self._quiescence(board, -beta, -alpha, ply + 1, qply + 1)
                board.undo_move(token)
                if score >= beta:
                    return beta
                if score > alpha:
                    alpha = score
            return alpha
        else:
            # In check: search all legal evasions
            if qply >= MAX_QPLY + 2:
                return self._evaluate(board)

            pseudo_moves = board.generate_pseudo_legal_moves()
            squares = board.squares
            k1 = self._killers[ply * 2] if ply < MAX_PLY else 0
            k2 = self._killers[ply * 2 + 1] if ply < MAX_PLY else 0
            scored = [
                (self._score_move(m, squares, 0, k1, k2), m)
                for m in pseudo_moves
            ]
            scored.sort(key=lambda x: x[0], reverse=True)

            legal_cnt = 0
            for _, m in scored:
                token = board.make_move(m)
                if board.is_in_check(us):
                    board.undo_move(token)
                    continue
                legal_cnt += 1
                score = -self._quiescence(board, -beta, -alpha, ply + 1, qply + 1)
                board.undo_move(token)
                if score >= beta:
                    return beta
                if score > alpha:
                    alpha = score

            if legal_cnt == 0:
                return -MATE_SCORE + ply
            return alpha

    def _negamax(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
    ) -> int:
        self._nodes += 1
        self._check_time()

        if board.no_capture_plies >= 120:
            return 0

        zhash = board.zobrist_hash
        if ply > 0:
            rep = self._rep_counts.get(zhash, 0)
            if rep >= 2 or zhash in self._path_hashes:
                # If the side that just moved gave check to repeat, penalize perpetual check
                if board.is_in_check(board.side_to_move):
                    return 20000 - ply
                return 0

        # Mate distance pruning
        alpha = max(alpha, -MATE_SCORE + ply)
        beta = min(beta, MATE_SCORE - ply - 1)
        if alpha >= beta:
            return alpha

        # TT probe
        idx = zhash & TT_MASK
        tt_move = 0
        if self._tt_key[idx] == zhash:
            tt_move = self._tt_move[idx]
            tt_d = self._tt_depth[idx]
            if tt_d >= depth:
                tt_s = self._tt_score[idx]
                if tt_s > MATE_THRESHOLD:
                    tt_s -= ply
                elif tt_s < -MATE_THRESHOLD:
                    tt_s += ply
                flag = self._tt_flag[idx]
                if flag == TT_EXACT:
                    return tt_s
                if flag == TT_LOWER and tt_s >= beta:
                    return tt_s
                if flag == TT_UPPER and tt_s <= alpha:
                    return tt_s

        us = board.side_to_move
        in_check = board.is_in_check(us)

        if depth <= 0:
            return self._quiescence(board, alpha, beta, ply, 0)

        static_eval = 0
        futility_prune = False
        if not in_check and abs(alpha) < MATE_THRESHOLD:
            static_eval = self._evaluate(board)
            if depth == 1 and static_eval + 240 <= alpha:
                return self._quiescence(board, alpha, beta, ply, 0)
            if depth <= 2 and static_eval + depth * 180 < alpha:
                futility_prune = True

        pseudo_moves = board.generate_pseudo_legal_moves()
        squares = board.squares
        k1 = self._killers[ply * 2] if ply < MAX_PLY else 0
        k2 = self._killers[ply * 2 + 1] if ply < MAX_PLY else 0

        scored = [
            (self._score_move(m, squares, tt_move, k1, k2), m)
            for m in pseudo_moves
        ]
        scored.sort(key=lambda x: x[0], reverse=True)

        orig_alpha = alpha
        best_score = -INF_SCORE
        best_move = 0
        legal_cnt = 0

        self._path_hashes.add(zhash)
        self._rep_counts[zhash] = self._rep_counts.get(zhash, 0) + 1

        try:
            for _, m in scored:
                to_sq = (m >> 7) & 0x7F
                is_capture = squares[to_sq] != EMPTY

                if futility_prune and legal_cnt > 0 and not is_capture and m != tt_move:
                    continue

                token = board.make_move(m)
                if board.is_in_check(us):
                    board.undo_move(token)
                    continue

                legal_cnt += 1
                gives_check = board.is_in_check(board.side_to_move)
                ext = 1 if (in_check or gives_check) and ply < 18 else 0
                next_depth = depth - 1 + ext

                if legal_cnt == 1:
                    score = -self._negamax(board, next_depth, -beta, -alpha, ply + 1)
                else:
                    # LMR for late quiet moves
                    red = 0
                    if (
                        depth >= 3
                        and legal_cnt >= 5
                        and not in_check
                        and not gives_check
                        and not is_capture
                        and m != k1
                        and m != k2
                    ):
                        red = 2 if (depth >= 5 and legal_cnt >= 11) else 1

                    score = -self._negamax(
                        board, next_depth - red, -alpha - 1, -alpha, ply + 1
                    )
                    if score > alpha and red > 0:
                        score = -self._negamax(
                            board, next_depth, -alpha - 1, -alpha, ply + 1
                        )
                    if alpha < score < beta:
                        score = -self._negamax(
                            board, next_depth, -beta, -alpha, ply + 1
                        )

                board.undo_move(token)

                if score > best_score:
                    best_score = score
                    best_move = m
                    if score > alpha:
                        alpha = score
                        if alpha >= beta:
                            if not is_capture:
                                if ply < MAX_PLY:
                                    k_idx = ply * 2
                                    if self._killers[k_idx] != m:
                                        self._killers[k_idx + 1] = self._killers[k_idx]
                                        self._killers[k_idx] = m
                                from_sq = m & 0x7F
                                piece = squares[from_sq]
                                h_idx = (piece + 7) * 90 + to_sq
                                h_val = self._history[h_idx] + depth * depth
                                if h_val > 500_000:
                                    h_val = 500_000
                                self._history[h_idx] = h_val
                            break
        finally:
            self._path_hashes.discard(zhash)
            cnt = self._rep_counts[zhash] - 1
            if cnt <= 0:
                del self._rep_counts[zhash]
            else:
                self._rep_counts[zhash] = cnt

        if legal_cnt == 0:
            return -MATE_SCORE + ply

        if best_move != 0:
            store_score = best_score
            if store_score > MATE_THRESHOLD:
                store_score += ply
            elif store_score < -MATE_THRESHOLD:
                store_score -= ply
            if best_score <= orig_alpha:
                flag = TT_UPPER
            elif best_score >= beta:
                flag = TT_LOWER
            else:
                flag = TT_EXACT
            self._tt_key[idx] = zhash
            self._tt_depth[idx] = depth
            self._tt_flag[idx] = flag
            self._tt_score[idx] = store_score
            self._tt_move[idx] = best_move

        return best_score

    def _extract_pv(self, board: StandardBoard, first_move: int, max_len: int = 12) -> list[str]:
        pv: list[str] = []
        tokens = []
        seen: set[int] = set()
        m = first_move
        while m != 0 and len(pv) < max_len:
            if not board.is_legal_move(m):
                break
            pv.append(move_to_ucci(m))
            tokens.append(board.make_move(m))
            zhash = board.zobrist_hash
            if zhash in seen:
                break
            seen.add(zhash)
            idx = zhash & TT_MASK
            if self._tt_key[idx] == zhash:
                m = self._tt_move[idx]
            else:
                m = 0
        for tok in reversed(tokens):
            board.undo_move(tok)
        return pv

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal_moves = observation.legal_moves
        if len(legal_moves) == 1:
            m0 = legal_moves[0]
            return DecisionResult(
                move=m0,
                search_depth=0,
                nodes_searched=0,
                eval_cp=0,
                pv=[move_to_ucci(m0)],
            )

        now = time.monotonic()
        budget_sec = max(0.015, observation.time_budget_ms * 0.001)
        self._hard_limit = min(deadline_monotonic - 0.007, now + budget_sec - 0.006)
        soft_limit = min(self._hard_limit, now + budget_sec * 0.68)

        board = board_from_observation(observation)
        self._rep_counts = position_count_map(observation)
        self._path_hashes = set()
        self._nodes = 0

        # Age history table gently
        for i in range(len(self._history)):
            self._history[i] >>= 2

        best_move = legal_moves[0]
        best_score = 0
        completed_depth = 0

        # Initial root move ordering
        root_moves = list(legal_moves)
        root_zhash = board.zobrist_hash
        idx = root_zhash & TT_MASK
        tt_root_move = self._tt_move[idx] if self._tt_key[idx] == root_zhash else 0
        squares = board.squares
        root_moves.sort(
            key=lambda m: self._score_move(m, squares, tt_root_move, 0, 0),
            reverse=True,
        )

        self._path_hashes.add(root_zhash)
        self._rep_counts[root_zhash] = self._rep_counts.get(root_zhash, 0) + 1

        try:
            for depth in range(1, 24):
                if depth >= 2 and time.monotonic() >= soft_limit:
                    break

                alpha = -INF_SCORE
                beta = INF_SCORE
                if depth >= 4 and abs(best_score) < MATE_THRESHOLD:
                    alpha = best_score - 60
                    beta = best_score + 60

                # Aspiration loop
                while True:
                    cur_best_move = root_moves[0]
                    cur_best_score = -INF_SCORE
                    cur_alpha = alpha

                    for i, m in enumerate(root_moves):
                        token = board.make_move(m)
                        gives_check = board.is_in_check(board.side_to_move)
                        ext = 1 if (observation.in_check or gives_check) else 0
                        next_depth = depth - 1 + ext

                        if i == 0:
                            score = -self._negamax(board, next_depth, -beta, -cur_alpha, 1)
                        else:
                            score = -self._negamax(board, next_depth, -cur_alpha - 1, -cur_alpha, 1)
                            if cur_alpha < score < beta:
                                score = -self._negamax(board, next_depth, -beta, -cur_alpha, 1)
                        board.undo_move(token)

                        if score > cur_best_score:
                            cur_best_score = score
                            cur_best_move = m
                            if score > cur_alpha:
                                cur_alpha = score
                                if cur_alpha >= beta:
                                    break

                    if cur_best_score <= alpha and alpha > -INF_SCORE:
                        alpha = -INF_SCORE
                        continue
                    if cur_best_score >= beta and beta < INF_SCORE:
                        beta = INF_SCORE
                        continue
                    break

                best_move = cur_best_move
                best_score = cur_best_score
                completed_depth = depth

                # Move best move to front for next iteration
                if best_move in root_moves:
                    root_moves.remove(best_move)
                    root_moves.insert(0, best_move)

                self._tt_key[idx] = root_zhash
                self._tt_depth[idx] = depth
                self._tt_flag[idx] = TT_EXACT
                self._tt_score[idx] = best_score
                self._tt_move[idx] = best_move

                if abs(best_score) > MATE_THRESHOLD:
                    break
        except _SearchTimeout:
            pass

        if best_move not in legal_moves:
            best_move = legal_moves[0]

        eval_cp = best_score if observation.side_to_move == RED else -best_score
        pv = self._extract_pv(board, best_move)

        return DecisionResult(
            move=best_move,
            search_depth=completed_depth,
            nodes_searched=self._nodes,
            eval_cp=eval_cp,
            pv=pv,
        )
