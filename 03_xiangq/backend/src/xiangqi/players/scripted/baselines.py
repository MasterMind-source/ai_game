"""Three-tier built-in baseline strategies (Random / Greedy-1 / AlphaBeta-D3) and local advisor."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass

from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import RED, move_to_sq, move_to_ucci
from xiangqi.core.notation import move_to_chinese
from xiangqi.players.base import (
    BaseXiangqiStrategy,
    DecisionResult,
    FairObservation,
    StrategyInitConfig,
)
from xiangqi.players.scripted.toolkit import board_from_observation

# Classic Xiangqi centipawn piece values (used ONLY inside baselines, never in core/)
PIECE_VALUES: dict[int, int] = {
    1: 10000,  # King
    2: 120,    # Advisor
    3: 120,    # Elephant
    4: 450,    # Horse
    5: 900,    # Rook
    6: 480,    # Cannon
    7: 100,    # Pawn (un-crossed)
}


def evaluate_board_cp(board: StandardBoard) -> int:
    """Fast static evaluation in centipawns from RED's perspective."""
    score = 0
    for sq_idx, piece in enumerate(board.squares):
        if piece == 0:
            continue
        sign = 1 if piece > 0 else -1
        kind = piece if piece > 0 else -piece
        val = PIECE_VALUES[kind]
        r = sq_idx // 9
        c = sq_idx % 9
        # Normalize row so 0 = own bottom rank, 9 = opponent bottom rank
        own_r = (9 - r) if sign == RED else r
        center_dist = abs(c - 4)

        if kind == 7:  # Pawn bonus after crossing river + central advancement
            if own_r >= 5:
                val += 95 + (own_r - 5) * 20 - center_dist * 8
        elif kind == 4:  # Horse central activity
            val += (4 - center_dist) * 8 + min(own_r, 7) * 5
        elif kind == 5:  # Rook activity & open rank
            val += (4 - center_dist) * 4 + (15 if own_r >= 4 else 0)
        elif kind == 6:  # Cannon central file & river patrol
            val += (4 - center_dist) * 6 + (12 if own_r in (2, 4, 7) else 0)
        elif kind in (2, 3):  # Advisor/Elephant palace cohesion
            val += (4 - center_dist) * 4

        score += sign * val
    return score


def _mvv_lva_key(board: StandardBoard, move: int) -> int:
    captured = board.squares[move_to_sq(move)]
    if captured == 0:
        return 0
    return PIECE_VALUES[abs(captured)] * 10 - PIECE_VALUES[abs(board.squares[move & 0x7F])] // 10


class RandomBaselineStrategy(BaseXiangqiStrategy):
    strategy_id = "baseline_random"
    display_name = "随机合法标尺"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._rng = random.Random(config.seed)

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._rng = random.Random(seed if seed is not None else self.config.seed)

    def choose_move(
        self, observation: FairObservation, deadline_monotonic: float
    ) -> DecisionResult:
        chosen = self._rng.choice(observation.legal_moves)
        return DecisionResult(move=chosen, search_depth=0, nodes_searched=len(observation.legal_moves))


class GreedyBaselineStrategy(BaseXiangqiStrategy):
    strategy_id = "baseline_greedy"
    display_name = "子力贪心标尺"

    def __init__(self, config: StrategyInitConfig) -> None:
        super().__init__(config)
        self._rng = random.Random(config.seed)

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._rng = random.Random(seed if seed is not None else self.config.seed)

    def choose_move(
        self, observation: FairObservation, deadline_monotonic: float
    ) -> DecisionResult:
        board = board_from_observation(observation)
        sign = 1 if observation.side_to_move == RED else -1
        best_score = -10**9
        best_moves: list[int] = []
        for move in observation.legal_moves:
            tok = board.make_move(move)
            sc = sign * evaluate_board_cp(board)
            if board.is_in_check(board.side_to_move):
                sc += 25
            board.undo_move(tok)
            if sc > best_score:
                best_score = sc
                best_moves = [move]
            elif sc == best_score:
                best_moves.append(move)
        chosen = self._rng.choice(best_moves)
        return DecisionResult(
            move=chosen,
            search_depth=1,
            nodes_searched=len(observation.legal_moves),
            eval_cp=best_score * sign,
        )


class _SearchTimeout(Exception):
    pass


class AlphaBetaD3BaselineStrategy(BaseXiangqiStrategy):
    """Iterative-deepening Alpha-Beta (up to depth 3) with MVV-LVA and strict deadline control."""

    strategy_id = "baseline_ab_d3"
    display_name = "AlphaBeta-D3 标尺"

    def __init__(self, config: StrategyInitConfig, max_depth: int = 3) -> None:
        super().__init__(config)
        self.max_depth = max_depth
        self._rng = random.Random(config.seed)
        self._nodes = 0
        self._deadline = 0.0

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        super().reset_game(game_id, seed)
        self._rng = random.Random(seed if seed is not None else self.config.seed)

    def _negamax(
        self,
        board: StandardBoard,
        depth: int,
        alpha: int,
        beta: int,
        color: int,
        ply: int,
    ) -> int:
        self._nodes += 1
        if (self._nodes & 255) == 0 and time.monotonic() >= self._deadline:
            raise _SearchTimeout

        if depth == 0:
            return color * evaluate_board_cp(board)

        moves = board.generate_legal_moves()
        if not moves:
            # Checkmate or Stalemate — both are LOSS in Xiangqi!
            return -9500 + ply

        moves.sort(key=lambda m: _mvv_lva_key(board, m), reverse=True)
        best = -10**9
        for move in moves:
            tok = board.make_move(move)
            val = -self._negamax(board, depth - 1, -beta, -alpha, -color, ply + 1)
            board.undo_move(tok)
            if val > best:
                best = val
            if val > alpha:
                alpha = val
                if alpha >= beta:
                    break
        return best

    def choose_move(
        self, observation: FairObservation, deadline_monotonic: float
    ) -> DecisionResult:
        board = board_from_observation(observation)
        color = 1 if observation.side_to_move == RED else -1
        # Keep a small safety buffer before the deadline
        now = time.monotonic()
        self._deadline = max(now + 0.005, deadline_monotonic - 0.008)
        self._nodes = 0

        legal = list(observation.legal_moves)
        if len(legal) == 1:
            return DecisionResult(move=legal[0], search_depth=1, nodes_searched=1, eval_cp=evaluate_board_cp(board))

        legal.sort(key=lambda m: _mvv_lva_key(board, m), reverse=True)
        best_move = legal[0]
        best_score = -10**9
        completed_depth = 0

        for depth in range(1, self.max_depth + 1):
            try:
                iter_best_move = legal[0]
                iter_best_score = -10**9
                alpha = -10**9
                beta = 10**9
                for move in legal:
                    tok = board.make_move(move)
                    val = -self._negamax(board, depth - 1, -beta, -alpha, -color, 1)
                    board.undo_move(tok)
                    if val > iter_best_score:
                        iter_best_score = val
                        iter_best_move = move
                    if val > alpha:
                        alpha = val
                best_move = iter_best_move
                best_score = iter_best_score
                completed_depth = depth
                # Move PV move to front for next iteration
                legal.remove(best_move)
                legal.insert(0, best_move)
            except _SearchTimeout:
                break

        return DecisionResult(
            move=best_move,
            search_depth=completed_depth or 1,
            nodes_searched=self._nodes,
            eval_cp=best_score * color if completed_depth > 0 else evaluate_board_cp(board),
            pv=[move_to_ucci(best_move)],
        )


@dataclass(slots=True)
class AdvisorCandidate:
    ucci: str
    chinese: str
    eval_cp: int
    pv: list[str]


def analyze_position(
    board: StandardBoard,
    *,
    depth: int = 2,
    top_k: int = 3,
    budget_ms: float = 220.0,
) -> dict[str, object]:
    """Run local Alpha-Beta analysis to produce Top-K candidate moves for the advisor UI."""
    legal = board.generate_legal_moves()
    if not legal:
        return {
            "engine": "local_algo",
            "best_ucci": "",
            "best_chinese": "",
            "eval_cp": evaluate_board_cp(board),
            "pv": [],
            "candidates": [],
            "analysis_text": "当前局面已无合法着法。",
        }

    color = 1 if board.side_to_move == RED else -1
    strat = AlphaBetaD3BaselineStrategy(
        StrategyInitConfig(side=board.side_to_move, strategy_id="local_advisor", seed=0),
        max_depth=max(1, min(3, depth)),
    )
    strat._deadline = time.monotonic() + max(0.05, budget_ms / 1000.0)
    strat._nodes = 0

    scored: list[tuple[int, int]] = []
    search_d = max(1, min(2, depth - 1))
    legal.sort(key=lambda m: _mvv_lva_key(board, m), reverse=True)
    for mv in legal:
        tok = board.make_move(mv)
        try:
            val = -strat._negamax(board, search_d, -10**9, 10**9, -color, 1)
        except _SearchTimeout:
            val = color * evaluate_board_cp(board)
        board.undo_move(tok)
        scored.append((val, mv))

    scored.sort(key=lambda item: item[0], reverse=True)
    candidates: list[dict[str, object]] = []
    for val, mv in scored[:top_k]:
        ucci = move_to_ucci(mv)
        candidates.append(
            {
                "ucci": ucci,
                "chinese": move_to_chinese(board, mv),
                "eval_cp": val * color,
                "pv": [ucci],
            }
        )

    top = candidates[0]
    return {
        "engine": "local_algo",
        "best_ucci": top["ucci"],
        "best_chinese": top["chinese"],
        "eval_cp": top["eval_cp"],
        "pv": top["pv"],
        "candidates": candidates,
        "analysis_text": f"本地算法推荐 {top['chinese']}（{top['ucci']}），评估 {top['eval_cp']} cp。",
    }
