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
    is_crossed_river,
    position_count_map,
)

MATE = 30000
INF = 100000
DRAW = 0
MAX_Q_PLY = 12
TT_EXACT = 1
TT_LOWER = 2
TT_UPPER = 3

BASE_VALUE = (0, 10000, 210, 210, 400, 900, 450, 100)


class Strategy(BaseXiangqiStrategy):
    strategy_id = "xiangqi_custom"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self.tt: dict[int, tuple[int, int, int, int, int]] = {}
        self.history: list[int] = []
        self.killers: list[list[int]] = []
        self.reset_caches()

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self.reset_caches()

    def reset_caches(self) -> None:
        self.tt.clear()
        self.history = [0] * 8100
        self.killers = [[-1, -1] for _ in range(64)]
        self.nodes = 0
        self.stop = False
        self.deadline = 0.0
        self.board: StandardBoard | None = None
        self.position_counts: dict[int, int] = {}

    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        legal_moves = observation.legal_moves
        if not legal_moves:
            raise RuntimeError("No legal move")

        self.board = board_from_observation(observation)
        self.position_counts = position_count_map(observation)
        self.deadline = deadline_monotonic - 0.012
        self.nodes = 0
        self.stop = False

        best_move = legal_moves[0]
        best_score = 0
        completed_depth = 0

        for depth in range(1, 64):
            if time.monotonic() >= self.deadline:
                break

            score, move = self.search(depth, 0, -INF, INF)

            if self.stop:
                break

            if move is not None:
                best_move = move
                best_score = score
                completed_depth = depth

            if abs(score) > MATE - 1000:
                break

        red_score = best_score * observation.side_to_move
        return DecisionResult(
            move=best_move,
            search_depth=completed_depth,
            nodes_searched=self.nodes,
            eval_cp=red_score,
        )

    def time_to_stop(self) -> bool:
        if self.stop:
            return True
        self.nodes += 1
        if (self.nodes & 2047) == 0 and time.monotonic() >= self.deadline:
            self.stop = True
        return self.stop

    def enter_position(self) -> bool:
        board = self.board
        assert board is not None
        h = board.zobrist_hash
        count = self.position_counts.get(h, 0) + 1
        self.position_counts[h] = count
        if count >= 3 or board.no_capture_plies >= 120:
            return True
        return False

    def leave_position(self) -> None:
        board = self.board
        assert board is not None
        h = board.zobrist_hash
        count = self.position_counts.get(h, 0)
        if count <= 1:
            self.position_counts.pop(h, None)
        else:
            self.position_counts[h] = count - 1

    def static_eval(self) -> int:
        board = self.board
        assert board is not None
        squares = board.squares

        red_score = 0
        black_score = 0
        red_attackers = 0
        black_attackers = 0

        for sq, piece in enumerate(squares):
            if piece == EMPTY:
                continue

            kind = abs(piece)
            r = sq // 9
            c = sq - r * 9

            if kind == R_KING:
                value = 10000
                bonus = 0
                if c == 4:
                    bonus += 15
                if piece == RED:
                    if r == 9:
                        bonus += 10
                    red_score += value + bonus
                else:
                    if r == 0:
                        bonus += 10
                    black_score += value + bonus
                continue

            value = BASE_VALUE[kind]
            bonus = 0

            if piece == RED:
                advance = 9 - r
                center = 3 - abs(c - 4)

                if kind == R_PAWN:
                    if is_crossed_river(sq, RED):
                        bonus = 120 + (advance - 5) * 12 + center * 6
                    else:
                        bonus = max(0, advance - 3) * 8
                elif kind == R_HORSE:
                    bonus = center * 12 + advance * 5
                elif kind == R_ROOK:
                    bonus = center * 4 + advance * 6
                    if r <= 2:
                        bonus += 20
                elif kind == R_CANNON:
                    bonus = center * 18 + min(advance, 6) * 3
                elif kind == R_ADVISOR:
                    bonus = 12 if c == 4 else 4
                elif kind == R_ELEPHANT:
                    bonus = 6 if r in (7, 9) else 0

                red_score += value + bonus
                if kind in (R_ROOK, R_HORSE, R_CANNON, R_PAWN):
                    red_attackers += 1
            else:
                advance = r
                center = 3 - abs(c - 4)

                if kind == B_PAWN:
                    if is_crossed_river(sq, BLACK):
                        bonus = 120 + (advance - 5) * 12 + center * 6
                    else:
                        bonus = max(0, advance - 3) * 8
                elif kind == B_HORSE:
                    bonus = center * 12 + advance * 5
                elif kind == B_ROOK:
                    bonus = center * 4 + advance * 6
                    if r >= 7:
                        bonus += 20
                elif kind == B_CANNON:
                    bonus = center * 18 + min(advance, 6) * 3
                elif kind == B_ADVISOR:
                    bonus = 12 if c == 4 else 4
                elif kind == B_ELEPHANT:
                    bonus = 6 if r in (0, 2) else 0

                black_score += value + bonus
                if kind in (B_ROOK, B_HORSE, B_CANNON, B_PAWN):
                    black_attackers += 1

        if red_attackers == 0 and black_attackers == 0:
            return 0

        side = board.side_to_move
        score = red_score - black_score
        return score * side + 8

    def move_score(self, move: int, tt_move: int, ply: int) -> int:
        board = self.board
        assert board is not None

        if move == tt_move:
            return 1_000_000

        frm = move_from_sq(move)
        to = move_to_sq(move)
        captured = board.squares[to]

        if captured != EMPTY:
            attacker = abs(board.squares[frm])
            victim = abs(captured)
            return 100_000 + BASE_VALUE[victim] * 16 - BASE_VALUE[attacker]

        if ply < 64:
            if move == self.killers[ply][0]:
                return 90_000
            if move == self.killers[ply][1]:
                return 80_000

        return self.history[frm * 90 + to]

    def store_tt(
        self,
        depth: int,
        score: int,
        flag: int,
        move: int,
        ply: int,
    ) -> None:
        board = self.board
        assert board is not None
        if len(self.tt) >= 120000:
            return
        self.tt[board.zobrist_hash] = (depth, score, flag, move, ply)

    def search(
        self,
        depth: int,
        ply: int,
        alpha: int,
        beta: int,
    ) -> tuple[int, int | None]:
        if self.time_to_stop():
            return 0, None

        board = self.board
        assert board is not None

        if ply > 0 and self.enter_position():
            self.leave_position()
            return DRAW, None

        if ply > 0:
            material_draw = self.static_eval()
            if material_draw == 0:
                self.leave_position()
                return DRAW, None
        else:
            material_draw = 0

        in_check = board.is_in_check(board.side_to_move)
        if in_check and depth > 0:
            depth += 1

        if depth <= 0:
            score = self.quiescence(MAX_Q_PLY, alpha, beta)
            if ply > 0:
                self.leave_position()
            return score, None

        tt_entry = self.tt.get(board.zobrist_hash)
        tt_move = -1
        if tt_entry is not None:
            td, ts, tflag, tm, tply = tt_entry
            if tm >= 0:
                tt_move = tm
            if td >= depth:
                if abs(ts) > MATE - 1000:
                    ts += tply - ply
                if tflag == TT_EXACT:
                    if ply > 0:
                        self.leave_position()
                    return ts, tm
                if tflag == TT_LOWER and ts >= beta:
                    if ply > 0:
                        self.leave_position()
                    return ts, tm
                if tflag == TT_UPPER and ts <= alpha:
                    if ply > 0:
                        self.leave_position()
                    return ts, tm

        moves = board.generate_legal_moves()
        if not moves:
            score = -MATE + ply
            if ply > 0:
                self.leave_position()
            return score, None

        moves.sort(key=lambda m: self.move_score(m, tt_move, ply), reverse=True)

        original_alpha = alpha
        best_score = -INF
        best_move = moves[0]
        first_killer = self.killers[ply][0] if ply < 64 else -1
        second_killer = self.killers[ply][1] if ply < 64 else -1

        for index, move in enumerate(moves):
            frm = move_from_sq(move)
            to = move_to_sq(move)
            quiet = board.squares[to] == EMPTY

            token = board.make_move(move)

            if index == 0:
                score, _ = self.search(depth - 1, ply + 1, -beta, -alpha)
            else:
                reduction = 0
                if (
                    depth >= 3
                    and index >= 4
                    and quiet
                    and not in_check
                    and move != first_killer
                    and move != second_killer
                ):
                    reduction = 1

                score, _ = self.search(
                    depth - 1 - reduction,
                    ply + 1,
                    -alpha - 1,
                    -alpha,
                )

                if reduction and score > alpha and not self.stop:
                    board.undo_move(token)
                    self.leave_position()
                    token = board.make_move(move)
                    score, _ = self.search(depth - 1, ply + 1, -alpha - 1, -alpha)

                if score > alpha and score < beta and not self.stop:
                    board.undo_move(token)
                    self.leave_position()
                    token = board.make_move(move)
                    score, _ = self.search(depth - 1, ply + 1, -beta, -alpha)

            board.undo_move(token)
            self.leave_position()

            if self.stop:
                return 0, None

            if score > best_score:
                best_score = score
                best_move = move

            if score > alpha:
                alpha = score
                if quiet and ply < 64:
                    self.history[frm * 90 + to] += depth * depth
                    if move != first_killer:
                        self.killers[ply][1] = first_killer
                        self.killers[ply][0] = move

            if alpha >= beta:
                break

        if best_score <= original_alpha:
            flag = TT_UPPER
        elif best_score >= beta:
            flag = TT_LOWER
        else:
            flag = TT_EXACT

        self.store_tt(depth, best_score, flag, best_move, ply)

        return best_score, best_move

    def quiescence(
        self,
        depth: int,
        alpha: int,
        beta: int,
    ) -> int:
        if self.time_to_stop():
            return 0

        board = self.board
        assert board is not None

        if self.enter_position():
            self.leave_position()
            return DRAW

        in_check = board.is_in_check(board.side_to_move)

        if not in_check:
            stand_pat = self.static_eval()
            if stand_pat >= beta:
                self.leave_position()
                return stand_pat
            if stand_pat > alpha:
                alpha = stand_pat

        if depth <= 0:
            score = self.static_eval()
            self.leave_position()
            return score

        if in_check:
            moves = board.generate_legal_moves()
            if not moves:
                self.leave_position()
                return -MATE + MAX_Q_PLY - depth
        else:
            moves = board.generate_capture_moves()

        if moves:
            moves.sort(
                key=lambda m: BASE_VALUE[abs(board.squares[move_to_sq(m)])],
                reverse=True,
            )

        best_score = -INF

        for move in moves:
            token = board.make_move(move)
            score = -self.quiescence(depth - 1, -beta, -alpha)
            board.undo_move(token)
            self.leave_position()

            if self.stop:
                return 0

            if score > best_score:
                best_score = score
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break

        if not moves:
            if in_check:
                score = -MATE + MAX_Q_PLY - depth
            else:
                score = self.static_eval()
        elif best_score == -INF:
            score = self.static_eval()
        else:
            score = best_score

        return score
