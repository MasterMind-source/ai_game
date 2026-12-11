"""Atomic rule component interfaces for pluggable Mahjong rule assembly."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from majiang.core.state import TableState
from majiang.core.types import Action

EmitEventFn = Callable[[str, int | None, dict[str, Any]], None]


class TileSetComponent(Protocol):
    name: str
    candidate_tiles: tuple[str, ...]

    def build_wall(self, seed: int) -> list[str]: ...


class SetupPhaseComponent(Protocol):
    name: str

    async def run_setup(
        self,
        state: TableState,
        controllers: dict[int, Any],
        emit_event: EmitEventFn,
    ) -> None: ...


class ActionRuleComponent(Protocol):
    name: str

    def get_self_turn_actions(
        self,
        state: TableState,
        seat: int,
        win_validator: WinValidatorComponent,
        *,
        drawn_tile: str | None = None,
        after_peng: bool = False,
    ) -> list[Action]: ...

    def get_discard_response_actions(
        self,
        state: TableState,
        seat: int,
        discard_seat: int,
        discard_tile: str,
        win_validator: WinValidatorComponent,
        *,
        is_rob_gang: bool = False,
    ) -> list[Action]: ...

    def resolve_responses(
        self, proposals: list[Action], discard_seat: int
    ) -> list[Action]: ...


class WinValidatorComponent(Protocol):
    name: str

    def can_win(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> bool: ...


class ScoringComponent(Protocol):
    name: str

    def score_gang(
        self,
        state: TableState,
        seat: int,
        gang_type: str,
        from_seat: int | None,
        tile: str,
    ) -> dict[str, Any]: ...

    def score_win(
        self,
        state: TableState,
        winner_seat: int,
        win_tile: str,
        win_kind: str,
        from_seat: int | None,
        extra_flags: dict[str, Any],
    ) -> dict[str, Any]: ...

    def score_exhaustive_draw(
        self,
        state: TableState,
        win_validator: WinValidatorComponent,
        candidate_tiles: tuple[str, ...],
    ) -> dict[str, Any]: ...


class RoundFlowComponent(Protocol):
    name: str

    def should_end_round(self, state: TableState) -> bool: ...


@dataclass
class AssembledRuleSet:
    """Validated, ready-to-run Mahjong rule bundle assembled from declarative config."""

    rule_id: str
    display_name: str
    tile_set: TileSetComponent
    setup_phases: list[SetupPhaseComponent]
    action_rules: ActionRuleComponent
    win_validator: WinValidatorComponent
    scoring: ScoringComponent
    round_flow: RoundFlowComponent
    options: dict[str, Any] = field(default_factory=dict)
