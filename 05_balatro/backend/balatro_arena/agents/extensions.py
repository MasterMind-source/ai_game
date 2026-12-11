"""Opt-in Python-side contracts for future strategies and presentation hooks."""

from dataclasses import dataclass
from typing import Any, Protocol


class PrivateFeatureProvider(Protocol):
    def features_for(self, observation: dict[str, Any]) -> Any:
        """Produce features through a separately authorized local source.

        The observation argument is the public view. The runner delivers the
        result only through Agent.private_features, outside the trace and digest.
        """
        ...


@dataclass(frozen=True)
class ModelSlotSpec:
    id: str
    display_name: str
    description: str = ""
    version: str = "0.1.0"
    requires_private_features: bool = False


class RunEventSubscriber(Protocol):
    def on_event(self, event: dict[str, Any]) -> None:
        """Receive a copy of a runner event after the native state commits."""
        ...


class NullEventSubscriber:
    def on_event(self, event: dict[str, Any]) -> None:
        pass
