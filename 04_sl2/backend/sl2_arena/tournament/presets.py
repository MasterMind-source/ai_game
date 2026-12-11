"""Reusable tournament requests with resolved seeds and no API keys."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict

from . import TournamentRequest
from .seed_pools import JsonCatalog, Name, SeedPoolStore


class TournamentPresetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name
    config: TournamentRequest


class TournamentPresetStore(JsonCatalog):
    def __init__(self, trace_dir: Path, seed_pools: SeedPoolStore):
        super().__init__(
            trace_dir / "tournament_presets.json", request_model=TournamentPresetRequest
        )
        self.seed_pools = seed_pools

    def save(self, request: TournamentPresetRequest) -> dict:
        config = request.config
        seeds = config.validate_matrix(self.seed_pools)
        fields = config.model_dump(exclude={"agents": {"__all__": {"base_url"}}})
        for agent, saved in zip(config.agents, fields["agents"], strict=True):
            if agent.spec.kind == "llm":
                saved["params"] = {}
        if config.seed_pool_id is not None:
            fields["seeds"] = seeds
            fields["seed_pool_id"] = None
        return self.create({"name": request.name, "config": fields})
