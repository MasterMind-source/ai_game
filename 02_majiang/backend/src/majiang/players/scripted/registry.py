"""Pluggable registry for pre-written (scripted) AI strategies with sandboxed arena auto-discovery."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from majiang.core.types import ControllerKind
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.players.scripted.heuristics import (
    BalancedDefensiveStrategy,
    GreedyShantenStrategy,
)
from majiang.players.scripted.random_valid import RandomValidStrategy
from majiang.players.scripted.sandbox import (
    SandboxViolationError,
    load_sandboxed_strategy_class,
)

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_ARENA_STRATEGIES_DIR = REPO_ROOT / "strategies" / "sichuan_v1"

BUILTIN_STRATEGY_LABELS: dict[str, str] = {
    "greedy_shanten": "牌效贪心 (greedy_shanten)",
    "balanced_defensive": "攻守平衡 (balanced_defensive)",
    "random_valid": "随机合法 (random_valid)",
}

_EXACT_STRATEGY_META: dict[str, tuple[str, str, str, str]] = {
    "claude_sonnet_5_5": ("claude", "Anthropic / Claude", "Claude Sonnet 5.5", "T0 四冠王"),
    "claude_fable_5_2": ("claude", "Anthropic / Claude", "Claude Fable 5.2", "T0 速决冠军"),
    "claude_opus_5_5": ("claude", "Anthropic / Claude", "Claude Opus 5.5", "T3 偏保守"),
    "ds_v4_pro": ("deepseek", "DeepSeek", "DeepSeek V4 Pro", "T0 国产#1"),
    "ds_flash": ("deepseek", "DeepSeek", "DeepSeek Flash", "T2 轻快"),
    "gpt_6_1_sol": ("openai", "OpenAI / GPT", "GPT 6.1 Sol", "T1 防炮王"),
    "gpt_6_2_astra": ("openai", "OpenAI / GPT", "GPT 6.2 Astra", "GPT 家族新秀"),
    "gpt_6_2_sol": ("openai", "OpenAI / GPT", "GPT 6.2 Sol", "GPT 家族新秀"),
    "gpt_6_1_terra": ("openai", "OpenAI / GPT", "GPT 6.1 Terra", "GPT 家族新秀"),
    "gpt_6_luna": ("openai", "OpenAI / GPT", "GPT 6 Luna", "GPT 家族新秀"),
    "gemini_4_neon": ("gemini", "Google / Gemini", "Gemini 4 Neon", "T1 强手"),
    "gemini_4_hydrogen": ("gemini", "Google / Gemini", "Gemini 4 Hydro", "T2 均衡"),
    "gemini_4_carbon": ("gemini", "Google / Gemini", "Gemini 4 Carbon", "T3 激进大番"),
    "minimax_m3": ("minimax", "MiniMax", "MiniMax M3", "T1 逆袭冠军"),
    "glm_5_3": ("glm", "智谱 GLM", "GLM 5.3", "T2 均衡"),
    "kimi_k3": ("kimi", "Moonshot Kimi", "Kimi K3", "T2 均衡"),
    "qwen_3_8_max": ("qwen", "通义 Qwen", "Qwen 3.8 Max", "T2 均衡"),
    "greedy_shanten": ("builtin", "内置基础策略", "牌效贪心", "内置基线"),
    "balanced_defensive": ("builtin", "内置基础策略", "攻守平衡", "内置基线"),
    "random_valid": ("builtin", "内置基础策略", "随机合法", "内置基线"),
}

_FAMILY_PREFIX_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("openai", "OpenAI / GPT", ("gpt", "openai")),
    ("claude", "Anthropic / Claude", ("claude", "anthropic")),
    ("gemini", "Google / Gemini", ("gemini", "google")),
    ("deepseek", "DeepSeek", ("deepseek", "ds_")),
    ("minimax", "MiniMax", ("minimax",)),
    ("glm", "智谱 GLM", ("glm", "zhipu")),
    ("kimi", "Moonshot Kimi", ("kimi", "moonshot")),
    ("qwen", "通义 Qwen", ("qwen", "tongyi")),
)


def _strategy_meta(sid: str) -> tuple[str, str, str, str]:
    stem = sid.split(":", 1)[-1].lower()
    if stem in _EXACT_STRATEGY_META:
        return _EXACT_STRATEGY_META[stem]
    for fam_id, fam_label, needles in _FAMILY_PREFIX_RULES:
        if any(n in stem for n in needles):
            pretty = stem.replace("_", " ").replace("-", " ").title()
            pretty = pretty.replace("Gpt ", "GPT ").replace("Glm ", "GLM ").replace("Ds ", "DeepSeek ")
            return fam_id, fam_label, pretty, "策略插件"
    return "other", "其他策略", sid, "策略插件"


class StrategyRegistry:
    """Maps strategy_id -> BaseScriptedStrategy subclass (supports sandboxed external plugins)."""

    def __init__(self, arena_dir: Path | None = None) -> None:
        self._strategies: dict[str, type[BaseScriptedStrategy]] = {}
        self._labels: dict[str, str] = {}
        self._sources: dict[str, str] = {}
        self._arena_dir = arena_dir if arena_dir is not None else DEFAULT_ARENA_STRATEGIES_DIR
        self._arena_mtimes: dict[Path, float] = {}

    def register(
        self,
        strategy_id: str,
        cls: type[BaseScriptedStrategy],
        *,
        label: str | None = None,
        source: str = "builtin",
    ) -> None:
        if not issubclass(cls, BaseScriptedStrategy):
            raise TypeError(f"{cls!r} must subclass BaseScriptedStrategy.")
        self._strategies[strategy_id] = cls
        self._labels[strategy_id] = label or BUILTIN_STRATEGY_LABELS.get(strategy_id, strategy_id)
        self._sources[strategy_id] = source

    def discover_arena_strategies(self, arena_dir: str | Path | None = None) -> list[str]:
        """Scan strategies/sichuan_v1/*.py and register valid sandboxed Strategy plugins."""
        target_dir = Path(arena_dir) if arena_dir is not None else self._arena_dir
        if not target_dir.exists() or not target_dir.is_dir():
            return []

        discovered: list[str] = []
        active_files: set[Path] = set()
        for py_file in sorted(target_dir.glob("*.py")):
            if py_file.name.startswith("_") or py_file.is_symlink():
                continue
            active_files.add(py_file)
            sid = f"sichuan_v1:{py_file.stem}"
            try:
                mtime = py_file.stat().st_mtime
            except OSError:
                continue
            if self._arena_mtimes.get(py_file) == mtime and sid in self._strategies:
                discovered.append(sid)
                continue
            try:
                wrapped = load_sandboxed_strategy_class(py_file, strategy_id=sid)
            except (SandboxViolationError, SyntaxError, ImportError, OSError, ValueError) as exc:
                logger.warning("Skipping invalid arena strategy %s: %s", py_file.name, exc)
                continue
            self.register(
                sid,
                wrapped,
                label=f"[川麻V1] {py_file.stem}",
                source="arena_sichuan_v1",
            )
            self._arena_mtimes[py_file] = mtime
            discovered.append(sid)

        # Clean up strategies whose files were removed
        for stale_file in list(self._arena_mtimes.keys()):
            if stale_file.parent == target_dir and stale_file not in active_files:
                sid = f"sichuan_v1:{stale_file.stem}"
                self._strategies.pop(sid, None)
                self._labels.pop(sid, None)
                self._sources.pop(sid, None)
                self._arena_mtimes.pop(stale_file, None)

        return discovered

    def get(self, strategy_id: str) -> type[BaseScriptedStrategy]:
        if strategy_id not in self._strategies and strategy_id.startswith("sichuan_v1:"):
            self.discover_arena_strategies()
        if strategy_id not in self._strategies:
            available = ", ".join(sorted(self._strategies.keys()))
            raise KeyError(
                f"Unknown scripted strategy {strategy_id!r}. Available: {available}"
            )
        return self._strategies[strategy_id]

    def list_strategies(self) -> list[str]:
        self.discover_arena_strategies()
        return sorted(self._strategies.keys())

    def list_strategy_items(self) -> list[dict[str, Any]]:
        self.discover_arena_strategies()
        items = [
            {
                "strategy_id": sid,
                "label": self._labels.get(sid, sid),
                "source": self._sources.get(sid, "builtin"),
                "family_id": _strategy_meta(sid)[0], "family_label": _strategy_meta(sid)[1],
                "model_label": _strategy_meta(sid)[2], "tier_note": _strategy_meta(sid)[3],
            }
            for sid in self._strategies
        ]
        items.sort(key=lambda x: (x["source"] != "builtin", x["strategy_id"]))
        return items

    def create(
        self,
        strategy_id: str,
        *,
        seat: int,
        name: str | None = None,
        seed: int | None = None,
    ) -> BaseScriptedStrategy:
        cls = self.get(strategy_id)
        cfg = SeatConfig(
            seat=seat,
            name=name or f"{strategy_id}-{seat}",
            kind=ControllerKind.SCRIPTED_AI,
            strategy_id=strategy_id,
            chat_enabled=False,
        )
        return cls(cfg, seed=seed)  # type: ignore[call-arg]

    def load_external_strategy_file(
        self,
        file_path: str | Path,
        strategy_id: str | None = None,
        *,
        sandboxed: bool = True,
    ) -> list[str]:
        """Dynamically load and register BaseScriptedStrategy subclasses from a .py file."""
        path = Path(file_path).resolve()
        if sandboxed:
            wrapped = load_sandboxed_strategy_class(
                path, strategy_id=strategy_id, require_exact_name=False
            )
            sid = str(getattr(wrapped, "strategy_id", path.stem))
            self.register(
                sid,
                wrapped,
                label=f"[插件] {sid}",
                source="external_sandboxed",
            )
            return [sid]

        import importlib.util

        spec = importlib.util.spec_from_file_location(f"majiang_ext_{path.stem}", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load strategy module from {path}")
        module: Any = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        registered: list[str] = []
        for attr_name in dir(module):
            obj = getattr(module, attr_name)
            if (
                isinstance(obj, type)
                and issubclass(obj, BaseScriptedStrategy)
                and obj is not BaseScriptedStrategy
            ):
                sid = strategy_id or getattr(obj, "strategy_id", attr_name.lower())
                self.register(sid, obj, source="external")
                registered.append(sid)
        return registered


default_strategy_registry = StrategyRegistry()
default_strategy_registry.register("random_valid", RandomValidStrategy)
default_strategy_registry.register("greedy_shanten", GreedyShantenStrategy)
default_strategy_registry.register("balanced_defensive", BalancedDefensiveStrategy)
default_strategy_registry.discover_arena_strategies()
