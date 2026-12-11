"""Standard Simple (大众推倒胡 / 136张标准麻将) atomic rule components."""

from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.hand_eval import (
    can_win_hand,
    enumerate_standard_decompositions,
    is_seven_pairs,
)
from majiang.core.state import TableState
from majiang.core.tiles import (
    STANDARD_TILE_TYPES,
    SUIT_CODES,
    count_all_visible_tiles,
    is_suited_tile,
    sort_tiles,
    tile_rank,
    tile_suit,
)
from majiang.core.types import Action, ActionType
from majiang.rules.interfaces import WinValidatorComponent


class Tiles136Standard:
    """136 standard Mahjong tiles (W, T, B x 1..9 + 4 Winds + 3 Dragons, 4 copies each)."""

    name = "tiles_136_standard"
    candidate_tiles = STANDARD_TILE_TYPES

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}

    def build_wall(self, seed: int) -> list[str]:
        wall = [tile for tile in STANDARD_TILE_TYPES for _ in range(4)]
        rng = random.Random(seed)
        rng.shuffle(wall)
        return wall


class Standard3n2AndSevenPairsValidator:
    """Standard winning validator (3n+2 or 7 pairs, no missing-suit restriction)."""

    name = "standard_3n2_and_seven_pairs"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}

    def can_win(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        context: dict[str, Any],
    ) -> bool:
        return can_win_hand(hand, melds, missing_suit=None, allow_seven_pairs=True)


class StandardChiPengGangRules:
    """Standard 136-tile action rules: Chi (next seat only), Peng, Ming/An/Bu Gang, Hu."""

    name = "standard_chi_peng_gang"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}
        self.allow_chi: bool = bool(self.options.get("allow_chi", True))
        self.allow_multi_hu: bool = bool(self.options.get("allow_multi_hu", False))

    def get_self_turn_actions(
        self,
        state: TableState,
        seat: int,
        win_validator: WinValidatorComponent,
        *,
        drawn_tile: str | None = None,
        after_peng: bool = False,
    ) -> list[Action]:
        hand = state.hands[seat]
        melds = state.melds[seat]
        actions: list[Action] = []

        if not after_peng and win_validator.can_win(hand, melds, {}):
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.HU,
                    tiles=(drawn_tile,) if drawn_tile else (),
                    metadata={"win_kind": "zimo"},
                )
            )

        if len(state.wall) > 0:
            counts = Counter(hand)
            if not after_peng:
                for tile in sort_tiles(counts.keys()):
                    if counts[tile] == 4:
                        actions.append(
                            Action(
                                seat=seat,
                                action_type=ActionType.GANG_AN,
                                tiles=(tile, tile, tile, tile),
                            )
                        )
            for meld in melds:
                if meld.get("type") == "peng":
                    peng_tile = meld["tiles"][0]
                    if counts[peng_tile] >= 1:
                        actions.append(
                            Action(
                                seat=seat,
                                action_type=ActionType.GANG_BU,
                                tiles=(peng_tile,),
                            )
                        )

        for tile in sort_tiles(set(hand)):
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.DISCARD,
                    tiles=(tile,),
                )
            )

        return actions

    def _find_chi_actions(
        self, seat: int, hand: list[str], discard_seat: int, discard_tile: str
    ) -> list[Action]:
        if not self.allow_chi or not is_suited_tile(discard_tile):
            return []
        # Only the immediate next seat in turn order can Chi
        if seat != (discard_seat + 1) % 4:
            return []

        suit = tile_suit(discard_tile)
        rank = tile_rank(discard_tile)
        hand_set = set(hand)
        chi_actions: list[Action] = []

        patterns = [
            (rank - 2, rank - 1, (rank - 2, rank - 1, rank)),
            (rank - 1, rank + 1, (rank - 1, rank, rank + 1)),
            (rank + 1, rank + 2, (rank, rank + 1, rank + 2)),
        ]
        for r1, r2, seq in patterns:
            if 1 <= r1 <= 9 and 1 <= r2 <= 9:
                t1 = f"{r1}{suit}"
                t2 = f"{r2}{suit}"
                if t1 in hand_set and t2 in hand_set:
                    seq_tiles = tuple(f"{r}{suit}" for r in seq)
                    chi_actions.append(
                        Action(
                            seat=seat,
                            action_type=ActionType.CHI,
                            tiles=seq_tiles,
                            target_seat=discard_seat,
                            metadata={"consume": [t1, t2], "claim": discard_tile},
                        )
                    )
        return chi_actions

    def get_discard_response_actions(
        self,
        state: TableState,
        seat: int,
        discard_seat: int,
        discard_tile: str,
        win_validator: WinValidatorComponent,
        *,
        is_rob_gang: bool = False,
    ) -> list[Action]:
        hand = state.hands[seat]
        melds = state.melds[seat]
        missed_win_seats: set[int] = state.rule_state.get("missed_win_seats", set())

        actions: list[Action] = [Action(seat=seat, action_type=ActionType.PASS)]

        if seat not in missed_win_seats:
            test_hand = [*hand, discard_tile]
            if win_validator.can_win(test_hand, melds, {}):
                actions.append(
                    Action(
                        seat=seat,
                        action_type=ActionType.HU,
                        tiles=(discard_tile,),
                        target_seat=discard_seat,
                        metadata={"win_kind": "rob_gang" if is_rob_gang else "dianpao"},
                    )
                )

        if is_rob_gang:
            return actions

        cnt = hand.count(discard_tile)
        if cnt >= 3 and len(state.wall) > 0:
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.GANG_MING,
                    tiles=(discard_tile, discard_tile, discard_tile, discard_tile),
                    target_seat=discard_seat,
                )
            )
        if cnt >= 2:
            actions.append(
                Action(
                    seat=seat,
                    action_type=ActionType.PENG,
                    tiles=(discard_tile, discard_tile, discard_tile),
                    target_seat=discard_seat,
                )
            )

        actions.extend(self._find_chi_actions(seat, hand, discard_seat, discard_tile))
        return actions

    def resolve_responses(
        self, proposals: list[Action], discard_seat: int
    ) -> list[Action]:
        active = [a for a in proposals if a.action_type != ActionType.PASS]
        if not active:
            return []

        def _seat_order(act: Action) -> int:
            return (act.seat - discard_seat) % 4

        hus = sorted(
            (a for a in active if a.action_type == ActionType.HU), key=_seat_order
        )
        if hus:
            return hus if self.allow_multi_hu else [hus[0]]

        gangs = sorted(
            (a for a in active if a.action_type == ActionType.GANG_MING),
            key=_seat_order,
        )
        if gangs:
            return [gangs[0]]

        pengs = sorted(
            (a for a in active if a.action_type == ActionType.PENG), key=_seat_order
        )
        if pengs:
            return [pengs[0]]

        chis = sorted(
            (a for a in active if a.action_type == ActionType.CHI), key=_seat_order
        )
        if chis:
            return [chis[0]]

        return []


class SimpleFanScoring:
    """Standard simple fan scoring for 136-tile push-down Mahjong."""

    name = "simple_fan_scoring"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}
        self.base_score: int = int(self.options.get("base_score", 1))
        self.max_multiplier: int = int(self.options.get("max_fan", 16))

    def _transfer(
        self,
        state: TableState,
        from_seat: int,
        to_seat: int,
        amount: int,
        reason: str,
    ) -> dict[str, Any]:
        state.scores[from_seat] -= amount
        state.scores[to_seat] += amount
        rec = {
            "from_seat": from_seat,
            "to_seat": to_seat,
            "amount": amount,
            "reason": reason,
        }
        state.rule_state.setdefault("score_ledger", []).append(rec)
        return rec

    def score_gang(
        self,
        state: TableState,
        seat: int,
        gang_type: str,
        from_seat: int | None,
        tile: str,
    ) -> dict[str, Any]:
        transfers: list[dict[str, Any]] = []
        others = [s for s in range(4) if s != seat]
        if gang_type == "gang_ming" and from_seat is not None:
            transfers.append(
                self._transfer(state, from_seat, seat, 2 * self.base_score, "gang_ming")
            )
        elif gang_type == "gang_bu":
            for other in others:
                transfers.append(
                    self._transfer(state, other, seat, 1 * self.base_score, "gang_bu")
                )
        elif gang_type == "gang_an":
            for other in others:
                transfers.append(
                    self._transfer(state, other, seat, 2 * self.base_score, "gang_an")
                )
        rec = {"seat": seat, "gang_type": gang_type, "tile": tile, "transfers": transfers}
        state.rule_state.setdefault("gang_records", []).append(rec)
        return rec

    def evaluate_hand_fan(
        self,
        hand: list[str],
        melds: list[dict[str, Any]],
        extra_flags: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        extra_flags = extra_flags or {}
        all_tiles = list(count_all_visible_tiles(hand, melds).elements())
        suited_suits = {tile_suit(t) for t in all_tiles if tile_suit(t) in SUIT_CODES}
        has_honors = any(tile_suit(t) not in SUIT_CODES for t in all_tiles)

        is_qingyise = len(suited_suits) == 1 and not has_honors
        is_hunyise = len(suited_suits) == 1 and has_honors
        is_menqing = all(m.get("type") == "gang_an" for m in melds)

        candidates: list[tuple[int, list[dict[str, Any]]]] = []

        if is_seven_pairs(hand, melds):
            items: list[dict[str, Any]] = [{"name": "七对", "fan": 2}]
            if is_qingyise:
                items.append({"name": "清一色", "fan": 2})
            elif is_hunyise:
                items.append({"name": "混一色", "fan": 1})
            candidates.append((sum(x["fan"] for x in items), items))

        for decomp in enumerate_standard_decompositions(hand):
            items = []
            open_triplets = all(m.get("type") != "chi" for m in melds)
            concealed_triplets = all(u.kind == "triplet" for u in decomp.melds)
            if open_triplets and concealed_triplets:
                items.append({"name": "碰碰胡", "fan": 1})
            if is_qingyise:
                items.append({"name": "清一色", "fan": 2})
            elif is_hunyise:
                items.append({"name": "混一色", "fan": 1})
            if is_menqing and not items:
                items.append({"name": "门前清", "fan": 1})
            if not items:
                items.append({"name": "平胡", "fan": 0})
            candidates.append((sum(x["fan"] for x in items), items))

        if not candidates:
            fan_items = [{"name": "平胡", "fan": 0}]
        else:
            _best, fan_items = max(candidates, key=lambda x: x[0])

        fan_items = list(fan_items)
        if extra_flags.get("zimo"):
            fan_items.append({"name": "自摸", "fan": 1})
        if extra_flags.get("gang_shang_hua"):
            fan_items.append({"name": "杠上开花", "fan": 1})
        if extra_flags.get("rob_gang"):
            fan_items.append({"name": "抢杠胡", "fan": 1})

        total_fan = sum(x["fan"] for x in fan_items)
        multiplier = min(2**total_fan, self.max_multiplier)
        points = multiplier * self.base_score
        return {
            "total_fan": total_fan,
            "multiplier": multiplier,
            "points": points,
            "items": fan_items,
        }

    def score_win(
        self,
        state: TableState,
        winner_seat: int,
        win_tile: str,
        win_kind: str,
        from_seat: int | None,
        extra_flags: dict[str, Any],
    ) -> dict[str, Any]:
        hand = list(state.hands[winner_seat])
        if win_kind in ("dianpao", "rob_gang"):
            hand = [*hand, win_tile]

        flags = dict(extra_flags)
        if win_kind == "zimo":
            flags["zimo"] = True
        elif win_kind == "rob_gang":
            flags["rob_gang"] = True

        eval_res = self.evaluate_hand_fan(hand, state.melds[winner_seat], flags)
        points = eval_res["points"]
        transfers: list[dict[str, Any]] = []

        if win_kind == "zimo":
            for other in range(4):
                if other != winner_seat:
                    transfers.append(
                        self._transfer(state, other, winner_seat, points, "win_zimo")
                    )
        elif from_seat is not None:
            # Point-payer pays 2x base multiplier in standard push-down rules (or 1x for simplicity)
            transfers.append(
                self._transfer(
                    state, from_seat, winner_seat, points, f"win_{win_kind}"
                )
            )

        return {
            "winner_seat": winner_seat,
            "win_tile": win_tile,
            "win_kind": win_kind,
            "from_seat": from_seat,
            **eval_res,
            "transfers": transfers,
        }

    def score_exhaustive_draw(
        self,
        state: TableState,
        win_validator: WinValidatorComponent,
        candidate_tiles: tuple[str, ...],
    ) -> dict[str, Any]:
        # Standard push-down Mahjong: exhaustive draw has no score transfers (荒庄)
        return {"draw_type": "huang_zhuang", "transfers": []}


class SingleWinEndsRound:
    """Round ends immediately upon the first win or when the wall is exhausted."""

    name = "single_win_ends_round"

    def __init__(self, options: dict[str, Any] | None = None) -> None:
        self.options = options or {}

    def should_end_round(self, state: TableState) -> bool:
        winners = state.rule_state.get("winners", [])
        return len(winners) >= 1 or len(state.wall) == 0
