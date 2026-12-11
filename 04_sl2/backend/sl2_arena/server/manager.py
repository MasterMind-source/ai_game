"""Own the active run, the window layout, and its HUD event stream."""

import logging
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Lock, Thread
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from ..agents.config import AgentConfig
from ..agents.llm import LLMAgent
from ..agents.registry import algorithm_metadata, registry_snapshot
from ..results import result_qualification
from ..agents.replay import ReplayAgent
from ..agents.spirenet import ensure_character
from ..rpc.client import Protocol04Client
from ..rpc.config import PlatformProfile, RunConfig
from ..rpc.sandbox import SandboxDirManager
from ..voice import CompanionConfig
from ..runner import SHUTDOWN_TIMEOUT, RunCallbacks, RunOrchestrator
from ..window.base import NoopWindowAdapter, WindowAdapter, create_window_adapter
from ..window.layout import LayoutController, LayoutError, LayoutMode
from .events import HudHub
from .history import ACTIVE_STATUSES, RunHistory, timestamp
from .writer_lock import resolve_trace_dir
from ..analytics import summarize
from ..tournament import TournamentService
from ..tournament.presets import TournamentPresetStore
from ..tournament.ranking import rank_results
from ..tournament.seed_pools import SeedPoolStore

logger = logging.getLogger(__name__)


class RunRequest(BaseModel):
    companion_config: CompanionConfig = Field(default_factory=CompanionConfig)
    enable_spire_bridge: bool = False
    model_config = ConfigDict(extra="forbid")
    mode: Literal["headless", "live", "replay"]
    seed: str | None = None
    character: str | None = None
    ascension: int | None = Field(default=None, ge=0, le=10)
    agent_config: AgentConfig = Field(default_factory=AgentConfig)
    speed: float = Field(default=1.0, strict=True)
    pacing: Literal["slow", "human", "brisk", "instant"] | None = None
    trace_path: Path | None = None
    max_decisions: int | None = Field(default=None, ge=0)
    allow_human_takeover: bool = False
    replay_gui: bool = False
    start_paused: bool = False
    hold_on_end: bool = False


class ReplayRequest(RunRequest):
    mode: Literal["replay"] = "replay"
    trace_path: Path


class RunControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "pause",
        "resume",
        "step",
        "toggle_choice_pause",
        "speed",
        "set_pacing",
        "abort",
        "takeover.enter",
        "takeover.exit",
    ]
    speed: float | None = Field(default=None, strict=True)
    pacing: Literal["slow", "human", "brisk", "instant"] | None = None


class RunConflict(RuntimeError):
    pass


@dataclass
class _Run:
    id: str
    runner: RunOrchestrator
    data: dict
    thread: Thread | None = None


class ArenaService:
    def __init__(
        self,
        *,
        profile: PlatformProfile | None = None,
        adapter: WindowAdapter | None = None,
        trace_dir: Path | None = None,
        native_desktop: bool = False,
    ):
        self.profile = profile or PlatformProfile()
        if (
            profile is None
            and self.profile.platform == "linux"
            and os.environ.get("WAYLAND_DISPLAY")
        ):
            self.profile = PlatformProfile(display_driver="wayland")
        self.native_desktop = native_desktop
        self.hub = HudHub()
        self.window_adapter = NoopWindowAdapter()
        self.layout = None
        if not native_desktop:
            self.window_adapter = adapter or create_window_adapter(
                self.profile.platform
            )
            self.layout = LayoutController(self.window_adapter, self.hub.broadcast)
            self.hub.broadcast(
                "layout_changed", {**self.layout.snapshot(), "source": "initial"}
            )
        self.trace_dir = resolve_trace_dir(self.profile, trace_dir)
        self._history = RunHistory(self.trace_dir / "history.json")
        self.profile.check_output_path(self._history.path)
        self._records = self._history.load()
        for record in self._records.values():
            self.hub.broadcast(
                "run_finished", {**record, **result_qualification(record)}
            )
        for filename in ("seed_pools.json", "tournament_presets.json"):
            self.profile.check_output_path(self.trace_dir / filename)
        self.seed_pools = SeedPoolStore(self.trace_dir)
        self.tournament_presets = TournamentPresetStore(self.trace_dir, self.seed_pools)
        self.tournaments = TournamentService(
            self.profile, self.trace_dir, self.hub, seed_pools=self.seed_pools
        )
        self._lock = Lock()
        self._active: dict[bool, _Run] = {}
        self._workers: dict[str, _Run] = {}
        self._host: tuple[Protocol04Client, SandboxDirManager] | None = None
        self._closing = False
        self._host_generation = 0
        self._host_state = "starting"
        self._host_error: str | None = None

    def attach_host(self, client: Protocol04Client, sandbox: SandboxDirManager) -> int:
        if not {"run_reset", "ui_view"} <= set(client.identity.get("capabilities", ())):
            raise ValueError("Godot does not expose the persistent Arena protocol")
        with self._lock:
            if self._closing:
                raise RunConflict("Arena is closing")
            self._host_generation += 1
            self._host = client, sandbox
            self._host_state = "ready"
            self._host_error = None
            return self._host_generation

    def foreground_state(self) -> tuple[int, str, str | None]:
        with self._lock:
            return self._host_generation, self._host_state, self._host_error

    def set_host_state(self, generation: int, state: str, error: str | None = None):
        with self._lock:
            if self._closing or generation != self._host_generation:
                return
            if self._host_state == "faulted" and state != "faulted":
                return
            self._host_state = state
            self._host_error = error
            if state == "faulted":
                self._host = None

    def _active_run(self, run_id: str) -> _Run | None:
        return next((run for run in self._active.values() if run.id == run_id), None)

    def health(self) -> dict:
        layout_mode = self.layout.snapshot()["layout_mode"] if self.layout else "split"
        with self._lock:
            active = self._active.get(True) or self._active.get(False)
            return {
                "status": "closing" if self._closing else "ok",
                "platform": "windows"
                if self.profile.platform == "win32"
                else self.profile.platform,
                "pid": os.getpid(),
                "active_run_id": active.id if active else None,
                "active_run_status": active.data["status"] if active else None,
                "layout_mode": layout_mode,
                "game_pid": self._host[0].ready.pid
                if self._host
                else active.data.get("pid")
                if active and not self.native_desktop
                else None,
                "foreground_ready": not self._closing
                and (not self.native_desktop or self._host_state == "ready"),
                "host_generation": self._host_generation,
                "foreground_state": self._host_state,
                "foreground_error": self._host_error,
                "window_adapter": {
                    "name": self.window_adapter.name,
                    "available": self.window_adapter.available,
                },
            }

    def list_runs(self) -> list[dict]:
        with self._lock:
            return [
                {**record, **result_qualification(record)}
                for record in self._records.values()
            ]

    def seed_summary(self, seed: str) -> dict:
        with self._lock:
            records = [
                row
                for row in self._records.values()
                if row.get("seed") == seed and row.get("mode") != "replay"
            ]
        records.extend(self.tournaments.scores(seed))
        return {
            "seed": seed,
            "historical_results": len(
                {
                    row["run_id"]
                    for row in records
                    if result_qualification(row, check_trace=False)["competitive"]
                }
            ),
        }

    def get_run(self, run_id: str) -> dict:
        with self._lock:
            record = self._records[run_id]
            return {**record, **result_qualification(record)}

    def _agent_and_config(self, request: RunRequest, registry=None):
        if request.mode == "replay":
            if request.trace_path is None:
                raise ValueError("Replay requires trace_path")
            if (
                request.max_decisions is not None
                or request.agent_config != AgentConfig()
            ):
                raise ValueError(
                    "Replay uses the source trace's stopping point and actions"
                )
            agent = ReplayAgent(request.trace_path)
            effective = agent.header["effective_config"]
            for field, key in (
                ("seed", "rawSeed"),
                ("character", "character"),
                ("ascension", "ascension"),
            ):
                value = getattr(request, field)
                if value is not None and value != effective[key]:
                    raise ValueError(f"{field} differs from the replay trace")
            return agent, None
        if request.trace_path is not None:
            raise ValueError("trace_path requires replay mode")
        config = RunConfig(
            **request.model_dump(
                include={"seed", "character", "ascension", "enable_spire_bridge"},
                exclude_none=True,
            )
        )
        return request.agent_config.build(registry), config

    def start_run(self, request: RunRequest, *, hud_api_url: str | None = None) -> dict:
        if request.allow_human_takeover and request.mode != "live":
            raise ValueError("Human takeover requires a single-player live run")
        if request.replay_gui and request.mode != "replay":
            raise ValueError("replay_gui requires replay mode")
        run_id = uuid4().hex
        registry = registry_snapshot()
        agent, config = self._agent_and_config(request, registry)
        if config is not None:
            ensure_character(agent, config.character)
        live = request.mode == "live"
        visible = live or request.replay_gui
        persistent = visible and self.native_desktop
        with self._lock:
            generation = self._host_generation
            host = self._host if persistent else None
            if persistent and self._host_state != "ready":
                raise self._host_unavailable()
        profile = self.profile
        if visible and (self.native_desktop or request.replay_gui):
            profile = replace(profile, arena_embed=True)

        def emit(kind: str, fields: dict):
            self.hub.broadcast(kind, {"run_id": run_id, **fields})

        callbacks = RunCallbacks(
            on_run_meta=lambda fields: self._run_ready(run_id, fields),
            on_state_snapshot=lambda fields: self._state_snapshot(run_id, fields),
            on_thinking=lambda fields: emit("thinking_delta", fields),
            on_decision_committed=lambda fields: emit("decision_committed", fields),
            on_call_log=lambda fields: emit("call_log_append", fields),
            on_deck_relic_diff=lambda fields: emit("deck_relic_diff", fields),
            on_ui_events=self.layout.handle_ui_events if live and self.layout else None,
            on_client_changed=(lambda client: self._live_client(run_id, client))
            if live and self.layout
            else None,
            on_drift_alert=lambda fields: emit("drift_alert", fields),
            on_control_changed=lambda fields: self._control_feedback(run_id, fields),
            on_run_finished=lambda fields: self._finish_run(run_id, fields),
            on_host_state=lambda fields: self.set_host_state(generation, **fields),
        )
        source = (
            self._replay_source(request.trace_path) if request.mode == "replay" else {}
        )
        if source and not source["replayable"]:
            raise ValueError("Source run is ineligible for replay")
        algorithm = (
            self._algorithm_metadata(source or agent.header.get("algorithm") or {})
            if request.mode == "replay"
            else algorithm_metadata(
                request.agent_config.resolve_spec(registry).id, registry
            )
        )
        if request.mode != "replay":
            spec = request.agent_config.resolve_spec(registry)
            if spec.kind != "llm":
                algorithm["algorithm_params"] = (
                    spec.default_params | request.agent_config.params
                )
            elif isinstance(agent, LLMAgent):
                algorithm["model"] = agent.model
        hud_meta = {
            "agent": algorithm.get("algorithm_name") or "回放",
            "algorithmId": algorithm.get("algorithm_id"),
            "algorithmName": algorithm.get("algorithm_name"),
            "color": algorithm.get("color"),
            "isLlm": algorithm.get("is_llm", False),
            **(
                {"model": model_name}
                if (model_name := getattr(agent, "model", None) or source.get("model"))
                else {}
            ),
        }
        if hud_api_url:
            hud_meta["leaderboardApi"] = hud_api_url
        if name := source.get("name"):
            hud_meta["participant"] = name

        runner = RunOrchestrator(
            agent,
            profile=profile,
            config=config,
            trace_dir=self.trace_dir,
            headless=not visible,
            companion_config=request.companion_config
            if request.mode == "live"
            else None,
            event_context={"run_id": run_id},
            speed=request.speed,
            pacing=request.pacing,
            callbacks=callbacks,
            allow_human_takeover=request.allow_human_takeover,
            start_paused=request.start_paused,
            hold_on_end=request.hold_on_end,
            hud_meta=hud_meta,
            algorithm_meta=algorithm,
            hud_win_rates=lambda: summarize(self.trace_dir, leaderboard_only=True)[
                "entries"
            ],
            hud_leaderboard=lambda observation, steps: self._leaderboard(
                runner.config.seed, run_id, observation, steps, source
            ),
            persistent_host=host,
        )
        run = _Run(
            run_id,
            runner,
            {
                "run_id": run_id,
                "mode": request.mode,
                "revision": 1,
                "status": "starting",
                "started_at": timestamp(),
                "replay_gui": request.replay_gui,
                "seed": runner.config.seed,
                "character": runner.config.character,
                "ascension": runner.config.ascension,
                "speed": request.speed,
                "pacing": runner.pacing,
                "paused": request.start_paused,
                "allow_human_takeover": request.allow_human_takeover,
                "agent": "replay"
                if request.mode == "replay"
                else request.agent_config.type,
                **algorithm,
            },
        )
        if request.trace_path is not None:
            run.data["source_trace_path"] = str(request.trace_path.resolve())
        if isinstance(agent, LLMAgent):
            run.data["model"] = agent.model
        run.thread = Thread(
            name=f"arena-{run_id}",
            target=self._execute,
            args=(run, request.max_decisions),
            daemon=True,
        )
        with self._lock:
            if self._closing or persistent in self._active:
                raise RunConflict(
                    "Arena is closing" if self._closing else "A run is already active"
                )
            if persistent and (
                generation != self._host_generation or self._host_state != "ready"
            ):
                raise self._host_unavailable()
            self._records[run_id] = run.data
            try:
                self._history.save(self._records)
            except OSError:
                del self._records[run_id]
                raise
            self._active[persistent] = run
            self._workers[run_id] = run
            emit("run_meta", run.data)
            try:
                run.thread.start()
            except RuntimeError as error:
                self._workers.pop(run_id)
                self._finish_locked(run, {"status": "failed", "error": str(error)})
                raise
            return dict(run.data)

    def _host_unavailable(self) -> RunConflict:
        detail = self._host_error or self._host_state
        return RunConflict(f"Persistent Arena host is unavailable ({detail})")

    @staticmethod
    def _algorithm_metadata(row: dict) -> dict:
        agent_config = row.get("agent_config") or {}
        algorithm_id = (
            row.get("algorithm_id")
            or agent_config.get("algorithm_id")
            or row.get("agent", "")
        )
        return {
            **algorithm_metadata(algorithm_id),
            **{
                key: row[key]
                for key in ("algorithm_id", "algorithm_name", "color", "is_llm")
                if key in row
            },
        }

    def _replay_source(self, trace_path: Path) -> dict:
        path = trace_path.resolve()
        with self._lock:
            for row in self._records.values():
                trace = row.get("trace_path")
                if (
                    trace
                    and row.get("mode") != "replay"
                    and Path(trace).resolve() == path
                ):
                    return {**row, **result_qualification(row)}
        source = self.tournaments.trace_source(path)
        return {**source, **result_qualification(source)} if source else {}

    def _leaderboard(
        self,
        seed: str,
        current_run_id: str | None = None,
        observation: dict | None = None,
        steps: int = 0,
        source: dict | None = None,
    ) -> list[dict]:
        source = source or {}
        excluded = {current_run_id, source.get("run_id")}
        with self._lock:
            records = [
                dict(row)
                for row in self._records.values()
                if row.get("seed") == seed and row.get("mode") != "replay"
            ]
            current = dict(self._records.get(current_run_id, {}))
        records.extend(self.tournaments.scores(seed))
        for row in records:
            state = row.get("state") or {}
            row.setdefault("floor", state.get("totalFloor"))
            row.setdefault("hp", (state.get("player") or {}).get("hp"))
            row.setdefault("bosses", state.get("bossesDefeated", row.get("bosses", 0)))
            if (
                row.get("floor") is not None
                and not row.get("terminal")
                and row.get("status") in ACTIVE_STATUSES
            ):
                row["terminal"] = {
                    "totalFloor": row["floor"],
                    "bossesDefeated": row.get("bosses", 0),
                    "hpBeforeKill": row.get("hp"),
                }
                row["is_live"] = True
        historical = [
            row
            for row in records
            if row["run_id"] not in excluded
            and (row.get("terminal") or {}).get("totalFloor") is not None
            and (
                result_qualification(row, check_trace=False)["competitive"]
                or row.get("is_live")
                and result_qualification(row, check_trace=False)["strict"]
            )
            and all(
                row.get(key) == (source.get(key) if key in source else current.get(key))
                for key in ("character", "ascension")
                if key in source or key in current
            )
        ]
        rows = [{**row, "participant_id": row["run_id"]} for row in historical]
        floor = 0
        if current_run_id is not None and (current or observation is not None):
            observation = (
                observation if observation is not None else current.get("state") or {}
            )
            player = observation.get("player") or {}
            terminal = observation.get("terminal") or {}
            floor = observation.get("totalFloor") or 0
            rows.append(
                {
                    **current,
                    **source,
                    "run_id": current_run_id,
                    "participant_id": current_run_id,
                    "status": "running",
                    "is_live": True,
                    "decisions": steps,
                    "terminal": {
                        "totalFloor": floor,
                        "bossesDefeated": observation.get(
                            "bossesDefeated", terminal.get("bossesDefeated", 0)
                        ),
                        "hpBeforeKill": player.get("hp", terminal.get("hpBeforeKill")),
                    },
                }
            )
        board = []
        preferred = set()
        for row in rank_results(rows):
            current = row["run_id"] == current_run_id
            result = row["terminal"]
            metadata = self._algorithm_metadata(row)
            delta = result["totalFloor"] - floor
            name = (
                row.get("name")
                or metadata.get("algorithm_name")
                or row.get("model")
                or row.get("agent")
                or "选手"
            )
            if current or (
                source.get("tournament_id")
                and row.get("tournament_id") == source["tournament_id"]
            ):
                preferred.add(row["rank"])
            board.append(
                {
                    "agent": name[:80],
                    "algorithmName": (metadata.get("algorithm_name") or name)[:80],
                    "algorithmId": metadata.get("algorithm_id"),
                    "algorithm_name": metadata.get("algorithm_name"),
                    "color": metadata.get("color", "#94a3b8"),
                    "floor": result["totalFloor"],
                    "bosses": result.get("bossesDefeated") or 0,
                    "hp": result.get("hpBeforeKill"),
                    "outcome": result.get("outcome"),
                    "rank": row["rank"],
                    "isCurrent": current,
                    "status": row["status"],
                    "deltaFloor": delta if current_run_id else None,
                    "statusLabel": (
                        "当前" if current else f"{delta:+d} 层" if delta else "同层"
                    )
                    if current_run_id
                    else "",
                }
            )
        if len(board) > 32:
            selected = sorted(
                board, key=lambda row: (row["rank"] not in preferred, row["rank"])
            )[:32]
            return sorted(selected, key=lambda row: row["rank"])
        return board

    def _control_feedback(self, run_id: str, fields: dict) -> None:
        with self._lock:
            run = self._active_run(run_id)
            if run is None or run.id != run_id:
                return
            run.data.update(fields)
            run.data["revision"] = run.data.get("revision", 0) + 1
            if "paused" in fields and run.data["status"] in {"paused", "running"}:
                run.data["status"] = "paused" if fields["paused"] else "running"
            self.hub.broadcast(
                "run_meta",
                {key: value for key, value in run.data.items() if key != "state"},
            )

    def _live_client(self, run_id: str, client: Protocol04Client | None) -> None:
        assert self.layout is not None
        if client is None:
            self.layout.detach()
            return
        try:
            native_hud = "hud_push" in getattr(client, "identity", {}).get(
                "capabilities", ()
            )
            self.layout.attach(
                client,
                run_id=run_id,
                initial_mode="fullscreen" if native_hud else "split",
            )
        except LayoutError as error:
            logger.warning("Initial game window placement failed: %s", error)
            self.hub.broadcast("layout_changed", {**error.state, "source": "run_start"})

    def _run_ready(self, run_id: str, fields: dict) -> None:
        with self._lock:
            data = self._records[run_id]
            data.update(fields)
            data["revision"] = data.get("revision", 0) + 1
            if data["status"] != "aborting":
                data["status"] = "paused" if data["paused"] else "running"
            self._history.save(self._records)
            self.hub.broadcast("run_meta", dict(data))

    def _state_snapshot(self, run_id: str, observation: dict) -> None:
        with self._lock:
            data = self._records[run_id]
            data["revision"] = data.get("revision", 0) + 1
            data["state"] = observation
            if observation.get("totalFloor") is not None:
                data["floor"] = observation["totalFloor"]
            self.hub.broadcast(
                "state_snapshot",
                {"run_id": run_id, "state": observation, "revision": data["revision"]},
            )

    def _finish_locked(self, run: _Run, fields: dict) -> None:
        fields = {**fields, "finished_at": timestamp(), "paused": False}
        run.data.update(fields)
        fields.update(result_qualification(run.data))
        fields["seed"] = run.data.get("seed")
        fields["revision"] = run.data.get("revision", 0) + 1
        run.data.update(fields)
        try:
            self._history.save(self._records)
        except OSError as error:
            logger.error("Could not persist run %s: %s", run.id, error)
            fields["history_error"] = str(error)
            run.data.update(fields)
        del self._active[run.runner.persistent_host is not None]
        self.hub.broadcast("run_finished", {"run_id": run.id, **fields})

    def _finish_run(self, run_id: str, fields: dict) -> None:
        with self._lock:
            if run := self._active_run(run_id):
                self._finish_locked(run, fields)

    def _execute(self, run: _Run, max_decisions: int | None) -> None:
        try:
            with self._lock:
                if self._closing or run.data["status"] == "aborting":
                    self._finish_locked(run, {"status": "aborted"})
                    return
            run.runner.run(max_decisions=max_decisions)
        except InterruptedError:
            self._finish_run(run.id, {"status": "aborted"})
        except Exception as error:
            logger.error("Run %s failed: %s", run.id, error)
            status = "timeout" if isinstance(error, TimeoutError) else "failed"
            self._finish_run(run.id, {"status": status, "error": str(error)})
        finally:
            with self._lock:
                self._workers.pop(run.id, None)

    def control(self, run_id: str, request: RunControl) -> dict:
        with self._lock:
            data = self._records[run_id]
            run = self._active_run(run_id)
            if run is None:
                worker = self._workers.get(run_id)
                if (
                    request.action == "abort"
                    and self._host_state == "awaiting_return"
                    and worker is not None
                    and worker.runner.persistent_host is self._host
                    and data["status"] == "completed"
                ):
                    worker.runner.abort()
                    return {key: value for key, value in data.items() if key != "state"}
                raise RunConflict("Run is no longer accepting controls")
            if data["status"] == "aborting":
                raise RunConflict("Run is no longer accepting controls")
            if request.action in {"takeover.enter", "takeover.exit"}:
                run.runner.request_takeover(request.action)
            elif request.action == "step":
                if not run.runner.step_once():
                    raise RunConflict("Single step requires an active native HUD")
                run.data["paused"] = True
                if run.data["status"] != "starting":
                    run.data["status"] = "paused"
            elif request.action == "toggle_choice_pause":
                fields = run.runner.toggle_choice_pause()
                if not fields:
                    raise RunConflict("Choice pause requires an active native HUD")
                run.data.update(fields)
                if run.data["status"] != "starting":
                    run.data["status"] = "paused" if fields["paused"] else "running"
            elif request.action == "abort":
                run.runner.abort()
                run.data["status"] = "aborting"
            elif request.action == "speed":
                if request.speed is None:
                    raise ValueError("A speed value is required")
                run.runner.set_speed(request.speed)
                run.data["speed"] = request.speed
            elif request.action == "set_pacing":
                if request.pacing is None:
                    raise ValueError("A pacing profile is required")
                run.data["pacing"] = run.runner.set_pacing(request.pacing)
            elif request.action in {"pause", "resume"}:
                paused = request.action == "pause"
                (run.runner.pause if paused else run.runner.resume)()
                run.data["paused"] = paused
                if run.data["status"] != "starting":
                    run.data["status"] = "paused" if paused else "running"
            run.data["revision"] = run.data.get("revision", 0) + 1
            fields = {key: value for key, value in run.data.items() if key != "state"}
            self.hub.broadcast("run_meta", fields)
            return fields

    def system_hotkey(self, mode: LayoutMode = "split") -> dict:
        assert self.layout is not None
        return self.layout.system_hotkey(mode)

    def shutdown(self) -> None:
        with self._lock:
            self._closing = True
            self._host_state = "closed"
            self._host = None
            active = list(self._workers.values())
        for run in active:
            run.runner.abort()
        self.tournaments.request_shutdown()
        for run in active:
            if run.runner.persistent_host is None:
                try:
                    run.runner.terminate()
                except (OSError, RuntimeError) as error:
                    logger.warning("Could not reap run %s: %s", run.id, error)
        deadline = time.monotonic() + SHUTDOWN_TIMEOUT
        for run in active:
            run.thread.join(timeout=max(0, deadline - time.monotonic()))
            if run.thread.is_alive():
                logger.warning(
                    "Run %s did not exit within the shutdown deadline", run.id
                )
        self.tournaments.shutdown()
