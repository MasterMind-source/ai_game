"""Pydantic request/response schemas strictly matching docs/ARCHITECTURE.md §5."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from xiangqi.players.base import SeatConfig, SideName


class PaceCreateConfig(BaseModel):
    mode: Literal["slow", "fast"] = "slow"
    delay_ms: int = Field(default=600, ge=0, le=5000)
    paused: bool = False


class CreateSessionRequest(BaseModel):
    rule_id: str = "standard_xiangqi"
    rule_overrides: dict[str, Any] = Field(default_factory=dict)
    mode: Literal["human_vs_ai", "ai_vs_ai"] = "human_vs_ai"
    red: SeatConfig
    black: SeatConfig
    pace: PaceCreateConfig = Field(default_factory=PaceCreateConfig)
    seed: int | None = None
    initial_fen: str | None = None
    allow_cheats: bool = False


class ValidateRulesRequest(BaseModel):
    rule_id: str = "standard_xiangqi"
    rule_overrides: dict[str, Any] = Field(default_factory=dict)


class HumanMoveRequest(BaseModel):
    ucci: str
    client_action_id: str | None = None


class UndoRequest(BaseModel):
    steps: int = Field(default=2, ge=1, le=20)


class ResignRequest(BaseModel):
    side: SideName


class AdvisorRequest(BaseModel):
    engine: Literal["local_algo", "llm", "hybrid"] = "local_algo"
    candidate_ucci: str | None = None
    depth: int = Field(default=3, ge=1, le=4)
