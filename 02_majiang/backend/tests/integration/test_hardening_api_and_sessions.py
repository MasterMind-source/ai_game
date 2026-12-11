"""Integration tests for P1/P2/P3 API hardening: SSRF, admin auth, max_sessions 503, and corrupt file resilience."""

from __future__ import annotations

import importlib
import json
import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from majiang.api.app import app, require_local_or_admin
from majiang.api.session import SessionManager
from majiang.players.realtime_llm import LLMProfile
from majiang.players.realtime_llm import profile_store as profile_store_module

app_module = importlib.import_module("majiang.api.app")


def _human_session_payload() -> dict:
    return {
        "rule_id": "sichuan_blood",
        "allow_cheats": False,
        "delay_seconds": 0.0,
        "save_replay": False,
        "seats": [
            {"seat": 0, "name": "master", "kind": "human"},
            {"seat": 1, "name": "AI-1", "kind": "scripted_ai"},
            {"seat": 2, "name": "AI-2", "kind": "scripted_ai"},
            {"seat": 3, "name": "AI-3", "kind": "scripted_ai"},
        ],
    }


def _fast_ai_session_payload(seed: int = 11) -> dict:
    return {
        "rule_id": "sichuan_blood",
        "pace_mode": "fast",
        "delay_seconds": 0.0,
        "allow_cheats": False,
        "save_replay": False,
        "seed": seed,
        "seats": [
            {"seat": 0, "name": "AI-0", "kind": "scripted_ai"},
            {"seat": 1, "name": "AI-1", "kind": "scripted_ai"},
            {"seat": 2, "name": "AI-2", "kind": "scripted_ai"},
            {"seat": 3, "name": "AI-3", "kind": "scripted_ai"},
        ],
    }


def test_llm_test_rejects_arbitrary_base_url_and_ssrf_profiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_file = tmp_path / "llm_secrets.local.yaml"
    monkeypatch.setattr(profile_store_module, "DEFAULT_LOCAL_SECRETS_PATH", secrets_file)

    with TestClient(app) as client:
        # 1. Arbitrary unregistered base_url in /api/llm/test is rejected (422 extra=forbid)
        r_extra = client.post(
            "/api/llm/test",
            json={
                "profile_id": "mock_demo",
                "base_url": "http://169.254.169.254/latest/meta-data",
            },
        )
        assert r_extra.status_code == 422

        # 2. Unknown profile_id is rejected (404)
        r_unknown = client.post("/api/llm/test", json={"profile_id": "nonexistent_profile"})
        assert r_unknown.status_code == 404

        # 3. Creating profile with cloud metadata or private IP is rejected (400)
        for bad_url in (
            "http://169.254.169.254/v1",
            "http://10.0.0.1/v1",
            "http://192.168.1.1/v1",
            "file:///etc/passwd",
        ):
            r_bad = client.post(
                "/api/llm/profiles",
                json={
                    "profile_id": "evil_ssrf",
                    "base_url": bad_url,
                    "model": "gpt-test",
                },
            )
            assert r_bad.status_code == 400

        # 4. Even if a poisoned profile somehow existed on disk, /api/llm/test blocks it before dialing
        monkeypatch.setattr(
            app_module,
            "load_llm_profiles",
            lambda: {
                "poisoned": LLMProfile(
                    profile_id="poisoned",
                    model="gpt-test",
                    base_url="http://169.254.169.254/latest/meta-data",
                )
            },
        )
        r_poison = client.post("/api/llm/test", json={"profile_id": "poisoned"})
        assert r_poison.status_code == 400


def test_admin_token_and_non_loopback_authorization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_file = tmp_path / "llm_secrets.local.yaml"
    monkeypatch.setattr(profile_store_module, "DEFAULT_LOCAL_SECRETS_PATH", secrets_file)

    # 1. With MAJIANG_ADMIN_TOKEN configured: missing -> 401, wrong -> 403, valid -> 200
    monkeypatch.setenv("MAJIANG_ADMIN_TOKEN", "super-admin-token-42")
    with TestClient(app) as client:
        r_no_hdr = client.post("/api/llm/test", json={"profile_id": "mock_demo"})
        assert r_no_hdr.status_code == 401

        r_bad_hdr = client.post(
            "/api/llm/test",
            json={"profile_id": "mock_demo"},
            headers={"X-Admin-Token": "wrong-token"},
        )
        assert r_bad_hdr.status_code == 403

        r_ok = client.post(
            "/api/llm/test",
            json={"profile_id": "mock_demo"},
            headers={"X-Admin-Token": "super-admin-token-42"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["ok"] is True

        # /api/batch is also protected
        r_batch_denied = client.post(
            "/api/batch",
            json={"rule_id": "sichuan_blood", "num_rounds": 1, "export_report": False},
        )
        assert r_batch_denied.status_code == 401

    # 2. Without MAJIANG_ADMIN_TOKEN: non-loopback client IP rejected with 403, loopback passes
    monkeypatch.delenv("MAJIANG_ADMIN_TOKEN", raising=False)
    remote_req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/llm/test",
            "headers": [],
            "client": ("203.0.113.10", 54321),
        }
    )
    with pytest.raises(HTTPException) as exc_info:
        require_local_or_admin(remote_req)
    assert exc_info.value.status_code == 403

    local_req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/llm/test",
            "headers": [],
            "client": ("127.0.0.1", 54321),
        }
    )
    require_local_or_admin(local_req)


def test_import_env_api_enforces_whitelist_and_rejects_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_file = tmp_path / "llm_secrets.local.yaml"
    allowed_dir = tmp_path / "allowed_api"
    outside_dir = tmp_path / "other_dir"
    allowed_dir.mkdir()
    outside_dir.mkdir()

    outside_env = outside_dir / "leak.env"
    outside_env.write_text(
        "API_NAME=leak\nAPI_BASE_URL=https://api.example.test/v1\nAPI_MODEL=m1\nAPI_PROTOCOL=openai-chat\n",
        encoding="utf-8",
    )
    symlink_env = allowed_dir / "sym.env"
    symlink_env.symlink_to(outside_env)

    monkeypatch.setattr(profile_store_module, "DEFAULT_LOCAL_SECRETS_PATH", secrets_file)
    monkeypatch.setenv("MAJIANG_ALLOWED_ENV_DIRS", str(allowed_dir))

    with TestClient(app) as client:
        assert (
            client.post("/api/llm/profiles/import-env", json={"env_path": str(outside_env)}).status_code
            == 400
        )
        assert (
            client.post("/api/llm/profiles/import-env", json={"env_path": str(symlink_env)}).status_code
            == 400
        )
        # SSRF in pasted env_content rejected
        r_ssrf = client.post(
            "/api/llm/profiles/import-env",
            json={
                "env_content": (
                    "API_NAME=ssrf_env\n"
                    "API_BASE_URL=http://169.254.169.254/v1\n"
                    "API_MODEL=m1\n"
                    "API_PROTOCOL=openai-chat\n"
                )
            },
        )
        assert r_ssrf.status_code == 400


def test_max_sessions_hard_cap_returns_503_and_evicts_finished_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mgr = SessionManager(replays_dir=tmp_path / "replays", max_sessions=2, max_idle_seconds=60.0)
    monkeypatch.setattr(app_module, "session_manager", mgr)

    with TestClient(app) as client:
        # Create 2 active human sessions (they stay running waiting for input)
        r1 = client.post("/api/sessions", json=_human_session_payload())
        r2 = client.post("/api/sessions", json=_human_session_payload())
        assert r1.status_code == 200
        assert r2.status_code == 200
        sid1 = r1.json()["session_id"]
        sid2 = r2.json()["session_id"]

        # 3rd active session hits hard cap -> HTTP 503 with Chinese message
        r3 = client.post("/api/sessions", json=_human_session_payload())
        assert r3.status_code == 503
        assert "上限" in r3.json()["detail"]

        # Simulate sid1 becoming idle past max_idle_seconds -> evicted to allow a new session
        sess1 = mgr.get(sid1)
        assert sess1 is not None
        sess1.last_activity_at = time.monotonic() - 120.0

        r_fast = client.post("/api/sessions", json=_fast_ai_session_payload(seed=33))
        assert r_fast.status_code == 200
        fast_sid = r_fast.json()["session_id"]
        assert mgr.get(sid1) is None

        # Wait briefly for fast AI session to finish, then create another session -> evicts finished fast_sid
        for _ in range(100):
            s_fast = mgr.get(fast_sid)
            if s_fast is not None and s_fast.status == "finished":
                break
            time.sleep(0.02)
        assert mgr.get(fast_sid) is not None and mgr.get(fast_sid).status == "finished"

        r_reuse = client.post("/api/sessions", json=_human_session_payload())
        assert r_reuse.status_code == 200
        sid_reuse = r_reuse.json()["session_id"]
        assert mgr.get(fast_sid) is None

        # Clean up remaining active sessions
        client.delete(f"/api/sessions/{sid2}")
        client.delete(f"/api/sessions/{sid_reuse}")


def test_corrupted_rule_yaml_and_corrupted_replay_jsonl_api_resilience(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    # Copy real sichuan_blood.yaml + add broken YAML files
    real_sichuan = app_module.RULES_DIR / "sichuan_blood.yaml"
    (rules_dir / "sichuan_blood.yaml").write_text(real_sichuan.read_text(encoding="utf-8"), encoding="utf-8")
    (rules_dir / "broken_syntax.yaml").write_text("rule_id: [unclosed\n  bad: : yaml", encoding="utf-8")
    (rules_dir / "not_a_dict.yaml").write_text("- item1\n- item2\n", encoding="utf-8")

    replays_dir = tmp_path / "replays"
    replays_dir.mkdir()
    corrupt_replay = replays_dir / "corrupt_sample.jsonl"
    corrupt_replay.write_text(
        "\n".join(
            [
                json.dumps({"record_type": "header", "rule_id": "sichuan_blood", "seed": 99}),
                json.dumps({"record_type": "event", "seq": 1, "event_type": "round_start", "payload": {}}),
                "{truncated json line",
                json.dumps({"record_type": "settlement", "winners": [1], "is_draw": False}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(app_module, "RULES_DIR", rules_dir)
    monkeypatch.setattr(app_module, "REPLAYS_DIR", replays_dir)

    with TestClient(app) as client:
        r_meta = client.get("/api/meta")
        assert r_meta.status_code == 200
        rule_ids = [r["rule_id"] for r in r_meta.json()["rules"]]
        assert "sichuan_blood" in rule_ids

        r_list = client.get("/api/replays")
        assert r_list.status_code == 200
        assert any(it["filename"] == "corrupt_sample.jsonl" for it in r_list.json()["replays"])

        r_rep = client.get("/api/replays/corrupt_sample.jsonl")
        assert r_rep.status_code == 200
        payload = r_rep.json()
        assert payload["total_events"] == 1
        assert payload["corrupted_lines"] == 1
        assert len(payload["settlements"]) == 1
