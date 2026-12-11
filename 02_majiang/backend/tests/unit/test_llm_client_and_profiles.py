"""Unit and API tests for Step 1: hardened LLM client, local secret store (0600), .env import, and CRUD."""

from __future__ import annotations

import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from majiang.api.app import app as fastapi_app
from majiang.players.realtime_llm import (
    OpenAICompatibleLLMClient,
    delete_local_secret_profile,
    extract_json_object,
    import_env_profiles,
    load_local_secret_profiles,
    mask_api_key,
    normalize_openai_base_url,
    strip_think_tags,
    upsert_local_secret_profile,
)
from majiang.players.realtime_llm import profile_store as profile_store_module


def test_normalize_openai_base_url_variants() -> None:
    assert normalize_openai_base_url("https://www.aiwanwu.cc/v1") == (
        "https://www.aiwanwu.cc/v1",
        None,
    )
    assert normalize_openai_base_url("https://ark.cn-beijing.volces.com/api/v3/") == (
        "https://ark.cn-beijing.volces.com/api/v3",
        None,
    )
    assert normalize_openai_base_url("https://api.zcapi.xyz") == (
        "https://api.zcapi.xyz/v1",
        "https://api.zcapi.xyz",
    )
    assert normalize_openai_base_url("https://api.deepseek.com/") == (
        "https://api.deepseek.com/v1",
        "https://api.deepseek.com",
    )
    assert normalize_openai_base_url("https://example.com/v1/chat/completions") == (
        "https://example.com/v1",
        None,
    )


def test_strip_think_tags_and_extract_json() -> None:
    raw = """<think>
    我先算一下手牌向听数，打1W比较好。
    这里有个花括号 {not valid json} 干扰。
    </think>
    ```json
    {"action_index": 2, "reasoning_summary": "先打缺门", "utterance": null}
    ```"""
    stripped = strip_think_tags(raw)
    assert "<think>" not in stripped
    data = extract_json_object(raw)
    assert data["action_index"] == 2
    assert data["reasoning_summary"] == "先打缺门"


def test_mask_api_key() -> None:
    assert mask_api_key(None) is None
    assert mask_api_key("") is None
    assert mask_api_key("abcd") == "***"
    assert mask_api_key("sk-61234567893297") == "sk-6***3297"


@pytest.mark.asyncio
async def test_client_response_format_400_auto_downgrade() -> None:
    calls: list[dict[str, Any]] = []

    class FakeBadRequest(Exception):
        status_code = 400

    class FakeCompletions:
        async def create(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            if "response_format" in kwargs:
                raise FakeBadRequest("HTTP 400 Bad Request: invalid parameter")
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content='<think>thinking</think>{"action_index": 1, "reasoning_summary": "ok", "utterance": null}'
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=12, completion_tokens=8),
            )

    client = OpenAICompatibleLLMClient(api_key="sk-test-secret", base_url="https://example.com/v1")
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))

    resp1 = await client.complete_json(
        system_prompt="sys", user_prompt="usr", model="test-model", timeout_seconds=5.0
    )
    assert resp1.data["action_index"] == 1
    assert resp1.json_mode_used is False
    assert len(calls) == 2
    assert "response_format" in calls[0]
    assert "response_format" not in calls[1]

    # Second call remembers json_mode_supported=False and skips the failing 400 roundtrip
    resp2 = await client.complete_json(
        system_prompt="sys", user_prompt="usr", model="test-model", timeout_seconds=5.0
    )
    assert resp2.data["action_index"] == 1
    assert len(calls) == 3
    assert "response_format" not in calls[2]


def test_local_secret_store_0600_and_env_import(tmp_path: Path) -> None:
    secrets_file = tmp_path / "llm_secrets.local.yaml"
    prof = upsert_local_secret_profile(
        profile_id="demo_p",
        model="gpt-demo",
        base_url="https://example.com/v1",
        api_key="sk-super-secret-9999",
        secrets_path=secrets_file,
    )
    assert secrets_file.exists()
    mode = stat.S_IMODE(secrets_file.stat().st_mode)
    assert mode == 0o600

    pub = prof.to_public_dict()
    assert "api_key" not in pub
    assert pub["api_key_configured"] is True
    assert pub["api_key_masked"] == "sk-s***9999"
    assert "super-secret" not in str(pub)

    # Updating without passing api_key preserves stored secret
    updated = upsert_local_secret_profile(
        profile_id="demo_p",
        model="gpt-demo-v2",
        base_url="https://example.com/v1",
        api_key=None,
        secrets_path=secrets_file,
    )
    assert updated.model == "gpt-demo-v2"
    assert updated.resolved_api_key() == "sk-super-secret-9999"

    # Standard 6-var .env import: loads openai-chat, skips openai-images
    env_dir = tmp_path / "envs"
    env_dir.mkdir()
    (env_dir / "chat_one.env").write_text(
        "API_NAME=chat_one\n"
        "API_PROVIDER=testprov\n"
        "API_BASE_URL=https://api.example.test/v1\n"
        "API_KEY=sk-chat-12345678\n"
        "API_MODEL=model-chat\n"
        "API_PROTOCOL=openai-chat\n",
        encoding="utf-8",
    )
    (env_dir / "img_one.env").write_text(
        "API_NAME=img_one\n"
        "API_PROVIDER=imgprov\n"
        "API_BASE_URL=https://img.example.test/v1\n"
        "API_KEY=sk-img-12345678\n"
        "API_MODEL=gpt-image-2.5\n"
        "API_PROTOCOL=openai-images\n",
        encoding="utf-8",
    )
    res = import_env_profiles(
        env_path=env_dir,
        secrets_path=secrets_file,
        allowed_dirs=[env_dir],
    )
    assert len(res["imported"]) == 1
    assert res["imported"][0]["profile_id"] == "chat_one"
    assert "api_key" not in res["imported"][0]
    assert len(res["skipped"]) == 1
    assert "openai-images" in res["skipped"][0]

    loaded = load_local_secret_profiles(secrets_file)
    assert "chat_one" in loaded
    assert "img_one" not in loaded
    assert delete_local_secret_profile("demo_p", secrets_path=secrets_file) is True
    assert "demo_p" not in load_local_secret_profiles(secrets_file)


def test_llm_profiles_rest_crud_never_leaks_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secrets_file = tmp_path / "llm_secrets.local.yaml"
    monkeypatch.setattr(profile_store_module, "DEFAULT_LOCAL_SECRETS_PATH", secrets_file)

    client = TestClient(fastapi_app)
    r_create = client.post(
        "/api/llm/profiles",
        json={
            "profile_id": "unit_test_llm",
            "name": "测试模型",
            "provider": "openai_compatible",
            "base_url": "https://api.example.test/v1",
            "model": "gpt-test",
            "api_key": "sk-never-leak-this-value-7788",
        },
    )
    assert r_create.status_code == 200
    body_text = r_create.text
    assert "never-leak-this-value" not in body_text
    assert r_create.json()["profile"]["api_key_masked"] == "sk-n***7788"

    r_list = client.get("/api/llm/profiles")
    assert r_list.status_code == 200
    assert "never-leak-this-value" not in r_list.text
    pids = [p["profile_id"] for p in r_list.json()["profiles"]]
    assert "unit_test_llm" in pids

    r_test = client.post("/api/llm/test", json={"profile_id": "mock_demo"})
    assert r_test.status_code == 200
    assert r_test.json()["ok"] is True

    r_del = client.delete("/api/llm/profiles/unit_test_llm")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True
