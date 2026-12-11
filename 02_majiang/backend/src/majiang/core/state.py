"""Table state management with strict fair-view projection (including concealed gang masking)."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from majiang.core.types import PlayerObservation


@dataclass
class TableState:
    """Full omniscient game state owned exclusively by the engine."""

    round_id: str
    rule_id: str
    seed: int
    dealer_seat: int = 0
    current_seat: int = 0
    turn_index: int = 0
    wall: list[str] = field(default_factory=list)
    hands: dict[int, list[str]] = field(default_factory=lambda: {i: [] for i in range(4)})
    melds: dict[int, list[dict[str, Any]]] = field(default_factory=lambda: {i: [] for i in range(4)})
    discards: dict[int, list[str]] = field(default_factory=lambda: {i: [] for i in range(4)})
    scores: dict[int, int] = field(default_factory=lambda: {i: 0 for i in range(4)})
    chat_history: list[dict[str, Any]] = field(default_factory=list)
    public_action_log: list[dict[str, Any]] = field(default_factory=list)
    rule_state: dict[str, Any] = field(default_factory=dict)
    finished: bool = False

    def total_tile_count(self) -> int:
        """Conservation invariant check: wall + hands + melds + discards + robbed_tiles."""
        hand_cnt = sum(len(h) for h in self.hands.values())
        meld_cnt = sum(len(m.get("tiles", ())) for ms in self.melds.values() for m in ms)
        discard_cnt = sum(len(d) for d in self.discards.values())
        robbed_cnt = len(self.rule_state.get("robbed_tiles", []))
        return len(self.wall) + hand_cnt + meld_cnt + discard_cnt + robbed_cnt

    def project_melds_for_viewer(
        self, viewer_seat: int | None, *, omniscient: bool = False
    ) -> dict[int, list[dict[str, Any]]]:
        """Return deep-copied melds where other seats' concealed gangs (gang_an) are masked."""
        projected: dict[int, list[dict[str, Any]]] = {}
        for s, ms in self.melds.items():
            seat_melds: list[dict[str, Any]] = []
            for m in ms:
                m_copy = deepcopy(m)
                if (
                    not omniscient
                    and not self.finished
                    and s != viewer_seat
                    and m_copy.get("type") == "gang_an"
                ):
                    tile_count = len(m_copy.get("tiles", ())) or 4
                    m_copy["tiles"] = ["BACK"] * tile_count
                seat_melds.append(m_copy)
            projected[s] = seat_melds
        return projected

    def build_fair_observation(self, seat: int, legal_actions: list[Any]) -> PlayerObservation:
        """Project omniscient state into a fair per-seat observation (no private info leaked)."""
        my_swap_three: dict[str, Any] | None = None
        swap_raw = self.rule_state.get("swap_three")
        if isinstance(swap_raw, dict):
            direction = str(swap_raw.get("direction") or "")
            shift = {"clockwise": 1, "counterclockwise": 3, "opposite": 2}.get(direction)
            if shift is not None:
                given_map = swap_raw.get("given") or {}
                received_map = swap_raw.get("received") or {}
                my_swap_three = {
                    "direction": direction,
                    "given_to": (seat + shift) % 4,
                    "given_tiles": list(given_map.get(seat, [])),
                    "received_from": (seat - shift) % 4,
                    "received_tiles": list(received_map.get(seat, [])),
                }

        my_refundable_gang_amount = sum(
            int(rec.get("total_amount", 0))
            for rec in self.rule_state.get("gang_records", [])
            if isinstance(rec, dict)
            and rec.get("seat") == seat
            and not rec.get("transferred")
        )

        pending_raw = self.rule_state.get("pending_gang_discard")
        pending_gang_discard = (
            {
                "seat": int(pending_raw["seat"]),
                "call_transfer_amount": int(pending_raw.get("call_transfer_amount", 0)),
            }
            if isinstance(pending_raw, dict) and "seat" in pending_raw
            else None
        )

        last_drawn_tile = (
            self.rule_state.get("last_drawn_tile")
            if self.rule_state.get("last_drawn_seat") == seat
            else None
        )

        safe_rule_context: dict[str, Any] = {
            "rule_id": self.rule_id,
            "ding_que": dict(self.rule_state.get("ding_que", {})),
            "winners": list(self.rule_state.get("winners", [])),
            "win_records": deepcopy(self.rule_state.get("win_records", [])),
            "dealer_seat": self.dealer_seat,
            "seat_hand_counts": {s: len(h) for s, h in self.hands.items()},
            "my_swap_three": my_swap_three,
            "my_refundable_gang_amount": my_refundable_gang_amount,
            "pending_gang_discard": pending_gang_discard,
            "last_drawn_tile": last_drawn_tile,
        }
        return PlayerObservation(
            seat=seat,
            round_id=self.round_id,
            turn_index=self.turn_index,
            hand=list(self.hands[seat]),
            melds=self.project_melds_for_viewer(seat, omniscient=False),
            discards={s: list(d) for s, d in self.discards.items()},
            wall_remaining=len(self.wall),
            scores=dict(self.scores),
            recent_chat=deepcopy(self.chat_history[-20:]),
            rule_context=safe_rule_context,
            legal_actions=list(legal_actions),
            recent_public_actions=deepcopy(self.public_action_log[-16:]),
        )
