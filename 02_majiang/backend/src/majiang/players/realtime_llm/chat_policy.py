"""Chat gating, dynamic persona loader, cooldown, style/utterance overrides for Realtime LLM players."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[5]


@dataclass(frozen=True)
class ChatPersona:
    persona_id: str
    name: str
    style: str
    talk_probability: float = 0.3
    cooldown_turns: int = 2


def load_chat_personas(
    config_path: str | Path | None = None,
    *,
    personas_dir: str | Path | None = None,
) -> dict[str, ChatPersona]:
    """Load optional personas from prompt/personas/*.yaml and legacy prompt/chat_personas.yaml."""
    personas: dict[str, ChatPersona] = {}

    legacy_path = Path(config_path) if config_path else (REPO_ROOT / "prompt" / "chat_personas.yaml")
    if legacy_path.exists():
        raw = yaml.safe_load(legacy_path.read_text(encoding="utf-8")) or {}
        for pid, spec in (raw.get("personas") or {}).items():
            personas[pid] = ChatPersona(
                persona_id=pid,
                name=str(spec.get("name", pid)),
                style=str(spec.get("style", "")),
                talk_probability=float(spec.get("talk_probability", 0.3)),
                cooldown_turns=int(spec.get("cooldown_turns", 2)),
            )

    ext_dir = Path(personas_dir) if personas_dir else (REPO_ROOT / "prompt" / "personas")
    if ext_dir.exists():
        for p in sorted(ext_dir.glob("*.yaml")):
            spec = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            if not isinstance(spec, dict):
                continue
            pid = str(spec.get("persona_id") or p.stem)
            personas[pid] = ChatPersona(
                persona_id=pid,
                name=str(spec.get("name", pid)),
                style=str(spec.get("style", "")),
                talk_probability=float(spec.get("talk_probability", 0.3)),
                cooldown_turns=int(spec.get("cooldown_turns", 2)),
            )
    return personas


@dataclass
class ChatPolicy:
    """Controls when, how often, and in what style/vocabulary a Realtime LLM seat may speak."""

    enabled: bool = False
    persona_id: str | None = None
    style_override: str | None = None
    utterance_examples: list[str] = field(default_factory=list)
    cooldown_turns: int = 2
    max_chars: int = 45
    last_spoke_turn: int = -999
    persona: ChatPersona | None = None

    def __post_init__(self) -> None:
        if self.persona is None and self.persona_id:
            try:
                personas = load_chat_personas()
                if self.persona_id in personas:
                    self.persona = personas[self.persona_id]
                    self.cooldown_turns = self.persona.cooldown_turns
            except OSError:
                pass

    def can_speak(self, current_turn: int, event_trigger: bool = False) -> bool:
        if not self.enabled:
            return False
        if event_trigger:
            return True
        return (current_turn - self.last_spoke_turn) >= self.cooldown_turns

    def sanitize_utterance(
        self, raw_utterance: Any, current_turn: int, *, chat_allowed: bool
    ) -> str | None:
        """Strictly enforce chat gating, non-empty check, and max character length."""
        if not self.enabled or not chat_allowed:
            return None
        if not isinstance(raw_utterance, str):
            return None
        text = " ".join(raw_utterance.strip().split())
        if not text or text.lower() in ("null", "none", "n/a"):
            return None
        if len(text) > self.max_chars:
            text = text[: self.max_chars - 1] + "…"
        self.last_spoke_turn = current_turn
        return text

    def persona_context(self) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        style = (
            self.style_override.strip()
            if self.style_override and self.style_override.strip()
            else (self.persona.style if self.persona else "自然简短、中性平和，不透露底牌。")
        )
        ctx: dict[str, Any] = {
            "persona_id": self.persona_id or "default",
            "name": self.persona.name if self.persona else "默认中性",
            "style": style,
            "max_chars": self.max_chars,
        }
        if self.utterance_examples:
            ctx["preferred_utterances"] = list(self.utterance_examples[:10])
        return ctx
