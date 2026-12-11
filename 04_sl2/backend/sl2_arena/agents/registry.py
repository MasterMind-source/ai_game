"""Discover algorithms exported as ALGORITHMS by modules in agents/bots."""

from collections.abc import Callable
import ast
from copy import deepcopy
from dataclasses import dataclass, field, replace
from hashlib import sha256
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import ModuleSpec
import sys
from types import ModuleType
from uuid import uuid4
from importlib import import_module
from pathlib import Path
from pkgutil import iter_modules
from threading import Lock
from typing import Literal

from .base import Agent
from .spirenet import SPECS_BY_ID, unavailable_reason
from .spirenet import implementation_digest as spirenet_digest

BOT_DIR = Path(__file__).parent / "bots"


@dataclass(frozen=True)
class AlgorithmSpec:
    id: str
    display_name: str
    family: str
    color: str
    version: str
    description: str
    kind: Literal["algorithm", "llm"] = "algorithm"
    source_path: str = ""
    implementation_sha256: str = ""
    default_params: dict = field(default_factory=dict)
    available: bool = True
    unavailable_reason: str | None = None
    category: str = "llm_bot"
    character: str | None = None
    vendor: str = ""
    model_family: str = ""


class _SnapshotLoader(MetaPathFinder, Loader):
    def __init__(self, package, sources):
        self.package = package
        self.sources = sources

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.sources:
            return ModuleSpec(fullname, self)
        return None

    def exec_module(self, module):
        path, source = self.sources[module.__name__]
        module.__file__ = str(path)
        exec(compile(source, str(path), "exec"), module.__dict__)


class AlgorithmRegistry:
    def __init__(self, bot_dir: Path = BOT_DIR):
        self._entries: dict[
            str, tuple[Callable[[dict], Agent] | None, AlgorithmSpec]
        ] = {
            "llm": (
                None,
                AlgorithmSpec(
                    "llm",
                    "语言模型",
                    "LLM",
                    "#c084fc",
                    "1.0.0",
                    "兼容 OpenAI 协议的语言模型选手。",
                    kind="llm",
                    category="llm",
                    vendor="LLM",
                    model_family="LLM",
                    source_path="llm.py",
                    implementation_sha256=sha256(
                        Path(__file__).with_name("llm.py").read_bytes()
                    ).hexdigest(),
                    default_params={
                        "model": None,
                        "base_url": None,
                        "api_key": None,
                        "connect_timeout": None,
                        "first_token_timeout": None,
                        "step_timeout": None,
                        "persona": None,
                        "system_prompt": None,
                    },
                ),
            ),
        }
        package = f"{__package__}._bots_{uuid4().hex}"
        namespace = ModuleType(package)
        namespace.__path__ = []
        sys.modules[package] = namespace
        sources = {
            f"{package}.{info.name}": (path, path.read_bytes())
            for info in iter_modules([str(bot_dir)])
            if not info.ispkg
            for path in [bot_dir / f"{info.name}.py"]
        }
        shared_sources = []
        for filename in ("base.py", "sdk.py", "heuristic.py"):
            shared_path = Path(__file__).parent / filename
            if shared_path.is_file():
                shared_sources.append((filename, shared_path.read_bytes()))

        def implementation_digest(module_name: str) -> str:
            included: set[str] = set()

            def include(name: str) -> None:
                if name in included or name not in sources:
                    return
                included.add(name)
                source = sources[name][1]
                try:
                    tree = ast.parse(source)
                except (SyntaxError, UnicodeDecodeError):
                    return
                for node in ast.walk(tree):
                    if not isinstance(node, ast.ImportFrom) or node.level != 1:
                        continue
                    if node.module:
                        sibling = f"{package}.{node.module.split('.')[0]}"
                        include(sibling)
                    else:
                        for alias in node.names:
                            include(f"{package}.{alias.name.split('.')[0]}")

            include(module_name)
            digest = sha256()
            for filename, source in shared_sources:
                digest.update(filename.encode() + b"\0" + sha256(source).digest())
            for name in sorted(included, key=lambda item: sources[item][0].name):
                path, source = sources[name]
                digest.update(path.name.encode() + b"\0" + sha256(source).digest())
            return digest.hexdigest()

        loader = _SnapshotLoader(package, sources)
        sys.meta_path.insert(0, loader)
        try:
            for name, (path, _) in sources.items():
                module = import_module(name)
                for algorithm_id, (factory, metadata) in getattr(
                    module, "ALGORITHMS", {}
                ).items():
                    if algorithm_id in self._entries:
                        raise ValueError(f"Duplicate algorithm ID: {algorithm_id}")
                    spec = AlgorithmSpec(
                        id=algorithm_id,
                        source_path=f"bots/{path.name}",
                        implementation_sha256=implementation_digest(name),
                        **metadata,
                    )
                    character, marker, model = algorithm_id.partition("_a0_")
                    if marker:
                        family = next(
                            (
                                label
                                for prefix, label in (
                                    ("gpt", "OpenAI"),
                                    ("claude", "Claude"),
                                    ("gemini", "Gemini"),
                                    ("deepseek", "DeepSeek"),
                                    ("glm", "GLM"),
                                    ("kimi", "Kimi"),
                                )
                                if model.startswith(prefix)
                            ),
                            spec.family,
                        )
                        spec = replace(
                            spec,
                            character=character.upper(),
                            vendor=family,
                            model_family=family,
                        )
                    elif not spec.model_family:
                        spec = replace(
                            spec, vendor=spec.family, model_family=spec.family
                        )
                    if spire_spec := SPECS_BY_ID.get(algorithm_id):
                        reason = unavailable_reason(spire_spec.character)
                        spec = replace(
                            spec,
                            implementation_sha256=sha256(
                                bytes.fromhex(spec.implementation_sha256)
                                + bytes.fromhex(spirenet_digest(spire_spec.character))
                            ).hexdigest(),
                            category="spirenet",
                            character=spire_spec.character,
                            vendor="SpireNet",
                            model_family="SpireNet",
                            available=reason is None,
                            unavailable_reason=reason,
                            description=(
                                f"{spec.description} 当前不可用：{reason}"
                                if reason
                                else spec.description
                            ),
                        )
                    if spec.kind != "algorithm" or not callable(factory):
                        raise ValueError(f"Invalid factory or kind for {algorithm_id}")
                    self._entries[algorithm_id] = factory, spec
                    self._build_agent(algorithm_id, None)
        except BaseException:
            for name in (*sources, package):
                sys.modules.pop(name, None)
            raise
        finally:
            sys.meta_path.remove(loader)

    def list_algorithms(self) -> list[AlgorithmSpec]:
        keys = sorted(self._entries, key=lambda key: (key == "llm", key))
        return [self.get_algorithm(key) for key in keys]

    def get_algorithm(self, algorithm_id: str) -> AlgorithmSpec:
        return deepcopy(self._entries[algorithm_id][1])

    def create_agent(self, algorithm_id: str, params: dict | None = None) -> Agent:
        spec = self._entries[algorithm_id][1]
        if not spec.available:
            raise ValueError(f"{spec.display_name}不可用：{spec.unavailable_reason}")
        return self._build_agent(algorithm_id, params)

    def _build_agent(self, algorithm_id: str, params: dict | None) -> Agent:
        factory, spec = self._entries[algorithm_id]
        values = params or {}
        unknown = set(values) - set(spec.default_params)
        if unknown:
            raise ValueError(
                f"Unknown parameters for {algorithm_id}: {sorted(unknown)}"
            )
        for key, value in values.items():
            default = spec.default_params[key]
            if default is not None and type(value) is not type(default):
                raise ValueError(f"Invalid type for {algorithm_id}.{key}")
        resolved = deepcopy(spec.default_params) | deepcopy(values)
        if spec.kind == "llm":
            from .config import build_llm

            agent = build_llm(resolved, self)
        else:
            agent = factory(resolved)
        if not isinstance(agent, Agent):
            raise ValueError(f"Factory for {algorithm_id} did not return an Agent")
        return agent


_registry_lock = Lock()
_current_registry: AlgorithmRegistry | None = None


def _registry() -> AlgorithmRegistry:
    global _current_registry
    with _registry_lock:
        if _current_registry is None:
            _current_registry = AlgorithmRegistry()
        return _current_registry


def refresh_algorithms() -> list[AlgorithmSpec]:
    global _current_registry
    with _registry_lock:
        loaded = AlgorithmRegistry(BOT_DIR)
        _current_registry = loaded
        return loaded.list_algorithms()


def registry_snapshot():
    return _registry()


def list_algorithms() -> list[AlgorithmSpec]:
    return _registry().list_algorithms()


def get_algorithm(algorithm_id: str) -> AlgorithmSpec:
    return _registry().get_algorithm(algorithm_id)


def create_agent(algorithm_id: str, params: dict | None = None) -> Agent:
    return _registry().create_agent(algorithm_id, params)


def algorithm_metadata(algorithm_id: str, registry=None) -> dict:
    try:
        spec = (registry or _registry()).get_algorithm(algorithm_id)
    except KeyError:
        return {}
    return {
        "algorithm_id": spec.id,
        "algorithm_name": spec.display_name,
        "algorithm_version": spec.version,
        "implementation_sha256": spec.implementation_sha256,
        "color": spec.color,
        "is_llm": spec.kind == "llm",
    }
