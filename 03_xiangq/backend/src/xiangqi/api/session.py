"""SessionManager orchestrating active GameEngines, WebSocket fan-out, and async advisor calls."""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from xiangqi.core.board import ucci_to_move
from xiangqi.core.constants import BLACK, RED
from xiangqi.core.pace import PaceController
from xiangqi.engine.game_engine import GameEngine
from xiangqi.players.base import PlayerController, SeatConfig
from xiangqi.players.human import HumanController
from xiangqi.players.scripted.baselines import analyze_position
from xiangqi.players.scripted.registry import default_strategy_registry
from xiangqi.rules.assembler import RuleAssembler

from .schemas import CreateSessionRequest


class ApiDomainError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}


@dataclass
class ManagedSession:
    session_id: str
    engine: GameEngine
    human_controllers: dict[int, HumanController] = field(default_factory=dict)
    clients: set[WebSocket] = field(default_factory=set)
    run_task: asyncio.Task[Any] | None = None

    async def broadcast(self, event_type: str, seq: int, payload: dict[str, Any]) -> None:
        frame = {
            "schema_version": "1.0",
            "seq": seq,
            "ts_ms": int(time.time() * 1000),
            "type": event_type,
            "payload": payload,
        }
        dead: list[WebSocket] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(frame)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


class SessionManager:
    def __init__(self, assembler: RuleAssembler | None = None) -> None:
        self.assembler = assembler or RuleAssembler()
        self.sessions: dict[str, ManagedSession] = {}

    def _build_controller(
        self,
        seat: SeatConfig,
        seed: int | None,
        humans: dict[int, HumanController],
    ) -> PlayerController:
        if seat.kind == "scripted_ai" and seat.chat_enabled:
            raise ApiDomainError(
                "CHAT_FORBIDDEN_FOR_SCRIPTED",
                "scripted_ai 严禁开启棋桌发言",
                status_code=400,
            )
        side_int = RED if seat.side == "RED" else BLACK
        if seat.kind == "human":
            ctrl = HumanController(seat)
            humans[side_int] = ctrl
            return ctrl
        if seat.kind == "realtime_llm":
            # Phase 3 will plug in RealtimeLLMController; fallback safely to baseline_ab_d3 in MVP
            fallback_seat = seat.model_copy(
                update={
                    "kind": "scripted_ai",
                    "strategy_id": seat.strategy_id or "baseline_ab_d3",
                    "chat_enabled": False,
                }
            )
            return default_strategy_registry.create_controller(fallback_seat, seed=seed)
        try:
            return default_strategy_registry.create_controller(seat, seed=seed)
        except KeyError as exc:
            raise ApiDomainError(
                "STRATEGY_NOT_FOUND",
                str(exc),
                status_code=404,
            ) from exc

    def create_session(self, req: CreateSessionRequest) -> ManagedSession:
        try:
            rule_set = self.assembler.validate_and_assemble(
                req.rule_id,
                overrides=req.rule_overrides,
                initial_fen_override=req.initial_fen,
            )
        except KeyError as exc:
            raise ApiDomainError("INVALID_RULE_CONFIG", str(exc), status_code=400) from exc
        except ValueError as exc:
            msg = str(exc)
            code = "INVALID_FEN" if "FEN" in msg.upper() else "INVALID_RULE_CONFIG"
            raise ApiDomainError(code, msg, status_code=400) from exc

        session_id = f"sess_{uuid.uuid4().hex[:10]}"
        humans: dict[int, HumanController] = {}
        red_ctrl = self._build_controller(req.red, req.seed, humans)
        black_ctrl = self._build_controller(req.black, req.seed, humans)

        pace = PaceController(
            mode=req.pace.mode,
            delay_ms=req.pace.delay_ms,
            paused=req.pace.paused,
        )

        managed_ref: list[ManagedSession] = []

        async def _on_event(ev_type: str, seq: int, payload: dict[str, Any]) -> None:
            if managed_ref:
                await managed_ref[0].broadcast(ev_type, seq, payload)

        engine = GameEngine(
            session_id=session_id,
            mode=req.mode,
            rule_set=rule_set,
            red_controller=red_ctrl,
            black_controller=black_ctrl,
            pace=pace,
            seed=req.seed,
            allow_cheats=req.allow_cheats,
            record_replay=True,
            on_event=_on_event,
        )
        managed = ManagedSession(
            session_id=session_id,
            engine=engine,
            human_controllers=humans,
        )
        managed_ref.append(managed)
        self.sessions[session_id] = managed
        return managed

    def get_session(self, session_id: str) -> ManagedSession:
        sess = self.sessions.get(session_id)
        if sess is None:
            raise ApiDomainError("SESSION_NOT_FOUND", f"会话不存在: {session_id}", status_code=404)
        return sess

    def list_sessions(self) -> list[dict[str, Any]]:
        return [
            {
                "session_id": s.session_id,
                "status": s.engine.status,
                "mode": s.engine.mode,
                "rule_id": s.engine.rule_set.rule_id,
                "ply": s.engine.ply,
                "red_name": s.engine.controllers[RED].seat.name,
                "black_name": s.engine.controllers[BLACK].seat.name,
            }
            for s in self.sessions.values()
        ]

    async def start_session(self, session_id: str) -> str:
        sess = self.get_session(session_id)
        if sess.engine.status == "finished":
            return "finished"
        if sess.run_task is None or sess.run_task.done():
            sess.run_task = asyncio.create_task(sess.engine.run())
        return "running"

    async def delete_session(self, session_id: str) -> bool:
        sess = self.sessions.pop(session_id, None)
        if sess is None:
            return False
        sess.engine.stop()
        if sess.run_task is not None and not sess.run_task.done():
            sess.run_task.cancel()
        for ws in list(sess.clients):
            try:
                await ws.close()
            except Exception:
                pass
        sess.clients.clear()
        return True

    async def submit_human_move(
        self, session_id: str, ucci: str, client_action_id: str | None = None
    ) -> dict[str, Any]:
        sess = self.get_session(session_id)
        if sess.engine.status == "finished":
            raise ApiDomainError("GAME_ALREADY_FINISHED", "对局已结束", status_code=409)
        side = sess.engine.board.side_to_move
        human = sess.human_controllers.get(side)
        if human is None:
            raise ApiDomainError("NOT_YOUR_TURN", "当前轮到 AI 行棋", status_code=409)
        try:
            mv = ucci_to_move(ucci)
        except ValueError as exc:
            raise ApiDomainError("ILLEGAL_MOVE", f"无效走法坐标: {ucci}", status_code=400) from exc
        if not sess.engine.board.is_legal_move(mv):
            raise ApiDomainError("ILLEGAL_MOVE", f"走法 {ucci} 在当前局面不合法", status_code=400)
        accepted = human.submit_ucci(ucci, client_action_id)
        if not accepted:
            raise ApiDomainError("DUPLICATE_ACTION", "重复提交的走法指令", status_code=409)
        # Ensure loop is running
        await self.start_session(session_id)
        return {"accepted": True, "seq": sess.engine.seq}

    async def undo_move(self, session_id: str, steps: int = 2) -> dict[str, Any]:
        sess = self.get_session(session_id)
        if not sess.engine.rule_set.options.allow_undo or not sess.human_controllers:
            raise ApiDomainError("UNDO_NOT_ALLOWED", "当前对局不允许悔棋", status_code=403)
        if sess.engine.status == "finished":
            raise ApiDomainError("GAME_ALREADY_FINISHED", "已结束对局不可悔棋", status_code=409)
        ok = sess.engine.undo(steps)
        if not ok:
            raise ApiDomainError("UNDO_NOT_ALLOWED", "暂无可回退步数", status_code=400)
        for h in sess.human_controllers.values():
            h.clear_pending()
        snap = sess.engine.snapshot()
        await sess.broadcast("snapshot", sess.engine.seq, snap)
        return snap

    async def resign(self, session_id: str, side_name: str) -> dict[str, Any]:
        sess = self.get_session(session_id)
        side = RED if side_name == "RED" else BLACK
        snap = await sess.engine.resign(side)
        await sess.broadcast("snapshot", sess.engine.seq, snap)
        return snap

    async def run_advisor(
        self,
        session_id: str,
        *,
        engine_kind: str = "local_algo",
        depth: int = 3,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        sess = self.get_session(session_id)
        if not sess.engine.allow_cheats:
            raise ApiDomainError("CHEAT_NOT_ALLOWED", "本局未开启军师/辅助许可", status_code=403)
        if sess.engine.status == "finished":
            raise ApiDomainError("GAME_ALREADY_FINISHED", "对局已结束", status_code=409)
        board_copy = sess.engine.board.clone()
        # Offload CPU search to worker thread so FastAPI event loop stays 100% responsive
        result = await asyncio.to_thread(analyze_position, board_copy, depth=depth)
        result["request_id"] = request_id or uuid.uuid4().hex[:8]
        await sess.engine.mark_cheat_used("advisor", {"engine": engine_kind, "best_ucci": result["best_ucci"]})
        await sess.broadcast("advisor_result", sess.engine.seq, result)
        return result
