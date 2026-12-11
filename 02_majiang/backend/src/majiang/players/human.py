"""Human player controller bridging frontend WebSocket/REST interactions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from majiang.core.types import Action, ControllerKind, DecisionResult, PlayerObservation
from majiang.players.base import PlayerController, SeatConfig

WaitingCallback = Callable[[int, PlayerObservation], Any]


class HumanController(PlayerController):
    """Waits asynchronously for a local human player's chosen action index."""

    def __init__(
        self,
        config: SeatConfig,
        *,
        on_waiting: WaitingCallback | None = None,
    ) -> None:
        if config.kind != ControllerKind.HUMAN:
            raise ValueError("HumanController requires ControllerKind.HUMAN.")
        super().__init__(config)
        self.on_waiting = on_waiting
        self._pending_future: asyncio.Future[Action] | None = None
        self.pending_observation: PlayerObservation | None = None
        self.pending_legal_actions: list[Action] = []

    @property
    def is_waiting(self) -> bool:
        return self._pending_future is not None and not self._pending_future.done()

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if not observation.legal_actions:
            raise ValueError("No legal actions provided to HumanController.")

        loop = asyncio.get_running_loop()
        self.pending_observation = observation
        self.pending_legal_actions = list(observation.legal_actions)
        self._pending_future = loop.create_future()

        if self.on_waiting is not None:
            self.on_waiting(self.config.seat, observation)

        try:
            chosen = await self._pending_future
        finally:
            self._pending_future = None
            self.pending_observation = None
            self.pending_legal_actions = []

        return DecisionResult(action=chosen, reasoning_summary="人工玩家操作")

    def submit_action(self, action: Action) -> None:
        if self._pending_future is None or self._pending_future.done():
            raise RuntimeError("Human player is not currently awaiting an action.")
        if action not in self.pending_legal_actions:
            raise ValueError("Submitted action is not in legal_actions.")
        self._pending_future.set_result(action)

    def submit_action_index(self, action_index: int) -> Action:
        if self._pending_future is None or self._pending_future.done():
            raise RuntimeError("Human player is not currently awaiting an action.")
        if not (0 <= action_index < len(self.pending_legal_actions)):
            raise ValueError(
                f"action_index {action_index} out of range [0, {len(self.pending_legal_actions) - 1}]"
            )
        chosen = self.pending_legal_actions[action_index]
        self._pending_future.set_result(chosen)
        return chosen

    def cancel_pending(self) -> None:
        if self._pending_future is not None and not self._pending_future.done():
            self._pending_future.cancel()
