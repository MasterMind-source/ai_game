"""Prompt loader and L2 structured_context fair observation serializer for real-time LLMs."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from majiang.core.tiles import tile_display_zh, tile_suit
from majiang.core.types import Action, ActionType, PlayerObservation
from majiang.players.realtime_llm.config_loader import load_decision_presets

_SUIT_ZH = {"W": "万", "T": "条", "B": "筒", "F": "风", "Z": "箭", "H": "花"}
_SUIT_ORDER = ("W", "T", "B", "F", "Z", "H")


def load_decision_system_prompt(prompt_path: str | Path | None = None) -> str:
    """Load minimal neutral prompt/decision_system.md (format & rule boundary only)."""
    if prompt_path is None:
        repo_root = Path(__file__).resolve().parents[5]
        prompt_path = repo_root / "prompt" / "decision_system.md"
    return Path(prompt_path).read_text(encoding="utf-8").strip()


def build_decision_system_prompt(
    *,
    prompt_mode: str = "none",
    decision_preset_id: str | None = None,
    decision_prompt_override: str | None = None,
    base_system_prompt: str | None = None,
    presets_dir: str | Path | None = None,
) -> str:
    """Compose decision system prompt respecting orthogonal prompt_mode ('none' vs 'preset')."""
    base = (base_system_prompt or load_decision_system_prompt()).strip()
    parts = [base]

    if prompt_mode == "preset" and decision_preset_id:
        presets = load_decision_presets(presets_dir)
        preset = presets.get(decision_preset_id)
        if preset and preset.content.strip():
            parts.append(f"## 预设策略指令 ({preset.name})\n{preset.content.strip()}")

    if decision_prompt_override and decision_prompt_override.strip():
        parts.append(f"## 本席位自定义决策指令\n{decision_prompt_override.strip()}")

    return "\n\n".join(parts)


def format_tile(code: str) -> str:
    if code == "BACK":
        return "BACK(暗牌)"
    try:
        return f"{code}({tile_display_zh(code)})"
    except ValueError:
        return code


def format_action(index: int, action: Action) -> str:
    """Format a legal action into a clear, indexed string."""
    at = action.action_type
    if at == ActionType.DISCARD:
        return f"{index}: [DISCARD] 打出 {format_tile(action.tiles[0])}"
    if at == ActionType.HU:
        kind = action.metadata.get("win_kind", "hu")
        tile_str = format_tile(action.tiles[0]) if action.tiles else "当前牌"
        return f"{index}: [HU] 胡牌 ({kind}) {tile_str}"
    if at == ActionType.PENG:
        return f"{index}: [PENG] 碰 {format_tile(action.tiles[0])} (来自 Seat {action.target_seat})"
    if at == ActionType.GANG_MING:
        return f"{index}: [GANG_MING] 明杠 {format_tile(action.tiles[0])} (来自 Seat {action.target_seat})"
    if at == ActionType.GANG_AN:
        return f"{index}: [GANG_AN] 暗杠 {format_tile(action.tiles[0])}"
    if at == ActionType.GANG_BU:
        return f"{index}: [GANG_BU] 补杠 {format_tile(action.tiles[0])}"
    if at == ActionType.CHI:
        seq = ",".join(format_tile(t) for t in action.tiles)
        return f"{index}: [CHI] 吃牌组成 [{seq}]"
    if at == ActionType.PASS:
        return f"{index}: [PASS] 过"
    if at == ActionType.DING_QUE:
        s = str(action.metadata.get("suit", ""))
        return f"{index}: [DING_QUE] 定缺 {s}({_SUIT_ZH.get(s, s)})"
    if at == ActionType.SWAP_THREE:
        tiles = ",".join(format_tile(t) for t in action.tiles)
        return f"{index}: [SWAP_THREE] 换三张 [{tiles}]"
    return f"{index}: [{at.value}] {action.tiles}"


def _format_public_action_entry(entry: dict[str, Any]) -> str:
    turn = entry.get("turn", "?")
    seat = entry.get("seat", "?")
    act = str(entry.get("action", ""))
    if act == "discard":
        return f"T{turn} Seat {seat} 打出 {format_tile(str(entry.get('tile', '')))}"
    if act == "peng":
        return (
            f"T{turn} Seat {seat} 碰 {format_tile(str(entry.get('tile', '')))}"
            f" (来自 Seat {entry.get('from_seat')})"
        )
    if act == "gang_ming":
        return (
            f"T{turn} Seat {seat} 明杠 {format_tile(str(entry.get('tile', '')))}"
            f" (来自 Seat {entry.get('from_seat')})"
        )
    if act == "gang_bu":
        return f"T{turn} Seat {seat} 补杠 {format_tile(str(entry.get('tile', '')))}"
    if act == "gang_an":
        # Concealed gang is ALWAYS masked in public action stream
        return f"T{turn} Seat {seat} 暗杠 [BACK×4]"
    if act == "chi":
        tiles = ",".join(format_tile(str(t)) for t in (entry.get("tiles") or []))
        return f"T{turn} Seat {seat} 吃 [{tiles}] (来自 Seat {entry.get('from_seat')})"
    if act == "hu":
        kind = entry.get("win_kind", "hu")
        tile = format_tile(str(entry.get("tile", ""))) if entry.get("tile") else ""
        frm = entry.get("from_seat")
        suffix = f" (点炮 Seat {frm})" if frm is not None and frm != seat else " (自摸)"
        return f"T{turn} Seat {seat} 胡牌[{kind}] {tile}{suffix}"
    if act == "ding_que":
        s = str(entry.get("suit", ""))
        return f"T{turn} Seat {seat} 定缺 {s}({_SUIT_ZH.get(s, s)})"
    return f"T{turn} Seat {seat} {act}"


def _group_hand_by_suit(hand: list[str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for t in hand:
        try:
            suit_obj = tile_suit(t)
            s = suit_obj.value if hasattr(suit_obj, "value") else str(suit_obj)
        except ValueError:
            s = "OTHER"
        grouped.setdefault(s, []).append(format_tile(t))
    ordered: dict[str, list[str]] = {}
    for s in _SUIT_ORDER:
        if s in grouped:
            ordered[f"{s}({_SUIT_ZH.get(s, s)})"] = grouped[s]
    if "OTHER" in grouped:
        ordered["OTHER"] = grouped["OTHER"]
    return ordered


def _compute_public_visible_counts(obs: PlayerObservation) -> dict[str, Any]:
    """Compute strictly fair visible tile counts from own hand + discards + public melds only.

    Opponent concealed gangs ('BACK') are strictly skipped so zero private info is ever counted.
    """
    visible: Counter[str] = Counter(obs.hand)
    for ds in obs.discards.values():
        visible.update(ds)
    for ms in obs.melds.values():
        for m in ms:
            for t in m.get("tiles", ()):
                if t and t != "BACK":
                    visible[t] += 1

    dead_4 = sorted(t for t, c in visible.items() if c >= 4)
    scarce_3 = sorted(t for t, c in visible.items() if c == 3)
    seen_2_plus = {
        format_tile(t): c
        for t, c in sorted(visible.items(), key=lambda kv: (-kv[1], kv[0]))
        if c >= 2
    }
    return {
        "dead_tiles_4_seen": [format_tile(t) for t in dead_4],
        "scarce_tiles_3_seen": [format_tile(t) for t in scarce_3],
        "seen_2_or_more": seen_2_plus,
    }


def _safe_meld_str(meld: dict[str, Any], seat: int, viewer_seat: int) -> str:
    mtype = str(meld.get("type", ""))
    tiles = list(meld.get("tiles", ()))
    # Belt-and-suspenders fair guard: never expose opponent gang_an tiles even if caller forgot to mask
    if seat != viewer_seat and mtype == "gang_an":
        tiles = ["BACK"] * (len(tiles) or 4)
    return f"{mtype}:{'-'.join(tiles)}"


class ObservationSerializer:
    """Serializes a fair PlayerObservation into L2 structured_context (extensible to math_assisted)."""

    @staticmethod
    def serialize(
        obs: PlayerObservation,
        *,
        chat_allowed: bool,
        persona_context: dict[str, Any] | None = None,
        rule_summary: str | None = None,
        context_mode: str = "structured_context",
        ignore_table_chat: bool = False,
    ) -> str:
        ding_que = obs.rule_context.get("ding_que", {})
        winners = list(obs.rule_context.get("winners", []))
        dealer_seat = obs.rule_context.get("dealer_seat", 0)
        hand_counts = obs.rule_context.get("seat_hand_counts", {})

        my_missing = ding_que.get(obs.seat)
        missing_in_hand = 0
        if my_missing:
            for t in obs.hand:
                try:
                    suit_obj = tile_suit(t)
                    s_val = suit_obj.value if hasattr(suit_obj, "value") else str(suit_obj)
                    if s_val == my_missing:
                        missing_in_hand += 1
                except ValueError:
                    pass

        seats_overview: dict[str, dict[str, Any]] = {}
        for s in range(4):
            dq = ding_que.get(s)
            ms = obs.melds.get(s, [])
            seats_overview[f"Seat {s}"] = {
                "is_me": s == obs.seat,
                "is_dealer": s == dealer_seat,
                "score": obs.scores.get(s, 0),
                "ding_que": f"{dq}({_SUIT_ZH.get(dq, dq)})" if dq else None,
                "hand_count": len(obs.hand) if s == obs.seat else hand_counts.get(s),
                "already_won": s in winners,
                "public_melds": [_safe_meld_str(m, s, obs.seat) for m in ms],
            }

        recent_chat = (
            []
            if ignore_table_chat
            else [
                f"Seat {c.get('seat')}({c.get('name')}): {c.get('text')}"
                for c in obs.recent_chat[-8:]
            ]
        )

        # L2 structured_context (primary & default; math_assisted extension hook reserved)
        effective_mode = (
            context_mode if context_mode in ("structured_context", "math_assisted") else "structured_context"
        )
        payload: dict[str, Any] = {
            "context_mode": effective_mode,
            "rule_summary": rule_summary
            or ("四川血战到底（108张，换三张+定缺，禁吃，一炮多响）" if ding_que else "标准麻将"),
            "seat": obs.seat,
            "turn_index": obs.turn_index,
            "wall_remaining": obs.wall_remaining,
            "my_ding_que": f"{my_missing}({_SUIT_ZH.get(my_missing, my_missing)})" if my_missing else None,
            "missing_suit_remaining_in_hand": missing_in_hand,
            "my_hand_by_suit": _group_hand_by_suit(obs.hand),
            "my_hand_count": len(obs.hand),
            "seats_overview": seats_overview,
            "discards_chronological": {
                f"Seat {s}": ds[-16:]
                for s, ds in obs.discards.items()
                if ds
            },
            "recent_public_actions": [
                _format_public_action_entry(ev) for ev in obs.recent_public_actions[-16:]
            ],
            "public_tile_visibility": _compute_public_visible_counts(obs),
            "recent_chat": recent_chat,
            "table_chat_ignored": ignore_table_chat,
            "chat_allowed": chat_allowed,
            "persona": persona_context if chat_allowed else None,
            "legal_actions": [
                format_action(i, act) for i, act in enumerate(obs.legal_actions)
            ],
        }
        return (
            "当前牌局结构化公开态势与合法动作如下（严守公平视野，请自主判断并严格输出 JSON）：\n"
            + json.dumps(payload, ensure_ascii=False, indent=2)
        )

    @staticmethod
    def build_retry_prompt(
        original_prompt: str, error_reason: str, num_actions: int
    ) -> str:
        return (
            f"{original_prompt}\n\n"
            f"【上次输出无效，请修正】原因：{error_reason}\n"
            f"请务必输出合法 JSON，且 `action_index` 必须是 0 到 {num_actions - 1} 之间的整数。"
        )
