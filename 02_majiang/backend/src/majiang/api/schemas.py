"""Pydantic API schemas with strict seat uniqueness, single-human, and chat-gate validation."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from majiang.core.types import ControllerKind, SimulationPaceMode


class SeatSpecSchema(BaseModel):
    seat: int = Field(ge=0, le=3)
    name: str = Field(min_length=1, max_length=40)
    kind: ControllerKind | None = None
    preset_id: str | None = None
    strategy_id: str | None = None
    llm_profile: str | None = None
    prompt_mode: Literal["none", "preset"] = "none"
    decision_preset_id: str | None = None
    context_mode: Literal["structured_context", "math_assisted"] = "structured_context"
    decision_prompt_override: str | None = Field(default=None, max_length=4000)
    chat_enabled: bool = False
    ignore_table_chat: bool = False
    persona_id: str | None = None
    chat_style_override: str | None = Field(default=None, max_length=500)
    speech_bank_id: str | None = None
    custom_utterances: list[str] = Field(default_factory=list, max_length=50)
    chat_cooldown_turns: int | None = Field(default=None, ge=0, le=20)

    @model_validator(mode="after")
    def validate_chat_gate(self) -> SeatSpecSchema:
        # If kind is explicitly specified and not realtime_llm, forbid chat_enabled
        if self.chat_enabled and self.kind is not None and self.kind != ControllerKind.REALTIME_LLM:
            raise ValueError(
                f"Seat {self.seat}: AI chat mode is ONLY allowed for realtime_llm "
                f"(got {self.kind.value})."
            )
        return self


class CreateSessionRequest(BaseModel):
    rule_id: str = "sichuan_blood"
    rule_overrides: dict[str, Any] = Field(default_factory=dict)
    pace_mode: SimulationPaceMode = SimulationPaceMode.SLOW
    delay_seconds: float = Field(default=0.6, ge=0.0, le=10.0)
    start_paused: bool = False
    allow_cheats: bool = False
    advisor_config: dict[str, Any] | None = None
    seats: list[SeatSpecSchema] = Field(min_length=4, max_length=4)
    seed: int | None = None
    dealer_seat: int = Field(default=0, ge=0, le=3)
    save_replay: bool = True

    @model_validator(mode="after")
    def validate_seats_integrity(self) -> CreateSessionRequest:
        seat_ids = [s.seat for s in self.seats]
        if set(seat_ids) != {0, 1, 2, 3}:
            raise ValueError(
                f"seats must contain exactly unique seat IDs {{0, 1, 2, 3}}, got {seat_ids}."
            )
        human_count = sum(1 for s in self.seats if s.kind == ControllerKind.HUMAN)
        if human_count > 1:
            raise ValueError(
                f"At most 1 human seat is supported in local mode (got {human_count})."
            )
        return self


class SessionControlRequest(BaseModel):
    action: Literal["pause", "resume", "step", "set_delay"]
    delay_seconds: float | None = Field(default=None, ge=0.0, le=10.0)


class HumanActionRequest(BaseModel):
    action_index: int = Field(ge=0)


class CheatPermissionsUpdate(BaseModel):
    enabled: bool | None = None
    peek_opponent_hands: bool | None = None
    peek_seats: list[int] | None = None
    peek_wall_count: int | None = Field(default=None, ge=0, le=16)
    decision_advisor: bool | None = None
    advisor_omniscient: bool | None = None
    deal_in_warning: bool | None = None
    advisor_strategy_id: str | None = Field(default=None, max_length=128)
    advisor_engine: Literal["local_algo", "strategy_algo", "llm", "hybrid"] | None = None
    advisor_profile: str | None = Field(default=None, max_length=64)
    advisor_prompt_mode: Literal["none", "preset"] | None = None
    advisor_preset_id: str | None = Field(default=None, max_length=64)
    advisor_prompt_override: str | None = Field(default=None, max_length=2000)
    advisor_trigger_mode: Literal["always_on", "on_demand"] | None = None


class AdviceRequest(BaseModel):
    omniscient: bool | None = None
    question_tile: str | None = Field(default=None, max_length=8)
    question_text: str | None = Field(default=None, max_length=300)


class RoundReviewRequest(BaseModel):
    profile_id: str | None = Field(default=None, max_length=64)
    focus_seat: int | None = Field(default=None, ge=0, le=3)
    custom_note: str | None = Field(default=None, max_length=300)


class BatchRunRequest(BaseModel):
    rule_id: str = "sichuan_blood"
    rule_overrides: dict[str, Any] = Field(default_factory=dict)
    seat_strategies: list[str] = Field(
        default_factory=lambda: [
            "greedy_shanten",
            "balanced_defensive",
            "random_valid",
            "random_valid",
        ],
        min_length=4,
        max_length=4,
    )
    num_rounds: int = Field(default=30, ge=1, le=200)
    base_seed: int = 42
    rotate_seats: bool = True
    export_report: bool = True


class ReplayListItem(BaseModel):
    filename: str
    size_bytes: int
    modified_at: float
    header: dict[str, Any] = Field(default_factory=dict)


class LLMProfileUpsertRequest(BaseModel):
    profile_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str | None = Field(default=None, max_length=80)
    provider: str = Field(default="openai_compatible", max_length=80)
    base_url: str = Field(min_length=1, max_length=300)
    model: str = Field(min_length=1, max_length=120)
    api_key: str | None = Field(default=None, max_length=500)
    protocol: str = Field(default="openai-chat", max_length=40)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    timeout_seconds: float = Field(default=20.0, ge=2.0, le=120.0)
    fallback_strategy: str = Field(default="greedy_shanten", max_length=64)


class LLMProfileImportEnvRequest(BaseModel):
    env_path: str | None = Field(default=None, max_length=500)
    env_content: str | None = Field(default=None, max_length=8000)


class LLMTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    timeout_seconds: float = Field(default=20.0, ge=2.0, le=60.0)
