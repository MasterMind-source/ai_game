from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from pathlib import Path
import re
from threading import Event
from typing import Any

from ..agents.registry import AlgorithmRegistry
from ..rpc import HostConfig
from ..runner import RunCancelled, RunOrchestrator
from ..trace.atomic import write_json
from .ranking import rank_results, run_result


DEFAULT_AGENTS = ("greedy_score", "ev_baseline", "archetype_planner")


@dataclass(frozen=True)
class TournamentRequest:
    seed: str
    agents: tuple[str, ...] = DEFAULT_AGENTS
    concurrency: int = 2
    timeout: float = 180
    max_decisions: int | None = None
    deck: str = "b_red"
    stake: int = 1
    challenge: str | None = None

    def validate(self, registry: AlgorithmRegistry) -> None:
        if not re.fullmatch(r"[A-Z0-9]{1,8}", self.seed):
            raise ValueError("seed must contain 1–8 uppercase letters or digits")
        if not self.agents or len(set(self.agents)) != len(self.agents):
            raise ValueError("expected distinct tournament agents")
        if not 1 <= self.concurrency <= 16 or not 0 < self.timeout < float("inf"):
            raise ValueError("invalid concurrency or timeout")
        if self.max_decisions is not None and self.max_decisions < 0:
            raise ValueError("invalid decision limit")
        available = {spec.id for spec in registry.list_algorithms()
                     if spec.available and spec.kind == "algorithm"}
        if not set(self.agents) <= available:
            raise ValueError("unknown or unavailable tournament agent")


def run_tournament(
    request: TournamentRequest, output_dir: Path, *, host_config: HostConfig = HostConfig(),
    cancel: Event | None = None, registry: AlgorithmRegistry | None = None,
) -> dict[str, Any]:
    registry = registry or AlgorithmRegistry()
    request.validate(registry)
    output_dir.mkdir(parents=True, exist_ok=True)
    cancel = cancel or Event()
    host_config = replace(host_config, headless=True, no_sleep=True, mode="run")

    def play(item: tuple[int, str]) -> tuple[dict, list]:
        index, agent_id = item
        run_id = f"match-{index + 1:03d}"
        spec = registry.get_algorithm(agent_id)
        row = {"id": run_id, "agent": agent_id, "seed": request.seed,
               "implementation_sha256": spec.implementation_sha256}
        timeline: list[dict] = []

        def record(event: dict) -> None:
            if event["event"] != "decision_committed":
                return
            obs = event["observation"]
            info = obs["roundInfo"]
            timeline.append({
                "decision": event["index"], "action": event["action"]["kind"],
                "phase": obs["phase"], "ante": info["ante"], "round": info["round"],
                "chips": info["chips"], "dollars": info["dollars"],
            })

        try:
            runner = RunOrchestrator(host_config, on_event=record, cancel=cancel,
                                     run_timeout=request.timeout)
            terminal = runner.run(
                registry.create_agent(agent_id), seed=request.seed, deck=request.deck,
                stake=request.stake, challenge=request.challenge, max_actions=request.max_decisions,
            )
            row.update(status="completed", decisions=len(timeline), **run_result(terminal))
        except RunCancelled:
            row.update(status="cancelled")
        except TimeoutError as exc:
            row.update(status="timeout", error=str(exc))
        except Exception as exc:
            row.update(status="crash", error=str(exc)[:2048])
        return row, timeline

    with ThreadPoolExecutor(max_workers=request.concurrency, thread_name_prefix="arena-match") as pool:
        try:
            matches = list(pool.map(play, enumerate(request.agents)))
        except BaseException:
            cancel.set()
            raise

    results = [row for row, _ in matches]
    report = {"schema_version": 1, "status": "cancelled" if cancel.is_set() else "completed",
              "request": asdict(request), "results": results,
              "ranking": rank_results(results)}
    write_json(output_dir / "recording_timeline.json", {
        "schema_version": 1, "seed": request.seed,
        "matches": {row["id"]: entries for row, entries in matches},
    })
    write_json(output_dir / "tournament_report.json", report)
    return report
