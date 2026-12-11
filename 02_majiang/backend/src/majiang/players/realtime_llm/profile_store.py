"""Secure local LLM secret store (0600 atomic YAML) and standard 6-var .env importer."""

from __future__ import annotations

import ipaddress
import os
import re
import secrets
import socket
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from majiang.players.realtime_llm.llm_client import LLMProfile

REPO_ROOT = Path(__file__).resolve().parents[5]
DEFAULT_LOCAL_SECRETS_PATH = REPO_ROOT / "configs" / "llm_secrets.local.yaml"
DEFAULT_ALLOWED_ENV_DIRS: tuple[Path, ...] = (
    Path("/home/master/data/api"),
    REPO_ROOT / "configs",
)

_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/@+-]{1,120}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_METADATA_HOSTS = frozenset(
    {
        "metadata.google.internal",
        "metadata.goog",
        "metadata",
        "instance-data",
    }
)


def is_local_llm_allowed() -> bool:
    """Return whether loopback LLM endpoints (e.g. local Ollama) are permitted."""
    raw = os.environ.get("MAJIANG_ALLOW_LOCAL_LLM", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def get_allowed_env_dirs(allowed_dirs: Sequence[str | Path] | None = None) -> list[Path]:
    """Return resolved whitelist directories permitted for .env file import."""
    if allowed_dirs is not None:
        return [Path(d).expanduser().resolve() for d in allowed_dirs if str(d).strip()]
    env_val = os.environ.get("MAJIANG_ALLOWED_ENV_DIRS", "").strip()
    if env_val:
        return [
            Path(part.strip()).expanduser().resolve()
            for part in env_val.split(",")
            if part.strip()
        ]
    return [d.expanduser().resolve() for d in DEFAULT_ALLOWED_ENV_DIRS]


def validate_llm_base_url(url: str, *, allow_local_llm: bool | None = None) -> str:
    """Validate an LLM base_url against SSRF (blocks cloud metadata, private/link-local/multicast IPs).

    Loopback hosts (127.0.0.1 / ::1 / localhost) are permitted only when MAJIANG_ALLOW_LOCAL_LLM is enabled.
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("base_url 不能为空。")
    if len(cleaned) > 300:
        raise ValueError("base_url 长度不能超过 300 字符。")
    if _CONTROL_CHARS_RE.search(cleaned) or any(ch.isspace() for ch in cleaned):
        raise ValueError("base_url 包含非法空白或控制字符。")

    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"base_url 仅允许 http/https 协议，收到: {scheme!r}")
    if parsed.username or parsed.password:
        raise ValueError("base_url 不允许包含内嵌账号密码。")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("base_url 端口号非法。") from exc

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("base_url 缺少合法主机名。")

    local_ok = is_local_llm_allowed() if allow_local_llm is None else allow_local_llm

    if host in _BLOCKED_METADATA_HOSTS or host.endswith(".internal"):
        raise ValueError(f"base_url 拒绝访问云元数据或内部保留域名: {host!r}")

    if host == "localhost" or host.endswith(".localhost"):
        if not local_ok:
            raise ValueError(
                "当前配置禁止访问本地环回 LLM 地址（需开启 MAJIANG_ALLOW_LOCAL_LLM）。"
            )
        return cleaned

    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        # Also catch integer / hex / octal / shorthand IPv4 literals (e.g. 2852039166, 0xa9fea9fe)
        try:
            packed = socket.inet_aton(host)
            ip_obj = ipaddress.IPv4Address(packed)
        except OSError:
            ip_obj = None

    if ip_obj is not None:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        if ip_obj.is_loopback:
            if not local_ok:
                raise ValueError(
                    "当前配置禁止访问本地环回 LLM 地址（需开启 MAJIANG_ALLOW_LOCAL_LLM）。"
                )
            return cleaned
        if ip_obj.is_unspecified:
            raise ValueError(f"base_url 拒绝未指定地址: {host!r}")
        if ip_obj.is_link_local:
            raise ValueError(f"base_url 拒绝链路本地/云元数据地址: {host!r}")
        if ip_obj.is_multicast:
            raise ValueError(f"base_url 拒绝多播地址: {host!r}")
        if ip_obj.is_reserved:
            raise ValueError(f"base_url 拒绝保留地址: {host!r}")
        if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in _CGNAT_NET:
            raise ValueError(f"base_url 拒绝云内网/共享地址段: {host!r}")
        if ip_obj.is_private:
            raise ValueError(f"base_url 拒绝私网地址: {host!r}")

    return cleaned


def _validate_profile_fields(
    *,
    profile_id: str,
    name: str | None,
    provider: str,
    base_url: str,
    model: str,
) -> tuple[str, str, str, str, str]:
    pid = (profile_id or "").strip()
    if not pid or pid == "mock_demo" or not _PROFILE_ID_RE.match(pid):
        raise ValueError(
            "API_NAME / profile_id 非法（仅允许 1-64 位字母、数字、下划线、点或短横线，且不能为 mock_demo）。"
        )
    clean_name = (name or pid).strip()
    if not clean_name or len(clean_name) > 80 or _CONTROL_CHARS_RE.search(clean_name):
        raise ValueError("显示名称非法（1-80 字符且不能包含控制字符）。")
    clean_provider = (provider or "openai_compatible").strip()
    if not clean_provider or len(clean_provider) > 80 or _CONTROL_CHARS_RE.search(clean_provider):
        raise ValueError("API_PROVIDER 非法（1-80 字符且不能包含控制字符）。")
    clean_model = (model or "").strip()
    if not clean_model or not _MODEL_RE.match(clean_model):
        raise ValueError(
            "API_MODEL 非法（仅允许 1-120 位常规模型标识字符，不含空白或控制字符）。"
        )
    clean_url = validate_llm_base_url(base_url)
    return pid, clean_name, clean_provider, clean_url, clean_model


def _resolve_allowed_env_path(
    env_path: str | Path,
    allowed_dirs: Sequence[str | Path] | None = None,
) -> tuple[Path, Path]:
    """Validate and resolve env_path strictly inside allowed_dirs while rejecting symlinks."""
    raw_str = str(env_path).strip()
    if not raw_str or "\x00" in raw_str:
        raise ValueError("非法的 .env 路径。")

    dirs = get_allowed_env_dirs(allowed_dirs)
    if not dirs:
        raise ValueError("未配置允许的 .env 导入目录白名单。")

    is_bare_name = "/" not in raw_str and "\\" not in raw_str and raw_str not in (".", "..")
    if is_bare_name:
        found: Path | None = None
        for d in dirs:
            c = d / raw_str
            if c.is_symlink() or c.exists():
                found = c
                break
        if found is None:
            raise FileNotFoundError(f"在允许的 .env 目录中未找到文件: {raw_str}")
        candidate = found
    else:
        candidate = Path(raw_str).expanduser()

    if candidate.is_symlink():
        raise ValueError(f"拒绝导入符号链接路径: {candidate.name}")
    if not candidate.exists():
        raise FileNotFoundError(f"路径不存在: {candidate.name}")

    resolved = candidate.resolve()
    matched_dir = next((d for d in dirs if resolved.is_relative_to(d)), None)
    if matched_dir is None:
        raise ValueError(
            "路径不在允许的 .env 导入目录白名单（MAJIANG_ALLOWED_ENV_DIRS）内。"
        )

    # Reject any intermediate symlink inside matched_dir
    cur = candidate
    while True:
        if cur.is_symlink():
            raise ValueError(f"路径包含不允许的符号链接: {cur.name}")
        parent = cur.parent
        if parent == cur:
            break
        try:
            parent_resolved = parent.resolve()
        except OSError:
            break
        if not parent_resolved.is_relative_to(matched_dir) or parent_resolved == matched_dir:
            break
        cur = parent

    if not resolved.is_dir():
        st = resolved.stat()
        if not stat.S_ISREG(st.st_mode) or resolved.suffix.lower() != ".env":
            raise ValueError("仅允许导入普通 .env 文件。")

    return resolved, matched_dir


def _atomic_write_secret_yaml(path: Path, payload: dict[str, Any]) -> None:
    """Atomically write YAML with strict 0600 permissions (same-dir temp file + os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name = f".{path.name}.tmp.{os.getpid()}.{secrets.token_hex(6)}"
    tmp_path = path.parent / tmp_name
    serialized = yaml.safe_dump(
        payload,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    if not serialized.endswith("\n"):
        serialized += "\n"

    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _read_local_raw(secrets_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(secrets_path) if secrets_path else DEFAULT_LOCAL_SECRETS_PATH
    if not path.exists():
        return {"profiles": {}}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        return {"profiles": {}}
    profiles = raw.get("profiles")
    if not isinstance(profiles, dict):
        profiles = {}
    return {"profiles": profiles}


def load_local_secret_profiles(
    secrets_path: str | Path | None = None,
) -> dict[str, LLMProfile]:
    """Load locally persisted LLM profiles from configs/llm_secrets.local.yaml."""
    raw = _read_local_raw(secrets_path)
    out: dict[str, LLMProfile] = {}
    for pid, spec in raw["profiles"].items():
        if not isinstance(spec, dict):
            continue
        protocol = str(spec.get("protocol") or "openai-chat").strip().lower()
        if protocol != "openai-chat":
            continue
        out[str(pid)] = LLMProfile(
            profile_id=str(pid),
            name=str(spec.get("name") or pid),
            provider=str(spec.get("provider") or "openai_compatible"),
            model=str(spec.get("model") or "gpt-4o-mini"),
            base_url=str(spec.get("base_url") or "https://api.openai.com/v1"),
            api_key_env=str(spec.get("api_key_env") or ""),
            api_key=str(spec["api_key"]) if spec.get("api_key") else None,
            protocol=protocol,
            temperature=float(spec.get("temperature", 0.3)),
            timeout_seconds=float(spec.get("timeout_seconds", 20.0)),
            fallback_strategy=str(spec.get("fallback_strategy") or "greedy_shanten"),
            source=str(spec.get("source") or "local_secrets"),
        )
    return out


def upsert_local_secret_profile(
    *,
    profile_id: str,
    model: str,
    base_url: str,
    api_key: str | None = None,
    provider: str = "openai_compatible",
    name: str | None = None,
    protocol: str = "openai-chat",
    temperature: float = 0.3,
    timeout_seconds: float = 20.0,
    fallback_strategy: str = "greedy_shanten",
    source: str = "local_secrets",
    secrets_path: str | Path | None = None,
) -> LLMProfile:
    """Create or update a profile in configs/llm_secrets.local.yaml (preserving key if omitted)."""
    proto = protocol.strip().lower()
    if proto != "openai-chat":
        raise ValueError(f"Unsupported protocol {protocol!r}; only 'openai-chat' is supported.")

    path = Path(secrets_path) if secrets_path else DEFAULT_LOCAL_SECRETS_PATH
    raw = _read_local_raw(path)
    raw_pid = (profile_id or "").strip()
    existing = raw["profiles"].get(raw_pid) if isinstance(raw["profiles"].get(raw_pid), dict) else {}

    pid, clean_name, clean_provider, clean_url, clean_model = _validate_profile_fields(
        profile_id=raw_pid,
        name=name or existing.get("name") or raw_pid,
        provider=provider,
        base_url=base_url,
        model=model,
    )

    resolved_key: str | None = None
    if api_key is not None and api_key.strip():
        resolved_key = api_key.strip()
    elif existing.get("api_key"):
        resolved_key = str(existing["api_key"])

    entry: dict[str, Any] = {
        "name": clean_name,
        "provider": clean_provider,
        "base_url": clean_url,
        "model": clean_model,
        "protocol": proto,
        "temperature": float(temperature),
        "timeout_seconds": float(timeout_seconds),
        "fallback_strategy": fallback_strategy.strip() or "greedy_shanten",
        "source": source,
    }
    if resolved_key:
        entry["api_key"] = resolved_key

    raw["profiles"][pid] = entry
    _atomic_write_secret_yaml(path, raw)
    return load_local_secret_profiles(path)[pid]


def delete_local_secret_profile(
    profile_id: str,
    *,
    secrets_path: str | Path | None = None,
) -> bool:
    """Delete a profile from configs/llm_secrets.local.yaml."""
    path = Path(secrets_path) if secrets_path else DEFAULT_LOCAL_SECRETS_PATH
    raw = _read_local_raw(path)
    if profile_id not in raw["profiles"]:
        return False
    del raw["profiles"][profile_id]
    _atomic_write_secret_yaml(path, raw)
    return True


def parse_standard_env_text(content: str) -> dict[str, str]:
    """Parse KEY=VALUE lines from a standard 6-variable API .env file."""
    parsed: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        key = k.strip()
        val = v.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            parsed[key] = val
    return parsed


def parse_standard_env_file(env_path: str | Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read a standard 6-var .env file and validate API_PROTOCOL == 'openai-chat'.

    Returns (profile_kwargs, skip_reason). Never includes raw file contents in errors.
    """
    p = Path(env_path)
    if p.is_symlink():
        return None, f"拒绝符号链接: {p.name}"
    if not p.exists() or not p.is_file():
        return None, f"文件不存在: {p.name}"
    if p.suffix.lower() != ".env":
        return None, f"跳过非 .env 文件: {p.name}"
    st = p.stat()
    if not stat.S_ISREG(st.st_mode):
        return None, f"跳过非常规文件: {p.name}"

    env_map = parse_standard_env_text(p.read_text(encoding="utf-8"))
    protocol = env_map.get("API_PROTOCOL", "openai-chat").strip().lower()
    if protocol != "openai-chat":
        return None, f"跳过非对话协议 ({protocol}): {p.name}"

    api_name = (env_map.get("API_NAME") or p.stem).strip()
    base_url = env_map.get("API_BASE_URL", "").strip()
    model = env_map.get("API_MODEL", "").strip()
    api_key = env_map.get("API_KEY", "").strip()
    provider = (env_map.get("API_PROVIDER") or "openai_compatible").strip()

    if not base_url or not model:
        return None, f"缺少 API_BASE_URL 或 API_MODEL: {p.name}"

    return (
        {
            "profile_id": api_name,
            "name": api_name,
            "provider": provider,
            "base_url": base_url,
            "model": model,
            "api_key": api_key or None,
            "protocol": protocol,
            "source": "env_import",
        },
        None,
    )


def import_env_profiles(
    *,
    env_path: str | Path | None = None,
    env_content: str | None = None,
    secrets_path: str | Path | None = None,
    allowed_dirs: Sequence[str | Path] | None = None,
) -> dict[str, Any]:
    """Import one .env file, a directory of *.env files, or pasted .env content into local secrets.

    Only API_PROTOCOL=openai-chat entries are imported; openai-images etc. are cleanly skipped.
    File paths are restricted to allowed_dirs / MAJIANG_ALLOWED_ENV_DIRS and symlinks are rejected.
    """
    imported: list[dict[str, Any]] = []
    skipped: list[str] = []

    if env_content is not None and env_content.strip():
        env_map = parse_standard_env_text(env_content)
        protocol = env_map.get("API_PROTOCOL", "openai-chat").strip().lower()
        if protocol != "openai-chat":
            skipped.append(f"跳过非对话协议 ({protocol})")
        else:
            api_name = (env_map.get("API_NAME") or "custom_env").strip()
            base_url = env_map.get("API_BASE_URL", "").strip()
            model = env_map.get("API_MODEL", "").strip()
            if not base_url or not model:
                raise ValueError("env_content 缺少 API_BASE_URL 或 API_MODEL。")
            prof = upsert_local_secret_profile(
                profile_id=api_name,
                name=api_name,
                provider=(env_map.get("API_PROVIDER") or "openai_compatible").strip(),
                base_url=base_url,
                model=model,
                api_key=env_map.get("API_KEY", "").strip() or None,
                protocol=protocol,
                source="env_import",
                secrets_path=secrets_path,
            )
            imported.append(prof.to_public_dict())

    if env_path is not None and str(env_path).strip():
        resolved, matched_dir = _resolve_allowed_env_path(env_path, allowed_dirs=allowed_dirs)
        is_dir = resolved.is_dir()
        files = sorted(resolved.glob("*.env")) if is_dir else [resolved]
        for f in files:
            if f.is_symlink():
                if not is_dir:
                    raise ValueError(f"拒绝导入符号链接路径: {f.name}")
                skipped.append(f"跳过符号链接: {f.name}")
                continue
            f_resolved = f.resolve()
            if not f_resolved.is_relative_to(matched_dir):
                if not is_dir:
                    raise ValueError("路径不在允许的 .env 导入目录白名单内。")
                skipped.append(f"跳过越界文件: {f.name}")
                continue
            spec, reason = parse_standard_env_file(f_resolved)
            if reason is not None or spec is None:
                skipped.append(reason or f"跳过 {f.name}")
                continue
            try:
                prof = upsert_local_secret_profile(**spec, secrets_path=secrets_path)
            except ValueError as exc:
                if not is_dir:
                    raise
                skipped.append(f"跳过非法配置 ({f.name}): {exc}")
                continue
            imported.append(prof.to_public_dict())

    return {"imported": imported, "skipped": skipped}
