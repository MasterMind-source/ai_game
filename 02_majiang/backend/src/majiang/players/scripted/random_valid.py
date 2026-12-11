"""Baseline scripted strategy for testing, benchmarking, and headless verification."""

from __future__ import annotations

import random

from majiang.core.tiles import SUIT_CODES, count_by_suit
from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy


class RandomValidStrategy(BaseScriptedStrategy):
    """Plays legal moves with minimal sensible defaults:
    - Always takes HU when available.
    - Chooses the fewest-tile suit for ding_que and swap_three.
    - Takes GANG/PENG probabilistically, otherwise discards randomly among legal discards.
    """

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config)
        self._rng = random.Random(seed if seed is not None else config.seat * 997 + 13)

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if not legal:
            raise ValueError("No legal actions provided to RandomValidStrategy.")

        # 1. Always win if possible
        for act in legal:
            if act.action_type == ActionType.HU:
                return DecisionResult(action=act, reasoning_summary="能胡必胡")

        # 2. Setup phase: ding_que -> pick suit with fewest tiles
        if legal[0].action_type == ActionType.DING_QUE:
            counts = count_by_suit(observation.hand)
            best_suit = min(SUIT_CODES, key=lambda s: (counts.get(s, 0), s))
            for act in legal:
                if act.metadata.get("suit") == best_suit:
                    return DecisionResult(
                        action=act, reasoning_summary=f"定缺最少花色 {best_suit}"
                    )
            return DecisionResult(action=legal[0])

        # 3. Setup phase: swap_three -> pick from shortest eligible suit (>= 3 tiles)
        if legal[0].action_type == ActionType.SWAP_THREE:
            counts = count_by_suit(observation.hand)
            eligible_suits = sorted(
                {a.metadata.get("suit") for a in legal if a.metadata.get("suit")},
                key=lambda s: (counts.get(s, 99), s),
            )
            chosen_suit = eligible_suits[0]
            suit_actions = [a for a in legal if a.metadata.get("suit") == chosen_suit]
            return DecisionResult(
                action=self._rng.choice(suit_actions),
                reasoning_summary=f"换三张选择花色 {chosen_suit}",
            )

        # 4. Gang opportunities (take frequently for realistic Sichuan gameplay)
        gangs = [
            a
            for a in legal
            if a.action_type in (ActionType.GANG_AN, ActionType.GANG_BU, ActionType.GANG_MING)
        ]
        if gangs and self._rng.random() < 0.8:
            return DecisionResult(action=self._rng.choice(gangs), reasoning_summary="随机开杠")

        # 5. Peng opportunities
        pengs = [a for a in legal if a.action_type == ActionType.PENG]
        if pengs and self._rng.random() < 0.5:
            return DecisionResult(action=pengs[0], reasoning_summary="随机碰牌")

        # 6. Discard or Pass
        discards = [a for a in legal if a.action_type == ActionType.DISCARD]
        if discards:
            chosen: Action = self._rng.choice(discards)
            return DecisionResult(action=chosen, reasoning_summary="合法随机出牌")

        passes = [a for a in legal if a.action_type == ActionType.PASS]
        if passes:
            return DecisionResult(action=passes[0], reasoning_summary="过牌")

        return DecisionResult(action=self._rng.choice(legal))
