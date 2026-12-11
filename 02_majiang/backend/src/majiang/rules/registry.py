"""Component registry for pluggable Mahjong rule modules."""

from __future__ import annotations

from collections import defaultdict
from typing import Any


class RuleRegistry:
    """Central registry mapping (category, component_id) -> factory/class."""

    def __init__(self) -> None:
        self._components: dict[str, dict[str, Any]] = defaultdict(dict)

    def register(self, category: str, component_id: str, factory: Any) -> None:
        self._components[category][component_id] = factory

    def get(self, category: str, component_id: str) -> Any:
        if component_id not in self._components[category]:
            raise KeyError(f"Unknown rule component: {category}/{component_id}")
        return self._components[category][component_id]

    def list_components(self, category: str | None = None) -> dict[str, list[str]]:
        if category is not None:
            return {category: sorted(self._components[category].keys())}
        return {k: sorted(v.keys()) for k, v in self._components.items()}


default_registry = RuleRegistry()
