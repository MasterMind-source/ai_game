"""Live game session orchestration with strict perspective authorization, event projection,
preset merging, background task tracking, and stale session cleanup."""

from __future__ import annotations

import asyncio
import json
import random
import time
import uuid
import weakref
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from fastapi import WebSocket

from majiang.analytics.recorder import ReplayRecorder
from majiang.api.schemas import CreateSessionRequest, SeatSpecSchema
from majiang.cheat.advisor import DecisionAdvisor
from majiang.cheat.vision import CheatPermissions, CheatVisionService
from majiang.core.engine import GameEngine
from majiang.core.events import GameEvent
from majiang.core.hand_eval import find_waiting_tiles
from majiang.core.pace import PaceController
from majiang.core.settlement import RoundSettlement
from majiang.core.state import TableState
from majiang.core.tiles import STANDARD_TILE_TYPES, SUITED_TILE_TYPES, tile_display_zh
from majiang.core.types import Action, ActionType, ControllerKind, PlayerObservation
from majiang.players.base import PlayerController, SeatConfig
from majiang.players.human import HumanController
from majiang.players.realtime_llm import (
    ChatPolicy,
    LLMProfile,
    MockLLMClient,
    RealtimeLLMController,
    load_ai_defaults,
    load_ai_presets,
    load_llm_profiles,
    resolve_seat_utterances,
)
from majiang.players.scripted import default_strategy_registry
from majiang.rules.assembler import RuleAssembler


@dataclass
class AdvisorStats:
    """Telemetry metrics for the human AI Advisor across a session."""

    calls: int = 0
    llm_calls: int = 0
    fallbacks: int = 0
    cancelled: int = 0
    total_latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def avg_latency_ms(self) -> float:
        return round(self.total_latency_ms / self.calls, 2) if self.calls else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "llm_calls": self.llm_calls,
            "fallbacks": self.fallbacks,
            "cancelled": self.cancelled,
            "avg_latency_ms": self.avg_latency_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


def _serialize_action(index: int, action: Action) -> dict[str, Any]:
    return {
        "index": index,
        "seat": action.seat,
        "action_type": action.action_type.value,
        "tiles": list(action.tiles),
        "target_seat": action.target_seat,
        "metadata": dict(action.metadata),
    }


def _build_default_mock_client(seat_name: str, utterances: list[str]) -> MockLLMClient:
    """Offline mock LLM client reading externalized speech bank / custom seat utterances only."""
    lines = list(utterances)
    state_counter = {"n": 0}

    def _handler(_sys: str, user_prompt: str) -> dict[str, Any]:
        state_counter["n"] += 1
        json_start = user_prompt.find("{")
        payload = json.loads(user_prompt[json_start:])
        legal_strs: list[str] = payload.get("legal_actions", [])

        chosen = 0
        reason = "常规出牌"
        for i, line in enumerate(legal_strs):
            if "[HU]" in line:
                chosen, reason = i, "胡牌"
                break
            if "[GANG_" in line:
                chosen, reason = i, "开杠"
            elif "[PENG]" in line and chosen == 0:
                chosen, reason = i, "碰牌"

        utterance = None
        if payload.get("chat_allowed") and lines:
            utterance = lines[(state_counter["n"] - 1) % len(lines)]

        return {
            "action_index": chosen,
            "reasoning_summary": f"[{seat_name}] {reason}",
            "utterance": utterance,
        }

    return MockLLMClient(handler=_handler, simulated_delay_s=0.05)


class GameSession:
    """Manages one live Mahjong session with strict fair projection and tracked async lifecycle."""

    def __init__(
        self,
        session_id: str,
        req: CreateSessionRequest,
        assembler: RuleAssembler,
        replays_dir: Path,
    ) -> None:
        self.session_id = session_id
        self.req = req
        self.created_at = time.monotonic()
        self.last_activity_at = self.created_at

        self.rule_set = assembler.assemble_by_id(
            req.rule_id, overrides=req.rule_overrides or None
        )
        self.seed = req.seed if req.seed is not None else random.randint(1, 999_999)
        self.pace = PaceController(
            mode=req.pace_mode,
            delay_seconds=req.delay_seconds,
            paused=req.start_paused,
        )
        self.seat_specs: dict[int, SeatSpecSchema] = {s.seat: s for s in req.seats}

        # Resolve seats (merging external preset_id -> defaults) BEFORE determining human_seat
        self._resolved_configs: dict[int, SeatConfig] = self._resolve_all_seat_configs()
        human_seats = [
            s for s, cfg in self._resolved_configs.items() if cfg.kind == ControllerKind.HUMAN
        ]
        if len(human_seats) > 1:
            raise ValueError(f"At most 1 human seat is allowed (got seats {human_seats}).")
        self.human_seat: int | None = human_seats[0] if human_seats else None

        self.allow_cheats: bool = bool(req.allow_cheats and self.human_seat is not None)
        adv_cfg = req.advisor_config if (self.allow_cheats and isinstance(req.advisor_config, dict)) else {}
        self.cheat_permissions = CheatPermissions(
            enabled=self.allow_cheats,
            peek_opponent_hands=False,
            peek_seats=[s for s in range(4) if s != self.human_seat],
            peek_wall_count=0,
            decision_advisor=bool(adv_cfg.get("decision_advisor", False)),
            advisor_omniscient=bool(adv_cfg.get("advisor_omniscient", False)),
            advisor_engine=str(adv_cfg.get("advisor_engine") or "local_algo"),
            advisor_profile=adv_cfg.get("advisor_profile"),
            advisor_prompt_mode=str(adv_cfg.get("advisor_prompt_mode") or "none"),
            advisor_preset_id=adv_cfg.get("advisor_preset_id"),
            advisor_prompt_override=adv_cfg.get("advisor_prompt_override"),
            advisor_trigger_mode=str(adv_cfg.get("advisor_trigger_mode") or "on_demand"),
            deal_in_warning=bool(adv_cfg.get("deal_in_warning", False)),
            advisor_strategy_id=adv_cfg.get("advisor_strategy_id") or ("sichuan_v1:claude_sonnet_5_5" if "sichuan_v1:claude_sonnet_5_5" in default_strategy_registry.list_strategies() else "greedy_shanten"),
        )
        self.cheat_vision = CheatVisionService(self.cheat_permissions)
        self.advisor = DecisionAdvisor()
        self.latest_advice: dict[str, Any] | None = None
        self.advisor_thinking: bool = False
        self._advisor_req_seq: int = 0
        self.advisor_stats = AdvisorStats()
        self.cheat_used: bool = bool(self.cheat_permissions.any_active())

        self.controllers: dict[int, PlayerController] = self._build_controllers()

        self.replay_path: Path | None = None
        self.recorder: ReplayRecorder | None = None
        if req.save_replay:
            self.replay_path = replays_dir / f"session_{session_id}.jsonl"
            self.recorder = ReplayRecorder(self.replay_path)
            self.recorder.write_header(
                {
                    "session_id": session_id,
                    "rule_id": self.rule_set.rule_id,
                    "display_name": self.rule_set.display_name,
                    "rule_options": self.rule_set.options,
                    "seed": self.seed,
                    "dealer_seat": req.dealer_seat,
                    "allow_cheats": self.allow_cheats,
                    "human_seat": self.human_seat,
                    "seats": [
                        {
                            "seat": cfg.seat,
                            "name": cfg.name,
                            "kind": cfg.kind.value,
                            "preset_id": cfg.preset_id,
                            "strategy_id": cfg.strategy_id,
                            "llm_profile": cfg.llm_profile,
                            "prompt_mode": cfg.prompt_mode,
                            "decision_preset_id": cfg.decision_preset_id,
                            "context_mode": cfg.context_mode,
                            "chat_enabled": cfg.chat_enabled,
                            "ignore_table_chat": cfg.ignore_table_chat,
                            "persona_id": cfg.persona_id,
                            "speech_bank_id": cfg.speech_bank_id,
                        }
                        for cfg in self._resolved_configs.values()
                    ],
                }
            )

        self.engine = GameEngine(
            rule_set=self.rule_set,
            controllers=self.controllers,
            pace=self.pace,
            event_listeners=[self._on_engine_event],
        )
        self.status: str = "created"
        self.error_message: str | None = None
        self.settlement: RoundSettlement | None = None
        self.latest_review: dict[str, Any] | None = None
        self.recent_events: list[dict[str, Any]] = []
        self._subscribers: dict[WebSocket, str] = {}
        self._task: asyncio.Task[None] | None = None
        self._broadcast_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._broadcaster_task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._advice_task: asyncio.Task[Any] | None = None

    def _touch(self) -> None:
        self.last_activity_at = time.monotonic()

    def _track_task(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task

    def default_perspective(self) -> str:
        if self.human_seat is not None:
            return f"seat_{self.human_seat}"
        return "god"

    def resolve_authorized_perspective(
        self, requested: str | None, *, audit_cheat: bool = True
    ) -> str:
        """Single authoritative perspective gate for both REST and WebSocket endpoints."""
        valid_perspectives = {"god", "seat_0", "seat_1", "seat_2", "seat_3"}
        req = requested if requested in valid_perspectives else self.default_perspective()

        # Pure AI simulation: all spectator views allowed
        if self.human_seat is None:
            return req

        own_persp = f"seat_{self.human_seat}"
        if req == own_persp:
            return own_persp

        # Fair human match without cheats: strictly locked to own seat
        if not self.allow_cheats:
            return own_persp

        # Cheats allowed: viewing god or another seat requires cheats enabled and marks audit
        if self.cheat_permissions.enabled:
            if audit_cheat and not self.cheat_used:
                self.cheat_used = True
                if self.engine.state is not None:
                    self.engine._emit(
                        "cheat_used",
                        self.human_seat,
                        {"perspective_override": req},
                    )
            return req

        return own_persp

    def project_event_for_perspective(
        self, evt_dict: dict[str, Any], perspective: str
    ) -> dict[str, Any]:
        """Sanitize private tile info in events before sending to fair clients."""
        st = self.engine.state
        if perspective == "god" or (st is not None and st.finished):
            return evt_dict

        viewer_seat: int | None = None
        if perspective.startswith("seat_"):
            try:
                viewer_seat = int(perspective.split("_", 1)[1])
            except ValueError:
                viewer_seat = None

        etype = evt_dict.get("event_type")
        seat = evt_dict.get("seat")

        if etype == "draw" and seat != viewer_seat:
            out = deepcopy(evt_dict)
            if "tile" in out.get("payload", {}):
                out["payload"]["tile"] = "BACK"
            return out

        if etype == "gang_an" and seat != viewer_seat:
            out = deepcopy(evt_dict)
            if "tile" in out.get("payload", {}):
                out["payload"]["tile"] = "BACK"
            return out

        if etype == "swap_three":
            out = deepcopy(evt_dict)
            p = out.get("payload", {})
            key = str(viewer_seat) if viewer_seat is not None else None
            p["given"] = (
                {key: p["given"][key]}
                if key is not None and isinstance(p.get("given"), dict) and key in p["given"]
                else {}
            )
            p["received"] = (
                {key: p["received"][key]}
                if key is not None and isinstance(p.get("received"), dict) and key in p["received"]
                else {}
            )
            return out

        return evt_dict

    def _get_human_controller(self) -> HumanController | None:
        if self.human_seat is None:
            return None
        ctrl = self.controllers.get(self.human_seat)
        return ctrl if isinstance(ctrl, HumanController) else None

    def _resolve_all_seat_configs(self) -> dict[int, SeatConfig]:
        """Resolve all 4 seats using strict precedence: explicit seat field > preset > global defaults."""
        defaults = load_ai_defaults()
        presets = load_ai_presets()
        resolved: dict[int, SeatConfig] = {}

        for seat in range(4):
            spec = self.seat_specs[seat]
            preset = presets.get(spec.preset_id) if spec.preset_id else None
            p = preset or {}
            explicit = spec.model_fields_set

            # Merge kind: explicit seat kind > preset kind > scripted_ai default
            if "kind" in explicit and spec.kind is not None:
                kind = spec.kind
            elif p.get("kind") is not None:
                kind = ControllerKind(str(p["kind"]))
            elif spec.kind is not None:
                kind = spec.kind
            else:
                kind = ControllerKind.SCRIPTED_AI

            # Merge chat_enabled: explicit > preset > global default (force False if non-LLM)
            if "chat_enabled" in explicit:
                chat_enabled = spec.chat_enabled
            elif "chat_enabled" in p:
                chat_enabled = bool(p["chat_enabled"])
            else:
                chat_enabled = bool(defaults["default_chat_enabled"])
            if kind != ControllerKind.REALTIME_LLM:
                if "chat_enabled" in explicit and spec.chat_enabled:
                    raise ValueError(
                        f"Seat {seat}: AI chat mode is ONLY allowed for realtime_llm."
                    )
                chat_enabled = False

            strategy_id = (
                spec.strategy_id
                if ("strategy_id" in explicit and spec.strategy_id is not None)
                else (p.get("strategy_id") or defaults["default_scripted_strategy"])
            )
            llm_profile = (
                spec.llm_profile
                if ("llm_profile" in explicit and spec.llm_profile is not None)
                else (p.get("llm_profile") or defaults["default_llm_profile"])
            )
            prompt_mode = (
                spec.prompt_mode
                if "prompt_mode" in explicit
                else str(p.get("prompt_mode") or defaults.get("default_prompt_mode", "none"))
            )
            decision_preset_id = (
                spec.decision_preset_id
                if "decision_preset_id" in explicit
                else p.get("decision_preset_id", defaults.get("default_decision_preset_id"))
            )
            context_mode = (
                spec.context_mode
                if "context_mode" in explicit
                else str(
                    p.get("context_mode")
                    or defaults.get("default_context_mode", "structured_context")
                )
            )
            ignore_table_chat = (
                spec.ignore_table_chat
                if "ignore_table_chat" in explicit
                else bool(p.get("ignore_table_chat", defaults.get("default_ignore_table_chat", False)))
            )
            decision_prompt_override = (
                spec.decision_prompt_override
                if "decision_prompt_override" in explicit
                else p.get("decision_prompt_override")
            )
            persona_id = (
                spec.persona_id
                if "persona_id" in explicit
                else p.get("persona_id", defaults["default_persona_id"])
            )
            chat_style_override = (
                spec.chat_style_override
                if "chat_style_override" in explicit
                else p.get("chat_style_override")
            )
            speech_bank_id = (
                spec.speech_bank_id
                if ("speech_bank_id" in explicit and spec.speech_bank_id is not None)
                else (p.get("speech_bank_id") or defaults["default_speech_bank_id"])
            )
            custom_utterances = (
                list(spec.custom_utterances)
                if ("custom_utterances" in explicit and spec.custom_utterances)
                else list(p.get("custom_utterances") or [])
            )
            cooldown = (
                spec.chat_cooldown_turns
                if ("chat_cooldown_turns" in explicit and spec.chat_cooldown_turns is not None)
                else p.get("chat_cooldown_turns", defaults["default_chat_cooldown_turns"])
            )

            resolved[seat] = SeatConfig(
                seat=seat,
                name=spec.name,
                kind=kind,
                preset_id=spec.preset_id,
                strategy_id=strategy_id,
                llm_profile=llm_profile,
                prompt_mode=prompt_mode,
                decision_preset_id=decision_preset_id,
                context_mode=context_mode,
                decision_prompt_override=decision_prompt_override,
                chat_enabled=chat_enabled,
                ignore_table_chat=ignore_table_chat,
                persona_id=persona_id,
                chat_style_override=chat_style_override,
                speech_bank_id=speech_bank_id,
                custom_utterances=custom_utterances,
                chat_cooldown_turns=int(cooldown) if cooldown is not None else 2,
            )

        return resolved

    def _build_rule_summary(self) -> str:
        opts = self.rule_set.options
        if self.rule_set.rule_id == "sichuan_blood":
            parts = [
                f"{self.rule_set.display_name}",
                f"换三张={'开' if opts.get('enable_swap_three', True) else '关'}",
                f"定缺={'开' if opts.get('enable_ding_que', True) else '关'}",
                f"一炮多响={'开' if opts.get('allow_multi_hu', True) else '关(截胡)'}",
                f"自摸={opts.get('zimo_rule', 'add_fan')}",
                f"封顶={opts.get('max_fan', 16)}倍" if opts.get("max_fan", 16) else "不封顶",
                f"模式={'血战到底' if opts.get('blood_battle_mode', 'until_one_left') == 'until_one_left' else '一胡即止'}",
            ]
            return "；".join(parts)
        return self.rule_set.display_name

    def _build_controllers(self) -> dict[int, PlayerController]:
        defaults = load_ai_defaults()
        llm_profiles = load_llm_profiles()
        rule_summary = self._build_rule_summary()
        ctrls: dict[int, PlayerController] = {}

        for seat in range(4):
            cfg = self._resolved_configs[seat]
            if cfg.kind == ControllerKind.HUMAN:
                ctrls[seat] = HumanController(cfg, on_waiting=self._on_human_waiting)
            elif cfg.kind == ControllerKind.SCRIPTED_AI:
                sid = cfg.strategy_id or defaults["default_scripted_strategy"]
                ctrls[seat] = default_strategy_registry.create(
                    sid, seat=seat, name=cfg.name, seed=self.seed * 10 + seat
                )
            else:
                pid = cfg.llm_profile or defaults["default_llm_profile"]
                resolved_utterances = resolve_seat_utterances(
                    cfg.custom_utterances, cfg.speech_bank_id
                )
                chat_policy = ChatPolicy(
                    enabled=cfg.chat_enabled,
                    persona_id=cfg.persona_id,
                    style_override=cfg.chat_style_override,
                    utterance_examples=resolved_utterances if cfg.chat_enabled else [],
                    cooldown_turns=cfg.chat_cooldown_turns
                    if cfg.chat_cooldown_turns is not None
                    else int(defaults["default_chat_cooldown_turns"]),
                    max_chars=int(defaults["default_chat_max_chars"]),
                )
                if pid == "mock_demo":
                    ctrls[seat] = RealtimeLLMController(
                        cfg,
                        client=_build_default_mock_client(cfg.name, resolved_utterances),
                        profile=LLMProfile(
                            profile_id="mock_demo",
                            model="default-offline-llm",
                            fallback_strategy=defaults["default_scripted_strategy"],
                        ),
                        chat_policy=chat_policy,
                        rule_summary=rule_summary,
                        skip_single_action=False,
                    )
                else:
                    profile = llm_profiles.get(pid) or LLMProfile(
                        profile_id=pid, model=pid
                    )
                    ctrls[seat] = RealtimeLLMController(
                        cfg,
                        profile=profile,
                        chat_policy=chat_policy,
                        rule_summary=rule_summary,
                    )
        return ctrls

    def _cancel_inflight_advice(self) -> None:
        self._advisor_req_seq += 1
        if self._advice_task is not None and not self._advice_task.done():
            self._advice_task.cancel()
        self.advisor_thinking = False

    def _on_human_waiting(self, _seat: int, _observation: PlayerObservation) -> None:
        self._cancel_inflight_advice()
        self.latest_advice = None
        req_seq = self._advisor_req_seq
        self._advice_task = self._track_task(self._handle_human_waiting_async(req_seq))

    async def _handle_human_waiting_async(self, req_seq: int) -> None:
        # Immediately broadcast pending human actions so the human is NEVER blocked by advisor latency
        await self._broadcast_snapshot_only()
        if req_seq != self._advisor_req_seq:
            return
        if (
            self.allow_cheats
            and self.cheat_permissions.enabled
            and self.cheat_permissions.decision_advisor
            and self.cheat_permissions.advisor_trigger_mode == "always_on"
        ):
            self.advisor_thinking = True
            await self._broadcast_snapshot_only()
            if req_seq != self._advisor_req_seq:
                return
            entered_refresh = False
            try:
                entered_refresh = True
                await self.refresh_advice(
                    omniscient=self.cheat_permissions.advisor_omniscient,
                    expected_req_seq=req_seq,
                )
            except asyncio.CancelledError:
                if not entered_refresh:
                    self.advisor_stats.cancelled += 1
                raise
            finally:
                if req_seq == self._advisor_req_seq:
                    self.advisor_thinking = False
            if req_seq == self._advisor_req_seq:
                await self._broadcast_snapshot_only()

    async def refresh_advice(
        self,
        *,
        omniscient: bool | None = None,
        question_tile: str | None = None,
        question_text: str | None = None,
        llm_client: Any | None = None,
        expected_req_seq: int | None = None,
    ) -> dict[str, Any] | None:
        """Strictly enforce advisor and omniscient permissions (client cannot self-escalate)."""
        if (
            not self.allow_cheats
            or not self.cheat_permissions.enabled
            or not self.cheat_permissions.decision_advisor
        ):
            raise PermissionError(
                "Decision advisor is not enabled. Enable 'decision_advisor' in cheat permissions first."
            )

        requested_omni = (
            self.cheat_permissions.advisor_omniscient if omniscient is None else bool(omniscient)
        )
        if requested_omni and not self.cheat_permissions.advisor_omniscient:
            raise PermissionError(
                "Omniscient advisor is not authorized. Enable 'advisor_omniscient' first."
            )

        if self.human_seat is None or self.engine.state is None:
            return None
        hctrl = self._get_human_controller()
        if hctrl is None or not hctrl.is_waiting:
            return None

        req_seq = expected_req_seq if expected_req_seq is not None else self._advisor_req_seq
        if req_seq != self._advisor_req_seq:
            return None
        self._touch()
        self.cheat_used = True
        self.advisor_thinking = True
        try:
            advice = await self.advisor.advise(
                self.engine.state,
                self.human_seat,
                list(hctrl.pending_legal_actions),
                omniscient=requested_omni,
                candidate_tiles=self.rule_set.tile_set.candidate_tiles,
                engine=self.cheat_permissions.advisor_engine,
                advisor_profile=self.cheat_permissions.advisor_profile,
                llm_client=llm_client,
                prompt_mode=self.cheat_permissions.advisor_prompt_mode,
                advisor_preset_id=self.cheat_permissions.advisor_preset_id,
                prompt_override=self.cheat_permissions.advisor_prompt_override,
                question_tile=question_tile,
                question_text=question_text,
                rule_summary=self._build_rule_summary(),
                advisor_strategy_id=self.cheat_permissions.advisor_strategy_id,
                rule_options=self.rule_set.options,
                seat_names={s: cfg.name for s, cfg in self._resolved_configs.items()},
            )
        except asyncio.CancelledError:
            self.advisor_stats.cancelled += 1
            raise
        finally:
            if req_seq == self._advisor_req_seq:
                self.advisor_thinking = False

        # Discard stale result if human already acted while advisor was thinking
        if req_seq != self._advisor_req_seq or not hctrl.is_waiting:
            return None

        self.advisor_stats.calls += 1
        self.advisor_stats.total_latency_ms += float(advice.get("latency_ms") or 0.0)
        if advice.get("engine_actual") in ("llm", "hybrid"):
            self.advisor_stats.llm_calls += 1
        if advice.get("used_fallback"):
            self.advisor_stats.fallbacks += 1
        usage = advice.get("token_usage") or {}
        self.advisor_stats.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.advisor_stats.completion_tokens += int(usage.get("completion_tokens") or 0)

        self.latest_advice = advice
        return self.latest_advice

    async def update_cheats(self, patch: dict[str, Any]) -> dict[str, Any]:
        if not self.allow_cheats or self.human_seat is None:
            raise ValueError("Cheats are disabled for this session.")

        self._touch()
        for key in ("enabled", "peek_opponent_hands", "decision_advisor", "advisor_omniscient", "deal_in_warning"):
            if key in patch and patch[key] is not None: setattr(self.cheat_permissions, key, bool(patch[key]))
        if "peek_seats" in patch:
            self.cheat_permissions.peek_seats = [
                int(s)
                for s in patch["peek_seats"]
                if 0 <= int(s) <= 3 and int(s) != self.human_seat
            ]
        if "peek_wall_count" in patch:
            self.cheat_permissions.peek_wall_count = max(
                0, min(16, int(patch["peek_wall_count"]))
            )
        if patch.get("advisor_engine") in ("local_algo", "llm", "hybrid", "strategy_algo"):
            self.cheat_permissions.advisor_engine = "local_algo" if patch["advisor_engine"] == "strategy_algo" else str(patch["advisor_engine"])
        if "advisor_strategy_id" in patch and patch["advisor_strategy_id"] is not None:
            self.cheat_permissions.advisor_strategy_id = str(patch["advisor_strategy_id"]).strip() or None
        if "advisor_profile" in patch:
            val = patch["advisor_profile"]
            self.cheat_permissions.advisor_profile = str(val).strip() if val else None
        if patch.get("advisor_prompt_mode") in ("none", "preset"):
            self.cheat_permissions.advisor_prompt_mode = str(patch["advisor_prompt_mode"])
        if "advisor_preset_id" in patch:
            val = patch["advisor_preset_id"]
            self.cheat_permissions.advisor_preset_id = str(val).strip() if val else None
        if "advisor_prompt_override" in patch:
            val = patch["advisor_prompt_override"]
            self.cheat_permissions.advisor_prompt_override = str(val).strip() if val else None
        if patch.get("advisor_trigger_mode") in ("always_on", "on_demand"):
            self.cheat_permissions.advisor_trigger_mode = str(patch["advisor_trigger_mode"])

        if self.cheat_permissions.any_active():
            self.cheat_used = True
            if self.engine.state is not None:
                self.engine._emit(
                    "cheat_used",
                    self.human_seat,
                    self.cheat_permissions.to_dict(),
                )

        if not (self.cheat_permissions.enabled and self.cheat_permissions.decision_advisor):
            self._cancel_inflight_advice()
            self.latest_advice = None
        elif self.cheat_permissions.advisor_trigger_mode == "always_on":
            # Launch non-blocking background advice refresh when switched to always_on
            hctrl = self._get_human_controller()
            if hctrl is not None and hctrl.is_waiting:
                self._cancel_inflight_advice()
                req_seq = self._advisor_req_seq
                self._advice_task = self._track_task(self._handle_human_waiting_async(req_seq))

        await self._broadcast_snapshot_only()
        return self.cheat_permissions.to_dict()

    def submit_human_action_index(self, action_index: int) -> Action:
        if self.pace.paused:
            raise RuntimeError("Session is paused. Resume before submitting human actions.")
        hctrl = self._get_human_controller()
        if hctrl is None:
            raise ValueError("This session has no human player.")
        self._touch()
        self._cancel_inflight_advice()
        self.latest_advice = None
        return hctrl.submit_action_index(action_index)

    def _on_engine_event(self, event: GameEvent) -> None:
        self._touch()
        if self.recorder is not None:
            self.recorder.append_event(event)
        evt_dict = asdict(event)
        self.recent_events.append(evt_dict)
        if len(self.recent_events) > 250:
            self.recent_events = self.recent_events[-250:]
        self._broadcast_queue.put_nowait(evt_dict)

    async def _broadcaster_loop(self) -> None:
        while True:
            evt_dict = await self._broadcast_queue.get()
            dead: list[WebSocket] = []
            for ws, perspective in list(self._subscribers.items()):
                try:
                    safe_evt = self.project_event_for_perspective(evt_dict, perspective)
                    await ws.send_json(
                        {
                            "type": "event",
                            "event": safe_evt,
                            "snapshot": self.build_snapshot(perspective),
                        }
                    )
                except Exception:  # noqa: BLE001
                    dead.append(ws)
            for ws in dead:
                self._subscribers.pop(ws, None)

    def _pending_human_payload(self) -> dict[str, Any] | None:
        hctrl = self._get_human_controller()
        if hctrl is None or not hctrl.is_waiting:
            return None
        return {
            "seat": self.human_seat,
            "legal_actions": [
                _serialize_action(i, act)
                for i, act in enumerate(hctrl.pending_legal_actions)
            ],
        }

    def _compute_fair_tenpai_hint(
        self, st: TableState, target_seat: int | None
    ) -> dict[str, Any] | None:
        """Compute fair tenpai waits & remaining tile counts purely from publicly visible tiles + own hand."""
        if target_seat is None or st.finished:
            return None
        if target_seat in st.rule_state.get("winners", []):
            return None

        hand = list(st.hands[target_seat])
        melds = list(st.melds[target_seat])

        # Fair visible tile count: own hand + all discards + public melds (opponent gang_an masked as BACK)
        visible: Counter[str] = Counter(hand)
        for ds in st.discards.values():
            visible.update(ds)
        melds_view = st.project_melds_for_viewer(target_seat, omniscient=False)
        for ms in melds_view.values():
            for m in ms:
                for t in m.get("tiles", ()):
                    if t != "BACK":
                        visible[t] += 1

        ding_que = st.rule_state.get("ding_que", {})
        missing_suit = ding_que.get(target_seat)
        is_sichuan = st.rule_id == "sichuan_blood" or bool(ding_que)
        cands = SUITED_TILE_TYPES if is_sichuan else STANDARD_TILE_TYPES
        opts = self.rule_set.options
        allow_seven_pairs = bool(opts.get("allow_seven_pairs", True))
        allow_dragon_7 = bool(opts.get("allow_dragon_seven_pairs", is_sichuan))

        def _fmt_waits(wait_codes: list[str]) -> list[dict[str, Any]]:
            return [
                {
                    "tile": w,
                    "tile_zh": tile_display_zh(w),
                    "remaining": max(0, 4 - visible[w]),
                }
                for w in wait_codes
            ]

        if len(hand) % 3 == 1:
            waits = find_waiting_tiles(
                hand,
                melds,
                candidate_tiles=cands,
                missing_suit=missing_suit,
                allow_seven_pairs=allow_seven_pairs,
                allow_dragon_seven_pairs=allow_dragon_7,
            )
            items = _fmt_waits(waits)
            return {
                "seat": target_seat,
                "is_tenpai": bool(items),
                "waits": items,
                "total_remaining": sum(it["remaining"] for it in items),
                "discard_waits": {},
            }

        if len(hand) % 3 == 2:
            hctrl = self._get_human_controller()
            if target_seat == self.human_seat and hctrl is not None and hctrl.is_waiting:
                discard_candidates = sorted(
                    {
                        a.tiles[0]
                        for a in hctrl.pending_legal_actions
                        if a.action_type == ActionType.DISCARD and a.tiles
                    }
                )
            else:
                discard_candidates = sorted(set(hand))

            discard_waits: dict[str, list[dict[str, Any]]] = {}
            for d_tile in discard_candidates:
                if d_tile not in hand:
                    continue
                rem = list(hand)
                rem.remove(d_tile)
                waits = find_waiting_tiles(
                    rem,
                    melds,
                    candidate_tiles=cands,
                    missing_suit=missing_suit,
                    allow_seven_pairs=allow_seven_pairs,
                    allow_dragon_seven_pairs=allow_dragon_7,
                )
                if waits:
                    discard_waits[d_tile] = _fmt_waits(waits)

            return {
                "seat": target_seat,
                "is_tenpai": False,
                "waits": [],
                "total_remaining": 0,
                "discard_waits": discard_waits,
            }

        return None

    def _compute_seat_tenpai_map(
        self, st: Any, is_god: bool
    ) -> dict[str, dict[str, Any]]:
        """Compute per-seat waiting tiles + exact remaining count in the wall (spectator/god/peek)."""
        if st.finished:
            return {}

        # Determine which seats are allowed to expose omniscient wall-aware tenpai info
        allowed_seats: set[int] = set()
        if is_god or self.human_seat is None:
            allowed_seats = {0, 1, 2, 3}
        elif self.allow_cheats and self.cheat_vision.permissions.enabled:
            if self.cheat_vision.permissions.peek_opponent_hands:
                peeked = self.cheat_vision.permissions.peek_seats
                allowed_seats = set(peeked) if peeked else {0, 1, 2, 3}

        if not allowed_seats:
            return {}

        winners = set(st.rule_state.get("winners", []))
        ding_que = st.rule_state.get("ding_que", {})
        is_sichuan = st.rule_id == "sichuan_blood" or bool(ding_que)
        cands = SUITED_TILE_TYPES if is_sichuan else STANDARD_TILE_TYPES
        opts = self.rule_set.options
        allow_seven_pairs = bool(opts.get("allow_seven_pairs", True))
        allow_dragon_7 = bool(opts.get("allow_dragon_seven_pairs", is_sichuan))

        wall_counts: Counter[str] = Counter(st.wall)
        raw_drawn_seat = st.rule_state.get("last_drawn_seat")
        raw_drawn_tile = st.rule_state.get("last_drawn_tile")

        result: dict[str, dict[str, Any]] = {}
        for seat in sorted(allowed_seats):
            if seat in winners:
                continue
            hand = list(st.hands[seat])
            melds = st.melds[seat]
            eval_hand: list[str] | None = None
            if len(hand) % 3 == 1:
                eval_hand = hand
            elif (
                len(hand) % 3 == 2
                and raw_drawn_seat == seat
                and raw_drawn_tile
                and raw_drawn_tile in hand
            ):
                # Keep tenpai badge steady during the brief moment after drawing a tile
                eval_hand = list(hand)
                eval_hand.remove(raw_drawn_tile)

            if eval_hand is None:
                continue

            waits = find_waiting_tiles(
                eval_hand,
                melds,
                candidate_tiles=cands,
                missing_suit=ding_que.get(seat),
                allow_seven_pairs=allow_seven_pairs,
                allow_dragon_seven_pairs=allow_dragon_7,
            )
            if not waits:
                continue

            other_hand_counts: Counter[str] = Counter()
            for other in range(4):
                if other != seat and other not in winners:
                    other_hand_counts.update(st.hands[other])

            wait_items = []
            total_in_wall = 0
            total_live = 0
            for w in waits:
                in_wall = int(wall_counts[w])
                in_other = int(other_hand_counts[w])
                live = in_wall + in_other
                total_in_wall += in_wall
                total_live += live
                wait_items.append(
                    {
                        "tile": w,
                        "tile_zh": tile_display_zh(w),
                        "in_wall": in_wall,
                        "in_other_hands": in_other,
                        "live_total": live,
                    }
                )

            result[str(seat)] = {
                "seat": seat,
                "is_tenpai": True,
                "waits": wait_items,
                "total_in_wall": total_in_wall,
                "total_live": total_live,
            }

        return result

    def build_llm_telemetry(self) -> dict[str, Any]:
        seats_telemetry: list[dict[str, Any]] = []
        total_calls = 0
        total_fallbacks = 0
        total_prompt_tokens = 0
        total_completion_tokens = 0

        for seat in range(4):
            ctrl = self.controllers.get(seat)
            cfg = self._resolved_configs[seat]
            if isinstance(ctrl, RealtimeLLMController):
                st_dict = ctrl.stats.to_dict()
                total_calls += st_dict["llm_calls"]
                total_fallbacks += st_dict["fallbacks"]
                total_prompt_tokens += st_dict["prompt_tokens"]
                total_completion_tokens += st_dict["completion_tokens"]
                seats_telemetry.append(
                    {
                        "seat": seat,
                        "name": cfg.name,
                        "kind": cfg.kind.value,
                        "llm_profile": cfg.llm_profile,
                        "model": ctrl.profile.model,
                        "prompt_mode": cfg.prompt_mode,
                        "chat_enabled": cfg.chat_enabled,
                        **st_dict,
                    }
                )

        adv = self.advisor_stats.to_dict()
        total_calls += adv["llm_calls"]
        total_fallbacks += adv["fallbacks"]
        total_prompt_tokens += adv["prompt_tokens"]
        total_completion_tokens += adv["completion_tokens"]

        return {
            "seats": seats_telemetry,
            "advisor": adv,
            "totals": {
                "llm_calls": total_calls,
                "fallbacks": total_fallbacks,
                "prompt_tokens": total_prompt_tokens,
                "completion_tokens": total_completion_tokens,
                "total_tokens": total_prompt_tokens + total_completion_tokens,
            },
        }

    def build_snapshot(self, perspective: str | None = None) -> dict[str, Any]:
        persp = self.resolve_authorized_perspective(perspective, audit_cheat=False)
        st = self.engine.state
        seats_meta = [
            {
                "seat": cfg.seat,
                "name": cfg.name,
                "kind": cfg.kind.value,
                "preset_id": cfg.preset_id,
                "strategy_id": cfg.strategy_id,
                "llm_profile": cfg.llm_profile,
                "prompt_mode": cfg.prompt_mode,
                "decision_preset_id": cfg.decision_preset_id,
                "context_mode": cfg.context_mode,
                "chat_enabled": cfg.chat_enabled,
                "ignore_table_chat": cfg.ignore_table_chat,
                "persona_id": cfg.persona_id,
                "speech_bank_id": cfg.speech_bank_id,
            }
            for cfg in self._resolved_configs.values()
        ]

        base: dict[str, Any] = {
            "session_id": self.session_id,
            "status": self.status,
            "error": self.error_message,
            "rule_id": self.rule_set.rule_id,
            "display_name": self.rule_set.display_name,
            "rule_options": self.rule_set.options,
            "seed": self.seed,
            "perspective": persp,
            "human_seat": self.human_seat,
            "allow_cheats": self.allow_cheats,
            "cheat_used": self.cheat_used,
            "cheat_permissions": self.cheat_permissions.to_dict(),
            "cheat_overlay": None,
            "pending_human_action": self._pending_human_payload(),
            "advisor": self.latest_advice,
            "advisor_thinking": self.advisor_thinking,
            "llm_telemetry": self.build_llm_telemetry(),
            "pace": {
                "mode": self.pace.mode.value,
                "delay_seconds": self.pace.delay_seconds,
                "paused": self.pace.paused,
            },
            "seats": seats_meta,
            "state": None,
            "settlement": self.settlement.to_dict() if self.settlement else None,
            "replay_filename": self.replay_path.name if self.replay_path else None,
        }

        if st is None:
            return base

        visible_seat: int | None = None
        if persp.startswith("seat_"):
            try:
                visible_seat = int(persp.split("_", 1)[1])
            except ValueError:
                visible_seat = None

        is_god = persp == "god" or st.finished
        hands_view: dict[str, list[str]] = {}
        for s in range(4):
            if is_god or visible_seat == s:
                hands_view[str(s)] = list(st.hands[s])
            else:
                hands_view[str(s)] = ["BACK"] * len(st.hands[s])

        melds_projected = st.project_melds_for_viewer(visible_seat, omniscient=is_god)

        if self.allow_cheats and self.human_seat is not None:
            hctrl = self._get_human_controller()
            base["cheat_overlay"] = self.cheat_vision.get_overlay(st, self.human_seat, legal_actions=hctrl.pending_legal_actions if hctrl and hctrl.is_waiting else [], rule_options=self.rule_set.options, seat_names={s: cfg.name for s, cfg in self._resolved_configs.items()})

        raw_drawn_seat = st.rule_state.get("last_drawn_seat")
        raw_drawn_tile = st.rule_state.get("last_drawn_tile")
        exposed_drawn_tile = (
            raw_drawn_tile if (is_god or visible_seat == raw_drawn_seat) else None
        )

        tenpai_target = self.human_seat if self.human_seat is not None else visible_seat
        base["tenpai_hint"] = self._compute_fair_tenpai_hint(st, tenpai_target)
        base["seat_tenpai"] = self._compute_seat_tenpai_map(st, is_god=is_god)

        base["state"] = {
            "round_id": st.round_id,
            "dealer_seat": st.dealer_seat,
            "current_seat": st.current_seat,
            "turn_index": st.turn_index,
            "wall_remaining": len(st.wall),
            "hands": hands_view,
            "melds": {str(s): ms for s, ms in melds_projected.items()},
            "discards": {str(s): list(ds) for s, ds in st.discards.items()},
            "scores": {str(s): sc for s, sc in st.scores.items()},
            "ding_que": {
                str(s): v for s, v in st.rule_state.get("ding_que", {}).items()
            },
            "winners": list(st.rule_state.get("winners", [])),
            "win_records": list(st.rule_state.get("win_records", [])),
            "chat_history": list(st.chat_history[-50:]),
            "dice": list(st.rule_state.get("dice", [])),
            "open_seat": st.rule_state.get("open_seat"),
            "open_stack": st.rule_state.get("open_stack"),
            "last_drawn_seat": raw_drawn_seat,
            "last_drawn_tile": exposed_drawn_tile,
            "finished": st.finished,
        }
        return base

    def get_projected_recent_events(
        self, perspective: str | None = None, limit: int = 80
    ) -> list[dict[str, Any]]:
        persp = self.resolve_authorized_perspective(perspective, audit_cheat=False)
        return [
            self.project_event_for_perspective(ev, persp)
            for ev in self.recent_events[-limit:]
        ]

    def start(self) -> None:
        if self._broadcaster_task is None:
            self._broadcaster_task = asyncio.create_task(self._broadcaster_loop())
        if self._task is None:
            self._task = asyncio.create_task(self._run_loop())

    async def _run_loop(self) -> None:
        self.status = "running"
        try:
            self.settlement = await self.engine.run_round(
                seed=self.seed,
                round_id=f"round_{self.session_id[:6]}",
                dealer_seat=self.req.dealer_seat,
            )
            self.settlement.cheated = self.cheat_used
            if self.recorder is not None:
                self.recorder.write_settlement(self.settlement.to_dict())
            self.status = "finished"
        except asyncio.CancelledError:
            self.status = "cancelled"
            raise
        except Exception as exc:  # noqa: BLE001
            self.status = "error"
            self.error_message = str(exc)
        finally:
            if self.recorder is not None:
                self.recorder.close()

        await self._broadcast_snapshot_only()

    async def _broadcast_snapshot_only(self) -> None:
        dead: list[WebSocket] = []
        for ws, perspective in list(self._subscribers.items()):
            try:
                await ws.send_json(
                    {
                        "type": "snapshot",
                        "snapshot": self.build_snapshot(perspective),
                    }
                )
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self._subscribers.pop(ws, None)

    async def register_ws(self, ws: WebSocket, perspective: str | None = None) -> None:
        await ws.accept()
        self._touch()
        persp = self.resolve_authorized_perspective(perspective, audit_cheat=True)
        self._subscribers[ws] = persp
        await ws.send_json(
            {
                "type": "init",
                "snapshot": self.build_snapshot(persp),
                "recent_events": self.get_projected_recent_events(persp, limit=60),
            }
        )

    def unregister_ws(self, ws: WebSocket) -> None:
        self._subscribers.pop(ws, None)
        self._touch()

    async def handle_ws_command(self, ws: WebSocket, msg: dict[str, Any]) -> None:
        self._touch()
        cmd = msg.get("type")
        if cmd == "pause":
            self.pace.pause()
            await self._broadcast_snapshot_only()
        elif cmd == "resume":
            self.pace.resume()
            await self._broadcast_snapshot_only()
        elif cmd == "step":
            self.pace.step_once()
        elif cmd == "set_delay":
            delay = float(msg.get("delay_seconds", 0.6))
            self.pace.set_delay(max(0.0, min(10.0, delay)))
            await self._broadcast_snapshot_only()
        elif cmd == "set_perspective":
            persp = self.resolve_authorized_perspective(
                str(msg.get("perspective", "")), audit_cheat=True
            )
            self._subscribers[ws] = persp
            await ws.send_json(
                {
                    "type": "snapshot",
                    "snapshot": self.build_snapshot(persp),
                    "recent_events": self.get_projected_recent_events(persp, limit=60),
                }
            )
        elif cmd == "human_action":
            try:
                idx = int(msg["action_index"])
                self.submit_human_action_index(idx)
                await self._broadcast_snapshot_only()
            except (KeyError, ValueError, RuntimeError) as exc:
                await ws.send_json({"type": "error", "message": str(exc)})
        elif cmd == "set_cheats":
            try:
                perms = msg.get("permissions") or {}
                await self.update_cheats(perms)
            except (ValueError, PermissionError) as exc:
                await ws.send_json({"type": "error", "message": str(exc)})
        elif cmd == "request_advice":
            try:
                omni = msg.get("omniscient")
                q_tile = msg.get("question_tile")
                q_text = msg.get("question_text")
                self.advisor_thinking = True
                await self._broadcast_snapshot_only()
                await self.refresh_advice(
                    omniscient=bool(omni) if omni is not None else None,
                    question_tile=str(q_tile) if q_tile else None,
                    question_text=str(q_text) if q_text else None,
                )
                await self._broadcast_snapshot_only()
            except PermissionError as exc:
                self.advisor_thinking = False
                await ws.send_json({"type": "error", "message": str(exc)})

    async def stop(self) -> None:
        hctrl = self._get_human_controller()
        if hctrl is not None:
            hctrl.cancel_pending()

        for task in list(self._bg_tasks):
            if not task.done():
                task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
            self._bg_tasks.clear()

        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._broadcaster_task and not self._broadcaster_task.done():
            self._broadcaster_task.cancel()
            try:
                await self._broadcaster_task
            except asyncio.CancelledError:
                pass
        if self.recorder is not None:
            self.recorder.close()


class SessionCapacityError(RuntimeError):
    """Raised when active live sessions reach the hard max_sessions capacity."""


class SessionManager:
    """In-memory registry of active and recently finished live sessions with hard capacity cap."""

    def __init__(
        self,
        replays_dir: Path | None = None,
        max_sessions: int = 32,
        max_idle_seconds: float = 1800.0,
    ) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        self.replays_dir = replays_dir or (repo_root / "data" / "replays")
        self.replays_dir.mkdir(parents=True, exist_ok=True)
        self.assembler = RuleAssembler()
        self.max_sessions = max(1, int(max_sessions))
        self.max_idle_seconds = float(max_idle_seconds)
        self._sessions: dict[str, GameSession] = {}
        self._locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
            weakref.WeakKeyDictionary()
        )

    def _get_capacity_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lock = self._locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[loop] = lock
        return lock

    def is_active_fair_replay(self, filename: str) -> bool:
        """Return True if filename belongs to an unfinished fair human session (block peeking)."""
        for sess in self._sessions.values():
            if (
                sess.replay_path is not None
                and sess.replay_path.name == filename
                and sess.status in ("created", "running")
                and sess.human_seat is not None
                and not sess.allow_cheats
            ):
                return True
        return False

    async def cleanup_stale_sessions(self, max_idle_seconds: float | None = None) -> int:
        idle_limit = self.max_idle_seconds if max_idle_seconds is None else float(max_idle_seconds)
        now = time.monotonic()
        stale_ids = [
            sid
            for sid, sess in list(self._sessions.items())
            if len(sess._subscribers) == 0
            and (
                (
                    sess.status in ("finished", "cancelled", "error")
                    and (now - sess.last_activity_at) > 300.0
                )
                or (now - sess.last_activity_at) > idle_limit
            )
        ]
        for sid in stale_ids:
            await self.delete_session(sid)
        return len(stale_ids)

    async def create_session(self, req: CreateSessionRequest) -> GameSession:
        """Create a new session under a hard max_sessions cap with concurrency-safe eviction."""
        async with self._get_capacity_lock():
            if len(self._sessions) >= self.max_sessions:
                # 1. Evict oldest finished/cancelled/error sessions without subscribers
                finished_candidates = sorted(
                    (
                        (sess.last_activity_at, sid)
                        for sid, sess in self._sessions.items()
                        if sess.status in ("finished", "cancelled", "error")
                        and len(sess._subscribers) == 0
                    ),
                    key=lambda x: x[0],
                )
                for _, sid in finished_candidates:
                    if len(self._sessions) < self.max_sessions:
                        break
                    evicted = self._sessions.pop(sid, None)
                    if evicted is not None:
                        await evicted.stop()

            if len(self._sessions) >= self.max_sessions:
                # 2. Evict oldest subscriber-less sessions exceeding max_idle_seconds
                now = time.monotonic()
                idle_candidates = sorted(
                    (
                        (sess.last_activity_at, sid)
                        for sid, sess in self._sessions.items()
                        if len(sess._subscribers) == 0
                        and (now - sess.last_activity_at) > self.max_idle_seconds
                    ),
                    key=lambda x: x[0],
                )
                for _, sid in idle_candidates:
                    if len(self._sessions) < self.max_sessions:
                        break
                    evicted = self._sessions.pop(sid, None)
                    if evicted is not None:
                        await evicted.stop()

            if len(self._sessions) >= self.max_sessions:
                raise SessionCapacityError(
                    f"当前活跃对局数已达上限（{self.max_sessions}），请先结束或删除已有对局后再试。"
                )

            sid = uuid.uuid4().hex[:10]
            session = GameSession(sid, req, self.assembler, self.replays_dir)
            self._sessions[sid] = session
            session.start()
            return session

    def get(self, session_id: str) -> GameSession | None:
        return self._sessions.get(session_id)

    def list_sessions(self) -> list[dict[str, Any]]:
        return [
            {
                "session_id": sid,
                "status": sess.status,
                "rule_id": sess.rule_set.rule_id,
                "display_name": sess.rule_set.display_name,
                "human_seat": sess.human_seat,
                "allow_cheats": sess.allow_cheats,
                "seed": sess.seed,
                "replay_filename": sess.replay_path.name if sess.replay_path else None,
            }
            for sid, sess in self._sessions.items()
        ]

    async def delete_session(self, session_id: str) -> bool:
        sess = self._sessions.pop(session_id, None)
        if sess is None:
            return False
        await sess.stop()
        return True
