#!/usr/bin/env python3
"""Sichuan V1 AI Strategy Batch Generator & Two-Stage Automated Smoke Verifier.

- Reuses /home/master/data/api/<env>.env in memory only (zero plaintext API key in CLI/logs/meta).
- Strict fair-eval policy: NEVER edits AI-generated code; only full-redraw retries on
  network/truncation/AST/smoke failures (failed drafts archived to replaced_buggy/).
- Two-stage automated smoke gate:
  * Level 1: AST audit + load + 4 full rounds (all 4 seats) vs greedy_shanten, 0 errors/timeouts/illegal.
  * Level 2: 5 seeds x 4 duplicate rotations (20 rounds) vs greedy_shanten + balanced_defensive,
             0 errors, 0 tripped, avg_ms <= 5.0ms, p99_ms <= 25.0ms, flower_pig_rate < 10%.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

import httpx

from majiang.core.engine import GameEngine
from majiang.core.hand_eval import estimate_shanten
from majiang.core.pace import PaceController
from majiang.core.types import ControllerKind, SimulationPaceMode
from majiang.players.base import SeatConfig
from majiang.players.realtime_llm.profile_store import parse_standard_env_text
from majiang.players.scripted.registry import default_strategy_registry
from majiang.players.scripted.sandbox import (
    SandboxedStrategyWrapper,
    SandboxViolationError,
    audit_strategy_source,
    load_sandboxed_strategy_class,
)
from majiang.rules.assembler import RuleAssembler

DEFAULT_PROMPT_PATH = REPO_ROOT / "prompt" / "scripted_eval_sichuan_v1.txt"
DEFAULT_OUT_DIR = REPO_ROOT / "strategies" / "sichuan_v1"
DEFAULT_ARENA_DATA = REPO_ROOT / "data" / "arena" / "sichuan_v1"
DEFAULT_META_PATH = DEFAULT_ARENA_DATA / "gen_meta.json"
DEFAULT_BUGGY_DIR = DEFAULT_ARENA_DATA / "replaced_buggy"
API_DIR = Path("/home/master/data/api")

_SECRET_REDACT_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+[A-Za-z0-9_\-\.]{6,})", re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)

MODEL_REGISTRY: list[dict[str, Any]] = [
    # Stage 1: Pilot 4 Models
    {
        "slot": "claude_fable_5_2",
        "display_name": "Claude Fable 5.2",
        "tier": "top",
        "stage": "pilot",
        "model": "claude-fable-5-2",
        "channels": [{"env": "zc_cc", "protocol": "anthropic", "max_tokens": 128000, "timeout": 600.0}],
    },
    {
        "slot": "gpt_6_1_sol",
        "display_name": "GPT 6.1 Sol",
        "tier": "top",
        "stage": "pilot",
        "model": "gpt-6.1-sol",
        "channels": [
            {"env": "ww", "max_tokens": 16384, "timeout": 300.0},
            {"env": "zc", "max_tokens": 16384, "timeout": 300.0},
        ],
    },
    {
        "slot": "gemini_4_carbon",
        "display_name": "Gemini 4 Carbon",
        "tier": "top",
        "stage": "pilot",
        "model": "gemini-4-carbon",
        "channels": [{"env": "seven_gemini", "protocol": "gemini", "max_tokens": 65536, "timeout": 480.0}],
    },
    {
        "slot": "ds_v4_pro",
        "display_name": "DeepSeek V4 Pro",
        "tier": "china",
        "stage": "pilot",
        "model": "deepseek-v4-pro",
        "channels": [{"env": "zc_china", "max_tokens": 16384, "timeout": 360.0}],
    },
    # Stage 2: Remaining Tier Models
    {
        "slot": "claude_opus_5_5",
        "display_name": "Claude Opus 5.5",
        "tier": "flagship",
        "stage": "stage2",
        "model": "claude-opus-5-5",
        "channels": [{"env": "zc_cc", "protocol": "anthropic", "max_tokens": 128000, "timeout": 600.0}],
    },
    {
        "slot": "gemini_4_neon",
        "display_name": "Gemini 4 Neon",
        "tier": "flagship",
        "stage": "stage2",
        "model": "gemini-4-neon",
        "channels": [{"env": "seven_gemini", "protocol": "gemini", "max_tokens": 65536, "timeout": 420.0}],
    },
    {
        "slot": "claude_sonnet_5_5",
        "display_name": "Claude Sonnet 5.5",
        "tier": "standard",
        "stage": "stage2",
        "model": "claude-sonnet-5-5",
        "channels": [{"env": "zc_cc", "protocol": "anthropic", "max_tokens": 64000, "timeout": 420.0}],
    },
    {
        "slot": "gemini_4_hydrogen",
        "display_name": "Gemini 4 Hydrogen",
        "tier": "standard",
        "stage": "stage2",
        "model": "gemini-4-hydrogen",
        "channels": [{"env": "seven_gemini", "protocol": "gemini", "max_tokens": 65536, "timeout": 360.0}],
    },
    {
        "slot": "ds_flash",
        "display_name": "DeepSeek Flash",
        "tier": "china",
        "stage": "stage2",
        "model": "deepseek-flash",
        "channels": [
            {"env": "zc_china", "max_tokens": 16384, "timeout": 300.0},
            {"env": "ds", "max_tokens": 8192, "timeout": 300.0},
        ],
    },
    {
        "slot": "glm_5_3",
        "display_name": "GLM 5.3",
        "tier": "china",
        "stage": "stage2",
        "model": "glm-5.3",
        "channels": [{"env": "zc_china", "max_tokens": 16384, "timeout": 360.0}],
    },
    {
        "slot": "kimi_k3",
        "display_name": "Kimi K3",
        "tier": "china",
        "stage": "stage2",
        "model": "kimi-k3",
        "channels": [{"env": "zc_china", "max_tokens": 16384, "timeout": 360.0}],
    },
    {
        "slot": "qwen_3_8_max",
        "display_name": "Qwen 3.8 Max",
        "tier": "china",
        "stage": "stage2",
        "model": "qwen3.8-max",
        "channels": [{"env": "zc_china", "max_tokens": 65536, "timeout": 600.0}],
    },
    {
        "slot": "minimax_m3",
        "display_name": "MiniMax M3",
        "tier": "china",
        "stage": "stage2",
        "model": "minimax-m3",
        "channels": [{"env": "zc_china", "max_tokens": 65536, "timeout": 600.0}],
    },
    # GPT Family Expansion (ww channel)
    {
        "slot": "gpt_6_2_astra",
        "display_name": "GPT 6.2 Astra",
        "tier": "top",
        "stage": "stage2",
        "model": "gpt-6.2-astra",
        "channels": [{"env": "ww", "max_tokens": 16384, "timeout": 360.0}],
    },
    {
        "slot": "gpt_6_2_sol",
        "display_name": "GPT 6.2 Sol",
        "tier": "top",
        "stage": "stage2",
        "model": "gpt-6.2-sol",
        "channels": [{"env": "ww", "max_tokens": 16384, "timeout": 360.0}],
    },
    {
        "slot": "gpt_6_1_terra",
        "display_name": "GPT 6.1 Terra",
        "tier": "flagship",
        "stage": "stage2",
        "model": "gpt-6.1-terra",
        "channels": [{"env": "ww", "max_tokens": 16384, "timeout": 360.0}],
    },
    {
        "slot": "gpt_6_luna",
        "display_name": "GPT 6 Luna",
        "tier": "standard",
        "stage": "stage2",
        "model": "gpt-6-luna",
        "channels": [{"env": "ww", "max_tokens": 16384, "timeout": 360.0}],
    },
]


def redact_secrets(text: str) -> str:
    return _SECRET_REDACT_RE.sub("[REDACTED]", str(text or ""))


def _load_env_in_memory(env_name: str) -> dict[str, str]:
    fp = API_DIR / f"{env_name}.env"
    if not fp.exists():
        raise FileNotFoundError(f"API env file not found: {fp.name}")
    data = parse_standard_env_text(fp.read_text(encoding="utf-8"))
    proto = data.get("API_PROTOCOL", "openai-chat").strip().lower()
    if proto != "openai-chat":
        raise ValueError(f"Unsupported API_PROTOCOL={proto!r} in {fp.name}")
    if not data.get("API_BASE_URL") or not data.get("API_KEY"):
        raise ValueError(f"Incomplete API config in {fp.name}")
    return data


def _build_chat_url(base_url: str) -> str:
    b = base_url.rstrip("/")
    if re.search(r"/v\d+$", b):
        return f"{b}/chat/completions"
    return f"{b}/v1/chat/completions"


def extract_python_code(raw_text: str) -> str:
    """Strip thinking tags and extract the main Python source code cleanly."""
    cleaned = _THINK_BLOCK_RE.sub("", raw_text or "")
    # Handle unclosed <think> tag if any
    if "<think>" in cleaned.lower():
        idx = cleaned.lower().rfind("</think>")
        if idx != -1:
            cleaned = cleaned[idx + len("</think>") :]
    cleaned = cleaned.strip()

    fences = _CODE_FENCE_RE.findall(cleaned)
    if fences:
        # Pick the longest fenced block containing 'class Strategy' if present
        with_cls = [blk for blk in fences if "class Strategy" in blk]
        chosen = max(with_cls, key=len) if with_cls else max(fences, key=len)
        return chosen.strip() + "\n"

    # Raw code fallback: locate first python header/import/class line
    lines = cleaned.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^(from\s+|import\s+|class\s+Strategy\b|\"\"\"|''')", line.strip()):
            return "\n".join(lines[i:]).strip() + "\n"

    return cleaned + ("\n" if cleaned and not cleaned.endswith("\n") else "")


SYSTEM_INSTRUCTION = (
    "你是顶级麻将算法工程师。请严格遵循用户给定的接口规范，直接输出完整可运行的 Python 代码，不要输出额外解释。"
)


async def call_model_for_strategy(
    *,
    prompt_text: str,
    model: str,
    env_name: str,
    protocol: str = "openai",
    max_tokens: int = 16384,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Stream a chat completion (OpenAI, Anthropic native, or Gemini native) to generate strategy code."""
    cfg = _load_env_in_memory(env_name)
    base = cfg["API_BASE_URL"].rstrip("/")

    if protocol == "anthropic":
        url = f"{base}/v1/messages" if not re.search(r"/v\d+$", base) else f"{base}/messages"
        headers = {
            "x-api-key": cfg["API_KEY"],
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": model,
            "system": SYSTEM_INSTRUCTION,
            "messages": [{"role": "user", "content": prompt_text}],
            "max_tokens": max_tokens,
            "stream": True,
        }
    elif protocol == "gemini":
        url = f"{base}/v1beta/models/{model}:streamGenerateContent?alt=sse"
        headers = {
            "x-goog-api-key": cfg["API_KEY"],
            "Content-Type": "application/json",
        }
        payload = {
            "systemInstruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
            "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": max_tokens},
            "toolConfig": {"functionCallingConfig": {"mode": "NONE"}},
            "safetySettings": [
                {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_NONE"},
                {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_NONE"},
            ],
        }
    else:
        url = _build_chat_url(base)
        headers = {
            "Authorization": f"Bearer {cfg['API_KEY']}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_INSTRUCTION},
                {"role": "user", "content": prompt_text},
            ],
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "stream": True,
        }

    t0 = time.perf_counter()
    chunks: list[str] = []
    finish_reason: str | None = None
    usage: dict[str, Any] = {}
    stream_error: str | None = None
    max_connect_retries = 4

    for conn_try in range(1, max_connect_retries + 1):
        chunks.clear()
        finish_reason = None
        usage = {}
        stream_error = None
        try:
            transport = httpx.AsyncHTTPTransport(retries=2)
            async with (
                httpx.AsyncClient(
                    timeout=httpx.Timeout(timeout, connect=30.0),
                    transport=transport,
                ) as client,
                client.stream("POST", url, headers=headers, json=payload) as resp,
            ):
                if resp.status_code != 200:
                    body = (await resp.aread()).decode("utf-8", errors="replace")[:400]
                    raise RuntimeError(f"HTTP {resp.status_code}: {redact_secrets(body)}")
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    if line.startswith("data:"):
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            obj = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj.get("error"), (dict, str)):
                            stream_error = redact_secrets(str(obj["error"]))[:300]
                            continue
                        if protocol == "anthropic":
                            ev_type = obj.get("type")
                            if ev_type == "content_block_delta":
                                delta = obj.get("delta") or {}
                                if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                                    chunks.append(delta["text"])
                            elif ev_type == "message_delta":
                                delta = obj.get("delta") or {}
                                if delta.get("stop_reason"):
                                    finish_reason = str(delta["stop_reason"])
                                if isinstance(obj.get("usage"), dict):
                                    usage.update(obj["usage"])
                            elif ev_type == "message_start":
                                msg_usage = (obj.get("message") or {}).get("usage")
                                if isinstance(msg_usage, dict):
                                    usage.update(msg_usage)
                        elif protocol == "gemini":
                            if isinstance(obj.get("usageMetadata"), dict):
                                usage = obj["usageMetadata"]
                            for cand in obj.get("candidates") or []:
                                content = cand.get("content") or {}
                                for part in content.get("parts") or []:
                                    if part.get("thought"):
                                        continue
                                    if isinstance(part.get("text"), str):
                                        chunks.append(part["text"])
                                if cand.get("finishReason"):
                                    finish_reason = str(cand["finishReason"])
                        else:
                            if isinstance(obj.get("usage"), dict):
                                usage = obj["usage"]
                            choices = obj.get("choices") or []
                            if choices:
                                c0 = choices[0]
                                delta = c0.get("delta") or {}
                                if isinstance(delta.get("content"), str):
                                    chunks.append(delta["content"])
                                if c0.get("finish_reason"):
                                    finish_reason = str(c0["finish_reason"])
                    elif line.startswith("{"):
                        try:
                            obj = json.loads(line)
                            if isinstance(obj.get("error"), (dict, str)):
                                stream_error = redact_secrets(str(obj["error"]))[:300]
                        except json.JSONDecodeError:
                            pass
            break
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            if conn_try < max_connect_retries:
                await asyncio.sleep(2.0 * conn_try)
                continue
            raise RuntimeError(redact_secrets(f"{type(exc).__name__}: {exc}")) from None
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(redact_secrets(f"{type(exc).__name__}: {exc}")) from None

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    raw_content = "".join(chunks)
    if not raw_content.strip():
        detail = f" (finish_reason={finish_reason}, stream_error={stream_error})"
        raise RuntimeError(f"模型返回空内容。{detail}")
    if (finish_reason or "").lower() in ("length", "max_tokens"):
        raise RuntimeError(f"输出因长度上限被截断 (finish_reason={finish_reason})。")

    return {
        "raw_content": raw_content,
        "finish_reason": finish_reason,
        "elapsed_ms": elapsed_ms,
        "usage": usage,
        "channel": env_name,
    }


_CACHE_WARMED = False


async def _warmup_hand_eval_cache() -> None:
    """Warm up global lru_cache in hand_eval once per process before latency measurements."""
    global _CACHE_WARMED
    if _CACHE_WARMED:
        return
    sample = ["1W", "2W", "3W", "4T", "5T", "6T", "7B", "8B", "9B", "2W", "2W", "5B", "6B"]
    estimate_shanten(sample, [], missing_suit=None)
    rule_set = RuleAssembler().assemble_by_id("sichuan_blood")
    for seed in (1001, 1002, 1003, 1004, 2026, 2027, 2028, 2029, 2030):
        controllers = {
            s: default_strategy_registry.create("greedy_shanten", seat=s, seed=seed + s)
            for s in range(4)
        }
        engine = GameEngine(
            rule_set=rule_set,
            controllers=controllers,
            pace=PaceController(SimulationPaceMode.FAST),
        )
        await engine.run_round(seed=seed, round_id=f"warmup_{seed}", dealer_seat=seed % 4)
    _CACHE_WARMED = True


async def run_two_stage_smoke(
    strategy_path: Path,
    *,
    strategy_id: str,
    max_avg_ms: float = 5.0,
    max_p99_ms: float = 25.0,
) -> dict[str, Any]:
    """Run Level 1 (4-seat contract) + Level 2 (20-round duplicate perf) automated smoke gate."""
    source = strategy_path.read_text(encoding="utf-8")
    violations = audit_strategy_source(source)
    if violations:
        return {"ok": False, "stage": "ast", "violations": violations}

    try:
        wrapped_cls = load_sandboxed_strategy_class(strategy_path, strategy_id=strategy_id)
    except (SandboxViolationError, Exception) as exc:  # noqa: BLE001
        return {"ok": False, "stage": "load", "error": redact_secrets(f"{type(exc).__name__}: {exc}")}

    await _warmup_hand_eval_cache()
    assembler = RuleAssembler()
    rule_set = assembler.assemble_by_id("sichuan_blood")

    # ---- Level 1: 4 rounds (candidate rotates seats 0..3 vs 3 greedy_shanten) ----
    l1_calls = 0
    l1_errors = 0
    l1_timeouts = 0
    l1_illegal = 0
    l1_chat_viol = 0
    l1_tripped = 0
    l1_err_samples: list[str] = []

    for seat_idx in range(4):
        seed = 1001 + seat_idx
        controllers: dict[int, Any] = {}
        cand_ctrl: SandboxedStrategyWrapper | None = None
        for s in range(4):
            if s == seat_idx:
                cfg = SeatConfig(
                    seat=s,
                    name=strategy_id,
                    kind=ControllerKind.SCRIPTED_AI,
                    strategy_id=strategy_id,
                    chat_enabled=False,
                )
                cand_ctrl = wrapped_cls(cfg, seed=seed + s)
                controllers[s] = cand_ctrl
            else:
                controllers[s] = default_strategy_registry.create(
                    "greedy_shanten", seat=s, seed=seed + s
                )
        engine = GameEngine(
            rule_set=rule_set,
            controllers=controllers,
            pace=PaceController(SimulationPaceMode.FAST),
        )
        await engine.run_round(seed=seed, round_id=f"l1_{seat_idx}", dealer_seat=seat_idx)
        assert cand_ctrl is not None
        t = cand_ctrl.get_telemetry()
        l1_calls += t["calls"]
        l1_errors += t["errors"]
        l1_timeouts += t["timeouts"]
        l1_illegal += t["illegal_actions"]
        l1_chat_viol += t["chat_violations"]
        l1_tripped += t["tripped_rounds"]
        l1_err_samples.extend(t["error_samples"])

    l1_ok = (
        l1_calls > 0
        and l1_errors == 0
        and l1_illegal == 0
        and l1_chat_viol == 0
        and l1_tripped == 0
    )
    l1_summary = {
        "ok": l1_ok,
        "calls": l1_calls,
        "errors": l1_errors,
        "timeouts": l1_timeouts,
        "illegal_actions": l1_illegal,
        "chat_violations": l1_chat_viol,
        "tripped_rounds": l1_tripped,
        "error_samples": l1_err_samples[:5],
    }
    if not l1_ok:
        return {"ok": False, "stage": "level1", "level1": l1_summary}

    # ---- Level 2: 5 duplicate seeds x 4 rotations = 20 rounds vs strong baselines ----
    l2_latencies: list[float] = []
    l2_errors = 0
    l2_timeouts = 0
    l2_tripped = 0
    l2_err_samples: list[str] = []
    l2_net_score = 0
    l2_wins = 0
    l2_flower_pigs = 0
    l2_rounds = 0

    opponents = ["greedy_shanten", "balanced_defensive", "greedy_shanten"]
    for seed_idx in range(5):
        seed = 2026 + seed_idx
        dealer = seed_idx % 4
        for rot in range(4):
            cand_seat = rot
            controllers = {}
            cand_ctrl = None
            opp_cursor = 0
            for s in range(4):
                if s == cand_seat:
                    cfg = SeatConfig(
                        seat=s,
                        name=strategy_id,
                        kind=ControllerKind.SCRIPTED_AI,
                        strategy_id=strategy_id,
                        chat_enabled=False,
                    )
                    cand_ctrl = wrapped_cls(cfg, seed=seed * 10 + s)
                    controllers[s] = cand_ctrl
                else:
                    opp_id = opponents[opp_cursor]
                    opp_cursor += 1
                    controllers[s] = default_strategy_registry.create(
                        opp_id, seat=s, seed=seed * 10 + s
                    )
            engine = GameEngine(
                rule_set=rule_set,
                controllers=controllers,
                pace=PaceController(SimulationPaceMode.FAST),
            )
            settlement = await engine.run_round(
                seed=seed, round_id=f"l2_{seed}_{rot}", dealer_seat=dealer
            )
            assert cand_ctrl is not None
            l2_rounds += 1
            l2_net_score += settlement.score_deltas[cand_seat]
            if cand_seat in settlement.winners:
                l2_wins += 1
            if cand_seat in (settlement.exhaustive_draw_info or {}).get("flower_pigs", []):
                l2_flower_pigs += 1

            l2_latencies.extend(cand_ctrl.latencies_ms)
            l2_errors += cand_ctrl.errors
            l2_timeouts += cand_ctrl.timeouts
            l2_tripped += cand_ctrl.tripped_rounds
            l2_err_samples.extend(cand_ctrl.error_samples)

    l2_latencies.sort()
    n_lat = len(l2_latencies)
    avg_ms = (sum(l2_latencies) / n_lat) if n_lat else 0.0
    p99_ms = l2_latencies[min(n_lat - 1, int(n_lat * 0.99))] if n_lat else 0.0
    max_ms = l2_latencies[-1] if n_lat else 0.0
    flower_pig_rate = l2_flower_pigs / max(1, l2_rounds)

    l2_ok = (
        l2_errors == 0
        and l2_tripped == 0
        and avg_ms <= max_avg_ms
        and p99_ms <= max_p99_ms
        and flower_pig_rate < 0.10
    )
    l2_summary = {
        "ok": l2_ok,
        "rounds": l2_rounds,
        "calls": n_lat,
        "errors": l2_errors,
        "timeouts": l2_timeouts,
        "tripped_rounds": l2_tripped,
        "avg_ms": round(avg_ms, 3),
        "p99_ms": round(p99_ms, 3),
        "max_ms": round(max_ms, 3),
        "avg_score": round(l2_net_score / max(1, l2_rounds), 3),
        "win_rate": round(l2_wins / max(1, l2_rounds), 4),
        "flower_pig_rate": round(flower_pig_rate, 4),
        "error_samples": l2_err_samples[:5],
    }

    return {
        "ok": l1_ok and l2_ok,
        "stage": "passed" if (l1_ok and l2_ok) else "level2",
        "level1": l1_summary,
        "level2": l2_summary,
    }


def _archive_buggy(buggy_dir: Path, slot: str, attempt: int, code: str, reason: str) -> str:
    buggy_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    stem = f"{slot}_attempt{attempt}_{ts}"
    py_path = buggy_dir / f"{stem}.py"
    reason_path = buggy_dir / f"{stem}.reason.txt"
    py_path.write_text(code, encoding="utf-8")
    reason_path.write_text(redact_secrets(reason) + "\n", encoding="utf-8")
    return py_path.name


def _load_meta(meta_path: Path) -> dict[str, Any]:
    if not meta_path.exists():
        return {"prompt_sha256": None, "slots": {}}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("slots", {})
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"prompt_sha256": None, "slots": {}}


def _save_meta(meta_path: Path, meta: dict[str, Any]) -> None:
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


async def process_slot(
    entry: dict[str, Any],
    *,
    prompt_text: str,
    prompt_sha256: str,
    out_dir: Path,
    buggy_dir: Path,
    max_retries: int,
    force: bool,
    smoke_only: bool,
) -> dict[str, Any]:
    slot = entry["slot"]
    out_path = out_dir / f"{slot}.py"
    sid = f"sichuan_v1:{slot}"

    if smoke_only:
        if not out_path.exists():
            return {"slot": slot, "ok": False, "error": f"策略文件不存在: {out_path}"}
        smoke = await run_two_stage_smoke(out_path, strategy_id=sid)
        return {
            "slot": slot,
            "display_name": entry["display_name"],
            "model": entry["model"],
            "ok": smoke["ok"],
            "smoke": smoke,
            "file": str(out_path.relative_to(REPO_ROOT)),
        }

    if out_path.exists() and not force:
        smoke = await run_two_stage_smoke(out_path, strategy_id=sid)
        if smoke["ok"]:
            print(f"[SKIP] {slot}: 已存在且通过两级冒烟 ({out_path.name})")
            return {
                "slot": slot,
                "display_name": entry["display_name"],
                "model": entry["model"],
                "ok": True,
                "reused_existing": True,
                "prompt_sha256": prompt_sha256,
                "smoke": smoke,
                "file": str(out_path.relative_to(REPO_ROOT)),
            }

    out_dir.mkdir(parents=True, exist_ok=True)
    attempts_log: list[dict[str, Any]] = []

    for attempt in range(1, max_retries + 2):
        gen_result: dict[str, Any] | None = None
        last_channel_err = ""
        for ch in entry["channels"]:
            print(
                f"[GEN] {slot} (attempt {attempt}/{max_retries + 1}) -> "
                f"{entry['model']} via {ch['env']}.env ..."
            )
            try:
                gen_result = await call_model_for_strategy(
                    prompt_text=prompt_text,
                    model=entry["model"],
                    env_name=ch["env"],
                    protocol=str(ch.get("protocol", "openai")),
                    max_tokens=int(ch.get("max_tokens", 16384)),
                    timeout=float(ch.get("timeout", 300.0)),
                )
                break
            except Exception as exc:  # noqa: BLE001
                last_channel_err = redact_secrets(str(exc))
                print(f"[WARN] {slot} channel {ch['env']} failed: {last_channel_err}")

        if gen_result is None:
            attempts_log.append(
                {"attempt": attempt, "status": "api_error", "error": last_channel_err}
            )
            continue

        code = extract_python_code(gen_result["raw_content"])
        tmp_path = out_dir / f"._{slot}_candidate.py"
        tmp_path.write_text(code, encoding="utf-8")
        try:
            smoke = await run_two_stage_smoke(tmp_path, strategy_id=sid)
        finally:
            tmp_path.unlink(missing_ok=True)

        if smoke["ok"]:
            out_path.write_text(code, encoding="utf-8")
            l2 = smoke["level2"]
            print(
                f"[PASS] {slot}: 写入 {out_path.name} ({len(code.splitlines())} lines, "
                f"gen={gen_result['elapsed_ms']}ms, avg={l2['avg_ms']}ms, p99={l2['p99_ms']}ms, "
                f"20-round avg_score={l2['avg_score']:+.2f}, win_rate={l2['win_rate']:.1%})"
            )
            attempts_log.append(
                {
                    "attempt": attempt,
                    "status": "passed",
                    "channel": gen_result["channel"],
                    "elapsed_ms": gen_result["elapsed_ms"],
                    "usage": gen_result["usage"],
                    "code_lines": len(code.splitlines()),
                }
            )
            return {
                "slot": slot,
                "display_name": entry["display_name"],
                "tier": entry["tier"],
                "stage": entry["stage"],
                "model": entry["model"],
                "ok": True,
                "prompt_sha256": prompt_sha256,
                "channel": gen_result["channel"],
                "generated_at": datetime.now(UTC).isoformat(),
                "code_lines": len(code.splitlines()),
                "smoke": smoke,
                "attempts": attempts_log,
                "file": str(out_path.relative_to(REPO_ROOT)),
            }

        reason = json.dumps(smoke, ensure_ascii=False)
        archived = _archive_buggy(buggy_dir, slot, attempt, code, reason)
        print(f"[FAIL] {slot} attempt {attempt} failed at {smoke.get('stage')}, archived -> {archived}")
        attempts_log.append(
            {
                "attempt": attempt,
                "status": "smoke_failed",
                "stage": smoke.get("stage"),
                "channel": gen_result["channel"],
                "elapsed_ms": gen_result["elapsed_ms"],
                "archived_buggy": archived,
                "smoke": smoke,
            }
        )

    return {
        "slot": slot,
        "display_name": entry["display_name"],
        "tier": entry["tier"],
        "stage": entry["stage"],
        "model": entry["model"],
        "ok": False,
        "prompt_sha256": prompt_sha256,
        "attempts": attempts_log,
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Sichuan V1 AI Strategy Generator & Smoke Gate")
    p.add_argument("--stage", choices=["pilot", "stage2", "all"], default="pilot")
    p.add_argument("--slots", type=str, default=None, help="Comma-separated slot names")
    p.add_argument("--prompt", type=Path, default=DEFAULT_PROMPT_PATH)
    p.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    p.add_argument("--meta", type=Path, default=DEFAULT_META_PATH)
    p.add_argument("--buggy-dir", type=Path, default=DEFAULT_BUGGY_DIR)
    p.add_argument("--max-retries", type=int, default=2)
    p.add_argument("--force", action="store_true")
    p.add_argument("--smoke-only", action="store_true")
    p.add_argument("--smoke-file", type=Path, default=None, help="Run two-stage smoke on one .py file")
    return p.parse_args(argv)


async def main_async(argv: list[str]) -> int:
    args = parse_args(argv)

    if args.smoke_file is not None:
        res = await run_two_stage_smoke(args.smoke_file, strategy_id=f"smoke:{args.smoke_file.stem}")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    prompt_text = args.prompt.read_text(encoding="utf-8")
    prompt_sha256 = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    print(f"Prompt: {args.prompt.relative_to(REPO_ROOT)} (sha256={prompt_sha256[:16]})")

    if args.slots:
        wanted = {s.strip() for s in args.slots.split(",") if s.strip()}
        targets = [m for m in MODEL_REGISTRY if m["slot"] in wanted]
        missing = wanted - {m["slot"] for m in targets}
        if missing:
            print(f"Unknown slots: {sorted(missing)}", file=sys.stderr)
            return 2
    elif args.stage == "all":
        targets = list(MODEL_REGISTRY)
    else:
        targets = [m for m in MODEL_REGISTRY if m["stage"] == args.stage]

    meta = _load_meta(args.meta)
    meta["prompt_sha256"] = prompt_sha256
    meta["prompt_file"] = str(args.prompt.relative_to(REPO_ROOT))

    all_ok = True
    for entry in targets:
        res = await process_slot(
            entry,
            prompt_text=prompt_text,
            prompt_sha256=prompt_sha256,
            out_dir=args.out_dir,
            buggy_dir=args.buggy_dir,
            max_retries=args.max_retries,
            force=args.force,
            smoke_only=args.smoke_only,
        )
        meta["slots"][entry["slot"]] = res
        _save_meta(args.meta, meta)
        if not res.get("ok"):
            all_ok = False

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async(sys.argv[1:])))
