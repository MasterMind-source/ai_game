"""Async OpenAI-compatible LLM client, URL/think/JSON hardening, profile models, and Mock client."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse, urlunparse

import yaml


@dataclass
class LLMResponse:
    """Normalized response from an LLM provider."""

    data: dict[str, Any]
    raw_text: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    json_mode_used: bool = True


@dataclass
class LLMProfile:
    """Model provider configuration (config YAML + local secret store)."""

    profile_id: str
    model: str
    base_url: str = "https://api.openai.com/v1"
    api_key_env: str = "LLM_API_KEY"
    api_key: str | None = field(default=None, repr=False)
    provider: str = "openai_compatible"
    name: str | None = None
    protocol: str = "openai-chat"
    temperature: float = 0.3
    timeout_seconds: float = 15.0
    fallback_strategy: str = "greedy_shanten"
    source: str = "config"

    def display_name(self) -> str:
        return self.name or self.profile_id

    def resolved_api_key(self) -> str | None:
        if self.api_key and self.api_key.strip():
            return self.api_key.strip()
        if self.api_key_env:
            val = os.environ.get(self.api_key_env, "").strip()
            if val:
                return val
        return None

    def is_key_configured(self) -> bool:
        if self.resolved_api_key():
            return True
        # Local Ollama / vLLM endpoints can run without an API key
        lower = (self.base_url or "").lower()
        return any(host in lower for host in ("localhost", "127.0.0.1", "0.0.0.0"))

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize profile metadata safely WITHOUT ever exposing plaintext api_key."""
        resolved = self.resolved_api_key()
        return {
            "profile_id": self.profile_id,
            "name": self.display_name(),
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url,
            "protocol": self.protocol,
            "api_key_env": self.api_key_env,
            "api_key_configured": self.is_key_configured(),
            "api_key_masked": mask_api_key(resolved),
            "temperature": self.temperature,
            "timeout_seconds": self.timeout_seconds,
            "fallback_strategy": self.fallback_strategy,
            "source": self.source,
            "is_mock": False,
        }


def mask_api_key(api_key: str | None) -> str | None:
    """Return a safe masked representation of an API key (e.g. sk-6***3297)."""
    if not api_key:
        return None
    clean = api_key.strip()
    if not clean:
        return None
    if len(clean) <= 4:
        return "***"
    if len(clean) <= 8:
        return f"{clean[:2]}***{clean[-2:]}"
    return f"{clean[:4]}***{clean[-4:]}"


class LLMClient(Protocol):
    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        temperature: float = 0.3,
        timeout_seconds: float = 15.0,
    ) -> LLMResponse:
        """Return a parsed JSON object wrapped in LLMResponse."""


_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")
_VERSION_PATH_RE = re.compile(r"/v\d+(?:[a-z0-9_-]*)?$", flags=re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think\b[^>]*>.*?</think>", flags=re.IGNORECASE | re.DOTALL)


def _expand_env(value: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        var_name = match.group(1)
        default_val = match.group(2) if match.group(2) is not None else ""
        return os.environ.get(var_name, default_val)

    return _ENV_PATTERN.sub(_repl, value)


def normalize_openai_base_url(base_url: str | None) -> tuple[str | None, str | None]:
    """Normalize an OpenAI-compatible base URL into (primary_url, optional_fallback_url).

    Examples:
      - https://www.aiwanwu.cc/v1 -> (https://www.aiwanwu.cc/v1, None)
      - https://ark.cn-beijing.volces.com/api/v3 -> (https://ark.cn-beijing.volces.com/api/v3, None)
      - https://api.zcapi.xyz -> (https://api.zcapi.xyz/v1, https://api.zcapi.xyz)
      - https://example.com/v1/chat/completions -> (https://example.com/v1, None)
    """
    if not base_url or not base_url.strip():
        return (None, None)

    cleaned = base_url.strip().rstrip("/")
    if cleaned.lower().endswith("/chat/completions"):
        cleaned = cleaned[: -len("/chat/completions")].rstrip("/")

    parsed = urlparse(cleaned)
    path = (parsed.path or "").rstrip("/")

    # Already ends with a version suffix like /v1, /api/v3, /v1beta
    if _VERSION_PATH_RE.search(path):
        normalized = urlunparse(parsed._replace(path=path))
        return (normalized, None)

    # No path at all (e.g. https://api.zcapi.xyz or https://api.deepseek.com):
    # prefer /v1 (standard OpenAI chat completions), keep raw root as 404 fallback.
    if not path:
        with_v1 = urlunparse(parsed._replace(path="/v1"))
        return (with_v1, cleaned)

    # Custom non-empty non-versioned path (e.g. https://proxy.example/openai):
    # keep as-is, with /v1 as fallback if 404.
    with_v1 = urlunparse(parsed._replace(path=f"{path}/v1"))
    return (cleaned, with_v1)


def strip_think_tags(raw_text: str) -> str:
    """Strip <think>...</think> reasoning blocks emitted by thinking models."""
    text = raw_text.strip()
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text).strip()
    # Handle truncated/unclosed leading think tag if a closing tag still exists
    if "</think>" in cleaned.lower():
        parts = re.split(r"</think>", cleaned, flags=re.IGNORECASE)
        cleaned = parts[-1].strip()
    # Handle unclosed <think> before a JSON block
    if cleaned.lower().startswith("<think"):
        brace_idx = cleaned.find("{")
        if brace_idx != -1:
            cleaned = cleaned[brace_idx:].strip()
    return cleaned


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly parse a JSON object from raw model output (strips <think>, markdown fences)."""
    text = strip_think_tags(raw_text)
    if not text:
        raise ValueError("Empty LLM response.")

    # 1. Direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Strip ```json ... ``` code fences (scan all fenced blocks)
    for fence_match in re.finditer(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE):
        inner = fence_match.group(1).strip()
        try:
            parsed = json.loads(inner)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # 3. Scan for valid JSON objects using raw_decode
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        start = text.find("{", pos)
        if start == -1:
            break
        try:
            obj, _ = decoder.raw_decode(text, start)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        pos = start + 1

    # 4. Final slice from first '{' to last '}'
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed

    raise ValueError(f"Could not extract JSON object from LLM output: {text[:160]!r}")


def load_llm_profiles(
    config_path: str | Path | None = None,
    *,
    secrets_path: str | Path | None = None,
    include_local_secrets: bool = True,
) -> dict[str, LLMProfile]:
    """Load LLM profiles from configs/ai_profiles.yaml merged with configs/llm_secrets.local.yaml."""
    repo_root = Path(__file__).resolve().parents[5]
    if config_path is None:
        config_path = repo_root / "configs" / "ai_profiles.yaml"

    profiles: dict[str, LLMProfile] = {}
    cfg_file = Path(config_path)
    if cfg_file.exists():
        with cfg_file.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

        for pid, spec in (raw.get("llm_profiles") or {}).items():
            if not isinstance(spec, dict):
                continue
            profiles[pid] = LLMProfile(
                profile_id=pid,
                name=str(spec.get("name") or pid),
                provider=str(spec.get("provider") or "openai_compatible"),
                model=_expand_env(str(spec.get("model", "gpt-4o-mini"))),
                base_url=_expand_env(str(spec.get("base_url", "https://api.openai.com/v1"))),
                api_key_env=str(spec.get("api_key_env", "LLM_API_KEY")),
                protocol=str(spec.get("protocol", "openai-chat")),
                temperature=float(spec.get("temperature", 0.3)),
                timeout_seconds=float(spec.get("timeout_seconds", 15.0)),
                fallback_strategy=str(spec.get("fallback_strategy", "greedy_shanten")),
                source="config",
            )

    if include_local_secrets:
        from majiang.players.realtime_llm.profile_store import load_local_secret_profiles

        local_profiles = load_local_secret_profiles(secrets_path)
        for pid, lprof in local_profiles.items():
            profiles[pid] = lprof

    return profiles


def _is_json_mode_unsupported_error(exc: Exception) -> bool:
    """Detect HTTP 400/422 or provider errors indicating response_format=json_object is unsupported."""
    status = getattr(exc, "status_code", None)
    msg = str(exc).lower()
    if status in (400, 422):
        return True
    return any(
        token in msg
        for token in (
            "response_format",
            "json_object",
            "not supported",
            "unsupported",
            "invalid_request_error",
        )
    )


def _is_not_found_error(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status == 404:
        return True
    msg = str(exc).lower()
    return "404" in msg or "not found" in msg


class OpenAICompatibleLLMClient:
    """Hardened async client compatible with OpenAI, DeepSeek, Qwen, Gemini, Volcengine, and Ollama."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        api_key_env: str = "LLM_API_KEY",
    ) -> None:
        from openai import AsyncOpenAI

        resolved_key = (
            (api_key.strip() if api_key else "")
            or os.environ.get(api_key_env, "").strip()
            or os.environ.get("OPENAI_API_KEY", "").strip()
        )
        if not resolved_key:
            # Local Ollama / vLLM endpoints often accept a dummy key
            resolved_key = "local-no-key"

        primary_url, fallback_url = normalize_openai_base_url(base_url)
        self.base_url = primary_url
        self._fallback_base_url = fallback_url
        self._api_key = resolved_key
        self._json_mode_supported = True
        self._client = AsyncOpenAI(api_key=resolved_key, base_url=primary_url, max_retries=0)
        self._fallback_client: Any | None = None

    def _get_fallback_client(self) -> Any | None:
        if not self._fallback_base_url:
            return None
        if self._fallback_client is None:
            from openai import AsyncOpenAI

            self._fallback_client = AsyncOpenAI(
                api_key=self._api_key,
                base_url=self._fallback_base_url,
                max_retries=0,
            )
        return self._fallback_client

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        temperature: float = 0.3,
        timeout_seconds: float = 15.0,
    ) -> LLMResponse:
        t0 = time.perf_counter()
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        async def _call(client_obj: Any, use_json_mode: bool) -> Any:
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
            }
            if use_json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            return await client_obj.chat.completions.create(**kwargs)

        async def _call_with_json_fallback(client_obj: Any) -> tuple[Any, bool]:
            if self._json_mode_supported:
                try:
                    resp = await asyncio.wait_for(_call(client_obj, True), timeout=timeout_seconds)
                    return resp, True
                except Exception as exc:
                    if _is_json_mode_unsupported_error(exc):
                        self._json_mode_supported = False
                        resp = await asyncio.wait_for(
                            _call(client_obj, False), timeout=timeout_seconds
                        )
                        return resp, False
                    raise
            resp = await asyncio.wait_for(_call(client_obj, False), timeout=timeout_seconds)
            return resp, False

        try:
            resp, used_json_mode = await _call_with_json_fallback(self._client)
        except Exception as exc:
            # If normalized /v1 URL returns 404 and we have a fallback base_url, retry once & promote it
            fb_client = self._get_fallback_client()
            if fb_client is not None and _is_not_found_error(exc):
                resp, used_json_mode = await _call_with_json_fallback(fb_client)
                self._client = fb_client
                self.base_url = self._fallback_base_url
                self._fallback_base_url = None
            else:
                raise

        latency_ms = (time.perf_counter() - t0) * 1000.0
        choice_msg = resp.choices[0].message
        raw_content = getattr(choice_msg, "content", None) or ""
        if isinstance(raw_content, list):
            # Some gateways return content blocks list
            raw_text = "".join(
                str(part.get("text", "")) if isinstance(part, dict) else str(part)
                for part in raw_content
            ).strip()
        else:
            raw_text = str(raw_content).strip()

        data = extract_json_object(raw_text)
        usage = getattr(resp, "usage", None)
        return LLMResponse(
            data=data,
            raw_text=raw_text,
            latency_ms=round(latency_ms, 2),
            prompt_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            completion_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            json_mode_used=used_json_mode,
        )


@dataclass
class MockLLMClient:
    """Deterministic mock LLM client for unit/integration testing and offline demos."""

    responses: list[dict[str, Any] | Exception] = field(default_factory=list)
    handler: Callable[[str, str], dict[str, Any] | str] | None = None
    simulated_delay_s: float = 0.0
    call_history: list[dict[str, Any]] = field(default_factory=list)

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        temperature: float = 0.3,
        timeout_seconds: float = 15.0,
    ) -> LLMResponse:
        t0 = time.perf_counter()
        self.call_history.append(
            {
                "model": model,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            }
        )
        if self.simulated_delay_s > 0:
            await asyncio.wait_for(
                asyncio.sleep(self.simulated_delay_s), timeout=timeout_seconds
            )

        if self.responses:
            item = self.responses.pop(0)
            if isinstance(item, Exception):
                raise item
            raw_text = json.dumps(item, ensure_ascii=False)
            data = item
        elif self.handler is not None:
            out = self.handler(system_prompt, user_prompt)
            if isinstance(out, str):
                raw_text = out
                data = extract_json_object(out)
            else:
                data = out
                raw_text = json.dumps(out, ensure_ascii=False)
        else:
            data = {"action_index": 0, "reasoning_summary": "mock default", "utterance": None}
            raw_text = json.dumps(data, ensure_ascii=False)

        latency_ms = (time.perf_counter() - t0) * 1000.0
        return LLMResponse(
            data=data,
            raw_text=raw_text,
            latency_ms=round(latency_ms, 2),
            prompt_tokens=max(1, len(user_prompt) // 4),
            completion_tokens=max(1, len(raw_text) // 4),
        )
