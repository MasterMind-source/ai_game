from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from threading import Event, RLock
from time import time
from typing import Any
from uuid import uuid4

from ..agents.registry import AlgorithmRegistry
from ..agents.replay import ReplayAgent
from ..native_hud import HUDPublisher
from ..rpc import HostConfig, Runtime
from ..rpc.config import ROOT
from ..runner import RunCancelled, RunOrchestrator
from ..tournament import TournamentRequest, rank_results, run_tournament
from ..tournament.ranking import run_result
from .history import ACTIVE, History


class Conflict(RuntimeError):
    pass


class ArenaManager:
    def __init__(self, trace_dir: Path = ROOT / "data/traces", *,
                 host_config: HostConfig = HostConfig(), desktop: bool = False):
        self.trace_dir = trace_dir.resolve()
        self.host_config = host_config
        self.desktop = desktop
        self.registry = AlgorithmRegistry()
        self.history = History(self.trace_dir / "history.json")
        self._lock = RLock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="arena-console")
        self._cancel = Event()
        self._foreground: str | None = None
        self._ready_for_live = Event()
        self._runners: dict[str, RunOrchestrator] = {}
        self._tournament_cancels: dict[str, Event] = {}
        self._hud: dict[str, tuple[int, dict]] = {}
        self._revision = 0

    def _records(self, kind: str) -> dict[str, dict]:
        return self.history.data[kind]

    def list_records(self, kind: str) -> list[dict]:
        with self._lock:
            return deepcopy(list(reversed(self._records(kind).values())))

    def get(self, kind: str, record_id: str) -> dict:
        with self._lock:
            return deepcopy(self._records(kind)[record_id])

    def _update(self, kind: str, record_id: str, **changes: Any) -> None:
        with self._lock:
            self._records(kind)[record_id].update(changes)
            self.history.save()

    def _create(self, kind: str, record_id: str, fields: dict) -> dict:
        if self._cancel.is_set():
            raise Conflict("server is stopping")
        record = {"id": record_id, "status": "queued", "created_at": time(), **fields}
        self._records(kind)[record_id] = record
        try:
            self.history.save()
        except Exception:
            del self._records(kind)[record_id]
            raise
        return deepcopy(record)

    def foreground_run(self) -> str | None:
        with self._lock:
            return self._foreground

    def release_foreground(self, run_id: str) -> None:
        with self._lock:
            if self._foreground == run_id:
                self._ready_for_live.set()

    def _publish(self, run_id: str, snapshot: dict) -> None:
        with self._lock:
            self._revision += 1
            self._hud.pop(run_id, None)
            self._hud[run_id] = (self._revision, snapshot)
            if len(self._hud) > 64:
                del self._hud[next(iter(self._hud))]

    def hud_updates(self, since: int, run_id: str | None) -> tuple[int, list[dict]]:
        with self._lock:
            updates = [
                {"type": "hud.push", "run_id": key, "payload": payload}
                for key, (revision, payload) in self._hud.items()
                if revision > since and (run_id is None or key == run_id)
            ]
            return self._revision, updates

    def leaderboard(self, seed: str | None = None) -> list[dict]:
        with self._lock:
            results = [record["result"] for record in self._records("runs").values()
                       if record["status"] == "completed" and "result" in record]
            for record in self._records("tournaments").values():
                if record["status"] == "completed":
                    results.extend({**row, "id": f"{record['id']}/{row['id']}"}
                                   for row in record["report"]["results"])
            groups: dict[str, list[dict]] = {}
            for row in results:
                if seed is None or seed == row["seed"]:
                    groups.setdefault(row["seed"], []).append(row)
            return deepcopy([row for key in sorted(groups) for row in rank_results(groups[key])])

    def start_run(self, *, agent_id: str, config: dict, pace: str, foreground: bool,
                  max_decisions: int | None = None, allow_human_takeover: bool = False,
                  replay_path: Path | None = None) -> dict:
        if replay_path is None:
            try:
                spec = self.registry.get_algorithm(agent_id)
            except KeyError as exc:
                raise ValueError(f"unknown algorithm: {agent_id}") from exc
            if not spec.available or spec.kind != "algorithm":
                raise ValueError("expected an available algorithm")
            agent = self.registry.create_agent(agent_id)
        else:
            agent = ReplayAgent(replay_path)
            config = agent.header["run"]
        run_id = uuid4().hex
        if foreground and not self.desktop:
            raise Conflict("foreground runs require the desktop supervisor")
        trace_path = self.trace_dir / f"{run_id}.jsonl"
        runtime = self.host_config.runtime if replay_path is None else Runtime(
            agent.header["runtime"]["runtime"]
        )
        host = replace(self.host_config, runtime=runtime, mode="run",
                       headless=self.host_config.headless or not foreground,
                       no_sleep=self.host_config.headless or not foreground)
        hud = HUDPublisher(native=foreground, callback=lambda payload: self._publish(run_id, payload),
                           leaderboard=self.leaderboard)
        runner = RunOrchestrator(host, pace=pace, hud=hud, cancel=self._cancel)

        def execute() -> None:
            try:
                if foreground:
                    self._ready_for_live.wait()
                self._update("runs", run_id, status="running")
                terminal = runner.run(agent, **config, trace_path=trace_path,
                                      max_actions=max_decisions,
                                      allow_human_takeover=allow_human_takeover)
                result = {"id": run_id, "agent": agent_id, "seed": config["seed"],
                          "status": "completed", **run_result(terminal)}
                self._update("runs", run_id, status="completed", result=result)
            except RunCancelled:
                self._update("runs", run_id, status="cancelled")
            except TimeoutError as exc:
                self._update("runs", run_id, status="timeout", error=str(exc)[:2048])
            except Exception as exc:
                self._update("runs", run_id, status="crash", error=str(exc)[:2048])
            finally:
                with self._lock:
                    self._runners.pop(run_id, None)
                    if self._foreground == run_id:
                        self._foreground = None

        with self._lock:
            if foreground and self._foreground is not None:
                raise Conflict("a foreground run is already active")
            record = self._create("runs", run_id, {
                "agent": agent_id, "seed": config["seed"], "config": config,
                "trace": trace_path.name, "foreground": foreground, "replay": replay_path is not None,
            })
            if foreground:
                self._ready_for_live.clear()
                self._foreground = run_id
            self._runners[run_id] = runner
            self._pool.submit(execute)
            return record

    def control(self, run_id: str, command: str, value: Any) -> dict:
        with self._lock:
            record = self._records("runs")[run_id]
            if record["status"] not in ACTIVE:
                raise Conflict("run is no longer active")
            self._runners[run_id].control(command, value)
            return {"accepted": True, "id": run_id, "command": command}

    def start_tournament(self, request: TournamentRequest) -> dict:
        request.validate(self.registry)
        tournament_id = uuid4().hex
        cancel = Event()

        def execute() -> None:
            try:
                self._update("tournaments", tournament_id, status="running")
                report = run_tournament(request, self.trace_dir / "tournaments" / tournament_id,
                                        host_config=self.host_config, cancel=cancel, registry=self.registry)
                self._update("tournaments", tournament_id,
                             status=report["status"], report=report)
            except Exception as exc:
                self._update("tournaments", tournament_id, status="crash", error=str(exc)[:2048])
            finally:
                with self._lock:
                    self._tournament_cancels.pop(tournament_id, None)

        with self._lock:
            record = self._create("tournaments", tournament_id, {"request": asdict(request)})
            self._tournament_cancels[tournament_id] = cancel
            self._pool.submit(execute)
            return record

    def cancel_tournament(self, tournament_id: str) -> dict:
        with self._lock:
            record = self._records("tournaments")[tournament_id]
            if record["status"] not in ACTIVE:
                raise Conflict("tournament is no longer active")
            self._tournament_cancels[tournament_id].set()
            return {"accepted": True, "id": tournament_id}

    def shutdown(self) -> None:
        with self._lock:
            self._cancel.set()
            self._ready_for_live.set()
            for cancel in self._tournament_cancels.values():
                cancel.set()
        self._pool.shutdown(wait=True)
        self.history.close()
