"""Loopback HTTP and WebSocket API for the Arena HUD."""

import asyncio
import os
import re
import struct
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from uuid import uuid4
from threading import Event, Lock

from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..companion import PACKS, checked_path, validate_pack
from ..voice import CACHE, SERVICE, CompanionConfig, synthesize_config
from ..rpc.config import PROJECT_ROOT
from ..agents.personas import LLM_PERSONAS
from ..agents.registry import list_algorithms, refresh_algorithms
from ..window.layout import LayoutError, LayoutMode
from .manager import ArenaService, ReplayRequest, RunConflict, RunControl, RunRequest
from ..tournament import TournamentRequest
from ..tournament.presets import TournamentPresetRequest
from ..tournament.seed_pools import SeedPoolRequest
from ..analytics import export_analytics, summarize

VITE_ORIGINS = ("http://127.0.0.1:5173", "http://localhost:5173")
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


class LayoutRequest(BaseModel):
    mode: LayoutMode


class AnalyticsQuery(BaseModel):
    character: str | None = None
    ascension: int | None = Field(default=None, ge=0, le=10)
    seed_pool_id: str | None = None
    source: Literal["all", "tournament", "single"] = "all"
    exclude_non_strict: bool = False
    category: Literal["spirenet", "llm_bot", "llm"] | None = None
    model_family: str | None = None
    sort: Literal["win_rate", "avg_floor", "runs"] = "win_rate"


class AnalyticsExport(AnalyticsQuery):
    format: Literal["json", "csv"] = "json"
    persist: bool | None = None
    snapshot_id: str | None = None


def create_app(service: ArenaService | None = None) -> FastAPI:
    arena = service if service is not None else ArenaService()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            yield
        finally:
            await asyncio.to_thread(arena.shutdown)

    app = FastAPI(title="SL2 Arena", lifespan=lifespan)
    app.state.arena = arena

    snapshots = {}
    snapshots_lock = Lock()

    def analytics_snapshot(query: AnalyticsQuery):
        filters = query.model_dump(include=set(AnalyticsQuery.model_fields))
        try:
            summary = summarize(
                arena.trace_dir, **filters, seed_pools=arena.seed_pools.list()
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        return filters, summary

    @app.get("/api/analytics/leaderboard")
    def analytics_leaderboard(query: Annotated[AnalyticsQuery, Query()]):
        try:
            return summarize(
                arena.trace_dir,
                **query.model_dump(),
                seed_pools=arena.seed_pools.list(),
                leaderboard_only=True,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/api/analytics/summary")
    def analytics_summary(query: Annotated[AnalyticsQuery, Query()]):
        filters, summary = analytics_snapshot(query)
        snapshot_id = uuid4().hex
        summary["snapshot_id"] = snapshot_id
        with snapshots_lock:
            snapshots[snapshot_id] = filters, summary
            if len(snapshots) > 16:
                snapshots.pop(next(iter(snapshots)))
        return summary

    def analytics_export(query: AnalyticsExport, persist: bool):
        if query.snapshot_id is None:
            _, summary = analytics_snapshot(query)
        else:
            with snapshots_lock:
                snapshot = snapshots.get(query.snapshot_id)
            filters = query.model_dump(include=set(AnalyticsQuery.model_fields))
            if snapshot is None or snapshot[0] != filters:
                raise HTTPException(
                    409, "Analytics snapshot expired or filters changed"
                )
            summary = snapshot[1]
        content, metadata = export_analytics(
            arena.trace_dir, summary, query.format, persist
        )
        return content, metadata

    @app.get("/api/analytics/export")
    def analytics_export_get(query: Annotated[AnalyticsExport, Query()]):
        content, metadata = analytics_export(query, bool(query.persist))
        if query.persist:
            return {"content": content.decode("utf-8-sig"), **metadata}
        return Response(
            content,
            media_type="application/json"
            if query.format == "json"
            else "text/csv; charset=utf-8",
        )

    @app.post("/api/analytics/export")
    def analytics_export_post(query: AnalyticsExport):
        content, metadata = analytics_export(query, query.persist is not False)
        return {"content": content.decode("utf-8-sig"), **metadata}

    if not arena.native_desktop:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(VITE_ORIGINS),
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Content-Type"],
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        if request.method == "POST" and request.url.path in {
            "/api/runs",
            "/api/tournaments",
            "/api/tournament-presets",
        }:
            # Invalid run requests can contain model credentials at any nesting level.
            detail = [
                {key: item[key] for key in ("loc", "msg", "type")}
                for item in error.errors()
            ]
            return JSONResponse(status_code=422, content={"detail": detail})
        return await request_validation_exception_handler(request, error)

    @app.get("/api/health")
    def health():
        return arena.health()

    @app.get("/api/llm/defaults")
    def llm_defaults():
        return {
            "model": os.environ.get("SL2_ARENA_LLM_MODEL") or "",
            "base_url": os.environ.get("SL2_ARENA_LLM_BASE_URL") or "",
            "has_api_key": bool(os.environ.get("SL2_ARENA_LLM_API_KEY")),
            "persona": os.environ.get("SL2_ARENA_LLM_PERSONA") or "",
        }

    @app.get("/api/companion/packs")
    def companion_packs():
        items = []
        for pack in sorted(checked_path(PACKS).iterdir()):
            try:
                validate_pack(pack.name)
                items.append(pack.name)
            except (ValueError, OSError):
                continue
        return items

    @app.get("/api/companion/packs/{pack_id}/portrait")
    def companion_portrait(pack_id: str):
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", pack_id):
            raise HTTPException(404, "角色包不存在")
        try:
            image = checked_path(validate_pack(pack_id) / "idle.png")
            with image.open("rb") as stream:
                raw = stream.read(4 * 1024 * 1024 + 1)
            if (
                len(raw) < 33
                or len(raw) > 4 * 1024 * 1024
                or raw[:8] != b"\x89PNG\r\n\x1a\n"
            ):
                raise ValueError()
            width, height = struct.unpack(">II", raw[16:24])
            if not 0 < width * height <= 6 * 1024 * 1024:
                raise ValueError()
        except (OSError, ValueError):
            raise HTTPException(404, "角色预览不可用")
        return Response(raw, media_type="image/png")

    @app.post("/api/companion/preview")
    async def preview_voice(config: CompanionConfig, request: Request):
        if config.voice_provider == "off":
            raise HTTPException(400, "请先选择语音后端")
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        canceled = Event()

        def finish(result):
            if not future.done():
                future.set_result(result)

        def produce():
            if canceled.is_set():
                return
            try:
                result = synthesize_config(
                    config,
                    "这点格挡还差一点，先把鲸尾藏好啦。",
                    "curious",
                    canceled,
                )
            except Exception:
                result = None
            loop.call_soon_threadsafe(finish, result)

        SERVICE.submit(produce, lambda: loop.call_soon_threadsafe(finish, None))
        try:
            async with asyncio.timeout(32):
                while not future.done():
                    if await request.is_disconnected():
                        raise HTTPException(499, "试听已取消")
                    await asyncio.sleep(0.1)
                result = future.result()
        except TimeoutError:
            raise HTTPException(503, "试听超时")
        finally:
            canceled.set()
            future.cancel()
        if result is None:
            raise HTTPException(503, "语音服务不可用")
        return FileResponse(
            checked_path(CACHE / (result + ".wav")), media_type="audio/wav"
        )

    @app.get("/api/llm/personas")
    def llm_personas():
        return LLM_PERSONAS

    @app.get("/api/algorithms")
    def algorithms():
        return list_algorithms()

    @app.get("/api/algorithms/refresh")
    def refresh_algorithm_catalog():
        try:
            return refresh_algorithms()
        except (ImportError, SyntaxError, ValueError, TypeError) as error:
            raise HTTPException(
                422, "Algorithm catalog could not be refreshed"
            ) from error

    @app.get("/api/seed-pools")
    def list_seed_pools():
        return arena.seed_pools.list()

    @app.post("/api/seed-pools", status_code=201)
    def create_seed_pool(request: SeedPoolRequest):
        return arena.seed_pools.create(request.model_dump())

    @app.put("/api/seed-pools/{pool_id}")
    def update_seed_pool(pool_id: str, request: SeedPoolRequest):
        try:
            return arena.seed_pools.update(pool_id, request.model_dump())
        except KeyError as error:
            raise HTTPException(404, "Seed pool not found") from error
        except PermissionError as error:
            raise HTTPException(403, str(error)) from error

    @app.delete("/api/seed-pools/{pool_id}", status_code=204)
    def delete_seed_pool(pool_id: str):
        try:
            arena.seed_pools.delete(pool_id)
        except KeyError as error:
            raise HTTPException(404, "Seed pool not found") from error
        except PermissionError as error:
            raise HTTPException(403, str(error)) from error

    @app.get("/api/seeds/{seed:path}/summary")
    def seed_summary(seed: str):
        return arena.seed_summary(seed)

    @app.get("/api/tournament-presets")
    def list_tournament_presets():
        return arena.tournament_presets.list()

    @app.post("/api/tournament-presets", status_code=201)
    def create_tournament_preset(request: TournamentPresetRequest):
        try:
            return arena.tournament_presets.save(request)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.delete("/api/tournament-presets/{preset_id}", status_code=204)
    def delete_tournament_preset(preset_id: str):
        try:
            arena.tournament_presets.delete(preset_id)
        except KeyError as error:
            raise HTTPException(404, "Tournament preset not found") from error

    @app.get("/api/runs")
    def list_runs():
        return arena.list_runs()

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str):
        try:
            return arena.get_run(run_id)
        except KeyError as error:
            raise HTTPException(404, "Run not found") from error

    @app.post("/api/runs", status_code=201)
    def create_run(request: RunRequest, http: Request):
        try:
            if request.mode == "live" or request.replay_gui:
                server = http.scope.get("server")
                if server and server[1]:
                    return arena.start_run(
                        request, hud_api_url=f"http://127.0.0.1:{server[1]}"
                    )
            return arena.start_run(request)
        except RunConflict as error:
            raise HTTPException(409, str(error)) from error
        except (ValueError, KeyError, OSError) as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/replays", status_code=201)
    def create_replay(request: ReplayRequest, http: Request):
        return create_run(request, http)

    @app.post("/api/runs/{run_id}/control")
    def control(run_id: str, request: RunControl):
        try:
            return arena.control(run_id, request)
        except KeyError as error:
            raise HTTPException(404, "Run not found") from error
        except RunConflict as error:
            raise HTTPException(409, str(error)) from error
        except ValueError as error:
            raise HTTPException(422, str(error)) from error

    @app.post("/api/ui/layout")
    def layout(request: LayoutRequest):
        if arena.layout is None:
            raise HTTPException(409, "The Arena window owns its layout")
        try:
            return arena.layout.request(request.mode)
        except LayoutError as error:
            raise HTTPException(
                409, {**error.state, "diagnostic": error.diagnostic}
            ) from error

    @app.post("/api/tournaments", status_code=202)
    def create_tournament(request: TournamentRequest):
        try:
            return arena.tournaments.create(request)
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error
        except (ValueError, OSError) as error:
            raise HTTPException(422, str(error)) from error

    @app.get("/api/tournaments")
    def list_tournaments(summary: bool = False):
        return arena.tournaments.list(summary=summary)

    @app.get("/api/tournaments/{tournament_id}")
    def get_tournament(tournament_id: str):
        try:
            return arena.tournaments.get(tournament_id)
        except KeyError as error:
            raise HTTPException(404, "Tournament not found") from error

    @app.get("/api/tournaments/{tournament_id}/matches/{run_id}")
    def get_tournament_match(tournament_id: str, run_id: str):
        try:
            return arena.tournaments.get_match(tournament_id, run_id)
        except KeyError as error:
            raise HTTPException(404, "Tournament match not found") from error

    @app.post("/api/tournaments/{tournament_id}/cancel")
    def cancel_tournament(tournament_id: str):
        try:
            return arena.tournaments.cancel(tournament_id)
        except KeyError as error:
            raise HTTPException(404, "Tournament not found") from error
        except RuntimeError as error:
            raise HTTPException(409, str(error)) from error

    @app.websocket("/ws/hud")
    async def hud(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        same_origin = f"{'https' if websocket.url.scheme == 'wss' else 'http'}://{websocket.url.netloc}"
        allowed = (
            (same_origin,) if arena.native_desktop else (*VITE_ORIGINS, same_origin)
        )
        if origin and origin not in allowed:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        queue, initial = arena.hub.subscribe(
            tournaments=websocket.query_params.get("tournaments") == "1",
            tournament_id=websocket.query_params.get("tournament_id"),
            run_id=websocket.query_params.get("run_id"),
        )

        async def send():
            for event in initial:
                await websocket.send_json(event)
            while (event := await queue.get()) is not None:
                await websocket.send_json(event)
            await websocket.close(code=1013)

        async def listen():
            while (await websocket.receive())["type"] != "websocket.disconnect":
                pass

        tasks = [asyncio.create_task(send()), asyncio.create_task(listen())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            arena.hub.unsubscribe(queue)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    index = FRONTEND_DIST / "index.html"
    if not arena.native_desktop and index.is_file():
        assets = FRONTEND_DIST / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="frontend-assets")

        @app.get("/", include_in_schema=False)
        @app.get("/hud", include_in_schema=False)
        @app.get("/lobby", include_in_schema=False)
        def frontend():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app
