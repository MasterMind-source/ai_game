"""Unified PlayerController abstraction with per-seat hot-swappable decision & chat slots."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from majiang.core.types import ControllerKind, DecisionResult, PlayerObservation


@dataclass
class SeatConfig:
    """Seat configuration with explicit validation of AI chat eligibility and override slots."""

    seat: int
    name: str
    kind: ControllerKind
    preset_id: str | None = None
    strategy_id: str | None = None
    llm_profile: str | None = None
    prompt_mode: str = "none"  # none | preset
    decision_preset_id: str | None = None
    context_mode: str = "structured_context"  # structured_context (future: math_assisted)
    decision_prompt_override: str | None = None
    chat_enabled: bool = False
    ignore_table_chat: bool = False
    persona_id: str | None = None
    chat_style_override: str | None = None
    speech_bank_id: str | None = None
    custom_utterances: list[str] = field(default_factory=list)
    chat_cooldown_turns: int | None = None

    def __post_init__(self) -> None:
        if self.chat_enabled and self.kind != ControllerKind.REALTIME_LLM:
            raise ValueError(
                f"Seat {self.seat}: AI chat mode is ONLY allowed for REALTIME_LLM controllers "
                f"(got {self.kind.value})."
            )
        if self.prompt_mode not in ("none", "preset"):
            raise ValueError(
                f"Seat {self.seat}: prompt_mode must be 'none' or 'preset', got {self.prompt_mode!r}."
            )
        if self.context_mode not in ("structured_context", "math_assisted"):
            raise ValueError(
                f"Seat {self.seat}: unsupported context_mode {self.context_mode!r} "
                "(only 'structured_context' and reserved 'math_assisted' are supported)."
            )


class PlayerController(ABC):
    """Base interface implemented by all player types."""

    def __init__(self, config: SeatConfig) -> None:
        self.config = config

    @property
    def kind(self) -> ControllerKind:
        return self.config.kind

    @property
    def chat_enabled(self) -> bool:
        return self.config.chat_enabled

    @abstractmethod
    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        """Choose one legal action from observation.legal_actions."""
