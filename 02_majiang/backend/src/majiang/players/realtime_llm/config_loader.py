"""Dynamic loader for AI defaults, external presets, prompt presets, personas, and speech banks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[5]


@dataclass
class SpeechBank:
    bank_id: str
    name: str
    description: str = ""
    utterances: list[str] = field(default_factory=list)


@dataclass
class PromptPreset:
    """Hot-loaded markdown prompt preset for decision AI or human advisor."""

    preset_id: str
    name: str
    description: str
    content: str
    filename: str

    def to_meta_dict(self) -> dict[str, Any]:
        return {
            "preset_id": self.preset_id,
            "name": self.name,
            "description": self.description,
            "filename": self.filename,
            "preview": self.content[:140],
        }


def load_ai_defaults(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load configs/ai_defaults.yaml with safe neutral fallbacks."""
    defaults: dict[str, Any] = {
        "default_scripted_strategy": "greedy_shanten",
        "default_llm_profile": "mock_demo",
        "default_prompt_mode": "none",
        "default_decision_preset_id": None,
        "default_context_mode": "structured_context",
        "default_chat_enabled": False,
        "default_ignore_table_chat": False,
        "default_persona_id": None,
        "default_speech_bank_id": "default",
        "default_chat_cooldown_turns": 2,
        "default_chat_max_chars": 45,
        "default_human_name": "master",
        "default_ai_names": ["AI-1", "AI-2", "AI-3", "AI-4"],
    }
    path = Path(config_path) if config_path else (REPO_ROOT / "configs" / "ai_defaults.yaml")
    if path.exists():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(raw, dict):
            defaults.update(raw)
    return defaults


def load_ai_presets(presets_dir: str | Path | None = None) -> dict[str, dict[str, Any]]:
    """Dynamically scan configs/ai_presets/*.yaml for optional named AI presets."""
    directory = Path(presets_dir) if presets_dir else (REPO_ROOT / "configs" / "ai_presets")
    presets: dict[str, dict[str, Any]] = {}
    if not directory.exists():
        return presets
    for p in sorted(directory.glob("*.yaml")):
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if isinstance(raw, dict):
            pid = str(raw.get("preset_id") or p.stem)
            raw["preset_id"] = pid
            raw.setdefault("name", pid)
            presets[pid] = raw
    return presets


def _load_markdown_prompt_presets(directory: Path) -> dict[str, PromptPreset]:
    presets: dict[str, PromptPreset] = {}
    if not directory.exists():
        return presets
    for p in sorted(directory.glob("*.md")):
        if p.name.lower() == "readme.md":
            continue
        raw_text = p.read_text(encoding="utf-8").strip()
        if not raw_text:
            continue
        lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
        name = p.stem
        desc = ""
        if lines and lines[0].startswith("#"):
            name = lines[0].lstrip("#").strip() or p.stem
            if len(lines) > 1:
                desc = lines[1].lstrip("- ").strip()[:100]
        elif lines:
            desc = lines[0][:100]
        presets[p.stem] = PromptPreset(
            preset_id=p.stem,
            name=name,
            description=desc,
            content=raw_text,
            filename=p.name,
        )
    return presets


def load_decision_presets(presets_dir: str | Path | None = None) -> dict[str, PromptPreset]:
    """Hot-load external decision prompt presets from prompt/decision_presets/*.md."""
    directory = Path(presets_dir) if presets_dir else (REPO_ROOT / "prompt" / "decision_presets")
    return _load_markdown_prompt_presets(directory)


def load_advisor_presets(presets_dir: str | Path | None = None) -> dict[str, PromptPreset]:
    """Hot-load external advisor prompt presets from prompt/advisor_presets/*.md."""
    directory = Path(presets_dir) if presets_dir else (REPO_ROOT / "prompt" / "advisor_presets")
    return _load_markdown_prompt_presets(directory)


def load_speech_banks(banks_dir: str | Path | None = None) -> dict[str, SpeechBank]:
    """Dynamically scan prompt/speech_banks/*.yaml for externalized utterance libraries."""
    directory = Path(banks_dir) if banks_dir else (REPO_ROOT / "prompt" / "speech_banks")
    banks: dict[str, SpeechBank] = {}
    if not directory.exists():
        return banks
    for p in sorted(directory.glob("*.yaml")):
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            continue
        bid = str(raw.get("bank_id") or p.stem)
        utterances = [str(u).strip() for u in (raw.get("utterances") or []) if str(u).strip()]
        banks[bid] = SpeechBank(
            bank_id=bid,
            name=str(raw.get("name") or bid),
            description=str(raw.get("description") or ""),
            utterances=utterances,
        )
    return banks


def resolve_seat_utterances(
    custom_utterances: list[str] | None = None,
    speech_bank_id: str | None = None,
    *,
    banks_dir: str | Path | None = None,
) -> list[str]:
    """Resolve utterance pool by precedence: seat custom_utterances > speech_bank_id > default bank.

    Returns an empty list if no external bank exists (never injects hidden hardcoded lines).
    """
    cleaned_custom = [str(u).strip() for u in (custom_utterances or []) if str(u).strip()]
    if cleaned_custom:
        return cleaned_custom

    banks = load_speech_banks(banks_dir)
    if speech_bank_id and speech_bank_id in banks and banks[speech_bank_id].utterances:
        return list(banks[speech_bank_id].utterances)
    if "default" in banks and banks["default"].utterances:
        return list(banks["default"].utterances)
    return []
