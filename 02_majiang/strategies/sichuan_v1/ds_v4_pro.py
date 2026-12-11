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
    is_terminal_or_honor,
    sort_tiles,
    count_by_suit,
)
from majiang.core.hand_eval import estimate_shanten, find_waiting_tiles
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    get_active_opponents,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
)


_SUITS = ("W", "T", "B")


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    # ------------------------------------------------------------------ #
    # 主入口
    # ------------------------------------------------------------------ #
    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        try:
            rid = observation.round_id
        except Exception:
            rid = None
        if rid != self._round_id:
            self._round_id = rid
            self._state = {}
        chosen = None
        try:
            chosen = self._choose(observation)
        except Exception:
            chosen = None
        if chosen is None:
            la = list(getattr(observation, "legal_actions", []) or [])
            chosen = la[0] if la else None
        return DecisionResult(action=chosen, reasoning_summary=None)

    # ------------------------------------------------------------------ #
    # 分派
    # ------------------------------------------------------------------ #
    def _choose(self, obs: PlayerObservation):
        la = list(obs.legal_actions or [])
        n = len(la)
        if n == 0:
            return None
        if n == 1:
            return la[0]

        by_type: dict[Any, list[Action]] = {}
        for a in la:
            by_type.setdefault(a.action_type, []).append(a)

        if ActionType.SWAP_THREE in by_type:
            r = self._do_swap(obs, by_type[ActionType.SWAP_THREE])
            if r is not None:
                return r

        if ActionType.DING_QUE in by_type:
            r = self._do_ding(obs, by_type[ActionType.DING_QUE])
            if r is not None:
                return r

        if ActionType.HU in by_type:
            r = self._do_hu(obs, by_type[ActionType.HU], by_type.get(ActionType.PASS, []))
            if r is not None:
                return r

        gang_actions: list[Action] = []
        for at in (ActionType.GANG_AN, ActionType.GANG_MING, ActionType.GANG_BU):
            if at in by_type:
                gang_actions.extend(by_type[at])
        if gang_actions:
            r = self._do_gang(obs, gang_actions, by_type.get(ActionType.PASS, []))
            if r is not None:
                return r

        if ActionType.PENG in by_type:
            r = self._do_peng(obs, by_type[ActionType.PENG], by_type.get(ActionType.PASS, []))
            if r is not None:
                return r

        if ActionType.DISCARD in by_type:
            r = self._do_discard(obs, by_type[ActionType.DISCARD])
            if r is not None:
                return r

        if ActionType.PASS in by_type:
            return by_type[ActionType.PASS][0]

        return la[0]

    # ------------------------------------------------------------------ #
    # 工具
    # ------------------------------------------------------------------ #
    def _my_missing(self, obs: PlayerObservation):
        m = self._state.get("missing")
        if m in _SUITS:
            return m
        try:
            dq = obs.rule_context.get("ding_que", {}) or {}
            mv = dq.get(obs.seat)
        except Exception:
            mv = None
        if mv in _SUITS:
            self._state["missing"] = mv
            return mv
        return None

    def _tile_weight(self, t: str, cnt: Counter) -> float:
        try:
            s = tile_suit(t)
            r = tile_rank(t)
        except Exception:
            return 0.0
        w = 0.0
        n = cnt.get(t, 0)
        if n >= 2:
            w += 6.0
        if n >= 3:
            w += 8.0
        for d in (1, -1):
            nr = r + d
            if 1 <= nr <= 9:
                kk = f"{nr}{s}"
                if cnt.get(kk, 0):
                    w += 4.0
        for d in (2, -2):
            nr = r + d
            if 1 <= nr <= 9:
                kk = f"{nr}{s}"
                if cnt.get(kk, 0):
                    w += 1.5
        if 3 <= r <= 7:
            w += 0.5
        return w

    def _danger(self, tile: str, obs: PlayerObservation, visible, active) -> float:
        if not active:
            return 0.0
        try:
            if visible.get(tile, 0) >= 4:
                return 0.0
        except Exception:
            pass
        try:
            s = tile_suit(tile)
            r = tile_rank(tile)
        except Exception:
            return 0.0
        total = 0.0
        for opp in active:
            try:
                disc = obs.discards.get(opp, []) or []
            except Exception:
                disc = []
            if tile in disc:
                continue
            gen = False
            for d in (-3, 3):
                nr = r + d
                if 1 <= nr <= 9:
                    kt = f"{nr}{s}"
                    if kt in disc:
                        gen = True
                        break
            if gen:
                total += 0.35
            else:
                total += 1.0
            if 3 <= r <= 7:
                total += 0.4
        return total / float(max(1, len(active)))

    # ------------------------------------------------------------------ #
    # 换三张
    # ------------------------------------------------------------------ #
    def _do_swap(self, obs: PlayerObservation, swap_actions: list[Action]):
        if not swap_actions:
            return None
        hand = list(obs.hand)
        if len(hand) < 3:
            return swap_actions[0]
        cnt = Counter(hand)
        suit_cnt: dict[str, int] = {}
        for c in hand:
            try:
                s = tile_suit(c)
            except Exception:
                continue
            suit_cnt[s] = suit_cnt.get(s, 0) + 1

        def tval(t: str) -> float:
            try:
                s = tile_suit(t)
                r = tile_rank(t)
            except Exception:
                return 100.0
            w = 0.0
            nn = cnt.get(t, 0)
            if nn >= 2:
                w += 6.0
            if nn >= 3:
                w += 8.0
            for dd in (1, -1):
                nr = r + dd
                if 1 <= nr <= 9:
                    kk = f"{nr}{s}"
                    if cnt.get(kk, 0):
                        w += 4.0
            for dd in (2, -2):
                nr = r + dd
                if 1 <= nr <= 9:
                    kk = f"{nr}{s}"
                    if cnt.get(kk, 0):
                        w += 1.5
            if 3 <= r <= 7:
                w += 0.5
            return w

        cands: list[tuple[float, list[str]]] = []
        for s in _SUITS:
            tl = [c for c in hand if tile_suit(c) == s]
            if len(tl) < 3:
                continue
            vals = sorted([(tval(c), c) for c in tl], key=lambda x: x[0])
            pick = [c for _, c in vals[:3]]
            sc = sum(v for v, _ in vals[:3])
            L = len(tl)
            if L <= 3:
                sc -= 6.0
            elif L == 4:
                sc -= 3.0
            elif L == 5:
                sc -= 1.0
            cands.append((sc, pick))

        if not cands:
            return swap_actions[0]

        allv = sorted([(tval(c), c) for c in hand], key=lambda x: x[0])
        mixed = [c for _, c in allv[:3]]
        cands.append((sum(v for v, _ in allv[:3]) + 2.0, mixed))
        cands.sort(key=lambda x: x[0])

        lookup: dict[tuple, Action] = {}
        for a in swap_actions:
            tt = a.tiles
            if isinstance(tt, tuple) and len(tt) == 3:
                lookup[tuple(sorted(tt))] = a

        for _sc, pick in cands:
            key = tuple(sorted(pick))
            a = lookup.get(key)
            if a is not None:
                return a
        return swap_actions[0]

    # ------------------------------------------------------------------ #
    # 定缺
    # ------------------------------------------------------------------ #
    def _do_ding(self, obs: PlayerObservation, ding_actions: list[Action]):
        if not ding_actions:
            return None
        hand = list(obs.hand)
        if not hand:
            self._state["missing"] = (ding_actions[0].metadata or {}).get("suit")
            return ding_actions[0]

        best_key = None
        best_action = None
        for a in ding_actions:
            suit = (a.metadata or {}).get("suit")
            if suit not in _SUITS:
                continue
            try:
                cnt_s = sum(1 for c in hand if tile_suit(c) == suit)
            except Exception:
                cnt_s = 99
            try:
                s = estimate_shanten(hand, missing_suit=suit)
            except Exception:
                s = 99
            key = (s, cnt_s, self._rng.random())
            if best_key is None or key < best_key:
                best_key = key
                best_action = a
                self._state["missing"] = suit

        if best_action is not None:
            return best_action
        return ding_actions[0]

    # ------------------------------------------------------------------ #
    # 胡（含过胡判断）
    # ------------------------------------------------------------------ #
    def _do_hu(self, obs: PlayerObservation, hu_actions: list[Action], pass_actions: list[Action]):
        if not hu_actions:
            return None
        seat = obs.seat
        my_melds = list(obs.melds.get(seat, []) or [])
        missing = self._my_missing(obs)
        wall = int(obs.wall_remaining or 0)
        try:
            active = get_active_opponents(obs)
        except Exception:
            active = [x for x in range(4) if x != seat]
        k = max(1, len(active))
        try:
            pending = obs.rule_context.get("pending_gang_discard")
        except Exception:
            pending = None

        best_a = None
        best_pts = -1.0
        best_fan = 0
        best_kind = "dianpao"

        for a in hu_actions:
            meta = a.metadata or {}
            kind = meta.get("win_kind", "dianpao")
            hf = list(obs.hand)
            if kind in ("dianpao", "rob_gang"):
                tt = a.tiles
                if not tt:
                    continue
                try:
                    tp = tt[0]
                    if tp == "BACK":
                        continue
                    hf.append(tp)
                except Exception:
                    continue

            kw: dict[str, Any] = {}
            if kind == "dianpao":
                kw["is_zimo"] = False
            elif kind == "rob_gang":
                kw["rob_gang"] = True
            else:
                kw["is_zimo"] = True
            if wall == 0:
                kw["haidi"] = True
            if pending and pending.get("seat") != seat and kind == "dianpao":
                kw["gang_shang_pao"] = True

            try:
                info = estimate_sichuan_win_points(hf, my_melds, **kw)
            except Exception:
                info = {"points": 1, "total_fan": 0}
            pts = float(info.get("points") or 1)
            fan = int(info.get("total_fan") or 0)
            if pts > best_pts:
                best_pts = pts
                best_fan = fan
                best_a = a
                best_kind = kind

        if best_a is None:
            return hu_actions[0]

        # 过胡：仅极窄条件
        if best_kind == "dianpao" and best_fan <= 0 and len(active) >= 3 and wall > 55 and pass_actions:
            try:
                vis = count_visible_public_tiles(obs)
                waits = find_waiting_tiles(obs.hand, my_melds, missing_suit=missing)
                live = 0
                for w in waits:
                    if w == "BACK":
                        continue
                    live += max(0, 4 - int(vis.get(w, 0) or 0))
            except Exception:
                live = 0
            if live >= 10:
                return pass_actions[0]

        return best_a

    # ------------------------------------------------------------------ #
    # 杠
    # ------------------------------------------------------------------ #
    def _do_gang(self, obs: PlayerObservation, gang_actions: list[Action], pass_actions: list[Action]):
        hand = list(obs.hand)
        if not hand:
            return None
        my_melds = list(obs.melds.get(obs.seat, []) or [])
        missing = self._my_missing(obs)
        cnt = Counter(hand)
        try:
            cur_s = estimate_shanten(hand, my_melds, missing_suit=missing)
        except Exception:
            cur_s = 3
        pairs = sum(v // 2 for v in cnt.values())
        try:
            active = get_active_opponents(obs)
        except Exception:
            active = [x for x in range(4) if x != obs.seat]
        k = max(1, len(active))
        wall = int(obs.wall_remaining or 0)

        best_a = None
        best_val = -1e18

        for a in gang_actions:
            at = a.action_type
            tt = a.tiles
            if not tt:
                continue
            tile = tt[0]
            if tile == "BACK":
                continue
            try:
                if missing and tile_suit(tile) == missing:
                    continue
            except Exception:
                continue

            if at == ActionType.GANG_AN:
                if cnt.get(tile, 0) < 4:
                    continue
                if pairs >= 5:
                    continue
                h2 = list(hand)
                removed = 0
                while removed < 4:
                    if tile in h2:
                        h2.remove(tile)
                        removed += 1
                    else:
                        break
                if removed != 4:
                    continue
                nm = {"type": "gang_an", "tiles": [tile, tile, tile, tile]}
                try:
                    ns = estimate_shanten(h2, my_melds + [nm], missing_suit=missing)
                except Exception:
                    ns = cur_s
                if ns > cur_s + 0:
                    continue
                val = 60.0 + k * 6.0
                if wall <= 20:
                    val += 5.0
            elif at == ActionType.GANG_MING:
                if cnt.get(tile, 0) < 3:
                    continue
                if pairs >= 5:
                    continue
                h2 = list(hand)
                removed = 0
                while removed < 3:
                    if tile in h2:
                        h2.remove(tile)
                        removed += 1
                    else:
                        break
                if removed != 3:
                    continue
                nm = {"type": "gang_ming", "tiles": [tile, tile, tile, tile]}
                try:
                    ns = estimate_shanten(h2, my_melds + [nm], missing_suit=missing)
                except Exception:
                    ns = cur_s
                if ns > cur_s + 1:
                    continue
                val = 35.0
            elif at == ActionType.GANG_BU:
                if cnt.get(tile, 0) < 1:
                    continue
                val = 30.0 + k * 3.0
                if wall <= 12 and k >= 2:
                    val = -5.0
                if k <= 1:
                    val += 10.0
            else:
                continue

            val += self._rng.random() * 0.001
            if val > best_val:
                best_val = val
                best_a = a

        if best_a is None:
            if pass_actions:
                return pass_actions[0]
            return None
        return best_a

    # ------------------------------------------------------------------ #
    # 碰
    # ------------------------------------------------------------------ #
    def _do_peng(self, obs: PlayerObservation, peng_actions: list[Action], pass_actions: list[Action]):
        hand = list(obs.hand)
        if not hand:
            return None
        my_melds = list(obs.melds.get(obs.seat, []) or [])
        missing = self._my_missing(obs)
        cnt = Counter(hand)
        try:
            cur_s = estimate_shanten(hand, my_melds, missing_suit=missing)
        except Exception:
            cur_s = 3
        pairs = sum(v // 2 for v in cnt.values())
        try:
            active = get_active_opponents(obs)
        except Exception:
            active = [x for x in range(4) if x != obs.seat]
        k = max(1, len(active))
        wall = int(obs.wall_remaining or 0)

        best_a = None
        best_val = -1e18

        for a in peng_actions:
            tt = a.tiles
            if not tt:
                continue
            tile = tt[0]
            if tile == "BACK":
                continue
            try:
                if missing and tile_suit(tile) == missing:
                    continue
            except Exception:
                continue
            if cnt.get(tile, 0) < 2:
                continue
            if pairs >= 5:
                continue
            h2 = list(hand)
            removed = 0
            while removed < 2:
                if tile in h2:
                    h2.remove(tile)
                    removed += 1
                else:
                    break
            if removed != 2:
                continue
            nm = {"type": "peng", "tiles": [tile, tile, tile]}
            try:
                ns = estimate_shanten(h2, my_melds + [nm], missing_suit=missing)
            except Exception:
                ns = cur_s
            if ns > cur_s:
                continue

            val = 50.0 - float(ns) * 5.0
            if ns < cur_s:
                val += 25.0
            if pairs >= 4:
                val += 12.0

            suits = set()
            ok_qy = missing is not None
            for c in h2:
                try:
                    sc = tile_suit(c)
                except Exception:
                    continue
                if missing and sc == missing:
                    ok_qy = False
                    break
                suits.add(sc)
            if ok_qy:
                for m in my_melds:
                    for c in (m.get("tiles") or []):
                        if c == "BACK":
                            continue
                        try:
                            suits.add(tile_suit(c))
                        except Exception:
                            pass
                if len(suits) == 1:
                    val += 15.0

            if wall <= 10 and k >= 2:
                val -= 20.0
            val += self._rng.random() * 0.001
            if val > best_val:
                best_val = val
                best_a = a

        if best_a is None:
            if pass_actions:
                return pass_actions[0]
            return None
        return best_a

    # ------------------------------------------------------------------ #
    # 出牌（核心）
    # ------------------------------------------------------------------ #
    def _do_discard(self, obs: PlayerObservation, discard_actions: list[Action]):
        hand = list(obs.hand)
        if not hand:
            return discard_actions[0]
        by_tile: dict[str, Action] = {}
        for a in discard_actions:
            tt = a.tiles
            if tt and len(tt) >= 1:
                by_tile[tt[0]] = a
        if not by_tile:
            return discard_actions[0]

        seat = obs.seat
        my_melds = list(obs.melds.get(seat, []) or [])
        missing = self._my_missing(obs)
        try:
            visible = count_visible_public_tiles(obs)
        except Exception:
            visible = Counter()
        try:
            active = get_active_opponents(obs)
        except Exception:
            active = [x for x in range(4) if x != seat]
        k = max(1, len(active))
        wall = int(obs.wall_remaining or 0)
        try:
            pending = obs.rule_context.get("pending_gang_discard")
        except Exception:
            pending = None
        i_gang = bool(pending) and pending.get("seat") == seat

        # 1) 缺门牌必须打出
        if missing:
            forced = []
            for c in hand:
                try:
                    if tile_suit(c) == missing:
                        forced.append(c)
                except Exception:
                    continue
            if forced:
                best_t = None
                best_d = 1e18
                for t in forced:
                    if t not in by_tile:
                        continue
                    d = self._danger(t, obs, visible, active)
                    d += self._rng.random() * 1e-3
                    if d < best_d:
                        best_d = d
                        best_t = t
                if best_t is not None:
                    return by_tile[best_t]
                for t in forced:
                    if t in by_tile:
                        return by_tile[t]
                return discard_actions[0]

        # 2) 其他牌评估
        cnt = Counter(hand)
        cand = [t for t in set(hand) if t in by_tile]
        if not cand:
            return discard_actions[0]

        dweight = 0.0
        if wall <= 32:
            dweight = 3.0
        if wall <= 18:
            dweight = 9.0
        if wall <= 8:
            dweight = 15.0
        if i_gang:
            dweight = max(dweight, 22.0)

        results = []
        for t in cand:
            h2 = list(hand)
            try:
                h2.remove(t)
            except ValueError:
                continue
            try:
                s2 = estimate_shanten(h2, my_melds, missing_suit=missing)
            except Exception:
                s2 = 99
            results.append((t, s2, h2))
        if not results:
            return discard_actions[0]

        min_s = min(r[1] for r in results)
        top = [r for r in results if r[1] == min_s]

        best_t = None
        best_val = -1e18

        if min_s <= 0:
            for t, _s2, h2 in top:
                tl = 0
                ez = 1.0
                ep = 1.0
                try:
                    info = evaluate_tenpai_waits(h2, my_melds, visible, missing_suit=missing)
                    tl = int(info.get("total_live") or 0)
                    ez = float(info.get("expected_zimo_points") or 1.0)
                    ep = float(info.get("expected_dianpao_points") or 1.0)
                except Exception:
                    tl = 0

                suit_set = set()
                ok_qy = missing is not None
                for c in h2:
                    try:
                        sc = tile_suit(c)
                    except Exception:
                        continue
                    if missing and sc == missing:
                        ok_qy = False
                        break
                    suit_set.add(sc)
                qy = bool(ok_qy and len(suit_set) == 1)
                hero = 2.0 if qy else 1.0

                val = float(tl) * 1000.0 * hero
                val += ez * float(k) * 200.0 * hero
                val += ep * 60.0
                d = self._danger(t, obs, visible, active)
                val -= d * dweight * 120.0
                val += self._rng.random() * 0.001
                if val > best_val:
                    best_val = val
                    best_t = t
        else:
            for t, _s2, _h2 in top:
                w = self._tile_weight(t, cnt)
                d = self._danger(t, obs, visible, active)
                val = -w * 10.0 - d * dweight * 30.0
                val += self._rng.random() * 0.001
                if val > best_val:
                    best_val = val
                    best_t = t

        if best_t is None or best_t not in by_tile:
            best_t = top[0][0]
        a = by_tile.get(best_t)
        return a if a is not None else discard_actions[0]
