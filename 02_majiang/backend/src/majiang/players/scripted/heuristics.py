"""Heuristic scripted AI strategies: GreedyShantenStrategy and BalancedDefensiveStrategy."""

from __future__ import annotations

from collections import Counter
from typing import Any

from majiang.core.hand_eval import estimate_shanten
from majiang.core.tiles import (
    HONOR_TILE_TYPES,
    SUIT_CODES,
    is_suited_tile,
    tile_rank,
    tile_suit,
)
from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy


def _visible_tile_counts(obs: PlayerObservation) -> Counter[str]:
    counts: Counter[str] = Counter(obs.hand)
    for melds in obs.melds.values():
        for m in melds:
            for t in m.get("tiles", ()):
                if t != "BACK":
                    counts[t] += 1
    for discards in obs.discards.values():
        for t in discards:
            counts[t] += 1
    return counts


def _relevant_draw_candidates(
    hand: list[str], missing_suit: str | None, has_honors_in_game: bool
) -> set[str]:
    """Only test tiles that could plausibly improve shanten (same tile or rank +/- 2)."""
    cands: set[str] = set()
    for t in hand:
        s = tile_suit(t)
        if missing_suit and s == missing_suit:
            continue
        if is_suited_tile(t):
            r = tile_rank(t)
            for dr in (-2, -1, 0, 1, 2):
                nr = r + dr
                if 1 <= nr <= 9:
                    cands.add(f"{nr}{s}")
        elif has_honors_in_game:
            cands.add(t)
    return cands


def _compute_ukeire(
    hand_13: list[str],
    melds: list[dict[str, Any]],
    visible: Counter[str],
    base_shanten: int,
    missing_suit: str | None,
    has_honors_in_game: bool,
) -> int:
    """Count total remaining unseen tiles that strictly reduce shanten."""
    total = 0
    for cand in _relevant_draw_candidates(hand_13, missing_suit, has_honors_in_game):
        rem_copies = 4 - visible[cand]
        if rem_copies <= 0:
            continue
        new_sh = estimate_shanten(
            [*hand_13, cand], melds, missing_suit=missing_suit, allow_seven_pairs=True
        )
        if new_sh < base_shanten:
            total += rem_copies
    return total


def _suit_strength(hand: list[str], suit: str) -> float:
    tiles = [t for t in hand if tile_suit(t) == suit]
    if not tiles:
        return 0.0
    cnt = Counter(tiles)
    ranks = [tile_rank(t) for t in tiles]
    pairs = sum(1 for c in cnt.values() if c == 2)
    triplets = sum(1 for c in cnt.values() if c >= 3)
    links = 0
    unique_ranks = sorted(set(ranks))
    for i in range(len(unique_ranks) - 1):
        diff = unique_ranks[i + 1] - unique_ranks[i]
        if diff == 1:
            links += 2
        elif diff == 2:
            links += 1
    return len(tiles) * 2.0 + pairs * 1.6 + triplets * 3.5 + links * 0.7


def _tile_isolation_penalty(tile: str, hand: list[str]) -> float:
    """Higher value means more isolated / less useful to keep (prefer discarding)."""
    if not is_suited_tile(tile):
        c = hand.count(tile)
        return 4.0 if c == 1 else (1.0 if c == 2 else -2.0)
    r = tile_rank(tile)
    s = tile_suit(tile)
    score = 0.0
    # Terminals are slightly less flexible than middle tiles
    if r in (1, 9):
        score += 1.2
    elif r in (2, 8):
        score += 0.5
    neighbors = sum(
        1
        for dr in (-2, -1, 0, 1, 2)
        if 1 <= r + dr <= 9 and f"{r + dr}{s}" in hand
    )
    # Fewer neighbors -> higher discard preference
    return score - neighbors * 0.6


def _is_honor_game(obs: PlayerObservation) -> bool:
    if obs.rule_context.get("ding_que"):
        return False
    all_seen = list(obs.hand)
    for d in obs.discards.values():
        all_seen.extend(d)
    return any(t in HONOR_TILE_TYPES for t in all_seen)


class GreedyShantenStrategy(BaseScriptedStrategy):
    """Minimizes shanten and maximizes tile efficiency (ukeire) on every decision."""

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config)
        self.seed = seed

    def _choose_ding_que(self, obs: PlayerObservation, legal: list[Action]) -> DecisionResult:
        best_suit = min(SUIT_CODES, key=lambda s: (_suit_strength(obs.hand, s), s))
        for act in legal:
            if act.metadata.get("suit") == best_suit:
                return DecisionResult(
                    action=act,
                    reasoning_summary=f"定缺最弱花色 {best_suit}",
                )
        return DecisionResult(action=legal[0])

    def _choose_swap_three(self, obs: PlayerObservation, legal: list[Action]) -> DecisionResult:
        eligible_suits = sorted(
            {a.metadata.get("suit") for a in legal if a.metadata.get("suit")},
            key=lambda s: (_suit_strength(obs.hand, s), s),
        )
        weakest_suit = eligible_suits[0]
        suit_actions = [a for a in legal if a.metadata.get("suit") == weakest_suit]

        best_act = suit_actions[0]
        best_score = -1e9
        for act in suit_actions:
            rem = list(obs.hand)
            for t in act.tiles:
                rem.remove(t)
            # Prefer removing isolated/terminal tiles while leaving strong remaining hand
            iso = sum(_tile_isolation_penalty(t, obs.hand) for t in act.tiles)
            rem_sh = estimate_shanten(rem, [], missing_suit=None)
            score = -rem_sh * 10.0 + iso
            if score > best_score:
                best_score = score
                best_act = act

        return DecisionResult(
            action=best_act,
            reasoning_summary=f"换三张换出最弱花色 {weakest_suit}: {','.join(best_act.tiles)}",
        )

    def _best_discard_eval(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        discard_actions: list[Action],
        visible: Counter[str],
        missing_suit: str | None,
        has_honors: bool,
    ) -> list[tuple[Action, int, int, float]]:
        """Evaluate every legal discard -> list of (action, shanten, ukeire, isolation)."""
        prelim: list[tuple[Action, list[str], int]] = []
        min_sh = 99
        for act in discard_actions:
            t = act.tiles[0]
            rem = list(hand)
            rem.remove(t)
            sh = estimate_shanten(rem, melds, missing_suit=missing_suit, allow_seven_pairs=True)
            min_sh = min(min_sh, sh)
            prelim.append((act, rem, sh))

        evaluated: list[tuple[Action, int, int, float]] = []
        for act, rem, sh in prelim:
            # Compute exact ukeire for top candidates (within +1 of min_sh)
            if sh <= min_sh + 1:
                uk = _compute_ukeire(rem, melds, visible, sh, missing_suit, has_honors)
            else:
                uk = 0
            iso = _tile_isolation_penalty(act.tiles[0], hand)
            evaluated.append((act, sh, uk, iso))
        return evaluated

    def _should_take_gang(
        self,
        obs: PlayerObservation,
        gang_act: Action,
        missing_suit: str | None,
    ) -> bool:
        hand = list(obs.hand)
        melds = list(obs.melds[obs.seat])
        cur_sh = estimate_shanten(hand, melds, missing_suit=missing_suit)

        tile = gang_act.tiles[0]
        if gang_act.action_type == ActionType.GANG_AN:
            for _ in range(4):
                hand.remove(tile)
            new_melds = [*melds, {"type": "gang_an", "tiles": [tile] * 4}]
        elif gang_act.action_type == ActionType.GANG_BU:
            hand.remove(tile)
            new_melds = list(melds)
        else:  # GANG_MING
            for _ in range(3):
                hand.remove(tile)
            new_melds = [*melds, {"type": "gang_ming", "tiles": [tile] * 4}]

        new_sh = estimate_shanten(hand, new_melds, missing_suit=missing_suit)
        # Take gang as long as it does not worsen shanten
        return new_sh <= cur_sh

    def _evaluate_call_action(
        self,
        obs: PlayerObservation,
        call_act: Action,
        visible: Counter[str],
        missing_suit: str | None,
        has_honors: bool,
    ) -> tuple[bool, tuple[int, int]]:
        """Decide if PENG or CHI strictly improves shanten."""
        cur_hand = list(obs.hand)
        cur_melds = list(obs.melds[obs.seat])
        cur_sh = estimate_shanten(cur_hand, cur_melds, missing_suit=missing_suit)

        sim_hand = list(cur_hand)
        if call_act.action_type == ActionType.PENG:
            t = call_act.tiles[0]
            sim_hand.remove(t)
            sim_hand.remove(t)
            sim_melds = [*cur_melds, {"type": "peng", "tiles": [t] * 3}]
        else:  # CHI
            consume = call_act.metadata.get("consume", [])
            for t in consume:
                sim_hand.remove(t)
            sim_melds = [*cur_melds, {"type": "chi", "tiles": list(call_act.tiles)}]

        # Check best discard after calling
        best_after_sh = 99
        best_after_uk = -1
        has_missing_in_sim = bool(
            missing_suit and any(tile_suit(x) == missing_suit for x in sim_hand)
        )
        for tile in set(sim_hand):
            if has_missing_in_sim and tile_suit(tile) != missing_suit:
                continue
            rem = list(sim_hand)
            rem.remove(tile)
            sh = estimate_shanten(rem, sim_melds, missing_suit=missing_suit)
            if sh < best_after_sh:
                best_after_sh = sh
                best_after_uk = _compute_ukeire(
                    rem, sim_melds, visible, sh, missing_suit, has_honors
                )
            elif sh == best_after_sh:
                uk = _compute_ukeire(
                    rem, sim_melds, visible, sh, missing_suit, has_honors
                )
                best_after_uk = max(best_after_uk, uk)

        # Call if it strictly reduces shanten and keeps at least some ukeire when tenpai
        improves = best_after_sh < cur_sh and (best_after_sh > 0 or best_after_uk > 0)
        return improves, (best_after_sh, -best_after_uk)

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if not legal:
            raise ValueError("No legal actions provided.")

        # 1. Always win when possible
        for act in legal:
            if act.action_type == ActionType.HU:
                return DecisionResult(action=act, reasoning_summary="牌效策略：可胡必胡")

        # 2. Setup phases
        if legal[0].action_type == ActionType.DING_QUE:
            return self._choose_ding_que(observation, legal)
        if legal[0].action_type == ActionType.SWAP_THREE:
            return self._choose_swap_three(observation, legal)

        missing_suit = observation.rule_context.get("ding_que", {}).get(observation.seat)
        visible = _visible_tile_counts(observation)
        has_honors = _is_honor_game(observation)

        # 3. Gang evaluation
        gangs = [
            a
            for a in legal
            if a.action_type in (ActionType.GANG_AN, ActionType.GANG_BU, ActionType.GANG_MING)
        ]
        for g in gangs:
            if self._should_take_gang(observation, g, missing_suit):
                return DecisionResult(
                    action=g,
                    reasoning_summary=f"不损向听开杠 {g.tiles[0]}",
                )

        # 4. Peng / Chi evaluation in response window
        calls = [a for a in legal if a.action_type in (ActionType.PENG, ActionType.CHI)]
        if calls:
            best_call: Action | None = None
            best_key = (99, 99)
            for c in calls:
                ok, key = self._evaluate_call_action(
                    observation, c, visible, missing_suit, has_honors
                )
                if ok and key < best_key:
                    best_key = key
                    best_call = c
            if best_call is not None:
                return DecisionResult(
                    action=best_call,
                    reasoning_summary=f"{best_call.action_type.value} 降向听至 {best_key[0]}",
                )
            passes = [a for a in legal if a.action_type == ActionType.PASS]
            if passes:
                return DecisionResult(action=passes[0], reasoning_summary="鸣牌不降向听，选择过")

        # 5. Self-turn discard: minimize shanten, maximize ukeire, prefer dropping isolated tiles
        discards = [a for a in legal if a.action_type == ActionType.DISCARD]
        if discards:
            if len(discards) == 1:
                return DecisionResult(action=discards[0], reasoning_summary="唯一合法出牌")
            evals = self._best_discard_eval(
                observation.hand,
                observation.melds[observation.seat],
                discards,
                visible,
                missing_suit,
                has_honors,
            )
            best_act, sh, uk, _iso = min(evals, key=lambda x: (x[1], -x[2], -x[3]))
            return DecisionResult(
                action=best_act,
                reasoning_summary=f"打 {best_act.tiles[0]}（向听={sh}, 有效进张={uk}）",
            )

        return DecisionResult(action=legal[0])


class BalancedDefensiveStrategy(GreedyShantenStrategy):
    """Balances tile efficiency (offense) with discard safety (defense) based on table pressure."""

    def _estimate_tile_danger(self, tile: str, obs: PlayerObservation) -> float:
        """Heuristic deal-in danger score in [0.0, 5.0] (lower = safer)."""
        winners = set(obs.rule_context.get("winners", []))
        ding_que = obs.rule_context.get("ding_que", {})
        active_others = [s for s in range(4) if s != obs.seat and s not in winners]
        if not active_others:
            return 0.0

        # Genbutsu check: if ALL active opponents already discarded this tile -> ultra safe
        discarded_by = {s for s in active_others if tile in obs.discards.get(s, ())}
        if len(discarded_by) == len(active_others):
            return 0.0

        # Seen count across table
        visible = _visible_tile_counts(obs)
        seen_other = visible[tile] - obs.hand.count(tile)

        base_danger = 2.6
        if not is_suited_tile(tile):
            base_danger = 0.6 if seen_other >= 2 else (1.5 if seen_other == 1 else 2.2)
        else:
            r = tile_rank(tile)
            if r in (1, 9):
                base_danger = 1.4
            elif r in (2, 8):
                base_danger = 2.0
            else:
                base_danger = 3.0  # Middle tiles 3..7 are highest risk

        # Reduce danger if already seen multiple times on board
        base_danger -= min(seen_other, 3) * 0.65

        # Reduce danger proportionally to how many active opponents discarded it
        base_danger *= 1.0 - (len(discarded_by) / len(active_others)) * 0.7

        # Increase danger if active opponents with >=2 melds are NOT missing this suit
        suit = tile_suit(tile)
        threat_bonus = 0.0
        for opp in active_others:
            if ding_que.get(opp) == suit:
                continue
            opp_melds = len(obs.melds.get(opp, []))
            if opp_melds >= 2:
                threat_bonus += 0.55 * opp_melds
        return max(0.0, base_danger + threat_bonus)

    def _table_pressure(self, obs: PlayerObservation) -> float:
        """Return pressure in [0.0, 1.5] increasing late-game and when opponents meld heavily."""
        winners = set(obs.rule_context.get("winners", []))
        active_others = [s for s in range(4) if s != obs.seat and s not in winners]
        max_opp_melds = max((len(obs.melds.get(s, [])) for s in active_others), default=0)

        wall_pressure = 0.0
        if obs.wall_remaining <= 32:
            wall_pressure = (32 - obs.wall_remaining) / 32.0
        meld_pressure = min(max_opp_melds, 3) * 0.25
        return min(1.5, wall_pressure + meld_pressure)

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        legal = observation.legal_actions
        if not legal:
            raise ValueError("No legal actions provided.")

        # Reuse parent for HU, setup phases, gangs, and response windows
        if any(a.action_type == ActionType.HU for a in legal):
            return await super().decide(observation)
        if legal[0].action_type in (ActionType.DING_QUE, ActionType.SWAP_THREE):
            return await super().decide(observation)

        discards = [a for a in legal if a.action_type == ActionType.DISCARD]
        if not discards:
            # In late game with bad hand, be slightly more conservative about calling peng/chi
            return await super().decide(observation)

        if len(discards) == 1:
            return DecisionResult(action=discards[0], reasoning_summary="唯一合法出牌")

        missing_suit = observation.rule_context.get("ding_que", {}).get(observation.seat)
        visible = _visible_tile_counts(observation)
        has_honors = _is_honor_game(observation)
        evals = self._best_discard_eval(
            observation.hand,
            observation.melds[observation.seat],
            discards,
            visible,
            missing_suit,
            has_honors,
        )

        best_sh = min(e[1] for e in evals)
        pressure = self._table_pressure(observation)

        # Dynamic defense weight: push when tenpai, defend when far from tenpai under late pressure
        if best_sh == 0:
            defense_weight = 0.35 * pressure
        elif best_sh == 1:
            defense_weight = 1.1 * pressure
        else:
            defense_weight = 2.6 * pressure

        scored: list[tuple[float, Action, int, int, float]] = []
        for act, sh, uk, iso in evals:
            danger = self._estimate_tile_danger(act.tiles[0], observation)
            # Lower objective is better
            # Each shanten step is ~12 points; each ukeire tile is ~0.55 points
            offense_cost = sh * 12.0 - uk * 0.55 - iso * 0.25
            defense_cost = danger * defense_weight
            total_cost = offense_cost + defense_cost
            scored.append((total_cost, act, sh, uk, danger))

        _cost, chosen, sh, uk, danger = min(scored, key=lambda x: x[0])
        return DecisionResult(
            action=chosen,
            reasoning_summary=(
                f"攻守平衡打 {chosen.tiles[0]}（向听={sh}, 进张={uk}, 风险={danger:.1f}）"
            ),
        )
