"""FastAPI REST & WebSocket server strictly matching docs/ARCHITECTURE.md §5."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from xiangqi.analytics.replay import list_replays, load_replay
from xiangqi.players.scripted.registry import default_strategy_registry
from xiangqi.rules.assembler import RuleAssembler

from .schemas import (
    AdvisorRequest,
    CreateSessionRequest,
    HumanMoveRequest,
    ResignRequest,
    UndoRequest,
    ValidateRulesRequest,
)
from .session import ApiDomainError, SessionManager

PROJECT_ROOT = Path(__file__).resolve().parents[4]
OPENINGS_DIR = PROJECT_ROOT / "configs" / "openings"
ARENA_SUMMARY_PATH = PROJECT_ROOT / "data" / "arena" / "xiangqi_v1" / "master_summary.json"


def _load_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
    except Exception:
        pass
    return []


def create_app() -> FastAPI:
    app = FastAPI(title="master_象弈坊 API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    assembler = RuleAssembler()
    manager = SessionManager(assembler=assembler)
    app.state.manager = manager

    @app.exception_handler(ApiDomainError)
    async def _domain_error_handler(_request: Request, exc: ApiDomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "version": "0.1.0",
            "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        }

    @app.get("/api/meta")
    async def get_meta() -> dict[str, Any]:
        rules = [
            {
                "rule_id": r.rule_id,
                "display_name": r.display_name,
                "description": r.description,
                "default_options": r.default_options,
            }
            for r in assembler.list_presets()
        ]
        strategies = [
            {
                "strategy_id": s.strategy_id,
                "display_name": s.display_name,
                "tier": s.tier,
                "is_builtin": s.is_builtin,
                "sha256": s.sha256,
                "description": s.description,
            }
            for s in default_strategy_registry.list_strategies()
        ]
        return {
            "schema_version": "1.0",
            "rules": rules,
            "rule_options_schema": assembler.options_schema(),
            "strategies": strategies,
            "openings": _load_json_list(OPENINGS_DIR / "openings_balanced_v1.json"),
            "tactics": _load_json_list(OPENINGS_DIR / "tactics_endgame_v1.json"),
        }

    @app.post("/api/rules/validate")
    async def validate_rules(req: ValidateRulesRequest) -> dict[str, Any]:
        try:
            assembled = assembler.validate_and_assemble(req.rule_id, overrides=req.rule_overrides)
            return {
                "valid": True,
                "resolved_options": assembled.options.model_dump(),
                "warnings": assembled.warnings,
                "errors": [],
            }
        except (KeyError, ValueError) as exc:
            return {
                "valid": False,
                "resolved_options": {},
                "warnings": [],
                "errors": [str(exc)],
            }

    @app.post("/api/sessions")
    async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
        sess = manager.create_session(req)
        return {"session_id": sess.session_id, "snapshot": sess.engine.snapshot()}

    @app.get("/api/sessions")
    async def list_sessions() -> dict[str, Any]:
        return {"sessions": manager.list_sessions()}

    @app.get("/api/sessions/{session_id}")
    async def get_session(session_id: str) -> dict[str, Any]:
        return manager.get_session(session_id).engine.snapshot()

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str) -> dict[str, Any]:
        deleted = await manager.delete_session(session_id)
        return {"deleted": deleted}

    @app.post("/api/sessions/{session_id}/start")
    async def start_session(session_id: str) -> dict[str, str]:
        status = await manager.start_session(session_id)
        return {"status": status}

    @app.post("/api/sessions/{session_id}/move")
    async def submit_move(session_id: str, req: HumanMoveRequest) -> dict[str, Any]:
        return await manager.submit_human_move(session_id, req.ucci, req.client_action_id)

    @app.post("/api/sessions/{session_id}/undo")
    async def undo_move(session_id: str, req: UndoRequest) -> dict[str, Any]:
        snap = await manager.undo_move(session_id, req.steps)
        return {"snapshot": snap}

    @app.post("/api/sessions/{session_id}/resign")
    async def resign_game(session_id: str, req: ResignRequest) -> dict[str, Any]:
        snap = await manager.resign(session_id, req.side)
        return {"snapshot": snap}

    @app.post("/api/sessions/{session_id}/advisor")
    async def advisor(session_id: str, req: AdvisorRequest) -> dict[str, Any]:
        return await manager.run_advisor(session_id, engine_kind=req.engine, depth=req.depth)

    @app.get("/api/replays")
    async def api_list_replays() -> dict[str, Any]:
        return {"replays": list_replays()}

    @app.get("/api/replays/{replay_id}")
    async def api_get_replay(replay_id: str) -> dict[str, Any]:
        try:
            return load_replay(replay_id)
        except FileNotFoundError as exc:
            raise ApiDomainError("REPLAY_NOT_FOUND", str(exc), status_code=404) from exc

    @app.get("/api/arena/summary")
    async def api_arena_summary() -> dict[str, Any]:
        if ARENA_SUMMARY_PATH.exists():
            try:
                return json.loads(ARENA_SUMMARY_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "available": False,
            "updated_at": None,
            "leaderboard": [],
            "h2h_matrix": [],
            "highlights": [],
        }

    @app.get("/api/tournament/summary")
    async def api_tournament_summary() -> dict[str, Any]:
        arena_root = ARENA_SUMMARY_PATH.parent
        for preset in ("standard", "light", "smoke"):
            tdir = arena_root / f"multi_format_{preset}"
            summary_fp = tdir / "master_summary.json"
            if not summary_fp.is_file():
                continue
            try:
                summary = json.loads(summary_fp.read_text(encoding="utf-8"))
                modules: dict[str, Any] = {}
                for key, rel in (
                    ("M1", "01_baseline_and_tactics/summary.json"),
                    ("M2", "02_round_robin_and_finals/league_summary.json"),
                    ("M3", "03_tier_ladder/ladder_summary.json"),
                    ("M4", "04_knockout_cup/knockout_summary.json"),
                    ("M5", "05_faction_derby/derby_summary.json"),
                    ("M6", "06_boss_and_mirror/stress_summary.json"),
                    ("M7", "07_time_and_handicap/variants_summary.json"),
                ):
                    fp = tdir / rel
                    if fp.is_file():
                        raw = json.loads(fp.read_text(encoding="utf-8"))
                        # Omit per-game arrays to keep API payload fast & compact
                        modules[key] = {
                            k: v for k, v in raw.items() if k not in ("games", "finals_games")
                        }
                return {"available": True, "preset": preset, "summary": summary, "modules": modules}
            except Exception:
                continue
        return {"available": False, "preset": None, "summary": None, "modules": {}}

    @app.post("/api/tournament/simulate-match")
    async def api_tournament_simulate_match(body: dict[str, Any]) -> dict[str, Any]:
        """Fast-simulate a single tournament match between two strategies in sandbox."""
        from xiangqi.core.pace import PaceController
        from xiangqi.engine.game_engine import GameEngine
        from xiangqi.players.base import SeatConfig
        from xiangqi.players.scripted.registry import default_strategy_registry
        from xiangqi.rules.assembler import RuleAssembler

        red_id = str(body.get("red_strategy_id") or "baseline_ab_d3")
        black_id = str(body.get("black_strategy_id") or "baseline_ab_d3")
        budget_ms = max(30, min(500, int(body.get("budget_ms") or 80)))
        max_plies = max(40, min(200, int(body.get("max_plies") or 120)))
        seed = int(body.get("seed") or 42)
        fen = body.get("initial_fen") or None

        rules = RuleAssembler().validate_and_assemble(
            "standard_xiangqi",
            overrides={
                "move_time_budget_ms": budget_ms,
                "hard_timeout_ms": max(500, budget_ms * 3),
                "max_plies": max_plies,
            },
            initial_fen_override=fen,
        )
        red_seat = SeatConfig(
            side="RED", name=red_id, kind="scripted_ai",
            strategy_id=red_id, move_time_budget_ms=budget_ms,
        )
        black_seat = SeatConfig(
            side="BLACK", name=black_id, kind="scripted_ai",
            strategy_id=black_id, move_time_budget_ms=budget_ms,
        )
        red_ctrl = default_strategy_registry.create_controller(red_seat, seed=seed)
        black_ctrl = default_strategy_registry.create_controller(black_seat, seed=seed + 1)
        try:
            sess_id = f"tsim_{red_id}_{black_id}_{seed}"
            engine = GameEngine(
                session_id=sess_id,
                mode="arena",
                rule_set=rules,
                red_controller=red_ctrl,
                black_controller=black_ctrl,
                pace=PaceController(mode="fast", delay_ms=0),
                seed=seed,
                record_replay=True,
            )
            settlement = await engine.run()
            return {
                "red_strategy_id": red_id,
                "black_strategy_id": black_id,
                "winner": settlement.get("winner", "DRAW"),
                "reason_code": settlement.get("reason_code", ""),
                "total_plies": int(settlement.get("total_plies", 0)),
                "replay_id": engine.recorder.replay_id if engine.recorder else None,
            }
        finally:
            red_ctrl.close()
            black_ctrl.close()

    @app.websocket("/ws/sessions/{session_id}")
    async def ws_session(websocket: WebSocket, session_id: str) -> None:
        await websocket.accept()
        try:
            sess = manager.get_session(session_id)
        except ApiDomainError as exc:
            await websocket.send_json(
                {
                    "schema_version": "1.0",
                    "seq": 0,
                    "type": "error",
                    "payload": {"code": exc.code, "message": exc.message, "client_action_id": None},
                }
            )
            await websocket.close(code=4404)
            return

        sess.clients.add(websocket)
        # Always send full snapshot immediately on connect/reconnect
        await websocket.send_json(
            {
                "schema_version": "1.0",
                "seq": sess.engine.seq,
                "type": "snapshot",
                "payload": sess.engine.snapshot(),
            }
        )

        try:
            while True:
                msg = await websocket.receive_json()
                cmd = msg.get("type")
                try:
                    if cmd == "start":
                        await manager.start_session(session_id)
                    elif cmd == "pause":
                        sess.engine.pace.pause()
                        if sess.engine.status != "finished":
                            sess.engine.status = "paused"
                        await sess.broadcast("pace_updated", sess.engine.seq, sess.engine.pace.snapshot())
                    elif cmd == "resume":
                        sess.engine.pace.resume()
                        if sess.engine.status != "finished":
                            sess.engine.status = "running"
                        await sess.broadcast("pace_updated", sess.engine.seq, sess.engine.pace.snapshot())
                    elif cmd == "step_once":
                        sess.engine.pace.step_once()
                        await sess.broadcast("pace_updated", sess.engine.seq, sess.engine.pace.snapshot())
                    elif cmd == "set_pace":
                        sess.engine.pace.set_delay_ms(int(msg.get("delay_ms", 600)))
                        await sess.broadcast("pace_updated", sess.engine.seq, sess.engine.pace.snapshot())
                    elif cmd == "human_move":
                        await manager.submit_human_move(
                            session_id,
                            str(msg.get("ucci", "")),
                            msg.get("client_action_id"),
                        )
                    elif cmd == "undo":
                        await manager.undo_move(session_id, int(msg.get("steps", 2)))
                    elif cmd == "resign":
                        await manager.resign(session_id, str(msg.get("side", "RED")))
                    elif cmd == "request_advisor":
                        await manager.run_advisor(
                            session_id,
                            engine_kind=str(msg.get("engine", "local_algo")),
                            request_id=msg.get("request_id"),
                        )
                except ApiDomainError as exc:
                    await websocket.send_json(
                        {
                            "schema_version": "1.0",
                            "seq": sess.engine.seq,
                            "type": "error",
                            "payload": {
                                "code": exc.code,
                                "message": exc.message,
                                "client_action_id": msg.get("client_action_id"),
                            },
                        }
                    )
        except WebSocketDisconnect:
            sess.clients.discard(websocket)
        except Exception:
            sess.clients.discard(websocket)

    return app


app = create_app()
