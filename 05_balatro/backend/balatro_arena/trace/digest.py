from collections.abc import Mapping
from typing import Any


class ReplayDrift(RuntimeError):
    """A strict replay diverged from the recorded decisions or native state."""


def diff(expected: Any, actual: Any, path: str = "$") -> list[str]:
    if isinstance(expected, Mapping) and isinstance(actual, Mapping):
        result = []
        for key in sorted(expected.keys() | actual.keys()):
            if key not in expected or key not in actual:
                result.append(f"{path}.{key}: {expected.get(key)!r} vs {actual.get(key)!r}")
            else:
                result.extend(diff(expected[key], actual[key], f"{path}.{key}"))
        return result
    if isinstance(expected, list) and isinstance(actual, list):
        result = diff(len(expected), len(actual), f"{path}.length")
        for index, (before, after) in enumerate(zip(expected, actual)):
            result.extend(diff(before, after, f"{path}[{index}]"))
        return result
    if type(expected) is type(actual) and expected == actual:
        return []
    return [f"{path}: expected {expected!r}, got {actual!r}"]


def require_match(expected: Any, actual: Any, where: str) -> None:
    changes = diff(expected, actual)
    if changes:
        raise ReplayDrift(f"{where}\n" + "\n".join(changes[:16]))


def checkpoint(obs: dict[str, Any]) -> dict[str, Any]:
    audit = obs["audit"]
    return {
        "phase": obs["phase"],
        "canonical_hash": audit["canonicalDigest"],
        "rng_digest": audit["rngDigest"],
        "deck_order_hash": audit["deckOrderHash"],
        "round_info": obs["roundInfo"],
        "sections": audit.get("sections", {}),
    }
