from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.hand_eval import estimate_shanten
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    evaluate_tenpai_waits,
    get_active_opponents,
)


_SUITS = ("W", "T", "B")
_TILES = tuple(f"{r}{s}" for s in _SUITS for r in range(1, 10))
_INDEX = {t: i for i, t in enumerate(_TILES)}


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    def _shanten(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing: str | None,
    ) -> int:
        signature = tuple(
            (m["type"], tuple(m.get("tiles", ()))) for m in melds
        )
        key = (tuple(sorted(hand)), signature, missing)
        cache = self._state["shanten"]
        value = cache.get(key)
        if value is None:
            value = estimate_shanten(hand, melds, missing_suit=missing)
            if len(cache) >= 5000:
                cache.clear()
            cache[key] = value
        return value

    @staticmethod
    def _suit_quality(counts: list[int]) -> float:
        value = 0.0
        for r, n in enumerate(counts):
            if not n:
                continue
            value += n * (0.30 + 0.035 * min(r, 8 - r))
            if n >= 2:
                value += 1.35
            if n >= 3:
                value += 1.65
            if n == 4:
                value += 0.95
            if r < 8 and counts[r + 1]:
                value += 0.70 * min(n, counts[r + 1], 2)
            if r < 7 and counts[r + 2]:
                value += 0.34 * min(n, counts[r + 2], 2)
            if r < 7 and counts[r + 1] and counts[r + 2]:
                value += 0.75
        return value

    def _shape(self, hand: list[str], missing: str | None) -> float:
        counts = Counter(hand)
        value = 0.0
        for suit in _SUITS:
            if suit != missing:
                value += self._suit_quality(
                    [counts[f"{r}{suit}"] for r in range(1, 10)]
                )
        return value

    def _swap(self, obs: PlayerObservation) -> Action:
        original = Counter(obs.hand)
        best = obs.legal_actions[0]
        best_value = -1e30
        memo: dict[tuple[str, ...], float] = {}
        for action in obs.legal_actions:
            if action.action_type != ActionType.SWAP_THREE:
                continue
            key = tuple(sorted(action.tiles))
            if key in memo:
                value = memo[key]
            else:
                remaining = original.copy()
                remaining.subtract(action.tiles)
                sizes = []
                qualities = []
                for suit in _SUITS:
                    cs = [remaining[f"{r}{suit}"] for r in range(1, 10)]
                    sizes.append(sum(cs))
                    qualities.append(self._suit_quality(cs))

                value = max(
                    sum(qualities) - qualities[i] - 1.65 * sizes[i]
                    + (1.0 if sizes[i] == 0 else 0.0)
                    for i in range(3)
                )
                given = Counter(action.tiles)
                donation = sum(0.55 for n in given.values() if n >= 2)
                for suit in _SUITS:
                    ranks = sorted(
                        int(t[0]) for t in action.tiles if t[-1] == suit
                    )
                    if len(ranks) == 3:
                        if ranks[1] == ranks[0] + 1 and ranks[2] == ranks[1] + 1:
                            donation += 1.1
                        elif len(set(ranks)) == 3 and ranks[-1] - ranks[0] <= 4:
                            donation += 0.35
                value -= donation
                memo[key] = value
            if value > best_value + 1e-9:
                best_value, best = value, action
        return best

    def _ding_que(self, obs: PlayerObservation) -> Action:
        counts = Counter(obs.hand)
        melds = list(obs.melds.get(obs.seat, []))
        quality = {
            s: self._suit_quality([counts[f"{r}{s}"] for r in range(1, 10)])
            for s in _SUITS
        }
        best = obs.legal_actions[0]
        best_value = -1e30
        for action in obs.legal_actions:
            if action.action_type != ActionType.DING_QUE:
                continue
            suit = action.metadata["suit"]
            n = sum(counts[f"{r}{suit}"] for r in range(1, 10))
            retained = [t for t in obs.hand if t[-1] != suit]
            sh = self._shanten(retained, melds, suit)
            value = (
                -2.7 * n
                - 0.9 * quality[suit]
                - 1.6 * sh
                + 0.12 * sum(quality[s] for s in _SUITS if s != suit)
            )
            if value > best_value:
                best_value, best = value, action
        return best

    def _opponents(
        self,
        obs: PlayerObservation,
        active: list[int],
        missing_map: dict[int, str],
    ) -> list[tuple[int, str | None, float, float, set[str], str | None]]:
        result = []
        for seat in active:
            river = obs.discards.get(seat, [])
            missing = missing_map.get(seat)
            melds = obs.melds.get(seat, [])
            nmelds = len(melds)
            cleared = len(river)
            if missing:
                last_missing = -1
                for i, tile in enumerate(river):
                    if tile in _INDEX and tile[-1] == missing:
                        last_missing = i
                cleared = len(river) - last_missing - 1

            streak = 0
            for event in obs.recent_public_actions:
                if event.get("seat") != seat:
                    continue
                tile = event.get("tile")
                if tile not in _INDEX or "tsumogiri" not in event:
                    continue
                if event.get("tsumogiri") and tile[-1] != missing:
                    streak += 1
                else:
                    streak = 0

            ready = (
                0.06 + 0.025 * len(river) + 0.105 * nmelds
                + 0.023 * min(cleared, 8) + 0.055 * min(streak, 5)
            )
            if obs.wall_remaining <= 20:
                ready += 0.10
            hand_count = obs.rule_context.get("seat_hand_counts", {}).get(seat, 13)
            if hand_count <= 2:
                ready = max(ready, 0.94)
            ready = min(0.94, ready)

            exposed_suits: set[str] = set()
            for meld in melds:
                for tile in meld.get("tiles", ()):
                    if tile in _INDEX:
                        exposed_suits.add(tile[-1])

            flush = None
            if len(exposed_suits) == 1 and nmelds >= 2:
                candidate = next(iter(exposed_suits))
                off_discards = sum(
                    1 for t in river[-8:]
                    if t in _INDEX and t[-1] != candidate
                )
                if off_discards >= min(4, len(river[-8:])):
                    flush = candidate

            points = 2.0 + 0.60 * nmelds
            if hand_count <= 2:
                points = max(points, 6.0)
            if flush:
                points = max(points, 8.0)
            points *= 1.0 + 0.35 * sum(
                m["type"].startswith("gang") for m in melds
            )
            if obs.wall_remaining == 0:
                points *= 2.0
            pending = obs.rule_context.get("pending_gang_discard")
            transfer = 0
            if pending and pending.get("seat") == obs.seat:
                points *= 2.0
                transfer = pending.get("call_transfer_amount", 0)
            points = min(16.0, points) + transfer
            result.append(
                (seat, missing, ready, points, set(river[-10:]), flush)
            )
        return result

    @staticmethod
    def _danger(
        tile: str,
        visible: Counter[str],
        opponents: list[tuple[int, str | None, float, float, set[str], str | None]],
    ) -> float:
        suit = tile[-1]
        rank = int(tile[0])
        available = lambda r: max(0, 4 - visible[f"{r}{suit}"])
        sequence = 0.0
        for start in (rank - 2, rank - 1, rank):
            if 1 <= start <= 7:
                others = [r for r in range(start, start + 3) if r != rank]
                sequence += min(available(others[0]), available(others[1])) / 4.0

        pair = max(0, 4 - visible[tile])
        base = 0.014 + 0.024 * sequence + 0.008 * min(pair, 2)
        risk = 0.0
        for _, missing, ready, points, river, flush in opponents:
            if missing == suit:
                continue
            p = base
            if tile in river:
                p *= 0.48
            if flush:
                p *= 1.9 if suit == flush else 0.38
            if rank - 3 >= 1 and f"{rank - 3}{suit}" in river:
                p *= 0.85
            if rank + 3 <= 9 and f"{rank + 3}{suit}" in river:
                p *= 0.85
            risk += min(0.22, p) * ready * points
        return risk

    def _improvements(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing: str | None,
        visible: Counter[str],
        shanten: int,
    ) -> tuple[int, float]:
        candidates: set[str] = set()
        counts = Counter(hand)
        for tile in counts:
            if tile[-1] == missing:
                continue
            rank, suit = int(tile[0]), tile[-1]
            for r in range(max(1, rank - 2), min(9, rank + 2) + 1):
                t = f"{r}{suit}"
                if visible[t] < 4:
                    candidates.add(t)
        live = 0
        central = 0.0
        for tile in sorted(candidates):
            if counts[tile] >= 4:
                continue
            if self._shanten(hand + [tile], melds, missing) < shanten:
                n = max(0, 4 - visible[tile])
                live += n
                central += n * (1.0 if 2 <= int(tile[0]) <= 8 else 0.75)
        return live, central

    def _rank_discards(
        self,
        obs: PlayerObservation,
        hand: list[str],
        melds: list[dict[str, Any]],
        choices: list[tuple[Action, str]],
        missing: str | None,
        visible: Counter[str],
        opponents: list,
        active_count: int,
    ) -> tuple[Action, float, int, int]:
        wall = obs.wall_remaining
        refund = obs.rule_context.get("my_refundable_gang_amount", 0)
        pending = obs.rule_context.get("pending_gang_discard")
        risk_weight = 6.0 + (3.0 if wall <= 24 else 0.0)
        if wall == 0:
            risk_weight = 18.0
        if pending and pending.get("seat") == obs.seat:
            risk_weight += 4.0

        rows = []
        for action, tile in choices:
            remaining = hand.copy()
            remaining.remove(tile)
            sh = self._shanten(remaining, melds, missing)
            danger = self._danger(tile, visible, opponents)
            shape = self._shape(remaining, missing)
            value = -10.5 * sh + 0.10 * shape - risk_weight * danger
            if sh == 0:
                value += 5.0
                if wall <= 16:
                    value += 3.0 + 0.35 * min(refund, 20)
            if missing and any(t[-1] == missing for t in remaining):
                left = sum(t[-1] == missing for t in remaining)
                value -= left * (1.0 + 20.0 / (wall + 5.0))
            rows.append([value, action, remaining, sh, danger, 0])

        rows.sort(key=lambda row: row[0], reverse=True)
        min_sh = min(row[3] for row in rows)
        eligible = [row for row in rows if row[3] == min_sh]
        refined = eligible[:3 if min_sh == 0 else 2]

        for row in refined:
            remaining, sh = row[2], row[3]
            if sh == 0:
                waits = evaluate_tenpai_waits(remaining, melds, visible, missing)
                live = waits["total_live"]
                row[5] = live
                if live:
                    zimo = float(waits["expected_zimo_points"])
                    ron = float(waits["expected_dianpao_points"])
                    rate = min(0.82, live * max(0, wall) / 230.0)
                    row[0] += (
                        0.48 * min(live, 18)
                        + rate * (0.42 * active_count * zimo + 0.22 * ron)
                    )
                else:
                    row[0] -= 6.5
                if wall <= 8:
                    row[0] += 0.14 * float(waits["max_dianpao_points"])
            elif sh <= 2 and wall > 0:
                live, weighted = self._improvements(
                    remaining, melds, missing, visible, sh
                )
                row[5] = live
                row[0] += 0.15 * min(live, 40) + 0.025 * weighted

        best = max(rows, key=lambda row: row[0])
        return best[1], best[0], best[3], best[5]

    @staticmethod
    def _simulate_meld(
        action: Action,
        hand: list[str],
        melds: list[dict[str, Any]],
    ) -> tuple[list[str], list[dict[str, Any]]]:
        tile = action.tiles[0]
        new_hand = hand.copy()
        new_melds = [
            {"type": m["type"], "tiles": list(m.get("tiles", ()))}
            for m in melds
        ]
        kind = action.action_type
        if kind == ActionType.PENG:
            remove, name, size = 2, "peng", 3
        elif kind == ActionType.GANG_MING:
            remove, name, size = 3, "gang_ming", 4
        elif kind == ActionType.GANG_AN:
            remove, name, size = 4, "gang_an", 4
        else:
            remove, name, size = 1, "gang_bu", 4
        for _ in range(remove):
            new_hand.remove(tile)
        if kind == ActionType.GANG_BU:
            for i, meld in enumerate(new_melds):
                if meld["type"] == "peng" and tile in meld["tiles"]:
                    new_melds[i] = {"type": name, "tiles": [tile] * size}
                    break
        else:
            new_melds.append({"type": name, "tiles": [tile] * size})
        return new_hand, new_melds

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        obs = observation
        if obs.round_id != self._round_id:
            self._round_id = obs.round_id
            self._state = {"shanten": {}}

        actions = obs.legal_actions
        if len(actions) == 1:
            return DecisionResult(action=actions[0], reasoning_summary=None)

        for action in actions:
            if action.action_type == ActionType.HU:
                return DecisionResult(action=action, reasoning_summary=None)

        if actions[0].action_type == ActionType.SWAP_THREE:
            return DecisionResult(action=self._swap(obs), reasoning_summary=None)
        if actions[0].action_type == ActionType.DING_QUE:
            return DecisionResult(action=self._ding_que(obs), reasoning_summary=None)

        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat, []))
        missing_map = obs.rule_context.get("ding_que", {})
        missing = missing_map.get(obs.seat)
        visible = count_visible_public_tiles(obs)
        active = get_active_opponents(obs)
        k = len(active)
        opponents = self._opponents(obs, active, missing_map)

        pass_action = None
        discards = []
        gangs = []
        pengs = []
        for action in actions:
            kind = action.action_type
            if kind == ActionType.PASS:
                pass_action = action
            elif kind == ActionType.DISCARD:
                discards.append((action, action.tiles[0]))
            elif kind in (
                ActionType.GANG_AN, ActionType.GANG_MING, ActionType.GANG_BU
            ):
                gangs.append(action)
            elif kind == ActionType.PENG:
                pengs.append(action)

        baseline_sh = self._shanten(hand, melds, missing)
        chosen = pass_action if pass_action is not None else actions[0]
        gang_best = -1e30
        counts = Counter(hand)
        pair_units = sum(n // 2 for n in counts.values())

        for action in gangs:
            tile = action.tiles[0]
            if tile[-1] == missing or obs.wall_remaining <= 0:
                continue
            new_hand, new_melds = self._simulate_meld(action, hand, melds)
            sh = self._shanten(new_hand, new_melds, missing)
            if sh > baseline_sh:
                continue
            if not melds and pair_units >= 5:
                continue

            if action.action_type == ActionType.GANG_AN:
                cash = 2.0 * k
            elif action.action_type == ActionType.GANG_MING:
                cash = 2.0
            else:
                cash = float(k)

            value = cash + 6.0 * (baseline_sh - sh) + 0.6
            if action.action_type == ActionType.GANG_BU:
                value -= 2.8 * self._danger(tile, visible, opponents)
            if obs.wall_remaining <= 16 and sh > 0:
                value -= cash * 0.85 + 1.5
            if baseline_sh == 0:
                old_hand = hand.copy()
                if len(old_hand) % 3 == 2:
                    drawn = obs.rule_context.get("last_drawn_tile")
                    if drawn in old_hand:
                        old_hand.remove(drawn)
                    else:
                        old_hand = []
                if old_hand:
                    old_waits = evaluate_tenpai_waits(
                        old_hand, melds, visible, missing
                    )
                    new_waits = evaluate_tenpai_waits(
                        new_hand, new_melds, visible, missing
                    )
                    old_live = old_waits["total_live"]
                    new_live = new_waits["total_live"]
                    if new_live == 0 and old_live > 0:
                        continue
                    value += 0.55 * (new_live - old_live)

            if value > gang_best and value > 0.4:
                gang_best, chosen = value, action

        if gang_best > -1e20:
            return DecisionResult(action=chosen, reasoning_summary=None)

        if discards:
            chosen, _, _, _ = self._rank_discards(
                obs, hand, melds, discards, missing, visible, opponents, k
            )
            return DecisionResult(action=chosen, reasoning_summary=None)

        if pengs and pass_action is not None:
            base_live = None
            best_gain = 0.0
            for action in pengs:
                tile = action.tiles[0]
                if tile[-1] == missing:
                    continue
                if not melds and pair_units >= 5:
                    continue
                new_hand, new_melds = self._simulate_meld(action, hand, melds)
                remaining_tiles = sorted(set(new_hand))
                forced = [
                    t for t in remaining_tiles if missing and t[-1] == missing
                ]
                if forced:
                    remaining_tiles = forced

                best_sh = 99
                possible = []
                for discard in remaining_tiles:
                    rest = new_hand.copy()
                    rest.remove(discard)
                    sh = self._shanten(rest, new_melds, missing)
                    if sh < best_sh:
                        best_sh = sh
                        possible = [(discard, rest)]
                    elif sh == best_sh:
                        possible.append((discard, rest))
                if best_sh > baseline_sh or not possible:
                    continue

                possible.sort(
                    key=lambda item: (
                        self._shape(item[1], missing)
                        - 25.0 * self._danger(item[0], visible, opponents)
                    ),
                    reverse=True,
                )
                discard, rest = possible[0]
                risk = self._danger(discard, visible, opponents)
                gain = 7.0 * (baseline_sh - best_sh) - 5.0 * risk - 0.65
                if best_sh == baseline_sh and best_sh > 1:
                    continue

                if best_sh == 0:
                    waits = evaluate_tenpai_waits(rest, new_melds, visible, missing)
                    live = waits["total_live"]
                    if live == 0:
                        continue
                    if baseline_sh == 0:
                        if base_live is None:
                            base_live = evaluate_tenpai_waits(
                                hand, melds, visible, missing
                            )["total_live"]
                        gain += 0.60 * (live - base_live)
                    else:
                        gain += 0.22 * min(live, 16)
                elif best_sh == baseline_sh:
                    continue

                if obs.wall_remaining <= 16 and best_sh == 0 and baseline_sh > 0:
                    gain += 2.0
                if gain > best_gain:
                    best_gain, chosen = gain, action

        return DecisionResult(action=chosen, reasoning_summary=None)
