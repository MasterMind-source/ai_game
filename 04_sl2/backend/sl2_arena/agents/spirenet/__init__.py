"""Lightweight registration and run interface for SpireNet."""

from dataclasses import dataclass, field, replace
from hashlib import file_digest, sha256
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
import os

from ..base import Agent, AgentDecision
from ..heuristic import HeuristicAgent

ROOT = Path(__file__).resolve().parents[4]
VOCAB = ROOT / "data/spirenet/vocab"


@dataclass(frozen=True)
class SpireNetSpec:
    character: str
    checkpoint: Path
    checkpoint_sha256: str
    reset_flags: int
    table_count: int

    @property
    def algorithm_id(self):
        return f"spirenet_{self.character.lower()}"

    @property
    def contract(self):
        return dict(
            resetFlags=self.reset_flags,
            tableCount=self.table_count,
            vocabHash=-2099757099,
            catalogHash=-1799481386,
        )


SPECS = {
    character: SpireNetSpec(
        character, ROOT / "data/models/spirenet" / filename, digest, flags, tables
    )
    for character, filename, digest, flags, tables in (
        (
            "IRONCLAD",
            "IRONCLAD-S49-v41954-ema.pt",
            "7834cb9f99c75aaee9eb7b919f4fcf1b2ed443b529907e9d014df23ee33fc686",
            16775963,
            27,
        ),
        (
            "DEFECT",
            "DEFECT-s48d12-h15-v104813-ema.pt",
            "7ccd0b179b1835032d69410c169a5781e6501cc06481e1cb747172b28cf1225f",
            134216475,
            32,
        ),
        (
            "FOOL",
            "FOOL-s44fr4-h15-v255133-ema.pt",
            "579f2cad5bc2076ba39a35d7050fe924ad33d67e2e74370f56037322ac9d52c0",
            134216475,
            32,
        ),
        (
            "NECROBINDER",
            "NECROBINDER-s50r4-h12-v107696-ema.pt",
            "db5b4ef330d0ef63f8ec53ec2eb7ad482ee8f5698b85a9b84c4bf5827fd02b6b",
            134216475,
            32,
        ),
        (
            "REGENT",
            "REGENT-s58r4-h15-v64618-ema.pt",
            "d8a02d6ed8370731739ac248924414367459fa8af1c27417aafcd4839eafd2b7",
            134216475,
            32,
        ),
        (
            "SILENT",
            "SILENT-s59r4-h18-v244774-ema.pt",
            "a9637cc156e593df3516bb838cb0419f587d638efc31b201f68efeeb9175c96c",
            134216475,
            32,
        ),
    )
}
SPECS_BY_ID = {spec.algorithm_id: spec for spec in SPECS.values()}
_IRONCLAD = SPECS["IRONCLAD"]
ALGORITHM_ID = _IRONCLAD.algorithm_id
CHECKPOINT = _IRONCLAD.checkpoint
CHECKPOINT_SHA256 = _IRONCLAD.checkpoint_sha256
CONTRACT = _IRONCLAD.contract


def ensure_character(agent, character):
    required = getattr(agent, "character", None)
    if required and required != character:
        raise ValueError(f"角色不匹配：策略要求 {required}，实际角色为 {character}")


def unavailable_reason(character="IRONCLAD"):
    checkpoint = SPECS[character].checkpoint
    for dependency in ("torch", "numpy"):
        if find_spec(dependency) is None:
            return f"缺少可选依赖 {dependency}（安装 spirenet 依赖组）"
    if not checkpoint.is_file():
        return f"缺少模型权重 {checkpoint.name}"
    return None


def inference_device() -> str:
    device = os.environ.get("SL2_ARENA_SPIRENET_DEVICE", "auto").lower()
    if device not in {"auto", "cuda", "cpu"}:
        raise ValueError("SL2_ARENA_SPIRENET_DEVICE must be auto, cuda or cpu")
    return device


def checkpoint_sha256(character="IRONCLAD"):
    checkpoint = SPECS[character].checkpoint
    stamp = checkpoint.stat()
    return _file_sha256(
        checkpoint, stamp.st_ino, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns
    )


@lru_cache(maxsize=16)
def _file_sha256(path, inode, size, modified, changed):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def implementation_digest(character="IRONCLAD"):
    spec = SPECS[character]
    digest = sha256(repr(spec.contract).encode())
    if spec.checkpoint.is_file():
        digest.update(checkpoint_sha256(character).encode())
    directory = Path(__file__).parent
    for path in sorted(directory.rglob("*.py")):
        digest.update(str(path.relative_to(directory)).encode() + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@dataclass(frozen=True)
class SpireDecision(AgentDecision):
    metadata: dict = field(default_factory=dict)
    commit: object = field(default=None, repr=False, compare=False)


class SpireNetAgent(Agent):
    spire_frame_contract = CONTRACT

    def __init__(self, character="IRONCLAD", *, ux_guard=True):
        self.character = character
        self.spire_frame_contract = SPECS[character].contract
        self.ux_guard = ux_guard
        self._state = None
        self._last_committed = -1
        self._fallback = HeuristicAgent()

    def configure_run(self, seed):
        self._state = None
        self._last_committed = -1
        self._fallback.configure_run(seed)

    def _decide(self, observation):
        return self._fallback_decision(observation, "缺少 SpireBridge 私有观测帧")

    def _fallback_decision(self, observation, reason):
        return replace(
            self._fallback.decide(observation),
            fallback_used=True,
            summary=f"启发式回退 · {reason}",
        )

    def decide_spire(self, observation, wire, cancelled):
        config_character = (observation.get("effectiveConfig") or {}).get("character")
        player_character = (observation.get("player") or {}).get("character")
        ensure_character(self, player_character or config_character)
        if config_character is not None:
            ensure_character(self, config_character)
        reason = unavailable_reason(self.character)
        if reason:
            raise RuntimeError(f"SpireNet 不可用：{reason}")
        if wire is None:
            raise ValueError("SpireNet 决策缺少私有观测帧")

        from .engine import SpireInferencePool

        def fallback(reason):
            return self._fallback_decision(observation, reason)

        return SpireInferencePool.run(
            self._state,
            observation,
            wire,
            cancelled,
            fallback,
            character=self.character,
            ux_guard=self.ux_guard,
        )

    def settle_spire(self, action_seq, decision, status, lifecycle_reason=None):
        if action_seq <= self._last_committed or lifecycle_reason:
            return
        if status != "committed" and not (status == "canceled" and decision.cancel):
            return
        transaction = getattr(decision, "commit", None)
        if transaction is not None:
            self._state = transaction.apply(self._state)
        elif decision.fallback_used:
            # An unmapped native action has no model row to record. End the
            # tracked path only after that action actually settles.
            self._state = None
        self._last_committed = action_seq

    def interrupt_spire(self):
        self._state = None
