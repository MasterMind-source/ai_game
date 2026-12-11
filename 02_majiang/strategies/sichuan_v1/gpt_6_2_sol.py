from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.hand_eval import estimate_shanten, find_waiting_tiles
from majiang.core.tiles import SUITED_TILE_TYPES, SUIT_CODES
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    estimate_sichuan_win_points,
    get_active_opponents,
)


_TILES = tuple(f"{rank}{suit}" for suit in SUIT_CODES for rank in range(1, 10))
_TILE_INDEX = {tile: i for i, tile in enumerate(_TILES)}
_SUIT_INDEX = {suit: i for i, suit in enumerate(SUIT_CODES)}
_NEAR = tuple(
    tuple(j for j in range(max(i // 9 * 9, i - 2), min(i // 9 * 9 + 9, i + 3)))
    for i in range(27)
)
_SEQUENCES = tuple(
    tuple(
        tuple(j for j in range(start, start + 3) if j != i)
        for start in range(max(i // 9 * 9, i - 2), min(i // 9 * 9 + 6, i) + 1)
    )
    for i in range(27)
)
_GANGS = (ActionType.GANG_MING, ActionType.GANG_AN, ActionType.GANG_BU)
_CALLS = {
    ActionType.PENG: (2, "peng"),
    ActionType.GANG_MING: (3, "gang_ming"),
    ActionType.GANG_AN: (4, "gang_an"),
    ActionType.GANG_BU: (1, "gang_bu"),
}


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if observation.round_id != self._round_id:
            self._round_id = observation.round_id
            self._state.clear()

        actions = observation.legal_actions
        if len(actions) == 1:
            return DecisionResult(action=actions[0], reasoning_summary=None, utterance=None)

        first_type = actions[0].action_type
        if first_type == ActionType.SWAP_THREE:
            chosen = self._decide_swap_three(observation)
        elif first_type == ActionType.DING_QUE:
            chosen = self._decide_ding_que(observation)
        else:
            by_type: dict[ActionType, list[Action]] = {}
            for action in actions:
                by_type.setdefault(action.action_type, []).append(action)

            passes = by_type.get(ActionType.PASS, [])
            hu = by_type.get(ActionType.HU, [])
            if hu:
                chosen = self._decide_hu(observation, hu, passes)
            else:
                discards = by_type.get(ActionType.DISCARD, [])
                calls = [
                    action for action in actions if action.action_type in _CALLS
                ]
                if not discards and not calls:
                    chosen = passes[0] if passes else actions[0]
                else:
                    chosen = self._decide_play(observation, discards, calls, passes)

        return DecisionResult(action=chosen, reasoning_summary=None, utterance=None)

    @staticmethod
    def _rows(hand: list[str]) -> tuple[tuple[int, ...], ...]:
        counts = Counter(hand)
        return tuple(
            tuple(counts[_TILES[i]] for i in range(start, start + 9))
            for start in (0, 9, 18)
        )

    @staticmethod
    def _row_quality(row: tuple[int, ...]) -> float:
        score = 0.0
        for i, count in enumerate(row):
            if not count:
                continue
            score += (0.0, 0.0, 1.25, 2.65, 3.25)[count]
            score += 0.16 if 2 <= i <= 6 else 0.0
            if i < 8 and row[i + 1]:
                score += 0.48 if i in (0, 7) else 0.82
                if i < 7 and row[i + 2]:
                    score += 0.82
            if i < 7 and row[i + 2]:
                score += 0.34
        return score

    def _decide_swap_three(self, obs: PlayerObservation) -> Action:
        rows = self._rows(obs.hand)
        quality_cache = {row: self._row_quality(row) for row in rows}
        ranked = []
        for action in obs.legal_actions:
            remainder = [list(row) for row in rows]
            sent = [[0] * 9 for _ in range(3)]
            for tile in action.tiles:
                s, r = divmod(_TILE_INDEX[tile], 9)
                remainder[s][r] -= 1
                sent[s][r] += 1

            values = []
            sizes = []
            gift = 0.0
            for row_list, sent_list in zip(remainder, sent):
                row = tuple(row_list)
                if row not in quality_cache:
                    quality_cache[row] = self._row_quality(row)
                values.append(quality_cache[row])
                sizes.append(sum(row))
                if any(sent_list):
                    given_row = tuple(sent_list)
                    if given_row not in quality_cache:
                        quality_cache[given_row] = self._row_quality(given_row)
                    gift += quality_cache[given_row]

            plans = [
                sum(values) - values[s] - 1.22 * sizes[s]
                + 0.34 * max(sizes[i] for i in range(3) if i != s)
                for s in range(3)
            ]
            missing = max(range(3), key=plans.__getitem__)
            ranked.append((plans[missing] - 0.37 * gift, missing, action))

        ranked.sort(key=lambda entry: entry[0], reverse=True)
        best = ranked[0][2]
        best_score = float("-inf")
        for coarse, missing, action in ranked[:7]:
            rest = list(obs.hand)
            for tile in action.tiles:
                rest.remove(tile)
            retained = [tile for tile in rest if tile[1] != SUIT_CODES[missing]]
            shanten = estimate_shanten(retained)
            score = coarse - 1.55 * shanten + self._rng.random() * 0.0001
            if score > best_score:
                best_score, best = score, action
        return best

    def _decide_ding_que(self, obs: PlayerObservation) -> Action:
        rows = self._rows(obs.hand)
        sizes = [sum(row) for row in rows]
        qualities = [self._row_quality(row) for row in rows]

        def value(action: Action) -> float:
            suit = action.metadata["suit"]
            missing = _SUIT_INDEX[suit]
            kept = [tile for tile in obs.hand if tile[1] != suit]
            shanten = estimate_shanten(kept)
            main = max(sizes[i] for i in range(3) if i != missing)
            side = len(kept) - main
            return (
                -3.1 * shanten - 1.24 * sizes[missing]
                + 0.43 * (sum(qualities) - qualities[missing])
                + 0.14 * main + 0.60 * max(0, 3 - side)
                + self._rng.random() * 0.0001
            )

        return max(obs.legal_actions, key=value)

    def _decide_hu(
        self,
        obs: PlayerObservation,
        hu: list[Action],
        passes: list[Action],
    ) -> Action:
        zimo = next((a for a in hu if a.metadata.get("win_kind") == "zimo"), None)
        if zimo is not None:
            return zimo

        ctx = obs.rule_context
        if (
            not passes or obs.wall_remaining < 29
            or ctx.get("pending_gang_discard") is not None
            or self._state.get("declined_hu")
            or len(obs.hand) % 3 != 1
        ):
            return hu[0]

        k = len(get_active_opponents(obs))
        if k < 2:
            return hu[0]

        melds = obs.melds.get(obs.seat, [])
        best = hu[0]
        points = 0
        for action in hu:
            if action.metadata.get("win_kind") != "dianpao" or not action.tiles:
                return action
            payout = estimate_sichuan_win_points(
                [*obs.hand, action.tiles[0]], melds
            )["points"]
            if payout > points:
                points, best = payout, action
        if points != 1:
            return best

        missing = ctx.get("ding_que", {}).get(obs.seat)
        visible = count_visible_public_tiles(obs)
        live = [max(0, 4 - visible[tile]) for tile in _TILES]
        total, ron, self_draw, _ = self._wait_values(obs.hand, melds, missing, live)
        if total < 6:
            return best

        unknown = max(total, sum(live))
        horizon = min(7.0, obs.wall_remaining * 0.57 / (k + 1))
        draw_rate = total / unknown
        discard_rate = draw_rate * k * 0.27
        rate = min(0.85, draw_rate + discard_rate)
        future_win = 1.0 - (1.0 - rate) ** horizon
        conditional_value = (draw_rate * self_draw * k + discard_rate * ron) / rate
        future_value = future_win * conditional_value * 0.79
        if future_value > 1.65:
            self._state["declined_hu"] = True
            return passes[0]
        return best

    @staticmethod
    def _wait_values(
        hand: list[str],
        melds: list[dict[str, Any]],
        missing: str | None,
        live: list[int],
    ) -> tuple[int, float, float, int]:
        if len(hand) % 3 != 1:
            return 0, 0.0, 0.0, 0
        waits = find_waiting_tiles(
            hand, melds, candidate_tiles=SUITED_TILE_TYPES, missing_suit=missing
        )
        total = 0
        ron = 0.0
        self_draw = 0.0
        for tile in waits:
            available = live[_TILE_INDEX[tile]]
            if available:
                points = estimate_sichuan_win_points([*hand, tile], melds)["points"]
                total += available
                ron += available * points
                self_draw += available * min(16, 2 * points)
        if not total:
            return 0, 0.0, 0.0, len(waits)
        return total, ron / total, self_draw / total, len(waits)

    @staticmethod
    def _position(
        hand: list[str],
        melds: list[dict[str, Any]],
        missing: str | None,
        live: list[int],
        wall: int,
        refund: int,
        k: int,
    ) -> tuple[float, int]:
        shanten = estimate_shanten(hand, melds, missing_suit=missing)
        counts = Counter(tile for tile in hand if tile[1] != missing)
        missing_count = len(hand) - sum(counts.values())
        late = max(0.0, (22 - wall) / 22.0)
        score = -shanten * (4.25 + 1.65 * late)
        score -= missing_count * (0.55 + 1.1 * late)
        if missing_count:
            if wall <= (missing_count - 1) * (k + 1):
                score -= (5.5 + 3.5 * late) * k
        elif shanten == 0:
            score += 0.75 + late * (2.2 + 0.48 * min(refund, 10))
        elif refund:
            score -= 0.16 * late * min(refund, 10)
        if wall == 0 and shanten > 0:
            score -= 0.66 * min(refund, 16)

        suit_sizes = [0, 0, 0]
        open_suits: set[str] = set()
        all_counts = counts.copy()
        for meld in melds:
            for tile in meld["tiles"]:
                if tile in _TILE_INDEX:
                    all_counts[tile] += 1
                    open_suits.add(tile[1])
        for tile, count in all_counts.items():
            suit_sizes[_SUIT_INDEX[tile[1]]] += count

        side = sum(suit_sizes) - max(suit_sizes)
        if len(open_suits) <= 1:
            score += (0.34 + 0.07 * k) * max(0, 5 - side)
        score += 0.44 * sum(count == 4 for count in all_counts.values())

        pairs = 0
        groups = len(melds)
        loose = 0
        pair_supply = 0.0
        links = 0.0
        for tile, count in counts.items():
            i = _TILE_INDEX[tile]
            available = live[i]
            pairs += count // 2
            groups += count >= 3
            loose += count == 1
            if count >= 2:
                pair_supply += 0.18 + 0.09 * min(available, 2)
            elif available:
                pair_supply += 0.025 * available

            best_link = 0.0
            for a, b in _SEQUENCES[i]:
                ca, cb = counts[_TILES[a]], counts[_TILES[b]]
                if ca and cb:
                    best_link = 0.37
                    break
                if ca and live[b]:
                    best_link = max(best_link, 0.08 + 0.055 * min(3, live[b]))
                if cb and live[a]:
                    best_link = max(best_link, 0.08 + 0.055 * min(3, live[a]))
            links += best_link
        score += 0.42 * links + 0.45 * pair_supply

        if not melds:
            seven = 6 - pairs
            score += max(0.0, 0.90 - 0.42 * (seven - shanten)) if pairs >= 3 else 0.0
        if groups >= 2 and loose <= 4:
            score += 0.15 * (groups - 1) + 0.08 * min(pairs, 4)
        return score, shanten

    def _refine(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        shanten: int,
        missing: str | None,
        live: list[int],
        wall: int,
        k: int,
        budget: list[int],
    ) -> float:
        if len(hand) % 3 != 1 or any(tile[1] == missing for tile in hand):
            return 0.0
        if shanten == 0:
            total, ron, self_draw, waits = self._wait_values(hand, melds, missing, live)
            if not waits:
                return -3.5
            if wall == 0:
                return 0.0
            if not total:
                return -1.85
            draws = min(10.0, wall * 0.78 / (k + 1))
            chance = 1.0 - (1.0 - min(0.75, total / max(total, sum(live)))) ** draws
            ron_share = min(0.44, 0.15 * k)
            value = (1.0 - ron_share) * k * self_draw + ron_share * ron
            return (
                1.12 * total / (2.0 + total)
                + (0.50 + 0.16 * min(8, value)) * chance * 3.1
                + 0.13 * min(18, value) * min(1.0, total / 4.0)
            )

        if shanten != 1 or wall <= 1 or budget[0] <= 0:
            return 0.0

        counts = Counter(hand)
        candidates = {
            j
            for tile in counts
            for j in _NEAR[_TILE_INDEX[tile]]
            if live[j] > 0 and _TILES[j][1] != missing
        }

        def priority(i: int) -> tuple[float, int]:
            copies = counts[_TILES[i]]
            links = max(
                (counts[_TILES[a]] > 0) + (counts[_TILES[b]] > 0)
                for a, b in _SEQUENCES[i]
            )
            return (live[i] + 0.75 * links + 0.65 * (0 < copies < 3), -i)

        ordered = sorted(candidates, key=priority, reverse=True)
        limit = min(13, budget[0])
        improvement = 0
        tested = 0
        for i in ordered[:limit]:
            tested += live[i]
            hand.append(_TILES[i])
            next_shanten = estimate_shanten(hand, melds, missing_suit=missing)
            hand.pop()
            if next_shanten < shanten:
                improvement += live[i]
        budget[0] -= min(limit, len(ordered))
        if not tested:
            return 0.0
        return (
            2.05 * improvement / (7.0 + improvement)
            + 0.28 * improvement / tested
        ) * min(1.0, wall / 10.0)

    @staticmethod
    def _opponent_profiles(
        obs: PlayerObservation, active: list[int]
    ) -> list[dict[str, Any]]:
        ctx = obs.rule_context
        missing_by_seat = ctx.get("ding_que", {})
        hand_sizes = ctx.get("seat_hand_counts", {})
        swapped = ctx.get("my_swap_three") or {}
        profiles = []

        for seat in active:
            missing = missing_by_seat.get(seat)
            river = obs.discards.get(seat, [])
            exposed = obs.melds.get(seat, [])
            size = hand_sizes.get(seat, max(1, 13 - 3 * len(exposed)))
            last_missing = -1
            for i, tile in enumerate(river):
                if tile in _TILE_INDEX and tile[1] == missing:
                    last_missing = i
            after_missing = len(river) - last_missing - 1
            clean_evidence = after_missing > 0 or bool(exposed)
            nonmissing_recent = [t for t in river[-5:] if t in _TILE_INDEX and t[1] != missing]

            streak = 0
            for event in reversed(obs.recent_public_actions):
                if event.get("seat") != seat:
                    continue
                tile = event.get("tile")
                if tile not in _TILE_INDEX or "tsumogiri" not in event:
                    continue
                if tile[1] == missing or event["tsumogiri"] is not True:
                    break
                streak += 1

            revealed_suits = {
                tile[1]
                for meld in exposed
                for tile in meld["tiles"]
                if tile in _TILE_INDEX
            }
            one_suit = next(iter(revealed_suits)) if len(revealed_suits) == 1 else None
            other_river = sum(
                tile[1] != one_suit for tile in nonmissing_recent
            ) if one_suit is not None else 0
            flush = min(0.83, 0.17 * len(exposed) + 0.10 * other_river) if one_suit else 0.0
            gang_count = sum(meld["type"] != "peng" for meld in exposed)
            readiness = 0.060 + 0.046 * len(exposed)
            readiness += 0.25 * max(0.0, (46 - obs.wall_remaining) / 46.0)
            readiness += 0.024 * min(7, after_missing)
            readiness += 0.056 * min(3, streak)
            if size <= 2:
                readiness = max(0.77, readiness)
            elif size <= 5:
                readiness += 0.14
            if not clean_evidence and last_missing >= 0:
                readiness *= 0.32 if obs.wall_remaining > 16 else 0.56

            gifted = ()
            if swapped.get("given_to") == seat:
                gifted = tuple(
                    _TILE_INDEX[tile]
                    for tile in swapped.get("given_tiles", ())
                    if tile in _TILE_INDEX and tile not in river
                )

            profiles.append({
                "missing": missing,
                "size": size,
                "readiness": min(0.94, readiness),
                "river": set(river),
                "recent": set(nonmissing_recent),
                "latest": nonmissing_recent[-1] if nonmissing_recent else None,
                "one_suit": one_suit,
                "flush": flush,
                "gangs": gang_count,
                "exposed": len(exposed),
                "gifted": gifted,
            })
        return profiles

    @staticmethod
    def _tile_danger(
        tile: str,
        live: list[int],
        profiles: list[dict[str, Any]],
        wall: int,
        transfer: int = 0,
        rob_gang: bool = False,
    ) -> float:
        i = _TILE_INDEX[tile]
        rank = i % 9
        suit = tile[1]
        unseen = live[i]
        danger = 0.0
        no_hit = 1.0

        for p in profiles:
            if p["missing"] == suit:
                continue

            recent = p["recent"]
            pair_wait = min(0.19, 0.066 * unseen)
            if p["size"] <= 2:
                wait_density = min(0.47, 0.16 * unseen)
            else:
                wait_density = pair_wait
                if unseen >= 2:
                    wait_density += 0.027 * (unseen - 1)
                for a, b in _SEQUENCES[i]:
                    if not live[a] or not live[b]:
                        continue
                    support = min(1.0, (live[a] * live[b]) / 8.0)
                    alternate = -1
                    if a == i + 1 and b == i + 2 and rank <= 5:
                        alternate = i + 3
                    if a == i - 2 and b == i - 1 and rank >= 3:
                        alternate = i - 3
                    if alternate >= 0:
                        shape = 0.076
                        if _TILES[alternate] in recent:
                            shape *= 0.59
                    else:
                        shape = 0.045
                    wait_density += shape * support
                if p["size"] <= 5:
                    wait_density *= 1.15

            if tile == p["latest"]:
                wait_density *= 0.31
            elif tile in recent:
                wait_density *= 0.61
            elif tile in p["river"]:
                wait_density *= 0.83

            flush = p["flush"]
            if p["one_suit"] is not None and p["one_suit"] != suit:
                wait_density *= 1.0 - 0.53 * flush
                flush = 0.0
            if any(i in _NEAR[g] for g in p["gifted"]):
                wait_density *= 1.10
            if rob_gang:
                wait_density *= 0.86

            hazard = min(0.49, wait_density * p["readiness"])
            expected_points = 1.42 + 2.65 * flush + 0.70 * p["gangs"]
            expected_points += 0.29 * p["exposed"]
            if p["size"] <= 2:
                expected_points += 0.78
            if wall == 0 or transfer or rob_gang:
                expected_points *= 1.77
            danger += hazard * min(16.0, expected_points)
            no_hit *= 1.0 - hazard

        return danger + transfer * (1.0 - no_hit)

    def _rank_discards(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        tiles: list[str],
        missing: str | None,
        live: list[int],
        risks: dict[str, float],
        wall: int,
        refund: int,
        k: int,
        budget: list[int],
        refine_limit: int,
    ) -> tuple[str, float, int]:
        ranked = []
        for tile in tiles:
            rest = list(hand)
            rest.remove(tile)
            score, shanten = self._position(rest, melds, missing, live, wall, refund, k)
            weight = 0.64 + 0.031 * max(0, 34 - wall)
            if shanten > 0:
                weight += min(0.92, 0.26 * shanten)
            if wall == 0:
                weight += 1.0
            score -= weight * risks.get(tile, 0.0)
            ranked.append((score, shanten, tile, rest))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        best_tile, best_score, best_shanten = ranked[0][2], float("-inf"), ranked[0][1]
        minimum = min(item[1] for item in ranked)
        refinements = 0
        for score, shanten, tile, rest in ranked:
            if (
                refinements < refine_limit and shanten <= min(1, minimum + 1)
                and ranked[0][0] - score <= 4.0
                and (shanten == 0 or budget[0] > 0)
            ):
                score += self._refine(rest, melds, shanten, missing, live, wall, k, budget)
                refinements += 1
            elif shanten == 0 and wall > 0:
                score -= 0.85

            score += self._rng.random() * 0.0001
            if score > best_score:
                best_tile, best_score, best_shanten = tile, score, shanten
        return best_tile, best_score, best_shanten

    @staticmethod
    def _simulate_call(
        hand: list[str], melds: list[dict[str, Any]], action: Action
    ) -> tuple[list[str], list[dict[str, Any]]] | None:
        tile = action.tiles[0]
        removed, kind = _CALLS[action.action_type]
        if hand.count(tile) < removed:
            return None
        rest = list(hand)
        for _ in range(removed):
            rest.remove(tile)
        result = list(melds)
        new_meld = {"type": kind, "tiles": [tile] * (3 if removed == 2 and kind == "peng" else 4)}
        if action.action_type == ActionType.GANG_BU:
            for i, meld in enumerate(result):
                if meld["type"] == "peng" and tile in meld["tiles"]:
                    result[i] = {**meld, **new_meld}
                    break
            else:
                return None
        else:
            result.append(new_meld)
        return rest, result

    def _decide_play(
        self,
        obs: PlayerObservation,
        discards: list[Action],
        calls: list[Action],
        passes: list[Action],
    ) -> Action:
        hand = obs.hand
        own_melds = obs.melds.get(obs.seat, [])
        ctx = obs.rule_context
        missing = ctx.get("ding_que", {}).get(obs.seat)
        wall = obs.wall_remaining
        refund = ctx.get("my_refundable_gang_amount", 0)
        active = get_active_opponents(obs)
        k = len(active)
        visible = count_visible_public_tiles(obs)
        live = [max(0, 4 - visible[tile]) for tile in _TILES]
        profiles = self._opponent_profiles(obs, active)
        pending = ctx.get("pending_gang_discard") or {}
        transfer = pending.get("call_transfer_amount", 0) if pending.get("seat") == obs.seat else 0

        discard_by_tile = {action.tiles[0]: action for action in discards}
        need_risks = set(discard_by_tile)
        if any(action.action_type == ActionType.PENG for action in calls):
            need_risks.update(hand)
        risks = {}
        for tile in need_risks:
            ordinary = self._tile_danger(tile, live, profiles, wall)
            if transfer and tile in discard_by_tile:
                ordinary = max(
                    ordinary,
                    1.24 * self._tile_danger(tile, live, profiles, wall, transfer),
                )
            risks[tile] = ordinary

        budget = [39 if not calls else 34]
        if discards:
            tile, baseline, base_shanten = self._rank_discards(
                hand, own_melds, list(discard_by_tile), missing, live, risks,
                wall, refund, k, budget, 4 if not calls else 3,
            )
            best_action = discard_by_tile[tile]
        elif passes:
            best_action = passes[0]
            baseline, base_shanten = self._position(
                hand, own_melds, missing, live, wall, refund, k
            )
            baseline += self._refine(
                list(hand), own_melds, base_shanten, missing, live, wall, k, budget
            )
        else:
            best_action = obs.legal_actions[0]
            baseline, base_shanten = float("-inf"), 99

        best_score = baseline
        for action in calls:
            kind = action.action_type
            if kind in _GANGS and wall <= 0:
                continue
            simulated = self._simulate_call(hand, own_melds, action)
            if simulated is None:
                continue
            rest, melds = simulated

            if kind == ActionType.PENG:
                forced = list(dict.fromkeys(tile for tile in rest if tile[1] == missing))
                tiles = forced or list(dict.fromkeys(rest))
                if not tiles:
                    continue
                _, score, shanten = self._rank_discards(
                    rest, melds, tiles, missing, live, risks, wall, refund, k, budget, 2
                )
                if shanten > base_shanten:
                    continue
                score += 0.32 * max(0, base_shanten - shanten)
                score -= 0.63 if shanten == base_shanten else 0.28
                if shanten > 0 and shanten == base_shanten and wall <= 5:
                    score -= 0.75
            else:
                gain = 2 if kind == ActionType.GANG_MING else k
                if kind == ActionType.GANG_AN:
                    gain = 2 * k
                score, shanten = self._position(rest, melds, missing, live, wall - 1, refund, k)
                if shanten > base_shanten:
                    continue
                score += self._refine(rest, melds, shanten, missing, live, wall, k, budget)
                if wall > 19:
                    retained_gain = 0.86 if shanten <= 1 else 0.69
                else:
                    retained_gain = (0.82, 0.52, 0.30)[min(2, max(0, shanten))]
                score += retained_gain * gain * 0.88

                if kind == ActionType.GANG_BU:
                    score -= 1.60 * self._tile_danger(
                        action.tiles[0], live, profiles, wall, rob_gang=True
                    )
                score -= (0.14 + 0.13 * gain) * min(1.2, 0.43 + (48 - min(48, wall)) / 55)
                if shanten == 0:
                    score += 0.40
                elif wall <= 6:
                    score -= 0.47 + 0.12 * refund
                if kind == ActionType.GANG_AN and not own_melds:
                    pairs = sum(n // 2 for t, n in Counter(hand).items() if t[1] != missing)
                    if pairs >= 4:
                        score -= 0.72 + 0.87 * (pairs - 4)
                if wall <= 2 and shanten > 0 and base_shanten == shanten:
                    score -= 0.48

            if score > best_score:
                best_action, best_score = action, score

        return best_action
