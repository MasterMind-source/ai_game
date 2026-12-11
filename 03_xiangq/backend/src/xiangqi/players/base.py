"""Unified player controller contracts, SeatConfig (with chat gating), and sync Strategy base."""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, model_validator

SideName = Literal["RED", "BLACK"]
ControllerKind = Literal["human", "scripted_ai", "realtime_llm"]


class SeatConfig(BaseModel):
    side: SideName
    name: str = "Player"
    kind: ControllerKind = "scripted_ai"
    strategy_id: str | None = None
    llm_profile: str | None = None
    prompt_mode: Literal["none", "preset"] = "none"
    decision_preset_id: str | None = None
    decision_prompt_override: str | None = None
    chat_enabled: bool = False
    persona_id: str | None = None
    chat_style_override: str | None = None
    move_time_budget_ms: int = Field(default=100, ge=20, le=10000)

    @model_validator(mode="after")
    def _enforce_chat_gate(self) -> SeatConfig:
        if self.kind == "scripted_ai" and self.chat_enabled:
            raise ValueError("CHAT_FORBIDDEN_FOR_SCRIPTED: scripted_ai 严禁开启棋桌发言")
        if self.kind == "human" and self.chat_enabled:
            self.chat_enabled = False
        return self


@dataclass(frozen=True, slots=True)
class FairObservation:
    """Immutable, pure-data fair observation passed to AI strategies (zero host object refs)."""

    schema_version: str
    game_id: str
    rule_id: str
    ply: int
    side_to_move: int  # +1 (RED) or -1 (BLACK)
    fen: str
    squares: tuple[int, ...]  # 90 ints
    legal_moves: tuple[int, ...]  # 14-bit ints
    no_capture_plies: int
    in_check: bool
    position_counts: tuple[tuple[int, int], ...]
    recent_moves: tuple[int, ...]
    time_budget_ms: float
    hard_timeout_ms: float


@dataclass(slots=True)
class DecisionResult:
    move: int
    elapsed_ms: float = 0.0
    timed_out_soft: bool = False
    timed_out_hard: bool = False
    used_fallback: bool = False
    source: Literal["human", "scripted", "realtime_llm", "fallback"] = "scripted"
    search_depth: int | None = None
    nodes_searched: int | None = None
    eval_cp: int | None = None
    pv: list[str] = field(default_factory=list)
    reasoning_summary: str | None = None
    utterance: str | None = None
    strategy_version: str | None = None
    audit_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


@dataclass(frozen=True, slots=True)
class StrategyInitConfig:
    side: int
    strategy_id: str
    seed: int | None = None
    move_time_budget_ms: float = 100.0


class BaseXiangqiStrategy(ABC):
    """Synchronous strategy base class for all scripted AI plugins."""

    strategy_id: str = "custom"
    display_name: str = "Custom Strategy"

    def __init__(self, config: StrategyInitConfig) -> None:
        self.config = config
        self._game_id: str | None = None

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        self._game_id = game_id

    @abstractmethod
    def choose_move(
        self,
        observation: FairObservation,
        deadline_monotonic: float,
    ) -> DecisionResult:
        """Select a legal 14-bit integer move before *deadline_monotonic*."""


class PlayerController(ABC):
    """Async boundary adapter used by GameEngine for Human, ScriptedAI, and RealtimeLLM."""

    def __init__(self, seat: SeatConfig) -> None:
        if seat.kind == "scripted_ai" and seat.chat_enabled:
            raise ValueError("CHAT_FORBIDDEN_FOR_SCRIPTED")
        self.seat = seat

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        return None

    def close(self) -> None:
        return None

    @abstractmethod
    async def decide(self, observation: FairObservation) -> DecisionResult:
        """Return a DecisionResult asynchronously."""
