"""Shared configuration for service-owned agents."""

import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .llm import LLMAgent
from .heuristic import HeuristicAgent
from .registry import AlgorithmSpec, registry_snapshot


LLM_OPTIONS = (
    "connect_timeout",
    "first_token_timeout",
    "step_timeout",
    "persona",
    "system_prompt",
)


def build_llm(options, registry=None):
    configured_url = os.environ.get("SL2_ARENA_LLM_BASE_URL")
    base_url = options.get("base_url") or configured_url
    model = options.get("model") or os.environ.get("SL2_ARENA_LLM_MODEL")
    if not (model and base_url):
        raise ValueError("LLM agent requires model and base_url")
    key_value = options.get("api_key")
    key = (
        key_value.get_secret_value() if isinstance(key_value, SecretStr) else key_value
    )
    if key and ("\r" in key or "\n" in key or not key.isascii()):
        raise ValueError("Invalid LLM API key format")
    if not key and base_url == configured_url:
        key = os.environ.get("SL2_ARENA_LLM_API_KEY")
    overrides = {}
    for field in LLM_OPTIONS:
        value = options.get(field)
        if value is None:
            value = os.environ.get(f"SL2_ARENA_LLM_{field.upper()}")
        if value is not None:
            overrides[field] = float(value) if field.endswith("_timeout") else value
    return LLMAgent(
        model,
        base_url=base_url,
        api_key=key,
        fallback=HeuristicAgent(),
        **overrides,
    )


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["heuristic", "algorithm", "llm"] = "heuristic"
    algorithm_id: str | None = None
    params: dict = Field(default_factory=dict)
    model: str | None = None
    base_url: str | None = None
    api_key: SecretStr | None = Field(default=None, exclude=True)

    connect_timeout: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    first_token_timeout: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    step_timeout: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    persona: str | None = None
    system_prompt: str | None = None

    @property
    def spec(self):
        return self.resolve_spec(registry_snapshot())

    def resolve_spec(self, registry):
        if (
            self.type == "heuristic"
            and self.algorithm_id in (None, "heuristic")
            and "heuristic" not in {spec.id for spec in registry.list_algorithms()}
        ):
            return AlgorithmSpec(
                "heuristic",
                "内部启发式回退",
                "Internal",
                "#34d399",
                "1.0.0",
                "仅供服务内部兼容调用的启发式代理。",
            )
        algorithm_id = self.algorithm_id
        if algorithm_id is None:
            if self.type == "llm":
                algorithm_id = "llm"
            elif self.type == "heuristic":
                algorithm_id = "heuristic"
            else:
                algorithm_id = next(
                    (
                        item.id
                        for item in registry.list_algorithms()
                        if item.kind != "llm" and item.available
                    ),
                    None,
                )
                if algorithm_id is None:
                    raise ValueError("No registered algorithm is available")
        try:
            spec = registry.get_algorithm(algorithm_id)
        except KeyError as error:
            raise ValueError("Unknown algorithm_id") from error
        if (
            self.type == "llm"
            and spec.kind != "llm"
            or self.type == "algorithm"
            and spec.kind != "algorithm"
        ):
            raise ValueError("Agent type and algorithm_id disagree")
        return spec

    def build(self, registry=None):
        registry = registry or registry_snapshot()
        spec = self.resolve_spec(registry)
        if self.type == "heuristic" and spec.id == "heuristic":
            return HeuristicAgent()
        if spec.kind == "llm":
            if self.params:
                raise ValueError("LLM configuration uses top-level fields")
            return registry.create_agent(
                spec.id,
                {
                    "model": self.model,
                    "base_url": self.base_url,
                    "api_key": self.api_key,
                    **{
                        field: getattr(self, field)
                        for field in LLM_OPTIONS
                        if getattr(self, field) is not None
                    },
                },
            )
        params = dict(spec.default_params)
        params.update(self.params)
        return registry.create_agent(spec.id, params)
