import logging
import time
from collections.abc import Callable
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from threading import Event, Lock
from typing import Any

from .agents import Agent, public_view
from .agents.extensions import PrivateFeatureProvider, RunEventSubscriber
from .agents.replay import ReplayAgent, is_legal
from .native_hud import HUDPublisher, IDENTITY_FIELDS
from .rpc import HostConfig, launch
from .rpc.client import RPCClient, RPCError
from .trace import TRACE_VERSION, ReplayDrift, TraceWriter, checkpoint

logger = logging.getLogger(__name__)

PACING = {"slow": 1.4, "human": 0.75, "brisk": 0.25, "instant": 0.0}


class RunCancelled(RuntimeError):
    pass


class RunOrchestrator:
    def __init__(
        self, host_config: HostConfig = HostConfig(), *, pace: str = "instant",
        on_event: Callable[[dict[str, Any]], None] | None = None,
        decision_timeout: float = 30, headless: bool | None = None,
        subscribers: tuple[RunEventSubscriber, ...] = (),
        hud: HUDPublisher | None = None, cancel: Event | None = None,
        run_timeout: float | None = None,
    ):
        if not isinstance(pace, str) or pace not in PACING:
            raise ValueError(f"unknown pace {pace!r}")
        self.headless = host_config.headless if headless is None else headless
        self.host_config = replace(host_config, headless=self.headless)
        self.pace = pace
        self.on_event = on_event
        self.subscribers = tuple(subscribers)
        self.timeout = decision_timeout
        self.hud = hud or HUDPublisher(native=not self.headless)
        self.cancel = cancel
        self.run_timeout = run_timeout
        self._deadline = None
        self._commands: list[tuple[str, Any]] = []
        self._speed = None
        self._lock = Lock()
        self._paused = False
        self._step = False
        self._abandon = False
        self._ack = 0

    def pause(self) -> None:
        with self._lock:
            self._paused, self._step = True, False

    def resume(self) -> None:
        with self._lock:
            self._paused, self._step = False, False

    def step(self) -> None:
        with self._lock:
            self._paused, self._step = True, True

    def abandon(self) -> None:
        with self._lock:
            self._abandon = True

    def set_pace(self, pace: str) -> None:
        if not isinstance(pace, str) or pace not in PACING:
            raise ValueError(f"unknown pace {pace!r}")
        with self._lock:
            self.pace = pace

    def control(self, command: str, value: Any = None) -> None:
        if command == "resume":
            self.resume()
        elif command == "pause":
            self.pause()
        elif command == "step":
            self.step()
        elif command in {"abort", "abandon"}:
            self.abandon()
        elif command == "set_pacing":
            self.set_pace(value)
        elif command == "set_speed" and (value is None or type(value) is int and value in (1, 2, 4)):
            with self._lock:
                self._commands.append((command, value))
        elif command in {"takeover", "handback", "takeover_toggle"}:
            with self._lock:
                self._commands.append((command, value))
        else:
            raise ValueError(f"invalid control command or value: {command}")

    def _check_running(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise RunCancelled("run cancelled")
        if self._deadline is not None and time.monotonic() >= self._deadline:
            raise TimeoutError("run exceeded its time limit")

    def _emit(self, event: str, **values: Any) -> None:
        if self.on_event:
            self.on_event(deepcopy({"event": event, **values}))
        for subscriber in self.subscribers:
            payload = {"event": event, **values}
            # The existing callback retains its run configuration payload.
            payload.pop("seed", None)
            try:
                subscriber.on_event(deepcopy(payload))
            except Exception:
                logger.exception("Run event subscriber failed on %s", event)

    def _observe(self, rpc: RPCClient, *, controls_only: bool = False) -> dict[str, Any]:
        self._check_running()
        obs = rpc.call("observe", ackHudSeq=self._ack, controlOnly=controls_only)
        for event in obs["hudControlEvents"]:
            command = event["command"]
            if command == "pause_toggle":
                self.control("resume" if self._paused else "pause")
            elif command == "pace_next" or command == "set_pacing" and "value" not in event:
                names = tuple(PACING)
                self.set_pace(names[(names.index(self.pace) + 1) % len(names)])
            else:
                self.control(command, event.get("value"))
            self._ack = event["seq"]
        with self._lock:
            commands, self._commands = self._commands, []
        changed = False
        for command, value in commands:
            if command == "set_speed":
                self._speed = value or {1: 2, 2: 4, 4: 1}[self._speed or self._active_speed]
            elif obs["allowHumanTakeover"] and obs["hostPhase"] == "in_run" and not obs.get("outcome"):
                enabled = command == "takeover" or (
                    command == "takeover_toggle" and obs["controlMode"] in {"ai", "exiting"}
                )
                result = rpc.call("takeover.set", enabled=enabled)
                changed |= result["controlMode"] != obs["controlMode"]
                obs["controlMode"] = result["controlMode"]
        if changed:
            obs = rpc.call("observe", ackHudSeq=self._ack, controlOnly=controls_only)
        if self._speed is not None and obs["canAct"]:
            rpc.call("speed.set", speed=self._speed)
            self._active_speed, self._speed = self._speed, None
        if obs["hostPhase"] == "faulted":
            raise RuntimeError(f"native host faulted\n{obs.get('fault')}")
        return obs

    def _boundary(self, rpc: RPCClient) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        while True:
            controls = self._observe(rpc, controls_only=True)
            if controls["canAct"] or controls.get("outcome"):
                obs = self._observe(rpc)
                if obs["audit"] and (obs["canAct"] or obs.get("outcome")):
                    return obs
            if controls["controlMode"] == "human_takeover":
                if self._abandon:
                    rpc.call("run.abandon")
                deadline = time.monotonic() + self.timeout
            elif time.monotonic() >= deadline:
                raise TimeoutError(f"host did not reach a decision boundary: {controls}")
            time.sleep(0.015)

    def _settlement(self, rpc: RPCClient, seq: int) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            controls = self._observe(rpc, controls_only=True)
            result = controls["lastActionResult"]
            if result and result["actionSeq"] == seq and result["status"] == "committed":
                return rpc.call("observe", settlementActionSeq=seq)
            time.sleep(0.015)
        raise TimeoutError(f"native settlement did not arrive for action {seq}")

    def _prepared(self, rpc: RPCClient, obs: dict[str, Any]) -> str:
        started = time.monotonic()
        while True:
            current = self._observe(rpc, controls_only=True)
            if self._abandon:
                return "abandon"
            if not current["canAct"] or any(current[key] != obs[key] for key in IDENTITY_FIELDS):
                return "stale"
            with self._lock:
                elapsed = time.monotonic() - started
                delay = 0 if self.headless else PACING[self.pace]
                if self._step or (not self._paused and elapsed >= delay):
                    return "submit"
            time.sleep(0.02)

    def run(
        self, agent: Agent, *, seed: str, deck: str = "b_red", stake: int = 1,
        challenge: str | None = None, allow_human_takeover: bool = False,
        trace_path: Path | None = None, speed: int = 1, max_actions: int | None = None,
        private_feature_provider: PrivateFeatureProvider | None = None,
    ) -> dict[str, Any]:
        if speed not in (1, 2, 4) or max_actions is not None and max_actions < 0:
            raise ValueError("invalid run speed or action limit")
        config = {"deck": deck, "stake": stake, "speed": speed}
        if challenge is not None:
            config["challenge"] = challenge
        self._deadline = time.monotonic() + self.run_timeout if self.run_timeout is not None else None
        self._active_speed, self._ack = speed, 0
        self._check_running()
        agent.configure_run(seed, dict(config))
        replay = agent if isinstance(agent, ReplayAgent) else None
        with launch(self.host_config, check_running=self._check_running) as host:
            rpc = host.client
            deadline = time.monotonic() + self.timeout
            while (info := rpc.call("info"))["hostPhase"] != "menu":
                self._check_running()
                if time.monotonic() >= deadline:
                    raise TimeoutError("native host did not reach the main menu")
                time.sleep(0.025)
            runtime = {
                "runtime": str(self.host_config.runtime),
                "protocol": host.ready["protocolVersion"],
                "jit": info["jitVersion"],
                "prng_probe": info["prngProbe"],
                "love": info["loveVersion"],
                "game": info["gameVersion"],
            }
            if replay:
                replay.validate_runtime(runtime)
            with TraceWriter(trace_path) if trace_path else nullcontext() as trace:
                if trace:
                    trace.write("trace_header", trace_version=TRACE_VERSION,
                                run={"seed": seed, **config}, runtime=runtime)
                native_config = {key: value for key, value in config.items() if key != "speed"}
                started = rpc.call("start_run", seed=seed, allowHumanTakeover=allow_human_takeover,
                                   **native_config)
                self._emit("run_start", run_id=started["runId"], seed=seed, config=dict(config))
                obs = self._boundary(rpc)
                if obs["canAct"] and speed != 1 and self._active_speed == speed:
                    rpc.call("speed.set", speed=speed)
                index = 0
                while not obs.get("outcome"):
                    if (self._abandon or replay and replay.should_abandon
                            or max_actions is not None and index >= max_actions):
                        rpc.call("run.abandon")
                        obs = self._boundary(rpc)
                        break
                    if replay:
                        replay.validate_pre(obs)
                    if private_feature_provider is not None:
                        agent.private_features(private_feature_provider.features_for(public_view(obs)))
                    decision = agent.decide(public_view(obs))
                    action = decision.action
                    if not is_legal(action, obs):
                        raise ValueError(f"agent proposed an illegal action: {action!r}")
                    self.hud.publish(rpc, obs, seed, decision)
                    prepared = self._prepared(rpc, obs)
                    if prepared == "abandon":
                        self._abandon = True
                        continue
                    if prepared == "stale":
                        self.hud.publish(rpc, obs, seed)
                        obs = self._boundary(rpc)
                        continue
                    try:
                        with self._lock:
                            if self._abandon or self._paused and not self._step:
                                continue
                            accepted = rpc.call(
                                "submit", **{key: obs[key] for key in IDENTITY_FIELDS},
                                actionSeq=index + 1, action=action,
                            )
                            self._step = False
                    except RPCError as exc:
                        if str(exc).startswith(("stale ", "decision is not writable")):
                            obs = self._boundary(rpc)
                            continue
                        if replay:
                            raise ReplayDrift(f"decision {index + 1} native validation: {exc}") from exc
                        raise
                    self.hud.publish(rpc, obs, seed)
                    index += 1
                    if accepted["status"] == "faulted":
                        raise RuntimeError(accepted["error"])
                    before = checkpoint(obs)
                    if trace:
                        trace.write("decision", index=index, phase=obs["phase"], action=action,
                                    canonical_pre_hash=before["canonical_hash"], checkpoint=before)
                    after = self._settlement(rpc, index)
                    if replay:
                        replay.validate_post(after)
                    post = checkpoint(after)
                    if trace:
                        trace.write("settlement", index=index,
                                    canonical_post_hash=post["canonical_hash"], checkpoint=post)
                    public = public_view(after)
                    agent.on_committed(decision, public)
                    self._emit("decision_committed", index=index, action=dict(action),
                               observation=public_view(after))
                    if after["phase"] in {"ROUND_EVAL", "WIN_OVERLAY"} and (
                        obs["roundInfo"]["chips"] < obs["roundInfo"]["blindChips"]
                        or action["kind"] == "play_hand"
                    ) and obs["phase"] == "SELECTING_HAND":
                        self._emit("blind_cleared", observation=public_view(after))
                    if action["kind"] == "play_hand":
                        gained = after["roundInfo"]["chips"] - obs["roundInfo"]["chips"]
                        if gained >= max(1, obs["roundInfo"]["blindChips"]):
                            self._emit("big_hand", chips=gained, observation=public_view(after))
                    obs = after if after["canAct"] or after.get("outcome") else self._boundary(rpc)
                if replay:
                    replay.validate_terminal(obs)
                if trace:
                    trace.write("terminal", outcome=obs["outcome"], checkpoint=checkpoint(obs))
                self.hud.publish(rpc, obs, seed)
                terminal = public_view(obs)
                self._emit("run_finished", observation=public_view(obs))
                return terminal
