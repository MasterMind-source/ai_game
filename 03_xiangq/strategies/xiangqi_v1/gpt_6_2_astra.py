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


_MATE = 30000
_INF = 32000
_VALUE = (0, 12000, 210, 215, 425, 920, 460, 96)


class _TimeUp(Exception):
    pass


def _piece_tables(endgame: bool):
    tables = [[0] * 90 for _ in range(15)]
    for side in (RED, BLACK):
        for sq in range(90):
            row, col = divmod(sq, 9)
            advance = 9 - row if side == RED else row
            center = 4 - abs(col - 4)
            values = (
                0,
                _VALUE[1] + 6 * (col == 4) - 12 * advance,
                _VALUE[2] + 7 * (center == 4),
                _VALUE[3] + 10 * (center == 4),
                _VALUE[4] + 7 * center + 4 * min(advance, 8 - advance)
                - 20 * (advance == 0) + 23 * endgame,
                _VALUE[5] + 3 * center + 3 * min(advance, 7)
                + 12 * (advance in (7, 8)) - 20 * (advance == 0 and center == 0),
                _VALUE[6] + 3 * center + 7 * (advance in (2, 7))
                - 23 * endgame,
                _VALUE[7] + 4 * min(advance, 4)
                + (47 + 9 * center + 7 * (advance in (6, 7, 8))) * (advance >= 5)
                - 39 * (advance == 9),
            )
            for kind in range(1, 8):
                tables[side * kind][sq] = side * values[kind]
    return tables


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tables = (_piece_tables(False), _piece_tables(True))
        self.hints = {}

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.hints = {}

    def _clock(self):
        if time.monotonic() >= self.stop:
            raise _TimeUp

    def _order(self, moves, ply, hint):
        squares = self.board.squares
        pst = self.pst
        side = self.board.side_to_move
        killer = self.killers[ply]
        history = self.history

        def priority(move):
            if move == hint:
                return 1000000
            src, dst = move & 127, move >> 7
            piece, victim = squares[src], squares[dst]
            gain = side * (pst[piece][dst] - pst[piece][src])
            if victim:
                return 50000 + 16 * _VALUE[abs(victim)] - _VALUE[abs(piece)] + gain
            return gain + history.get((side, move), 0) + 4000 * (move == killer)

        moves.sort(key=priority, reverse=True)

    def _has_move(self, moves):
        legal = self.board.is_legal_move
        return any(legal(move) for move in moves)

    def _repeat_score(self, key, ply, checked):
        # 完整搜索路径上的循环可核对每一方是否连续将军。
        side = self.board.side_to_move
        for start in range(ply - 2, -1, -2):
            if self.path[start] == key:
                opponent_checks = all(self.checks[i] for i in range(start + 2, ply + 1, 2))
                own_checks = all(self.checks[i] for i in range(start + 1, ply, 2))
                if opponent_checks != own_checks:
                    return (_MATE - 200 - ply) * (1 if opponent_checks else -1)
                break
        # 观测摘要缺少完整将捉历史。对主动回到历史重复点的着法保守估分。
        if side != self.root_side:
            return 500 if checked else 125
        return 0

    def _child(self, move, depth, alpha, beta, ply, score, attackers, counts):
        board = self.board
        src, dst = move & 127, move >> 7
        piece, victim = board.squares[src], board.squares[dst]
        table = self.pst[piece]
        updated = score + table[dst] - table[src] - self.pst[victim][dst]
        token = board.make_move(move)
        try:
            return -self._search(
                depth, -beta, -alpha, ply + 1, updated,
                attackers - (abs(victim) >= 4), {} if victim else counts,
            )
        finally:
            board.undo_move(token)

    def _search(self, depth, alpha, beta, ply, score, attackers, counts):
        self.nodes += 1
        self._clock()
        board = self.board
        key = board.zobrist_hash
        side = board.side_to_move
        checked = board.is_in_check(side)
        self.path[ply] = key
        self.checks[ply] = checked
        previous = counts.get(key, 0)
        if previous >= 2 or board.no_capture_plies >= 120 or not attackers:
            if not self._has_move(board.generate_pseudo_legal_moves()):
                return -_MATE + ply
            if previous >= 2:
                return self._repeat_score(key, ply, checked)
            return 0

        counts[key] = previous + 1
        try:
            return self._expand(depth, alpha, beta, ply, score, attackers, counts, checked)
        finally:
            if previous:
                counts[key] = previous
            else:
                del counts[key]

    def _expand(self, depth, alpha, beta, ply, score, attackers, counts, checked):
        board = self.board
        side = board.side_to_move
        key = board.zobrist_hash
        stand = score * side + 7
        best = -_INF
        moves = board.generate_pseudo_legal_moves()
        if ply >= 48 or depth <= -7:
            return stand if self._has_move(moves) else -_MATE + ply

        if depth <= 0 and not checked:
            if not self._has_move(moves):
                return -_MATE + ply
            if stand >= beta:
                return stand
            best = stand
            alpha = max(alpha, stand)
            squares = board.squares
            moves = [m for m in moves if squares[m >> 7]]

        self._order(moves, ply, self.hints.get(key, -1))
        best_move = -1
        for move in moves:
            if not board.is_legal_move(move):
                continue
            value = self._child(move, depth - 1, alpha, beta, ply, score, attackers, counts)
            if value > best:
                best, best_move = value, move
                if value > alpha:
                    alpha = value
                    if alpha >= beta:
                        if depth > 0 and not board.squares[move >> 7]:
                            self.killers[ply] = move
                            entry = (side, move)
                            self.history[entry] = min(2000, self.history.get(entry, 0) + depth * depth)
                        break

        if best == -_INF:
            return -_MATE + ply
        if depth > 0 and best_move >= 0 and len(self.hints) < 60000:
            self.hints[key] = best_move
        return best

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        start = time.monotonic()
        legal = observation.legal_moves
        limit = min(deadline_monotonic, start + observation.time_budget_ms * 0.001)
        self.stop = limit - 0.008
        if len(legal) == 1 or start >= self.stop:
            return DecisionResult(move=legal[0])

        board = board_from_observation(observation)
        self.board = board
        self.root_side = board.side_to_move
        squares = board.squares
        heavy = sum(4 <= abs(piece) <= 6 for piece in squares)
        attackers = heavy + sum(abs(piece) == 7 for piece in squares)
        self.pst = self.tables[heavy <= 5]
        score = sum(self.pst[piece][sq] for sq, piece in enumerate(squares))
        counts = position_count_map(observation)
        key = board.zobrist_hash
        counts[key] = max(1, counts.get(key, 0))
        self.path = [0] * 50
        self.path[0] = key
        self.checks = [False] * 50
        self.checks[0] = observation.in_check
        self.nodes = 0
        self.killers = [-1] * 50
        self.history = {}
        if len(self.hints) >= 60000:
            self.hints = {}
        moves = list(legal)
        self._order(moves, 0, self.hints.get(key, -1))
        chosen = moves[0]
        completed = 0
        result_score = None

        try:
            # 根节点先筛一着杀，也让将军着优先参与首轮搜索。
            forcing = []
            quiet = []
            for move in moves:
                self._clock()
                token = board.make_move(move)
                try:
                    checked = board.is_in_check(board.side_to_move)
                    if checked or heavy <= 5:
                        if not self._has_move(board.generate_pseudo_legal_moves()):
                            return DecisionResult(
                                move=move, search_depth=1, nodes_searched=self.nodes + 1,
                                eval_cp=self.root_side * (_MATE - 1),
                            )
                    (forcing if checked else quiet).append(move)
                finally:
                    board.undo_move(token)
            moves = forcing + quiet
            for depth in range(1, 33):
                best = -_INF
                ranked = []
                for move in moves:
                    self._clock()
                    value = self._child(move, depth - 1, best, _INF, 0, score, attackers, counts)
                    ranked.append((value, move))
                    if value > best:
                        best = value
                        chosen = move
                        result_score = value * self.root_side
                    if best >= _MATE - 1:
                        break
                completed = depth
                self.hints[key] = chosen
                if abs(best) >= _MATE - 50:
                    break
                ranked.sort(key=lambda item: item[0], reverse=True)
                moves = [move for _, move in ranked]
        except _TimeUp:
            pass
        return DecisionResult(
            move=chosen,
            search_depth=completed,
            nodes_searched=self.nodes,
            eval_cp=result_score,
        )