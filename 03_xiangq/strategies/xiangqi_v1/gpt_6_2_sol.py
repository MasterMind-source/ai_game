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

_MATE = 31000
_MATE_THRESHOLD = 30000
_INF = 32000
_MAX_PLY = 64
_Q_FLOOR = -8
_DRAW_PLIES = 120

_EXACT = 0
_LOWER = 1
_UPPER = 2
_TT_MASK = (1 << 16) - 1
_U64_MASK = (1 << 64) - 1

_MG_VALUE = (0, 0, 131, 131, 435, 976, 456, 94)
_EG_VALUE = (0, 0, 120, 123, 460, 1001, 435, 110)
_PHASE_BY_KIND = (0, 0, 0, 0, 4, 8, 4, 1)
_ORDER_VALUE = (0, 10000, 130, 130, 445, 980, 450, 105)
_MAX_PHASE = 74

_ROW = tuple(sq // 9 for sq in range(90))
_COL = tuple(sq % 9 for sq in range(90))
_CAPTURE_VALUE = tuple(_ORDER_VALUE[abs(piece)] for piece in range(-7, 8))
_PHASE = tuple(_PHASE_BY_KIND[abs(piece)] for piece in range(-7, 8))


class _SearchTimeout(Exception):
    pass


def _piece_square_tables() -> tuple[
    tuple[tuple[int, ...], ...], tuple[tuple[int, ...], ...]
]:
    mg_tables = []
    eg_tables = []
    for piece in range(-7, 8):
        mg_row = []
        eg_row = []
        kind = abs(piece)
        sign = RED if piece > 0 else BLACK
        for sq in range(90):
            rank = 9 - _ROW[sq] if sign == RED else _ROW[sq]
            file_distance = abs(_COL[sq] - 4)
            center = 4 - file_distance
            mg = _MG_VALUE[kind]
            eg = _EG_VALUE[kind]
            if kind == R_KING:
                mg += 4 * center - 12 * rank
                eg += 3 * center - 2 * rank
            elif kind == R_ADVISOR:
                mg += 7 if rank == 1 else 0
                eg += 4 if rank == 1 else 0
            elif kind == R_ELEPHANT:
                mg += 3 * center - 2 * rank
                eg += 2 * center
            elif kind == R_HORSE:
                mg += 9 * center + 5 * min(rank, 6) - 9 * abs(rank - 5)
                eg += 8 * center - 7 * abs(rank - 5)
                if file_distance == 4:
                    mg -= 12
                    eg -= 10
            elif kind == R_ROOK:
                mg += 3 * center + 5 * min(rank, 7) - 12 * (rank == 0)
                eg += 4 * center + 4 * min(rank, 8)
            elif kind == R_CANNON:
                mg += 5 * center - 7 * abs(rank - 3)
                eg += 4 * center - 4 * abs(rank - 4)
            elif kind == R_PAWN:
                if rank < 5:
                    mg += 11 * (rank - 3) + 3 * center
                    eg += 12 * (rank - 3) + 4 * center
                else:
                    advancement = (34, 51, 69, 76, 39)[rank - 5]
                    mg += advancement + 8 * center
                    eg += advancement + 11 * center + (17 if rank in (7, 8) else 0)
            mg_row.append(sign * mg)
            eg_row.append(sign * eg)
        mg_tables.append(tuple(mg_row))
        eg_tables.append(tuple(eg_row))
    return tuple(mg_tables), tuple(eg_tables)


_MG, _EG = _piece_square_tables()


def _pack_score(score: int, ply: int) -> int:
    if score >= _MATE_THRESHOLD:
        return score + ply
    if score <= -_MATE_THRESHOLD:
        return score - ply
    return score


def _unpack_score(score: int, ply: int) -> int:
    if score >= _MATE_THRESHOLD:
        return score - ply
    if score <= -_MATE_THRESHOLD:
        return score + ply
    return score


def _has_legal(
    board: StandardBoard,
    side: int,
    moves: list[int] | None = None,
    quiet_only: bool = False,
) -> bool:
    if moves is None:
        moves = board.generate_pseudo_legal_moves()
    squares = board.squares
    for move in moves:
        if quiet_only and squares[(move >> 7) & 127] != EMPTY:
            continue
        token = board.make_move(move)
        try:
            if not board.is_in_check(side):
                return True
        finally:
            board.undo_move(token)
    return False


def _attacks(squares: list[int], src: int, dst: int) -> bool:
    piece = squares[src]
    if piece == EMPTY or src == dst:
        return False
    side = RED if piece > 0 else BLACK
    kind = abs(piece)
    dr = _ROW[dst] - _ROW[src]
    dc = _COL[dst] - _COL[src]
    ar = abs(dr)
    ac = abs(dc)

    if kind == R_ROOK or kind == R_CANNON or (
        kind == R_KING and dc == 0 and squares[dst] == -piece
    ):
        if dr and dc:
            return False
        if dc:
            step = 1 if dc > 0 else -1
        else:
            step = 9 if dr > 0 else -9
        required = int(kind == R_CANNON)
        screens = 0
        for sq in range(src + step, dst, step):
            if squares[sq] != EMPTY:
                screens += 1
                if screens > required:
                    return False
        return screens == required

    if kind == R_HORSE:
        if ar == 2 and ac == 1:
            return squares[src + (9 if dr > 0 else -9)] == EMPTY
        if ar == 1 and ac == 2:
            return squares[src + (1 if dc > 0 else -1)] == EMPTY
        return False

    if kind == R_ELEPHANT:
        on_own_bank = _ROW[dst] >= 5 if side == RED else _ROW[dst] <= 4
        return ar == 2 and ac == 2 and on_own_bank and squares[(src + dst) // 2] == EMPTY

    if kind == R_PAWN:
        crossed = _ROW[src] <= 4 if side == RED else _ROW[src] >= 5
        return (dr == -side and dc == 0) or (crossed and dr == 0 and ac == 1)

    in_palace = 3 <= _COL[dst] <= 5 and (
        _ROW[dst] >= 7 if side == RED else _ROW[dst] <= 2
    )
    if kind == R_KING:
        return in_palace and ar + ac == 1
    return in_palace and ar == 1 and ac == 1


def _checked(squares: list[int], side: int) -> bool:
    king = squares.index(side)
    for src, piece in enumerate(squares):
        if piece * side < 0 and _attacks(squares, src, king):
            return True
    return False


def _chased_targets(
    squares: list[int], identities: list[int], src: int, side: int
) -> set[int]:
    attacker = squares[src]
    targets = set()
    if abs(attacker) not in (R_ROOK, R_CANNON, R_HORSE):
        return targets

    for dst, victim in enumerate(squares):
        if victim * side >= 0 or abs(victim) not in (R_ROOK, R_CANNON, R_HORSE):
            continue
        if not _attacks(squares, src, dst) or _attacks(squares, dst, src):
            continue

        squares[src] = EMPTY
        squares[dst] = attacker
        try:
            if not _checked(squares, side):
                for guard, piece in enumerate(squares):
                    if piece * side < 0 and _attacks(squares, guard, dst):
                        break
                else:
                    targets.add(identities[dst])
        finally:
            squares[dst] = victim
            squares[src] = attacker
    return targets


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._tt: dict[int, tuple[int, int, int, int, int, int, int]] = {}
        self._history = [[0] * (1 << 14), [0] * (1 << 14)]
        self._killers = [[0, 0] for _ in range(_MAX_PLY)]
        self._counts: dict[int, int] = {}
        self._hash_path: list[int] = []
        self._move_path: list[int] = []
        self._recent_quiet: tuple[int, ...] = ()
        self._root_moves: tuple[int, ...] = ()
        self._root_check = False
        self._root_hint = 0
        self._root_best_move = 0
        self._root_best_score = -_INF
        self._stop = 0.0
        self._nodes = 0

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._tt.clear()
        self._history = [[0] * (1 << 14), [0] * (1 << 14)]
        self._killers = [[0, 0] for _ in range(_MAX_PLY)]
        self._counts.clear()
        self._hash_path.clear()
        self._move_path.clear()
        self._recent_quiet = ()
        self._root_moves = ()
        self._root_hint = 0

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        start = time.monotonic()
        moves = observation.legal_moves
        chosen = moves[0]
        if len(moves) == 1:
            return DecisionResult(move=chosen)

        soft_seconds = max(0.0, observation.time_budget_ms * 0.001)
        hard_seconds = max(0.0, observation.hard_timeout_ms * 0.001)
        end = min(deadline_monotonic, start + soft_seconds, start + hard_seconds)
        reserve = min(0.008, max(0.001, (end - start) * 0.10))
        self._stop = end - reserve
        if start >= self._stop:
            return DecisionResult(move=chosen)

        board = board_from_observation(observation)
        self._nodes = 0
        self._root_moves = moves
        self._root_check = observation.in_check
        self._counts = position_count_map(observation)
        key = board.zobrist_hash
        self._counts[key] = max(1, self._counts.get(key, 0))
        quiet_count = min(observation.no_capture_plies, len(observation.recent_moves))
        self._recent_quiet = observation.recent_moves[-quiet_count:] if quiet_count else ()
        self._hash_path = [key]
        self._move_path = []
        self._killers = [[0, 0] for _ in range(_MAX_PLY)]

        # 置换表分数绑定到无吃子段历史。局面相同但历史不同的条目仍可用于排序。
        context = 0
        if board.no_capture_plies:
            context = hash(
                (observation.position_counts, self._recent_quiet, board.no_capture_plies)
            ) & _U64_MASK

        mg = eg = phase = 0
        for sq, piece in enumerate(board.squares):
            if piece != EMPTY:
                index = piece + 7
                mg += _MG[index][sq]
                eg += _EG[index][sq]
                phase += _PHASE[index]

        depth_done = 0
        score = None
        self._root_hint = 0
        for depth in range(1, 33):
            if time.monotonic() >= self._stop:
                break
            self._root_best_move = 0
            self._root_best_score = -_INF
            try:
                self._search(board, depth, -_INF, _INF, 0, mg, eg, phase, context)
            except _SearchTimeout:
                if depth_done == 0 and self._root_best_move:
                    chosen = self._root_best_move
                break
            if not self._root_best_move:
                break
            chosen = self._root_best_move
            score = self._root_best_score
            depth_done = depth
            self._root_hint = chosen
            if score >= _MATE_THRESHOLD:
                break

        return DecisionResult(
            move=chosen,
            search_depth=depth_done,
            nodes_searched=self._nodes,
            eval_cp=None if score is None else score * observation.side_to_move,
        )

    def _is_third_occurrence(self, key: int, ply: int, quiet: int) -> bool:
        count = self._counts.get(key, 0) if quiet >= ply else 0
        first = max(1, ply - quiet)
        for ancestor in range(ply - 2, first - 1, -2):
            if self._hash_path[ancestor] == key:
                count += 1
                if count >= 2:
                    return True
        return count >= 2

    def _repeat_score(self, board: StandardBoard, side: int) -> int:
        # 快照仅保留最近走法和局面计数。两个循环均可重建时才确认单方长将。
        # 长捉采用单一目标和几何保护估计。历史缺失时按可见证据避让。
        line = [*self._recent_quiet, *self._move_path]
        available = min(board.no_capture_plies, len(line))
        if available < 4:
            return 0

        original = board.squares
        squares = original.copy()
        identities = list(range(90))
        all_checks = [True, True]
        chase: list[set[int] | None] = [None, None]
        first_cycle = (0, 0)
        cycles = 0
        mover = -side

        for distance in range(1, available + 1):
            if distance & 7 == 0 and time.monotonic() >= self._stop:
                raise _SearchTimeout
            move = line[-distance]
            src, dst = move & 127, (move >> 7) & 127
            piece = squares[dst]
            if piece * mover <= 0 or squares[src] != EMPTY:
                break

            index = int(mover == RED)
            checks = _checked(squares, -mover)
            all_checks[index] = all_checks[index] and checks
            targets = chase[index]
            if targets is None or targets:
                new_targets = set() if checks else _chased_targets(
                    squares, identities, dst, mover
                )
                if targets is None:
                    chase[index] = new_targets
                else:
                    targets.intersection_update(new_targets)

            squares[src] = piece
            squares[dst] = EMPTY
            identities[src] = identities[dst]
            identities[dst] = -1
            mover = -mover
            if distance & 1 or squares != original:
                continue

            severity = 0
            offender = 0
            if all_checks[0] != all_checks[1]:
                offender = BLACK if all_checks[0] else RED
                severity = 26000
            elif not all_checks[0] and bool(chase[0]) != bool(chase[1]):
                offender = BLACK if chase[0] else RED
                severity = 1400

            cycles += 1
            if cycles == 1:
                first_cycle = offender, severity
            else:
                return -side * offender * severity

        offender, severity = first_cycle
        return -side * offender * min(severity, 850)

    def _search(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        ply: int,
        mg: int,
        eg: int,
        phase: int,
        context: int,
        known_check: bool | None = None,
    ) -> int:
        self._nodes += 1
        if self._nodes & 7 == 0 and time.monotonic() >= self._stop:
            raise _SearchTimeout

        root = ply == 0
        side = board.side_to_move
        key = board.zobrist_hash
        quiet = board.no_capture_plies
        main = depth > 0
        if not root:
            repeated = quiet >= 4 and self._is_third_occurrence(key, ply, quiet)
            if repeated or quiet >= _DRAW_PLIES or phase == 0:
                if not _has_legal(board, side):
                    return -_MATE + ply
                if phase == 0:
                    return 0
                if repeated:
                    return self._repeat_score(board, side)
                return 0

        if root:
            in_check = self._root_check
        elif known_check is None:
            in_check = board.is_in_check(side)
        else:
            in_check = known_check

        tapered = min(phase, _MAX_PHASE)
        static = side * ((mg * tapered + eg * (_MAX_PHASE - tapered)) // _MAX_PHASE)
        static += 9
        if ply >= _MAX_PLY or (depth <= _Q_FLOOR and not in_check):
            if not _has_legal(board, side):
                return -_MATE + ply
            return static - (60 if in_check else 0)

        alpha_before = alpha
        hint = self._root_hint if root else 0
        slot = key & _TT_MASK
        tt = self._tt
        if main:
            entry = tt.get(slot)
            if entry is not None and entry[0] == key:
                if not hint:
                    hint = entry[6]
                if (
                    not root
                    and entry[1] == context
                    and entry[2] == quiet
                    and entry[3] >= depth
                ):
                    flag = entry[4]
                    value = _unpack_score(entry[5], ply)
                    if flag == _EXACT or (flag == _LOWER and value >= beta):
                        return value
                    if flag == _UPPER and value <= alpha:
                        return value

        squares = board.squares
        pseudo = list(self._root_moves) if root else board.generate_pseudo_legal_moves()
        capture_only = not main and not in_check
        best = -_INF
        best_move = 0
        if capture_only:
            if static >= beta:
                if _has_legal(board, side, pseudo):
                    return static
                return -_MATE + ply
            best = static
            alpha = max(alpha, static)
            moves = [move for move in pseudo if squares[(move >> 7) & 127] != EMPTY]
        else:
            moves = pseudo

        history = self._history[int(side == RED)]
        killer_one, killer_two = self._killers[ply]
        if capture_only:
            def capture_order(move: int) -> int:
                victim = squares[(move >> 7) & 127] + 7
                attacker = squares[move & 127] + 7
                return 16 * _CAPTURE_VALUE[victim] - _CAPTURE_VALUE[attacker]

            moves.sort(key=capture_order, reverse=True)
        else:
            def move_order(move: int) -> int:
                if move == hint:
                    return 1000000
                dst = (move >> 7) & 127
                victim = squares[dst]
                src = move & 127
                piece = squares[src] + 7
                if victim:
                    return 50000 + 16 * _CAPTURE_VALUE[victim + 7] - _CAPTURE_VALUE[piece]
                if move == killer_one:
                    return 30000
                if move == killer_two:
                    return 29000
                return history[move] + side * (_MG[piece][dst] - _MG[piece][src])

            moves.sort(key=move_order, reverse=True)

        next_ply = ply + 1
        next_depth = depth - 1
        searched = 0
        rejected_quiets = []
        for move in moves:
            if root and time.monotonic() >= self._stop:
                raise _SearchTimeout
            src, dst = move & 127, (move >> 7) & 127
            piece = squares[src] + 7
            captured = squares[dst] + 7
            quiet_move = captured == 7
            token = board.make_move(move)
            try:
                if not root and board.is_in_check(side):
                    continue

                child_mg = mg + _MG[piece][dst] - _MG[piece][src] - _MG[captured][dst]
                child_eg = eg + _EG[piece][dst] - _EG[piece][src] - _EG[captured][dst]
                child_phase = phase - _PHASE[captured]
                child_context = 0
                if next_depth > 0 and quiet_move:
                    child_context = ((context * 1099511628211) ^ key ^ move) & _U64_MASK

                child_check = None
                reduction = 0
                if (
                    depth >= 3
                    and not root
                    and searched >= (8 if beta - alpha > 1 else 5)
                    and quiet_move
                    and not in_check
                    and move != hint
                    and move != killer_one
                    and move != killer_two
                    and history[move] < 2800
                    and phase > 12
                    and abs(alpha) < _MATE_THRESHOLD
                ):
                    child_check = board.is_in_check(-side)
                    if not child_check:
                        reduction = 1

                self._hash_path.append(board.zobrist_hash)
                self._move_path.append(move)
                try:
                    if searched == 0 or not main:
                        value = -self._search(
                            board, next_depth, -beta, -alpha, next_ply,
                            child_mg, child_eg, child_phase, child_context, child_check,
                        )
                    else:
                        value = -self._search(
                            board, next_depth - reduction, -alpha - 1, -alpha, next_ply,
                            child_mg, child_eg, child_phase, child_context, child_check,
                        )
                        if reduction and value > alpha:
                            value = -self._search(
                                board, next_depth, -alpha - 1, -alpha, next_ply,
                                child_mg, child_eg, child_phase, child_context, child_check,
                            )
                        if alpha < value < beta:
                            value = -self._search(
                                board, next_depth, -beta, -alpha, next_ply,
                                child_mg, child_eg, child_phase, child_context, child_check,
                            )
                finally:
                    self._move_path.pop()
                    self._hash_path.pop()
            finally:
                board.undo_move(token)

            searched += 1
            if value > best:
                best = value
                best_move = move
                if root:
                    self._root_best_move = move
                    self._root_best_score = value
            if value > alpha:
                alpha = value
            if alpha >= beta:
                if main and quiet_move:
                    if move != killer_one:
                        self._killers[ply] = [move, killer_one]
                    bonus = min(512, 24 * depth * depth)
                    old = history[move]
                    history[move] = old + bonus - (old * bonus // 8192)
                    penalty = bonus // 2
                    for failed in rejected_quiets:
                        old = history[failed]
                        history[failed] = old - penalty - (old * penalty // 8192)
                break
            if main and quiet_move:
                rejected_quiets.append(move)

        if searched == 0:
            if capture_only and _has_legal(board, side, pseudo, quiet_only=True):
                return best
            return -_MATE + ply

        if main:
            flag = _EXACT
            if best <= alpha_before:
                flag = _UPPER
            elif best >= beta:
                flag = _LOWER
            tt[slot] = (key, context, quiet, depth, flag, _pack_score(best, ply), best_move)
        return best
