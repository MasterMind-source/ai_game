"""Shared qualification rules for Arena results and replay actions."""

import json
from functools import lru_cache
from pathlib import Path
from stat import S_ISREG

from .trace import _validate


@lru_cache(maxsize=4096)
def _trace_edges_valid(path: Path, mtime_ns: int, size: int) -> bool:
    try:
        with path.open("rb") as source:
            header = json.loads(source.readline())
            if not isinstance(header, dict) or header.get("type") != "trace_header":
                return False
            _validate(header)
            header_end = source.tell()
            trailing = []
            position = size
            while position > header_end:
                start = max(header_end, position - 4096)
                source.seek(start)
                block = source.read(position - start)
                if position == size:
                    block = block.removesuffix(b"\n")
                _, separator, tail = block.rpartition(b"\n")
                trailing.append(tail)
                if separator:
                    break
                position = start
            terminal = json.loads(b"".join(reversed(trailing)))
            if not isinstance(terminal, dict) or terminal.get("type") != "terminal":
                return False
            _validate(terminal)
            return terminal["execution_status"] in ("completed", "stopped")
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def _has_replay_trace(trace_path) -> bool:
    if not trace_path:
        return False
    try:
        path = Path(trace_path).absolute()
        stat = path.stat()
        return (
            stat.st_size > 0
            and S_ISREG(stat.st_mode)
            and _trace_edges_valid(path, stat.st_mtime_ns, stat.st_size)
        )
    except (OSError, TypeError, ValueError):
        return False


def result_qualification(record: dict, *, check_trace: bool = True) -> dict[str, bool]:
    terminal = record.get("terminal")
    if not isinstance(terminal, dict):
        terminal = {}
    status = str(record.get("status") or "unknown")
    mode = record.get("mode") or record.get("session_mode")
    takeover = bool(
        record.get("takeover_used")
        or terminal.get("takeover_used")
        or record.get("human_takeover")
        or terminal.get("human_takeover")
        or record.get("human_takeover_segments")
        or terminal.get("human_takeover_segments")
    )
    takeover = takeover or any(
        fields.get("strict_replayable") is False for fields in (record, terminal)
    )
    strict = not takeover
    explicit_replayable = record.get("replayable")
    trace_path = record.get("trace_path") or record.get("source_trace_path")
    replayable = (
        explicit_replayable is not False
        and bool(trace_path)
        and status in {"completed", "stopped"}
        and strict
        and (not check_trace or _has_replay_trace(trace_path))
    )
    exceptional = status in {"timeout", "aborted", "failed"} or status.endswith(
        "_error"
    )
    floor = record.get("floor") or terminal.get("totalFloor") or 0
    competitive = (
        mode != "replay"
        and strict
        and not exceptional
        and status in {"completed", "stopped"}
        and type(floor) is int
        and floor > 0
    )
    return {
        "competitive": competitive,
        "strict": strict,
        "replayable": replayable,
        "takeover_used": takeover,
        "operational_exception": exceptional,
    }
