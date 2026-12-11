"""Versioned JSONL events and canonical state identifiers from Protocol 0.4."""

import hashlib
import json
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from ..rpc.config import PROJECT_ROOT, PlatformProfile

SCHEMA_VERSION = 1
TERMINAL_FIELDS = (
    "outcome",
    "ascension",
    "totalFloor",
    "bossesDefeated",
    "defeatedBossIds",
    "hpBeforeKill",
    "maxHp",
    "gold",
    "masterDeck",
)
_EVENT_FIELDS = {
    "trace_header": (
        "schema_version",
        "run_id",
        "effective_config",
        "platform",
        "template_hashes",
        "mod_version",
        "fast_mode",
    ),
    "decision": (
        "decision_seq",
        "observation_version",
        "action_seq",
        "awaiting",
        "candidate_handles",
        "selection_scope_summary",
        "canonical_pre_hash",
        "chosen_action",
        "thinking",
        "summary",
        "latency_ms",
        "tokens",
        "fallback_used",
    ),
    "settlement": (
        "action_seq",
        "status",
        "canonical_post_hash",
        "rng_counters",
        "time_scale",
    ),
    "terminal": (*TERMINAL_FIELDS, "execution_status"),
}


def digest(observation: dict) -> str:
    return observation["audit"]["canonicalDigest"]


def file_hash(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


@lru_cache(maxsize=8)
def _pack_hash(path: Path, signature: tuple[int, ...]) -> str:
    return file_hash(path)


def pack_fingerprint(profile: PlatformProfile) -> dict:
    path = profile.main_pack
    if path is None:
        path = profile.binary.with_suffix(".pck")
    try:
        stat = path.stat()
    except FileNotFoundError:
        return {}
    if not path.is_file():
        return {}
    signature = (
        stat.st_dev,
        stat.st_ino,
        stat.st_size,
        stat.st_mtime_ns,
        stat.st_ctime_ns,
    )
    return {"pack_name": path.name, "pack_hash": _pack_hash(path, signature)}


def template_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): file_hash(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def candidates(observation: dict) -> tuple[list[str], dict | None]:
    handles = sorted(action["handle"] for action in observation["legalActions"])
    scope = observation.get("selectionScope")
    if scope is None:
        return handles, None
    indexed = sorted(scope["candidates"], key=lambda item: item["index"])
    handles = sorted(handles + [item["handle"] for item in indexed])
    summary = {
        key: scope.get(key)
        for key in ("screen", "min", "max", "ordered", "cancelable", "allowEmpty")
    }
    summary["candidates"] = [
        {"index": item["index"], "handle": item["handle"]} for item in indexed
    ]
    return handles, summary


def _validate(event: dict) -> None:
    kind = event.get("type")
    if kind not in _EVENT_FIELDS:
        raise ValueError(f"Unknown trace event: {kind}")
    missing = set(_EVENT_FIELDS[kind]) - event.keys()
    if missing:
        raise ValueError(f"Missing {kind} fields: {sorted(missing)}")
    if kind == "trace_header" and event["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"Unsupported trace version: {event['schema_version']}")


class TraceRecorder:
    def __init__(
        self,
        run_id: str,
        directory: Path = PROJECT_ROOT / "data" / "traces",
        *,
        on_event: Callable[[dict], None] | None = None,
    ):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", run_id):
            raise ValueError("Invalid trace run_id")
        self.path = directory / f"{run_id}.jsonl"
        PlatformProfile().check_output_path(self.path)
        self._file = None
        self._on_event = on_event

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("x", encoding="utf-8", newline="\n")
        return self

    def write(self, kind: str, **fields) -> None:
        event = {"type": kind, **fields}
        _validate(event)
        self._file.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
        self._file.flush()
        if self._on_event is not None:
            self._on_event(event)

    def __exit__(self, *_):
        self._file.close()


def read_trace(path: Path) -> list[dict]:
    events = []
    with path.open(encoding="utf-8") as source:
        for line_no, line in enumerate(source, 1):
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("Expected an event object")
                _validate(event)
            except ValueError as error:
                raise ValueError(f"{path}:{line_no}: {error}") from error
            events.append(event)
    return events
