"""Drive one engine run from stable decision windows to a latched terminal."""

import logging
import math
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future
from contextlib import ExitStack, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Condition, Event, Thread
from uuid import uuid4

from .agents.base import Agent, AgentDecision, public_view
from .agents.replay import DriftError, ReplayAgent
from .deck import DeckRelicDiffTracker
from .agents.llm import LLMAgent, LLMDecision
from .agents.personas import EMOTIONS
from .voice import Companion
from .native_hud import DecisionStream, NativeHud, decision_window, describe_action
from .agents.spirenet import ensure_character
from .rpc.client import Protocol04Client, ProtocolError, cancelable_requests
from .rpc.config import PlatformProfile, RunConfig
from .rpc.launcher import ProcessLauncher, Ready
from .rpc.sandbox import SandboxDirManager
from .trace.timeline import FILENAME as TIMELINE_FILENAME, RecordingTimeline, write_json
from .trace import (
    SCHEMA_VERSION,
    TERMINAL_FIELDS,
    TraceRecorder,
    candidates,
    digest,
    file_hash,
    pack_fingerprint,
    template_hashes,
)

logger = logging.getLogger(__name__)

CHOICE_WINDOWS = {"card", "reward", "select", "event", "rest", "shop", "map"}
SPEEDS = (1.0, 1.5, 2.0)
PACING_DELAYS = {
    "slow": {"play": 1.0, "end": 1.1, "choice": 1.5, "other": 1.8},
    "human": {"play": 0.6, "end": 0.75, "choice": 1.0, "other": 1.3},
    "brisk": {"play": 0.25, "end": 0.35, "choice": 0.45, "other": 0.6},
    "instant": {"play": 0.0, "end": 0.0, "choice": 0.0, "other": 0.0},
}
FOREGROUND_RESET_TIMEOUT = 18
SHUTDOWN_TIMEOUT = 5
STALE_SUBMIT_RETRY_LIMIT = 5
EventCallback = Callable[[dict], None]


@dataclass(frozen=True)
class RunCallbacks:
    on_run_meta: EventCallback | None = None
    on_state_snapshot: EventCallback | None = None
    on_thinking: EventCallback | None = None
    on_decision_committed: EventCallback | None = None
    on_call_log: EventCallback | None = None
    on_deck_relic_diff: EventCallback | None = None
    on_ui_events: Callable[[list[dict]], None] | None = None
    on_drift_alert: EventCallback | None = None
    on_run_finished: EventCallback | None = None
    on_control_changed: EventCallback | None = None
    on_client_changed: Callable[[Protocol04Client | None], None] | None = None
    on_host_state: EventCallback | None = None


@dataclass(frozen=True)
class RunResult:
    identity: Ready
    sandbox_path: Path
    trace_path: Path
    terminal: dict
    decisions: int


@dataclass(frozen=True)
class PreparedDecision:
    decision: AgentDecision
    window: tuple
    payload: dict
    chosen: dict
    top_candidates: list[dict]
    latency_ms: int


@dataclass
class PreviewTimer:
    category: str
    started_at: float
    paused_at: float | None = None

    def pause(self, now: float) -> None:
        if self.paused_at is None:
            self.paused_at = now

    def resume(self, now: float) -> None:
        if self.paused_at is not None:
            self.started_at += now - self.paused_at
            self.paused_at = None

    def remaining(self, pacing: str, now: float) -> float:
        deadline = self.started_at + PACING_DELAYS[pacing][self.category]
        return max(0.0, deadline - (now if self.paused_at is None else self.paused_at))


class RunOrchestrator:
    def __init__(
        self,
        agent: Agent,
        *,
        profile: PlatformProfile | None = None,
        config: RunConfig | None = None,
        trace_dir: Path | None = None,
        headless: bool = True,
        companion_config=None,
        launch_mode: str = "rpc",
        speed: float = 1.0,
        pacing: str | None = None,
        boundary_timeout: float = 45,
        callbacks: RunCallbacks | None = None,
        allow_human_takeover: bool = False,
        start_paused: bool = False,
        hold_on_end: bool = False,
        hud_meta: dict | None = None,
        algorithm_meta: dict | None = None,
        hud_win_rates: Callable[[], list[dict]] | None = None,
        hud_leaderboard: Callable[[dict, int], list[dict]] | None = None,
        event_context: dict | None = None,
        template_path: Path | None = None,
        persistent_host: tuple[Protocol04Client, SandboxDirManager] | None = None,
        cancel_event: Event | None = None,
        deadline: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.agent = agent
        self.profile = profile or PlatformProfile()
        self.replay = agent if isinstance(agent, ReplayAgent) else None
        if self.replay is not None:
            effective = self.replay.header["effective_config"]
            if config is None:
                config = RunConfig(
                    seed=effective["rawSeed"],
                    character=effective["character"],
                    act=effective["acts"][0],
                    ascension=effective["ascension"],
                    start_room_mode=effective["startRoomMode"],
                )
            elif (
                trace_character := effective.get("character")
            ) is not None and config.character != trace_character:
                raise ValueError(
                    f"Replay requires character {trace_character}, "
                    f"got {config.character}"
                )
        self.config = config or RunConfig()
        ensure_character(self.agent, self.config.character)
        if (
            getattr(agent, "spire_frame_contract", None)
            and not self.config.enable_spire_bridge
        ):
            self.config = replace(self.config, enable_spire_bridge=True)
        self._spire_frame: dict | None = None
        self._spire_epoch = None
        if self.config.seed is None or not self.config.seed.strip():
            self.config = replace(self.config, seed=uuid4().hex[:12].upper())
        if isinstance(self.agent, Agent):
            self.agent.configure_run(self.config.seed)
        self.trace_dir = (
            trace_dir
            if trace_dir is not None
            else self.profile.root / "data" / "traces"
        )
        self.profile.check_output_path(self.trace_dir)
        if allow_human_takeover and (headless or self.replay):
            raise ValueError("Human takeover requires a single-player live run")
        self.allow_human_takeover = allow_human_takeover
        self.companion = (
            Companion(companion_config)
            if companion_config
            and companion_config.enabled
            and not headless
            and not (event_context or {}).get("tournament_id")
            and self.replay is None
            else None
        )
        if (
            self.companion
            and isinstance(agent, LLMAgent)
            and agent.persona != "whale_musume"
        ):
            agent.system_prompt += (
                "\n额外输出一句10–35字的当步局势吐槽 speech，以及对应 emotion："
                + "、".join(EMOTIONS)
            )
        self.headless = headless
        if pacing is not None and pacing not in PACING_DELAYS:
            raise ValueError(f"Expected pacing in {tuple(PACING_DELAYS)}")
        self._pacing = "instant" if headless else pacing or "human"
        self._hud_meta = hud_meta or {}
        self._algorithm_meta = algorithm_meta or {}
        self._hud_win_rates = hud_win_rates
        self._hud_leaderboard = hud_leaderboard
        self.event_context = event_context or {}
        self.template_path = template_path
        self.persistent_host = persistent_host
        self.hold_on_end = hold_on_end and persistent_host is not None
        self._held_terminal: tuple[dict, float] | None = None
        self.timeline: RecordingTimeline | None = None
        self.timeline_path: Path | None = None
        self._hud: NativeHud | None = None
        self._control_requests: deque[str] = deque(maxlen=8)
        self._control_revision = 0
        self._pushed_control_revision = -1
        self.launch_mode = launch_mode
        self.boundary_timeout = boundary_timeout
        self.callbacks = callbacks or RunCallbacks()
        self._deck = DeckRelicDiffTracker()
        self._control = Condition()
        self._paused = self._waiting_start = start_paused
        self._step_budget: int = 0
        self._step_window: tuple | None = None
        self._claim_active = False
        self._claimed_step = False
        self._claim_revision = 0
        self._pause_on_choice: bool = True
        self._first_combat_paused: bool = False
        self._pacing_window: tuple | None = None
        self._preview_timer: PreviewTimer | None = None
        self._clock = clock
        self._pause_reason = "waiting_start" if start_paused else None
        self._cancel_event = Event()
        self._external_cancel = cancel_event
        self._deadline = deadline
        self._used = False
        self._launcher: ProcessLauncher | None = None
        self.set_speed(speed)

    def pause(self) -> None:
        with self._control:
            if self.companion:
                self.companion.suspend(True)
            if self._preview_timer is not None:
                self._preview_timer.pause(self._clock())
            self._paused = True
            self._pause_reason = "manual"
            self._step_budget = 0
            self._step_window = None
            self._control_revision += 1
            self._control.notify_all()

    def resume(self) -> None:
        with self._control:
            if self.companion:
                self.companion.suspend(False)
            self._paused = self._waiting_start = False
            if self._preview_timer is not None:
                self._preview_timer.resume(self._clock())
            self._pause_reason = None
            self._step_budget = 0
            self._step_window = None
            self._control_revision += 1
            self._control.notify_all()

    def step_once(self) -> bool:
        with self._control:
            if self._hud is None:
                return False
            if self.companion:
                self.companion.suspend(False)
                self.companion.interrupt()
            self._step_budget = int(self._paused)
            self._step_window = None if self._claim_active else self._pacing_window
            if self._preview_timer is not None:
                self._preview_timer.pause(self._clock())
            self._paused = True
            self._waiting_start = False
            self._pause_reason = "step"
            self._control_revision += 1
            self._control.notify_all()
            return True

    def toggle_choice_pause(self) -> dict:
        with self._control:
            if self._hud is None:
                return {}
            self._pause_on_choice = not self._pause_on_choice
            if not self._pause_on_choice and self._pause_reason == "choice":
                self.resume()
            self._control_revision += 1
            self._control.notify_all()
            return {"paused": self._paused, "pauseOnChoice": self._pause_on_choice}

    @property
    def _aborted(self) -> bool:
        return self._cancel_event.is_set() or (
            self._external_cancel is not None and self._external_cancel.is_set()
        )

    def abort(self) -> None:
        with self._control:
            if self.companion:
                self.companion.interrupt()
            self._cancel_event.set()
            self._control.notify_all()

    def terminate(self) -> None:
        """Interrupt a bounded tournament run and reap its child process immediately."""
        self.abort()
        launcher = self._launcher
        if launcher is not None:
            launcher.interrupt()

    def request_takeover(self, action: str) -> None:
        if not self.allow_human_takeover:
            raise ValueError("Human takeover is locked for this run")
        with self._control:
            if len(self._control_requests) == self._control_requests.maxlen:
                raise ValueError("Too many pending ownership requests")
            self._control_requests.append(action)
            self._control.notify_all()

    def _apply_control(self, client: Protocol04Client, event: dict) -> None:
        action = event["action"]
        if action in {"companion.mute", "companion.unmute"} and self.companion:
            self.companion.mute(action == "companion.mute")
        elif action == "takeover.enter":
            if self.companion:
                self.companion.suspend(True)
            client.takeover_enter()
        elif action == "takeover.exit":
            client.takeover_exit()
            if self.companion:
                self.companion.suspend(False)
        elif action == "pause":
            self.pause()
        elif action == "resume":
            self.resume()
        elif action == "step":
            self.step_once()
        elif action == "toggle_choice_pause":
            self.toggle_choice_pause()
        elif action == "abort":
            self.abort()
        elif action == "speed":
            self.set_speed(event["scale"])
        elif action == "set_pacing":
            self.set_pacing(event["pacing"])
        if self.callbacks.on_control_changed:
            with self._control:
                fields = {
                    "paused": self._paused,
                    "speed": self._requested_speed,
                    "pauseOnChoice": self._pause_on_choice,
                    "pacing": self._pacing,
                }
            self.callbacks.on_control_changed(fields)

    def _poll_controls(self, client: Protocol04Client) -> dict:
        if self._hud is None:
            return {}
        while True:
            self._check_abort()
            control = client.observe(control_only=True, timeout=0.5)
            self._hud.controls(
                control, lambda event: self._apply_control(client, event)
            )
            with self._control:
                requested = list(self._control_requests)
                self._control_requests.clear()
            for action in requested:
                try:
                    self._apply_control(client, {"action": action})
                except ProtocolError as error:
                    self._hud.notice = f"控制未受理 · {error.code or 'RPC'}"
            if not (requested or control.get("hudControlEvents")):
                return control

    @staticmethod
    def _control_changed(control: dict, observation: dict) -> bool:
        return any(
            control[key] != observation.get(key)
            for key in (
                "runId",
                "hostPhase",
                "controlMode",
                "ownershipEpoch",
                "decisionSeq",
                "observationVersion",
                "decisionReady",
            )
            if key in control
        )

    def _extract_spire_frame(self, observation: dict) -> dict:
        frame = observation.pop("spireFrame", None)
        contract = getattr(self.agent, "spire_frame_contract", None)
        if contract:
            epoch = observation.get("ownershipEpoch")
            if self._spire_epoch is not None and self._spire_epoch != epoch:
                self.agent.interrupt_spire()
            self._spire_epoch = epoch
        self._spire_frame = frame
        return observation

    def _observe(self, client: Protocol04Client, **kwargs) -> dict:
        if self.config.enable_spire_bridge:
            kwargs["include_spire_frame"] = True
            contract = getattr(self.agent, "spire_frame_contract", None)
            if contract:
                kwargs["spire_frame_contract"] = contract
        return self._extract_spire_frame(client.observe(**kwargs))

    def _wait_for_decision_ready(self, client: Protocol04Client, **kwargs) -> dict:
        if self.config.enable_spire_bridge:
            kwargs["include_spire_frame"] = True
            contract = getattr(self.agent, "spire_frame_contract", None)
            if contract:
                kwargs["spire_frame_contract"] = contract
        return self._extract_spire_frame(client.wait_for_decision_ready(**kwargs))

    def _publish_observation(self, observation: dict) -> None:
        if (
            self._hud
            and self._hud.ownership(observation)
            and self.callbacks.on_control_changed
        ):
            self.callbacks.on_control_changed(
                {
                    "controlMode": self._hud.mode,
                    "ownershipEpoch": self._hud.epoch,
                    "allowHumanTakeover": observation.get("allowHumanTakeover", False),
                    "strict_replayable": not self._hud.segments,
                }
            )
        if self.timeline is not None:
            self.timeline.observe(observation)
        if self.callbacks.on_state_snapshot:
            view = public_view(observation)
            view.pop("uiEvents", None)
            self.callbacks.on_state_snapshot(view)
        diff = self._deck.observe(observation)
        if diff is not None:
            if self.timeline is not None:
                self.timeline.add("deck_relic_change", diff=diff)
            if self._hud:
                self._hud.record_diff(diff)
            if self.callbacks.on_deck_relic_diff:
                self.callbacks.on_deck_relic_diff(
                    {"decision_seq": observation["decisionSeq"], **diff}
                )

    def _push(
        self, observation: dict, speed: float, *, force=False, awaiting_return=False
    ) -> None:
        if self._hud:
            with self._control:
                paused, waiting_start = self._paused, self._waiting_start
                reason, choice = self._pause_reason, self._pause_on_choice
                requested_speed = self._requested_speed
                pacing = self._pacing
                revision = self._control_revision
            force = force or revision != self._pushed_control_revision
            self._hud.push(
                observation,
                paused=paused and not awaiting_return,
                waiting_start=waiting_start and not awaiting_return,
                awaiting_return=awaiting_return,
                speed=speed,
                requested_speed=requested_speed,
                pause_reason=reason,
                pause_on_choice=choice,
                pacing=pacing,
                force=force,
            )
            self._pushed_control_revision = revision

    def _pace_window(self, observation: dict) -> bool:
        """Visit each AI window once and scope a step grant to that window."""
        if self._hud is None:
            return False
        window = decision_window(observation)
        if window == self._pacing_window:
            return False
        if self._step_window is not None and self._step_window != window:
            self._step_budget = 0
            self._step_window = None
        if self._step_budget:
            self._step_window = window
        self._pacing_window = window
        self._claim_active = False
        self._preview_timer = None
        awaiting = observation["awaiting"]
        first_combat = (
            not self._first_combat_paused
            and awaiting == "none"
            and (observation.get("combat") or {}).get("inCombat") is True
        )
        if first_combat:
            self._first_combat_paused = True
        if self._step_budget or self._paused:
            return False
        elif first_combat:
            self._pause_reason = "first_combat"
        elif self._pause_on_choice and awaiting in CHOICE_WINDOWS:
            self._pause_reason = "choice"
        else:
            return False
        self._paused = True
        self._control_revision += 1
        return True

    def _decision_at_boundary(
        self,
        client,
        observation,
        speed,
        prepare,
        *,
        finishing,
    ):
        """Wait for a ready boundary and claim the prepared action under the control lock."""
        hud = self._hud
        prepared: PreparedDecision | None = None
        preview_window = None
        voice_generation = None
        synthesis_deadline = 0.0
        checked_window = None
        while (
            observation.get("terminal") is None
            and observation.get("hostPhase") != "run_lost"
        ):
            with self._control:
                self._check_abort()
                ready = self._ready_for_ai(observation)
                auto_paused = (
                    hud is not None and ready and self._pace_window(observation)
                )
            if auto_paused and self.callbacks.on_control_changed:
                self.callbacks.on_control_changed({"paused": True})
            if hud is not None:
                try:
                    acknowledged = hud.acked_seq
                    control = self._poll_controls(client)
                    if not ready or self._control_changed(control, observation):
                        observation = self._observe(
                            client, include_audit=True, timeout=0.5
                        )
                        if (
                            self.companion
                            and prepared
                            and (
                                decision_window(observation) != prepared.window
                                or not self._ready_for_ai(observation)
                            )
                        ):
                            self.companion.interrupt()
                            prepared = preview_window = voice_generation = None
                            self._push(observation, speed, force=True)
                        self._publish_observation(observation)
                        if self._ready_for_ai(observation):
                            continue
                    speed = self._apply_speed(client, observation, speed)
                    self._push(observation, speed, force=hud.acked_seq != acknowledged)
                except TimeoutError:
                    with self._control:
                        self._check_abort()
                        self._control.wait(0.05)
                    continue
                ready = self._ready_for_ai(observation)
            if not ready:
                prepared = None
                preview_window = None
                with self._control:
                    if self._step_window is not None:
                        self._step_budget = 0
                        self._step_window = None
                    self._preview_timer = None
                    self._check_abort()
                    self._control.wait(0.05 if hud is not None else 0.12)
                continue
            if hud is None:
                with self._control:
                    if self._paused:
                        self._control.wait(0.1)
                        continue
            window = decision_window(observation)
            if checked_window != window:
                if finishing(observation):
                    return None, observation, speed
                checked_window = window
            if prepared is None or prepared.window != window:
                prepared, observation, speed = prepare(observation, speed)
                if (
                    prepared is None
                    or prepared.window != decision_window(observation)
                    or not self._ready_for_ai(observation)
                ):
                    continue
                if hud is None:
                    speed = self._apply_speed(client, observation, speed)
            if hud is not None and preview_window != window:
                preview_window = window
                with self._control:
                    now = self._clock()
                    self._preview_timer = PreviewTimer(
                        self._pace_category(prepared),
                        now,
                        now if self._paused else None,
                    )
                hud.preview(
                    observation,
                    prepared.decision,
                    prepared.chosen,
                    prepared.top_candidates,
                )

                def present():
                    with suppress(TimeoutError):
                        self._push(observation, speed, force=True)

                if self.companion:
                    voice_generation = self.companion.commit(
                        prepared.decision, observation, present=present
                    )
                    synthesis_deadline = time.monotonic() + 10
                else:
                    present()
                # Controls received while deciding or publishing take precedence.
                continue
            with self._control:
                self._check_abort()
                remaining = (
                    self._preview_timer.remaining(self._pacing, self._clock())
                    if self._preview_timer is not None
                    else 0.0
                )
                if self._control_requests:
                    continue
                if voice_generation is not None and self.companion.waiting(
                    voice_generation, synthesis_deadline
                ):
                    self._control.wait(0.05)
                    continue
                if self._step_budget or (not self._paused and remaining == 0):
                    self._claimed_step = self._step_budget > 0
                    self._step_budget = 0
                    self._step_window = None
                    self._claim_active = True
                    self._claim_revision = self._control_revision
                    self._preview_timer = None
                    return prepared, observation, speed
                self._control.wait(min(0.05, remaining) if not self._paused else 0.05)
        return None, observation, speed

    @staticmethod
    def _ready_for_ai(observation: dict) -> bool:
        return (
            observation.get("terminal") is None
            and observation.get("hostPhase") != "run_lost"
            and observation.get("controlMode", "ai") == "ai"
            and observation.get("decisionReady", False)
        )

    @staticmethod
    def _pace_category(prepared: PreparedDecision) -> str:
        action = prepared.payload.get("action") or {}
        kind = action.get("kind")
        if kind in {"play_card", "use_potion", "drop_potion"}:
            return "play"
        if kind == "end_turn":
            return "end"
        if kind is None or kind.startswith(("card_", "reward_")):
            return "choice"
        return "other"

    def _decide(self, client, observation, speed):
        future = Future()
        decision_cancel = Event()
        baseline = observation
        agent, view = self.agent, public_view(observation)
        spire_frame = self._spire_frame

        stream = None
        if (
            self._hud
            and isinstance(agent, LLMAgent)
            and not self.event_context.get("tournament_id")
            and not self.replay
        ):
            stream = self._hud.stream = DecisionStream()

        def decide():
            try:
                decide_spire = getattr(agent, "decide_spire", None)
                if decide_spire:
                    decision = decide_spire(view, spire_frame, decision_cancel)
                elif stream:
                    decision = agent.decide_stream(view, stream.append)
                else:
                    decision = agent.decide(view)
                future.set_result(decision)
            except BaseException as error:
                future.set_exception(error)

        # The model call never owns the protocol socket or the arena control lock.
        try:
            if stream:
                self._push(observation, speed, force=True)
            Thread(target=decide, name="arena-decision", daemon=True).start()
            while True:
                self._check_abort()
                if self._hud is None:
                    if future.done():
                        return future.result(), observation, speed
                    with self._control:
                        self._control.wait(0.10)
                    continue
                try:
                    control = self._poll_controls(client)
                    if self._control_changed(control, observation):
                        observation = self._observe(client, include_audit=True)
                        self._publish_observation(observation)
                    if (
                        observation.get("terminal") is not None
                        or observation["hostPhase"] == "run_lost"
                    ):
                        return None, observation, speed
                    if decision_window(observation) != decision_window(baseline):
                        return None, observation, speed
                    speed = self._apply_speed(client, observation, speed)
                    self._push(observation, speed)
                except TimeoutError:
                    continue
                if future.done():
                    if decision_window(observation) != decision_window(
                        baseline
                    ) or not self._ready_for_ai(observation):
                        return None, observation, speed
                    return future.result(), observation, speed
                with self._control:
                    self._control.wait(0.05)
        finally:
            decision_cancel.set()
            if stream:
                self._hud.finish_stream()

    def _prepare_decision(self, client, observation, speed, action_seq):
        baseline, start = observation, time.monotonic()
        seq = observation["decisionSeq"]
        if self.replay:
            self.replay.verify_before(observation, digest(observation))
        try:
            decision, observation, speed = self._decide(client, observation, speed)
        except Exception:
            call = {
                "decision_seq": seq,
                "action_seq": action_seq,
                "status": "failed",
                "latency_ms": round((time.monotonic() - start) * 1000),
            }
            if self._hud:
                self._hud.record_call(call, baseline)
                self._push(baseline, speed, force=True)
            if self.callbacks.on_call_log:
                self.callbacks.on_call_log(call)
            raise
        if decision is None:
            return None, observation, speed
        latency = decision.latency_ms or round((time.monotonic() - start) * 1000)
        payload = decision.resolve(observation)
        chosen = (
            {"handle": payload["action"]["handle"]}
            if "action" in payload
            else {"indices": list(decision.indices)}
            if decision.indices is not None
            else {"mode": "cancel"}
        )
        by_id = {
            action["actionId"]: action["handle"]
            for action in observation["legalActions"]
        }
        top_candidates = [
            {"handle": by_id[candidate["action_id"]], "score": candidate["score"]}
            for candidate in decision.top_candidates[:3]
            if candidate.get("action_id") in by_id
            and type(candidate.get("score")) in (int, float)
            and math.isfinite(candidate["score"])
        ]
        return (
            PreparedDecision(
                decision,
                decision_window(baseline),
                payload,
                chosen,
                top_candidates,
                latency,
            ),
            observation,
            speed,
        )

    def set_speed(self, scale: float) -> None:
        if isinstance(scale, bool) or scale not in SPEEDS:
            raise ValueError(f"Expected a speed in {SPEEDS}")
        with self._control:
            self._requested_speed = scale
            self._control_revision += 1
            self._control.notify_all()

    @property
    def pacing(self) -> str:
        with self._control:
            return self._pacing

    def set_pacing(self, profile: str) -> str:
        if profile not in PACING_DELAYS:
            raise ValueError(f"Expected pacing in {tuple(PACING_DELAYS)}")
        with self._control:
            self._pacing = "instant" if self.headless else profile
            # PreviewTimer.remaining() derives the deadline from the original start
            # and the selected profile, preserving elapsed time and frozen pauses.
            self._control_revision += 1
            self._control.notify_all()
            return self._pacing

    def _apply_speed(
        self, client: Protocol04Client, observation: dict, current: float
    ) -> float:
        if (
            observation.get("hostPhase") != "in_run"
            or observation.get("controlMode", "ai") not in {"ai", "human_takeover"}
            or current == self._requested_speed
            or observation.get("selectionScope") is not None
            or observation.get("pendingParentActionSeq") is not None
            or observation["awaiting"] == "card"
        ):
            return current
        try:
            return client.speed_set(self._requested_speed)["scale"]
        except ProtocolError as error:
            if error.code == "ERR_BUSY_SPEED_CHANGE":
                return current
            raise

    def run(
        self,
        *,
        stop_at: Callable[[dict], bool] | None = None,
        max_decisions: int | None = None,
    ) -> RunResult:
        """Run once. An optional stop predicate abandons at a stable public decision boundary."""
        with self._control:
            if self._used:
                raise RuntimeError("Use a new orchestrator for each run")
            self._used = True
        if (
            stop_at is not None or max_decisions is not None
        ) and self.replay is not None:
            raise ValueError("Replay stopping point is defined by the source trace")
        self.timeline = RecordingTimeline(
            self.event_context.get("run_id"), self.event_context.get("tournament_id")
        )
        with ExitStack() as cleanup, cancelable_requests(self._check_abort):
            try:
                result = self._record_run(
                    lambda: self._run(stop_at, max_decisions, cleanup)
                )
                if self._held_terminal is not None:
                    client, _ = self.persistent_host
                    self._wait_for_return(client, *self._held_terminal)
                return result
            finally:
                if self._held_terminal is not None:
                    self._host_state("resetting")

    def _wait_for_return(
        self, client: Protocol04Client, observation: dict, speed: float
    ) -> None:
        try:
            self._push(observation, speed, force=True, awaiting_return=True)
            while not self._deadline_expired():
                with self._control:
                    if self._control.wait_for(lambda: self._aborted, timeout=0.25):
                        return
                with suppress(TimeoutError):
                    if client.info(timeout=0.5)["hostPhase"] != "ended":
                        return
        except (OSError, ProtocolError):
            # A closing host can drop the connection after the result was committed.
            return

    def _record_run(self, play: Callable[[], RunResult]) -> RunResult:
        try:
            result = play()
        except Exception as error:
            status = self._error_status(error)
            self._save_timeline(status)
            if isinstance(error, DriftError) and self.callbacks.on_drift_alert:
                self.callbacks.on_drift_alert(
                    {"decision_seq": error.decision_seq, "diff": error.diff}
                )
            if self.callbacks.on_run_finished:
                self.callbacks.on_run_finished(
                    {
                        "status": status,
                        **({} if status == "aborted" else {"error": str(error)}),
                        **(
                            {"timeline_path": str(self.timeline_path)}
                            if self.timeline_path
                            else {}
                        ),
                        **(
                            {
                                "trace_path": str(
                                    self.trace_dir / f"{self.timeline.run_id}.jsonl"
                                ),
                                "terminal": self.timeline.terminal,
                                "decisions": self.timeline.anchor[1] or 0,
                            }
                            if self.timeline.run_id
                            else {}
                        ),
                    }
                )
            raise
        self._save_timeline(result.terminal["execution_status"])
        if self.callbacks.on_run_finished:
            self.callbacks.on_run_finished(
                {
                    "status": result.terminal["execution_status"],
                    "trace_path": str(result.trace_path),
                    **(
                        {"timeline_path": str(self.timeline_path)}
                        if self.timeline_path
                        else {}
                    ),
                    "terminal": result.terminal,
                    "decisions": result.decisions,
                    "avg_decision_ms": self.timeline.average_decision_ms,
                    **(
                        {"error": result.terminal["error"]}
                        if "error" in result.terminal
                        else {}
                    ),
                    **(
                        {"strict_replayable": result.terminal["strict_replayable"]}
                        if "strict_replayable" in result.terminal
                        else {}
                    ),
                }
            )
        return result

    def _save_timeline(self, status: str) -> None:
        if self.event_context.get("tournament_id"):
            return
        timeline = self.timeline
        run_id = timeline.run_id or timeline.service_run_id
        if not run_id:
            return
        path = self.trace_dir / run_id / TIMELINE_FILENAME
        self.profile.check_output_path(path)
        timeline.finish(status)
        try:
            write_json(
                path,
                timeline.document(
                    self.trace_dir / f"{timeline.run_id}.jsonl"
                    if timeline.run_id
                    else None
                ),
            )
        except OSError as error:
            logger.warning("Could not persist timeline for %s: %s", run_id, error)
        else:
            self.timeline_path = path

    def _deadline_expired(self) -> bool:
        return self._deadline is not None and time.monotonic() >= self._deadline

    def _check_abort(self) -> None:
        if self._external_cancel is not None and self._external_cancel.is_set():
            raise InterruptedError("Run was aborted")
        if self._deadline_expired():
            raise TimeoutError("Run exceeded its deadline")
        if self._cancel_event.is_set():
            raise InterruptedError("Run was aborted")

    def _error_status(self, error: BaseException) -> str:
        if isinstance(error, DriftError):
            return "drift"
        if isinstance(error, TimeoutError) or (
            self._deadline_expired()
            and not (self._external_cancel and self._external_cancel.is_set())
        ):
            return "timeout"
        if isinstance(error, InterruptedError) or self._aborted:
            return "aborted"
        return "failed"

    def _host_state(self, state: str, error: Exception | None = None) -> None:
        if error is not None:
            logger.warning("Foreground host %s: %s", state, error)
        if self.callbacks.on_host_state:
            try:
                self.callbacks.on_host_state(
                    {"state": state, "error": str(error) if error is not None else None}
                )
            except Exception:
                logger.exception("Could not report foreground host state")

    def _run(
        self,
        stop_at: Callable[[dict], bool] | None,
        max_decisions: int | None,
        cleanup: ExitStack,
    ) -> RunResult:
        self._check_abort()
        if self.persistent_host is not None:
            client, sandbox = self.persistent_host
            focus = self.event_context.get("run_id")
            cleanup.callback(self._reset_persistent_host, client, focus)
            try:
                if client.info()["hostPhase"] not in {"booting", "menu_ready"}:
                    raise ProtocolError(
                        {"message": "Foreground host is not at the menu"}
                    )
                client.ui_view("match", service_run_id=focus)
                return self._play(client, sandbox, stop_at, max_decisions)
            finally:
                state = "awaiting_return" if self._held_terminal else "resetting"
                self._host_state(state)

        with SandboxDirManager(
            self.profile, template_path=self.template_path
        ) as sandbox:
            launcher = ProcessLauncher(
                sandbox,
                self.config,
                headless=self.headless,
                launch_mode=self.launch_mode,
                startup_timeout=self.boundary_timeout,
                allow_human_takeover=self.allow_human_takeover,
                replay=self.replay is not None,
                stopping=self._cancel_event,
            )
            with self._control:
                self._check_abort()
                self._launcher = launcher
            try:
                with launcher:
                    client = Protocol04Client(launcher.ready)
                    try:
                        return self._play(client, sandbox, stop_at, max_decisions)
                    finally:
                        if self._aborted or self._deadline_expired():
                            launcher.close(force=True)
                        else:
                            with suppress(OSError, ProtocolError, ValueError):
                                client.quit()
                            launcher.close(grace=1)
            except OSError:
                self._check_abort()
                raise
            finally:
                self._launcher = None

    def _reset_persistent_host(self, client: Protocol04Client, focus: str | None):
        reset_timeout = min(self.boundary_timeout, FOREGROUND_RESET_TIMEOUT)
        with cancelable_requests(None):
            try:
                # A canceled start may finish before the first observation arrives.
                if client.run_id is None:
                    client.run_id = client.info().get("runId")
                with suppress(OSError, ProtocolError):
                    client.ui_view("lobby", focus_run_id=focus, settling=True)
                try:
                    client.run_reset(timeout=reset_timeout)
                except ProtocolError as error:
                    if error.code != "ERR_STALE_RUN" or client.run_id is not None:
                        raise
                    # The host can adopt the run between info and the reset request.
                    client.run_id = client.info().get("runId")
                    client.run_reset(timeout=reset_timeout)
                client.ui_view("lobby", focus_run_id=focus)
            except Exception as error:
                self._host_state("faulted", error)
            else:
                self._host_state("ready")

    def _play(
        self,
        client: Protocol04Client,
        sandbox: SandboxDirManager,
        stop_at: Callable[[dict], bool] | None,
        max_decisions: int | None,
    ) -> RunResult:
        client.on_ui_events = self.callbacks.on_ui_events
        client_attached = False
        try:
            if client.identity["launchMode"] != self.launch_mode:
                raise ProtocolError(
                    {
                        "message": "Unexpected launch mode",
                        "actual": client.identity,
                    }
                )
            if (
                self.config.enable_spire_bridge
                and "spire_bridge" not in client.identity.get("capabilities", ())
            ):
                raise ProtocolError(
                    {
                        "code": "ERR_SPIRE_INCOMPATIBLE",
                        "message": "Host lacks spire_bridge capability",
                    }
                )
            client.verify_user_data(sandbox.data_dir / "SlayTheSpire2")
            hashes = template_hashes(sandbox.template_path)
            if self.launch_mode == "rpc":
                fields = self.config.start_fields()
                if self.persistent_host is not None:
                    fields.update(
                        sessionMode="replay" if self.replay else "live",
                        allowHumanTakeover=self.allow_human_takeover,
                    )
                client.start(
                    timeout=self.boundary_timeout,
                    on_poll=self._check_abort,
                    **fields,
                )
            observation = self._wait_for_decision_ready(
                client,
                include_audit=True,
                timeout=self.boundary_timeout,
                on_poll=self._check_abort,
            )
            if self.callbacks.on_client_changed and observation["terminal"] is None:
                client_attached = True
                self.callbacks.on_client_changed(client)
            if not self.headless and "hud_push" in client.identity.get(
                "capabilities", ()
            ):
                config = observation.get("effectiveConfig") or {}
                self._hud = NativeHud(
                    client,
                    {
                        "agent": type(self.agent).__name__,
                        "model": getattr(self.agent, "model", None),
                        "isLlm": isinstance(self.agent, LLMAgent),
                        "character": config.get("character", self.config.character),
                        "seed": self.config.seed,
                        "ascension": self.config.ascension,
                        **self._hud_meta,
                    },
                    self._hud_leaderboard,
                    self._hud_win_rates,
                )
                self._hud.companion = self.companion
            if observation.get("effectiveConfig") is None:
                raise ProtocolError(
                    {
                        "code": "ERR_RUN_LOST",
                        "message": observation.get("runLoss"),
                    }
                )
            with TraceRecorder(
                observation["runId"],
                self.trace_dir,
                on_event=self.timeline.trace_event,
            ) as trace:
                mod = (
                    self.profile.binary.parent
                    / "mods"
                    / "ninefold.sim"
                    / "ninefold.sim.dll"
                )
                trace.write(
                    "trace_header",
                    schema_version=SCHEMA_VERSION,
                    run_id=observation["runId"],
                    effective_config=observation["effectiveConfig"],
                    platform=client.identity["platform"],
                    template_hashes=hashes,
                    mod_version=client.identity["version"],
                    fast_mode=observation["effectiveConfig"]["fastMode"],
                    binary_hash=file_hash(self.profile.binary),
                    **pack_fingerprint(self.profile),
                    mod_hash=file_hash(mod) if mod.is_file() else None,
                    **(
                        {"algorithm": self._algorithm_meta}
                        if self._algorithm_meta
                        else {}
                    ),
                )
                if self.callbacks.on_run_meta:
                    self.callbacks.on_run_meta(
                        {
                            "engine_run_id": observation["runId"],
                            "pid": client.ready.pid,
                            "sandbox_path": str(sandbox.path),
                            "trace_path": str(trace.path),
                            "effective_config": observation["effectiveConfig"],
                            "controlMode": observation.get("controlMode", "ai"),
                            "ownershipEpoch": observation.get("ownershipEpoch", 0),
                            "allowHumanTakeover": observation.get(
                                "allowHumanTakeover", False
                            ),
                        }
                    )
                return self._drive(
                    client,
                    sandbox.path,
                    trace,
                    observation,
                    stop_at,
                    max_decisions,
                )
        finally:
            if self.companion:
                self.companion.close()
            if client_attached:
                self.callbacks.on_client_changed(None)
            client.on_ui_events = None
            self._spire_frame = None

    def _drive(
        self,
        client: Protocol04Client,
        sandbox_path: Path,
        trace: TraceRecorder,
        observation: dict,
        stop_at: Callable[[dict], bool] | None,
        max_decisions: int | None,
    ) -> RunResult:
        action_seq, speed = 0, 1.0
        stale_retries = 0
        pending_parent_action_seqs = []
        pending_spire = []
        settle_spire = getattr(self.agent, "settle_spire", None)
        execution_status = "completed"
        try:
            self._publish_observation(observation)
            self._push(observation, speed, force=True)

            def during_settlement():
                self._check_abort()
                if self._hud and self._hud.push_due:
                    with suppress(TimeoutError):
                        self._poll_controls(client)
                    self._push(observation, speed)

            def wait_for_successor():
                return self._wait_for_decision_ready(
                    client,
                    include_audit=True,
                    timeout=self.boundary_timeout,
                    after_decision_seq=seq,
                    on_poll=during_settlement,
                    allow_external_control=self._hud is not None,
                )

            def settle_parent(parent_action_seq):
                parent = client.wait_for_settlement(
                    parent_action_seq,
                    timeout=self.boundary_timeout,
                    final=True,
                    on_poll=during_settlement,
                )
                return {
                    "action_seq": parent_action_seq,
                    "status": parent["status"],
                    "error": parent.get("error"),
                    "lifecycle_reason": parent.get("lifecycleReason"),
                }

            cached = None

            def prepare(current, current_speed):
                nonlocal cached
                if cached is not None and cached.window == decision_window(current):
                    return cached, current, current_speed
                cached, current, current_speed = self._prepare_decision(
                    client, current, current_speed, action_seq
                )
                return cached, current, current_speed

            def finishing(current):
                return (
                    self.replay is not None
                    and self.replay.exhausted
                    or max_decisions is not None
                    and action_seq >= max_decisions
                    or stop_at is not None
                    and stop_at(public_view(current))
                )

            while (
                observation["terminal"] is None
                and observation["hostPhase"] != "run_lost"
            ):
                prepared, observation, speed = self._decision_at_boundary(
                    client, observation, speed, prepare, finishing=finishing
                )
                if (
                    observation["terminal"] is not None
                    or observation["hostPhase"] == "run_lost"
                ):
                    break
                if prepared is None:
                    if self.replay and self.replay.exhausted:
                        if self.replay.terminal["outcome"] != "abandoned":
                            self.replay.verify_before(observation, digest(observation))
                        execution_status = self.replay.terminal["execution_status"]
                    else:
                        execution_status = "stopped"
                    observation = self._abandon(client)
                    break
                seq = observation["decisionSeq"]
                decision = prepared.decision
                payload, chosen = prepared.payload, prepared.chosen
                top_candidates, latency_ms = (
                    prepared.top_candidates,
                    prepared.latency_ms,
                )
                handles, scope = candidates(observation)
                try:
                    # The current action owns its submit slot after the boundary claim.
                    # An abort during the exchange is applied while settling the action.
                    with cancelable_requests(None):
                        client.submit(observation, action_seq + 1, **payload)
                except ProtocolError as error:
                    with self._control:
                        if (
                            self._claimed_step
                            and self._control_revision == self._claim_revision
                            and self._paused
                            and decision_window(observation) == prepared.window
                        ):
                            self._step_budget = 1
                            self._step_window = prepared.window
                        self._claimed_step = False
                        self._claim_active = False
                    stale = error.code == "ERR_STALE_OBSERVATION"
                    if stale and self.replay:
                        raise DriftError(seq, {"submit": error.reply}) from error
                    if stale or error.code in {"ERR_CONTROL_OWNERSHIP", "ERR_RUN_LOST"}:
                        current = self._observe(client, include_audit=True)
                        if (
                            current["hostPhase"] == "run_lost"
                            or (stale and stale_retries < STALE_SUBMIT_RETRY_LIMIT)
                            or (
                                not stale
                                and self._hud
                                and current.get("ownershipEpoch")
                                != observation.get("ownershipEpoch")
                            )
                        ):
                            stale_retries += int(stale)
                            observation = current
                            self._publish_observation(observation)
                            continue
                    if self.replay:
                        raise DriftError(seq, {"submit": error.reply}) from error
                    raise
                with self._control:
                    # Keep the claim active until the next ready window so a
                    # step during settlement belongs to that next window.
                    self._claimed_step = False
                cached = None
                stale_retries = 0
                action_seq += 1
                trace.write(
                    "decision",
                    decision_seq=seq,
                    observation_version=observation["observationVersion"],
                    action_seq=action_seq,
                    awaiting=observation["awaiting"],
                    candidate_handles=handles,
                    selection_scope_summary=scope,
                    canonical_pre_hash=digest(observation),
                    chosen_action=chosen,
                    thinking=decision.thinking,
                    summary=decision.summary,
                    **(
                        {"decision_summary": decision.decision_summary}
                        if decision.decision_summary
                        else {}
                    ),
                    **({"top_candidates": top_candidates} if top_candidates else {}),
                    latency_ms=latency_ms,
                    tokens=decision.tokens,
                    fallback_used=decision.fallback_used,
                    floor=observation.get("totalFloor"),
                    room_type=observation.get("roomType"),
                )
                if self.callbacks.on_thinking and (
                    decision.thinking or decision.summary
                ):
                    self.callbacks.on_thinking(
                        {
                            "decision_seq": seq,
                            "delta": decision.thinking,
                            "summary": decision.summary,
                        }
                    )
                call = {
                    "decision_seq": seq,
                    "action_seq": action_seq,
                    "latency_ms": latency_ms,
                    "tokens": decision.tokens,
                    "fallback_used": decision.fallback_used,
                    "action": chosen,
                    "decision_summary": decision.decision_summary or decision.summary,
                    "top_candidates": top_candidates,
                    "is_llm": self._algorithm_meta.get("is_llm", False),
                    "action_label": describe_action(chosen, observation)[:140],
                    "status": "fallback" if decision.fallback_used else "ok",
                }
                if self._hud:
                    self._hud.record_decision(
                        {**call, "status": "submitted"},
                        observation,
                        thinking=decision.thinking,
                        thinking_source=(getattr(decision, "metadata", None) or {}).get(
                            "thinking_source"
                        ),
                    )
                    self._push(observation, speed, force=True)
                if self.callbacks.on_call_log:
                    self.callbacks.on_call_log(call)

                settled = client.wait_for_settlement(
                    action_seq, timeout=self.boundary_timeout, on_poll=during_settlement
                )
                status = settled["status"]
                failed = status in {"failed", "rejected"}
                submitted_epoch = observation.get("ownershipEpoch")
                if self._hud:
                    self._hud.settle_call(action_seq, status)
                if status == "selection_opened":
                    if action_seq not in pending_parent_action_seqs:
                        pending_parent_action_seqs.append(action_seq)
                observation = (
                    self._observe(client, include_audit=True)
                    if failed
                    else wait_for_successor()
                )
                post_hash = digest(observation)
                if failed or observation["terminal"] is not None:
                    speed = client.info()["timeScale"]
                failure_fields = {}
                if failed:
                    failure_fields["error"] = settled.get("error")
                    if settled.get("lifecycleReason"):
                        failure_fields["lifecycle_reason"] = settled["lifecycleReason"]
                        failure_fields["run_loss"] = observation.get("runLoss")
                exposed_parents = set(
                    observation.get("pendingParentActionSeqs")
                    or (
                        [observation["pendingParentActionSeq"]]
                        if observation.get("pendingParentActionSeq") is not None
                        else []
                    )
                )
                parent_settlements = []
                while (
                    pending_parent_action_seqs
                    and pending_parent_action_seqs[-1] not in exposed_parents
                    and pending_parent_action_seqs[-1] != action_seq
                ):
                    parent_action_seq = pending_parent_action_seqs.pop()
                    parent_settlements.append(settle_parent(parent_action_seq))
                parent_settlement = (
                    parent_settlements[0] if len(parent_settlements) == 1 else None
                )
                if parent_settlement:
                    if self._hud:
                        self._hud.settle_call(
                            parent_settlement["action_seq"], parent_settlement["status"]
                        )
                elif self._hud:
                    for record in parent_settlements:
                        self._hud.settle_call(record["action_seq"], record["status"])
                trace.write(
                    "settlement",
                    action_seq=action_seq,
                    status=status,
                    canonical_post_hash=post_hash,
                    rng_counters={
                        item["name"]: item["counter"]
                        for item in observation["audit"]["rng"]
                    },
                    time_scale=speed,
                    **failure_fields,
                    **(
                        {"parent_settlement": parent_settlement}
                        if parent_settlement
                        else {}
                    ),
                    **(
                        {"parent_settlements": parent_settlements}
                        if len(parent_settlements) > 1
                        else {}
                    ),
                )
                if self.replay and not failed and not observation.get("runLoss"):
                    self.replay.verify_after(
                        seq,
                        status,
                        post_hash,
                        parent_settlement,
                        parent_settlements if len(parent_settlements) > 1 else None,
                    )
                failed_parents = [
                    record
                    for record in parent_settlements
                    if record["status"] in {"failed", "rejected"}
                ]
                if failed_parents:
                    failed_parent = failed_parents[0]
                    if not observation.get("runLoss"):
                        if self.replay:
                            raise DriftError(
                                seq, {"parent_settlements": failed_parents}
                            )
                        raise ProtocolError(
                            {
                                "code": "ERR_PARENT_ACTION_FAILED",
                                "message": failed_parent["error"]
                                or "Parent action failed",
                            }
                        )
                if failed:
                    if self._hud:
                        self._push(observation, speed, force=True)
                    if settled.get("lifecycleReason"):
                        self._publish_observation(observation)
                        break
                    if self.replay:
                        raise DriftError(seq, {"settlement": settled})
                    raise ProtocolError(settled)
                if observation.get("runLoss"):
                    self._publish_observation(observation)
                    break
                if settle_spire and not settled.get("lifecycleReason"):
                    if submitted_epoch != observation.get("ownershipEpoch"):
                        pending_spire.clear()
                    else:
                        pending_spire.append(
                            (action_seq, decision, status, submitted_epoch)
                        )
                        if not pending_parent_action_seqs:
                            settled_by_seq = {
                                record["action_seq"]: record
                                for record in parent_settlements
                            }
                            for number, candidate, outcome, epoch in pending_spire:
                                parent_record = settled_by_seq.get(number)
                                settle_spire(
                                    number,
                                    candidate,
                                    parent_record["status"]
                                    if parent_record
                                    else outcome,
                                    parent_record["lifecycle_reason"]
                                    if parent_record
                                    else settled.get("lifecycleReason"),
                                )
                            pending_spire.clear()
                if self.callbacks.on_decision_committed:
                    self.callbacks.on_decision_committed(
                        {
                            "decision_seq": seq,
                            "action_seq": action_seq,
                            "status": status,
                            "action": chosen,
                            "summary": decision.summary,
                        }
                    )
                self._publish_observation(observation)
                self._push(observation, speed)
            run_loss = observation.get("runLoss")
            snapshot = observation.get("terminal") or {}
            if (
                self.companion
                and self._hud
                and snapshot.get("outcome") in {"victory", "defeat"}
            ):
                victory = snapshot["outcome"] == "victory"
                finale = LLMDecision(
                    speech="赢啦，这一局拿下了！"
                    if victory
                    else "这次倒下了，下次再来！",
                    emotion="happy" if victory else "sad",
                )
                gen = self.companion.commit(
                    finale,
                    observation,
                    present=lambda: self._push(observation, speed, force=True),
                )
                deadline = time.monotonic() + 10
                while gen is not None and self.companion.waiting(gen, deadline):
                    self._poll_controls(client)
                    self._push(observation, speed)
                    with self._control:
                        self._control.wait(0.05)
            terminal = {key: snapshot.get(key) for key in TERMINAL_FIELDS}
            terminal.update(
                execution_status="failed" if run_loss else execution_status,
                canonical_hash=digest(observation),
            )
            if run_loss:
                terminal.update(
                    run_loss=run_loss, error=f"Run lost: {run_loss['reason']}"
                )
            if self._hud and self._hud.segments:
                self._hud.close_segment(observation)
                terminal.update(self._hud.audit())
            terminal_parent_settlements = [
                settle_parent(parent_action_seq)
                for parent_action_seq in reversed(pending_parent_action_seqs)
            ]
            if len(terminal_parent_settlements) == 1:
                terminal["parent_settlement"] = terminal_parent_settlements[0]
            elif terminal_parent_settlements:
                terminal["parent_settlements"] = terminal_parent_settlements
            if settle_spire and pending_spire:
                settled_by_seq = {
                    record["action_seq"]: record
                    for record in terminal_parent_settlements
                }
                for number, candidate, outcome, epoch in pending_spire:
                    parent_record = settled_by_seq.get(number)
                    settle_spire(
                        number,
                        candidate,
                        parent_record["status"] if parent_record else outcome,
                        parent_record["lifecycle_reason"] if parent_record else None,
                    )
                pending_spire.clear()
            if self.replay and not run_loss and execution_status != "aborted":
                self.replay.verify_terminal(terminal)
        except InterruptedError:
            if not self._aborted:
                raise
            if not self.headless:
                with cancelable_requests(None), suppress(OSError, ProtocolError):
                    observation = self._abandon(client, timeout=0.5)
            snapshot = observation.get("terminal") or {}
            terminal = {
                **{key: snapshot.get(key) for key in TERMINAL_FIELDS},
                "outcome": snapshot.get("outcome") or "abandoned",
                "execution_status": "aborted",
                "canonical_hash": digest(observation),
            }
            if self._hud and self._hud.segments:
                self._hud.close_segment(observation)
                terminal.update(self._hud.audit())
        except BaseException as error:
            if self._hud and isinstance(error, DriftError):
                self._hud.drift = str(error)
                self._push(observation, speed, force=True)
            snapshot = observation.get("terminal") or {}
            trace.write(
                "terminal",
                **{key: snapshot.get(key) for key in TERMINAL_FIELDS},
                execution_status=self._error_status(error),
                error_type=type(error).__name__,
                **(self._hud.audit() if self._hud and self._hud.segments else {}),
            )
            raise
        trace.write("terminal", **terminal)
        if (
            self.hold_on_end
            and observation["hostPhase"] == "ended"
            and terminal["execution_status"] == "completed"
            and terminal["outcome"] in {"victory", "defeat"}
        ):
            self._held_terminal = observation, speed
        elif self._hud:
            self._push(observation, speed, force=True)
        return RunResult(client.ready, sandbox_path, trace.path, terminal, action_seq)

    def _abandon(
        self, client: Protocol04Client, *, timeout: float | None = None
    ) -> dict:
        try:
            client.run_abandon(timeout=timeout)
        except ProtocolError:
            observation = self._observe(client, include_audit=True, timeout=timeout)
            if observation.get("hostPhase") != "run_lost":
                raise
        else:
            observation = self._observe(client, include_audit=True, timeout=timeout)
        if (
            observation.get("terminal") is None
            and observation.get("hostPhase") != "run_lost"
        ):
            raise ProtocolError(
                {"message": "Engine did not latch an abandonment snapshot"}
            )
        self._publish_observation(observation)
        return observation
