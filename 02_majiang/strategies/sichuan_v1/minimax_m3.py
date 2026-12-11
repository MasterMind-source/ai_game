from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.core.tiles import SUITED_TILE_TYPES
from majiang.core.hand_eval import estimate_shanten, find_waiting_tiles
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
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

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if observation.round_id != self._round_id:
            self._round_id = observation.round_id
            self._state = {}

        legal_actions = observation.legal_actions
        if not legal_actions:
            raise RuntimeError("observation has no legal actions")
        if len(legal_actions) == 1:
            return self._result(legal_actions[0])

        hu_actions = self._actions_of_type(
            legal_actions, ActionType.HU, "HU"
        )
        if hu_actions:
            chosen = self._decide_hu(observation, hu_actions)
            if chosen is not None:
                return self._result(chosen)

        swap_actions = self._actions_of_type(
            legal_actions, ActionType.SWAP_THREE, "SWAP_THREE"
        )
        if swap_actions:
            return self._result(self._decide_swap(observation, swap_actions))

        ding_actions = self._actions_of_type(
            legal_actions, ActionType.DING_QUE, "DING_QUE"
        )
        if ding_actions:
            return self._result(self._decide_ding_que(observation, ding_actions))

        gang_actions = [
            action
            for action in legal_actions
            if self._is_action_type(action, ActionType.GANG_MING, "GANG_MING")
            or self._is_action_type(action, ActionType.GANG_AN, "GANG_AN")
            or self._is_action_type(action, ActionType.GANG_BU, "GANG_BU")
        ]
        if gang_actions:
            chosen = self._decide_gang(observation, gang_actions)
            if chosen is not None:
                return self._result(chosen)

        peng_actions = self._actions_of_type(
            legal_actions, ActionType.PENG, "PENG"
        )
        if peng_actions:
            chosen = self._decide_peng(observation, peng_actions)
            if chosen is not None:
                return self._result(chosen)

        discard_actions = self._actions_of_type(
            legal_actions, ActionType.DISCARD, "DISCARD"
        )
        if discard_actions:
            chosen = self._decide_discard(observation, discard_actions)
            if chosen is not None:
                return self._result(chosen)

        pass_actions = self._actions_of_type(
            legal_actions, ActionType.PASS, "PASS"
        )
        if pass_actions:
            return self._result(pass_actions[0])

        return self._result(legal_actions[0])

    def _result(self, action: Action) -> DecisionResult:
        return DecisionResult(
            action=action,
            utterance=None,
            reasoning_summary=None,
        )

    @staticmethod
    def _is_action_type(
        action: Action,
        action_type: ActionType,
        name: str,
    ) -> bool:
        value = action.action_type
        if value == action_type or value == name:
            return True
        return isinstance(value, str) and value.lower() == name.lower()

    def _actions_of_type(
        self,
        actions: list[Action],
        action_type: ActionType,
        name: str,
    ) -> list[Action]:
        return [
            action
            for action in actions
            if self._is_action_type(action, action_type, name)
        ]

    @staticmethod
    def _suit(tile: str | None) -> str | None:
        if not tile or tile == "BACK" or len(tile) < 2:
            return None
        suit = tile[-1]
        return suit if suit in ("W", "T", "B") else None

    @staticmethod
    def _rank(tile: str | None) -> int | None:
        if not tile or tile == "BACK" or len(tile) < 2:
            return None
        try:
            rank = int(tile[0])
        except (TypeError, ValueError):
            return None
        return rank if 1 <= rank <= 9 else None

    @staticmethod
    def _copy_meld_list(
        melds: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        if not melds:
            return []
        copied: list[dict[str, Any]] = []
        for meld in melds:
            item = dict(meld)
            item["tiles"] = list(meld.get("tiles", []))
            copied.append(item)
        return copied

    def _own_melds(self, observation: PlayerObservation) -> list[dict[str, Any]]:
        return self._copy_meld_list(observation.melds.get(observation.seat, []))

    @staticmethod
    def _meld_signature(melds: list[dict[str, Any]]) -> tuple[Any, ...]:
        return tuple(
            (
                str(meld.get("type", "")),
                tuple(sorted(str(tile) for tile in meld.get("tiles", []))),
            )
            for meld in melds
        )

    @staticmethod
    def _int_map_get(mapping: dict[Any, Any], key: int, default: Any = None) -> Any:
        if key in mapping:
            return mapping[key]
        string_key = str(key)
        if string_key in mapping:
            return mapping[string_key]
        return default

    def _missing_suit_map(
        self, observation: PlayerObservation
    ) -> dict[int, str]:
        result: dict[int, str] = {}
        rule_context = observation.rule_context or {}
        raw = rule_context.get("ding_que") or {}
        if not isinstance(raw, dict):
            return result
        for seat, suit in raw.items():
            try:
                seat_int = int(seat)
            except (TypeError, ValueError):
                continue
            if suit in ("W", "T", "B"):
                result[seat_int] = suit
        return result

    def _my_missing_suit(
        self, observation: PlayerObservation
    ) -> str | None:
        return self._missing_suit_map(observation).get(observation.seat)

    def _estimate(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing_suit: str | None,
    ) -> int:
        cache = self._state.setdefault("shanten_cache", {})
        key = (
            tuple(sorted(hand)),
            self._meld_signature(melds),
            missing_suit,
        )
        cached = cache.get(key)
        if cached is not None:
            return int(cached)
        try:
            value = int(
                estimate_shanten(
                    list(hand),
                    melds,
                    missing_suit=missing_suit,
                )
            )
        except (TypeError, ValueError, KeyError):
            value = 50
        if len(cache) >= 8192:
            cache.clear()
        cache[key] = value
        return value

    def _wait_info(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        visible: Counter[str],
        missing_suit: str | None,
    ) -> dict[str, Any]:
        empty = {
            "waits": [],
            "wait_live_counts": {},
            "total_live": 0,
            "max_dianpao_points": 1,
            "expected_dianpao_points": 0.0,
            "expected_zimo_points": 0.0,
        }
        if len(hand) % 3 != 1:
            return empty

        cache = self._state.setdefault("wait_cache", {})
        visible_key = tuple(
            sorted((str(tile), int(count)) for tile, count in visible.items())
        )
        key = (
            tuple(sorted(hand)),
            self._meld_signature(melds),
            visible_key,
            missing_suit,
        )
        cached = cache.get(key)
        if cached is not None:
            return cached

        try:
            raw = evaluate_tenpai_waits(
                list(hand),
                self._copy_meld_list(melds),
                visible,
                missing_suit=missing_suit,
            )
            result = {
                "waits": list(raw.get("waits", [])),
                "wait_live_counts": dict(raw.get("wait_live_counts", {})),
                "total_live": int(raw.get("total_live", 0)),
                "max_dianpao_points": int(
                    raw.get("max_dianpao_points", 1)
                ),
                "expected_dianpao_points": float(
                    raw.get("expected_dianpao_points", 0.0)
                ),
                "expected_zimo_points": float(
                    raw.get("expected_zimo_points", 0.0)
                ),
            }
        except (TypeError, ValueError, KeyError):
            try:
                waits = list(
                    find_waiting_tiles(
                        list(hand),
                        self._copy_meld_list(melds),
                        missing_suit=missing_suit,
                    )
                )
            except (TypeError, ValueError, KeyError):
                waits = []
            live_counts = {
                tile: max(0, 4 - int(visible.get(tile, 0)))
                for tile in waits
            }
            result = {
                "waits": waits,
                "wait_live_counts": live_counts,
                "total_live": sum(live_counts.values()),
                "max_dianpao_points": 1,
                "expected_dianpao_points": 0.0,
                "expected_zimo_points": 0.0,
            }

        if len(cache) >= 4096:
            cache.clear()
        cache[key] = result
        return result

    def _shape_score(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing_suit: str | None = None,
    ) -> float:
        counts = Counter(
            tile
            for tile in hand
            if tile != "BACK"
            and (missing_suit is None or self._suit(tile) != missing_suit)
        )
        score = 0.0

        pair_types = sum(count >= 2 for count in counts.values())
        pair_units = sum(count // 2 for count in counts.values())
        triplet_types = sum(count >= 3 for count in counts.values())
        quad_types = sum(count >= 4 for count in counts.values())

        score += pair_types * 10.0
        score += pair_units * 4.0
        score += triplet_types * 8.0
        score += quad_types * 6.0

        runs = 0
        for suit in ("W", "T", "B"):
            for start in range(1, 8):
                if all(
                    counts.get(f"{start + offset}{suit}", 0) > 0
                    for offset in range(3)
                ):
                    runs += 1
        score += runs * 5.0

        if pair_types >= 4:
            score += 10.0
        if pair_types >= 5:
            score += 8.0

        if not melds:
            if len(counts) == 7 and pair_units >= 6:
                score += 38.0
            if len(counts) == 7 and all(count == 2 for count in counts.values()):
                score += 20.0

        hand_suits = {
            suit
            for suit in (self._suit(tile) for tile in counts)
            if suit is not None
        }
        meld_suits = {
            suit
            for meld in melds
            for tile in meld.get("tiles", [])
            for suit in (self._suit(tile),)
            if suit is not None
        }
        if len(hand_suits) == 1:
            score += 28.0
            if not meld_suits or meld_suits <= hand_suits:
                score += 20.0
        if len(meld_suits) == 1:
            score += 8.0 + min(len(melds), 4) * 2.0

        return score

    def _seven_pairs_closeness(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing_suit: str | None,
    ) -> bool:
        if melds:
            return False
        counts = Counter(
            tile
            for tile in hand
            if missing_suit is None or self._suit(tile) != missing_suit
        )
        return sum(count // 2 for count in counts.values()) >= 6

    def _draw_efficiency(
        self,
        hand: list[str],
        visible: Counter[str],
        missing_suit: str | None,
        wall_remaining: int,
    ) -> float:
        counts = Counter(hand)
        efficiency = 0.0
        for tile in SUITED_TILE_TYPES:
            suit = self._suit(tile)
            rank = self._rank(tile)
            if suit is None or rank is None:
                continue
            if missing_suit is not None and suit == missing_suit:
                continue
            remaining = 4 - int(visible.get(tile, 0))
            if remaining <= 0:
                continue
            same = counts.get(tile, 0)
            near_one = sum(
                counts.get(f"{neighbor}{suit}", 0)
                for neighbor in (rank - 1, rank + 1)
                if 1 <= neighbor <= 9
            )
            near_two = sum(
                counts.get(f"{neighbor}{suit}", 0)
                for neighbor in (rank - 2, rank + 2)
                if 1 <= neighbor <= 9
            )
            if same:
                weight = 2.5
            elif near_one:
                weight = 1.0
            elif near_two:
                weight = 0.30
            else:
                continue
            efficiency += weight * remaining
        wall_factor = min(1.0, max(0.0, wall_remaining / 24.0))
        return efficiency * wall_factor

    def _best_discard_options(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        missing_suit: str | None,
    ) -> dict[str, Any]:
        candidates: list[dict[str, Any]] = []
        tiles = list(dict.fromkeys(tile for tile in hand if tile != "BACK"))
        missing_tiles = [
            tile
            for tile in tiles
            if missing_suit is not None and self._suit(tile) == missing_suit
        ]
        if missing_tiles:
            tiles = missing_tiles

        for tile in tiles:
            after = list(hand)
            try:
                after.remove(tile)
            except ValueError:
                continue
            shanten = self._estimate(after, melds, missing_suit)
            candidates.append(
                {
                    "tile": tile,
                    "hand": after,
                    "shanten": shanten,
                    "shape": self._shape_score(after, melds, missing_suit),
                }
            )

        if not candidates:
            return {
                "tile": None,
                "hand": list(hand),
                "shanten": 50,
                "shape": 0.0,
            }

        best_shanten = min(int(item["shanten"]) for item in candidates)
        best = [
            item
            for item in candidates
            if int(item["shanten"]) == best_shanten
        ]
        max_shape = max(float(item["shape"]) for item in best)
        best = [
            item for item in best if float(item["shape"]) >= max_shape - 1e-9
        ]
        return self._rng.choice(best)

    def _tile_marginal(self, tile: str, counts: Counter[str]) -> float:
        rank = self._rank(tile)
        suit = self._suit(tile)
        if rank is None or suit is None:
            return 0.0
        count = counts.get(tile, 0)
        if rank in (1, 9):
            flexibility = 1.4
        elif rank in (2, 8):
            flexibility = 2.3
        elif rank in (3, 7):
            flexibility = 3.0
        elif rank in (4, 6):
            flexibility = 3.5
        else:
            flexibility = 3.8

        if count == 2:
            pair_value = 9.0
        elif count == 3:
            pair_value = 6.5
        elif count >= 4:
            pair_value = 8.0
        else:
            pair_value = 0.0

        run_value = 0.0
        for start in range(max(1, rank - 2), min(7, rank) + 1):
            if all(
                counts.get(f"{start + offset}{suit}", 0) > 0
                for offset in range(3)
            ):
                run_value += 2.2
        return flexibility + pair_value + run_value

    def _suit_keep_quality(
        self, suit: str, counts: Counter[str]
    ) -> float:
        return sum(
            self._tile_marginal(tile, counts)
            for tile in counts
            if self._suit(tile) == suit
        )

    def _decide_swap(
        self,
        observation: PlayerObservation,
        actions: list[Action],
    ) -> Action:
        hand = list(observation.hand)
        counts = Counter(hand)
        current_shape = self._shape_score(hand, [])

        small_suits = [
            suit for suit in ("W", "T", "B") if counts.get(suit, 0) <= 3
        ]
        if small_suits:
            target_suit = min(
                small_suits,
                key=lambda suit: (
                    counts.get(suit, 0),
                    self._suit_keep_quality(suit, counts),
                ),
            )
        else:
            target_suit = min(
                ("W", "T", "B"),
                key=lambda suit: self._suit_keep_quality(suit, counts),
            )

        unique: dict[tuple[str, ...], Action] = {}
        for action in actions:
            tiles = tuple(sorted(str(tile) for tile in action.tiles))
            if len(tiles) != 3 or any(tile == "BACK" for tile in tiles):
                continue
            unique.setdefault(tiles, action)

        prelim: list[tuple[float, Action, tuple[str, ...]]] = []
        for tiles, action in unique.items():
            damage = sum(self._tile_marginal(tile, counts) for tile in tiles)
            target_removed = sum(
                1 for tile in tiles if self._suit(tile) == target_suit
            )
            retained_target = counts.get(target_suit, 0) - target_removed

            score = -3.0 * damage
            score += 12.0 * target_removed
            if retained_target == 0:
                score += 48.0

            same_suit = len({self._suit(tile) for tile in tiles}) == 1
            if same_suit:
                score += 8.0
            if any(counts.get(tile, 0) >= 4 for tile in tiles):
                score -= 12.0

            ranks = sorted(
                rank
                for rank in (self._rank(tile) for tile in tiles)
                if rank is not None
            )
            if same_suit and len(ranks) == 3 and ranks[2] - ranks[0] == 2:
                score -= 12.0

            metadata = action.metadata if isinstance(action.metadata, dict) else {}
            action_suit = metadata.get("suit")
            if action_suit == target_suit:
                score += 12.0
            elif action_suit not in (None, "MIX"):
                score -= 2.0

            prelim.append((score, action, tiles))

        if not prelim:
            return actions[0]

        prelim.sort(key=lambda item: item[0], reverse=True)
        refined: list[tuple[float, Action]] = []
        for prescore, action, tiles in prelim[:12]:
            remaining = list(hand)
            for tile in tiles:
                try:
                    remaining.remove(tile)
                except ValueError:
                    pass
            retained_shape = self._shape_score(remaining, [])
            shape_loss = max(0.0, current_shape - retained_shape)
            score = prescore + retained_shape * 1.15 - shape_loss * 2.2
            refined.append((score, action))

        best_score = max(score for score, _ in refined)
        tied = [action for score, action in refined if score >= best_score - 1e-9]
        return self._rng.choice(tied)

    def _decide_ding_que(
        self,
        observation: PlayerObservation,
        actions: list[Action],
    ) -> Action:
        hand = list(observation.hand)
        counts = Counter(hand)
        unique: dict[str, Action] = {}
        for action in actions:
            metadata = action.metadata if isinstance(action.metadata, dict) else {}
            suit = metadata.get("suit")
            if suit in ("W", "T", "B"):
                unique.setdefault(suit, action)

        scored: list[tuple[float, Action]] = []
        for suit, action in unique.items():
            missing_count = counts.get(suit, 0)
            useful_hand = [
                tile for tile in hand if self._suit(tile) != suit
            ]
            shanten = self._estimate(hand, [], suit)
            shape = self._shape_score(useful_hand, [])
            score = (
                -1000.0 * shanten
                - 4.0 * missing_count
                + shape * 1.25
            )
            scored.append((score, action))

        if not scored:
            return actions[0]
        best_score = max(score for score, _ in scored)
        tied = [action for score, action in scored if score >= best_score - 1e-9]
        return self._rng.choice(tied)

    def _opponent_threats(
        self, observation: PlayerObservation
    ) -> dict[int, float]:
        threats: dict[int, float] = {}
        missing_map = self._missing_suit_map(observation)
        rule_context = observation.rule_context or {}
        hand_counts = rule_context.get("seat_hand_counts") or {}
        recent = observation.recent_public_actions or []

        for seat in get_active_opponents(observation):
            meld_count = len(observation.melds.get(seat, []))
            hand_count = int(
                self._int_map_get(hand_counts, seat, 14) or 14
            )
            threat = 0.08 + min(0.24, meld_count * 0.07)

            if hand_count <= 5:
                threat += 0.08
            if hand_count <= 3:
                threat += 0.12
            if hand_count <= 1:
                threat += 0.22

            missing = missing_map.get(seat)
            if missing is not None:
                discards = observation.discards.get(seat, [])
                cleared = any(
                    self._suit(tile) == missing for tile in discards
                )
                if not cleared:
                    threat = max(0.03, threat - 0.13)

            meld_suits = {
                suit
                for meld in observation.melds.get(seat, [])
                for tile in meld.get("tiles", [])
                for suit in (self._suit(tile),)
                if suit is not None
            }
            if meld_count >= 2 and len(meld_suits) == 1:
                threat += 0.06

            consecutive_tsumogiri = 0
            for entry in reversed(recent):
                try:
                    entry_seat = int(entry.get("seat"))
                except (TypeError, ValueError):
                    continue
                if entry_seat != seat:
                    continue
                kind = entry.get("action_type", entry.get("type"))
                is_discard = (
                    kind == ActionType.DISCARD
                    or kind == "DISCARD"
                    or (
                        isinstance(kind, str)
                        and kind.lower() == "discard"
                    )
                )
                if not is_discard:
                    continue
                tile = entry.get("tile")
                if not tile:
                    tiles = entry.get("tiles") or ()
                    if tiles:
                        tile = tiles[0]
                if (
                    bool(entry.get("tsumogiri", False))
                    and self._suit(tile) is not None
                    and self._suit(tile) != missing
                ):
                    consecutive_tsumogiri += 1
                else:
                    break

            if consecutive_tsumogiri >= 3:
                threat += 0.24
            elif consecutive_tsumogiri == 2:
                threat += 0.17
            elif consecutive_tsumogiri == 1:
                threat += 0.07

            threats[seat] = min(0.92, max(0.02, threat))
        return threats

    def _tile_safety(
        self,
        tile: str,
        observation: PlayerObservation,
        threats: dict[int, float],
    ) -> float:
        rank = self._rank(tile)
        suit = self._suit(tile)
        if rank is None or suit is None:
            return 0.5

        if rank in (1, 9):
            base_danger = 0.17
        elif rank in (2, 8):
            base_danger = 0.25
        elif rank in (3, 7):
            base_danger = 0.32
        elif rank in (4, 6):
            base_danger = 0.38
        else:
            base_danger = 0.42

        missing_map = self._missing_suit_map(observation)
        rule_context = observation.rule_context or {}
        hand_counts = rule_context.get("seat_hand_counts") or {}
        dangers: list[float] = []

        for seat, threat in threats.items():
            if missing_map.get(seat) == suit:
                continue
            melds = observation.melds.get(seat, [])
            meld_count = len(melds)
            hand_count = int(
                self._int_map_get(hand_counts, seat, 14) or 14
            )
            danger = base_danger
            if meld_count >= 3:
                danger += 0.08
            if hand_count <= 1:
                danger += 0.27
            elif hand_count <= 3:
                danger += 0.08

            meld_suits = {
                tile_suit
                for meld in melds
                for tile in meld.get("tiles", [])
                for tile_suit in (self._suit(tile),)
                if tile_suit is not None
            }
            if meld_count >= 2 and meld_suits == {suit}:
                danger += 0.07

            if tile in observation.discards.get(seat, []):
                danger *= 0.48

            dangers.append(min(0.95, danger * threat))

        if not dangers:
            return 1.0
        dangers.sort(reverse=True)
        danger = dangers[0]
        if len(dangers) > 1:
            danger += 0.14 * dangers[1]
        return max(0.0, min(1.0, 1.0 - danger))

    def _defense_strength(
        self,
        observation: PlayerObservation,
        threats: dict[int, float],
    ) -> float:
        max_threat = max(threats.values(), default=0.0)
        if max_threat >= 0.70:
            strength = 1.0
        elif max_threat >= 0.50:
            strength = 0.72
        elif max_threat >= 0.34:
            strength = 0.42
        else:
            strength = 0.16

        wall = int(observation.wall_remaining)
        if wall <= 16:
            strength = max(strength, 0.88)
        elif wall <= 32:
            strength = max(strength, 0.48)

        rule_context = observation.rule_context or {}
        pending = rule_context.get("pending_gang_discard")
        if (
            isinstance(pending, dict)
            and pending.get("seat") == observation.seat
        ):
            strength = max(strength, 0.95)
        return min(1.25, strength)

    def _decide_discard(
        self,
        observation: PlayerObservation,
        actions: list[Action],
    ) -> Action | None:
        hand = list(observation.hand)
        melds = self._own_melds(observation)
        missing_suit = self._my_missing_suit(observation)
        visible = count_visible_public_tiles(observation)
        threats = self._opponent_threats(observation)
        defense = self._defense_strength(observation, threats)

        unique: dict[str, Action] = {}
        for action in actions:
            if not action.tiles:
                continue
            tile = str(action.tiles[0])
            if tile == "BACK":
                continue
            previous = unique.get(tile)
            if previous is None:
                unique[tile] = action
            else:
                old_meta = (
                    previous.metadata
                    if isinstance(previous.metadata, dict)
                    else {}
                )
                new_meta = (
                    action.metadata
                    if isinstance(action.metadata, dict)
                    else {}
                )
                if bool(new_meta.get("tsumogiri", False)) and not bool(
                    old_meta.get("tsumogiri", False)
                ):
                    unique[tile] = action

        if not unique:
            return None

        candidates: list[dict[str, Any]] = []
        for tile, action in unique.items():
            after = list(hand)
            try:
                after.remove(tile)
            except ValueError:
                continue
            shanten = self._estimate(after, melds, missing_suit)
            shape = self._shape_score(after, melds, missing_suit)
            efficiency = self._draw_efficiency(
                after,
                visible,
                missing_suit,
                int(observation.wall_remaining),
            )
            safety = self._tile_safety(tile, observation, threats)
            candidates.append(
                {
                    "action": action,
                    "tile": tile,
                    "hand": after,
                    "shanten": shanten,
                    "shape": shape,
                    "efficiency": efficiency,
                    "safety": safety,
                }
            )

        if not candidates:
            return None

        missing_candidates = [
            candidate
            for candidate in candidates
            if missing_suit is not None
            and self._suit(candidate["tile"]) == missing_suit
        ]
        if missing_candidates:
            candidates = missing_candidates

        best_shanten = min(int(candidate["shanten"]) for candidate in candidates)
        candidates = [
            candidate
            for candidate in candidates
            if int(candidate["shanten"]) == best_shanten
        ]

        if best_shanten == 0:
            ranked = sorted(
                candidates,
                key=lambda candidate: (
                    float(candidate["shape"])
                    + 1.8 * float(candidate["efficiency"])
                ),
                reverse=True,
            )
            evaluated = ranked[:4]
            for candidate in candidates:
                if candidate not in evaluated:
                    candidate["wait"] = {
                        "waits": [],
                        "total_live": 0,
                        "max_dianpao_points": 1,
                        "expected_dianpao_points": 0.0,
                        "expected_zimo_points": 0.0,
                    }
                else:
                    candidate["wait"] = self._wait_info(
                        candidate["hand"],
                        melds,
                        visible,
                        missing_suit,
                    )
        else:
            for candidate in candidates:
                candidate["wait"] = {
                    "waits": [],
                    "total_live": 0,
                    "max_dianpao_points": 1,
                    "expected_dianpao_points": 0.0,
                    "expected_zimo_points": 0.0,
                }

        wall = int(observation.wall_remaining)
        scored: list[tuple[float, Action]] = []
        for candidate in candidates:
            wait = candidate["wait"]
            unique_waits = len(wait.get("waits", []))
            live = int(wait.get("total_live", 0))
            expected_zimo = float(wait.get("expected_zimo_points", 0.0))
            expected_dianpao = float(
                wait.get("expected_dianpao_points", 0.0)
            )
            max_points = int(wait.get("max_dianpao_points", 1))

            if wall == 0:
                wait_score = (
                    unique_waits * 1.0
                    + expected_zimo * 0.25
                    + expected_dianpao * 0.15
                    + max_points * 0.35
                )
                safety_weight = 185.0
            elif wall <= 16:
                wait_score = (
                    live * 4.0
                    + unique_waits * 5.0
                    + expected_zimo * 0.8
                    + expected_dianpao * 0.55
                    + max_points * 1.2
                )
                safety_weight = 12.0 + 85.0 * defense
            else:
                wait_score = (
                    live * 9.0
                    + unique_waits * 6.0
                    + expected_zimo * 1.0
                    + expected_dianpao * 0.65
                    + max_points * 1.4
                )
                safety_weight = 12.0 + 72.0 * defense

            score = (
                float(candidate["shape"]) * 1.25
                + float(candidate["efficiency"]) * 1.35
                + wait_score
                + float(candidate["safety"]) * safety_weight
            )
            scored.append((score, candidate["action"]))

        best_score = max(score for score, _ in scored)
        tied = [action for score, action in scored if score >= best_score - 1e-9]
        return self._rng.choice(tied)

    def _gang_kind(self, action: Action) -> str:
        if self._is_action_type(action, ActionType.GANG_MING, "GANG_MING"):
            return "ming"
        if self._is_action_type(action, ActionType.GANG_AN, "GANG_AN"):
            return "an"
        if self._is_action_type(action, ActionType.GANG_BU, "GANG_BU"):
            return "bu"
        return "unknown"

    def _add_gang_meld(
        self,
        melds: list[dict[str, Any]],
        action: Action,
        kind: str,
        tile: str,
    ) -> list[dict[str, Any]]:
        result = self._copy_meld_list(melds)
        if kind == "bu":
            for meld in result:
                tiles = list(meld.get("tiles", []))
                if meld.get("type") == "peng" and tile in tiles:
                    meld["type"] = "gang_bu"
                    meld["tiles"] = tiles + [tile]
                    return result
            result.append(
                {
                    "type": "gang_bu",
                    "tiles": [tile, tile, tile, tile],
                }
            )
        elif kind == "ming":
            result.append(
                {
                    "type": "gang_ming",
                    "tiles": [tile, tile, tile, tile],
                }
            )
        else:
            result.append(
                {
                    "type": "gang_an",
                    "tiles": [tile, tile, tile, tile],
                }
            )
        return result

    def _decide_gang(
        self,
        observation: PlayerObservation,
        actions: list[Action],
    ) -> Action | None:
        pass_actions = self._actions_of_type(
            observation.legal_actions, ActionType.PASS, "PASS"
        )
        hand = list(observation.hand)
        old_melds = self._own_melds(observation)
        missing_suit = self._my_missing_suit(observation)
        active_count = len(get_active_opponents(observation))
        current_best = self._best_discard_options(
            hand, old_melds, missing_suit
        )
        current_shanten = int(current_best["shanten"])
        threats = self._opponent_threats(observation)
        max_threat = max(threats.values(), default=0.0)
        seven_pairs = self._seven_pairs_closeness(
            hand, old_melds, missing_suit
        )
        visible = count_visible_public_tiles(observation)
        wall = int(observation.wall_remaining)

        candidates: list[dict[str, Any]] = []
        for action in actions:
            if not action.tiles:
                continue
            tile = str(action.tiles[0])
            kind = self._gang_kind(action)
            remove_count = {
                "ming": 3,
                "an": 4,
                "bu": 1,
            }.get(kind)
            if remove_count is None:
                continue

            post_hand = list(hand)
            try:
                for _ in range(remove_count):
                    post_hand.remove(tile)
            except ValueError:
                continue

            post_melds = self._add_gang_meld(
                old_melds, action, kind, tile
            )
            post_shanten = self._estimate(
                post_hand, post_melds, missing_suit
            )
            improved = post_shanten < current_shanten
            equal = post_shanten == current_shanten

            accepted = post_shanten <= current_shanten
            if seven_pairs and kind in ("ming", "an") and not improved:
                accepted = False
            if wall <= 16 and current_shanten > 0 and post_shanten > 0:
                accepted = False
            if (
                kind == "bu"
                and max_threat >= 0.72
                and wall <= 32
                and not improved
            ):
                accepted = False

            if post_shanten == 0:
                post_wait = self._wait_info(
                    post_hand,
                    post_melds,
                    visible,
                    missing_suit,
                )
            else:
                post_wait = {
                    "waits": [],
                    "total_live": 0,
                    "max_dianpao_points": 1,
                }

            if current_shanten == 0:
                current_wait = self._wait_info(
                    current_best["hand"],
                    old_melds,
                    visible,
                    missing_suit,
                )
            else:
                current_wait = {
                    "waits": [],
                    "total_live": 0,
                    "max_dianpao_points": 1,
                }

            if kind == "ming":
                immediate_points = 2
            elif kind == "an":
                immediate_points = 2 * active_count
            else:
                immediate_points = active_count

            score = (
                -1000.0 * post_shanten
                + self._shape_score(
                    post_hand, post_melds, missing_suit
                )
                * 1.15
                + immediate_points * 2.0
                + int(post_wait.get("total_live", 0)) * 2.5
                + int(current_wait.get("total_live", 0)) * 0.4
            )
            candidates.append(
                {
                    "action": action,
                    "kind": kind,
                    "shanten": post_shanten,
                    "accepted": accepted,
                    "score": score,
                }
            )

        if not candidates:
            return None
        accepted = [candidate for candidate in candidates if candidate["accepted"]]
        if accepted:
            best_score = max(candidate["score"] for candidate in accepted)
            tied = [
                candidate["action"]
                for candidate in accepted
                if candidate["score"] >= best_score - 1e-9
            ]
            return self._rng.choice(tied)
        if pass_actions:
            return None
        return min(
            candidates,
            key=lambda candidate: (
                candidate["shanten"],
                -candidate["score"],
            ),
        )["action"]

    def _decide_peng(
        self,
        observation: PlayerObservation,
        actions: list[Action],
    ) -> Action | None:
        pass_actions = self._actions_of_type(
            observation.legal_actions, ActionType.PASS, "PASS"
        )
        hand = list(observation.hand)
        old_melds = self._own_melds(observation)
        missing_suit = self._my_missing_suit(observation)
        current_shanten = self._estimate(hand, old_melds, missing_suit)
        current_shape = self._shape_score(hand, old_melds, missing_suit)
        seven_pairs = self._seven_pairs_closeness(
            hand, old_melds, missing_suit
        )
        visible = count_visible_public_tiles(observation)

        candidates: list[dict[str, Any]] = []
        for action in actions:
            if not action.tiles:
                continue
            tile = str(action.tiles[0])
            post_hand = list(hand)
            try:
                post_hand.remove(tile)
                post_hand.remove(tile)
            except ValueError:
                continue

            post_melds = self._copy_meld_list(old_melds)
            post_melds.append(
                {
                    "type": "peng",
                    "tiles": [tile, tile, tile],
                }
            )
            post_best = self._best_discard_options(
                post_hand, post_melds, missing_suit
            )
            post_shanten = int(post_best["shanten"])
            post_shape = self._shape_score(
                post_best["hand"], post_melds, missing_suit
            )

            accepted = False
            if post_shanten < current_shanten:
                accepted = True
            elif post_shanten == current_shanten and not seven_pairs:
                if current_shanten >= 2:
                    accepted = True
                elif current_shanten == 1:
                    accepted = post_shape >= current_shape + 16.0
                else:
                    current_wait = self._wait_info(
                        hand,
                        old_melds,
                        visible,
                        missing_suit,
                    )
                    post_wait = self._wait_info(
                        post_best["hand"],
                        post_melds,
                        visible,
                        missing_suit,
                    )
                    live_gain = int(post_wait.get("total_live", 0)) - int(
                        current_wait.get("total_live", 0)
                    )
                    point_gain = int(
                        post_wait.get("max_dianpao_points", 1)
                    ) - int(current_wait.get("max_dianpao_points", 1))
                    accepted = live_gain >= 2 or point_gain >= 4

            score = (
                -1000.0 * post_shanten
                + post_shape * 1.2
                + (8.0 if len(post_melds) >= 3 else 0.0)
            )
            candidates.append(
                {
                    "action": action,
                    "tile": tile,
                    "shanten": post_shanten,
                    "accepted": accepted,
                    "score": score,
                }
            )

        if not candidates:
            return None
        accepted = [candidate for candidate in candidates if candidate["accepted"]]
        if accepted:
            best_score = max(candidate["score"] for candidate in accepted)
            tied = [
                candidate["action"]
                for candidate in accepted
                if candidate["score"] >= best_score - 1e-9
            ]
            return self._rng.choice(tied)
        if pass_actions:
            return None
        return min(
            candidates,
            key=lambda candidate: (
                candidate["shanten"],
                -candidate["score"],
            ),
        )["action"]

    def _decide_hu(
        self,
        observation: PlayerObservation,
        actions: list[Action],
    ) -> Action | None:
        pass_actions = self._actions_of_type(
            observation.legal_actions, ActionType.PASS, "PASS"
        )
        active_count = len(get_active_opponents(observation))
        rule_context = observation.rule_context or {}
        pending = rule_context.get("pending_gang_discard")
        pending_seat = (
            pending.get("seat") if isinstance(pending, dict) else None
        )
        wall = int(observation.wall_remaining)

        evaluated: list[dict[str, Any]] = []
        for action in actions:
            metadata = (
                action.metadata if isinstance(action.metadata, dict) else {}
            )
            win_kind = str(metadata.get("win_kind", "zimo")).lower()
            tile = str(action.tiles[0]) if action.tiles else None
            hand = list(observation.hand)
            if win_kind in ("dianpao", "rob_gang") and tile:
                hand.append(tile)

            is_zimo = win_kind == "zimo"
            rob_gang = win_kind == "rob_gang"
            gang_shang_hua = bool(is_zimo and pending_seat is not None)
            gang_shang_pao = bool(
                win_kind == "dianpao" and pending_seat is not None
            )
            haidi = wall == 0
            tianhu = bool(is_zimo and not tile)

            try:
                raw = estimate_sichuan_win_points(
                    hand,
                    self._own_melds(observation),
                    is_zimo=is_zimo,
                    gang_shang_hua=gang_shang_hua,
                    gang_shang_pao=gang_shang_pao,
                    rob_gang=rob_gang,
                    haidi=haidi,
                    tianhu=tianhu,
                    dihu=False,
                )
                total_fan = int(raw.get("total_fan", 0))
                points = int(raw.get("points", 1))
            except (TypeError, ValueError, KeyError):
                total_fan = 0
                points = 1

            payout = points * active_count if is_zimo else points
            evaluated.append(
                {
                    "action": action,
                    "kind": win_kind,
                    "fan": total_fan,
                    "points": points,
                    "payout": payout,
                    "tile": tile,
                }
            )

        if not evaluated:
            return None
        best = max(
            evaluated,
            key=lambda item: (
                item["payout"],
                item["fan"],
                item["points"],
            ),
        )

        if (
            pass_actions
            and best["kind"] == "dianpao"
            and best["fan"] == 0
            and active_count >= 2
            and wall > 72
            and pending_seat is None
            and len(observation.hand) % 3 == 1
        ):
            visible = count_visible_public_tiles(observation)
            wait = self._wait_info(
                list(observation.hand),
                self._own_melds(observation),
                visible,
                self._my_missing_suit(observation),
            )
            if (
                int(wait.get("total_live", 0)) >= 6
                and int(wait.get("max_dianpao_points", 1)) >= 8
            ):
                return None

        return best["action"]
