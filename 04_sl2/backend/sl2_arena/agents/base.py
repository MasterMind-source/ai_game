"""Decision interface and validation of actions offered by the engine."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


def public_view(observation: dict) -> dict:
    """Copy a public observation without audit data or the ordered draw pile."""
    hidden = {
        "audit",
        "rng",
        "rngcounters",
        "rngstate",
        "seed",
        "rawseed",
        "stringseed",
        "numericseed",
        "canonicaldigest",
        "hudcontrolevents",
    }

    def copy(value, *, draw_pile=False):
        if isinstance(value, dict):
            return {
                key: copy(item, draw_pile=key == "drawPile")
                for key, item in value.items()
                if key.lower() not in hidden
                and (not draw_pile or key in {"count", "composition"})
            }
        if isinstance(value, list):
            return [copy(item) for item in value]
        return value

    return copy(observation)


@dataclass(frozen=True)
class AgentDecision:
    action_id: int | None = None
    indices: tuple[int, ...] | None = None
    cancel: bool = False
    thinking: str = ""
    summary: str = ""
    latency_ms: int = 0
    tokens: dict[str, int] = field(default_factory=dict)
    fallback_used: bool = False
    top_candidates: tuple[dict, ...] = ()
    decision_summary: str = ""

    def resolve(self, observation: dict) -> dict:
        """Return the action or selection fields for submit using this live window."""
        if self.action_id is not None:
            if (
                type(self.action_id) is not int
                or self.indices is not None
                or self.cancel
            ):
                raise ValueError("Expected one integer action_id without a selection")
            for action in observation["legalActions"]:
                if action["actionId"] == self.action_id:
                    return {"action": action}
            raise ValueError(f"Action {self.action_id} is not in this decision")
        scope = observation.get("selectionScope")
        if not scope:
            raise ValueError("No active selection")
        if self.cancel and self.indices is None and scope["cancelable"]:
            return {
                "selection": {"selectionId": scope["selectionId"], "mode": "cancel"}
            }
        indices = self.indices
        if (
            self.cancel
            or indices is None
            or not scope["min"] <= len(indices) <= scope["max"]
            or (not indices and not scope.get("allowEmpty", scope["min"] == 0))
        ):
            raise ValueError("Invalid selection size or cancellation")
        allowed = {item["index"] for item in scope["candidates"]}
        if any(
            type(index) is not int or index not in allowed for index in indices
        ) or len(set(indices)) != len(indices):
            raise ValueError("Selection indices must be unique and in range")
        return {
            "selection": {
                "selectionId": scope["selectionId"],
                "mode": "take",
                "indices": list(indices),
            }
        }


class Agent(ABC):
    def configure_run(self, seed: str) -> None:
        """Initialize per-run policy state if needed."""

    def decide(self, observation: dict) -> AgentDecision:
        return self._decide(public_view(observation))

    @abstractmethod
    def _decide(self, observation: dict) -> AgentDecision:
        """Choose an action from the public observation."""
