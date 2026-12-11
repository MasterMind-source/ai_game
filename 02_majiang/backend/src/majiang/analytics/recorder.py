"""JSONL replay recorder and bounded loader for full match audit and playback."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from majiang.core.events import GameEvent

logger = logging.getLogger(__name__)

MAX_REPLAY_BYTES = 20 * 1024 * 1024  # 20 MB guard


class ReplayRecorder:
    """Persists match metadata, events, and settlement results as JSONL with buffered file handle."""

    def __init__(self, output_path: str | Path) -> None:
        self.output_path = Path(output_path)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self._fp: Any = None

    def _ensure_open(self, mode: str = "a") -> Any:
        if mode == "w":
            self.close()
            self._fp = self.output_path.open("w", encoding="utf-8")
        elif self._fp is None or self._fp.closed:
            self._fp = self.output_path.open("a", encoding="utf-8")
        return self._fp

    def write_header(self, metadata: dict[str, Any]) -> None:
        fp = self._ensure_open("w")
        fp.write(json.dumps({"record_type": "header", **metadata}, ensure_ascii=False) + "\n")
        fp.flush()

    def append_event(self, event: GameEvent) -> None:
        fp = self._ensure_open("a")
        fp.write(
            json.dumps({"record_type": "event", **asdict(event)}, ensure_ascii=False) + "\n"
        )
        fp.flush()

    def write_settlement(self, settlement: dict[str, Any]) -> None:
        fp = self._ensure_open("a")
        fp.write(
            json.dumps({"record_type": "settlement", **settlement}, ensure_ascii=False) + "\n"
        )
        fp.flush()

    def close(self) -> None:
        if self._fp is not None and not self._fp.closed:
            self._fp.close()
        self._fp = None

    def __del__(self) -> None:
        self.close()

    @staticmethod
    def load(
        path: str | Path,
        *,
        offset: int = 0,
        limit: int = 20000,
        max_bytes: int = MAX_REPLAY_BYTES,
    ) -> dict[str, Any]:
        """Load a JSONL replay file safely with file size and event pagination bounds."""
        target = Path(path)
        size = target.stat().st_size
        if size > max_bytes:
            raise ValueError(
                f"Replay file exceeds max size limit ({size} > {max_bytes} bytes)."
            )

        header: dict[str, Any] = {}
        events: list[dict[str, Any]] = []
        settlements: list[dict[str, Any]] = []
        total_events = 0
        corrupted_lines = 0
        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 50000))

        with target.open("r", encoding="utf-8", errors="replace") as f:
            for line_no, raw_line in enumerate(f, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as exc:
                    corrupted_lines += 1
                    logger.warning(
                        "Skipping corrupted JSONL line %s:%d (%s)",
                        target.name,
                        line_no,
                        exc,
                    )
                    continue
                if not isinstance(rec, dict):
                    corrupted_lines += 1
                    logger.warning(
                        "Skipping non-dict JSONL line %s:%d (got %s)",
                        target.name,
                        line_no,
                        type(rec).__name__,
                    )
                    continue
                rtype = rec.pop("record_type", None)
                if rtype == "header":
                    header = rec
                elif rtype == "event":
                    if safe_offset <= total_events < safe_offset + safe_limit:
                        events.append(rec)
                    total_events += 1
                elif rtype == "settlement":
                    settlements.append(rec)

        return {
            "header": header,
            "events": events,
            "total_events": total_events,
            "truncated": total_events > safe_offset + len(events),
            "corrupted_lines": corrupted_lines,
            "settlements": settlements,
        }
