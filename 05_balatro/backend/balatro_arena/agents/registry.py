"""Discover ALGORITHMS declarations and instantiate a strategy on demand."""

import ast
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
from importlib import import_module
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import ModuleSpec
from pathlib import Path
import sys
from types import ModuleType
from typing import Literal
from uuid import uuid4

from .base import Agent
from .extensions import ModelSlotSpec

BOT_DIR = Path(__file__).with_name("bots")
Factory = Callable[[dict], Agent] | str


@dataclass(frozen=True)
class AlgorithmSpec:
    id: str
    display_name: str
    description: str = ""
    version: str = "0.1.0"
    kind: Literal["algorithm", "model", "llm"] = "algorithm"
    available: bool = True
    unavailable_reason: str | None = None
    source_path: str = ""
    implementation_sha256: str = ""
    default_params: dict = field(default_factory=dict)
    requires_private_features: bool = False


class _BotLoader(MetaPathFinder, Loader):
    def __init__(self, sources):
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
        self._entries: dict[str, tuple[AlgorithmSpec, Factory | None]] = {}
        files = {path.stem: (path, path.read_bytes()) for path in sorted(bot_dir.glob("*.py"))
                 if path.name != "__init__.py"}
        # Capture sibling sources and use an isolated namespace for each discovery.
        # The registered factory sees the same sibling files used by its digest.
        package = f"{__package__}._bots_{uuid4().hex}"
        namespace = ModuleType(package)
        namespace.__path__ = []
        sys.modules[package] = namespace
        sources = {f"{package}.{name}": value for name, value in files.items()}
        loader = _BotLoader(sources)
        sys.meta_path.insert(0, loader)
        try:
            for name, (path, _) in files.items():
                module = import_module(f"{package}.{name}")
                for algorithm_id, (factory, metadata) in getattr(module, "ALGORITHMS", {}).items():
                    spec = AlgorithmSpec(
                        id=algorithm_id, source_path=f"bots/{path.name}",
                        implementation_sha256=self._digest(name, files), **metadata,
                    )
                    self.register(spec, factory)
        except BaseException:
            for name in (*sources, package):
                sys.modules.pop(name, None)
            raise
        finally:
            sys.meta_path.remove(loader)

    @staticmethod
    def _digest(name, files):
        root = Path(__file__).parents[1]
        shared = [root / "agents" / file for file in ("base.py", "sdk.py")]
        shared.extend((root / "sim").rglob("*.py"))
        included = {str(path.relative_to(root)): path.read_bytes() for path in shared}

        def include(name):
            if name not in files:
                return
            path, source = files[name]
            label = f"bots/{path.name}"
            if label in included:
                return
            included[label] = source
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.ImportFrom):
                    if node.level == 1:
                        siblings = [node.module] if node.module else [a.name for a in node.names]
                    elif node.module == f"{__package__}.bots":
                        siblings = [a.name for a in node.names]
                    elif node.module and node.module.startswith(f"{__package__}.bots."):
                        siblings = [node.module.rsplit(".bots.", 1)[1]]
                    else:
                        continue
                    for sibling in siblings:
                        include(sibling.split(".")[0])
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith(f"{__package__}.bots."):
                            include(alias.name.rsplit(".bots.", 1)[1].split(".")[0])

        include(name)
        digest = sha256()
        for label, source in sorted(included.items()):
            digest.update(label.encode() + b"\0" + sha256(source).digest())
        return digest.hexdigest()

    def register(self, spec: AlgorithmSpec, factory: Factory | None = None) -> None:
        if spec.id in self._entries:
            raise ValueError(f"Duplicate algorithm ID: {spec.id}")
        if spec.available and not (callable(factory) or isinstance(factory, str)):
            raise ValueError(f"Missing factory for {spec.id}")
        self._entries[spec.id] = deepcopy(spec), factory

    def register_model_slot(self, slot: ModelSlotSpec, *, factory: Factory | None = None,
                            unavailable_reason: str | None = None) -> None:
        self.register(AlgorithmSpec(
            id=slot.id, display_name=slot.display_name, description=slot.description,
            version=slot.version, kind="model", available=factory is not None and
            unavailable_reason is None, unavailable_reason=unavailable_reason or (
                "No model factory configured" if factory is None else None
            ), requires_private_features=slot.requires_private_features,
        ), factory)

    def list_algorithms(self) -> list[AlgorithmSpec]:
        return [self.get_algorithm(key) for key in sorted(self._entries)]

    def get_algorithm(self, algorithm_id: str) -> AlgorithmSpec:
        return deepcopy(self._entries[algorithm_id][0])

    def create_agent(self, algorithm_id: str, params: dict | None = None) -> Agent:
        if algorithm_id not in self._entries:
            raise ValueError(f"Unknown algorithm: {algorithm_id}")
        spec, factory = self._entries[algorithm_id]
        if not spec.available:
            raise ValueError(f"{spec.display_name} unavailable: {spec.unavailable_reason}")
        values = params or {}
        unknown = values.keys() - spec.default_params.keys()
        if unknown:
            raise ValueError(f"Unknown parameters for {algorithm_id}: {sorted(unknown)}")
        for key, value in values.items():
            default = spec.default_params[key]
            if default is not None and type(value) is not type(default):
                raise ValueError(f"Invalid type for {algorithm_id}.{key}")
        if isinstance(factory, str):
            module, attr = factory.split(":", 1)
            factory = getattr(import_module(module), attr)
        agent = factory(deepcopy(spec.default_params) | deepcopy(values))
        if not isinstance(agent, Agent):
            raise TypeError(f"Factory for {algorithm_id} must return an Agent")
        return agent
