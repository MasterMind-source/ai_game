#!/usr/bin/env python3
"""Generate immutable model strategies and verify them in real process sandboxes.

Every generation request (including a fallback) consumes an audited attempt.
An explicit pending retry run adds a bounded allowance without erasing history.
All attempts receive the exact same frozen prompt, without repair hints or game feedback.
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import re
import shlex
import socket
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))
sys.path.insert(0, str(ROOT / "scripts"))

import httpx  # noqa: E402
from xiangqi_eval import smoke_strategy  # noqa: E402

API_DIR = Path("/home/master/data/api")
PROMPT = ROOT / "prompt/scripted_eval_xiangqi_v1.txt"
OUT = ROOT / "strategies/xiangqi_v1"
DATA = ROOT / "data/arena/xiangqi_v1"
KNOWN_SECRETS: set[str] = set()


@contextmanager
def generation_lock():
    """Prevent concurrent runs from overwriting attempts or double-charging a slot."""
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / ".generation.lock").open("a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another generation/smoke-only run is active") from None
        yield


def channel(env: str, protocol: str = "openai-chat", **kwargs: Any) -> dict[str, Any]:
    return {"env": env, "protocol": protocol, "max_tokens": 32768, "timeout": 900,
            "connect_timeout": 60, "read_timeout": 300, **kwargs}


ANTHROPIC = [channel("zc_cc", "anthropic", max_tokens=128000)]
GPT = [channel("zc", "openai-responses"), channel("ww")]
GEMINI = [channel("seven_gemini", max_tokens=32768)]
CHINA = [channel("zc_china")]
MODEL_REGISTRY: list[dict[str, Any]] = [
    {"slot": slot, "model": model, "stage": stage, "channels": channels}
    for slot, model, stage, channels in [
        ("claude_fable_5_2", "claude-fable-5-2", "pilot", ANTHROPIC),
        ("gpt_6_2_astra", "gpt-6.2-astra", "pilot", GPT),
        ("gemini_4_carbon", "gemini-4-carbon", "pilot", GEMINI),
        ("ds_v4_pro", "deepseek-v4-pro", "pilot", CHINA),
        ("claude_opus_5_5", "claude-opus-5-5", "stage2", ANTHROPIC),
        ("claude_sonnet_5_5", "claude-sonnet-5-5", "stage2", ANTHROPIC),
        ("gpt_6_2_sol", "gpt-6.2-sol", "stage2", GPT),
        ("gpt_6_1_terra", "gpt-6.1-terra", "stage2", GPT),
        ("gemini_4_neon", "gemini-4-neon", "stage2", GEMINI),
        ("gemini_4_hydrogen", "gemini-4-hydrogen", "stage2", GEMINI),
        ("ds_flash", "deepseek-flash", "stage2", CHINA + [channel("ds")]),
        ("glm_5_3", "glm-5.3", "stage2", CHINA),
        ("kimi_k3", "kimi-k3", "stage2", [channel(
            "zc_china", extra_body={"thinking": {"type": "disabled"}},
            thinking_mode="disabled_unverified")]),
        ("qwen_3_8_max", "qwen3.8-max", "stage2", [channel(
            "zc_china", max_tokens=65536, extra_body={"enable_thinking": False},
            thinking_mode="disabled_verified_by_probe")]),
        ("minimax_m3", "minimax-m3", "stage2", [channel("zc_china", max_tokens=65536)]),
        ("doubao_seed_2_1_pro", "doubao-seed-2-1-pro-260915", "doubao",
         [channel("doubao", "openai-responses")]),
        ("doubao_seed_2_1_turbo", "doubao-seed-2-1-turbo-260628", "doubao",
         [channel("doubao", "openai-responses")]),
    ]
]


def redact_secrets(value: str) -> str:
    text = str(value)
    for secret in sorted(KNOWN_SECRETS, key=len, reverse=True):
        text = re.sub(re.escape(secret), "[REDACTED]", text)
    text = re.sub(r"(?i)\bBearer\s+[^\s\"'<>;,}]+", "Bearer [REDACTED]", text)
    text = re.sub(r"\b(?:sk-(?:ant-)?[A-Za-z0-9_-]{6,}|AIza[A-Za-z0-9_-]{20,})",
                  "[REDACTED]", text)
    return re.sub(
        r'''(?ix)((?:api[_-]?key|access[_-]?token|authorization|x-api-key|x-goog-api-key)
        ["']?\s*[:=]\s*["']?)([^\s"',;}]+)''', r"\1[REDACTED]", text)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    def clean(item: Any) -> Any:
        if isinstance(item, str):
            return redact_secrets(item)
        if isinstance(item, dict):
            return {redact_secrets(str(k)): (
                "[REDACTED]" if re.fullmatch(
                    r"(?i)(api[_-]?key|access[_-]?token|authorization|x-api-key|x-goog-api-key)", str(k))
                else clean(v)) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(v) for v in item]
        return item
    safe = json.dumps(clean(value), ensure_ascii=False, indent=2)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(safe + "\n", encoding="utf-8")
    temp.replace(path)


def load_env(env_name: str) -> dict[str, str]:
    if not re.fullmatch(r"[a-zA-Z0-9_]+", env_name):
        raise ValueError("Invalid env name")
    path = API_DIR / f"{env_name}.env"
    if path.stat().st_mode & 0o077:
        path.chmod(0o600)
    data = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().removeprefix("export ")
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        parts = shlex.split(value, comments=True)
        data[name.strip()] = " ".join(parts)
    key = data.get("API_KEY", "")
    if key:
        KNOWN_SECRETS.add(key)
    base = urlsplit(data.get("API_BASE_URL", ""))
    if not key or base.scheme != "https" or not base.hostname or base.username or base.query:
        raise ValueError(f"Incomplete or untrusted configuration: {env_name}.env")
    return data


def extract_python_code(raw_text: str) -> str:
    # Strip reasoning outside the source only; never alter strings/comments inside code.
    fence = raw_text.find("```")
    prefix, rest = (raw_text[:fence], raw_text[fence:]) if fence >= 0 else (raw_text, "")
    if fence < 0:
        match = re.match(r"\s*<think>.*?</think>\s*", prefix, flags=re.S | re.I)
        cleaned = prefix[match.end():] if match else prefix
    else:
        cleaned = re.sub(r"<think>.*?</think>", "", prefix, flags=re.S | re.I) + rest
    if re.match(r"\s*<think>", cleaned, re.I):
        raise ValueError("Unclosed think block / truncated response")
    blocks = re.findall(r"^[ \t]*```([\w-]*)[ \t]*\r?\n(.*?)^[ \t]*```[ \t]*$",
                        cleaned, re.S | re.I | re.M)
    candidates = [b for language, b in blocks if language.lower() in ("", "py", "python")
                  and re.search(r"^class\s+Strategy\b", b, re.M)]
    if candidates:
        return max(candidates, key=len)  # preserve every byte inside the selected code fence
    if not blocks and "```" not in cleaned and re.search(r"^class\s+Strategy\b", cleaned, re.M):
        return cleaned
    raise ValueError("No complete Python Strategy code block")


class GenerationFailure(Exception):
    def __init__(self, reason: str, *, raw: str = "", retryable: bool = True,
                 diagnostics: dict[str, Any] | None = None) -> None:
        super().__init__(redact_secrets(reason))
        self.raw = raw
        self.retryable = retryable
        self.diagnostics = diagnostics or {}


def endpoint(base: str, suffix: str, *, version: str = "v1") -> str:
    base = base.rstrip("/")
    if base.endswith(suffix):
        return base
    return f"{base}/{suffix}" if re.search(r"/v\d+(?:beta)?$", base) else f"{base}/{version}/{suffix}"


def build_request(cfg: dict[str, str], model: str, ch: dict[str, Any], prompt: str
                  ) -> tuple[str, dict[str, str], dict[str, Any]]:
    protocol = ch.get("protocol", cfg.get("API_PROTOCOL", "openai-chat"))
    base, key = cfg["API_BASE_URL"], cfg["API_KEY"]
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    tokens = ch["max_tokens"]
    if protocol == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
        return endpoint(base, "messages"), headers, {
            "model": model, "max_tokens": tokens, "stream": True,
            "messages": [{"role": "user", "content": prompt}],
        }
    if protocol == "gemini":
        headers["x-goog-api-key"] = key
        return endpoint(base, f"models/{model}:streamGenerateContent", version="v1beta") + "?alt=sse", headers, {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": tokens},
        }
    headers["Authorization"] = f"Bearer {key}"
    if protocol == "openai-responses":
        return endpoint(base, "responses"), headers, {
            "model": model, "input": prompt, "stream": True,
            "max_output_tokens": tokens, "reasoning": {"effort": "medium"},
        }
    if protocol != "openai-chat":
        raise ValueError("Unsupported protocol")
    payload = {
        "model": model, "messages": [{"role": "user", "content": prompt}],
        "max_tokens": tokens, "stream": True,
    }
    extra = ch.get("extra_body", {})
    if not isinstance(extra, dict) or payload.keys() & extra.keys():
        raise ValueError("extra_body must be an object without core request fields")
    return endpoint(base, "chat/completions"), headers, {**payload, **extra}


def parse_event(obj: dict[str, Any], protocol: str, *, has_text: bool = False,
                diagnostics: dict[str, Any] | None = None) -> tuple[str, str | None]:
    if obj.get("error") or obj.get("type") in ("error", "response.failed"):
        raise GenerationFailure("Provider stream error")
    if protocol == "anthropic":
        delta = obj.get("delta", {})
        text = delta.get("text", "") if delta.get("type") == "text_delta" else ""
        if obj.get("type") == "content_block_start":
            block = obj.get("content_block", {})
            text = block.get("text", "") if block.get("type") == "text" else ""
        return text, delta.get("stop_reason")
    if protocol == "gemini":
        candidates = obj.get("candidates", [])
        if not candidates:
            return "", None
        candidate = candidates[0]
        return "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", [])
                       if not p.get("thought")), candidate.get("finishReason")
    if protocol == "openai-responses":
        kind = obj.get("type")
        if kind == "response.output_text.delta":
            return obj.get("delta", ""), None
        if kind in ("response.completed", "response.incomplete"):
            response = obj.get("response", {})
            if kind == "response.incomplete":
                return "", response.get("incomplete_details", {}).get("reason") or "incomplete"
            text = "" if has_text else "".join(
                part.get("text", "") for item in response.get("output", [])
                for part in item.get("content", []) if part.get("type") == "output_text"
            )
            return text, response.get("status", "completed")
        return "", None
    choices = obj.get("choices", [])
    if not choices:
        return "", None
    choice = choices[0]
    delta = choice.get("delta", {})
    if diagnostics is not None:
        reasoning = delta.get("reasoning_content") or delta.get("reasoning") or ""
        diagnostics["reasoning_chars"] = diagnostics.get("reasoning_chars", 0) + len(reasoning)
    return delta.get("content") or "", choice.get("finish_reason")


async def call_model(model: str, ch: dict[str, Any], prompt: str, *,
                     transport: httpx.AsyncBaseTransport | None = None,
                     require_complete: bool = True) -> dict[str, Any]:
    cfg = load_env(ch["env"])
    url, headers, payload = build_request(cfg, model, ch, prompt)
    protocol = ch.get("protocol", cfg.get("API_PROTOCOL", "openai-chat"))
    chunks: list[str] = []
    start = time.monotonic()
    total = float(ch.get("timeout", 900))
    diag: dict[str, Any] = {
        "http_status": None, "ttft_ms": None, "received_chars": 0, "reasoning_chars": 0,
        "first_event_ms": None, "finish_reason": None, "complete_end_marker": False,
        "transport_events": {}, "timeout": total,
        "connect_timeout": float(ch.get("connect_timeout", 60)),
        "read_timeout": float(ch.get("read_timeout", 300)),
    }

    async def trace(name: str, info: dict[str, Any]) -> None:
        # Record only event names/timing, never headers, URLs, or exception messages.
        if any(part in name for part in ("connect_tcp", "start_tls")):
            diag["transport_events"][name] = round((time.monotonic() - start) * 1000, 1)

    def consume(value: str) -> None:
        if diag["first_event_ms"] is None:
            diag["first_event_ms"] = round((time.monotonic() - start) * 1000, 1)
        if value == "[DONE]":
            diag["done_marker_received"] = True
            return
        obj = json.loads(value)
        text, reason = parse_event(obj, protocol, has_text=bool(chunks), diagnostics=diag)
        if text:
            if diag["ttft_ms"] is None:
                diag["ttft_ms"] = round((time.monotonic() - start) * 1000, 1)
            chunks.append(text)
            diag["received_chars"] += len(text)
        if reason:
            diag["finish_reason"] = reason
        if obj.get("type") == "message_stop":
            diag["message_stop_received"] = True

    try:
        # Authentication stays on the configured endpoint; each request gets a fresh pool.
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(total, connect=diag["connect_timeout"], read=diag["read_timeout"]),
            follow_redirects=False, trust_env=True, transport=transport,
        ) as client:
            async with asyncio.timeout(total):
                async with client.stream("POST", url, headers=headers, json=payload,
                                         extensions={"trace": trace}) as response:
                    diag["http_status"] = response.status_code
                    diag["headers_ms"] = round((time.monotonic() - start) * 1000, 1)
                    if response.status_code != 200:
                        # Never log provider response bodies or request headers.
                        raise GenerationFailure(f"HTTP {response.status_code}", retryable=(
                            response.status_code in (408, 429) or response.status_code >= 500))
                    if "text/event-stream" not in response.headers.get("content-type", ""):
                        obj = json.loads(await response.aread())
                        if obj.get("error"):
                            raise GenerationFailure("Provider response error")
                        if protocol == "anthropic":
                            text = "".join(p.get("text", "") for p in obj.get("content", [])
                                           if p.get("type") == "text")
                            reason = obj.get("stop_reason")
                        elif protocol == "openai-responses":
                            text = "".join(p.get("text", "") for item in obj.get("output", [])
                                           for p in item.get("content", []) if p.get("type") == "output_text")
                            reason = obj.get("status")
                        elif protocol == "gemini":
                            text, reason = parse_event(obj, protocol)
                        else:
                            choice = obj.get("choices", [{}])[0]
                            text, reason = parse_event({"choices": [{
                                "delta": choice.get("message", {}),
                                "finish_reason": choice.get("finish_reason"),
                            }]}, protocol, diagnostics=diag)
                        chunks.append(text)
                        diag.update(finish_reason=reason, received_chars=len(text),
                                    ttft_ms=round((time.monotonic() - start) * 1000, 1) if text else None)
                    else:
                        data: list[str] = []
                        async for line in response.aiter_lines():
                            if line.startswith("data:"):
                                data.append(line[5:].lstrip())
                            elif not line and data:
                                value = "\n".join(data)
                                data.clear()
                                consume(value)
                                if value == "[DONE]" or diag["finish_reason"]:
                                    break
                        if data:
                            consume("\n".join(data))
        complete = {"stop", "end_turn", "stop_sequence", "completed"}
        finish = str(diag["finish_reason"]).lower()
        diag["complete_end_marker"] = finish in complete
        # A small probe may exhaust its token budget, which still proves a complete exchange.
        diag["terminal_marker_received"] = diag["finish_reason"] is not None
        if require_complete and (not chunks or not diag["complete_end_marker"]):
            raise GenerationFailure(f"Incomplete output: finish_reason={diag['finish_reason']}")
        if not require_complete and not diag["terminal_marker_received"]:
            raise GenerationFailure("Incomplete probe: no terminal marker")
    except (GenerationFailure, TimeoutError, httpx.HTTPError, ValueError, KeyError,
            AttributeError, IndexError, TypeError) as exc:
        diag["generation_ms"] = round((time.monotonic() - start) * 1000, 1)
        diag["received_chars"] = len("".join(chunks))
        if isinstance(exc, GenerationFailure):
            failure = exc
        else:
            reason = f"TotalTimeout({total:g}s)" if isinstance(exc, TimeoutError) else type(exc).__name__
            failure = GenerationFailure(reason)
        diag["error_type"] = type(exc).__name__ if not isinstance(exc, TimeoutError) else "TotalTimeout"
        cause = exc
        while cause.__cause__ is not None:
            cause = cause.__cause__
        diag["root_error_type"] = type(cause).__name__
        failure.raw = "".join(chunks)
        failure.diagnostics.update(diag)
        raise failure from None
    return {"raw": "".join(chunks), **diag,
            "generation_ms": round((time.monotonic() - start) * 1000, 1),
            "env": ch["env"], "protocol": protocol, "model": model}


async def check_connectivity(spec: dict[str, Any], ch: dict[str, Any]) -> dict[str, Any]:
    """One tiny request; store only safe transport metadata, never response text."""
    result: dict[str, Any] = {
        "slot": spec["slot"], "model": spec["model"], "env": ch["env"],
        "protocol": ch["protocol"], "checked_at": datetime.now(UTC).isoformat(),
    }
    try:
        cfg = load_env(ch["env"])
    except (OSError, ValueError) as exc:
        return {**result, "status": "FAIL", "eligible_for_generation": False,
                "error_type": type(exc).__name__, "reason": "Local channel configuration unavailable"}
    host = urlsplit(cfg["API_BASE_URL"]).hostname
    proxies = getproxies()
    result.update(trust_env=True, proxy_types_configured=sorted(proxies), tls_verify=True,
                  fresh_connection_pool=True,
                  proxy_active=not proxy_bypass(host) and bool(proxies.get("https") or proxies.get("all")))
    dns_start = time.monotonic()
    try:
        addresses = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, 443, type=socket.SOCK_STREAM), timeout=ch["connect_timeout"])
        result["dns"] = {"status": "PASS", "address_count": len(addresses),
                         "ms": round((time.monotonic() - dns_start) * 1000, 1)}
    except (OSError, TimeoutError) as exc:
        result["dns"] = {"status": "FAIL", "error_type": type(exc).__name__}
        # A configured proxy can resolve the provider remotely, so still test the API.
    try:
        response = await call_model(spec["model"], {**ch, "max_tokens": 16}, "Reply OK",
                                    require_complete=False)
        response.pop("raw", None)
        result.update(status="PASS", eligible_for_generation=True, **response)
    except GenerationFailure as exc:
        result.update(status="FAIL", reason=str(exc), **exc.diagnostics)
        status = exc.diagnostics.get("http_status")
        # Slow first text / interrupted streams still merit one full-budget generation.
        result["eligible_for_generation"] = status == 200 or str(exc).startswith((
            "ReadTimeout", "TotalTimeout", "RemoteProtocolError"))
    return result


async def probe_thinking(spec: dict[str, Any], ch: dict[str, Any], *,
                         checkpoint: Callable[[dict[str, Any]], None] | None = None
                         ) -> dict[str, Any]:
    """Bounded probes only; never persist reasoning or use this prompt for generation."""
    candidates = [{"thinking": {"type": "disabled"}}, {"enable_thinking": False}]
    if spec["slot"] == "qwen_3_8_max":
        candidates.reverse()
    elif spec["slot"] != "kimi_k3":
        raise ValueError("Thinking probes are limited to Kimi and Qwen")
    candidates += [{"reasoning_effort": "none"}, {"reasoning_effort": "low"}]
    result: dict[str, Any] = {
        "slot": spec["slot"], "model": spec["model"], "env": ch["env"],
        "checked_at": datetime.now(UTC).isoformat(), "max_tokens": 64,
        "prompt": "Output one line: print(1)", "checks": [], "confirmed_disabled": False,
        "full_attempt_limit": 1,
    }
    for extra in candidates:
        check: dict[str, Any] = {"extra_body": extra}
        try:
            response = await call_model(spec["model"], {
                **ch, "extra_body": extra, "max_tokens": 64,
                "timeout": min(ch["timeout"], 120),
                "read_timeout": min(ch["read_timeout"], 60),
            }, result["prompt"], require_complete=False)
            content = response.pop("raw")
            check.update(response, status="PASS", has_content=bool(content.strip()))
        except GenerationFailure as exc:
            check.update(exc.diagnostics, status="FAIL", reason=str(exc),
                         has_content=bool(exc.raw.strip()))
        confirmed = (check.get("http_status") == 200 and check["status"] == "PASS"
                     and check.get("reasoning_chars") == 0 and check["has_content"])
        result["checks"].append(check)
        if confirmed:
            result.update(confirmed_disabled=True, selected_extra_body=extra,
                          full_attempt_limit=2, thinking_mode="disabled_verified_by_probe")
        if checkpoint:
            checkpoint(result)
        if confirmed:
            break
    if not result["confirmed_disabled"]:
        accepted = [c for c in result["checks"] if c.get("http_status") == 200]
        best = min(accepted, key=lambda c: (not c["has_content"], c.get("reasoning_chars", 0))) if accepted else result["checks"][0]
        result.update(selected_extra_body=best["extra_body"], thinking_mode="disabled_unverified")
        if checkpoint:
            checkpoint(result)
    return result


SELFTEST_SOURCE = '''from xiangqi.players.base import BaseXiangqiStrategy, DecisionResult

class Strategy(BaseXiangqiStrategy):
    def choose_move(self, observation, deadline_monotonic):
        return DecisionResult(move=observation.legal_moves[0])
'''


async def run_selftest() -> dict[str, Any]:
    variants = {
        "valid": SELFTEST_SOURCE,
        "infinite_loop": SELFTEST_SOURCE.replace("return DecisionResult(move=observation.legal_moves[0])", "while True: pass"),
        "forbidden_import": "import os\n" + SELFTEST_SOURCE,
        "illegal_move": SELFTEST_SOURCE.replace("observation.legal_moves[0]", "-1"),
    }
    tests = {}
    with tempfile.TemporaryDirectory(prefix="xiangqi_stage0_") as directory:
        for name, source in variants.items():
            path = Path(directory) / f"{name}.py"
            path.write_text(source, encoding="utf-8")
            smoke = await smoke_strategy(path)
            expected = "PASS" if name == "valid" else "FAIL"
            tests[name] = {"status": "PASS" if smoke["status"] == expected else "FAIL",
                           "expected": expected, "smoke": smoke}
    result = {"status": "PASS" if all(t["status"] == "PASS" for t in tests.values()) else "FAIL",
              "api_calls": 0, "tests": tests}
    write_json(DATA / "reports/stage0_selftest.json", result)
    count = sum(t["status"] == "PASS" for t in tests.values())
    print(f"Stage 0 {result['status']}: {count}/{len(tests)} checks, API calls=0", flush=True)
    return result


def freeze_prompt(digest: str) -> None:
    path = ROOT / "prompt/prompt_sha256.json"
    if path.exists() and json.loads(path.read_text())["prompt_sha256"] != digest:
        raise ValueError("Frozen prompt hash mismatch")
    if not path.exists():
        write_json(path, {"prompt_file": str(PROMPT.relative_to(ROOT)), "prompt_sha256": digest})


def archive(slot: str, attempt: int, raw: str, source: str | None) -> dict[str, str]:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    folder = DATA / "replaced_buggy"
    folder.mkdir(parents=True, exist_ok=True)
    prefix = folder / f"{slot}_{stamp}_attempt{attempt}"
    files = {}
    for suffix, value in ((".txt", raw), (".py", source)):
        if value is None:
            continue
        # Preserve source verbatim; never redact or patch AI strategy code.
        if any(key in value for key in KNOWN_SECRETS):
            raise ValueError("Credential detected in model output; refusing persistence")
        path = prefix.with_suffix(suffix)
        path.write_text(value, encoding="utf-8")
        files[suffix] = str(path.relative_to(ROOT))
    return files


async def generate_one(spec: dict[str, Any], prompt: str, digest: str, max_retries: int,
                       smoke_only: bool, previous: dict[str, Any],
                       checkpoint: Callable[[dict[str, Any]], None] | None = None, *,
                       extra_attempts: int = 0) -> dict[str, Any]:
    slot = spec["slot"]
    path = OUT / f"{slot}.py"
    record = {"slot": slot, "model": spec["model"], "stage": spec["stage"],
              "prompt_sha256": digest, "status": "FAIL",
              "attempts": list(previous.get("attempts", [])),
              "prompt_ambiguity": "No confirmed ambiguity; runtime failures are recorded without attributing cause."}
    if previous.get("prompt_sha256") not in (None, digest):
        return {**previous, "status": "FAIL", "error": "Prior generation used a different prompt hash"}
    if previous.get("status") == "PASS" and not smoke_only:
        return previous
    if path.exists() or smoke_only:
        if not path.is_file() and smoke_only:
            return {**record, "error": "Existing strategy missing for --smoke-only"}
        if path.is_file():
            smoke = await smoke_strategy(path)
            source = path.read_text(encoding="utf-8")
            return {**previous, **record, "status": smoke["status"], "smoke": smoke,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "lines": len(source.splitlines()), "path": str(path.relative_to(ROOT)),
                    "attempts": previous.get("attempts", []),
                    "provenance_prompt_sha256": previous.get("prompt_sha256"),
                    "mode": "smoke_only" if smoke_only else "resume_smoke"}
    OUT.mkdir(parents=True, exist_ok=True)
    record["attempts"] = list(previous.get("attempts", []))
    limit = len(record["attempts"]) + extra_attempts if extra_attempts else max_retries + 1
    if len(record["attempts"]) >= limit:
        return {**previous, **record, "error": "Generation attempt budget exhausted"}
    for attempt in range(len(record["attempts"]) + 1, limit + 1):
        ch = spec["channels"][min(attempt - 1, len(spec["channels"]) - 1)]
        raw, source = "", None
        entry: dict[str, Any] = {"attempt": attempt, "env": ch["env"], "protocol": ch["protocol"],
                                 "requested_at": datetime.now(UTC).isoformat()}
        if ch.get("extra_body"):
            entry.update(extra_body=ch["extra_body"],
                         thinking_mode=ch.get("thinking_mode", "explicit_request"))
        entry["status"] = "REQUESTED"
        record["status"] = "RUNNING"
        record["attempts"].append(entry)
        if checkpoint:
            checkpoint(record)
        retryable = True
        print(f"{slot}: generation attempt {attempt}/{limit} ({ch['protocol']})", flush=True)
        try:
            generated = await call_model(spec["model"], ch, prompt)
            raw = generated.pop("raw")
            entry.update(generated)
            entry["response_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            try:
                source = extract_python_code(raw)
            except ValueError as exc:
                raise GenerationFailure(str(exc), raw=raw) from None
            if any(key in source for key in KNOWN_SECRETS):
                raise GenerationFailure("Credential detected in output", retryable=False)
            # All untrusted code, including failed drafts, stays byte-for-byte intact.
            with tempfile.TemporaryDirectory(prefix=f"xiangqi_{slot}_") as directory:
                draft = Path(directory) / f"{slot}.py"
                draft.write_text(source, encoding="utf-8")
                smoke = await smoke_strategy(draft)
            entry["smoke"] = smoke
            record.update(smoke=smoke, lines=len(source.splitlines()),
                          sha256=hashlib.sha256(source.encode("utf-8")).hexdigest())
            if smoke["status"] != "PASS":
                raise GenerationFailure("AST/L1/L2 smoke failure", raw=raw)
            path.write_text(source, encoding="utf-8")
            record.update(status="PASS", smoke=smoke,
                          sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                          lines=len(source.splitlines()), path=str(path.relative_to(ROOT)))
            entry["status"] = "PASS"
            if checkpoint:
                checkpoint(record)
            return record
        except GenerationFailure as exc:
            raw = exc.raw or raw
            entry.update(status="FAIL", reason=str(exc), diagnostics=exc.diagnostics)
            if "reasoning_chars" in exc.diagnostics:
                entry["reasoning_chars"] = exc.diagnostics["reasoning_chars"]
            next_channel = attempt < len(spec["channels"])
            retryable = exc.retryable or (next_channel and str(exc).startswith("HTTP "))
        except (OSError, ValueError) as exc:
            entry.update(status="FAIL", reason=f"Local configuration/I/O: {type(exc).__name__}")
            retryable = False
        except Exception as exc:
            # Keep one unexpected provider/evaluator exception from aborting the batch.
            # Record only its type here; exception text may contain sensitive response data.
            entry.update(status="FAIL", reason=f"Unexpected generation/smoke error: {type(exc).__name__}")
            retryable = False
        record["status"] = "PENDING" if extra_attempts else "FAIL"
        try:
            entry["archive"] = archive(slot, attempt, raw, source)
        except (OSError, ValueError) as exc:
            entry["archive_error"] = redact_secrets(str(exc))
            retryable = False
        if checkpoint:
            checkpoint(record)
        print(f"{slot}: attempt {attempt} FAIL ({redact_secrets(entry['reason'])})", flush=True)
        if not retryable:
            break
    return record


async def async_main(args: argparse.Namespace) -> int:
    prompt_bytes = PROMPT.read_bytes()
    digest = hashlib.sha256(prompt_bytes).hexdigest()
    if args.freeze_prompt:
        freeze_prompt(digest)
        print(f"Frozen prompt SHA-256: {digest}", flush=True)
        return 0
    if args.stage == "selftest":
        return 0 if (await run_selftest())["status"] == "PASS" else 1
    prompt = prompt_bytes.decode("utf-8")
    frozen = ROOT / "prompt/prompt_sha256.json"
    if frozen.exists() and json.loads(frozen.read_text())["prompt_sha256"] != digest:
        raise ValueError("Frozen prompt changed")
    selected = [m for m in MODEL_REGISTRY if args.stage == m["stage"]
                or (args.stage == "all" and (m["stage"] != "doubao" or args.slots))]
    if args.slots:
        slots = list(dict.fromkeys(slot.strip() for slot in args.slots.split(",")))
        by_slot = {m["slot"]: m for m in selected}
        if any(slot not in by_slot for slot in slots):
            raise ValueError("Unknown slots or slots outside selected stage")
        selected = [by_slot[slot] for slot in slots]
    meta_path = DATA / "gen_meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"models": {}}
    if args.retry_pending:
        selected = [m for m in selected if meta["models"].get(m["slot"], {}).get("status") == "PENDING"]
    selected = [{**m, "channels": [{**ch, "timeout": args.timeout,
                  "connect_timeout": args.connect_timeout, "read_timeout": args.read_timeout,
                  **({"extra_body": args.extra_body, "thinking_mode": "explicit_request"}
                     if args.extra_body is not None else {})}
                 for ch in m["channels"]]} for m in selected]
    if args.probe_thinking:
        if not selected or any(m["slot"] not in ("kimi_k3", "qwen_3_8_max") for m in selected):
            raise ValueError("Select only kimi_k3 and/or qwen_3_8_max for thinking probes")
        report_path = DATA / "reports/thinking_disabled_probe.json"
        report = json.loads(report_path.read_text()) if report_path.exists() else {"runs": []}
        run: dict[str, Any] = {"started_at": datetime.now(UTC).isoformat(), "models": {}}
        report["runs"].append(run)
        for spec in selected:
            def save_probe(result: dict[str, Any]) -> None:
                run["models"][result["slot"]] = result
                write_json(report_path, report)
            result = await probe_thinking(spec, spec["channels"][0], checkpoint=save_probe)
            print(redact_secrets(json.dumps(result, ensure_ascii=False)), flush=True)
        return 0
    if args.check_connectivity:
        checks = []
        for spec in selected:
            for ch in spec["channels"]:
                result = await check_connectivity(spec, ch)
                checks.append(result)
                write_json(DATA / "reports/pending_connectivity.json", {"checks": checks})
                print(redact_secrets(json.dumps(result, ensure_ascii=False)), flush=True)
        return int(any(not c["eligible_for_generation"] for c in checks))
    if args.resume and meta.get("prompt_sha256") != digest:
        raise ValueError("Cannot resume: prior run prompt hash differs")
    meta.update(prompt_sha256=digest, updated_at=datetime.now(UTC).isoformat())
    meta.setdefault("fairness", {}).update(max_retries=args.max_retries, prompt_feedback=False,
                                           manual_strategy_edits=False)
    if args.retry_pending:
        meta.setdefault("retry_runs", []).append({
            "started_at": datetime.now(UTC).isoformat(), "slots": [m["slot"] for m in selected],
            "extra_attempts": args.extra_attempts, "timeout": args.timeout,
            "connect_timeout": args.connect_timeout, "read_timeout": args.read_timeout})
    failed = False
    # Sequential smoke evaluation avoids CPU contention corrupting the timing gate.
    for spec in selected:
        slot = spec["slot"]
        def checkpoint(record: dict[str, Any], model_slot: str = slot) -> None:
            meta["models"][model_slot] = record
            write_json(meta_path, meta)
        record = await generate_one(spec, prompt, digest, args.max_retries, args.smoke_only,
                                    meta["models"].get(slot, {}), checkpoint,
                                    extra_attempts=args.extra_attempts if args.retry_pending else 0)
        if record["status"] != "PASS":
            attempts = record.get("attempts", [])
            last = attempts[-1] if attempts else {}
            record.update(status="PENDING", reason=last.get("reason") or record.get("error"),
                          archive=last.get("archive"))
        else:
            for key in ("error", "reason", "archive"):
                record.pop(key, None)
        checkpoint(record)
        smoke = record.get("smoke", {})
        avg = f"{smoke['avg_ms']:.3f}ms" if smoke.get("measured_game_moves", smoke.get("avg_ms")) else "N/A"
        p99 = f"{smoke['p99_ms']:.3f}ms" if smoke.get("measured_game_moves", smoke.get("avg_ms")) else "N/A"
        print(f"{slot}: {record['status']} L1={smoke.get('l1', {}).get('status', 'N/A')} "
              f"L2={smoke.get('l2', {}).get('status', 'N/A')} lines={record.get('lines', 0)} "
              f"avg={avg} p99={p99} "
              f"tech_tags={','.join(smoke.get('tech_tags', []))}", flush=True)
        failed |= record["status"] != "PASS"
    if args.stage == "pilot" or args.resume:
        write_pilot_report(meta)
    return int(failed)


def write_pilot_report(meta: dict[str, Any]) -> None:
    rows = []
    for spec in MODEL_REGISTRY:
        if spec["stage"] != "pilot":
            continue
        record = meta["models"].get(spec["slot"], {})
        smoke = record.get("smoke", {})
        rows.append({"model": spec["slot"], "status": record.get("status", "NOT_RUN"),
                     "l1": smoke.get("l1", {}).get("status", "NOT_RUN"),
                     "l2": smoke.get("l2", {}).get("status", "NOT_RUN"),
                     "lines": record.get("lines"), "avg_ms": smoke.get("avg_ms"),
                     "p99_ms": smoke.get("p99_ms"), "tech_tags": smoke.get("tech_tags", []),
                     "attempts": len(record.get("attempts", [])),
                     "prompt_ambiguity": record.get("prompt_ambiguity", "NOT_RUN")})
    target = DATA / "reports/stage1_pilot"
    write_json(target.with_suffix(".json"), {"prompt_sha256": meta["prompt_sha256"],
                                             "models": rows})
    lines = ["# Stage 1 Pilot 体检", "", f"Prompt SHA-256: {meta['prompt_sha256']}", "",
             "| 模型 | 状态 L1/L2 | 行数 | 均步/P99 ms | 技术标签（AST 启发式） | 尝试数 | 提示词歧义 |",
             "|---|---|---|---|---|---|---|"]
    for row in rows:
        lines.append(f"| {row['model']} | {row['status']} {row['l1']}/{row['l2']} | "
                     f"{row['lines']} | {row['avg_ms']}/{row['p99_ms']} | "
                     f"{', '.join(row['tech_tags'])} | {row['attempts']} | {row['prompt_ambiguity']} |")
    target.with_suffix(".md").write_text(redact_secrets("\n".join(lines) + "\n"), encoding="utf-8")


def positive_seconds(value: str) -> float:
    number = float(value)
    if not 0 < number < float("inf"):
        raise argparse.ArgumentTypeError("Timeout must be a positive finite number")
    return number


def extra_body_json(value: str) -> dict[str, Any]:
    try:
        extra = json.loads(value)
    except ValueError:
        raise argparse.ArgumentTypeError("extra_body must be valid JSON") from None
    if not isinstance(extra, dict) or {"model", "messages", "max_tokens", "stream"} & extra.keys():
        raise argparse.ArgumentTypeError("extra_body must be an object without core request fields")
    return extra


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=["selftest", "pilot", "stage2", "doubao", "all"], default="pilot")
    parser.add_argument("--slots")
    parser.add_argument("--smoke-only", action="store_true")
    parser.add_argument("--resume", action="store_true",
                        help="Re-run smoke on saved strategies and generate only missing slots")
    parser.add_argument("--freeze-prompt", action="store_true")
    parser.add_argument("--max-retries", type=int, choices=range(3), default=2)
    parser.add_argument("--timeout", type=positive_seconds, default=900)
    parser.add_argument("--connect-timeout", type=positive_seconds, default=60)
    parser.add_argument("--read-timeout", type=positive_seconds, default=300)
    parser.add_argument("--check-connectivity", action="store_true")
    parser.add_argument("--extra-body", type=extra_body_json, help="Additional OpenAI-chat body JSON")
    parser.add_argument("--probe-thinking", action="store_true", help="Probe thinking controls with 64 tokens")
    parser.add_argument("--retry-pending", action="store_true")
    parser.add_argument("--extra-attempts", type=int, choices=range(1, 101), default=2)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.stage == "selftest":
            return asyncio.run(async_main(args))
        with generation_lock():
            return asyncio.run(async_main(args))
    except Exception as exc:
        print(redact_secrets(f"FAIL: {type(exc).__name__}: {exc}"), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
