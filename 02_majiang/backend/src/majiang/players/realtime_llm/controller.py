"""Realtime LLM decision controller with legal-action validation, retry, fallback, and chat gating."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from majiang.core.types import ActionType, ControllerKind, DecisionResult, PlayerObservation
from majiang.players.base import PlayerController, SeatConfig
from majiang.players.realtime_llm.chat_policy import ChatPolicy
from majiang.players.realtime_llm.llm_client import (
    LLMClient,
    LLMProfile,
    OpenAICompatibleLLMClient,
    load_llm_profiles,
)
from majiang.players.realtime_llm.prompt_builder import (
    ObservationSerializer,
    build_decision_system_prompt,
)
from majiang.players.scripted.registry import default_strategy_registry


@dataclass
class LLMControllerStats:
    """Telemetry metrics for a RealtimeLLMController across a round or match."""

    decisions: int = 0
    llm_calls: int = 0
    retries: int = 0
    fallbacks: int = 0
    skipped_single_action: int = 0
    chat_messages: int = 0
    total_latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def avg_latency_ms(self) -> float:
        return round(self.total_latency_ms / self.llm_calls, 2) if self.llm_calls else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "decisions": self.decisions,
            "llm_calls": self.llm_calls,
            "retries": self.retries,
            "fallbacks": self.fallbacks,
            "skipped_single_action": self.skipped_single_action,
            "chat_messages": self.chat_messages,
            "avg_latency_ms": self.avg_latency_ms,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
        }


class RealtimeLLMController(PlayerController):
    """Calls an LLM in real time to pick from legal_actions and optionally emit table chat."""

    def __init__(
        self,
        config: SeatConfig,
        *,
        client: LLMClient | None = None,
        profile: LLMProfile | None = None,
        fallback: PlayerController | None = None,
        chat_policy: ChatPolicy | None = None,
        system_prompt: str | None = None,
        rule_summary: str | None = None,
        max_retries: int = 1,
        retry_backoff_seconds: float = 0.05,
        max_total_timeout_seconds: float | None = None,
        skip_single_action: bool = True,
    ) -> None:
        if config.kind != ControllerKind.REALTIME_LLM:
            raise ValueError("RealtimeLLMController requires ControllerKind.REALTIME_LLM.")
        super().__init__(config)

        if profile is None:
            profiles = load_llm_profiles()
            pid = config.llm_profile or "default_fast"
            profile = profiles.get(pid) or LLMProfile(profile_id=pid, model="gpt-4o-mini")
        self.profile = profile

        if client is None:
            client = OpenAICompatibleLLMClient(
                api_key=self.profile.resolved_api_key(),
                base_url=self.profile.base_url,
                api_key_env=self.profile.api_key_env,
            )
        self.client = client

        if fallback is None:
            fallback = default_strategy_registry.create(
                self.profile.fallback_strategy,
                seat=config.seat,
                name=f"fallback-{config.seat}",
            )
        self.fallback = fallback

        self.chat_policy = chat_policy or ChatPolicy(
            enabled=config.chat_enabled,
            persona_id=config.persona_id,
            style_override=config.chat_style_override,
            utterance_examples=list(config.custom_utterances),
            cooldown_turns=config.chat_cooldown_turns if config.chat_cooldown_turns is not None else 2,
        )
        # Double-check invariant: SeatConfig controls whether chat can ever fire
        if not config.chat_enabled:
            self.chat_policy.enabled = False

        self.system_prompt = build_decision_system_prompt(
            prompt_mode=config.prompt_mode,
            decision_preset_id=config.decision_preset_id,
            decision_prompt_override=config.decision_prompt_override,
            base_system_prompt=system_prompt,
        )
        self.context_mode = config.context_mode or "structured_context"
        self.ignore_table_chat = bool(config.ignore_table_chat)
        self.rule_summary = rule_summary
        self.max_retries = max(0, max_retries)
        self.retry_backoff_seconds = max(0.0, retry_backoff_seconds)
        self.max_total_timeout_seconds = max_total_timeout_seconds or (
            self.profile.timeout_seconds * (self.max_retries + 1)
        )
        self.skip_single_action = skip_single_action
        self.stats = LLMControllerStats()

    @staticmethod
    def _validate_action_index(data: dict[str, Any], num_actions: int) -> int:
        if "action_index" not in data:
            raise ValueError("JSON missing required field 'action_index'.")
        raw_idx = data["action_index"]
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int):
            raise TypeError(f"'action_index' must be an integer, got {raw_idx!r}.")
        if not (0 <= raw_idx < num_actions):
            raise ValueError(
                f"'action_index' {raw_idx} out of range [0, {num_actions - 1}]."
            )
        return raw_idx

    async def _fallback_decide(
        self, observation: PlayerObservation, reason: str, elapsed_ms: float
    ) -> DecisionResult:
        self.stats.fallbacks += 1
        fb = await self.fallback.decide(observation)
        return DecisionResult(
            action=fb.action,
            utterance=None,  # Never fabricate chat on fallback
            reasoning_summary=f"[兜底:{reason}] {fb.reasoning_summary or ''}".strip(),
            used_fallback=True,
            latency_ms=round(elapsed_ms, 2),
        )

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if not legal:
            raise ValueError("No legal actions provided to RealtimeLLMController.")

        self.stats.decisions += 1

        # Fast-path: only 1 legal move and no special highlight event -> save API latency/cost
        if self.skip_single_action and len(legal) == 1:
            self.stats.skipped_single_action += 1
            return DecisionResult(
                action=legal[0],
                utterance=None,
                reasoning_summary="唯一合法动作（自动跳过模型调用）",
                used_fallback=False,
                latency_ms=0.0,
            )

        is_highlight = any(
            a.action_type
            in (ActionType.HU, ActionType.GANG_AN, ActionType.GANG_BU, ActionType.GANG_MING)
            for a in legal
        )
        chat_allowed = self.chat_policy.can_speak(
            observation.turn_index, event_trigger=is_highlight
        )

        base_prompt = ObservationSerializer.serialize(
            observation,
            chat_allowed=chat_allowed,
            persona_context=self.chat_policy.persona_context(),
            rule_summary=self.rule_summary,
            context_mode=self.context_mode,
            ignore_table_chat=self.ignore_table_chat,
        )

        t0 = time.perf_counter()
        prompt = base_prompt
        last_error = ""
        total_prompt_tokens = 0
        total_completion_tokens = 0

        for attempt in range(self.max_retries + 1):
            elapsed_s = time.perf_counter() - t0
            remaining_budget = self.max_total_timeout_seconds - elapsed_s
            if remaining_budget <= 0:
                return await self._fallback_decide(
                    observation,
                    f"BudgetExceeded({last_error[:40]})",
                    elapsed_s * 1000.0,
                )

            if attempt > 0:
                self.stats.retries += 1
                if last_error.startswith("Transient:"):
                    backoff = min(self.retry_backoff_seconds * (2 ** (attempt - 1)), remaining_budget)
                    if backoff > 0:
                        await asyncio.sleep(backoff)
                    prompt = base_prompt
                else:
                    prompt = ObservationSerializer.build_retry_prompt(
                        base_prompt, last_error, len(legal)
                    )
            try:
                self.stats.llm_calls += 1
                per_call_timeout = min(self.profile.timeout_seconds, remaining_budget)
                resp = await self.client.complete_json(
                    system_prompt=self.system_prompt,
                    user_prompt=prompt,
                    model=self.profile.model,
                    temperature=self.profile.temperature,
                    timeout_seconds=per_call_timeout,
                )
                self.stats.total_latency_ms += resp.latency_ms
                self.stats.prompt_tokens += resp.prompt_tokens
                self.stats.completion_tokens += resp.completion_tokens
                total_prompt_tokens += resp.prompt_tokens
                total_completion_tokens += resp.completion_tokens

                idx = self._validate_action_index(resp.data, len(legal))
                utterance = self.chat_policy.sanitize_utterance(
                    resp.data.get("utterance"),
                    observation.turn_index,
                    chat_allowed=chat_allowed,
                )
                if utterance:
                    self.stats.chat_messages += 1

                reasoning = resp.data.get("reasoning_summary")
                if reasoning is not None:
                    reasoning = str(reasoning).strip()[:200]

                return DecisionResult(
                    action=legal[idx],
                    utterance=utterance,
                    reasoning_summary=reasoning,
                    used_fallback=False,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    token_usage={
                        "prompt_tokens": total_prompt_tokens,
                        "completion_tokens": total_completion_tokens,
                    },
                )
            except (TimeoutError, ConnectionError, OSError) as exc:
                last_error = f"Transient:{type(exc).__name__}"
            except (ValueError, TypeError, KeyError) as exc:
                last_error = str(exc)
            except Exception as exc:  # noqa: BLE001 — guarantee fallback on any provider SDK error
                return await self._fallback_decide(
                    observation,
                    f"ProviderError:{type(exc).__name__}",
                    (time.perf_counter() - t0) * 1000.0,
                )

        return await self._fallback_decide(
            observation,
            f"重试失败({last_error[:60]})",
            (time.perf_counter() - t0) * 1000.0,
        )
