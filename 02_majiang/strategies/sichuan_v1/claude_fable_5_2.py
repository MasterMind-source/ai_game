from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy

from majiang.core.tiles import (
    SUIT_CODES,
    SUITED_TILE_TYPES,
    tile_suit,
    tile_rank,
    count_by_suit,
)
from majiang.core.hand_eval import estimate_shanten
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    get_active_opponents,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
)

_DANGER_BASE = {1: 0.9, 2: 1.5, 3: 2.3, 4: 2.9, 5: 3.2, 6: 2.9, 7: 2.3, 8: 1.5, 9: 0.9}


def _remove_tiles(hand: list[str], tile: str, n: int) -> list[str]:
    if n <= 0:
        return list(hand)
    out: list[str] = []
    need = n
    for t in hand:
        if need > 0 and t == tile:
            need -= 1
            continue
        out.append(t)
    return out


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    # ------------------------------------------------------------------ main

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        obs = observation
        try:
            if obs.round_id != self._round_id:
                self._round_id = obs.round_id
                self._state = {}
        except Exception:
            pass

        legal = obs.legal_actions
        if not legal:
            return DecisionResult(action=None, reasoning_summary=None)
        if len(legal) == 1:
            return DecisionResult(action=legal[0], reasoning_summary=None)

        groups: dict[Any, list[Any]] = {}
        for a in legal:
            groups.setdefault(a.action_type, []).append(a)

        try:
            if ActionType.SWAP_THREE in groups:
                return DecisionResult(
                    action=self._decide_swap_three(obs, groups[ActionType.SWAP_THREE]),
                    reasoning_summary=None,
                )
            if ActionType.DING_QUE in groups:
                return DecisionResult(
                    action=self._decide_ding_que(obs, groups[ActionType.DING_QUE]),
                    reasoning_summary=None,
                )
            if ActionType.HU in groups:
                act = self._decide_hu(obs, groups[ActionType.HU])
                if act is not None:
                    return DecisionResult(action=act, reasoning_summary=None)

            for gt in (ActionType.GANG_AN, ActionType.GANG_BU, ActionType.GANG_MING):
                if gt in groups:
                    act = self._decide_gang(obs, groups[gt], gt)
                    if act is not None:
                        return DecisionResult(action=act, reasoning_summary=None)

            if ActionType.PENG in groups:
                act = self._decide_peng(obs, groups[ActionType.PENG])
                if act is not None:
                    return DecisionResult(action=act, reasoning_summary=None)

            if ActionType.DISCARD in groups:
                act = self._decide_discard(obs, groups[ActionType.DISCARD])
                if act is not None:
                    return DecisionResult(action=act, reasoning_summary=None)

            if ActionType.PASS in groups:
                return DecisionResult(action=groups[ActionType.PASS][0], reasoning_summary=None)
        except Exception:
            pass

        return DecisionResult(action=legal[0], reasoning_summary=None)

    # ------------------------------------------------------------- helpers

    @staticmethod
    def _link_value(cnt: Counter, tile: str) -> float:
        s = tile_suit(tile)
        r = tile_rank(tile)
        v = 0.0
        for d, w in ((1, 1.0), (2, 0.45)):
            for rr in (r - d, r + d):
                if 1 <= rr <= 9:
                    v += w * cnt.get(f"{rr}{s}", 0)
        return v

    def _would_break_qing(
        self, hand: list[str], melds: list[dict], missing: str | None, tile: str
    ) -> bool:
        suits: Counter = Counter()
        for x in hand:
            if x == "BACK":
                continue
            suits[tile_suit(x)] += 1
        for m in melds:
            for x in (m.get("tiles") or ()):
                if x == "BACK":
                    continue
                suits[tile_suit(x)] += 1
        if missing:
            suits.pop(missing, None)
        nz = [s for s, c in suits.items() if c > 0]
        if len(nz) != 1:
            return False
        return nz[0] != tile_suit(tile)

    def _threat(self, obs: PlayerObservation, seat: int) -> float:
        t = 0.35
        try:
            melds = obs.melds.get(seat) or []
            t += 0.2 * min(len(melds), 3)
        except Exception:
            pass
        try:
            hc = ((obs.rule_context or {}).get("seat_hand_counts") or {}).get(seat)
            if hc is not None:
                if hc <= 1:
                    t = max(t, 1.1)
                elif hc <= 4:
                    t += 0.25
        except Exception:
            pass
        streak = 0
        try:
            for ev in reversed(obs.recent_public_actions or []):
                if not isinstance(ev, dict):
                    break
                es = ev.get("seat")
                et = ev.get("action") or ev.get("action_type") or ev.get("type")
                if et is None:
                    break
                if str(et).lower() not in ("discard", "dahai", "打牌", "play"):
                    if es == seat:
                        break
                    continue
                if es != seat:
                    continue
                if ev.get("tsumogiri"):
                    streak += 1
                else:
                    break
        except Exception:
            streak = 0
        t += 0.06 * min(streak, 5)
        return min(t, 1.4)

    def _max_threat(self, obs: PlayerObservation) -> float:
        m = 0.0
        try:
            for s in get_active_opponents(obs):
                if s == obs.seat:
                    continue
                m = max(m, self._threat(obs, s))
        except Exception:
            pass
        return m

    def _tile_danger(
        self,
        tile: str,
        obs: PlayerObservation,
        visible: Counter,
        active: list[int],
    ) -> float:
        if tile == "BACK":
            return 0.0
        s = tile_suit(tile)
        r = tile_rank(tile)
        ding = ((obs.rule_context or {}).get("ding_que") or {})
        base_rank = _DANGER_BASE[r]
        vis = visible.get(tile, 0)
        if vis >= 3:
            mult = 0.15
        elif vis == 2:
            mult = 0.5
        elif vis == 1:
            mult = 0.8
        else:
            mult = 1.0
        total = 0.0
        for seat in active:
            if seat == obs.seat:
                continue
            if ding.get(seat) == s:
                continue
            disc = obs.discards.get(seat) or []
            if tile in disc:
                continue
            b = base_rank * mult
            if 4 <= r <= 6:
                if f"{r - 3}{s}" in disc or f"{r + 3}{s}" in disc:
                    b *= 0.65
            total += b * self._threat(obs, seat)
        return total

    def _danger_weight(self, obs: PlayerObservation, sh: int) -> float:
        w = 0.9
        wr = obs.wall_remaining
        if wr <= 24:
            w += 0.5
        if wr <= 12:
            w += 0.8
        if wr <= 4:
            w += 1.0
        if wr <= 0:
            w += 1.5
        try:
            pg = (obs.rule_context or {}).get("pending_gang_discard")
            if pg and int(pg.get("seat", -1)) == obs.seat:
                w += 1.5
        except Exception:
            pass
        if sh >= 2:
            w += 0.4
        if sh >= 3:
            w += 0.4
        return w

    def _shape_bonus(self, rest: list[str], melds: list[dict], missing: str | None) -> float:
        b = 0.0
        suits: Counter = Counter()
        for x in rest:
            if x == "BACK":
                continue
            suits[tile_suit(x)] += 1
        for m in melds:
            for x in (m.get("tiles") or ()):
                if x == "BACK":
                    continue
                suits[tile_suit(x)] += 1
        if missing:
            suits.pop(missing, None)
        nz = [c for c in suits.values() if c > 0]
        if len(nz) == 1 and sum(nz) >= 8:
            b += 6.0
        cnt = Counter(rest)
        pairs = sum(1 for c in cnt.values() if c >= 2)
        if pairs >= 5:
            b += 2.5
        return b

    def _ukeire(
        self,
        rest: list[str],
        melds: list[dict],
        missing: str | None,
        visible: Counter,
        sh: int,
    ) -> int:
        cands: set[str] = set()
        for t in rest:
            if t == "BACK":
                continue
            s = tile_suit(t)
            r = tile_rank(t)
            for d in (-2, -1, 0, 1, 2):
                rr = r + d
                if 1 <= rr <= 9:
                    u = f"{rr}{s}"
                    if missing and s == missing:
                        continue
                    cands.add(u)
        total = 0
        for u in cands:
            left = 4 - visible.get(u, 0)
            if left <= 0:
                continue
            try:
                sh2 = estimate_shanten(rest + [u], melds, missing_suit=missing)
            except Exception:
                continue
            if sh2 < sh:
                total += left
        return total

    # ----------------------------------------------------------- swap three

    def _decide_swap_three(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand)
        cnt = Counter(hand)
        suit_counts = count_by_suit(hand)
        min_suit_count = min(suit_counts.get(s, 0) for s in SUIT_CODES)

        best = None
        best_score = -1e18
        for a in acts:
            tiles = [t for t in (a.tiles or ()) if t != "BACK"]
            if len(tiles) != 3:
                continue
            sc = Counter(tile_suit(t) for t in tiles)
            link = sum(self._link_value(cnt, t) for t in tiles)
            score = -link
            if len(sc) == 1:
                s = next(iter(sc))
                n = suit_counts.get(s, 0)
                score += 3.0
                if n <= 4:
                    score += 3.0
                if n == min_suit_count:
                    score += 1.5
            for t in tiles:
                if tile_rank(t) in (1, 9):
                    score += 0.4
                if cnt.get(t, 0) >= 2:
                    score -= 2.0 * (cnt.get(t, 0) - 1)
            if score > best_score:
                best_score = score
                best = a
        return best if best is not None else acts[0]

    # ------------------------------------------------------------- ding que

    def _decide_ding_que(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand)
        cnt = Counter(hand)
        suit_counts = count_by_suit(hand)

        best = None
        best_score = -1e18
        for a in acts:
            md = a.metadata or {}
            suit = md.get("suit")
            if not suit and a.tiles:
                try:
                    suit = tile_suit(a.tiles[0])
                except Exception:
                    suit = None
            if not suit or suit not in SUIT_CODES:
                continue
            tiles = [t for t in hand if tile_suit(t) == suit]
            n = len(tiles)
            q = 0.0
            for t in tiles:
                q += self._link_value(cnt, t)
                if cnt.get(t, 0) >= 2:
                    q += 1.5
            score = -n * 10.0 - q
            if score > best_score:
                best_score = score
                best = a
        if best is not None:
            return best

        target = min(SUIT_CODES, key=lambda x: suit_counts.get(x, 0))
        for a in acts:
            if (a.metadata or {}).get("suit") == target:
                return a
        return acts[0]

    # ------------------------------------------------------------------- hu

    def _decide_hu(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        melds = list(obs.melds.get(obs.seat) or [])
        wall0 = obs.wall_remaining <= 0
        best = None
        best_pts = -1.0
        for a in acts:
            md = a.metadata or {}
            wk = md.get("win_kind", "dianpao")
            hand = list(obs.hand)
            if wk != "zimo":
                if a.tiles:
                    hand = hand + [a.tiles[0]]
            try:
                info = estimate_sichuan_win_points(
                    hand,
                    melds,
                    is_zimo=(wk == "zimo"),
                    rob_gang=(wk == "rob_gang"),
                    haidi=wall0,
                )
                pts = float(info.get("points", 1.0))
            except Exception:
                pts = 1.0
            if pts > best_pts:
                best_pts = pts
                best = a
        return best

    # ----------------------------------------------------------------- gang

    def _decide_gang(self, obs: PlayerObservation, acts: list[Any], gtype: Any) -> Any:
        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat) or [])
        rc = obs.rule_context or {}
        missing = (rc.get("ding_que") or {}).get(obs.seat)
        cnt = Counter(hand)
        try:
            base_sh = estimate_shanten(hand, melds, missing_suit=missing)
        except Exception:
            base_sh = 6
        pairs = sum(1 for c in cnt.values() if c >= 2)
        seven_ok = pairs >= 5 and len(cnt) >= 6 and base_sh <= 1
        wr = obs.wall_remaining

        for a in acts:
            if not a.tiles:
                continue
            t = a.tiles[0]
            if t == "BACK":
                continue
            if missing and tile_suit(t) == missing:
                continue

            if gtype == ActionType.GANG_AN:
                if seven_ok:
                    continue
                if self._would_break_qing(hand, melds, missing, t):
                    continue
                rest = _remove_tiles(hand, t, 4)
                melds2 = melds + [{"type": "gang_an", "tiles": [t, t, t, t]}]
                try:
                    sh2 = estimate_shanten(rest, melds2, missing_suit=missing)
                except Exception:
                    sh2 = base_sh + 1
                if sh2 <= base_sh:
                    return a

            elif gtype == ActionType.GANG_MING:
                if seven_ok:
                    continue
                if self._would_break_qing(hand, melds, missing, t):
                    continue
                rest = _remove_tiles(hand, t, 3)
                melds2 = melds + [{"type": "gang_ming", "tiles": [t, t, t, t]}]
                try:
                    sh2 = estimate_shanten(rest, melds2, missing_suit=missing)
                except Exception:
                    sh2 = base_sh + 1
                if sh2 <= base_sh:
                    return a

            else:  # GANG_BU
                if wr <= 8 and self._max_threat(obs) > 0.8:
                    continue
                return a
        return None

    # ----------------------------------------------------------------- peng

    def _decide_peng(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat) or [])
        rc = obs.rule_context or {}
        missing = (rc.get("ding_que") or {}).get(obs.seat)
        cnt = Counter(hand)
        try:
            base_sh = estimate_shanten(hand, melds, missing_suit=missing)
        except Exception:
            base_sh = 6
        pairs = sum(1 for c in cnt.values() if c >= 2)
        seven_ok = pairs >= 5 and len(cnt) >= 6 and base_sh <= 1

        best = None
        best_key: tuple | None = None
        for a in acts:
            if not a.tiles:
                continue
            t = a.tiles[0]
            if t == "BACK":
                continue
            if missing and tile_suit(t) == missing:
                continue
            if self._would_break_qing(hand, melds, missing, t):
                continue
            rest = _remove_tiles(hand, t, 2)
            melds2 = melds + [{"type": "peng", "tiles": [t, t, t]}]
            try:
                sh2 = estimate_shanten(rest, melds2, missing_suit=missing)
            except Exception:
                sh2 = base_sh + 1
            if sh2 > base_sh:
                continue
            if seven_ok and sh2 >= base_sh:
                continue
            if sh2 == base_sh and not (len(melds) >= 1 or pairs >= 3):
                continue
            key = (-sh2, len(melds))
            if best_key is None or key < best_key:
                best_key = key
                best = a
        return best

    # -------------------------------------------------------------- discard

    def _decide_discard(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand)
        melds = list(obs.melds.get(obs.seat) or [])
        rc = obs.rule_context or {}
        missing = (rc.get("ding_que") or {}).get(obs.seat)
        active = get_active_opponents(obs)

        cand: list[tuple[str, Any]] = []
        seen: set[str] = set()
        for a in acts:
            if not a.tiles:
                continue
            t = a.tiles[0]
            if t == "BACK" or t in seen:
                continue
            seen.add(t)
            cand.append((t, a))
        if not cand:
            return acts[0]
        if len(cand) == 1:
            return cand[0][1]

        if missing:
            ms = [c for c in cand if tile_suit(c[0]) == missing]
            if ms:
                cand = ms
                if len(cand) == 1:
                    return cand[0][1]

        visible = count_visible_public_tiles(obs)

        items: list[tuple[int, str, Any, list[str]]] = []
        for t, a in cand:
            rest = list(hand)
            try:
                rest.remove(t)
            except ValueError:
                continue
            try:
                sh = estimate_shanten(rest, melds, missing_suit=missing)
            except Exception:
                sh = 6
            items.append((sh, t, a, rest))
        if not items:
            return cand[0][1]

        items.sort(key=lambda x: x[0])
        best_sh = items[0][0]
        pool = [it for it in items if it[0] == best_sh]
        if best_sh == 0:
            pool = pool[:5]
        else:
            pool = pool[:4]

        danger_w = self._danger_weight(obs, best_sh)
        best_item = None
        best_val = -1e18
        for sh, t, a, rest in pool:
            if sh == 0:
                try:
                    info = evaluate_tenpai_waits(
                        rest, melds, visible, missing_suit=missing
                    )
                    live = float(info.get("total_live", 0) or 0)
                    ed = float(info.get("expected_dianpao_points", 0.0) or 0.0)
                    ez = float(info.get("expected_zimo_points", 0.0) or 0.0)
                except Exception:
                    live, ed, ez = 0.0, 0.0, 0.0
                val = live * 1.0 + ed * 1.6 + ez * 0.9
                if live <= 0.0:
                    val -= 5.0
                val += self._shape_bonus(rest, melds, missing) * 0.5
            else:
                val = self._ukeire(rest, melds, missing, visible, sh) * 0.8
                val += self._shape_bonus(rest, melds, missing)

            d = self._tile_danger(t, obs, visible, active)
            val -= d * danger_w
            val += self._rng.random() * 1e-6

            if val > best_val:
                best_val = val
                best_item = a

        if best_item is None:
            return cand[0][1]
        return best_item
