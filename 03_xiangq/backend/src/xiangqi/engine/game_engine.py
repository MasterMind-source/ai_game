"""Core asynchronous GameEngine orchestrating two PlayerControllers, Pace, Undo, and Replay."""
from __future__ import annotations

import asyncio
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from xiangqi.analytics.replay import ReplayRecorder
from xiangqi.core.adjudication import AdjudicationResult, ReasonCode, StepEvidence
from xiangqi.core.board import StandardBoard
from xiangqi.core.constants import (
    BLACK,
    RED,
    move_from_sq,
    move_to_sq,
    move_to_ucci,
)
from xiangqi.core.notation import move_to_chinese
from xiangqi.core.pace import PaceController
from xiangqi.players.base import DecisionResult, FairObservation, PlayerController
from xiangqi.players.scripted.baselines import evaluate_board_cp
from xiangqi.rules.assembler import AssembledRuleSet

EventCallback = Callable[[str, int, dict[str, Any]], Awaitable[None]]


def _side_name(side: int) -> str:
    return "RED" if side == RED else "BLACK"


def _p99(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(len(ordered) * 0.99))
    return round(ordered[idx], 2)


@dataclass(slots=True)
class SideTelemetry:
    move_times_ms: list[float] = field(default_factory=list)
    timeouts: int = 0
    fallbacks: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_time_ms(self) -> float:
        return round(sum(self.move_times_ms), 2)

    @property
    def avg_ms(self) -> float:
        if not self.move_times_ms:
            return 0.0
        return round(sum(self.move_times_ms) / len(self.move_times_ms), 2)

    def to_settlement_dict(self) -> dict[str, Any]:
        return {
            "avg_ms": self.avg_ms,
            "p99_ms": _p99(self.move_times_ms),
            "timeouts": self.timeouts,
            "fallbacks": self.fallbacks,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


@dataclass(slots=True)
class _UndoFrame:
    fen: str
    captured_by_red: list[int]
    captured_by_black: list[int]
    eval_cp: int
    evidence_len: int
    moves_len: int


class GameEngine:
    def __init__(
        self,
        *,
        session_id: str,
        mode: str,
        rule_set: AssembledRuleSet,
        red_controller: PlayerController,
        black_controller: PlayerController,
        pace: PaceController | None = None,
        seed: int | None = None,
        allow_cheats: bool = False,
        record_replay: bool = True,
        on_event: EventCallback | None = None,
    ) -> None:
        self.session_id = session_id
        self.mode = mode
        self.rule_set = rule_set
        self.controllers: dict[int, PlayerController] = {
            RED: red_controller,
            BLACK: black_controller,
        }
        self.pace = pace or PaceController(mode="slow", delay_ms=600, paused=False)
        self.seed = seed
        self.allow_cheats = allow_cheats
        self.cheated = False
        self.on_event = on_event

        self.board = StandardBoard.from_fen(rule_set.initial_fen)
        self.status: str = "waiting"
        self.seq: int = 0
        self.ply: int = 0
        self.eval_cp: int = evaluate_board_cp(self.board)
        self.captured_by_red: list[int] = []
        self.captured_by_black: list[int] = []
        self.moves_history: list[dict[str, Any]] = []
        self.chat_messages: list[dict[str, Any]] = []
        self.evidence: list[StepEvidence] = [
            StepEvidence(
                zobrist_hash=self.board.zobrist_hash,
                side=-self.board.side_to_move,
                side_to_move_after=self.board.side_to_move,
            )
        ]
        self._undo_stack: list[_UndoFrame] = []
        self.telemetry: dict[int, SideTelemetry] = {RED: SideTelemetry(), BLACK: SideTelemetry()}
        self.settlement: dict[str, Any] | None = None
        self._stop_requested = False

        self.replay_id: str | None = f"session_{session_id}_{uuid.uuid4().hex[:6]}" if record_replay else None
        self.recorder: ReplayRecorder | None = (
            ReplayRecorder(
                self.replay_id,
                seed=seed,
                rule_id=rule_set.rule_id,
                config_hash=rule_set.config_hash,
                resolved_options=rule_set.options.model_dump(),
                initial_fen=rule_set.initial_fen,
                red_meta=red_controller.seat.model_dump(),
                black_meta=black_controller.seat.model_dump(),
            )
            if self.replay_id
            else None
        )

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        self.seq += 1
        if self.recorder is not None:
            self.recorder.record_event(self.seq, event_type, payload)
        if self.on_event is not None:
            await self.on_event(event_type, self.seq, payload)

    def _position_counts_since_capture(self) -> tuple[tuple[int, int], ...]:
        counts: Counter[int] = Counter()
        for ev in reversed(self.evidence):
            counts[ev.zobrist_hash] += 1
            if ev.is_capture:
                break
        return tuple(sorted(counts.items()))

    def build_fair_observation(self, side: int) -> FairObservation:
        legal = tuple(self.board.generate_legal_moves())
        ctrl = self.controllers[side]
        budget = float(ctrl.seat.move_time_budget_ms or self.rule_set.options.move_time_budget_ms)
        hard = float(max(self.rule_set.options.hard_timeout_ms, int(budget * 3.0)))
        recent_moves = tuple(
            int(m["move_int"]) for m in self.moves_history[-16:] if "move_int" in m
        )
        return FairObservation(
            schema_version="1.0",
            game_id=self.session_id,
            rule_id=self.rule_set.rule_id,
            ply=self.ply,
            side_to_move=side,
            fen=self.board.to_fen(),
            squares=tuple(self.board.squares),
            legal_moves=legal,
            no_capture_plies=self.board.no_capture_plies,
            in_check=self.board.is_in_check(side),
            position_counts=self._position_counts_since_capture(),
            recent_moves=recent_moves,
            time_budget_ms=budget,
            hard_timeout_ms=hard,
        )

    def seat_runtime_dict(self, side: int) -> dict[str, Any]:
        ctrl = self.controllers[side]
        tel = self.telemetry[side]
        data = ctrl.seat.model_dump()
        data.update(
            {
                "total_time_ms": tel.total_time_ms,
                "avg_ms": tel.avg_ms,
                "timeouts": tel.timeouts,
                "fallbacks": tel.fallbacks,
            }
        )
        return data

    def snapshot(self) -> dict[str, Any]:
        legal = (
            [move_to_ucci(m) for m in self.board.generate_legal_moves()]
            if self.status != "finished"
            else []
        )
        last = self.moves_history[-1] if self.moves_history else None
        last_move = (
            {
                "ucci": last["ucci"],
                "chinese": last["chinese"],
                "from_sq": last["from_sq"],
                "to_sq": last["to_sq"],
                "captured": last["captured"],
            }
            if last
            else None
        )
        return {
            "schema_version": "1.0",
            "session_id": self.session_id,
            "status": self.status,
            "mode": self.mode,
            "rule_id": self.rule_set.rule_id,
            "resolved_options": self.rule_set.options.model_dump(),
            "allow_cheats": self.allow_cheats,
            "cheated": self.cheated,
            "seq": self.seq,
            "ply": self.ply,
            "fen": self.board.to_fen(),
            "squares": list(self.board.squares),
            "side_to_move": _side_name(self.board.side_to_move),
            "in_check": self.board.is_in_check(self.board.side_to_move),
            "no_capture_plies": self.board.no_capture_plies,
            "legal_moves_ucci": legal,
            "last_move": last_move,
            "captured_by_red": list(self.captured_by_red),
            "captured_by_black": list(self.captured_by_black),
            "eval_cp": self.eval_cp,
            "red": self.seat_runtime_dict(RED),
            "black": self.seat_runtime_dict(BLACK),
            "pace": self.pace.snapshot(),
            "moves_history": [
                {k: v for k, v in rec.items() if k != "move_int"} for rec in self.moves_history
            ],
            "chat_messages": list(self.chat_messages),
            "settlement": self.settlement,
        }

    async def mark_cheat_used(self, action: str, details: dict[str, Any] | None = None) -> None:
        self.cheated = True
        await self._emit(
            "cheat_event",
            {"action": action, "ply": self.ply, "details": details or {}},
        )

    async def resign(self, side: int) -> dict[str, Any]:
        if self.status == "finished":
            return self.snapshot()
        adj = self.rule_set.adjudicator.adjudicate(
            self.board, self.evidence, ply=self.ply, resignation=side
        )
        await self._finalize(adj)
        return self.snapshot()

    def undo(self, steps: int = 2) -> bool:
        if not self.rule_set.options.allow_undo or self.status == "finished":
            return False
        actual = min(max(1, steps), len(self._undo_stack))
        if actual == 0:
            return False
        frame = self._undo_stack[-actual]
        self._undo_stack = self._undo_stack[:-actual]
        self.board = StandardBoard.from_fen(frame.fen)
        self.captured_by_red = list(frame.captured_by_red)
        self.captured_by_black = list(frame.captured_by_black)
        self.eval_cp = frame.eval_cp
        self.evidence = self.evidence[: frame.evidence_len]
        self.moves_history = self.moves_history[: frame.moves_len]
        self.ply = len(self.moves_history)
        return True

    def stop(self) -> None:
        self._stop_requested = True
        self.pace.resume()
        for ctrl in self.controllers.values():
            ctrl.close()

    async def _finalize(self, adj: AdjudicationResult) -> None:
        self.status = "finished"
        winner_str = (
            "RED" if adj.winner == RED else "BLACK" if adj.winner == BLACK else "DRAW"
        )
        self.settlement = {
            "winner": winner_str,
            "reason_code": adj.reason_code.value if adj.reason_code else ReasonCode.AGREED_DRAW.value,
            "reason_text": adj.reason_text or "对局结束",
            "total_plies": self.ply,
            "cheated": self.cheated,
            "replay_id": self.replay_id,
            "red_stats": self.telemetry[RED].to_settlement_dict(),
            "black_stats": self.telemetry[BLACK].to_settlement_dict(),
        }
        await self._emit("game_finished", {"settlement": self.settlement})

    async def run(self) -> dict[str, Any]:
        """Run the game loop until termination or cancellation."""
        if self.status == "finished":
            return self.settlement or {}

        self.status = "paused" if self.pace.paused else "running"
        for side, ctrl in self.controllers.items():
            ctrl.reset_game(
                self.session_id,
                (self.seed * 31 + (0 if side == RED else 1)) if self.seed is not None else None,
            )

        # Check immediate terminal position (e.g., custom FEN already checkmated)
        init_adj = self.rule_set.adjudicator.adjudicate(self.board, self.evidence, ply=self.ply)
        if init_adj.terminal:
            await self._finalize(init_adj)
            return self.settlement or {}

        while not self._stop_requested and self.status != "finished":
            side = self.board.side_to_move
            ctrl = self.controllers[side]

            if ctrl.seat.kind != "human":
                await self.pace.wait_tick()
                if self._stop_requested or self.status == "finished":
                    break

            obs = self.build_fair_observation(side)
            if not obs.legal_moves:
                adj = self.rule_set.adjudicator.adjudicate(self.board, self.evidence, ply=self.ply)
                await self._finalize(adj)
                break

            if ctrl.seat.kind != "human":
                await self._emit(
                    "thinking_started",
                    {"side": _side_name(side), "name": ctrl.seat.name},
                )

            try:
                decision: DecisionResult = await ctrl.decide(obs)
            except asyncio.CancelledError:
                raise
            except Exception:
                adj = self.rule_set.adjudicator.adjudicate(
                    self.board, self.evidence, ply=self.ply, strategy_error=True
                )
                await self._finalize(adj)
                break

            if self._stop_requested or self.status == "finished":
                break

            # Enforce 4th-layer chat gate on scripted_ai
            if ctrl.seat.kind == "scripted_ai":
                decision.utterance = None

            tel = self.telemetry[side]
            tel.move_times_ms.append(decision.elapsed_ms)
            if decision.timed_out_soft or decision.timed_out_hard:
                tel.timeouts += 1
            if decision.used_fallback:
                tel.fallbacks += 1

            # Hard timeout in arena/fast mode triggers loss if configured
            if decision.timed_out_hard and self.pace.mode == "fast":
                adj = self.rule_set.adjudicator.adjudicate(
                    self.board, self.evidence, ply=self.ply, timeout=True
                )
                await self._finalize(adj)
                break

            # Host double-checks move legality
            if decision.move not in obs.legal_moves:
                adj = self.rule_set.adjudicator.adjudicate(
                    self.board, self.evidence, ply=self.ply, illegal=True
                )
                await self._finalize(adj)
                break

            # Save undo snapshot before mutating board
            self._undo_stack.append(
                _UndoFrame(
                    fen=self.board.to_fen(),
                    captured_by_red=list(self.captured_by_red),
                    captured_by_black=list(self.captured_by_black),
                    eval_cp=self.eval_cp,
                    evidence_len=len(self.evidence),
                    moves_len=len(self.moves_history),
                )
            )

            chinese = move_to_chinese(self.board, decision.move)
            ucci = move_to_ucci(decision.move)
            from_sq = move_from_sq(decision.move)
            to_sq = move_to_sq(decision.move)
            captured = self.board.squares[to_sq]

            self.board.make_move(decision.move)
            self.ply += 1
            if captured != 0:
                if side == RED:
                    self.captured_by_red.append(captured)
                else:
                    self.captured_by_black.append(captured)

            in_check_after = self.board.is_in_check(self.board.side_to_move)
            self.eval_cp = (
                decision.eval_cp
                if decision.eval_cp is not None
                else evaluate_board_cp(self.board)
            )

            attacked_targets = (
                ()
                if in_check_after
                else self.board.unprotected_attacked_targets(side)
            )
            self.evidence.append(
                StepEvidence(
                    zobrist_hash=self.board.zobrist_hash,
                    side=side,
                    side_to_move_after=self.board.side_to_move,
                    move=decision.move,
                    is_capture=captured != 0,
                    is_check=in_check_after,
                    attacked_unprotected_targets=attacked_targets,
                )
            )

            move_record = {
                "ply": self.ply,
                "side": _side_name(side),
                "ucci": ucci,
                "chinese": chinese,
                "from_sq": from_sq,
                "to_sq": to_sq,
                "captured": captured,
                "in_check": in_check_after,
                "elapsed_ms": round(decision.elapsed_ms, 2),
                "eval_cp": self.eval_cp,
                "fen_after": self.board.to_fen(),
                "search_depth": decision.search_depth,
                "nodes_searched": decision.nodes_searched,
                "pv": decision.pv,
                "used_fallback": decision.used_fallback,
                "timed_out_soft": decision.timed_out_soft,
                "move_int": decision.move,
            }
            self.moves_history.append(move_record)

            public_record = {k: v for k, v in move_record.items() if k != "move_int"}
            next_legal = [move_to_ucci(m) for m in self.board.generate_legal_moves()]

            await self._emit(
                "move_applied",
                {
                    "move_record": public_record,
                    "fen": self.board.to_fen(),
                    "squares": list(self.board.squares),
                    "side_to_move": _side_name(self.board.side_to_move),
                    "in_check": in_check_after,
                    "no_capture_plies": self.board.no_capture_plies,
                    "legal_moves_ucci": next_legal,
                    "eval_cp": self.eval_cp,
                    "captured_by_red": list(self.captured_by_red),
                    "captured_by_black": list(self.captured_by_black),
                    "red": self.seat_runtime_dict(RED),
                    "black": self.seat_runtime_dict(BLACK),
                },
            )

            if decision.utterance and ctrl.seat.kind == "realtime_llm" and ctrl.seat.chat_enabled:
                chat_payload = {
                    "side": _side_name(side),
                    "name": ctrl.seat.name,
                    "text": decision.utterance,
                    "ply": self.ply,
                    "ts_ms": int(time.time() * 1000),
                }
                self.chat_messages.append(chat_payload)
                await self._emit("chat_message", chat_payload)

            adj = self.rule_set.adjudicator.adjudicate(self.board, self.evidence, ply=self.ply)
            if adj.terminal:
                await self._finalize(adj)
                break

        return self.settlement or {}
