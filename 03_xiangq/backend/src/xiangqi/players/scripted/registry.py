"""Strategy registry supporting built-in baselines + auto-discovery of strategies/xiangqi_v1/*.py."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from xiangqi.core.constants import BLACK, RED
from xiangqi.players.base import BaseXiangqiStrategy, SeatConfig, StrategyInitConfig

from .baselines import (
    AlphaBetaD3BaselineStrategy,
    GreedyBaselineStrategy,
    RandomBaselineStrategy,
)
from .sandbox import ProcessSandboxSupervisor, ScriptedAIController, audit_strategy_source

PROJECT_ROOT = Path(__file__).resolve().parents[5]
STRATEGIES_DIR = PROJECT_ROOT / "strategies" / "xiangqi_v1"


@dataclass(frozen=True, slots=True)
class StrategyMetadata:
    strategy_id: str
    display_name: str
    tier: str
    is_builtin: bool
    path: Path | None = None
    sha256: str | None = None
    description: str = ""


BUILTIN_STRATEGIES: dict[str, tuple[type[BaseXiangqiStrategy], str, str]] = {
    "baseline_ab_d3": (
        AlphaBetaD3BaselineStrategy,
        "AlphaBeta-D3 标尺",
        "3 层迭代加深 Alpha-Beta + 简化子力位置表 + MVV-LVA 排序",
    ),
    "baseline_greedy": (
        GreedyBaselineStrategy,
        "子力贪心标尺",
        "1 层吃子与基础子力静态评估",
    ),
    "baseline_random": (
        RandomBaselineStrategy,
        "随机合法标尺",
        "纯随机合法走法，用作下限校验",
    ),
}


class StrategyRegistry:
    def __init__(self, plugins_dir: Path | None = None) -> None:
        self.plugins_dir = plugins_dir or STRATEGIES_DIR

    def list_strategies(self) -> list[StrategyMetadata]:
        items: list[StrategyMetadata] = []
        for sid, (_, name, desc) in BUILTIN_STRATEGIES.items():
            items.append(
                StrategyMetadata(
                    strategy_id=sid,
                    display_name=name,
                    tier="builtin",
                    is_builtin=True,
                    description=desc,
                )
            )
        if self.plugins_dir.exists():
            for fp in sorted(self.plugins_dir.glob("*.py")):
                if fp.name.startswith("_"):
                    continue
                src = fp.read_text(encoding="utf-8")
                sha = hashlib.sha256(src.encode("utf-8")).hexdigest()
                report = audit_strategy_source(src)
                tag_str = ", ".join(report.tech_tags) if report.tech_tags else "custom"
                items.append(
                    StrategyMetadata(
                        strategy_id=fp.stem,
                        display_name=fp.stem,
                        tier="model",
                        is_builtin=False,
                        path=fp,
                        sha256=sha,
                        description=f"外部策略插件 ({tag_str})",
                    )
                )
        return items

    def get_metadata(self, strategy_id: str) -> StrategyMetadata:
        for item in self.list_strategies():
            if item.strategy_id == strategy_id:
                return item
        raise KeyError(f"STRATEGY_NOT_FOUND: {strategy_id}")

    def create_controller(
        self,
        seat: SeatConfig,
        *,
        seed: int | None = None,
        sandboxed: bool = True,
    ) -> ScriptedAIController:
        sid = seat.strategy_id or "baseline_ab_d3"
        meta = self.get_metadata(sid)
        side_int = RED if seat.side == "RED" else BLACK
        init_cfg = StrategyInitConfig(
            side=side_int,
            strategy_id=sid,
            seed=seed,
            move_time_budget_ms=float(seat.move_time_budget_ms),
        )
        if meta.is_builtin:
            cls = BUILTIN_STRATEGIES[sid][0]
            return ScriptedAIController(
                seat,
                strategy=cls(init_cfg),
                strategy_version="builtin-v1",
            )
        assert meta.path is not None
        if sandboxed:
            sup = ProcessSandboxSupervisor(
                meta.path,
                init_cfg,
                strategy_version=meta.sha256[:12] if meta.sha256 else None,
            )
            return ScriptedAIController(
                seat,
                supervisor=sup,
                strategy_version=meta.sha256,
            )
        raise ValueError("External strategies must run inside ProcessSandboxSupervisor")


default_strategy_registry = StrategyRegistry()
