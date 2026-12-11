"""Event-sourcing models for replay, spectating, and analytics."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class GameEvent:
    """Immutable event emitted by the engine on every state transition."""

    seq: int
    event_type: str
    round_id: str
    seat: int | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )
