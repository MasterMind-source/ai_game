"""Simulation pace controller supporting fast batch runs and slow interactive spectating."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from majiang.core.types import SimulationPaceMode


@dataclass
class PaceController:
    """Controls execution tempo between engine ticks."""

    mode: SimulationPaceMode = SimulationPaceMode.FAST
    delay_seconds: float = 1.0
    paused: bool = False
    _resume_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    _step_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    def __post_init__(self) -> None:
        if not self.paused:
            self._resume_event.set()

    def pause(self) -> None:
        self.paused = True
        self._resume_event.clear()

    def resume(self) -> None:
        self.paused = False
        self._resume_event.set()

    def step_once(self) -> None:
        """Advance exactly one tick when paused."""
        self._step_event.set()

    def set_delay(self, delay_seconds: float) -> None:
        self.delay_seconds = max(0.0, delay_seconds)

    async def wait_tick(self) -> None:
        """Called by the engine between visible actions."""
        if self.mode == SimulationPaceMode.FAST:
            return

        if self.paused:
            resume_task = asyncio.create_task(self._resume_event.wait())
            step_task = asyncio.create_task(self._step_event.wait())
            done, pending = await asyncio.wait(
                {resume_task, step_task}, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            if step_task in done:
                self._step_event.clear()
            return

        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)

    async def wait_win_pause(self, min_seconds: float = 0.45) -> None:
        """Give frontend enough window after a win event to pause for the win animation,
        then block until resumed so no other seat acts while win settlement plays."""
        if self.mode == SimulationPaceMode.FAST:
            return

        if not self.paused:
            wait_s = max(self.delay_seconds, min_seconds)
            if wait_s > 0:
                await asyncio.sleep(wait_s)

        if self.paused:
            await self.wait_tick()
