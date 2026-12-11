"""Bounded deterministic inference for the SpireNet EMA models."""

import base64
from copy import copy
from collections import OrderedDict, deque
from dataclasses import dataclass, replace
from threading import Condition, Lock
import time
import logging
import os

from . import SPECS, VOCAB, SpireDecision, checkpoint_sha256, inference_device
from ...voice import gpu
from .infer import AdvisorEngine, GameTrackers
from .spire.cycle import CycleBan
from .spire.history import PublicHistory
from .selection import VirtualSelection
from .spire.proto import Frame, parse_frame
from .spire.schema import H
from .spire.tokenize import Sample
from .ux_guard import UXGuard


@dataclass(frozen=True)
class TrackerState:
    history: PublicHistory
    cycle: CycleBan | None
    guard: UXGuard

    def fork(self):
        return TrackerState(
            self.history.fork(),
            self.cycle.fork() if self.cycle is not None else None,
            self.guard.fork(),
        )


@dataclass(frozen=True)
class TrackerCommit:
    baseline: TrackerState | None
    evaluated: TrackerState
    frame: Frame
    sample: Sample
    row: int

    def apply(self, current):
        # Nested settlements are confirmed together, in native submission order.
        if current is self.baseline:
            state = self.evaluated
        elif current is None:
            # An earlier unmapped parent may have settled as a fallback. Its
            # reset must survive children prepared against the old baseline.
            state = self.evaluated.fork()
            state.history.clear()
            if state.cycle is not None:
                state.cycle.clear()
            state.guard.clear_all()
        else:
            state = current.fork()
        state.history.observe(self.frame)
        state.history.record(self.frame, self.sample, self.row)
        if state.cycle is not None:
            sample = copy(self.sample)
            sample.history = sample.history.copy()
            state.cycle.observe(self.frame, sample)
            state.cycle.record(self.frame, self.row, accepted=True)
        state.guard.observe_action("arena", self.frame, self.row)
        return state


logger = logging.getLogger(__name__)


class SpireInferencePool:
    _cache = OrderedDict()
    _condition = Condition()
    _queue = deque()
    _busy = False
    _metrics_lock = Lock()
    _pending = 0
    _capacity = 2
    _cuda_failed = False
    peak_pending = 0
    lock_wait_ms = 0.0
    decision_count = 0
    model_decision_count = 0
    fallback_count = 0
    decision_latency_ms = 0.0
    model_loads = 0

    @classmethod
    def _engine(cls, character="IRONCLAD"):
        import torch

        requested = inference_device()
        if gpu.daemon_resident:
            if requested == "cuda":
                raise RuntimeError("GPU 正由鲸鱼娘语音服务占用")
            requested = "cpu"
        capacity = int(os.environ.get("SL2_ARENA_SPIRENET_CACHE_SIZE", cls._capacity))
        if capacity < 1:
            raise ValueError("SL2_ARENA_SPIRENET_CACHE_SIZE must be positive")
        device = "cpu"
        if requested != "cpu" and not (requested == "auto" and cls._cuda_failed):
            try:
                os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")
                if not torch.cuda.is_available():
                    raise RuntimeError("CUDA is unavailable")
                torch.backends.cuda.matmul.allow_tf32 = False
                torch.backends.cudnn.allow_tf32 = False
                torch.backends.cudnn.benchmark = False
                torch.backends.cudnn.deterministic = True
                torch.cuda.init()
                device = "cuda"
            except (RuntimeError, OSError) as error:
                if requested == "cuda":
                    raise
                cls._cuda_failed = True
                logger.warning(
                    "SpireNet CUDA initialization failed, using CPU: %s", error
                )

        spec = SPECS[character]
        contract = spec.contract
        key = (checkpoint_sha256(character), device, 4, *contract.values())
        if key[0] != spec.checkpoint_sha256:
            raise ValueError("SpireNet checkpoint SHA-256 不匹配")
        engine = cls._cache.pop(key, None)
        while len(cls._cache) >= capacity:
            old_key, old_engine = cls._cache.popitem(last=False)
            del old_engine
            if old_key[1] == "cuda":
                torch.cuda.empty_cache()
        if engine is None:
            torch.set_num_threads(key[2])
            try:
                engine = AdvisorEngine(
                    spec.checkpoint,
                    device=device,
                    weights="ema",
                    vocab_dir=VOCAB,
                    ux_guard=True,
                    selection_mode="manual",
                )
            except (RuntimeError, OSError) as error:
                if requested != "auto" or device != "cuda":
                    raise
                cls._cuda_failed = True
                logger.warning(
                    "SpireNet CUDA model initialization failed, using CPU: %s", error
                )
            if engine is None:
                torch.cuda.empty_cache()
                return cls._engine(character)
            cls.model_loads += 1
        model = engine.model
        if model.checkpoint_character != character:
            raise ValueError(
                f"SpireNet checkpoint 角色不匹配：要求 {character}，实际 {model.checkpoint_character}"
            )
        if (
            model.reset_flags != contract["resetFlags"]
            or model.expected_n_tables != contract["tableCount"]
            or model.vocab.hash != contract["vocabHash"]
            or model.catalog is None
            or model.catalog.hash != contract["catalogHash"]
        ):
            raise ValueError("SpireNet checkpoint 与帧合约不兼容")
        cls._cache[key] = engine
        return engine

    @classmethod
    def run(
        cls,
        state,
        observation,
        wire,
        cancelled,
        fallback,
        *,
        character="IRONCLAD",
        ux_guard=True,
    ):
        started = time.perf_counter()
        cls._check_cancelled(cancelled)
        ticket = object()
        with cls._condition:
            cls._queue.append(ticket)
            with cls._metrics_lock:
                cls._pending += 1
                cls.peak_pending = max(cls.peak_pending, cls._pending)
            cls._condition.notify_all()
        try:
            with cls._condition:
                try:
                    while cls._busy or cls._queue[0] is not ticket:
                        cls._check_cancelled(cancelled)
                        cls._condition.wait(timeout=0.05)
                    cls._check_cancelled(cancelled)
                    cls._busy = True
                finally:
                    cls._queue.remove(ticket)
                    cls._condition.notify_all()
            try:
                with cls._metrics_lock:
                    cls.lock_wait_ms += (time.perf_counter() - started) * 1000
                with gpu.gate:
                    engine = cls._engine(character)
                    cls._check_cancelled(cancelled)
                    decision = cls._infer(
                        engine,
                        wire,
                        observation,
                        state,
                        cancelled,
                        fallback,
                        ux_guard,
                        character=character,
                    )
                    del engine
            finally:
                with cls._condition:
                    cls._busy = False
                    cls._condition.notify_all()
            cls._check_cancelled(cancelled)
            with cls._metrics_lock:
                cls.decision_count += 1
                cls.fallback_count += int(decision.fallback_used)
                cls.model_decision_count += int(not decision.fallback_used)
                cls.decision_latency_ms += (time.perf_counter() - started) * 1000
            return decision
        finally:
            with cls._metrics_lock:
                cls._pending -= 1

    @staticmethod
    def _check_cancelled(cancelled):
        if cancelled.is_set():
            raise InterruptedError("SpireNet 决策已取消")

    @classmethod
    def _infer(
        cls,
        engine,
        wire,
        observation,
        state,
        cancelled,
        fallback,
        ux_guard=True,
        *,
        character="IRONCLAD",
    ):
        contract = SPECS[character].contract
        actual_contract = {key: wire.get(key) for key in contract}
        if actual_contract != contract or wire.get("drawPatchCount") != 15:
            raise ValueError(f"SpireNet 帧合约不兼容：{actual_contract}")
        frame = parse_frame(base64.b64decode(wire["frameB64"], validate=True))
        if (
            frame.header[H.N_TABLES] != contract["tableCount"]
            or frame.vocab_hash != contract["vocabHash"]
            or frame.catalog_hash != contract["catalogHash"]
        ):
            raise ValueError("SpireNet 帧头与协商合约不一致")

        if not frame.is_obs or frame.elided:
            raise ValueError("SpireNet 需要完整 OBS 帧")

        frame_character = AdvisorEngine._extract_frame_character(
            frame, engine.model.vocab
        )
        if frame_character != character:
            raise ValueError(
                f"SpireNet 私有帧角色不匹配：要求 {character}，实际 {frame_character}"
            )

        if state is None:
            # v41954 uses CycleBan but has no PublicHistory input. Keep the
            # public tracker for settlement without changing the model inputs.
            trackers = engine.model.make_trackers()
            initial = TrackerState(
                trackers.history or PublicHistory(engine.model.tok.width),
                trackers.cycle,
                engine.ux_guard.fork(),
            )
        else:
            initial = state

        rows = {entry["modelRow"]: entry for entry in wire["actionMap"]}
        scope = observation.get("selectionScope")
        virtual = VirtualSelection(frame, rows, scope) if scope else None
        if virtual is None:
            handles = {
                action["actionId"]: action["handle"]
                for action in observation["legalActions"]
            }
            rows = {
                row: entry
                for row, entry in rows.items()
                if handles.get(entry["actionId"]) == entry["handle"]
            }
        elif not virtual.is_card_select:
            rows = virtual.bundle_rows()

        first_ranking = None
        first_evaluation = None
        while True:
            cls._check_cancelled(cancelled)
            snapshot = initial.fork()
            current = frame
            mapped = rows
            if virtual and virtual.is_card_select:
                current, mapped = virtual.frame_and_rows()
            if not mapped:
                return fallback("没有可提交的模型动作")
            trackers = GameTrackers(
                history=snapshot.history.fork()
                if engine.model.tok.config.public_history
                else None,
                cycle=snapshot.cycle.fork() if snapshot.cycle is not None else None,
            )
            result = engine.infer(
                req_id=0,
                game="arena",
                frame_bytes=current.payload,
                reset_flags=contract["resetFlags"],
                arena_trackers=trackers,
                arena_guard=snapshot.guard,
                arena_ux_guard_enabled=ux_guard,
                legal_rows=mapped,
            )
            cls._check_cancelled(cancelled)
            if result.get("character_mismatch"):
                raise ValueError("SpireNet 拒绝角色不匹配的观测帧")
            if not result["ok"]:
                if result["error"] == "no_mappable_action":
                    decision = fallback("没有可提交的模型动作")
                    if not scope:
                        for row, entry in mapped.items():
                            if entry["actionId"] == decision.action_id:
                                return SpireDecision(
                                    **vars(decision),
                                    commit=TrackerCommit(
                                        state,
                                        snapshot,
                                        current,
                                        trackers.pending_sample,
                                        row,
                                    ),
                                )
                    return decision
                raise ValueError(f"SpireNet 拒绝观测帧：{result['error']}")
            ranked = [item for item in result["actions"] if not item["banned"]]
            if first_ranking is None:
                first_ranking = (ranked, mapped)
                first_evaluation = (snapshot, current, trackers.pending_sample)
            row = ranked[0]["row"]
            entry = mapped[row]
            if virtual and virtual.is_card_select:
                decision = virtual.choose(entry)
                if decision is None:
                    continue
            elif virtual:
                selection = entry["selection"]
                decision = (
                    SpireDecision(cancel=True)
                    if selection["mode"] == "cancel"
                    else SpireDecision(indices=tuple(selection["indices"]))
                )
            else:
                decision = SpireDecision(action_id=entry["actionId"])
            break

        # Cancel or skip discards the virtual picks. Record the real transition
        # from the initial selection so a reopened prompt can close a cycle.
        commit_frame, commit_sample, commit_row = current, trackers.pending_sample, row
        commit_state = snapshot
        if virtual and virtual.indices and (decision.cancel or decision.indices == ()):
            first_row = next(
                index
                for index, candidate in first_ranking[1].items()
                if candidate["modelRow"] == entry["modelRow"]
            )
            commit_state, commit_frame, commit_sample = first_evaluation
            commit_row = first_row

        win_prob, value, hp_ratio = result["pwin"], result["value"], result["hp_pred"]
        summary = f"P(Win) {win_prob:.1%} · V {value:.2f}"
        if hp_ratio is not None:
            hp_ratio = max(0.0, min(1.0, hp_ratio))
            max_hp = observation.get("player", {}).get("maxHp")
            post_hp = (
                f"{round(hp_ratio * max_hp)}/{max_hp}" if max_hp else f"{hp_ratio:.0%}"
            )
            summary += f" · 战后 HP {post_hp}"
        initial_ranking, initial_mapping = first_ranking
        probabilities = " / ".join(
            f"{initial_mapping[item['row']].get('label', f'第{index}项')} {item['prob']:.1%}"
            for index, item in enumerate(initial_ranking[:3], 1)
        )
        top = (
            tuple(
                {"action_id": mapped[item["row"]]["actionId"], "score": item["prob"]}
                for item in ranked[:3]
            )
            if not scope
            else ()
        )
        return replace(
            decision,
            summary=summary,
            thinking=f"候选 {probabilities} · {summary}",
            top_candidates=top,
            metadata={
                "win_prob": win_prob,
                "value": value,
                "post_combat_hp_ratio": hp_ratio,
                "thinking_source": "spirenet",
            },
            commit=TrackerCommit(
                state, commit_state, commit_frame, commit_sample, commit_row
            ),
        )
