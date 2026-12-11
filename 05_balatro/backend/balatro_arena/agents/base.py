from abc import ABC, abstractmethod
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

_PUBLIC_FIELDS = {
    "runId", "decisionSeq", "observationVersion", "ownershipEpoch", "hostPhase", "phase",
    "canAct", "controlMode", "allowHumanTakeover", "hudControlEvents", "roundInfo", "hand",
    "jokers", "consumeables", "shop", "pack", "vouchersOwned", "tags", "handLevels",
    "highestHandScore", "deckPublic", "legalActions", "actionScopes", "lastActionResult", "outcome",
}
_PRIVATE_FIELDS = {
    "audit", "seed", "rngDigest", "canonicalDigest", "deckOrderHash", "private",
    "privateFeatures", "deckOrder", "error", "fault",
}
_CARD_FIELDS = {
    "uid", "slot", "forced", "key", "set", "edition", "debuff", "rank", "suit",
    "enhancement", "seal", "debuffed", "ability", "baseChips", "bonusChips", "cost", "sellCost", "eternal", "perishable", "perishTally", "rental",
}


_ABILITY_NUMBERS = {
    "mult", "t_mult", "t_chips", "Xmult", "x_mult", "chips", "chip_mod", "s_mult",
    "size", "min", "max", "repetitions",
}


def _public_ability(value: dict[str, Any], *, extra: bool = True) -> dict[str, Any]:
    result = {key: value[key] for key in _ABILITY_NUMBERS
              if type(value.get(key)) in (int, float)}
    if extra:
        item = value.get("extra")
        if type(item) in (int, float):
            result["extra"] = item
        elif isinstance(item, dict):
            result["extra"] = _public_ability(item, extra=False)
    return result


def _public_copy(value: Any) -> Any:
    if isinstance(value, dict):
        if value.get("facing") == "back":
            return {key: value[key] for key in ("uid", "slot", "forced") if key in value}
        allowed = _CARD_FIELDS if "uid" in value and "slot" in value else value.keys()
        return {
            key: (_public_ability(item) if key == "ability" else _public_copy(item))
            for key, item in value.items()
            if key in allowed and key not in _PRIVATE_FIELDS and not key.startswith("_")
            and (key != "ability" or isinstance(item, dict))
        }
    if isinstance(value, list):
        return [_public_copy(item) for item in value]
    return deepcopy(value)


def public_view(obs: dict[str, Any]) -> dict[str, Any]:
    """Copy the versioned public projection before passing it to a strategy."""
    return {key: _public_copy(value) for key, value in obs.items() if key in _PUBLIC_FIELDS}


@dataclass(frozen=True)
class AgentDecision:
    action: dict[str, Any]
    thinking: str = ""
    summary: str = ""
    top_candidates: tuple[dict[str, Any], ...] = ()
    latency_ms: float = 0
    fallback_used: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


class Agent(ABC):
    def configure_run(self, seed: str, config: dict[str, Any]) -> None:
        """Reset strategy state for one run."""

    @abstractmethod
    def decide(self, obs: dict[str, Any]) -> AgentDecision:
        """Choose an action from the public observation."""

    def on_committed(self, decision: AgentDecision, settlement: dict[str, Any]) -> None:
        """Receive the public settlement for a committed action."""

    def private_features(self, features: Any) -> None:
        """Optional separate channel supplied by an explicitly authorized caller."""
