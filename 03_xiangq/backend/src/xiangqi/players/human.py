"""Human interactive player controller bridged to REST / WebSocket."""
from __future__ import annotations

import asyncio
import time

from xiangqi.core.board import ucci_to_move

from .base import DecisionResult, FairObservation, PlayerController, SeatConfig


class HumanController(PlayerController):
    def __init__(self, seat: SeatConfig) -> None:
        super().__init__(seat)
        self._queue: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self._seen_action_ids: set[str] = set()

    def submit_ucci(self, ucci: str, client_action_id: str | None = None) -> bool:
        """Enqueue a human move; returns False if client_action_id is a duplicate."""
        if client_action_id:
            if client_action_id in self._seen_action_ids:
                return False
            self._seen_action_ids.add(client_action_id)
        self._queue.put_nowait((ucci.strip().lower(), client_action_id or ""))
        return True

    def clear_pending(self) -> None:
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def decide(self, observation: FairObservation) -> DecisionResult:
        t0 = time.perf_counter()
        legal_set = set(observation.legal_moves)
        while True:
            ucci, _ = await self._queue.get()
            try:
                move = ucci_to_move(ucci)
            except ValueError:
                continue
            if move in legal_set:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return DecisionResult(
                    move=move,
                    elapsed_ms=elapsed_ms,
                    source="human",
                    utterance=None,
                )
