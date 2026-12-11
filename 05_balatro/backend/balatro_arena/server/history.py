import fcntl
import json
from pathlib import Path
from typing import Any

from ..trace.atomic import write_json

ACTIVE = {"queued", "running"}


class History:
    """Single writer, with atomically replaced snapshots visible to readers."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._writer = path.with_suffix(".lock").open("a")
        try:
            try:
                fcntl.flock(self._writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError(f"history is already in use: {path}") from exc
            if path.exists():
                self.data = json.loads(path.read_text(encoding="utf-8"))
                if self.data["schema_version"] != 1:
                    raise ValueError("unsupported history schema")
            else:
                self.data: dict[str, Any] = {"schema_version": 1, "runs": {}, "tournaments": {}}
            for record in self.data["tournaments"].values():
                if record["status"] in ACTIVE:
                    report = path.parent / "tournaments" / record["id"] / "tournament_report.json"
                    if report.is_file():
                        document = json.loads(report.read_text(encoding="utf-8"))
                        record.update(status=document.get("status", "completed"), report=document)
            for kind in ("runs", "tournaments"):
                for record in self.data[kind].values():
                    if record["status"] in ACTIVE:
                        record.update(status="interrupted", error="server stopped before completion")
            self.save()
        except BaseException:
            self.close()
            raise

    def save(self) -> None:
        write_json(self.path, self.data)

    def close(self) -> None:
        self._writer.close()
