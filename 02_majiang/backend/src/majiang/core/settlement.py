"""Structured round settlement model placed in core to prevent core<->analytics circular imports."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class RoundSettlement:
    """Structured result of a completed round."""

    round_id: str
    rule_id: str
    seed: int
    winners: list[int]
    score_deltas: dict[int, int]
    final_scores: dict[int, int]
    fan_breakdown: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    win_records: list[dict[str, Any]] = field(default_factory=list)
    gang_records: list[dict[str, Any]] = field(default_factory=list)
    exhaustive_draw_info: dict[str, Any] | None = None
    total_turns: int = 0
    is_draw: bool = False
    cheated: bool = False

    def to_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        raw["score_deltas"] = {str(k): v for k, v in self.score_deltas.items()}
        raw["final_scores"] = {str(k): v for k, v in self.final_scores.items()}
        raw["fan_breakdown"] = {str(k): v for k, v in self.fan_breakdown.items()}
        return raw
