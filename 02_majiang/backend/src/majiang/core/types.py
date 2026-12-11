"""Core domain types for Mahjong engine, observations, and actions."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Suit(str, Enum):
    WAN = "W"    # 万
    TIAO = "T"   # 条/索
    TONG = "B"   # 筒/饼
    WIND = "F"   # 风 (E, S, W, N)
    DRAGON = "Z" # 箭 (中, 发, 白)
    FLOWER = "H" # 花牌


class ActionType(str, Enum):
    PASS = "pass"
    DRAW = "draw"
    DISCARD = "discard"
    CHI = "chi"
    PENG = "peng"
    GANG_MING = "gang_ming"   # 明杠/直杠
    GANG_AN = "gang_an"       # 暗杠
    GANG_BU = "gang_bu"       # 补杠/加杠
    HU = "hu"                 # 胡牌 (点炮/自摸)
    RIICHI = "riichi"         # 立直 (日麻扩展)
    SWAP_THREE = "swap_three" # 换三张 (川麻扩展)
    DING_QUE = "ding_que"     # 定缺 (川麻扩展)


class ControllerKind(str, Enum):
    HUMAN = "human"
    SCRIPTED_AI = "scripted_ai"
    REALTIME_LLM = "realtime_llm"


class SimulationPaceMode(str, Enum):
    FAST = "fast"   # 全速批量模拟
    SLOW = "slow"   # 慢模拟观战（支持延时/暂停/单步）


@dataclass(frozen=True)
class Tile:
    """Single Mahjong tile identifier, e.g. '1W', '9T', '5B', 'EW', 'RD'."""

    code: str
    suit: Suit
    rank: int
    copy_id: int = 0


@dataclass(frozen=True)
class Action:
    """A legal or chosen game action by a seat."""

    seat: int
    action_type: ActionType
    tiles: tuple[str, ...] = ()
    target_seat: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class DecisionResult:
    """Decision returned by any PlayerController.

    Note: `utterance` is ONLY honored when seat uses REALTIME_LLM with chat enabled.
    """

    action: Action
    utterance: str | None = None
    reasoning_summary: str | None = None
    used_fallback: bool = False
    latency_ms: float | None = None
    token_usage: dict[str, int] | None = None


@dataclass
class PlayerObservation:
    """Information-set view visible to a fair player (no hidden info leaked)."""

    seat: int
    round_id: str
    turn_index: int
    hand: list[str]
    melds: dict[int, list[dict[str, Any]]]
    discards: dict[int, list[str]]
    wall_remaining: int
    scores: dict[int, int]
    recent_chat: list[dict[str, Any]]
    rule_context: dict[str, Any] = field(default_factory=dict)
    legal_actions: list[Action] = field(default_factory=list)
    recent_public_actions: list[dict[str, Any]] = field(default_factory=list)
