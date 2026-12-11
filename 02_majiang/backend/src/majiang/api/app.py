"""FastAPI application providing hardened REST endpoints and WebSocket live spectate/play."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
from pathlib import Path
from typing import Any

import yaml
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from majiang.analytics.batch_runner import BatchSimConfig, BatchSimulationRunner
from majiang.analytics.recorder import MAX_REPLAY_BYTES, ReplayRecorder
from majiang.analytics.reviewer import generate_round_review
from majiang.api.schemas import (
    AdviceRequest,
    BatchRunRequest,
    CheatPermissionsUpdate,
    CreateSessionRequest,
    HumanActionRequest,
    LLMProfileImportEnvRequest,
    LLMProfileUpsertRequest,
    LLMTestRequest,
    RoundReviewRequest,
    SessionControlRequest,
)
from majiang.api.session import SessionCapacityError, SessionManager
from majiang.players.realtime_llm import (
    OpenAICompatibleLLMClient,
    delete_local_secret_profile,
    import_env_profiles,
    load_advisor_presets,
    load_ai_defaults,
    load_ai_presets,
    load_chat_personas,
    load_decision_presets,
    load_llm_profiles,
    load_speech_banks,
    upsert_local_secret_profile,
    validate_llm_base_url,
)
from majiang.players.scripted import default_strategy_registry
from majiang.rules.assembler import RuleAssembler
from majiang.rules.options import get_sichuan_option_schema

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[4]
RULES_DIR = REPO_ROOT / "configs" / "rules"
REPLAYS_DIR = REPO_ROOT / "data" / "replays"
REPORTS_DIR = REPO_ROOT / "data" / "reports"
MAX_REPLAY_SCAN = max(1, int(os.environ.get("MAJIANG_MAX_REPLAY_SCAN", "200")))
MAX_REPLAY_HEADER_BYTES = 65536

_DEFAULT_CORS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
]
_ENV_CORS = os.environ.get("MAJIANG_CORS_ORIGINS")
ALLOWED_ORIGINS = (
    [o.strip() for o in _ENV_CORS.split(",") if o.strip()] if _ENV_CORS else _DEFAULT_CORS
)

app = FastAPI(title="master_雀弈坊 · Majiang AI Simulation & Play API", version="0.3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

_LOOPBACK_CLIENT_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


def require_local_or_admin(request: Request) -> None:
    """Protect privileged local management endpoints.

    - If MAJIANG_ADMIN_TOKEN is set: require matching X-Admin-Token header (constant-time compare).
    - Otherwise: allow only loopback clients (127.0.0.1 / ::1 / localhost / testclient), rejecting others with 403.
    """
    expected_token = os.environ.get("MAJIANG_ADMIN_TOKEN", "").strip()
    if expected_token:
        provided = (request.headers.get("X-Admin-Token") or "").strip()
        if not provided:
            raise HTTPException(
                status_code=401,
                detail="缺少管理鉴权请求头 X-Admin-Token。",
            )
        if not secrets.compare_digest(
            provided.encode("utf-8"),
            expected_token.encode("utf-8"),
        ):
            raise HTTPException(
                status_code=403,
                detail="管理鉴权失败：X-Admin-Token 无效。",
            )
        return

    client_host = request.client.host if request.client else ""
    if client_host not in _LOOPBACK_CLIENT_HOSTS:
        raise HTTPException(
            status_code=403,
            detail="该管理接口默认仅允许本机环回来源访问；如需远程访问请配置 MAJIANG_ADMIN_TOKEN。",
        )

session_manager = SessionManager(replays_dir=REPLAYS_DIR)
_batch_semaphore = asyncio.Semaphore(2)


def _list_rule_presets() -> list[dict[str, Any]]:
    presets: list[dict[str, Any]] = []
    if not RULES_DIR.exists():
        return presets
    for p in sorted(RULES_DIR.glob("*.yaml")):
        try:
            spec = yaml.safe_load(p.read_text(encoding="utf-8"))
        except (yaml.YAMLError, OSError) as exc:
            logger.warning("Skipping corrupted rule preset %s: %s", p.name, exc)
            continue
        if spec is None:
            spec = {}
        if not isinstance(spec, dict):
            logger.warning("Skipping non-mapping rule preset %s", p.name)
            continue
        presets.append(
            {
                "rule_id": spec.get("rule_id", p.stem),
                "display_name": spec.get("display_name", p.stem),
                "description": spec.get("description", ""),
                "tile_set": spec.get("tile_set"),
                "setup_phases": spec.get("setup_phases", []),
                "options": spec.get("options", {}),
                "is_default": spec.get("rule_id") == "sichuan_blood",
            }
        )
    presets.sort(key=lambda x: (not x["is_default"], x["rule_id"]))
    return presets


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _build_llm_profile_catalog(ai_defaults: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    def family_for(profile_id: str, provider: str, model: str) -> tuple[str, str, str]:
        value = f"{profile_id} {provider} {model}".lower().replace("_", "-")
        families = [
            ("openai", "OpenAI / GPT", ("gpt-", "openai")),
            ("claude", "Anthropic / Claude", ("claude", "anthropic")),
            ("gemini", "Google / Gemini", ("gemini", "google")),
            ("deepseek", "DeepSeek", ("deepseek",)),
            ("minimax", "MiniMax", ("minimax",)),
            ("glm", "智谱 GLM", ("glm", "zhipu")),
            ("kimi", "Moonshot Kimi", ("kimi", "moonshot")),
            ("qwen", "通义 Qwen", ("qwen", "tongyi")),
        ]
        for fid, label, needles in families:
            if any(n in value for n in needles):
                return fid, label, model
        return "other", "其他模型", model

    profiles = load_llm_profiles()
    llm_profile_items: list[dict[str, Any]] = [
        {
            "profile_id": "mock_demo",
            "name": "离线模拟 (Mock)",
            "provider": "local_mock",
            "model": "default-offline-llm (离线模拟 · 未接入真实AI)",
            "base_url": "",
            "protocol": "mock",
            "fallback_strategy": ai_defaults["default_scripted_strategy"],
            "api_key_configured": False,
            "api_key_masked": None,
            "temperature": 0.3,
            "timeout_seconds": 15.0,
            "source": "builtin",
            "is_mock": True,
            "family_id": "mock",
            "family_label": "离线模拟",
            "display_model": "离线模拟",
        }
    ]
    configured_profiles: list[str] = []
    required_env_vars: set[str] = set()
    for p in profiles.values():
        if p.api_key_env:
            required_env_vars.add(p.api_key_env)
        pub = p.to_public_dict()
        if pub["api_key_configured"]:
            configured_profiles.append(p.profile_id)
        fid, flabel, display = family_for(p.profile_id, p.provider, p.model)
        pub.update({"family_id": fid, "family_label": flabel, "display_model": display})
        llm_profile_items.append(pub)

    llm_connected = len(configured_profiles) > 0
    llm_status = {
        "connected": llm_connected,
        "configured_profiles": configured_profiles,
        "required_env_vars": sorted(required_env_vars) or ["LLM_API_KEY"],
        "notice": (
            f"已接入外部大模型 AI（可用配置：{', '.join(configured_profiles)}）"
            if llm_connected
            else "当前默认未接入外部大模型 AI。可在「AI 模型接入中心」配置 API Key 或导入本机 .env，配置后即时生效。"
        ),
    }
    return llm_profile_items, llm_status


def _sanitize_error_message(exc: Exception, secret_key: str | None = None) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    if secret_key and len(secret_key) >= 4:
        msg = msg.replace(secret_key, "***")
    return msg[:320]


def _build_meta_sync() -> dict[str, Any]:
    assembler = RuleAssembler()
    personas = load_chat_personas()
    ai_defaults = load_ai_defaults()
    ai_presets = load_ai_presets()
    speech_banks = load_speech_banks()
    decision_presets = load_decision_presets()
    advisor_presets = load_advisor_presets()
    llm_profile_items, llm_status = _build_llm_profile_catalog(ai_defaults)

    return {
        "default_rule_id": "sichuan_blood",
        "rules": _list_rule_presets(),
        "rule_option_schemas": {
            "sichuan_blood": get_sichuan_option_schema(),
        },
        "rule_components": assembler.registry.list_components(),
        "ai_defaults": ai_defaults,
        "ai_presets": list(ai_presets.values()),
        "decision_presets": [p.to_meta_dict() for p in decision_presets.values()],
        "advisor_presets": [p.to_meta_dict() for p in advisor_presets.values()],
        "strategies": default_strategy_registry.list_strategies(),
        "strategy_items": default_strategy_registry.list_strategy_items(),
        "llm_status": llm_status,
        "llm_profiles": llm_profile_items,
        "speech_banks": [
            {
                "bank_id": b.bank_id,
                "name": b.name,
                "description": b.description,
                "utterances": b.utterances,
            }
            for b in speech_banks.values()
        ],
        "personas": [
            {
                "persona_id": per.persona_id,
                "name": per.name,
                "style": per.style,
                "cooldown_turns": per.cooldown_turns,
            }
            for per in personas.values()
        ],
    }


def _list_llm_profiles_sync() -> dict[str, Any]:
    ai_defaults = load_ai_defaults()
    items, status = _build_llm_profile_catalog(ai_defaults)
    return {"llm_status": status, "profiles": items}


@app.get("/api/meta")
async def get_meta() -> dict[str, Any]:
    return await asyncio.to_thread(_build_meta_sync)


@app.get("/api/llm/profiles")
async def list_llm_profiles_api() -> dict[str, Any]:
    return await asyncio.to_thread(_list_llm_profiles_sync)


@app.post("/api/llm/profiles", dependencies=[Depends(require_local_or_admin)])
async def create_llm_profile_api(req: LLMProfileUpsertRequest) -> dict[str, Any]:
    try:
        prof = await asyncio.to_thread(
            upsert_local_secret_profile,
            profile_id=req.profile_id,
            name=req.name,
            provider=req.provider,
            base_url=req.base_url,
            model=req.model,
            api_key=req.api_key,
            protocol=req.protocol,
            temperature=req.temperature,
            timeout_seconds=req.timeout_seconds,
            fallback_strategy=req.fallback_strategy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"profile": prof.to_public_dict()}


@app.put("/api/llm/profiles/{profile_id}", dependencies=[Depends(require_local_or_admin)])
async def update_llm_profile_api(profile_id: str, req: LLMProfileUpsertRequest) -> dict[str, Any]:
    if req.profile_id != profile_id:
        raise HTTPException(status_code=400, detail="profile_id in body must match URL path.")
    try:
        prof = await asyncio.to_thread(
            upsert_local_secret_profile,
            profile_id=profile_id,
            name=req.name,
            provider=req.provider,
            base_url=req.base_url,
            model=req.model,
            api_key=req.api_key,
            protocol=req.protocol,
            temperature=req.temperature,
            timeout_seconds=req.timeout_seconds,
            fallback_strategy=req.fallback_strategy,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"profile": prof.to_public_dict()}


@app.delete("/api/llm/profiles/{profile_id}", dependencies=[Depends(require_local_or_admin)])
async def delete_llm_profile_api(profile_id: str) -> dict[str, bool]:
    if profile_id == "mock_demo":
        raise HTTPException(status_code=400, detail="Cannot delete builtin mock_demo profile.")
    deleted = await asyncio.to_thread(delete_local_secret_profile, profile_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Local LLM profile not found.")
    return {"deleted": True}


@app.post("/api/llm/profiles/import-env", dependencies=[Depends(require_local_or_admin)])
async def import_llm_profiles_env_api(req: LLMProfileImportEnvRequest) -> dict[str, Any]:
    if not req.env_path and not req.env_content:
        raise HTTPException(status_code=400, detail="Provide either env_path or env_content.")
    try:
        result = await asyncio.to_thread(
            import_env_profiles,
            env_path=req.env_path,
            env_content=req.env_content,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@app.post("/api/llm/test", dependencies=[Depends(require_local_or_admin)])
async def test_llm_connection_api(req: LLMTestRequest) -> dict[str, Any]:
    if req.profile_id == "mock_demo":
        return {
            "ok": True,
            "profile_id": "mock_demo",
            "model": "default-offline-llm",
            "base_url": "",
            "latency_ms": 1.0,
            "json_mode_used": True,
            "response_preview": {"ok": True, "mode": "offline_mock"},
            "error": None,
        }

    profiles = await asyncio.to_thread(load_llm_profiles)
    existing = profiles.get(req.profile_id)
    if existing is None:
        raise HTTPException(
            status_code=404,
            detail=f"未找到已登记的模型配置: {req.profile_id!r}（仅允许测试已登记的 profile_id）。",
        )

    try:
        base_url = validate_llm_base_url(existing.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    model = (existing.model or "").strip()
    api_key = existing.resolved_api_key()
    api_key_env = existing.api_key_env

    if not model:
        raise HTTPException(status_code=400, detail="模型配置缺少 model 字段。")

    client = OpenAICompatibleLLMClient(
        api_key=api_key,
        base_url=base_url,
        api_key_env=api_key_env,
    )
    try:
        resp = await client.complete_json(
            system_prompt="你是一个连通性检测接口。请只返回合法 JSON 对象：{\"ok\": true, \"pong\": \"ok\"}。",
            user_prompt="请返回 {\"ok\": true, \"pong\": \"ok\"}",
            model=model,
            temperature=0.0,
            timeout_seconds=req.timeout_seconds,
        )
        return {
            "ok": True,
            "profile_id": req.profile_id,
            "model": model,
            "base_url": client.base_url or base_url,
            "latency_ms": resp.latency_ms,
            "json_mode_used": resp.json_mode_used,
            "prompt_tokens": resp.prompt_tokens,
            "completion_tokens": resp.completion_tokens,
            "response_preview": resp.data,
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "profile_id": req.profile_id,
            "model": model,
            "base_url": client.base_url or base_url,
            "latency_ms": 0.0,
            "json_mode_used": False,
            "response_preview": None,
            "error": _sanitize_error_message(exc, api_key),
        }


@app.post("/api/sessions")
async def create_session(req: CreateSessionRequest) -> dict[str, Any]:
    await session_manager.cleanup_stale_sessions()
    rule_presets = await asyncio.to_thread(_list_rule_presets)
    allowed_rule_ids = {r["rule_id"] for r in rule_presets}
    if req.rule_id not in allowed_rule_ids:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown or disallowed rule_id: {req.rule_id!r}",
        )
    try:
        session = await session_manager.create_session(req)
    except SessionCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (FileNotFoundError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "session_id": session.session_id,
        "snapshot": session.build_snapshot(),
    }


@app.get("/api/sessions")
async def list_sessions() -> dict[str, Any]:
    return {"sessions": session_manager.list_sessions()}


@app.get("/api/sessions/{session_id}")
async def get_session(session_id: str, perspective: str | None = None) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    auth_persp = session.resolve_authorized_perspective(perspective, audit_cheat=True)
    return {
        "snapshot": session.build_snapshot(auth_persp),
        "recent_events": session.get_projected_recent_events(auth_persp, limit=80),
    }


@app.post("/api/sessions/{session_id}/control")
async def control_session(session_id: str, req: SessionControlRequest) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if req.action == "pause":
        session.pace.pause()
    elif req.action == "resume":
        session.pace.resume()
    elif req.action == "step":
        session.pace.step_once()
    elif req.action == "set_delay" and req.delay_seconds is not None:
        session.pace.set_delay(req.delay_seconds)
    await session._broadcast_snapshot_only()
    return {"snapshot": session.build_snapshot()}


@app.post("/api/sessions/{session_id}/action")
async def submit_human_action(session_id: str, req: HumanActionRequest) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        chosen = session.submit_human_action_index(req.action_index)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await session._broadcast_snapshot_only()
    return {"accepted": True, "action_type": chosen.action_type.value}


@app.post("/api/sessions/{session_id}/cheats")
async def update_session_cheats(
    session_id: str, req: CheatPermissionsUpdate
) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        perms = await session.update_cheats(req.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"permissions": perms, "snapshot": session.build_snapshot()}


@app.get("/api/sessions/{session_id}/advice")
async def get_session_advice(
    session_id: str,
    omniscient: bool | None = None,
    question_tile: str | None = None,
    question_text: str | None = None,
) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        advice = await session.refresh_advice(
            omniscient=omniscient,
            question_tile=question_tile,
            question_text=question_text,
        )
        await session._broadcast_snapshot_only()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"advice": advice, "snapshot": session.build_snapshot()}


@app.post("/api/sessions/{session_id}/advice")
async def post_session_advice(session_id: str, req: AdviceRequest) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        advice = await session.refresh_advice(
            omniscient=req.omniscient,
            question_tile=req.question_tile,
            question_text=req.question_text,
        )
        await session._broadcast_snapshot_only()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"advice": advice, "snapshot": session.build_snapshot()}


@app.post("/api/sessions/{session_id}/review")
async def review_session_round(session_id: str, req: RoundReviewRequest) -> dict[str, Any]:
    session = session_manager.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        review = await generate_round_review(
            session,
            profile_id=req.profile_id,
            focus_seat=req.focus_seat,
            custom_note=req.custom_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=_sanitize_error_message(exc)) from exc
    return {"review": review, "llm_telemetry": session.build_llm_telemetry()}


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str) -> dict[str, bool]:
    ok = await session_manager.delete_session(session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True}


def _list_replays_sync(
    replays_dir: Path,
    excluded_filenames: set[str],
    max_scan: int = MAX_REPLAY_SCAN,
) -> list[dict[str, Any]]:
    replays_dir.mkdir(parents=True, exist_ok=True)
    candidates: list[tuple[float, int, Path]] = []
    for p in replays_dir.glob("*.jsonl"):
        if p.name in excluded_filenames:
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        candidates.append((st.st_mtime, st.st_size, p))

    candidates.sort(key=lambda x: x[0], reverse=True)
    items: list[dict[str, Any]] = []
    for mtime, size_bytes, p in candidates[:max_scan]:
        header: dict[str, Any] = {}
        if size_bytes <= MAX_REPLAY_BYTES:
            try:
                with p.open("r", encoding="utf-8", errors="replace") as f:
                    first_line = f.readline(MAX_REPLAY_HEADER_BYTES).strip()
                    if first_line:
                        parsed = json.loads(first_line)
                        if isinstance(parsed, dict) and parsed.get("record_type") == "header":
                            parsed.pop("record_type", None)
                            header = parsed
            except (OSError, json.JSONDecodeError):
                pass
        items.append(
            {
                "filename": p.name,
                "size_bytes": size_bytes,
                "modified_at": mtime,
                "header": header,
            }
        )
    return items


@app.get("/api/replays")
async def list_replays() -> dict[str, Any]:
    excluded = {
        sess.replay_path.name
        for sess in session_manager._sessions.values()
        if sess.replay_path is not None and session_manager.is_active_fair_replay(sess.replay_path.name)
    }
    items = await asyncio.to_thread(_list_replays_sync, REPLAYS_DIR, excluded, MAX_REPLAY_SCAN)
    return {"replays": items}


@app.get("/api/replays/{filename}")
async def get_replay(
    filename: str, offset: int = 0, limit: int = 20000
) -> dict[str, Any]:
    safe_name = Path(filename).name
    if session_manager.is_active_fair_replay(safe_name):
        raise HTTPException(
            status_code=403,
            detail="Cannot inspect replay of an active fair human match before it finishes.",
        )
    target = (REPLAYS_DIR / safe_name).resolve()
    if not target.is_relative_to(REPLAYS_DIR.resolve()) or not target.exists() or target.suffix != ".jsonl":
        raise HTTPException(status_code=404, detail="Replay file not found")
    try:
        return await asyncio.to_thread(ReplayRecorder.load, target, offset=offset, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc


def _list_arena_highlights_sync(highlights_dir: Path) -> list[dict[str, Any]]:
    idx_path = highlights_dir / "index.json"
    if not idx_path.exists():
        return []
    try:
        raw = json.loads(idx_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    out: list[dict[str, Any]] = []
    for item in raw.get("highlights", []):
        fname = Path(str(item.get("filename", ""))).name
        fp = (highlights_dir / fname).resolve()
        seat_strategies: list[str] = []
        if fp.is_relative_to(highlights_dir.resolve()) and fp.exists():
            try:
                with fp.open("r", encoding="utf-8", errors="replace") as f:
                    first = f.readline().strip()
                if first:
                    hdr = json.loads(first)
                    seat_strategies = [
                        str(s.get("strategy_id") or s.get("name") or "")
                        for s in hdr.get("seats", [])
                    ]
            except (json.JSONDecodeError, OSError):
                seat_strategies = []
        if len(seat_strategies) != 4:
            seat_strategies = [
                f"sichuan_v1:{name}" if not str(name).startswith("sichuan_v1:") else str(name)
                for name in item.get("seats", [])
            ]
        out.append(
            {
                "rank": int(item.get("rank", len(out) + 1)),
                "filename": fname,
                "seed": int(item.get("seed", 0)),
                "rot": int(item.get("rot", 0)),
                "dealer_seat": int(item.get("dealer_seat", 0)),
                "drama_score": float(item.get("drama_score", 0.0)),
                "reasons": list(item.get("reasons", [])),
                "seats": list(item.get("seats", [])),
                "seat_strategies": seat_strategies,
                "score_deltas": dict(item.get("score_deltas", {})),
                "total_turns": int(item.get("total_turns", 0)),
                "total_events": int(item.get("total_events", 0)),
            }
        )
    return out


@app.get("/api/arena/highlights")
async def list_arena_highlights() -> dict[str, Any]:
    """Read-only endpoint for Recording Studio to launch Finals Top 10 highlight seeds."""
    highlights_dir = REPLAYS_DIR / "arena_finals_highlights"
    items = await asyncio.to_thread(_list_arena_highlights_sync, highlights_dir)
    return {"available": len(items) > 0, "highlights": items}


def _run_batch_sync(config: BatchSimConfig) -> dict[str, Any]:
    runner = BatchSimulationRunner()
    return asyncio.run(runner.run_batch(config))


@app.post("/api/batch", dependencies=[Depends(require_local_or_admin)])
async def run_batch_sim(req: BatchRunRequest) -> dict[str, Any]:
    rule_presets = await asyncio.to_thread(_list_rule_presets)
    allowed_rule_ids = {r["rule_id"] for r in rule_presets}
    if req.rule_id not in allowed_rule_ids:
        raise HTTPException(status_code=400, detail=f"Unknown rule_id: {req.rule_id!r}")

    cfg = BatchSimConfig(
        rule_id=req.rule_id,
        rule_overrides=req.rule_overrides,
        seat_strategies=req.seat_strategies,
        num_rounds=req.num_rounds,
        base_seed=req.base_seed,
        rotate_seats=req.rotate_seats,
    )
    async with _batch_semaphore:
        try:
            report = await asyncio.to_thread(_run_batch_sync, cfg)
        except (ValueError, KeyError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    exported: dict[str, str] | None = None
    if req.export_report:
        jp, mp = await asyncio.to_thread(
            BatchSimulationRunner.export_reports, report, REPORTS_DIR
        )
        exported = {"json": jp.name, "markdown": mp.name}

    return {"report": report, "exported": exported}


@app.websocket("/ws/sessions/{session_id}")
async def ws_session(
    websocket: WebSocket, session_id: str, perspective: str | None = None
) -> None:
    session = session_manager.get(session_id)
    if session is None:
        await websocket.close(code=4404, reason="Session not found")
        return

    await session.register_ws(websocket, perspective=perspective)
    try:
        while True:
            msg = await websocket.receive_json()
            if isinstance(msg, dict):
                await session.handle_ws_command(websocket, msg)
    except WebSocketDisconnect:
        session.unregister_ws(websocket)
