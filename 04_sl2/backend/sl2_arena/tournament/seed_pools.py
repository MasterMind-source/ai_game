"""Seed pool definitions and atomic, locked local catalog storage."""

import json
import logging
from copy import deepcopy
from pathlib import Path
from threading import Lock
from typing import Annotated
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from ..trace.timeline import write_json

logger = logging.getLogger(__name__)


def unique(values):
    if len(set(values)) != len(values):
        raise ValueError("Values must be unique")
    return values


Seed = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
Seeds = Annotated[
    list[Seed], Field(min_length=1, max_length=64), AfterValidator(unique)
]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]


class SeedPoolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    seeds: Seeds


class JsonCatalog:
    def __init__(self, path: Path, defaults: dict | None = None, request_model=None):
        self.path = path
        self._defaults = defaults or {}
        self._lock = Lock()
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            saved = {}
        except (ValueError, OSError) as error:
            logger.warning("Ignoring damaged catalog %s: %s", path, error)
            saved = {}
        if not isinstance(saved, dict):
            logger.warning("Ignoring catalog with invalid top-level shape: %s", path)
            saved = {}
        valid = {}
        for key, value in saved.items():
            try:
                if not isinstance(value, dict) or value.get("id", key) != key:
                    raise ValueError("Invalid entry identity")
                fields = {
                    k: v for k, v in value.items() if k not in {"id", "read_only"}
                }
                if request_model is not None:
                    fields = request_model.model_validate(fields).model_dump()
                valid[key] = {**fields, "id": key, "read_only": False}
            except ValueError as error:
                logger.warning(
                    "Skipping malformed catalog entry %r in %s (%s)",
                    key,
                    path,
                    type(error).__name__,
                )
        saved = valid
        self._custom = {
            key: value for key, value in saved.items() if key not in self._defaults
        }
        if not path.exists():
            try:
                self._commit(self._custom)
            except OSError as error:
                logger.warning("Could not initialize catalog %s: %s", path, error)

    def list(self) -> list[dict]:
        with self._lock:
            return deepcopy([*self._defaults.values(), *self._custom.values()])

    def get(self, entry_id: str) -> dict:
        with self._lock:
            return deepcopy((self._defaults | self._custom)[entry_id])

    def _commit(self, entries: dict) -> None:
        write_json(self.path, self._defaults | entries)
        self._custom = entries

    def create(self, fields: dict) -> dict:
        with self._lock:
            entry_id = uuid4().hex
            entry = {"id": entry_id, **fields, "read_only": False}
            self._commit({**self._custom, entry_id: entry})
            return deepcopy(entry)

    def _check_editable(self, entry_id: str) -> None:
        if entry_id in self._defaults:
            raise PermissionError("Built-in seed pools are read-only")
        if entry_id not in self._custom:
            raise KeyError(entry_id)

    def update(self, entry_id: str, fields: dict) -> dict:
        with self._lock:
            self._check_editable(entry_id)
            entry = {**self._custom[entry_id], **fields}
            self._commit({**self._custom, entry_id: entry})
            return deepcopy(entry)

    def delete(self, entry_id: str) -> None:
        with self._lock:
            self._check_editable(entry_id)
            entries = self._custom.copy()
            del entries[entry_id]
            self._commit(entries)


class SeedPoolStore(JsonCatalog):
    def __init__(self, trace_dir: Path):
        defaults = {
            pool_id: {"id": pool_id, "name": name, "seeds": seeds, "read_only": True}
            for pool_id, name, seeds in (
                (
                    "classic_benchmark_5",
                    "经典基准 · 5 种子",
                    ["FLOWTEST", "ANCHOR", "IRONWALL", "SKYLINE", "CROSSROAD"],
                ),
                ("sprint_3", "短程基准 · 3 种子", ["FLOWTEST", "SPRINT", "EMBER"]),
            )
        }
        super().__init__(trace_dir / "seed_pools.json", defaults, SeedPoolRequest)
