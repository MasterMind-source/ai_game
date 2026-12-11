import argparse
import json
import secrets
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .agents import Agent, AgentDecision
from .agents.registry import AlgorithmRegistry
from .agents.replay import ReplayAgent
from .rpc import HostConfig, Runtime
from .runner import PACING, RunOrchestrator
from .tournament import DEFAULT_AGENTS, TournamentRequest, run_tournament


class SimpleAgent(Agent):
    """Exercise the native loop with a small deterministic policy."""

    def decide(self, obs: dict[str, Any]) -> AgentDecision:
        legal = obs["legalActions"]
        scopes = obs["actionScopes"]
        for kind in ("finish_victory", "select_blind", "cash_out", "next_round", "skip_pack"):
            if kind in legal:
                return AgentDecision({"kind": kind})
        for kind in ("play_hand", "discard_hand"):
            if kind in legal:
                scope = scopes[kind]
                selected = list(scope["forcedHandUids"])
                selected.extend(uid for uid in scope["uids"] if uid not in selected)
                return AgentDecision({"kind": kind, "handUids": selected[:scope["maxCards"]]})
        raise RuntimeError(f"no supported action in {obs['phase']}: {legal}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run an isolated Balatro Arena host.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list-agents")
    tournament = commands.add_parser("tournament")
    tournament.add_argument("--seed", required=True)
    tournament.add_argument("--agents", nargs="+", default=DEFAULT_AGENTS)
    tournament.add_argument("--output", type=Path, required=True)
    tournament.add_argument("--concurrency", type=int, default=2)
    tournament.add_argument("--max-decisions", type=int)
    tournament.add_argument("--timeout", type=float, default=180)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--trace-dir", type=Path)
    run = commands.add_parser("run")
    run.add_argument("--agent", default="greedy_score")
    run.add_argument("--seed")
    run.add_argument("--deck", default="b_red")
    run.add_argument("--stake", type=int, default=1)
    run.add_argument("--challenge")
    run.add_argument("--speed", type=int, choices=(1, 2, 4), default=1)
    run.add_argument("--trace", type=Path)
    run.add_argument("--max-actions", type=int)
    run.add_argument("--allow-human-takeover", action="store_true")
    replay = commands.add_parser("replay")
    replay.add_argument("trace", type=Path)
    for command in (run, replay):
        command.add_argument("--gui", action="store_true")
        command.add_argument("--pace", choices=tuple(PACING), default="instant")
        command.add_argument("--artifact", type=Path)
        command.add_argument("--love-bin", type=Path)
        command.add_argument("--windows-runtime-dir", type=Path)
        command.add_argument("--runtime", type=Runtime, choices=list(Runtime))
    args = parser.parse_args()
    try:
        if args.command == "list-agents":
            print(json.dumps([asdict(spec) for spec in AlgorithmRegistry().list_algorithms()],
                             ensure_ascii=False, indent=2))
            return 0
        if args.command == "serve":
            import uvicorn

            from .server.app import create_app
            from .server.manager import ArenaManager

            manager = ArenaManager(args.trace_dir) if args.trace_dir else None
            uvicorn.run(create_app(manager), host="127.0.0.1", port=args.port)
            return 0
        if args.command == "tournament":
            request = TournamentRequest(seed=args.seed, agents=tuple(args.agents),
                                        concurrency=args.concurrency, timeout=args.timeout,
                                        max_decisions=args.max_decisions)
            report = run_tournament(request, args.output)
            print(json.dumps(report["ranking"], ensure_ascii=False))
            return 0
        agent = (ReplayAgent(args.trace) if args.command == "replay"
                 else AlgorithmRegistry().create_agent(args.agent))
        runtime = args.runtime
        if runtime is None and isinstance(agent, ReplayAgent):
            runtime = Runtime(agent.header["runtime"]["runtime"])
        runner = RunOrchestrator(HostConfig(
            runtime=runtime or Runtime.LINUX_LOVE, artifact=args.artifact, love_bin=args.love_bin,
            windows_runtime_dir=args.windows_runtime_dir, no_sleep=not args.gui, headless=not args.gui,
        ), pace=args.pace)
        if isinstance(agent, ReplayAgent):
            terminal = runner.run(agent, **agent.header["run"])
        else:
            terminal = runner.run(
                agent, seed=args.seed or secrets.token_hex(4).upper(), deck=args.deck,
                stake=args.stake, challenge=args.challenge, speed=args.speed, trace_path=args.trace,
                max_actions=args.max_actions, allow_human_takeover=args.allow_human_takeover,
            )
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps({"outcome": terminal["outcome"], "roundInfo": terminal["roundInfo"]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
