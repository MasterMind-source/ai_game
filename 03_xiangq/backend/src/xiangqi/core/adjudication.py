"""Deterministic Xiangqi game adjudication with 13-level ReasonCode priority."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum

from .board import StandardBoard
from .constants import (
    B_CANNON,
    B_HORSE,
    B_PAWN,
    B_ROOK,
    R_CANNON,
    R_HORSE,
    R_PAWN,
    R_ROOK,
)


class ReasonCode(StrEnum):
    ILLEGAL_MOVE_LOSS = "ILLEGAL_MOVE_LOSS"
    TIMEOUT_LOSS = "TIMEOUT_LOSS"
    STRATEGY_ERROR_LOSS = "STRATEGY_ERROR_LOSS"
    RESIGNATION = "RESIGNATION"
    CHECKMATE = "CHECKMATE"
    STALEMATE_LOSS = "STALEMATE_LOSS"
    PERPETUAL_CHECK_LOSS = "PERPETUAL_CHECK_LOSS"
    PERPETUAL_CHASE_LOSS = "PERPETUAL_CHASE_LOSS"
    NATURAL_LIMIT_DRAW = "NATURAL_LIMIT_DRAW"
    INSUFFICIENT_MATERIAL_DRAW = "INSUFFICIENT_MATERIAL_DRAW"
    REPETITION_DRAW = "REPETITION_DRAW"
    MAX_PLIES_DRAW = "MAX_PLIES_DRAW"
    AGREED_DRAW = "AGREED_DRAW"


REASON_DESCRIPTIONS: dict[ReasonCode, str] = {
    ReasonCode.ILLEGAL_MOVE_LOSS: "非法走法判负",
    ReasonCode.TIMEOUT_LOSS: "超时判负",
    ReasonCode.STRATEGY_ERROR_LOSS: "策略异常判负",
    ReasonCode.RESIGNATION: "主动认输",
    ReasonCode.CHECKMATE: "绝杀将死",
    ReasonCode.STALEMATE_LOSS: "无子可动困毙判负",
    ReasonCode.PERPETUAL_CHECK_LOSS: "单方长将判负",
    ReasonCode.PERPETUAL_CHASE_LOSS: "单方长捉无根子判负",
    ReasonCode.NATURAL_LIMIT_DRAW: "自然限着无吃子和棋",
    ReasonCode.INSUFFICIENT_MATERIAL_DRAW: "双方无进攻子力死和",
    ReasonCode.REPETITION_DRAW: "三次重复局面不变作和",
    ReasonCode.MAX_PLIES_DRAW: "达到单局最大步限和棋",
    ReasonCode.AGREED_DRAW: "双方协议和棋",
}


@dataclass(frozen=True, slots=True)
class StepEvidence:
    """Per-ply behavioral evidence recorded after a move is applied."""

    zobrist_hash: int
    side: int  # The side that JUST moved
    side_to_move_after: int  # The side to move in the resulting position
    move: int | None = None
    is_capture: bool = False
    is_check: bool = False
    attacked_unprotected_targets: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class AdjudicationResult:
    reason_code: ReasonCode | None
    winner: int | None = None  # RED (+1), BLACK (-1), or None for draw / non-terminal
    terminal: bool = False
    reason_text: str = ""
    evidence: tuple[StepEvidence, ...] = ()

    @property
    def reason(self) -> ReasonCode | None:
        return self.reason_code


@dataclass(slots=True)
class Adjudicator:
    repetition_limit: int = 3
    natural_limit_plies: int = 120
    max_plies: int = 300
    stalemate_is_loss: bool = True
    enable_perpetual_check_loss: bool = True
    enable_perpetual_chase_loss: bool = True
    insufficient_material_draw: bool = True

    def adjudicate(
        self,
        board: StandardBoard,
        history: Iterable[StepEvidence] | None = None,
        *,
        ply: int | None = None,
        illegal: bool = False,
        timeout: bool = False,
        strategy_error: bool = False,
        resignation: int | None = None,
        agreed_draw: bool = False,
    ) -> AdjudicationResult:
        evidence = tuple(history or ())

        # Priority 1-4: Protocol / Administrative endings
        if illegal:
            return self._loss(ReasonCode.ILLEGAL_MOVE_LOSS, -board.side_to_move, evidence)
        if timeout:
            return self._loss(ReasonCode.TIMEOUT_LOSS, -board.side_to_move, evidence)
        if strategy_error:
            return self._loss(ReasonCode.STRATEGY_ERROR_LOSS, -board.side_to_move, evidence)
        if resignation is not None:
            return self._loss(ReasonCode.RESIGNATION, -resignation, evidence)

        # Priority 5-6: Checkmate & Stalemate (Xiangqi stalemate = loss for side with no legal moves)
        if not board.generate_legal_moves():
            if board.is_in_check(board.side_to_move):
                return self._loss(ReasonCode.CHECKMATE, -board.side_to_move, evidence)
            if self.stalemate_is_loss:
                return self._loss(ReasonCode.STALEMATE_LOSS, -board.side_to_move, evidence)
            return self._draw(ReasonCode.AGREED_DRAW, evidence)

        # Priority 7-8 & 11: Repetition + Perpetual Check / Perpetual Chase
        rep_indices = [
            idx
            for idx, item in enumerate(evidence)
            if item.zobrist_hash == board.zobrist_hash
            and item.side_to_move_after == board.side_to_move
        ]
        # Note: history includes the position after the latest move (if recorded)
        if len(rep_indices) >= self.repetition_limit:
            cycle_start = rep_indices[-self.repetition_limit]
            cycle = evidence[cycle_start + 1 : rep_indices[-1] + 1]
            if self.enable_perpetual_check_loss:
                violator = self._detect_perpetual_check_violator(cycle)
                if violator is not None:
                    return self._loss(ReasonCode.PERPETUAL_CHECK_LOSS, -violator, evidence)
            if self.enable_perpetual_chase_loss:
                violator = self._detect_perpetual_chase_violator(cycle)
                if violator is not None:
                    return self._loss(ReasonCode.PERPETUAL_CHASE_LOSS, -violator, evidence)
            return self._draw(ReasonCode.REPETITION_DRAW, evidence)

        # Priority 9: Natural no-capture limit
        if board.no_capture_plies >= self.natural_limit_plies:
            return self._draw(ReasonCode.NATURAL_LIMIT_DRAW, evidence)

        # Priority 10: Insufficient attacking material
        if self.insufficient_material_draw and self._insufficient_material(board):
            return self._draw(ReasonCode.INSUFFICIENT_MATERIAL_DRAW, evidence)

        # Priority 12: Hard ply cap
        if ply is not None and ply >= self.max_plies:
            return self._draw(ReasonCode.MAX_PLIES_DRAW, evidence)

        # Priority 13: Agreed draw
        if agreed_draw:
            return self._draw(ReasonCode.AGREED_DRAW, evidence)

        return AdjudicationResult(None, None, False, "", evidence)

    @staticmethod
    def _detect_perpetual_check_violator(cycle: Sequence[StepEvidence]) -> int | None:
        """Return violator side (+1/-1) if strictly one side checked on every one of its moves in cycle."""
        if not cycle:
            return None
        by_side: dict[int, list[StepEvidence]] = {1: [], -1: []}
        for step in cycle:
            if step.side in by_side:
                by_side[step.side].append(step)
        red_all_check = bool(by_side[1]) and all(s.is_check for s in by_side[1])
        black_all_check = bool(by_side[-1]) and all(s.is_check for s in by_side[-1])
        if red_all_check and not black_all_check:
            return 1
        if black_all_check and not red_all_check:
            return -1
        return None

    @staticmethod
    def _detect_perpetual_chase_violator(cycle: Sequence[StepEvidence]) -> int | None:
        """Rule-table perpetual chase: strictly one side continuously attacks unprotected major piece(s).

        Complex/ambiguous cases fall back to None (REPETITION_DRAW) rather than false-positive loss.
        """
        if not cycle:
            return None
        by_side: dict[int, list[StepEvidence]] = {1: [], -1: []}
        for step in cycle:
            if step.side in by_side:
                by_side[step.side].append(step)
        red_chase = bool(by_side[1]) and all(
            (not s.is_check) and bool(s.attacked_unprotected_targets) for s in by_side[1]
        )
        black_chase = bool(by_side[-1]) and all(
            (not s.is_check) and bool(s.attacked_unprotected_targets) for s in by_side[-1]
        )
        if red_chase and not black_chase:
            return 1
        if black_chase and not red_chase:
            return -1
        return None

    @staticmethod
    def _insufficient_material(board: StandardBoard) -> bool:
        attacking = {R_ROOK, R_CANNON, R_HORSE, R_PAWN, B_ROOK, B_CANNON, B_HORSE, B_PAWN}
        return not any(piece in attacking for piece in board.squares)

    @staticmethod
    def _loss(
        code: ReasonCode, winner: int, evidence: tuple[StepEvidence, ...]
    ) -> AdjudicationResult:
        return AdjudicationResult(code, winner, True, REASON_DESCRIPTIONS[code], evidence)

    @staticmethod
    def _draw(code: ReasonCode, evidence: tuple[StepEvidence, ...]) -> AdjudicationResult:
        return AdjudicationResult(code, None, True, REASON_DESCRIPTIONS[code], evidence)
