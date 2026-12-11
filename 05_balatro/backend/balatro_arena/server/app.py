import asyncio
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from secrets import token_hex
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from ..tournament import DEFAULT_AGENTS, TournamentRequest
from .manager import ArenaManager, Conflict

Seed = Annotated[str, Field(pattern=r"^[A-Z0-9]{1,8}$")]
Pace = Literal["instant", "brisk", "human", "slow"]


class RunRequest(BaseModel):
    agent: str = "greedy_score"
    seed: Seed = Field(default_factory=lambda: token_hex(4).upper())
    deck: str = "b_red"
    stake: int = Field(default=1, ge=1, le=8)
    challenge: str | None = None
    speed: Literal[1, 2, 4] = 1
    pace: Pace = "instant"
    foreground: bool = False
    max_decisions: int | None = Field(default=None, ge=0)
    allow_human_takeover: bool = False


class ReplayRequest(BaseModel):
    trace: str
    pace: Pace = "instant"
    foreground: bool = False


class ControlRequest(BaseModel):
    command: Literal["pause", "resume", "step", "set_speed", "set_pacing",
                     "takeover", "handback", "abort"]
    value: Any = None


class TournamentBody(BaseModel):
    seed: Seed
    agents: tuple[str, ...] = DEFAULT_AGENTS
    concurrency: int = Field(default=2, ge=1, le=16)
    timeout: float = Field(default=180, gt=0, allow_inf_nan=False)
    max_decisions: int | None = Field(default=None, ge=0)
    deck: str = "b_red"
    stake: int = Field(default=1, ge=1, le=8)
    challenge: str | None = None


def create_app(manager: ArenaManager | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.arena = manager or ArenaManager()
        try:
            yield
        finally:
            await asyncio.to_thread(app.state.arena.shutdown)

    app = FastAPI(title="Balatro Arena", lifespan=lifespan)

    def invoke(method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        except (KeyError, FileNotFoundError) as exc:
            raise HTTPException(404, "record or trace not found") from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/health")
    def health():
        arena = app.state.arena
        return {"status": "ok", "desktop": arena.desktop, "foreground_run": arena.foreground_run()}

    @app.get("/api/agents")
    def agents():
        return [asdict(spec) for spec in app.state.arena.registry.list_algorithms()
                if spec.available and spec.kind == "algorithm"]

    @app.get("/api/runs")
    def runs():
        return app.state.arena.list_records("runs")

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        return invoke(app.state.arena.get, "runs", run_id)

    @app.post("/api/runs", status_code=202)
    def start_run(request: RunRequest):
        config = request.model_dump(include={"seed", "deck", "stake", "challenge", "speed"})
        return invoke(app.state.arena.start_run, agent_id=request.agent, config=config,
                      pace=request.pace, foreground=request.foreground,
                      max_decisions=request.max_decisions,
                      allow_human_takeover=request.allow_human_takeover)

    @app.post("/api/runs/{run_id}/control")
    def control(run_id: str, request: ControlRequest):
        return invoke(app.state.arena.control, run_id, request.command, request.value)

    @app.post("/api/replays", status_code=202)
    def replay(request: ReplayRequest):
        arena = app.state.arena
        name = Path(request.trace)
        trace = (arena.trace_dir / name).resolve()
        if not trace.is_relative_to(arena.trace_dir) or trace.suffix != ".jsonl":
            raise HTTPException(422, "expected a trace within the Arena trace directory")
        return invoke(arena.start_run, agent_id="replay", config={}, pace=request.pace,
                      foreground=request.foreground, replay_path=trace)

    @app.get("/api/tournaments")
    def tournaments():
        return app.state.arena.list_records("tournaments")

    @app.post("/api/tournaments", status_code=202)
    def start_tournament(request: TournamentBody):
        return invoke(app.state.arena.start_tournament, TournamentRequest(**request.model_dump()))

    @app.get("/api/tournaments/{tournament_id}")
    def tournament(tournament_id: str):
        return invoke(app.state.arena.get, "tournaments", tournament_id)

    @app.delete("/api/tournaments/{tournament_id}")
    def cancel_tournament(tournament_id: str):
        return invoke(app.state.arena.cancel_tournament, tournament_id)

    @app.get("/api/leaderboard")
    def leaderboard(seed: Seed | None = None):
        return app.state.arena.leaderboard(seed)

    @app.websocket("/ws/hud")
    async def hud(websocket: WebSocket, run_id: str | None = None):
        await websocket.accept()
        revision = 0
        try:
            while True:
                revision, updates = app.state.arena.hud_updates(revision, run_id)
                for update in updates:
                    await websocket.send_json(update)
                try:
                    message = await asyncio.wait_for(websocket.receive(), timeout=0.1)
                except TimeoutError:
                    continue
                if message["type"] == "websocket.disconnect":
                    return
        except (WebSocketDisconnect, OSError):
            return

    return app
