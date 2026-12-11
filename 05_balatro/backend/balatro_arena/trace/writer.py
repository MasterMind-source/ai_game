import json
from pathlib import Path
from types import TracebackType
from typing import Any

EVENTS = {"trace_header", "decision", "settlement", "terminal"}
TRACE_VERSION = 1


class TraceWriter:
    def __init__(self, path: Path):
        self.path = path
        self._file = path.open("x", encoding="utf-8")

    def write(self, event: str, **data: Any) -> None:
        if event not in EVENTS:
            raise ValueError(f"unknown trace event {event!r}")
        print(json.dumps({"event": event, **data}, ensure_ascii=False, allow_nan=False,
                         sort_keys=True, separators=(",", ":")), file=self._file, flush=True)

    def __enter__(self) -> "TraceWriter":
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._file.close()
