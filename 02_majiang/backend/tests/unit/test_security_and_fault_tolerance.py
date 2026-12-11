"""Unit tests for P1 security boundaries (.env path whitelist, symlink rejection, SSRF) and P3 fault tolerance."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from majiang.analytics.recorder import ReplayRecorder
from majiang.players.realtime_llm.profile_store import (
    import_env_profiles,
    upsert_local_secret_profile,
    validate_llm_base_url,
)


def _valid_env_text(name: str = "demo_chat", base_url: str = "https://api.example.test/v1") -> str:
    return (
        f"API_NAME={name}\n"
        "API_PROVIDER=testprov\n"
        f"API_BASE_URL={base_url}\n"
        "API_KEY=sk-unit-fake-key-12345678\n"
        "API_MODEL=gpt-test-1\n"
        "API_PROTOCOL=openai-chat\n"
    )


class TestEnvImportSecurity:
    def test_rejects_outside_allowed_dirs_and_dotdot_escape(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        allowed_dir = tmp_path / "allowed"
        outside_dir = tmp_path / "outside"
        allowed_dir.mkdir()
        outside_dir.mkdir()
        outside_env = outside_dir / "secret.env"
        outside_env.write_text(_valid_env_text("outside_llm"), encoding="utf-8")

        secrets_file = tmp_path / "secrets.yaml"
        monkeypatch.setenv("MAJIANG_ALLOWED_ENV_DIRS", str(allowed_dir))

        # Direct outside path rejected
        with pytest.raises(ValueError, match="白名单"):
            import_env_profiles(env_path=outside_env, secrets_path=secrets_file)

        # ../ traversal escaping allowed dir rejected
        traversal_path = f"{allowed_dir}/../outside/secret.env"
        with pytest.raises(ValueError, match="白名单"):
            import_env_profiles(env_path=traversal_path, secrets_path=secrets_file)

    def test_rejects_symlinks_and_non_env_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        allowed_dir = tmp_path / "allowed"
        outside_dir = tmp_path / "outside"
        allowed_dir.mkdir()
        outside_dir.mkdir()

        outside_env = outside_dir / "real.env"
        outside_env.write_text(_valid_env_text("escaped"), encoding="utf-8")
        inside_env = allowed_dir / "good.env"
        inside_env.write_text(_valid_env_text("good_llm"), encoding="utf-8")

        # Symlink inside allowed dir pointing outside
        link_out = allowed_dir / "link_out.env"
        link_out.symlink_to(outside_env)

        # Symlink inside allowed dir pointing inside
        link_in = allowed_dir / "link_in.env"
        link_in.symlink_to(inside_env)

        # Non-.env file inside allowed dir
        txt_file = allowed_dir / "notes.txt"
        txt_file.write_text(_valid_env_text("txt_llm"), encoding="utf-8")

        secrets_file = tmp_path / "secrets.yaml"
        monkeypatch.setenv("MAJIANG_ALLOWED_ENV_DIRS", str(allowed_dir))

        with pytest.raises(ValueError, match="符号链接"):
            import_env_profiles(env_path=link_out, secrets_path=secrets_file)

        with pytest.raises(ValueError, match="符号链接"):
            import_env_profiles(env_path=link_in, secrets_path=secrets_file)

        with pytest.raises(ValueError, match=r"\.env"):
            import_env_profiles(env_path=txt_file, secrets_path=secrets_file)

        # Directory scan imports good.env and skips symlinks without reading them
        res = import_env_profiles(env_path=allowed_dir, secrets_path=secrets_file)
        imported_ids = [p["profile_id"] for p in res["imported"]]
        assert imported_ids == ["good_llm"]
        assert any("符号链接" in s for s in res["skipped"])

    def test_allows_bare_filename_and_env_content_and_validates_fields(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        allowed_dir = tmp_path / "allowed"
        allowed_dir.mkdir()
        (allowed_dir / "bare_ok.env").write_text(_valid_env_text("bare_ok"), encoding="utf-8")

        secrets_file = tmp_path / "secrets.yaml"
        monkeypatch.setenv("MAJIANG_ALLOWED_ENV_DIRS", str(allowed_dir))

        # Bare filename resolves automatically within allowed_dir
        res_bare = import_env_profiles(env_path="bare_ok.env", secrets_path=secrets_file)
        assert [p["profile_id"] for p in res_bare["imported"]] == ["bare_ok"]

        # Pasted env_content works
        res_content = import_env_profiles(
            env_content=_valid_env_text("pasted_llm"),
            secrets_path=secrets_file,
        )
        assert [p["profile_id"] for p in res_content["imported"]] == ["pasted_llm"]

        # Invalid API_NAME / API_MODEL rejected
        with pytest.raises(ValueError, match="API_NAME"):
            import_env_profiles(
                env_content=_valid_env_text("bad name with spaces!"),
                secrets_path=secrets_file,
            )
        with pytest.raises(ValueError, match="API_MODEL"):
            upsert_local_secret_profile(
                profile_id="ok_id",
                model="invalid model\nwith newline",
                base_url="https://api.example.test/v1",
                secrets_path=secrets_file,
            )


class TestSSRFValidation:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "http://169.254.169.254/latest/meta-data/",
            "http://169.254.169.254/v1",
            "http://metadata.google.internal/computeMetadata/v1",
            "http://100.100.100.200/latest/meta-data",
            "http://[::ffff:169.254.169.254]/v1",
            "http://2852039166/v1",
            "http://10.0.0.1:8080/v1",
            "http://172.16.0.10/v1",
            "http://192.168.1.50/v1",
            "http://[fe80::1]/v1",
            "http://[fc00::1]/v1",
            "http://0.0.0.0:11434/v1",
            "http://224.0.0.1/v1",
            "file:///etc/passwd",
            "ftp://api.example.test/v1",
            "gopher://127.0.0.1:6379/_INFO",
            "https://user:pass@api.example.test/v1",
        ],
    )
    def test_blocks_metadata_private_and_bad_schemes(self, bad_url: str) -> None:
        with pytest.raises(ValueError):
            validate_llm_base_url(bad_url)

    def test_loopback_respects_allow_local_llm_flag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("MAJIANG_ALLOW_LOCAL_LLM", "1")
        assert validate_llm_base_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"
        assert validate_llm_base_url("http://localhost:11434/v1") == "http://localhost:11434/v1"
        assert validate_llm_base_url("http://[::1]:11434/v1") == "http://[::1]:11434/v1"

        monkeypatch.setenv("MAJIANG_ALLOW_LOCAL_LLM", "0")
        for url in (
            "http://127.0.0.1:11434/v1",
            "http://localhost:11434/v1",
            "http://[::1]:11434/v1",
        ):
            with pytest.raises(ValueError, match="MAJIANG_ALLOW_LOCAL_LLM"):
                validate_llm_base_url(url)

    def test_allows_standard_public_https_endpoints(self) -> None:
        assert validate_llm_base_url("https://api.deepseek.com") == "https://api.deepseek.com"
        assert (
            validate_llm_base_url("https://ark.cn-beijing.volces.com/api/v3")
            == "https://ark.cn-beijing.volces.com/api/v3"
        )


def test_replay_recorder_tolerates_corrupted_and_non_dict_jsonl_lines(tmp_path: Path) -> None:
    replay_file = tmp_path / "broken_tail.jsonl"
    lines = [
        json.dumps({"record_type": "header", "rule_id": "sichuan_blood", "seed": 7}),
        json.dumps({"record_type": "event", "seq": 1, "event_type": "round_start", "payload": {}}),
        '{"record_type": "event", "seq": 2, "truncated": ',  # corrupted JSON
        json.dumps(["not", "a", "dict"]),  # non-dict JSON line
        json.dumps({"record_type": "event", "seq": 3, "event_type": "discard", "payload": {"tile": "1W"}}),
        json.dumps({"record_type": "settlement", "winners": [0], "is_draw": False}),
    ]
    replay_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    data = ReplayRecorder.load(replay_file)
    assert data["header"]["rule_id"] == "sichuan_blood"
    assert data["total_events"] == 2
    assert len(data["events"]) == 2
    assert data["corrupted_lines"] == 2
    assert len(data["settlements"]) == 1
