from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.tiles import SUITED_TILE_TYPES, tile_rank, tile_suit
from majiang.core.hand_eval import (
    estimate_shanten,
    find_waiting_tiles,
    has_missing_suit_tile,
)
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
    get_active_opponents,
)


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    @staticmethod
    def _kind(action: Action) -> str:
        value = getattr(action, "action_type", "")
        return str(getattr(value, "name", getattr(value, "value", value))).upper()

    @staticmethod
    def _melds(observation: PlayerObservation) -> list[dict[str, Any]]:
        melds = getattr(observation, "melds", {})
        return list(melds.get(observation.seat, []))

    @staticmethod
    def _missing(observation: PlayerObservation) -> str | None:
        context = getattr(observation, "rule_context", {}) or {}
        return (context.get("ding_que") or {}).get(observation.seat)

    @staticmethod
    def _safe_suit(tile: str) -> str | None:
        if tile == "BACK":
            return None
        try:
            return tile_suit(tile)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _active_count(observation: PlayerObservation) -> int:
        try:
            return len(get_active_opponents(observation))
        except Exception:
            winners = set((getattr(observation, "rule_context", {}) or {}).get("winners", []))
            return sum(1 for seat in range(4) if seat != observation.seat and seat not in winners)

    def _shanten(self, hand: list[str], melds: list[dict[str, Any]], missing: str | None) -> int:
        try:
            return estimate_shanten(hand, melds, missing_suit=missing)
        except Exception:
            return 8

    def _decide_swap_three(self, observation: PlayerObservation, actions: list[Action]) -> Action:
        hand = list(observation.hand)
        counts = Counter(hand)
        best_action = actions[0]
        best_score = float("-inf")
        for action in actions:
            given = list(action.tiles)
            if len(given) != 3:
                continue
            remaining = counts.copy()
            valid = True
            for tile in given:
                if remaining[tile] <= 0:
                    valid = False
                    break
                remaining[tile] -= 1
            if not valid:
                continue
            score = 0.0
            for tile in given:
                rank = tile_rank(tile)
                same_neighbors = remaining.get(f"{rank - 1}{tile_suit(tile)}", 0) + remaining.get(
                    f"{rank + 1}{tile_suit(tile)}", 0
                )
                copies = counts[tile]
                score += 1.7 - 0.55 * same_neighbors - 0.8 * (copies - 1)
                if rank in (1, 9):
                    score += 0.35
                elif rank in (2, 8):
                    score += 0.1
                else:
                    score -= 0.15
            metadata = getattr(action, "metadata", {}) or {}
            requested_suit = metadata.get("suit")
            if requested_suit in ("W", "T", "B") and all(tile_suit(t) == requested_suit for t in given):
                score += 0.18
            if metadata.get("mode") == "same_suit" and len({tile_suit(t) for t in given}) == 1:
                score += 0.08
            score += self._rng.random() * 1e-6
            if score > best_score:
                best_score, best_action = score, action
        return best_action

    def _decide_ding_que(self, observation: PlayerObservation, actions: list[Action]) -> Action:
        hand = list(observation.hand)
        melds = self._melds(observation)
        best_action = actions[0]
        best_score = float("inf")
        for action in actions:
            suit = (getattr(action, "metadata", {}) or {}).get("suit")
            if suit not in ("W", "T", "B"):
                continue
            kept = [tile for tile in hand if self._safe_suit(tile) != suit]
            score = self._shanten(kept, melds, suit)
            score += sum(
                0.28 if tile_rank(tile) in (1, 9) else 0.08
                for tile in hand
                if self._safe_suit(tile) == suit
            )
            score += 0.12 * sum(
                self._safe_suit(tile) == suit for meld in melds for tile in meld.get("tiles", [])
                if tile != "BACK"
            )
            score += self._rng.random() * 1e-5
            if score < best_score:
                best_score, best_action = score, action
        return best_action

    def _tile_danger(self, observation: PlayerObservation, tile: str, visible: Counter[str]) -> float:
        suit = self._safe_suit(tile)
        if suit is None:
            return 0.0
        discards = getattr(observation, "discards", {}) or {}
        context = getattr(observation, "rule_context", {}) or {}
        ding_que = context.get("ding_que") or {}
        opponents = [seat for seat in range(4) if seat != observation.seat]
        danger = 0.0
        for seat in opponents:
            if seat in context.get("winners", []):
                continue
            if ding_que.get(seat) == suit:
                continue
            river = discards.get(seat, [])
            if tile in river:
                continue
            melds = (getattr(observation, "melds", {}) or {}).get(seat, [])
            open_tiles = [
                t for meld in melds for t in meld.get("tiles", []) if t != "BACK"
            ]
            suit_counts = Counter(self._safe_suit(t) for t in open_tiles)
            river_suits = Counter(self._safe_suit(t) for t in river if t != "BACK")
            if suit_counts[suit] >= 3 or (
                len(open_tiles) >= 3 and suit_counts[suit] >= len(open_tiles) - 1
            ):
                danger += 2.3
            elif suit_counts[suit] >= 2:
                danger += 0.9
            if len(river) >= 4 and river_suits[suit] == 0:
                danger += 0.35
            if river and river[-1] in SUITED_TILE_TYPES:
                last = river[-1]
                if self._safe_suit(last) == suit and abs(tile_rank(last) - tile_rank(tile)) <= 2:
                    danger -= 0.25
        danger += max(0, visible[tile] - 1) * -0.25
        return max(0.0, danger)

    def _decide_discard(self, observation: PlayerObservation, actions: list[Action]) -> Action:
        hand = list(observation.hand)
        melds = self._melds(observation)
        missing = self._missing(observation)
        visible = count_visible_public_tiles(observation)
        wall = getattr(observation, "wall_remaining", 0)
        context = getattr(observation, "rule_context", {}) or {}
        refundable = int(context.get("my_refundable_gang_amount", 0) or 0)
        pending = context.get("pending_gang_discard")
        active = max(1, self._active_count(observation))
        hand_counts = Counter(hand)
        best_action = actions[0]
        best_score = float("-inf")
        evaluations: list[tuple[Action, list[str], int, str]] = []

        for action in actions:
            if not action.tiles:
                continue
            tile = action.tiles[0]
            if tile not in hand:
                continue
            remaining = hand.copy()
            remaining.remove(tile)
            shanten = self._shanten(remaining, melds, missing)
            evaluations.append((action, remaining, shanten, tile))

        evaluations.sort(key=lambda item: item[2])
        for action, remaining, shanten, tile in evaluations:
            suit = self._safe_suit(tile)
            score = -shanten * 8.0
            if missing and suit == missing:
                score += 1000.0
            else:
                same = hand_counts[tile]
                score -= 0.7 * (same - 1)
                rank = tile_rank(tile)
                neighbors = sum(hand_counts.get(f"{r}{suit}", 0) for r in (rank - 2, rank - 1, rank + 1, rank + 2) if 1 <= r <= 9)
                score -= 0.42 * neighbors
                if rank in (1, 9):
                    score += 0.35
                elif rank in (2, 8):
                    score += 0.1

            if shanten == 0 and len(remaining) % 3 == 1:
                try:
                    waits = find_waiting_tiles(remaining, melds, missing_suit=missing)
                    live = sum(max(0, 4 - visible.get(wait, 0)) for wait in waits)
                    score += min(5.0, live * 0.2)
                    if waits:
                        try:
                            wait_ev = evaluate_tenpai_waits(
                                remaining, melds, visible, missing_suit=missing
                            )
                            score += min(5.0, float(wait_ev.get("expected_zimo_points", 0)) / 20.0)
                        except Exception:
                            pass
                except Exception:
                    pass

            danger = self._tile_danger(observation, tile, visible)
            if pending and pending.get("seat") == observation.seat:
                danger *= 2.0
            if wall <= 1:
                danger *= 1.5
            score -= danger * (1.1 + 0.15 * active)

            if wall <= 16 and refundable > 0 and shanten > 0:
                score -= min(4.0, refundable / 8.0)
            score += self._rng.random() * 1e-6
            if score > best_score:
                best_score, best_action = score, action
        return best_action

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if observation.round_id != self._round_id:
            self._round_id = observation.round_id
            self._state = {}

        actions = observation.legal_actions
        if len(actions) == 1:
            return DecisionResult(action=actions[0], reasoning_summary=None)
        if not actions:
            raise RuntimeError("No legal actions")

        kinds = [(action, self._kind(action)) for action in actions]

        swap_actions = [action for action, kind in kinds if "SWAP_THREE" in kind]
        if swap_actions:
            chosen = self._decide_swap_three(observation, swap_actions)
            return DecisionResult(action=chosen, reasoning_summary=None)

        que_actions = [action for action, kind in kinds if "DING_QUE" in kind]
        if que_actions:
            chosen = self._decide_ding_que(observation, que_actions)
            return DecisionResult(action=chosen, reasoning_summary=None)

        hu_actions = [action for action, kind in kinds if kind == "HU" or kind.endswith(".HU")]
        if hu_actions:
            chosen = hu_actions[0]
            return DecisionResult(action=chosen, reasoning_summary=None)

        pass_actions = [action for action, kind in kinds if "PASS" in kind]
        non_missing_actions = [
            (action, kind)
            for action, kind in kinds
            if kind not in ("PASS", "HU") and "PASS" not in kind
        ]

        if non_missing_actions:
            hand = list(observation.hand)
            melds = self._melds(observation)
            missing = self._missing(observation)
            baseline = self._shanten(hand, melds, missing)
            best_call: Action | None = None
            best_call_score = float("-inf")

            for action, kind in non_missing_actions:
                if "GANG_AN" in kind:
                    tile = action.tiles[0] if action.tiles else None
                    if tile is None or self._safe_suit(tile) == missing:
                        continue
                    remaining = hand.copy()
                    for _ in range(4):
                        if tile in remaining:
                            remaining.remove(tile)
                    new_melds = melds + [{"type": "gang_an", "tiles": [tile] * 4}]
                    resulting = self._shanten(remaining, new_melds, missing)
                    if resulting <= baseline:
                        score = 1.4 - (resulting - baseline) * 2
                        if score > best_call_score:
                            best_call_score, best_call = score, action
                elif "GANG_BU" in kind:
                    tile = action.tiles[0] if action.tiles else None
                    if tile is None or self._safe_suit(tile) == missing:
                        continue
                    score = 0.8
                    if score > best_call_score:
                        best_call_score, best_call = score, action
                elif "GANG_MING" in kind:
                    tile = action.tiles[0] if action.tiles else None
                    if tile is None or self._safe_suit(tile) == missing:
                        continue
                    remaining = hand.copy()
                    for _ in range(3):
                        if tile in remaining:
                            remaining.remove(tile)
                    new_melds = melds + [{"type": "gang_ming", "tiles": [tile] * 4}]
                    resulting = self._shanten(remaining, new_melds, missing)
                    if resulting <= baseline:
                        score = 1.0 - (resulting - baseline) * 2
                        if score > best_call_score:
                            best_call_score, best_call = score, action
                elif "PENG" in kind:
                    tile = action.tiles[0] if action.tiles else None
                    if tile is None or self._safe_suit(tile) == missing:
                        continue
                    remaining = hand.copy()
                    for _ in range(2):
                        if tile in remaining:
                            remaining.remove(tile)
                    new_melds = melds + [{"type": "peng", "tiles": [tile] * 3}]
                    resulting = self._shanten(remaining, new_melds, missing)
                    if resulting < baseline:
                        score = 0.25 - (resulting - baseline) * 2
                        if score > best_call_score:
                            best_call_score, best_call = score, action

            if best_call is not None and best_call_score > 0:
                return DecisionResult(action=best_call, reasoning_summary=None)

        discard_actions = [action for action, kind in kinds if "DISCARD" in kind]
        if discard_actions:
            chosen = self._decide_discard(observation, discard_actions)
            return DecisionResult(action=chosen, reasoning_summary=None)

        if pass_actions:
            return DecisionResult(action=pass_actions[0], reasoning_summary=None)
        return DecisionResult(action=actions[0], reasoning_summary=None)
