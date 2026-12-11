"""Small recording cues keyed to existing Protocol 0.4 JSONL events."""

import json
import logging
import os
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import _validate

SCHEMA_VERSION = 1
FILENAME = "recording_timeline.json"
logger = logging.getLogger(__name__)


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as target:
            temporary = Path(target.name)
            json.dump(data, target, ensure_ascii=False, allow_nan=False)
            target.flush()
            os.fsync(target.fileno())
        temporary.replace(path)
        if hasattr(os, "O_DIRECTORY"):
            try:
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            except OSError as error:
                logger.warning("Could not sync directory for %s: %s", path, error)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class RecordingTimeline:
    def __init__(
        self, service_run_id: str | None = None, tournament_id: str | None = None
    ):
        self.service_run_id = service_run_id
        self.tournament_id = tournament_id
        self.run_id = None
        self.started = time.monotonic_ns()
        self.events = []
        self.anchor = (None, None)
        self.room = self.ownership = self.terminal = None
        self.recovered = False
        self.decision_ms_total = 0
        self.decision_ms_count = 0

    def add(self, kind: str, **fields) -> None:
        decision, action = self.anchor
        self.events.append(
            {
                "type": kind,
                "seq": len(self.events) + 1,
                "t_rel_ms": 0
                if self.recovered
                else (time.monotonic_ns() - self.started) // 1_000_000,
                "run_id": self.run_id,
                "service_run_id": self.service_run_id,
                "decision_seq": decision,
                "action_seq": action,
                **fields,
            }
        )

    def trace_event(self, event: dict) -> None:
        kind = event["type"]
        if kind == "trace_header":
            self.run_id = event["run_id"]
            self.add("run_started", effective_config=event["effective_config"])
        elif kind == "decision":
            self.anchor = (event["decision_seq"], event["action_seq"])
            latency = event.get("latency_ms")
            if type(latency) in (int, float) and latency >= 0:
                self.decision_ms_total += latency
                self.decision_ms_count += 1
            fields = {}
            if event["awaiting"] != "none" or event.get("fallback_used"):
                fields["chosen_action"] = event["chosen_action"]
            self.add("decision", awaiting=event["awaiting"], **fields)
        elif kind == "settlement":
            self.add("settlement", status=event["status"])
        elif kind == "terminal":
            self.terminal = {
                key: value for key, value in event.items() if key != "type"
            }
            if self.terminal.get("defeatedBossIds"):
                self.add("bosses_defeated", boss_ids=self.terminal["defeatedBossIds"])
            self.add("terminal", terminal=self.terminal, source="jsonl")

    def observe(self, observation: dict) -> None:
        room = tuple(
            observation.get(key)
            for key in ("actIndex", "totalFloor", "roomType", "encounterId")
        )
        if room != self.room and room[2] is not None:
            self.room = room
            self.add(
                "boss_entered" if room[2] == "Boss" else "room_entered",
                act_index=room[0],
                floor=room[1],
                room=room[2],
                encounter_id=room[3],
            )
        ownership = (
            observation.get("controlMode", "ai"),
            observation.get("lastHumanOwnershipEpoch", 0),
        )
        if self.ownership is not None and ownership != self.ownership:
            self.add("ownership_changed", mode=ownership[0], human_epoch=ownership[1])
        self.ownership = ownership

    def finish(self, status: str, *, interrupted: bool = False) -> None:
        if (self.terminal is None or interrupted) and (
            not self.events or self.events[-1]["type"] != "run_ended"
        ):
            self.add("run_ended", status=status, source="orchestrator")

    @property
    def average_decision_ms(self):
        if self.decision_ms_count:
            return self.decision_ms_total / self.decision_ms_count
        return None

    def result_fields(self):
        if self.terminal is None:
            return {}
        return {
            "status": self.terminal["execution_status"],
            "terminal": self.terminal,
            "floor": self.terminal.get("totalFloor"),
            "bosses": self.terminal.get("bossesDefeated"),
            "hp": self.terminal.get("hpBeforeKill"),
            "decisions": self.anchor[1] or 0,
            "avg_decision_ms": self.average_decision_ms,
        }

    def document(self, trace_path: Path | None) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "tournament_id": self.tournament_id,
            "run_id": self.run_id,
            "service_run_id": self.service_run_id,
            "trace_path": str(trace_path) if trace_path is not None else None,
            "timing_source": "unavailable" if self.recovered else "monotonic",
            "events": self.events,
        }

    @classmethod
    def from_trace(cls, trace_path: Path, service_run_id: str, tournament_id: str):
        recording = cls(service_run_id, tournament_id)
        recording.recovered = True
        with trace_path.open(encoding="utf-8") as source:
            for line in source:
                # A process interrupted between writes may leave an incomplete final line.
                if not line.endswith("\n"):
                    break
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("Expected an event object")
                _validate(event)
                if recording.terminal is not None:
                    raise ValueError("Unexpected event after trace terminal")
                if (recording.run_id is None) != (event["type"] == "trace_header"):
                    raise ValueError("Expected one trace header at the beginning")
                recording.trace_event(event)
        if recording.run_id is None or recording.run_id != trace_path.stem:
            raise ValueError("Trace header does not match its filename")
        return recording
