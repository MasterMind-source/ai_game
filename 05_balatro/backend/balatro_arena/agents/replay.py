import json
from pathlib import Path
from typing import Any

from ..trace import TRACE_VERSION, ReplayDrift, checkpoint, require_match
from .base import Agent, AgentDecision


def _selection(value: Any, allowed: list, minimum: int, maximum: int,
               required: list | None = None) -> bool:
    return (
        isinstance(value, list) and all(isinstance(uid, str) for uid in value)
        and minimum <= len(value) <= maximum and len(set(value)) == len(value)
        and all(uid in allowed for uid in value) and all(uid in value for uid in required or [])
    )


def is_legal(action: dict[str, Any], obs: dict[str, Any]) -> bool:
    kind = action.get("kind")
    if kind not in obs["legalActions"]:
        return False
    scope = obs["actionScopes"][kind]
    if kind in {"play_hand", "discard_hand"}:
        return _selection(action.get("handUids"), scope["uids"], scope["minCards"],
                          scope["maxCards"], scope["forcedHandUids"])
    if kind in {"reorder_hand", "reorder_jokers"}:
        return _selection(action.get("uids"), scope["uids"], len(scope["uids"]), len(scope["uids"]))
    if "cards" in scope:
        uid = action.get("packCardUid" if kind == "pick_pack_card" else "cardUid")
        option = next((card for card in scope["cards"] if card["uid"] == uid), None)
        if option is None:
            return False
        if "minTargets" not in option:
            return "targetHandUids" not in action
        return _selection(action.get("targetHandUids", []), option["targetHandUids"],
                          option["minTargets"], option["maxTargets"], option["forcedHandUids"])
    return True


class ReplayAgent(Agent):
    def __init__(self, path: Path):
        with path.open(encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream]
        if (len(rows) < 2 or rows[0].get("event") != "trace_header"
                or rows[0].get("trace_version") != TRACE_VERSION
                or rows[-1].get("event") != "terminal"):
            raise ValueError("expected a complete Phase 1 trace")
        self.header = rows[0]
        self.terminal = rows[-1]
        self.decisions = rows[1:-1:2]
        self.settlements = rows[2:-1:2]
        if len(self.decisions) != len(self.settlements):
            raise ValueError("trace has an unmatched decision")
        for index, (decision, settlement) in enumerate(zip(self.decisions, self.settlements), 1):
            if (decision.get("event") != "decision" or settlement.get("event") != "settlement"
                    or decision.get("index") != index or settlement.get("index") != index):
                raise ValueError(f"invalid trace event sequence at decision {index}")
        self.index = 0

    def configure_run(self, seed: str, config: dict[str, Any]) -> None:
        self.index = 0
        require_match(self.header["run"], {"seed": seed, **config}, "replay run configuration")

    def validate_runtime(self, runtime: dict[str, Any]) -> None:
        require_match(self.header["runtime"], runtime, "replay runtime")

    @property
    def should_abandon(self) -> bool:
        return self.index == len(self.decisions) and self.terminal["outcome"] == "abandoned"

    def validate_pre(self, obs: dict[str, Any]) -> None:
        if self.index == len(self.decisions):
            raise ReplayDrift("trace exhausted before the run reached its terminal state")
        row = self.decisions[self.index]
        require_match(row["phase"], obs["phase"], f"decision {self.index + 1} phase")
        expected = {**row["checkpoint"], "canonical_hash": row["canonical_pre_hash"]}
        require_match(expected, checkpoint(obs), f"decision {self.index + 1} pre-state")

    def decide(self, obs: dict[str, Any]) -> AgentDecision:
        if self.index == len(self.decisions):
            raise ReplayDrift("trace exhausted before the run reached its terminal state")
        row = self.decisions[self.index]
        require_match(row["phase"], obs["phase"], f"decision {self.index + 1} phase")
        if not is_legal(row["action"], obs):
            kind = row["action"].get("kind")
            raise ReplayDrift(f"decision {self.index + 1} action {row['action']!r} is illegal. "
                              f"Live scope is {obs['actionScopes'].get(kind)!r}")
        return AgentDecision(row["action"])

    def validate_post(self, obs: dict[str, Any]) -> None:
        row = self.settlements[self.index]
        expected = {**row["checkpoint"], "canonical_hash": row["canonical_post_hash"]}
        require_match(expected, checkpoint(obs), f"decision {self.index + 1} post-state")
        self.index += 1

    def validate_terminal(self, obs: dict[str, Any]) -> None:
        require_match(len(self.decisions), self.index, "replay decision count")
        require_match(self.terminal["outcome"], obs["outcome"], "replay terminal outcome")
        require_match(self.terminal["checkpoint"], checkpoint(obs), "replay terminal state")
