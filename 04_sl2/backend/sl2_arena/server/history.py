"""Atomic metadata index for the traces owned by the Arena service."""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from ..results import result_qualification
from ..trace.timeline import RecordingTimeline, write_json

ACTIVE_STATUSES = frozenset({"starting", "running", "paused", "aborting"})
logger = logging.getLogger(__name__)


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class RunHistory:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict[str, dict]:
        try:
            with self.path.open(encoding="utf-8") as source:
                records = json.load(source)
        except FileNotFoundError:
            return {}
        except (ValueError, OSError) as error:
            logger.warning("Could not read run history %s: %s", self.path, error)
            return {}
        if not isinstance(records, dict):
            logger.warning(
                "Ignoring run history with invalid top-level shape: %s", self.path
            )
            return {}
        valid = {}
        for run_id, record in records.items():
            if not isinstance(run_id, str) or not isinstance(record, dict):
                logger.warning("Skipping malformed run history record %r", run_id)
                continue
            if not isinstance(record.get("status"), str):
                logger.warning("Skipping run history record without status: %s", run_id)
                continue
            valid[run_id] = {**record, "run_id": run_id}
        records = valid
        changed = False
        for run_id, record in records.items():
            if record["status"] not in ACTIVE_STATUSES:
                continue
            changed = True
            fields = {}
            if isinstance(trace_path := record.get("trace_path"), str) and trace_path:
                try:
                    recording = RecordingTimeline.from_trace(
                        Path(trace_path), run_id, None
                    )
                    fields = recording.result_fields()
                except (OSError, ValueError, TypeError, KeyError) as error:
                    logger.warning(
                        "Could not recover run %s from %s: %s",
                        run_id,
                        trace_path,
                        error,
                    )
            record.update(
                fields
                or {
                    "status": "failed",
                    "error": "Arena service exited before the run finished",
                },
                finished_at=timestamp(),
                paused=False,
            )
            if fields:
                record.pop("error", None)
            record.update(result_qualification(record))
        if changed:
            try:
                self.save(records)
            except (OSError, ValueError) as error:
                logger.warning(
                    "Could not save recovered run history %s: %s", self.path, error
                )
        return records

    def save(self, records: dict[str, dict]) -> None:
        write_json(
            self.path,
            {
                run_id: {k: v for k, v in data.items() if k != "state"}
                for run_id, data in records.items()
            },
        )
