"""AST security audit & runtime circuit-breaker sandbox for external scripted AI strategies."""

from __future__ import annotations

import ast
import importlib.util
import logging
import time
from copy import deepcopy
from pathlib import Path
from typing import Any

from majiang.core.types import DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy

logger = logging.getLogger(__name__)

ALLOWED_STDLIB_ROOTS: frozenset[str] = frozenset(
    {
        "__future__",
        "abc",
        "array",
        "bisect",
        "collections",
        "copy",
        "dataclasses",
        "enum",
        "fractions",
        "functools",
        "heapq",
        "itertools",
        "math",
        "numbers",
        "operator",
        "random",
        "re",
        "statistics",
        "string",
        "types",
        "typing",
    }
)

ALLOWED_MAJIANG_MODULES: frozenset[str] = frozenset(
    {
        "majiang.core.types",
        "majiang.core.tiles",
        "majiang.core.hand_eval",
        "majiang.players.base",
        "majiang.players.scripted",
        "majiang.players.scripted.toolkit",
    }
)

ALLOWED_SCRIPTED_PACKAGE_NAMES: frozenset[str] = frozenset({"BaseScriptedStrategy"})

FORBIDDEN_BUILTINS: frozenset[str] = frozenset(
    {
        "open",
        "eval",
        "exec",
        "compile",
        "__import__",
        "globals",
        "locals",
        "vars",
        "breakpoint",
        "input",
        "setattr",
        "delattr",
        "memoryview",
    }
)

FORBIDDEN_DUNDER_ATTRS: frozenset[str] = frozenset(
    {
        "__subclasses__",
        "__bases__",
        "__mro__",
        "__globals__",
        "__builtins__",
        "__code__",
        "__closure__",
        "__dict__",
        "__class__",
        "__import__",
        "__loader__",
        "__spec__",
        "__getattribute__",
        "__setattr__",
        "__delattr__",
        "__reduce__",
        "__reduce_ex__",
    }
)


class SandboxViolationError(ValueError):
    """Raised when an external strategy violates static AST or contract rules."""

    def __init__(self, violations: list[str]) -> None:
        self.violations = list(violations)
        super().__init__("; ".join(violations))


def _check_module_allowed(mod_name: str, imported_names: list[str] | None = None) -> str | None:
    if not mod_name:
        return "禁止相对导入。"
    if mod_name.startswith("majiang"):
        if mod_name not in ALLOWED_MAJIANG_MODULES:
            return f"禁止导入受限引擎模块: {mod_name!r}"
        if mod_name == "majiang.players.scripted" and imported_names is not None:
            for name in imported_names:
                if name == "*" or name not in ALLOWED_SCRIPTED_PACKAGE_NAMES:
                    return f"禁止从 majiang.players.scripted 导入 {name!r}（仅允许 BaseScriptedStrategy）"
        return None
    root = mod_name.split(".", 1)[0]
    if root not in ALLOWED_STDLIB_ROOTS:
        return f"禁止导入非白名单模块: {mod_name!r}"
    return None


def audit_strategy_source(source: str, *, require_exact_name: bool = True) -> list[str]:
    """Perform static AST security and contract audit on external strategy Python source.

    Returns a list of violation messages (empty list means passed).
    """
    violations: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"Python 语法错误 (line {exc.lineno}): {exc.msg}"]

    has_strategy_class = False
    has_async_decide = False
    has_any_decide_class = False

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                err = _check_module_allowed(alias.name)
                if err:
                    violations.append(f"line {node.lineno}: {err}")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                violations.append(f"line {node.lineno}: 禁止相对导入。")
                continue
            mod = node.module or ""
            names = [alias.name for alias in node.names]
            if "*" in names:
                violations.append(f"line {node.lineno}: 禁止使用通配符导入 from {mod} import *。")
                continue
            err = _check_module_allowed(mod, names)
            if err:
                violations.append(f"line {node.lineno}: {err}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_BUILTINS:
                violations.append(f"line {node.lineno}: 禁止调用危险内置函数 {node.func.id}()。")
            elif (
                isinstance(node.func, ast.Name)
                and node.func.id == "getattr"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.Constant)
                and isinstance(node.args[1].value, str)
                and node.args[1].value.startswith("__")
            ):
                violations.append(
                    f"line {node.lineno}: 禁止通过 getattr 访问双下划线属性 {node.args[1].value!r}。"
                )
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN_DUNDER_ATTRS:
            violations.append(f"line {node.lineno}: 禁止访问受限属性 {node.attr!r}。")

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            class_has_decide = any(
                isinstance(item, ast.AsyncFunctionDef) and item.name == "decide"
                for item in node.body
            )
            if class_has_decide:
                has_any_decide_class = True
            if node.name == "Strategy":
                has_strategy_class = True
                if class_has_decide:
                    has_async_decide = True

    if require_exact_name:
        if not has_strategy_class:
            violations.append("顶层必须定义名为 Strategy 的策略类（继承 BaseScriptedStrategy）。")
        elif not has_async_decide:
            violations.append("Strategy 类必须实现 async def decide(self, observation) 方法。")
    elif not has_any_decide_class:
        violations.append("顶层必须定义实现 async def decide(self, observation) 的策略类。")

    return violations


def _clone_observation(obs: PlayerObservation) -> PlayerObservation:
    """Create an isolated copy of PlayerObservation so strategy code cannot mutate engine state."""
    return PlayerObservation(
        seat=obs.seat,
        round_id=obs.round_id,
        turn_index=obs.turn_index,
        hand=list(obs.hand),
        melds=deepcopy(obs.melds),
        discards={s: list(d) for s, d in obs.discards.items()},
        wall_remaining=obs.wall_remaining,
        scores=dict(obs.scores),
        recent_chat=deepcopy(obs.recent_chat),
        rule_context=deepcopy(obs.rule_context),
        legal_actions=list(obs.legal_actions),
        recent_public_actions=deepcopy(obs.recent_public_actions),
    )


class SandboxedStrategyWrapper(BaseScriptedStrategy):
    """Runtime isolation, legality verification, latency telemetry, and circuit breaker wrapper."""

    inner_cls: type[BaseScriptedStrategy]
    single_timeout_ms: float = 50.0
    max_timeouts_per_round: int = 5
    max_errors_per_round: int = 3

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._inner = self.inner_cls(config, seed=seed)
        self._current_round_id: str | None = None
        self._round_timeouts = 0
        self._round_errors = 0
        self._round_tripped = False

        # Cumulative telemetry across all rounds for this controller instance
        self.calls = 0
        self.errors = 0
        self.timeouts = 0
        self.illegal_actions = 0
        self.chat_violations = 0
        self.tripped_rounds = 0
        self.latencies_ms: list[float] = []
        self.error_samples: list[str] = []

    def _record_error(self, msg: str) -> None:
        self.errors += 1
        self._round_errors += 1
        if len(self.error_samples) < 10:
            self.error_samples.append(msg[:240])
        if self._round_errors >= self.max_errors_per_round and not self._round_tripped:
            self._round_tripped = True
            self.tripped_rounds += 1

    def get_telemetry(self) -> dict[str, Any]:
        sorted_lat = sorted(self.latencies_ms)
        n = len(sorted_lat)
        avg_ms = (sum(sorted_lat) / n) if n else 0.0
        p99_ms = sorted_lat[min(n - 1, int(n * 0.99))] if n else 0.0
        max_ms = sorted_lat[-1] if n else 0.0
        return {
            "calls": self.calls,
            "errors": self.errors,
            "timeouts": self.timeouts,
            "illegal_actions": self.illegal_actions,
            "chat_violations": self.chat_violations,
            "tripped_rounds": self.tripped_rounds,
            "avg_ms": round(avg_ms, 3),
            "p99_ms": round(p99_ms, 3),
            "max_ms": round(max_ms, 3),
            "error_samples": list(self.error_samples),
        }

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if not legal:
            raise ValueError("No legal actions provided to sandboxed strategy.")

        if observation.round_id != self._current_round_id:
            self._current_round_id = observation.round_id
            self._round_timeouts = 0
            self._round_errors = 0
            self._round_tripped = False

        self.calls += 1
        if self._round_tripped:
            return DecisionResult(
                action=legal[0],
                reasoning_summary="[sandbox-tripped] 降级默认合法动作",
                used_fallback=True,
            )

        safe_obs = _clone_observation(observation)
        t0 = time.perf_counter()
        try:
            res = await self._inner.decide(safe_obs)
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.latencies_ms.append(elapsed_ms)
            self._record_error(f"{type(exc).__name__}: {exc}")
            return DecisionResult(
                action=legal[0],
                reasoning_summary="[sandbox-error] 策略异常降级",
                used_fallback=True,
                latency_ms=round(elapsed_ms, 3),
            )

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.latencies_ms.append(elapsed_ms)

        if elapsed_ms > self.single_timeout_ms:
            self.timeouts += 1
            self._round_timeouts += 1
            if self._round_timeouts >= self.max_timeouts_per_round and not self._round_tripped:
                self._round_tripped = True
                self.tripped_rounds += 1

        if not isinstance(res, DecisionResult):
            self.illegal_actions += 1
            self._record_error(f"返回类型非法: 期望 DecisionResult，收到 {type(res).__name__}")
            return DecisionResult(
                action=legal[0],
                reasoning_summary="[sandbox-invalid-type] 降级默认合法动作",
                used_fallback=True,
                latency_ms=round(elapsed_ms, 3),
            )

        if res.utterance is not None:
            self.chat_violations += 1
            res.utterance = None

        if res.action not in legal:
            self.illegal_actions += 1
            self._record_error(f"返回动作不在 legal_actions 中: {res.action!r}")
            return DecisionResult(
                action=legal[0],
                reasoning_summary="[sandbox-illegal-action] 降级默认合法动作",
                used_fallback=True,
                latency_ms=round(elapsed_ms, 3),
            )

        return DecisionResult(
            action=res.action,
            utterance=None,
            reasoning_summary=res.reasoning_summary,
            used_fallback=bool(res.used_fallback),
            latency_ms=round(elapsed_ms, 3),
        )


def load_sandboxed_strategy_class(
    file_path: str | Path,
    *,
    strategy_id: str | None = None,
    single_timeout_ms: float = 50.0,
    require_exact_name: bool = True,
) -> type[SandboxedStrategyWrapper]:
    """Audit, load, and wrap an external strategy .py file inside SandboxedStrategyWrapper."""
    path = Path(file_path).resolve()
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"策略文件不存在: {path}")

    source = path.read_text(encoding="utf-8")
    violations = audit_strategy_source(source, require_exact_name=require_exact_name)
    if violations:
        raise SandboxViolationError(violations)

    module_name = f"majiang_arena_{path.stem}_{abs(hash(str(path))) % 100000}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载策略模块: {path}")
    module: Any = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    raw_cls = getattr(module, "Strategy", None)
    if (
        not require_exact_name
        and (
            not isinstance(raw_cls, type)
            or not issubclass(raw_cls, BaseScriptedStrategy)
            or raw_cls is BaseScriptedStrategy
        )
    ):
        for attr_name in dir(module):
            obj = getattr(module, attr_name)
            if (
                isinstance(obj, type)
                and issubclass(obj, BaseScriptedStrategy)
                and obj is not BaseScriptedStrategy
            ):
                raw_cls = obj
                break

    if (
        not isinstance(raw_cls, type)
        or not issubclass(raw_cls, BaseScriptedStrategy)
        or raw_cls is BaseScriptedStrategy
    ):
        raise SandboxViolationError(
            ["策略文件必须导出继承自 BaseScriptedStrategy 的顶层类 Strategy。"]
        )

    bound_id = strategy_id or getattr(raw_cls, "strategy_id", None) or path.stem

    wrapped_cls = type(
        f"Sandboxed_{path.stem}",
        (SandboxedStrategyWrapper,),
        {
            "strategy_id": bound_id,
            "inner_cls": raw_cls,
            "single_timeout_ms": float(single_timeout_ms),
            "source_path": str(path),
        },
    )
    return wrapped_cls


__all__ = [
    "SandboxViolationError",
    "SandboxedStrategyWrapper",
    "audit_strategy_source",
    "load_sandboxed_strategy_class",
]
