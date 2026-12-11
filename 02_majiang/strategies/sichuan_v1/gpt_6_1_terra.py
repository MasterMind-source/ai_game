from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.tiles import SUITED_TILE_TYPES, tile_suit, tile_rank, count_by_suit
from majiang.core.hand_eval import estimate_shanten, find_waiting_tiles
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    get_active_opponents,
    evaluate_tenpai_waits,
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
        return str(getattr(value, "name", value)).upper()

    @staticmethod
    def _melds(observation: PlayerObservation) -> list[dict[str, Any]]:
        return list(getattr(observation, "melds", {}).get(observation.seat, []))

    @staticmethod
    def _copy_hand(hand: list[str]) -> list[str]:
        return list(hand)

    @staticmethod
    def _remove(hand: list[str], tile: str, amount: int) -> list[str] | None:
        result = list(hand)
        for _ in range(amount):
            try:
                result.remove(tile)
            except ValueError:
                return None
        return result

    @staticmethod
    def _missing(observation: PlayerObservation) -> str | None:
        return getattr(observation, "rule_context", {}).get("ding_que", {}).get(
            observation.seat
        )

    @staticmethod
    def _tile_value(tile: str) -> float:
        rank = tile_rank(tile)
        if rank in (1, 9):
            return 0.15
        if rank in (2, 8):
            return 0.55
        return 0.9

    def _shape_score(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing: str | None,
    ) -> float:
        shanten = estimate_shanten(hand, melds, missing_suit=missing)
        score = -12.0 * shanten
        if shanten == 0 and len(hand) % 3 == 1:
            waits = find_waiting_tiles(hand, melds, missing_suit=missing)
            score += min(4.0, len(waits) * 0.65)
        return score

    def _discard_score(
        self,
        observation: PlayerObservation,
        action: Action,
        visible: Counter[str],
        melds: list[dict[str, Any]],
        missing: str | None,
    ) -> float:
        tile = action.tiles[0]
        hand = self._remove(observation.hand, tile, 1)
        if hand is None:
            return -1e9

        score = self._shape_score(hand, melds, missing)
        counts = Counter(hand)
        rank = tile_rank(tile)
        suit = tile_suit(tile)

        # 保留对子、刻子和靠张，减少孤张优先级。
        if counts[tile] == 0:
            score += 0.28
        elif counts[tile] == 1:
            score -= 0.65
        elif counts[tile] >= 2:
            score -= 1.25

        neighbors = sum(
            counts.get(f"{r}{suit}", 0)
            for r in (rank - 2, rank - 1, rank + 1, rank + 2)
            if 1 <= r <= 9
        )
        score -= min(1.5, neighbors * 0.32)

        # 花猪风险优先级最高；定缺牌必须尽快打完。
        if missing and any(tile_suit(t) == missing for t in hand):
            score -= 24.0 if tile_suit(tile) != missing else -7.0

        # 基于公开可见牌、现物与对手牌型做粗略点炮风险估计。
        risk = self._tile_danger(observation, tile, visible)
        score -= risk

        # 残局优先听牌，避免查大叫及退还杠钱。
        remaining = getattr(observation, "wall_remaining", 0)
        context = getattr(observation, "rule_context", {})
        if remaining <= 16 and context.get("my_refundable_gang_amount", 0) > 0:
            score += 1.5 if estimate_shanten(hand, melds, missing_suit=missing) == 0 else 0.0

        if estimate_shanten(hand, melds, missing_suit=missing) == 0:
            try:
                waits = evaluate_tenpai_waits(hand, melds, visible, missing)
                score += min(5.0, waits.get("total_live", 0) * 0.24)
                score += min(2.0, waits.get("expected_zimo_points", 0.0) / 16.0)
            except (ValueError, TypeError, KeyError):
                pass
        return score

    def _tile_danger(
        self, observation: PlayerObservation, tile: str, visible: Counter[str]
    ) -> float:
        risk = 0.0
        discards = getattr(observation, "discards", {})
        context = getattr(observation, "rule_context", {})
        ding_que = context.get("ding_que", {})
        suit = tile_suit(tile)

        for seat in get_active_opponents(observation):
            if ding_que.get(seat) == suit:
                continue
            river = discards.get(seat, [])
            if tile in river:
                continue
            opponent_melds = getattr(observation, "melds", {}).get(seat, [])
            exposed_suits = [
                tile_suit(t)
                for meld in opponent_melds
                for t in meld.get("tiles", [])
                if t != "BACK"
            ]
            if exposed_suits and all(s == suit for s in exposed_suits):
                risk += 1.8
            elif suit in exposed_suits:
                risk += 0.45
            if len(river) >= 7 and len(river) >= 2:
                risk += 0.15
            if visible.get(tile, 0) >= 3:
                risk *= 0.2
        return risk

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if observation.round_id != self._round_id:
            self._round_id = observation.round_id
            self._state = {}

        actions = observation.legal_actions
        if len(actions) == 1:
            return DecisionResult(action=actions[0], reasoning_summary=None)

        kinds = [self._kind(action) for action in actions]

        # Hu 优先；点炮、抢杠与杠上炮收益都包含在合法动作的引擎结算中。
        for action, kind in zip(actions, kinds):
            if kind == "HU":
                return DecisionResult(action=action, reasoning_summary=None)

        for action, kind in zip(actions, kinds):
            if kind == "SWAP_THREE":
                hand = list(observation.hand)
                suits = Counter(tile_suit(t) for t in hand)
                candidates = [
                    a for a, k in zip(actions, kinds)
                    if k == "SWAP_THREE"
                ]
                chosen = max(
                    candidates,
                    key=lambda a: (
                        sum(self._tile_value(t) for t in a.tiles)
                        + 1.7 * (suits.get(a.metadata.get("suit"), 0) == 3)
                        + 0.35 * sum(Counter(hand)[t] == 1 for t in a.tiles)
                    ),
                )
                return DecisionResult(action=chosen, reasoning_summary=None)

        for action, kind in zip(actions, kinds):
            if kind == "DING_QUE":
                hand = list(observation.hand)
                suit_counts = count_by_suit(hand)
                melds = self._melds(observation)
                best = max(
                    (a for a, k in zip(actions, kinds) if k == "DING_QUE"),
                    key=lambda a: (
                        -suit_counts.get(a.metadata.get("suit"), 0),
                        estimate_shanten(
                            hand, melds, missing_suit=a.metadata.get("suit")
                        ),
                        self._rng.random(),
                    ),
                )
                return DecisionResult(action=best, reasoning_summary=None)

        missing = self._missing(observation)
        melds = self._melds(observation)
        visible = count_visible_public_tiles(observation)
        active_count = len(get_active_opponents(observation))

        # 暗杠、明杠、补杠优先考虑即时收益；定缺花色内禁止杠。
        for action, kind in zip(actions, kinds):
            if kind in ("GANG_AN", "GANG_MING", "GANG_BU"):
                tile = action.tiles[0] if action.tiles else None
                if tile and missing and tile_suit(tile) == missing:
                    continue
                if kind == "GANG_AN":
                    new_hand = self._remove(observation.hand, tile, 4)
                elif kind == "GANG_MING":
                    new_hand = self._remove(observation.hand, tile, 3)
                else:
                    new_hand = self._remove(observation.hand, tile, 1)
                if new_hand is not None:
                    old_shanten = estimate_shanten(
                        observation.hand, melds, missing_suit=missing
                    )
                    new_melds = melds + [{"type": kind.lower(), "tiles": list(action.tiles)}]
                    new_shanten = estimate_shanten(
                        new_hand, new_melds, missing_suit=missing
                    )
                    if new_shanten <= old_shanten:
                        return DecisionResult(action=action, reasoning_summary=None)

        # 只在明显改善牌型时碰，避免拆掉灵活搭子。
        for action, kind in zip(actions, kinds):
            if kind == "PENG":
                tile = action.tiles[0]
                if missing and tile_suit(tile) == missing:
                    continue
                hand = self._remove(observation.hand, tile, 2)
                if hand is not None:
                    new_melds = melds + [{"type": "peng", "tiles": list(action.tiles)}]
                    if estimate_shanten(
                        hand, new_melds, missing_suit=missing
                    ) < estimate_shanten(observation.hand, melds, missing_suit=missing):
                        return DecisionResult(action=action, reasoning_summary=None)

        discards = [
            a for a, kind in zip(actions, kinds)
            if kind == "DISCARD" and a.tiles
        ]
        if discards:
            chosen = max(
                discards,
                key=lambda a: self._discard_score(
                    observation, a, visible, melds, missing
                ),
            )
            return DecisionResult(action=chosen, reasoning_summary=None)

        # 能过则过；否则返回第一个合法动作，始终保留原始 Action 对象。
        for action, kind in zip(actions, kinds):
            if kind == "PASS":
                return DecisionResult(action=action, reasoning_summary=None)
        return DecisionResult(action=actions[0], reasoning_summary=None)
