"""Ordered HUD events from REST and game threads to async subscribers."""

import asyncio
import time
from threading import Lock


class HudHub:
    def __init__(self):
        self._lock = Lock()
        self._origin = time.monotonic()
        self._sequence = 0
        self._subscribers = {}
        self._layout: dict | None = None
        self._runs: dict[str, dict[str, dict]] = {}
        self._tournaments: dict[str, dict] = {}

    def broadcast(self, kind: str, payload: dict) -> None:
        with self._lock:
            self._sequence += 1
            event = {
                "type": kind,
                "seq": self._sequence,
                "elapsed_ms": round((time.monotonic() - self._origin) * 1000),
                **payload,
            }
            if kind == "layout_changed":
                self._layout = event
            elif kind == "tournament_update":
                self._tournaments[event["tournament_id"]] = event
            elif kind in {"run_meta", "state_snapshot", "run_finished"}:
                self._runs.setdefault(event["run_id"], {})[kind] = event
                if kind == "run_finished":
                    if len(self._runs) > 128:
                        oldest = next(
                            (
                                key
                                for key, records in self._runs.items()
                                if "run_finished" in records
                            ),
                            None,
                        )
                        if oldest:
                            del self._runs[oldest]
            for queue, (loop, matches) in list(self._subscribers.items()):
                if matches(event):
                    try:
                        loop.call_soon_threadsafe(self._enqueue, queue, event)
                    except RuntimeError:
                        del self._subscribers[queue]

    def subscribe(
        self, *, tournaments=False, tournament_id=None, run_id=None
    ) -> tuple[asyncio.Queue, list[dict]]:
        def matches(event):
            tid = event.get("tournament_id")
            if tid and not (tournaments or tournament_id or run_id):
                return False
            if tournament_id and tid != tournament_id:
                return False
            return (
                not run_id
                or event.get("run_id") == run_id
                or (tournament_id and event["type"] == "tournament_update")
            )

        queue = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers[queue] = asyncio.get_running_loop(), matches
            initial = [self._layout] if self._layout and matches(self._layout) else []
            for events in self._runs.values():
                active = "run_finished" not in events
                initial.extend(
                    event
                    for event in events.values()
                    if (active or event.get("tournament_id") or run_id)
                    and matches(event)
                )
            initial.extend(
                event for event in self._tournaments.values() if matches(event)
            )
            if run_id and run_id not in self._runs:
                for tournament in self._tournaments.values():
                    if tournament_id and tournament["tournament_id"] != tournament_id:
                        continue
                    for participant in tournament.get("participants", ()):
                        if participant.get("run_id") == run_id:
                            initial.append(
                                {
                                    "type": "run_meta"
                                    if participant["status"] in {"queued", "running"}
                                    else "run_finished",
                                    "seq": tournament["seq"],
                                    "revision": tournament.get("revision", 0),
                                    "elapsed_ms": tournament["elapsed_ms"],
                                    **participant,
                                    "tournament_id": tournament["tournament_id"],
                                }
                            )
            initial.sort(key=lambda event: event["seq"])
        return queue, initial

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers.pop(queue, None)

    def _enqueue(self, queue: asyncio.Queue, event: dict) -> None:
        with self._lock:
            if queue not in self._subscribers:
                return
            if queue.full():
                del self._subscribers[queue]
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(event)
