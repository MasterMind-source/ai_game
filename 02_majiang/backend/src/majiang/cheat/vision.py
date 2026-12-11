"""Human-only cheat vision services (peek opponent hands, peek front/back wall) isolated from fair AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from majiang.core.hand_eval import can_win_hand
from majiang.core.state import TableState
from majiang.core.types import Action, ActionType


@dataclass
class CheatPermissions:
    """Feature flags controlling cheat vision and AI advisor settings for the local human player."""

    enabled: bool = False
    peek_opponent_hands: bool = False
    peek_seats: list[int] = field(default_factory=lambda: [1, 2, 3])
    peek_wall_count: int = 0
    decision_advisor: bool = False
    advisor_omniscient: bool = False
    # Step 3: Upgraded AI Advisor dimensions
    advisor_engine: str = "local_algo"  # local_algo | llm | hybrid
    advisor_profile: str | None = None
    advisor_prompt_mode: str = "none"  # none | preset
    advisor_preset_id: str | None = None
    advisor_prompt_override: str | None = None
    advisor_trigger_mode: str = "on_demand"  # always_on | on_demand
    deal_in_warning: bool = False
    advisor_strategy_id: str | None = None

    def any_active(self) -> bool:
        return self.enabled and (
            self.peek_opponent_hands
            or self.peek_wall_count > 0
            or self.decision_advisor
            or self.deal_in_warning
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "peek_opponent_hands": self.peek_opponent_hands,
            "peek_seats": list(self.peek_seats),
            "peek_wall_count": self.peek_wall_count,
            "decision_advisor": self.decision_advisor,
            "advisor_omniscient": self.advisor_omniscient,
            "advisor_engine": self.advisor_engine,
            "advisor_profile": self.advisor_profile,
            "advisor_prompt_mode": self.advisor_prompt_mode,
            "advisor_preset_id": self.advisor_preset_id,
            "advisor_prompt_override": self.advisor_prompt_override,
            "advisor_trigger_mode": self.advisor_trigger_mode,
            "deal_in_warning": self.deal_in_warning,
            "advisor_strategy_id": self.advisor_strategy_id,
        }


class CheatVisionService:
    """Produces gated omniscient overlays for the human UI without leaking to AI seats."""

    def __init__(self, permissions: CheatPermissions) -> None:
        self.permissions = permissions

    def get_overlay(
        self,
        state: TableState,
        human_seat: int,
        *,
        legal_actions: list[Action] | None = None,
        rule_options: dict[str, Any] | None = None,
        seat_names: dict[int, str] | None = None,
    ) -> dict[str, Any]:
        if not self.permissions.enabled:
            return {
                "enabled": False,
                "opponent_hands": {},
                "next_wall_tiles": [],
                "back_wall_tiles": [],
                "next_draw_from_back": False,
                "deal_in_map": {},
            }

        opponent_hands: dict[str, list[str]] = {}
        if self.permissions.peek_opponent_hands:
            allowed_seats = (
                set(self.permissions.peek_seats)
                if self.permissions.peek_seats
                else {0, 1, 2, 3}
            )
            for seat, hand in state.hands.items():
                if seat != human_seat and seat in allowed_seats:
                    opponent_hands[str(seat)] = list(hand)

        next_wall: list[str] = []
        back_wall: list[str] = []
        next_from_back = bool(state.rule_state.get("next_draw_from_back", False))
        if self.permissions.peek_wall_count > 0 and state.wall:
            n = min(16, self.permissions.peek_wall_count)
            next_wall = list(state.wall[:n])
            back_wall = list(reversed(state.wall[-n:]))

        deal_in_map: dict[str, list[dict[str, Any]]] = {}
        winners = set(state.rule_state.get("winners", []))
        if self.permissions.deal_in_warning and not state.finished and human_seat not in winners:
            if legal_actions is not None:
                candidates = {
                    a.tiles[0] for a in legal_actions
                    if a.action_type == ActionType.DISCARD and a.tiles
                }
                if legal_actions and not candidates:
                    candidates = set()
            elif len(state.hands.get(human_seat, [])) % 3 == 2:
                candidates = set(state.hands.get(human_seat, []))
            else:
                candidates = set()
            opts = rule_options or {}
            allow_seven_pairs = bool(opts.get("allow_seven_pairs", True))
            allow_dragon = bool(opts.get("allow_dragon_seven_pairs", True))
            allow_multi_hu = bool(opts.get("allow_multi_hu", True))
            ding_que = state.rule_state.get("ding_que", {})
            for tile in candidates:
                hits: list[dict[str, Any]] = []
                for step in (1, 2, 3):
                    opp = (human_seat + step) % 4
                    if opp in winners:
                        continue
                    opp_ms = ding_que.get(opp)
                    if can_win_hand(
                        [*state.hands[opp], tile],
                        state.melds[opp],
                        missing_suit=opp_ms,
                        allow_seven_pairs=allow_seven_pairs,
                        allow_dragon_seven_pairs=allow_dragon,
                    ):
                        rel = {1: "下家", 2: "对家", 3: "上家"}[step]
                        hits.append(
                            {
                                "seat": opp,
                                "name": (seat_names or {}).get(opp, f"玩家{opp}"),
                                "relation": rel,
                            }
                        )
                        if not allow_multi_hu:
                            break
                if hits:
                    deal_in_map[tile] = hits
        return {
            "enabled": True,
            "opponent_hands": opponent_hands,
            "next_wall_tiles": next_wall,
            "back_wall_tiles": back_wall,
            "next_draw_from_back": next_from_back,
            "deal_in_map": deal_in_map,
        }
