"""Pre-written (scripted/heuristic) AI strategies package."""

from __future__ import annotations

from majiang.core.types import DecisionResult, PlayerObservation
from majiang.players.base import PlayerController, SeatConfig


class BaseScriptedStrategy(PlayerController):
    """Base class for deterministic/heuristic/AI-authored code strategies (no chat)."""

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        if config.chat_enabled:
            raise ValueError("Scripted AI strategies cannot enable AI chat mode.")
        super().__init__(config)
        self.seed = seed

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        raise NotImplementedError("Subclasses must implement decide().")


from majiang.players.scripted.heuristics import (
    BalancedDefensiveStrategy,
    GreedyShantenStrategy,
)
from majiang.players.scripted.random_valid import RandomValidStrategy
from majiang.players.scripted.registry import (
    StrategyRegistry,
    default_strategy_registry,
)

__all__ = [
    "BalancedDefensiveStrategy",
    "BaseScriptedStrategy",
    "GreedyShantenStrategy",
    "RandomValidStrategy",
    "StrategyRegistry",
    "default_strategy_registry",
]
