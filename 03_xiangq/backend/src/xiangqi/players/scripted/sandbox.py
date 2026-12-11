"""Static AST resource-bounded auditor and independent-process hard-timeout sandbox supervisor."""
from __future__ import annotations

import ast
import asyncio
import importlib.util
import multiprocessing
import resource
import sys
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from xiangqi.players.base import (
    BaseXiangqiStrategy,
    DecisionResult,
    FairObservation,
    PlayerController,
    SeatConfig,
    StrategyInitConfig,
)

# Static AST resource bounds (per P0-6 review)
MAX_SOURCE_BYTES = 256 * 1024
MAX_AST_NODES = 15_000
MAX_AST_DEPTH = 64
MAX_LITERAL_LEN = 4_096

ALLOWED_IMPORT_ROOTS: frozenset[str] = frozenset(
    {
        "__future__",
        "array",
        "bisect",
        "collections",
        "copy",
        "dataclasses",
        "enum",
        "functools",
        "heapq",
        "itertools",
        "math",
        "operator",
        "random",
        "time",
        "typing",
    }
)

ALLOWED_XIANGQI_PREFIXES: tuple[str, ...] = (
    "xiangqi.core",
    "xiangqi.players.base",
    "xiangqi.players.scripted.toolkit",
)

FORBIDDEN_XIANGQI_PREFIXES: tuple[str, ...] = (
    "xiangqi.players.scripted.baselines",
    "xiangqi.players.scripted.sandbox",
    "xiangqi.players.scripted.registry",
    "strategies",
)

FORBIDDEN_CALLS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "breakpoint",
        "input",
        "memoryview",
    }
)

FORBIDDEN_DUNDER_ATTRS: frozenset[str] = frozenset(
    {
        "__class__",
        "__bases__",
        "__subclasses__",
        "__mro__",
        "__globals__",
        "__code__",
        "__closure__",
        "__builtins__",
        "__dict__",
        "__loader__",
        "__spec__",
        "__import__",
    }
)


class SandboxViolationError(ValueError):
    """Raised when a strategy source fails AST or resource security audit."""


@dataclass(frozen=True, slots=True)
class AuditReport:
    ok: bool
    source_bytes: int
    ast_nodes: int
    max_depth: int
    violations: tuple[str, ...]
    tech_tags: tuple[str, ...]


def _compute_ast_depth(node: ast.AST, depth: int = 0) -> int:
    max_d = depth
    for child in ast.iter_child_nodes(node):
        d = _compute_ast_depth(child, depth + 1)
        if d > max_d:
            max_d = d
    return max_d


def _is_module_allowed(module_name: str) -> bool:
    if any(module_name == p or module_name.startswith(p + ".") for p in FORBIDDEN_XIANGQI_PREFIXES):
        return False
    if any(module_name == p or module_name.startswith(p + ".") for p in ALLOWED_XIANGQI_PREFIXES):
        return True
    root = module_name.split(".")[0]
    return root in ALLOWED_IMPORT_ROOTS


def _extract_tech_tags(source: str) -> tuple[str, ...]:
    low = source.lower()
    tags: list[str] = []
    if "alpha" in low and "beta" in low:
        tags.append("alpha_beta")
    if "quiesc" in low or "qsearch" in low or "generate_capture_moves" in low:
        tags.append("qsearch")
    if "transposition" in low or "tt_table" in low or "zobrist_hash" in low:
        tags.append("transposition_table")
    if "iterative" in low or "for depth in range" in low:
        tags.append("iddfs")
    if "killer" in low:
        tags.append("killer_heuristic")
    if "history" in low:
        tags.append("history_heuristic")
    if "null_move" in low or "nullmove" in low:
        tags.append("null_move")
    if "pst" in low or "piece_square" in low:
        tags.append("pst")
    return tuple(tags)


def audit_strategy_source(source: str) -> AuditReport:
    """Perform strict static AST + resource-limit audit on strategy Python source."""
    violations: list[str] = []
    source_bytes = len(source.encode("utf-8"))
    if source_bytes > MAX_SOURCE_BYTES:
        violations.append(f"source_bytes {source_bytes} exceeds limit {MAX_SOURCE_BYTES}")

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return AuditReport(False, source_bytes, 0, 0, (f"SyntaxError: {exc}",), ())

    nodes = list(ast.walk(tree))
    ast_nodes = len(nodes)
    if ast_nodes > MAX_AST_NODES:
        violations.append(f"ast_nodes {ast_nodes} exceeds limit {MAX_AST_NODES}")

    max_depth = _compute_ast_depth(tree)
    if max_depth > MAX_AST_DEPTH:
        violations.append(f"ast_depth {max_depth} exceeds limit {MAX_AST_DEPTH}")

    has_strategy_class = False
    for node in nodes:
        if isinstance(node, ast.ClassDef) and node.name == "Strategy":
            has_strategy_class = True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if not _is_module_allowed(alias.name):
                    violations.append(f"forbidden import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0 or not node.module:
                violations.append("relative import is forbidden")
            elif not _is_module_allowed(node.module):
                violations.append(f"forbidden import from: {node.module}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                violations.append(f"forbidden builtin call: {node.func.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr in FORBIDDEN_DUNDER_ATTRS:
                violations.append(f"forbidden attribute access: {node.attr}")
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, (str, bytes)) and len(node.value) > MAX_LITERAL_LEN:
                violations.append(f"literal length {len(node.value)} exceeds {MAX_LITERAL_LEN}")
        elif isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            size = len(node.keys) if isinstance(node, ast.Dict) else len(node.elts)
            if size > MAX_LITERAL_LEN:
                violations.append(f"collection literal size {size} exceeds {MAX_LITERAL_LEN}")

    if not has_strategy_class:
        violations.append("missing required class Strategy(BaseXiangqiStrategy)")

    return AuditReport(
        ok=len(violations) == 0,
        source_bytes=source_bytes,
        ast_nodes=ast_nodes,
        max_depth=max_depth,
        violations=tuple(violations),
        tech_tags=_extract_tech_tags(source),
    )


def _worker_main(
    strategy_path_str: str,
    init_config: StrategyInitConfig,
    req_conn: Any,
    res_conn: Any,
    memory_limit_mb: int,
) -> None:
    """Isolated short-lived worker process executing an untrusted strategy."""
    try:
        # Apply OS-level resource bounds inside child process
        mem_bytes = memory_limit_mb * 1024 * 1024
        try:
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        except (ValueError, OSError):
            pass
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        except (ValueError, OSError):
            pass

        path = Path(strategy_path_str)
        source = path.read_text(encoding="utf-8")
        report = audit_strategy_source(source)
        if not report.ok:
            res_conn.send({"ok": False, "error": "; ".join(report.violations)})
            return

        mod_name = f"_xiangqi_sandbox_mod_{path.stem}_{id(init_config)}"
        spec = importlib.util.spec_from_file_location(mod_name, path)
        if spec is None or spec.loader is None:
            res_conn.send({"ok": False, "error": "failed to load strategy module spec"})
            return
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
        cls = getattr(module, "Strategy", None)
        if cls is None or not issubclass(cls, BaseXiangqiStrategy):
            res_conn.send({"ok": False, "error": "Strategy must inherit BaseXiangqiStrategy"})
            return
        instance: BaseXiangqiStrategy = cls(init_config)
        res_conn.send({"ok": True, "ready": True})

        while True:
            msg = req_conn.recv()
            cmd = msg.get("cmd")
            if cmd == "stop":
                break
            if cmd == "reset":
                instance.reset_game(msg["game_id"], msg.get("seed"))
                res_conn.send({"ok": True})
                continue
            if cmd == "choose":
                obs: FairObservation = msg["observation"]
                budget_sec = max(0.01, obs.time_budget_ms / 1000.0)
                deadline = time.monotonic() + budget_sec
                t0 = time.perf_counter()
                try:
                    result = instance.choose_move(obs, deadline)
                    if not isinstance(result, DecisionResult) or type(result.move) is not int:
                        raise TypeError("strategy must return DecisionResult with an integer move")
                    if result.utterance is not None:
                        raise ValueError("scripted strategy utterance must be None")
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    # Strip any utterance & coerce to pure data
                    res_conn.send(
                        {
                            "ok": True,
                            "move": int(result.move),
                            "elapsed_ms": elapsed_ms,
                            "search_depth": result.search_depth,
                            "nodes_searched": result.nodes_searched,
                            "eval_cp": result.eval_cp,
                            "pv": list(result.pv or [])[:12],
                            "reasoning_summary": (
                                str(result.reasoning_summary)[:200]
                                if result.reasoning_summary
                                else None
                            ),
                        }
                    )
                except Exception as exc:
                    res_conn.send(
                        {
                            "ok": False,
                            "error": f"{type(exc).__name__}: {exc}",
                            "traceback": traceback.format_exc(limit=4),
                        }
                    )
    except Exception as exc:
        try:
            res_conn.send({"ok": False, "error": f"worker_init_error: {exc}"})
        except Exception:
            pass


class ProcessSandboxSupervisor:
    """Parent-side monotonic watchdog managing an isolated strategy worker process."""

    def __init__(
        self,
        strategy_path: Path,
        init_config: StrategyInitConfig,
        *,
        memory_limit_mb: int = 512,
        strategy_version: str | None = None,
    ) -> None:
        self.strategy_path = Path(strategy_path).resolve()
        self.init_config = init_config
        self.memory_limit_mb = memory_limit_mb
        self.strategy_version = strategy_version
        self._ctx = multiprocessing.get_context("spawn")
        self._proc: Any = None
        self._req_parent: Any = None
        self._res_parent: Any = None

        # Pre-flight static AST audit in parent before spawning
        source = self.strategy_path.read_text(encoding="utf-8")
        self.audit_report = audit_strategy_source(source)
        if not self.audit_report.ok:
            raise SandboxViolationError("; ".join(self.audit_report.violations))

    def _ensure_started(self) -> None:
        if self._proc is not None and self._proc.is_alive():
            return
        self.close()
        req_parent, req_child = self._ctx.Pipe(duplex=False)
        res_child, res_parent = self._ctx.Pipe(duplex=False)
        # Note: Pipe(duplex=False) returns (recv_conn, send_conn)
        # So parent sends on req_send, child receives on req_recv.
        req_recv, req_send = req_parent, req_child
        res_recv, res_send = res_child, res_parent

        proc = self._ctx.Process(
            target=_worker_main,
            args=(str(self.strategy_path), self.init_config, req_recv, res_send, self.memory_limit_mb),
            daemon=True,
        )
        proc.start()
        req_recv.close()
        res_send.close()

        self._proc = proc
        self._req_parent = req_send
        self._res_parent = res_recv

        if not res_recv.poll(5.0):
            self.kill_worker()
            raise RuntimeError("strategy worker startup timed out")
        init_reply = res_recv.recv()
        if not init_reply.get("ok"):
            self.kill_worker()
            raise SandboxViolationError(init_reply.get("error", "worker init failed"))

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        # Fresh worker per game guarantees zero cross-game state leakage
        self.kill_worker()
        self._ensure_started()
        self._req_parent.send({"cmd": "reset", "game_id": game_id, "seed": seed})
        if not self._res_parent.poll(2.0):
            self.kill_worker()
            raise RuntimeError("strategy worker reset timed out")
        reply = self._res_parent.recv()
        if not reply.get("ok"):
            self.kill_worker()
            raise SandboxViolationError(reply.get("error", "strategy worker reset failed"))

    def choose_move(self, observation: FairObservation) -> DecisionResult:
        self._ensure_started()
        t0 = time.monotonic()
        hard_sec = max(0.05, observation.hard_timeout_ms / 1000.0)
        self._req_parent.send({"cmd": "choose", "observation": observation})

        if not self._res_parent.poll(hard_sec):
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            self.kill_worker()
            fallback_move = observation.legal_moves[0]
            return DecisionResult(
                move=fallback_move,
                elapsed_ms=elapsed_ms,
                timed_out_soft=True,
                timed_out_hard=True,
                used_fallback=True,
                source="fallback",
                reasoning_summary="hard_timeout_killed",
                utterance=None,
                strategy_version=self.strategy_version,
            )

        reply = self._res_parent.recv()
        wall_ms = (time.monotonic() - t0) * 1000.0
        if not reply.get("ok"):
            self.kill_worker()
            return DecisionResult(
                move=observation.legal_moves[0],
                elapsed_ms=wall_ms,
                used_fallback=True,
                source="fallback",
                reasoning_summary=str(reply.get("error", "runtime_error"))[:180],
                utterance=None,
                strategy_version=self.strategy_version,
            )

        chosen_move = int(reply["move"])
        if chosen_move not in observation.legal_moves:
            return DecisionResult(
                move=observation.legal_moves[0],
                elapsed_ms=wall_ms,
                used_fallback=True,
                source="fallback",
                reasoning_summary=f"illegal_move_returned:{chosen_move}",
                utterance=None,
                strategy_version=self.strategy_version,
            )

        return DecisionResult(
            move=chosen_move,
            elapsed_ms=wall_ms,
            timed_out_soft=wall_ms > observation.time_budget_ms,
            timed_out_hard=False,
            used_fallback=False,
            source="scripted",
            search_depth=reply.get("search_depth"),
            nodes_searched=reply.get("nodes_searched"),
            eval_cp=reply.get("eval_cp"),
            pv=reply.get("pv") or [],
            reasoning_summary=reply.get("reasoning_summary"),
            utterance=None,
            strategy_version=self.strategy_version,
        )

    def kill_worker(self) -> None:
        if self._proc is not None:
            try:
                if self._proc.is_alive():
                    self._proc.terminate()
                    self._proc.join(timeout=0.05)
                if self._proc.is_alive():
                    self._proc.kill()
                    self._proc.join(timeout=0.1)
            except Exception:
                pass
        for conn in (self._req_parent, self._res_parent):
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        self._proc = None
        self._req_parent = None
        self._res_parent = None

    def close(self) -> None:
        if self._proc is not None and self._proc.is_alive() and self._req_parent is not None:
            try:
                self._req_parent.send({"cmd": "stop"})
                self._proc.join(timeout=0.1)
            except Exception:
                pass
        self.kill_worker()


class ScriptedAIController(PlayerController):
    """Async service adapter wrapping either a trusted builtin strategy or ProcessSandboxSupervisor."""

    def __init__(
        self,
        seat: SeatConfig,
        *,
        strategy: BaseXiangqiStrategy | None = None,
        supervisor: ProcessSandboxSupervisor | None = None,
        strategy_version: str | None = None,
    ) -> None:
        super().__init__(seat)
        if seat.chat_enabled:
            raise ValueError("CHAT_FORBIDDEN_FOR_SCRIPTED")
        if strategy is None and supervisor is None:
            raise ValueError("either strategy or supervisor must be provided")
        self._strategy = strategy
        self._supervisor = supervisor
        self._strategy_version = strategy_version

    def reset_game(self, game_id: str, seed: int | None = None) -> None:
        if self._supervisor is not None:
            self._supervisor.reset_game(game_id, seed)
        elif self._strategy is not None:
            self._strategy.reset_game(game_id, seed)

    def close(self) -> None:
        if self._supervisor is not None:
            self._supervisor.close()

    def decide_sync(self, observation: FairObservation) -> DecisionResult:
        if self._supervisor is not None:
            res = self._supervisor.choose_move(observation)
            res.utterance = None
            return res
        assert self._strategy is not None
        t0 = time.perf_counter()
        deadline = time.monotonic() + max(0.01, observation.time_budget_ms / 1000.0)
        res = self._strategy.choose_move(observation, deadline)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        res.elapsed_ms = elapsed_ms
        res.timed_out_soft = elapsed_ms > observation.time_budget_ms
        res.timed_out_hard = elapsed_ms > observation.hard_timeout_ms
        res.utterance = None
        res.strategy_version = self._strategy_version
        if res.move not in observation.legal_moves:
            res.move = observation.legal_moves[0]
            res.used_fallback = True
            res.source = "fallback"
        return res

    async def decide(self, observation: FairObservation) -> DecisionResult:
        return await asyncio.to_thread(self.decide_sync, observation)
