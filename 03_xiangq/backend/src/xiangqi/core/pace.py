"""Asynchronous pace controller decoupling engine execution from slow spectate playback."""
from __future__ import annotations

import asyncio


class PaceController:
    def __init__(
        self,
        mode: str = "slow",
        delay_ms: int = 600,
        paused: bool = False,
    ) -> None:
        self.mode: str = mode if mode in ("slow", "fast") else "slow"
        self.delay_ms: int = max(0, min(5000, int(delay_ms)))
        self.paused: bool = paused
        self._resume_event = asyncio.Event()
        self._step_budget = 0
        if not paused:
            self._resume_event.set()

    def pause(self) -> None:
        self.paused = True
        self._step_budget = 0
        self._resume_event.clear()

    def resume(self) -> None:
        self.paused = False
        self._step_budget = 0
        self._resume_event.set()

    def step_once(self) -> None:
        self.paused = True
        self._step_budget += 1
        self._resume_event.set()

    def set_delay_ms(self, delay_ms: int) -> None:
        self.delay_ms = max(0, min(5000, int(delay_ms)))

    def snapshot(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "delay_ms": self.delay_ms,
            "paused": self.paused,
        }

    async def wait_tick(self) -> None:
        if self.mode == "fast" and not self.paused:
            return
        while self.paused:
            await self._resume_event.wait()
            if self.paused:
                if self._step_budget > 0:
                    self._step_budget -= 1
                    if self._step_budget == 0:
                        self._resume_event.clear()
                    return
                self._resume_event.clear()
        if self.delay_ms > 0:
            await asyncio.sleep(self.delay_ms / 1000.0)
