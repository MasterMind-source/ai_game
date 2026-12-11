from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.tiles import tile_suit, tile_rank
from majiang.core.hand_eval import estimate_shanten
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

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        if self._round_id != observation.round_id:
            self._round_id = observation.round_id
            self._state.clear()

        legal = observation.legal_actions
        if len(legal) == 1:
            return DecisionResult(action=legal[0], reasoning_summary=None)

        by: dict[str, list[Any]] = {}
        for act in legal:
            by.setdefault(self._action_name(act), []).append(act)

        hu = by.get("HU")
        if hu:
            return DecisionResult(action=self._choose_hu(hu), reasoning_summary=None)

        swap = by.get("SWAP_THREE")
        if swap:
            return DecisionResult(action=self._choose_swap(swap, observation), reasoning_summary=None)

        ding = by.get("DING_QUE")
        if ding:
            return DecisionResult(action=self._choose_ding(ding, observation), reasoning_summary=None)

        self_gangs = by.get("GANG_AN", []) + by.get("GANG_BU", [])
        if self_gangs:
            chosen = self._choose_self_gang(self_gangs, observation)
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)

        calls = by.get("PENG", []) + by.get("GANG_MING", [])
        if calls:
            chosen = self._choose_call(calls, observation)
            if chosen is not None:
                return DecisionResult(action=chosen, reasoning_summary=None)
            pass_acts = by.get("PASS")
            if pass_acts:
                return DecisionResult(action=pass_acts[0], reasoning_summary=None)

        discards = by.get("DISCARD")
        if discards:
            return DecisionResult(action=self._choose_discard(discards, observation), reasoning_summary=None)

        pass_acts = by.get("PASS")
        if pass_acts:
            return DecisionResult(action=pass_acts[0], reasoning_summary=None)

        return DecisionResult(action=legal[0], reasoning_summary=None)

    # ------------------------------------------------------------------
    # Basic helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _action_name(action: Any) -> str:
        at = getattr(action, "action_type", None)
        name = getattr(at, "name", None)
        if name:
            return str(name).upper()
        s = str(at)
        if "." in s:
            s = s.rsplit(".", 1)[-1]
        return s.upper()

    @staticmethod
    def _safe_suit(tile: Any) -> str:
        try:
            return tile_suit(tile)
        except Exception:
            return ""

    @staticmethod
    def _my_melds(obs: PlayerObservation) -> list[dict[str, Any]]:
        return list(obs.melds.get(obs.seat) or [])

    @staticmethod
    def _my_missing(obs: PlayerObservation) -> str | None:
        ding = obs.rule_context.get("ding_que") or {}
        return ding.get(obs.seat)

    @staticmethod
    def _meld_key(melds: list[dict[str, Any]] | None) -> tuple[Any, ...]:
        if not melds:
            return ()
        return tuple(
            (m.get("type"), tuple(m.get("tiles") or ()))
            for m in melds
        )

    def _sh(self, hand: list[str], melds: list[dict[str, Any]] | None, ms: str | None) -> int:
        cache = self._state.setdefault("sh_cache", {})
        key = (tuple(hand), self._meld_key(melds), ms)
        if key in cache:
            return cache[key]
        try:
            val = estimate_shanten(hand, melds=melds, missing_suit=ms)
        except Exception:
            val = 6
        if len(cache) > 20000:
            cache.clear()
        cache[key] = val
        return val

    @staticmethod
    def _remove_one(hand: list[str], tile: str) -> list[str]:
        out = list(hand)
        for i, x in enumerate(out):
            if x == tile:
                out.pop(i)
                break
        return out

    @staticmethod
    def _remove_n(hand: list[str], tile: str, n: int) -> list[str]:
        out: list[str] = []
        removed = 0
        for x in hand:
            if x == tile and removed < n:
                removed += 1
                continue
            out.append(x)
        return out

    @staticmethod
    def _pair_potential(hand: list[str]) -> int:
        counts = Counter(hand)
        return sum(v // 2 for v in counts.values())

    # ------------------------------------------------------------------
    # Hu / swap / ding-que
    # ------------------------------------------------------------------

    def _choose_hu(self, actions: list[Any]) -> Any:
        def priority(a: Any) -> int:
            meta = getattr(a, "metadata", None) or {}
            w = meta.get("win_kind")
            if w == "zimo":
                return 0
            if w == "rob_gang":
                return 1
            if w == "dianpao":
                return 2
            return 1

        return min(actions, key=priority)

    def _swap_tile_value(self, tile: str, counts: Counter[str], planned_missing: str) -> float:
        if tile == "BACK":
            return 100.0
        try:
            s = tile_suit(tile)
            r = tile_rank(tile)
        except Exception:
            return 100.0

        c = counts.get(tile, 0)
        tv = 8.0
        if c >= 3:
            tv += 30.0
        elif c == 2:
            tv += 16.0

        for d in (-2, -1, 1, 2):
            nr = r + d
            if 1 <= nr <= 9 and counts.get(f"{nr}{s}", 0) > 0:
                tv += 3.0 if abs(d) == 1 else 1.0

        if 3 <= r <= 7:
            tv += 2.0
        if r in (1, 9):
            tv -= 1.0
        if s == planned_missing:
            tv -= 8.0
        return tv

    def _choose_swap(self, actions: list[Any], obs: PlayerObservation) -> Any:
        hand = list(obs.hand)
        counts = Counter(hand)

        strengths: dict[str, float] = {}
        for s in ("W", "T", "B"):
            ranks: list[int] = []
            for t in hand:
                if self._safe_suit(t) == s:
                    try:
                        ranks.append(tile_rank(t))
                    except Exception:
                        pass
            rc = Counter(ranks)
            st = float(len(ranks) * 2)
            for v in rc.values():
                if v >= 3:
                    st += 14.0
                elif v == 2:
                    st += 8.0
            for r in range(1, 9):
                if rc.get(r, 0) and rc.get(r + 1, 0):
                    st += 3.0
                if rc.get(r, 0) and rc.get(r + 2, 0):
                    st += 1.0
            strengths[s] = st

        planned_missing = min(
            ("W", "T", "B"),
            key=lambda s: (
                strengths[s],
                sum(1 for t in hand if self._safe_suit(t) == s),
                s,
            ),
        )

        pre: list[tuple[float, int, Any]] = []
        for idx, a in enumerate(actions):
            tiles = list(getattr(a, "tiles", ()) or ())
            if len(tiles) != 3:
                continue

            v = 0.0
            for t in tiles:
                v += self._swap_tile_value(t, counts, planned_missing)

            meta = getattr(a, "metadata", None) or {}
            if meta.get("mode") == "same_suit" and meta.get("suit") != planned_missing:
                v += 5.0
            if meta.get("suit") == "MIX":
                v += 2.0

            pre.append((v, idx, a))

        if not pre:
            return actions[0]

        pre.sort(key=lambda x: (x[0], x[1]))
        return pre[0][2]

    def _suit_strength(self, hand: list[str], suit: str) -> float:
        ranks: list[int] = []
        for t in hand:
            if self._safe_suit(t) == suit:
                try:
                    ranks.append(tile_rank(t))
                except Exception:
                    pass

        rc = Counter(ranks)
        st = float(len(ranks) * 2)
        for v in rc.values():
            if v >= 3:
                st += 14.0
            elif v == 2:
                st += 8.0
        for r in range(1, 9):
            if rc.get(r, 0) and rc.get(r + 1, 0):
                st += 3.0
            if rc.get(r, 0) and rc.get(r + 2, 0):
                st += 1.0
        return st

    def _choose_ding(self, actions: list[Any], obs: PlayerObservation) -> Any:
        hand = list(obs.hand)
        my_melds = self._my_melds(obs)

        best: Any | None = None
        best_key: tuple[Any, ...] | None = None

        for a in actions:
            meta = getattr(a, "metadata", None) or {}
            suit = meta.get("suit")
            if not suit:
                tiles = list(getattr(a, "tiles", ()) or ())
                if tiles:
                    suit = self._safe_suit(tiles[0])
            if not suit:
                continue

            cnt = sum(1 for t in hand if self._safe_suit(t) == suit)
            sh = self._sh(hand, my_melds, suit)
            st = self._suit_strength(hand, suit)
            key = (sh, cnt, st, suit)

            if best_key is None or key < best_key:
                best_key = key
                best = a

        return best if best is not None else actions[0]

    # ------------------------------------------------------------------
    # Peng / gang decisions
    # ------------------------------------------------------------------

    def _replace_peng_with_gang(self, melds: list[dict[str, Any]], tile: str) -> list[dict[str, Any]] | None:
        out: list[dict[str, Any]] = []
        found = False
        for m in melds:
            if not found and m.get("type") == "peng":
                tiles = m.get("tiles") or ()
                if tile in tiles:
                    out.append({"type": "gang_bu", "tiles": [tile] * 4})
                    found = True
                    continue
            out.append(m)
        return out if found else None

    def _choose_self_gang(self, actions: list[Any], obs: PlayerObservation) -> Any | None:
        hand = list(obs.hand)
        my_melds = self._my_melds(obs)
        ms = self._my_missing(obs)
        cur_sh = self._sh(hand, my_melds, ms)
        pair_pot = self._pair_potential(hand)

        best: Any | None = None
        best_score = -1e18

        for a in actions:
            name = self._action_name(a)
            tiles = list(getattr(a, "tiles", ()) or ())
            if not tiles:
                continue

            t = tiles[0]
            if t == "BACK":
                continue

            s = self._safe_suit(t)
            if ms and s == ms:
                continue

            if name == "GANG_AN":
                n = 4
                meld_type = "gang_an"
                meld_len = 4
                points = 25.0
            elif name == "GANG_BU":
                n = 1
                meld_type = "gang_bu"
                meld_len = 4
                points = 10.0
            else:
                continue

            rem = self._remove_n(hand, t, n)

            if name == "GANG_BU":
                new_melds = self._replace_peng_with_gang(my_melds, t)
                if new_melds is None:
                    continue
            else:
                new_melds = list(my_melds) + [
                    {"type": meld_type, "tiles": [t] * meld_len}
                ]

            new_sh = self._sh(rem, new_melds, ms)
            score = (cur_sh - new_sh) * 100.0

            if new_sh <= 0:
                score += 80.0
            elif new_sh == 1:
                score += 30.0

            score += points

            if name == "GANG_AN" and pair_pot >= 5:
                score -= 70.0
            if name == "GANG_BU" and obs.wall_remaining <= 6:
                score -= 15.0
            if new_sh > cur_sh:
                score -= 120.0

            if score > best_score:
                best_score = score
                best = a

        return best if best_score > 0.0 else None

    def _choose_call(self, actions: list[Any], obs: PlayerObservation) -> Any | None:
        hand = list(obs.hand)
        my_melds = self._my_melds(obs)
        ms = self._my_missing(obs)
        cur_sh = self._sh(hand, my_melds, ms)
        pair_pot = self._pair_potential(hand)

        best: Any | None = None
        best_score = 0.0

        for a in actions:
            name = self._action_name(a)
            tiles = list(getattr(a, "tiles", ()) or ())
            if not tiles:
                continue

            t = tiles[0]
            if t == "BACK":
                continue

            s = self._safe_suit(t)
            if ms and s == ms:
                continue

            if name == "PENG":
                n = 2
                meld_type = "peng"
                meld_len = 3
                base_points = 5.0
            elif name == "GANG_MING":
                n = 3
                meld_type = "gang_ming"
                meld_len = 4
                base_points = 18.0
            else:
                continue

            rem = self._remove_n(hand, t, n)
            new_melds = list(my_melds) + [
                {"type": meld_type, "tiles": [t] * meld_len}
            ]

            new_sh = self._sh(rem, new_melds, ms)
            score = (cur_sh - new_sh) * 100.0

            if new_sh <= 0:
                score += 80.0
            elif new_sh == 1:
                score += 30.0

            score += base_points

            if name == "PENG" and pair_pot >= 5:
                score -= 40.0
            if new_sh > cur_sh:
                score -= 100.0
            if cur_sh <= 1 and new_sh <= cur_sh:
                score += 20.0

            if score > best_score:
                best_score = score
                best = a

        return best if best_score > 0.0 else None

    # ------------------------------------------------------------------
    # Discard decision
    # ------------------------------------------------------------------

    def _quick_discard_value(self, tile: str, counts: Counter[str], ms: str | None) -> float:
        if tile == "BACK":
            return 100.0
        try:
            s = tile_suit(tile)
            r = tile_rank(tile)
        except Exception:
            return 100.0

        if ms and s == ms:
            return -100.0

        v = 0.0
        c = counts.get(tile, 0)
        if c >= 3:
            v += 40.0
        elif c == 2:
            v += 18.0

        for d in (1, 2):
            for nr in (r - d, r + d):
                if 1 <= nr <= 9 and counts.get(f"{nr}{s}", 0) > 0:
                    v += 6.0 if d == 1 else 2.0

        if 3 <= r <= 7:
            v += 3.0
        if r in (1, 9):
            v -= 2.0

        return v

    def _rough_ukeire(self, hand: list[str], visible: Counter[str], ms: str | None) -> int:
        present: set[str] = set()
        suits: set[str] = set()

        for t in hand:
            if t == "BACK":
                continue
            present.add(t)
            s = self._safe_suit(t)
            if s:
                suits.add(s)

        total = 0
        for s in suits:
            if ms and s == ms:
                continue
            for r in range(1, 10):
                tile = f"{r}{s}"
                vc = visible.get(tile, 0)
                if vc >= 4:
                    continue

                useful = False
                for d in (-2, -1, 0, 1, 2):
                    nr = r + d
                    if 1 <= nr <= 9 and f"{nr}{s}" in present:
                        useful = True
                        break

                if useful:
                    total += 4 - vc

        return total

    def _tile_danger(
        self,
        tile: str,
        obs: PlayerObservation,
        visible: Counter[str],
        my_ms: str | None,
        active: list[int],
    ) -> float:
        if tile == "BACK":
            return 0.0

        try:
            s = tile_suit(tile)
            r = tile_rank(tile)
        except Exception:
            return 0.0

        total = 0.0
        ding = obs.rule_context.get("ding_que") or {}
        hand_counts = obs.rule_context.get("seat_hand_counts") or {}

        for opp in active:
            if opp == obs.seat:
                continue
            if ding.get(opp) == s:
                continue

            discards = obs.discards.get(opp) or []
            if tile in discards:
                continue

            vc = visible.get(tile, 0)
            if vc >= 4:
                continue

            base = 1.0
            if vc == 3:
                base = 0.35
            elif vc == 2:
                base = 0.7

            if r in (1, 9):
                base *= 0.7
            elif r in (3, 7):
                base *= 0.9

            mlen = len(obs.melds.get(opp) or [])
            if mlen >= 2:
                base *= 1.2
            if mlen >= 3:
                base *= 1.2

            if hand_counts.get(opp) == 1:
                base *= 2.0
            if obs.wall_remaining <= 20:
                base *= 1.25

            total += base

        return total

    def _choose_discard(self, actions: list[Any], obs: PlayerObservation) -> Any:
        hand = list(obs.hand)
        my_melds = self._my_melds(obs)
        ms = self._my_missing(obs)

        valid: list[Any] = []
        missing_valid: list[Any] = []

        for a in actions:
            tiles = list(getattr(a, "tiles", ()) or ())
            if not tiles:
                continue
            t = tiles[0]
            if t == "BACK":
                continue
            valid.append(a)
            if ms and self._safe_suit(t) == ms:
                missing_valid.append(a)

        if not valid:
            return actions[0]

        cands = missing_valid if missing_valid else valid
        if len(cands) == 1:
            return cands[0]

        if not missing_valid and len(cands) > 10:
            counts = Counter(hand)
            quick: list[tuple[float, int, Any]] = []
            for idx, a in enumerate(cands):
                t = a.tiles[0]
                q = self._quick_discard_value(t, counts, ms)
                quick.append((q, idx, a))
            quick.sort(key=lambda x: (x[0], x[1]))
            cands = [a for _, _, a in quick[:10]]

        visible = count_visible_public_tiles(obs)
        active = get_active_opponents(obs)

        wr = obs.wall_remaining
        defense = 0.0
        if wr <= 28:
            defense += 1.0
        if wr <= 16:
            defense += 1.5
        if wr <= 8:
            defense += 2.0
        if wr == 0:
            defense += 2.0

        pending = obs.rule_context.get("pending_gang_discard")
        if pending and pending.get("seat") == obs.seat:
            defense += 8.0

        best_act = cands[0]
        best_score = -1e18

        for a in cands:
            t = a.tiles[0]
            rem = self._remove_one(hand, t)
            sh = self._sh(rem, my_melds, ms)

            score = -float(sh) * 25.0

            if sh <= 0:
                if len(rem) % 3 == 1:
                    try:
                        info = evaluate_tenpai_waits(
                            rem,
                            my_melds,
                            visible,
                            missing_suit=ms,
                        )
                    except Exception:
                        info = {}

                    waits = info.get("waits") or []
                    live = info.get("total_live", 0) or 0
                    ez = info.get("expected_zimo_points", 0.0) or 0.0
                    ed = info.get("expected_dianpao_points", 0.0) or 0.0

                    score += (
                        1200.0
                        + len(waits) * 8.0
                        + live * 3.0
                        + ez * 2.0
                        + ed * 1.5
                    )
                else:
                    score += 800.0
            elif sh == 1:
                score += 350.0
                uke = self._rough_ukeire(rem, visible, ms)
                score += min(uke, 30) * 2.0
            elif sh == 2:
                score += 180.0
            else:
                score += max(0.0, 100.0 - sh * 15.0)

            danger = self._tile_danger(t, obs, visible, ms, active)
            danger_weight = defense * (1.4 if sh >= 2 else 1.0)
            score -= danger * danger_weight

            if score > best_score:
                best_score = score
                best_act = a

        return best_act
