"""Tournament matrices with independent headless processes and durable results."""

from __future__ import annotations

import json
import logging
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import UTC, datetime
from itertools import product
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock, Thread
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from ..agents.config import AgentConfig
from ..agents.registry import registry_snapshot
from ..results import result_qualification
from ..agents.spirenet import ensure_character
from ..rpc.config import PlatformProfile, RunConfig
from ..runner import SHUTDOWN_TIMEOUT, RunCallbacks, RunOrchestrator
from ..trace import file_hash, template_hashes
from ..trace.timeline import (
    FILENAME as TIMELINE_FILENAME,
    RecordingTimeline,
    write_json,
)
from .ranking import (
    MATRIX_RANKING_RULE_VERSION,
    RANKING_RULE_VERSION,
    SCHEMA_VERSION,
    ScoringRule,
)
from .ranking import rank_results as rank_results
from .ranking import recalculate_standings as recalculate_standings
from .ranking import recompute_standings as recompute_standings
from .ranking import verify_standings as verify_standings
from .seed_pools import SeedPoolStore, Seeds, unique

logger = logging.getLogger(__name__)
MAX_CONCURRENCY = 4
MAX_MATCHES = 512
ACTIVE = frozenset({"queued", "running", "cancelling"})


# Protocol 0.4 start capabilities from ModelDb and SimHost.TryStartConfig.
CHARACTERS = frozenset(
    {"IRONCLAD", "SILENT", "REGENT", "NECROBINDER", "DEFECT", "FOOL"}
)
DEFAULT_ACTS = ("OVERGROWTH", "HIVE", "GLORY")
ACTS = frozenset((*DEFAULT_ACTS, "UNDERDOCKS"))
ROOMS = (
    "unassigned",
    "Monster",
    "Elite",
    "Boss",
    "Treasure",
    "Shop",
    "Event",
    "RestSite",
)


def _canonical_model(value: str, category: str, entries: frozenset[str]) -> str:
    value = value.strip().upper()
    for prefix in (f"{category}.", f"{category}_MODEL."):
        value = value.removeprefix(prefix)
    if value not in entries:
        raise ValueError(f"Invalid {category.lower()}: {value}")
    return value


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class TournamentAgent(AgentConfig):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Agent name cannot be blank")
        return value.strip()


class TournamentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["same_seed", "multi_seed", "ascension_ladder", "custom"] = (
        "same_seed"
    )
    seed: str | None = Field(default=None, min_length=1, max_length=128)
    seeds: Seeds | None = None
    seed_pool_id: str | None = Field(default=None, min_length=1, max_length=80)
    character: str = Field(default="IRONCLAD", min_length=1, max_length=64)
    characters: (
        Annotated[
            list[
                Annotated[
                    str,
                    StringConstraints(
                        strip_whitespace=True, min_length=1, max_length=64
                    ),
                ]
            ],
            Field(min_length=1, max_length=16),
            AfterValidator(unique),
        ]
        | None
    ) = None
    act: str = Field(default="OVERGROWTH", min_length=1, max_length=64)
    ascension: int = Field(default=0, ge=0, le=10)
    ascensions: (
        Annotated[
            list[Annotated[int, Field(ge=0, le=10)]],
            Field(min_length=1, max_length=11),
            AfterValidator(unique),
        ]
        | None
    ) = None
    scoring_rule: ScoringRule = Field(default_factory=ScoringRule)
    start_room_mode: str = Field(default="unassigned", min_length=1, max_length=32)
    enable_spire_bridge: bool = False
    max_decisions: int | None = Field(default=None, ge=0)
    per_run_timeout_sec: float = Field(default=600, gt=0, le=7200)
    concurrency: int = Field(default=2, ge=1, le=MAX_CONCURRENCY)
    agents: list[TournamentAgent] = Field(min_length=2, max_length=32)

    @field_validator("character", "characters")
    @classmethod
    def normalize_character(cls, value):
        if isinstance(value, list):
            return unique(
                [_canonical_model(item, "CHARACTER", CHARACTERS) for item in value]
            )
        if value is not None:
            return _canonical_model(value, "CHARACTER", CHARACTERS)
        return None

    @field_validator("act", mode="before")
    @classmethod
    def normalize_act(cls, value):
        if isinstance(value, (str, int)):
            text = str(value).strip()
            if text in {"0", "1", "2"}:
                return DEFAULT_ACTS[int(text)]
            return _canonical_model(text, "ACT", ACTS)
        return value

    @field_validator("start_room_mode")
    @classmethod
    def normalize_room(cls, value):
        for room in ROOMS:
            if room.lower() == value.strip().lower():
                return room
        raise ValueError(f"Invalid start_room_mode: {value}")

    @field_validator("seed")
    @classmethod
    def nonempty_seed(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Tournament seed cannot be blank")
        return value

    @field_validator("agents")
    @classmethod
    def unique_names(cls, agents: list[TournamentAgent]) -> list[TournamentAgent]:
        if len({agent.name for agent in agents}) != len(agents):
            raise ValueError("Tournament agent names must be unique")
        return agents

    @model_validator(mode="after")
    def validate_format(self):
        if (
            sum(
                value is not None
                for value in (self.seed, self.seeds, self.seed_pool_id)
            )
            != 1
        ):
            raise ValueError("Supply exactly one of seed, seeds, or seed_pool_id")
        if self.format == "same_seed" and self.seed is None:
            raise ValueError("same_seed requires seed")
        if self.format == "multi_seed" and self.seed is not None:
            raise ValueError("multi_seed requires seeds or seed_pool_id")
        if self.format == "ascension_ladder" and self.ascensions is None:
            raise ValueError("ascension_ladder requires ascensions")
        if self.ascensions is not None and self.format not in {
            "ascension_ladder",
            "custom",
        }:
            raise ValueError("Only ladder and custom tournaments accept ascensions")
        if self.characters is not None and self.format != "custom":
            raise ValueError("Only custom tournaments accept characters")
        return self

    def validate_matrix(self, store: SeedPoolStore) -> list[str]:
        if self.seed_pool_id is not None:
            try:
                seeds = store.get(self.seed_pool_id)["seeds"]
            except KeyError as error:
                raise ValueError("Unknown seed_pool_id") from error
        else:
            seeds = self.seeds if self.seed is None else [self.seed]
        total = (
            len(self.agents)
            * len(seeds)
            * len(self.ascensions or [self.ascension])
            * len(self.characters or [self.character])
        )
        if total > MAX_MATCHES:
            raise ValueError(f"Tournament has {total} matches; limit is {MAX_MATCHES}")
        return seeds


def progress(rows: list[dict]) -> dict:
    active = [
        {
            key: row[key]
            for key in (
                "run_id",
                "entrant_id",
                "name",
                "seed",
                "ascension",
                "character",
            )
            if key in row
        }
        for row in rows
        if row["status"] == "running"
    ]
    scored = [
        row
        for row in rows
        if result_qualification(row, check_trace=False)["competitive"]
    ]
    wins = sum(
        (row.get("terminal") or {}).get("outcome") == "victory" for row in scored
    )
    return {
        "wins": wins,
        "losses": len(scored) - wins,
        "win_rate": wins / len(scored) if scored else 0,
        "average_floor": sum(row.get("floor") or 0 for row in scored) / len(scored)
        if scored
        else 0,
        "average_bosses": sum(row.get("bosses") or 0 for row in scored) / len(scored)
        if scored
        else 0,
        "total_matches": len(rows),
        "completed_matches": sum(row["status"] not in ACTIVE for row in rows),
        "active_matches": active,
    }


class TournamentService:
    def __init__(
        self,
        profile: PlatformProfile,
        trace_dir: Path,
        hub,
        *,
        concurrency_limit=MAX_CONCURRENCY,
        seed_pools: SeedPoolStore | None = None,
    ):
        if not 1 <= concurrency_limit <= MAX_CONCURRENCY:
            raise ValueError(f"Concurrency limit must be from 1 to {MAX_CONCURRENCY}")
        self.profile, self.hub = profile, hub
        self.seed_pools = (
            seed_pools if seed_pools is not None else SeedPoolStore(trace_dir)
        )
        self.directory = trace_dir / "tournaments"
        self.history_path = self.directory / "history.json"
        for path in (self.directory, self.history_path):
            self.profile.check_output_path(path)
        self._slots = BoundedSemaphore(concurrency_limit)
        self.concurrency_limit = concurrency_limit
        self._lock = Lock()
        self._closing = False
        self._records = {}
        self._last_publish = {}
        self._active: dict[str, tuple[Event, Thread]] = {}
        try:
            saved = json.loads(self.history_path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                raise ValueError("Expected a tournament index object")
        except FileNotFoundError:
            saved = {}
        except (OSError, ValueError) as error:
            logger.warning(
                "Could not read tournament index %s: %s", self.history_path, error
            )
            saved = {}
        recovered = False
        for key, record in saved.items():
            if (
                not isinstance(record, dict)
                or record.get("tournament_id") != key
                or Path(key).name != key
                or key in {".", ".."}
                or not isinstance(record.get("status"), str)
                or not isinstance(record.get("participants"), list)
            ):
                logger.warning(
                    "Skipping malformed tournament %s in %s", key, self.history_path
                )
                continue
            revision = record.get("revision", 0)
            record["revision"] = (
                revision if type(revision) is int and revision >= 0 else 0
            )
            record["participants"] = [
                row for row in record["participants"] if self._valid_row(row, key)
            ]
            self._records[key] = record
            if record["status"] in ACTIVE:
                try:
                    self._recover(record)
                except (OSError, ValueError, KeyError, TypeError) as error:
                    logger.warning(
                        "Could not finalize recovered tournament %s: %s", key, error
                    )
                    record.update(
                        status="failed", error="Tournament recovery incomplete"
                    )
                recovered = True
            self._publish(record)
            for row in record["participants"]:
                if row.get("run_id"):
                    self._publish_run("run_finished", record, row)
        if recovered:
            try:
                self._save()
            except (OSError, ValueError) as error:
                logger.warning("Could not save recovered tournaments: %s", error)

    @staticmethod
    def _valid_row(row, tournament_id):
        valid = (
            isinstance(row, dict)
            and isinstance(row.get("status"), str)
            and isinstance(row.get("participant_id"), str)
            and (row.get("run_id") is None or isinstance(row["run_id"], str))
            and (row.get("terminal") is None or isinstance(row["terminal"], dict))
        )
        if not valid:
            logger.warning("Skipping malformed match in tournament %s", tournament_id)
        return valid

    def _save(self):
        write_json(self.history_path, self._records)

    @staticmethod
    def _match_summary(row, *, match_list=False):
        summary = {
            key: value[: 128 if key == "seed" else 48]
            if isinstance(value, str)
            else value
            for key in (
                "run_id",
                "participant_id",
                "entrant_id",
                "name",
                "agent",
                "algorithm_id",
                "algorithm_name",
                "color",
                "seed",
                "character",
                "ascension",
                "status",
                "floor",
                "bosses",
                "hp",
                "decisions",
                "rank",
                "total_score",
                "wins",
                "win_rate",
                "average_floor",
                "highest_floor",
                "total_bosses",
                "highest_cleared_ascension",
                "scored_matches",
                "total_matches",
                "average_elapsed_ms",
                "average_decision_ms",
                "avg_decision_ms",
                "revision",
            )
            if (value := row.get(key)) is not None
            and isinstance(value, (str, int, float))
        }
        if match_list:
            for key in ("name", "algorithm_name", "algorithm_id", "agent", "color"):
                summary.pop(key, None)
        qualification = result_qualification(row)
        summary["replayable"] = qualification["replayable"]
        if isinstance(terminal := row.get("terminal"), dict) and terminal:
            summary["terminal"] = {
                key: terminal[key]
                for key in ("outcome", "totalFloor", "bossesDefeated", "hpBeforeKill")
                if key in terminal
            }
        return summary

    def _publish_run(self, kind, record, row):
        self.hub.broadcast(
            kind,
            {
                **self._match_summary(row),
                "tournament_id": record["tournament_id"],
                "revision": record.get("revision", 0),
            },
        )

    def _publish(self, record, *, force=True):
        now = time.monotonic()
        tournament_id = record["tournament_id"]
        if not force and now - self._last_publish.get(tournament_id, -1) < 0.5:
            return
        self._last_publish[tournament_id] = now
        record["revision"] = record.get("revision", 0) + 1
        self.hub.broadcast("tournament_update", self._summary(record))

    def _summary(self, record):
        fields = {
            key: record[key]
            for key in (
                "tournament_id",
                "format",
                "character",
                "ascension",
                "status",
                "seed",
                "created_at",
                "completed_at",
                "report_path",
                "timeline_path",
                "revision",
            )
            if key in record
        }
        rows = record.get("participants", [])
        fields["participants"] = [
            self._match_summary(row, match_list=True) for row in rows
        ]
        fields["standings"] = [
            self._match_summary(row) for row in self._standings(record, rows)
        ]
        return {**fields, **progress(rows)}

    @staticmethod
    def _standings(record: dict, rows: list[dict]) -> list[dict]:
        if record["status"] in ACTIVE:
            try:
                return recompute_standings({**record, "matches": rows})
            except (KeyError, TypeError, ValueError) as error:
                logger.warning(
                    "Could not rank tournament %s: %s", record["tournament_id"], error
                )
                return []
        return [row for row in record.get("standings") or [] if isinstance(row, dict)]

    def _view(self, record: dict) -> dict:
        participants = record.get("participants", [])
        rows = [{**row, **result_qualification(row)} for row in participants]
        replayability = {row.get("run_id"): row["replayable"] for row in rows}
        standings = [
            {**row, "replayable": replayability[row["run_id"]]}
            if row.get("run_id") in replayability and row.get("run_id")
            else row
            for row in self._standings(record, participants)
        ]
        return deepcopy(
            {
                **record,
                "participants": rows,
                "matches": rows,
                **progress(rows),
                "standings": standings,
            }
        )

    def create(self, request: TournamentRequest) -> dict:
        if request.concurrency > self.concurrency_limit:
            raise ValueError(f"Concurrency limit is {self.concurrency_limit}")
        seeds = request.validate_matrix(self.seed_pools)
        ascensions = request.ascensions or [request.ascension]
        characters = request.characters or [request.character]
        entrants = []
        matches = []
        jobs = []
        registry = registry_snapshot()
        for index, entry in enumerate(request.agents):
            entrant_id = f"{index:03d}"
            spec = entry.resolve_spec(registry)
            entrant = {
                "entrant_id": entrant_id,
                "name": entry.name,
                "agent": entry.type,
                "algorithm_id": spec.id,
                "algorithm_name": spec.display_name,
                "algorithm_version": spec.version,
                "implementation_sha256": spec.implementation_sha256,
                "color": spec.color,
                "is_llm": spec.kind == "llm",
                "agent_config": entry.model_dump(
                    include={"type", "model", "algorithm_id", "params"}
                    if spec.kind != "llm"
                    else {"type", "model", "algorithm_id"}
                ),
            }
            if spec.kind != "llm":
                entrant["agent_config"]["params"] = spec.default_params | entry.params
            entrants.append(entrant)
        for leg, (seed, ascension, character) in enumerate(
            product(seeds, ascensions, characters)
        ):
            for entrant, entry in zip(entrants, request.agents, strict=True):
                entrant_id = entrant["entrant_id"]
                agent = entry.build(registry)
                ensure_character(agent, character)
                row = {
                    **entrant,
                    "participant_id": entrant_id
                    if request.format == "same_seed"
                    else f"{entrant_id}-{leg:03d}",
                    "run_id": uuid4().hex,
                    "model": getattr(agent, "model", None),
                    "seed": seed,
                    "ascension": ascension,
                    "character": character,
                    "status": "queued",
                    "floor": None,
                    "bosses": None,
                    "hp": None,
                    "trace_path": None,
                    "timeline_path": None,
                }
                matches.append(row)
                config = RunConfig(
                    seed,
                    character,
                    request.act,
                    ascension,
                    request.start_room_mode,
                    request.enable_spire_bridge,
                )
                jobs.append((row, agent, config))
        tournament_id = uuid4().hex
        directory = self.directory / tournament_id
        template = directory / "userdata.template"
        with self._lock:
            if self._closing:
                raise RuntimeError("Arena is closing")
            directory.mkdir(parents=True)
            try:
                shutil.copytree(self.profile.template, template)
                binary = self.profile.binary
                mod = binary.parent / "mods" / "ninefold.sim" / "ninefold.sim.dll"
                record = {
                    "schema_version": SCHEMA_VERSION,
                    "ranking_rule_version": MATRIX_RANKING_RULE_VERSION,
                    "tournament_id": tournament_id,
                    "status": "queued",
                    "created_at": timestamp(),
                    **request.model_dump(exclude={"agents"}),
                    "template_hashes": template_hashes(template),
                    "build": {
                        "binary_sha256": file_hash(binary)
                        if binary.is_file()
                        else None,
                        "mod_sha256": file_hash(mod) if mod.is_file() else None,
                        "protocol": "0.4",
                    },
                    "seeds": seeds,
                    "ascensions": ascensions,
                    "characters": characters,
                    "entrants": entrants,
                    "participants": matches,
                    "standings": [],
                }
                self._records[tournament_id] = record
                self._save()
            except Exception:
                self._records.pop(tournament_id, None)
                shutil.rmtree(directory, ignore_errors=True)
                raise
            cancel = Event()
            thread = Thread(
                target=self._execute,
                args=(record, jobs, cancel),
                name=f"tournament-{tournament_id}",
                daemon=True,
            )
            self._active[tournament_id] = (cancel, thread)
            self._publish(record)
            response = self._view(record)
            try:
                thread.start()
            except RuntimeError:
                self._active.pop(tournament_id)
                self._recover(record)
                self._save()
                self._publish(record)
                raise
            return response

    def list(self, *, summary=False) -> list[dict]:
        with self._lock:
            view = self._summary if summary else self._view
            return [view(record) for record in self._records.values()]

    def get(self, tournament_id: str) -> dict:
        with self._lock:
            return self._view(self._records[tournament_id])

    def get_match(self, tournament_id: str, run_id: str) -> dict:
        with self._lock:
            for row in self._records[tournament_id]["participants"]:
                if row.get("run_id") == run_id:
                    return deepcopy(
                        {
                            **row,
                            **result_qualification(row),
                            "revision": self._records[tournament_id].get("revision", 0),
                        }
                    )
        raise KeyError(run_id)

    def scores(self, seed: str) -> list[dict]:
        with self._lock:
            return [
                {**row, "tournament_id": record["tournament_id"]}
                for record in self._records.values()
                for row in (record.get("participants") or record.get("standings", []))
                if row.get("seed", record.get("seed")) == seed
                and (
                    row.get("floor") is not None
                    or (row.get("terminal") or {}).get("totalFloor") is not None
                )
            ]

    def trace_source(self, path: Path) -> dict:
        with self._lock:
            for record in self._records.values():
                for row in record.get("participants", record.get("standings", [])):
                    if (
                        row.get("trace_path")
                        and Path(row["trace_path"]).resolve() == path
                    ):
                        return {**row, "tournament_id": record["tournament_id"]}
        return {}

    def cancel(self, tournament_id: str) -> dict:
        with self._lock:
            record = self._records[tournament_id]
            if record["status"] not in ACTIVE:
                raise RuntimeError("Tournament is no longer active")
            old_status = record["status"]
            record["status"] = "cancelling"
            try:
                self._save()
            except Exception:
                record["status"] = old_status
                raise
            self._active[tournament_id][0].set()
            self._publish(record)
            return self._view(record)

    def _execute(self, record, matches, cancel):
        tournament_id = record["tournament_id"]
        started = time.monotonic_ns()
        try:
            with self._lock:
                if not cancel.is_set():
                    record["status"] = "running"
                    self._save()
                    self._publish(record)
            with ThreadPoolExecutor(max_workers=record["concurrency"]) as pool:
                jobs = [
                    pool.submit(
                        self._participant, record, row, agent, config, cancel, started
                    )
                    for row, agent, config in matches
                ]
                for job in jobs:
                    job.result()
            with self._lock:
                status = (
                    "cancelled"
                    if cancel.is_set()
                    else "completed_with_errors"
                    if any(
                        row["status"] in {"failed", "timeout"}
                        for row in record["participants"]
                    )
                    else "completed"
                )
                self._finalize(record, status)
                self._save()
                self._publish(record)
        except Exception as error:
            logger.error(
                "Tournament %s could not finish (%s)",
                tournament_id,
                type(error).__name__,
            )
            with self._lock:
                for row in record["participants"]:
                    if row["status"] in ACTIVE:
                        row.update(
                            status="failed",
                            finished_at=timestamp(),
                            error="Tournament coordinator failed",
                        )
                try:
                    self._finalize(record, "failed", error=type(error).__name__)
                except (OSError, ValueError) as persistence_error:
                    record.update(
                        status="failed",
                        completed_at=timestamp(),
                        error=type(error).__name__,
                        persistence_error=type(persistence_error).__name__,
                    )
                self._save()
                self._publish(record)
        finally:
            with self._lock:
                self._active.pop(tournament_id, None)

    def _participant(self, record, row, agent, config, cancel, tournament_started):
        while not cancel.is_set():
            if self._slots.acquire(timeout=0.05):
                try:
                    if not cancel.is_set():
                        try:
                            self._run_participant(
                                record, row, agent, config, cancel, tournament_started
                            )
                        except Exception as error:
                            with self._lock:
                                row.update(
                                    status="failed",
                                    error=type(error).__name__,
                                    finished_at=timestamp(),
                                )
                                self._save()
                                self._publish_run("run_finished", record, row)
                                self._publish(record)
                        return
                finally:
                    self._slots.release()
        with self._lock:
            row.update(
                status="cancelled",
                error="Cancelled before launch",
                finished_at=timestamp(),
            )
            self._save()
            self._publish_run("run_finished", record, row)
            self._publish(record)

    def _run_participant(self, record, row, agent, config, cancel, tournament_started):
        tournament_id = record["tournament_id"]
        directory = self.directory / tournament_id
        run_id = row["run_id"]
        started = time.monotonic_ns()
        finished = Event()
        interruption = None
        deadline = time.monotonic() + record["per_run_timeout_sec"]

        def meta(fields):
            with self._lock:
                row.update(fields)
                self._save()
                self._publish(record)
                self._publish_run("run_meta", record, row)

        def snapshot(state):
            with self._lock:
                record["revision"] = record.get("revision", 0) + 1
                changed = row.get("floor") != state.get("totalFloor")
                row["floor"] = state.get("totalFloor")
                row["bosses"] = state.get("bossesDefeated")
                row["hp"] = (state.get("player") or {}).get("hp")
                self.hub.broadcast(
                    "state_snapshot",
                    {
                        "tournament_id": tournament_id,
                        "run_id": run_id,
                        "state": {
                            key: value
                            for key, value in state.items()
                            if key not in {"player", "terminal"}
                        }
                        | {
                            key: {
                                k: v
                                for k, v in (state.get(key) or {}).items()
                                if k != "masterDeck"
                            }
                            for key in ("player", "terminal")
                            if isinstance(state.get(key), dict)
                        },
                        "revision": record["revision"],
                    },
                )
                if changed:
                    self._publish(record, force=False)

        def committed(fields):
            with self._lock:
                row["decisions"] = fields["action_seq"]
                self.hub.broadcast(
                    "decision_committed",
                    {**fields, "run_id": run_id, "tournament_id": tournament_id},
                )

        runner = RunOrchestrator(
            agent,
            profile=self.profile,
            config=config,
            trace_dir=directory / "traces",
            template_path=directory / "userdata.template",
            headless=True,
            cancel_event=cancel,
            deadline=deadline,
            algorithm_meta={
                key: row[key]
                for key in (
                    "algorithm_id",
                    "algorithm_name",
                    "color",
                    "is_llm",
                    "algorithm_version",
                    "implementation_sha256",
                    "agent_config",
                    "model",
                )
            },
            allow_human_takeover=False,
            event_context={"tournament_id": tournament_id, "run_id": run_id},
            callbacks=RunCallbacks(
                on_run_meta=meta,
                on_state_snapshot=snapshot,
                on_decision_committed=committed,
            ),
        )

        def watch():
            nonlocal interruption
            while not finished.is_set():
                if cancel.is_set():
                    interruption = "aborted"
                    runner.abort()
                    if not finished.wait(1):
                        runner.terminate()
                    return
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    interruption = "timeout"
                    runner.terminate()
                    return
                finished.wait(min(remaining, 0.05))

        with self._lock:
            row.update(
                status="running",
                started_at=timestamp(),
                t_start_ms=(started - tournament_started) // 1_000_000,
            )
            self._save()
            self._publish(record)
        watchdog = Thread(target=watch, name=f"tournament-watch-{run_id}", daemon=True)
        watchdog.start()
        result = None
        failure = None
        try:
            result = runner.run(max_decisions=record["max_decisions"])
        except Exception as error:
            # Transport/engine errors can contain request/configuration details.
            failure = type(error).__name__
            if interruption is None:
                if isinstance(error, InterruptedError):
                    interruption = "aborted"
                elif isinstance(error, TimeoutError):
                    interruption = "timeout"
        finally:
            finished.set()
            watchdog.join(timeout=SHUTDOWN_TIMEOUT)

        recording = getattr(runner, "timeline", None) or RecordingTimeline(
            run_id, tournament_id
        )
        trace_path = result.trace_path if result else row.get("trace_path")
        terminal = (
            recording.terminal
            if recording.terminal is not None
            else (result.terminal if result else None)
        )
        if result is not None:
            interruption = None
        status = interruption or (terminal or {}).get("execution_status") or "failed"
        reason = {
            "timeout": f"Exceeded {record['per_run_timeout_sec']:g}s per-run timeout",
            "aborted": "Tournament cancelled",
        }.get(interruption, failure or (terminal or {}).get("error"))
        if interruption or recording.terminal is None:
            recording.finish(status, interrupted=interruption is not None)
        timeline_path = directory / "runs" / run_id / TIMELINE_FILENAME
        write_json(timeline_path, recording.document(trace_path))
        elapsed_ms = (time.monotonic_ns() - started) // 1_000_000
        with self._lock:
            row.update(
                status=status,
                finished_at=timestamp(),
                error=reason,
                elapsed_sec=elapsed_ms / 1000,
                elapsed_ms=elapsed_ms,
                floor=(terminal or {}).get("totalFloor", row.get("floor")),
                bosses=(terminal or {}).get("bossesDefeated", row.get("bosses")),
                hp=(terminal or {}).get("hpBeforeKill", row.get("hp")),
                trace_path=str(trace_path) if trace_path else None,
                timeline_path=str(timeline_path),
                effective_config=row.get("effective_config"),
                terminal=terminal,
                decisions=result.decisions if result else recording.anchor[1] or 0,
                avg_decision_ms=recording.average_decision_ms,
            )
            self._save()
            row.update(result_qualification(row))
            self._publish_run("run_finished", record, row)
            self._publish(record)

    def _recover(self, record):
        tournament_id = record["tournament_id"]
        directory = self.directory / tournament_id
        report_path = directory / "tournament_report.json"
        if report_path.is_file():
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
                if (
                    not isinstance(report, dict)
                    or report.get("tournament_id", tournament_id) != tournament_id
                ):
                    raise ValueError("Report identity mismatch")
                if report["status"] not in ACTIVE:
                    rows = report.get("matches", report.get("participants"))
                    if not isinstance(rows, list):
                        raise ValueError("Expected report match list")
                    record.update(
                        {
                            key: value
                            for key, value in report.items()
                            if key not in {"matches", "participants"}
                        }
                    )
                    record["participants"] = [
                        row for row in rows if self._valid_row(row, tournament_id)
                    ]
                    return
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.warning(
                    "Could not read tournament report %s: %s", report_path, error
                )
        record.setdefault("schema_version", SCHEMA_VERSION)
        record.setdefault("ranking_rule_version", RANKING_RULE_VERSION)
        cancelling = record["status"] == "cancelling"
        for row in record["participants"]:
            if row["status"] not in ACTIVE:
                continue
            recording = self._recording_from_trace(record, row)
            fields = recording.result_fields() if recording else {}
            row.update(
                fields
                or {
                    "status": "cancelled"
                    if row["status"] == "queued"
                    else "aborted"
                    if cancelling
                    else "failed",
                    "error": "Arena service exited during tournament",
                },
                finished_at=timestamp(),
            )
            if fields:
                row.pop("error", None)
            row.pop("pid", None)
            row.update(result_qualification(row))
        status = "cancelled" if cancelling else "failed"
        if record["participants"] and all(
            row["status"] in {"completed", "stopped"} for row in record["participants"]
        ):
            status = "completed"
        self._finalize(
            record,
            status,
            **(
                {"error": "Arena service exited during tournament"}
                if status == "failed"
                else {}
            ),
        )

    def _recording_from_trace(self, record, row):
        trace = row.get("trace_path")
        if not isinstance(trace, str) or not trace:
            return None
        try:
            return RecordingTimeline.from_trace(
                Path(trace), row.get("run_id"), record["tournament_id"]
            )
        except (OSError, ValueError, KeyError, TypeError) as error:
            logger.warning(
                "Could not recover match %s from %s: %s",
                row.get("run_id"),
                trace,
                error,
            )
            return None

    def _child_timeline(self, directory, record, row):
        timeline = row.get("timeline_path")
        if timeline:
            try:
                document = json.loads(Path(timeline).read_text(encoding="utf-8"))
                if (
                    document["schema_version"] != SCHEMA_VERSION
                    or document.get("service_run_id", row.get("run_id"))
                    != row.get("run_id")
                    or not isinstance(document["events"], list)
                    or not isinstance(document["timing_source"], str)
                    or any(
                        not isinstance(event, dict)
                        or type(event.get("t_rel_ms")) is not int
                        for event in document["events"]
                    )
                ):
                    raise ValueError("Invalid child timeline")
                return document
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.warning("Could not read child timeline %s: %s", timeline, error)
        if recording := self._recording_from_trace(record, row):
            run_id = row.get("run_id")
            if (
                not isinstance(run_id, str)
                or Path(run_id).name != run_id
                or run_id in {".", ".."}
            ):
                return None
            recording.finish(row["status"])
            path = directory / "runs" / run_id / TIMELINE_FILENAME
            document = recording.document(row.get("trace_path"))
            try:
                self.profile.check_output_path(path)
                write_json(path, document)
            except (OSError, ValueError) as error:
                logger.warning(
                    "Could not save recovered child timeline %s: %s", path, error
                )
            else:
                row["timeline_path"] = str(path)
            return document
        if timeline:
            row["timeline_path"] = None
        return None

    def _finalize(self, record, status, **fields):
        directory = self.directory / record["tournament_id"]
        events = []
        for row in record["participants"]:
            start = row.get("t_start_ms")
            start = start if isinstance(start, int) else 0
            if document := self._child_timeline(directory, record, row):
                for event in document["events"]:
                    events.append(
                        {
                            **event,
                            "t_rel_ms": start + event["t_rel_ms"],
                            "timing_source": document["timing_source"],
                        }
                    )
            else:
                events.append(
                    {
                        "type": "run_ended",
                        "status": row["status"],
                        "t_rel_ms": start,
                        "run_id": None,
                        "service_run_id": row.get("run_id"),
                        "decision_seq": None,
                        "action_seq": None,
                        "timing_source": "unavailable",
                    }
                )
        events.sort(key=lambda event: event["t_rel_ms"])
        for seq, event in enumerate(events, 1):
            event["seq"] = seq
        timeline_path = directory / TIMELINE_FILENAME
        self.profile.check_output_path(timeline_path)
        write_json(
            timeline_path,
            {
                "schema_version": 1,
                "tournament_id": record["tournament_id"],
                "events": events,
            },
        )
        report_path = directory / "tournament_report.json"
        final = {
            **record,
            **fields,
            "status": status,
            "completed_at": timestamp(),
            **progress(record["participants"]),
            "matches": record["participants"],
            "standings": [],
            "report_path": str(report_path),
            "timeline_path": str(timeline_path),
        }
        final["standings"] = recompute_standings(final)
        self.profile.check_output_path(report_path)
        write_json(report_path, final)
        record.update({key: value for key, value in final.items() if key != "matches"})

    def request_shutdown(self):
        with self._lock:
            self._closing = True
            active = list(self._active.values())
            for cancel, _ in active:
                cancel.set()
        return active

    def shutdown(self):
        active = self.request_shutdown()
        deadline = time.monotonic() + SHUTDOWN_TIMEOUT
        for _, thread in active:
            thread.join(timeout=max(0, deadline - time.monotonic()))
            if thread.is_alive():
                logger.warning(
                    "%s did not exit within the shutdown deadline", thread.name
                )
