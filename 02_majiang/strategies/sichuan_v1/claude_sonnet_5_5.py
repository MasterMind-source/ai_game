from __future__ import annotations

import random
from collections import Counter
from typing import Any, Optional

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy

from majiang.core.tiles import SUIT_CODES, SUITED_TILE_TYPES, tile_rank, tile_suit
from majiang.core.hand_eval import estimate_shanten, is_seven_pairs
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
    get_active_opponents,
)


def _atype(at: Any) -> str:
    n = getattr(at, "name", None)
    if isinstance(n, str):
        return n
    return str(at)


def _suit_safe(t: Any) -> Optional[str]:
    try:
        return tile_suit(t)
    except Exception:
        return None


def _rank_safe(t: Any) -> Optional[int]:
    try:
        return tile_rank(t)
    except Exception:
        return None


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    _GANG_KEYS = ("GANG_AN", "GANG_BU", "GANG_MING")

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}
        self._reset_state()

    # ------------------------------------------------------------------ state

    def _reset_state(self) -> None:
        self._state = {"shc": {}}

    def _cache(self) -> dict:
        c = self._state.get("shc")
        if c is None:
            c = {}
            self._state["shc"] = c
        return c

    # ------------------------------------------------------------- shanten IO

    def _meld_sig(self, melds: Any) -> tuple:
        if not melds:
            return ()
        out = []
        for m in melds:
            try:
                t = m.get("type", "?")
                tl = m.get("tiles") or ()
                out.append((str(t), tuple(sorted(tl))))
            except Exception:
                out.append(("?", ()))
        out.sort()
        return tuple(out)

    def _sh_direct(self, hand: list[str], melds: Any, ms: Optional[str]) -> int:
        c = self._cache()
        if len(c) > 40000:
            c.clear()
        key = (tuple(sorted(hand)), self._meld_sig(melds), ms, 1)
        v = c.get(key)
        if v is None:
            try:
                v = estimate_shanten(hand, melds, missing_suit=ms)
            except Exception:
                v = 4
            c[key] = v
        return v

    def _sh(self, hand: list[str], melds: Any, ms: Optional[str]) -> int:
        if len(hand) % 3 == 1:
            return self._sh_direct(hand, melds, ms)
        c = self._cache()
        if len(c) > 40000:
            c.clear()
        key = (tuple(sorted(hand)), self._meld_sig(melds), ms, 2)
        v = c.get(key)
        if v is not None:
            return v
        best = 99
        seen = set()
        for t in hand:
            if t in seen:
                continue
            seen.add(t)
            h2 = list(hand)
            h2.remove(t)
            s = self._sh_direct(h2, melds, ms)
            if s < best:
                best = s
        if best == 99:
            best = 4
        c[key] = best
        return best

    def _sevens_primary(self, hand: list[str], melds: Any, ms: Optional[str]) -> bool:
        if melds:
            return False
        try:
            s1 = estimate_shanten(hand, None, missing_suit=ms)
            s2 = estimate_shanten(
                hand,
                None,
                missing_suit=ms,
                allow_seven_pairs=False,
                allow_dragon_seven_pairs=False,
            )
        except Exception:
            return False
        return s1 < s2

    # ---------------------------------------------------------------- helpers

    def _my_melds(self, obs: PlayerObservation) -> list[dict[str, Any]]:
        try:
            raw = obs.melds.get(obs.seat) or []
        except Exception:
            return []
        out: list[dict[str, Any]] = []
        for m in raw:
            try:
                out.append({"type": m.get("type"), "tiles": list(m.get("tiles") or [])})
            except Exception:
                continue
        return out

    def _my_missing(self, obs: PlayerObservation) -> Optional[str]:
        rc = obs.rule_context or {}
        dq = rc.get("ding_que") or {}
        try:
            s = dq.get(obs.seat)
        except Exception:
            return None
        return s if s in ("W", "T", "B") else None

    def _keep_value(self, tile: str, cats: Counter) -> float:
        s = _suit_safe(tile)
        r = _rank_safe(tile)
        if s is None or r is None:
            return 0.0
        v = 3.2 * (cats.get(tile, 0) - 1)
        for d in (-2, -1, 1, 2):
            nr = r + d
            if 1 <= nr <= 9:
                w = 1.7 if abs(d) == 1 else 0.8
                v += w * cats.get("%d%s" % (nr, s), 0)
        if r == 1 or r == 9:
            v -= 0.5
        return v

    # -------------------------------------------------------------- main flow

    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        obs = observation
        rid = getattr(obs, "round_id", None)
        if rid != self._round_id:
            self._round_id = rid
            self._reset_state()

        legal = list(getattr(obs, "legal_actions", None) or [])
        if not legal:
            return DecisionResult(action=None, reasoning_summary=None)
        if len(legal) == 1:
            return DecisionResult(action=legal[0], reasoning_summary=None)

        groups: dict[str, list[Action]] = {}
        for a in legal:
            groups.setdefault(_atype(a.action_type), []).append(a)

        chosen = None
        try:
            chosen = self._dispatch(obs, groups)
        except Exception:
            chosen = None

        if chosen is None:
            chosen = legal[0]
        else:
            ok = False
            for a in legal:
                if a is chosen:
                    ok = True
                    break
            if not ok:
                chosen = legal[0]
        return DecisionResult(action=chosen, reasoning_summary=None)

    def _dispatch(self, obs: PlayerObservation, groups: dict[str, list[Action]]):
        if "SWAP_THREE" in groups:
            return self._decide_swap_three(obs, groups["SWAP_THREE"])
        if "DING_QUE" in groups:
            return self._decide_ding_que(obs, groups["DING_QUE"])
        if "HU" in groups:
            act = self._decide_hu(obs, groups["HU"])
            if act is not None:
                return act
        for key in self._GANG_KEYS:
            if key in groups:
                act = self._decide_gang(obs, groups[key], key)
                if act is not None:
                    return act
        if "PENG" in groups:
            act = self._decide_peng(obs, groups["PENG"])
            if act is not None:
                return act
        if "DISCARD" in groups:
            return self._decide_discard(obs, groups["DISCARD"])
        if "PASS" in groups:
            return groups["PASS"][0]
        for key, lst in groups.items():
            if lst:
                return lst[0]
        return None

    # ------------------------------------------------------------- swap three

    def _swap_score(self, tiles: list[str], hand: list[str], cats: Counter) -> float:
        give = 0.0
        for t in tiles:
            give += self._keep_value(t, cats)
        rem = Counter(cats)
        for t in tiles:
            if rem[t] > 0:
                rem[t] -= 1
        after: dict[str, int] = {}
        for t, c in rem.items():
            if c > 0:
                s = _suit_safe(t)
                if s is None:
                    continue
                after[s] = after.get(s, 0) + c
        given: set[str] = set()
        for t in tiles:
            s = _suit_safe(t)
            if s is not None:
                given.add(s)

        sc = -2.2 * give
        if len(given) == 1:
            s = next(iter(given))
            left = after.get(s, 0)
            if left == 0:
                sc += 9.0
            elif left <= 2:
                sc += 3.2
            elif left <= 4:
                sc += 0.6
        for s in given:
            sc += (4 - after.get(s, 0)) * 0.25
        return sc

    def _decide_swap_three(self, obs: PlayerObservation, acts: list[Action]):
        hand = list(obs.hand or [])
        cats = Counter(hand)
        best = None
        best_sc = -1e18
        for a in acts:
            tl = list(a.tiles or ())
            if len(tl) != 3:
                continue
            sc = self._swap_score(tl, hand, cats)
            if sc > best_sc:
                best_sc = sc
                best = a
        return best if best is not None else acts[0]

    # ---------------------------------------------------------------- ding que

    def _decide_ding_que(self, obs: PlayerObservation, acts: list[Action]):
        hand = list(obs.hand or [])
        cats = Counter(hand)
        best = None
        best_sc = -1e18
        for a in acts:
            md = a.metadata or {}
            s = md.get("suit")
            if s not in SUIT_CODES:
                continue
            cnt = 0
            val = 0.0
            for t in hand:
                if _suit_safe(t) == s:
                    cnt += 1
                    val += self._keep_value(t, cats)
            sc = -2.0 * cnt - 1.6 * val
            if cnt == 0:
                sc += 4.0
            if sc > best_sc:
                best_sc = sc
                best = a
        return best if best is not None else acts[0]

    # --------------------------------------------------------------------- hu

    def _decide_hu(self, obs: PlayerObservation, acts: list[Action]):
        rc = obs.rule_context or {}
        pg = rc.get("pending_gang_discard")
        melds = self._my_melds(obs)
        active = get_active_opponents(obs)
        k = max(1, len(active))
        wr = int(obs.wall_remaining or 0)

        best = None
        best_tot = -1.0
        best_fan = 0
        best_kind = "zimo"

        for a in acts:
            md = a.metadata or {}
            kind = md.get("win_kind") or "zimo"
            t = a.tiles[0] if a.tiles else None
            hand = list(obs.hand or [])
            if kind in ("dianpao", "rob_gang") and t is not None:
                hand.append(t)
            gsh = bool(pg and pg.get("seat") == obs.seat)
            gsp = bool(pg and pg.get("seat") != obs.seat and kind == "dianpao")
            try:
                info = estimate_sichuan_win_points(
                    hand,
                    melds,
                    is_zimo=(kind == "zimo"),
                    gang_shang_hua=gsh,
                    gang_shang_pao=gsp,
                    rob_gang=(kind == "rob_gang"),
                    haidi=(wr == 0),
                )
            except Exception:
                info = {"total_fan": 0, "points": 1}
            try:
                pts = float(info.get("points", 1))
                fan = int(info.get("total_fan", 0))
            except Exception:
                pts, fan = 1.0, 0
            tot = pts * k if kind == "zimo" else pts
            if tot > best_tot:
                best_tot = tot
                best = a
                best_fan = fan
                best_kind = kind

        if best is None:
            return acts[0]
        if self._should_pass_hu(obs, best_kind, best_fan, k, pg, wr, melds):
            return None
        return best

    def _should_pass_hu(
        self,
        obs: PlayerObservation,
        kind: str,
        fan: int,
        k: int,
        pg: Any,
        wr: int,
        melds: list[dict[str, Any]],
    ) -> bool:
        if kind != "dianpao":
            return False
        if fan > 0:
            return False
        if pg is not None:
            return False
        if wr <= 46:
            return False
        if k < 3:
            return False
        ms = self._my_missing(obs)
        hand = list(obs.hand or [])
        if len(hand) % 3 != 1:
            return False
        try:
            visible = count_visible_public_tiles(obs)
            info = evaluate_tenpai_waits(hand, melds, visible, ms)
            live = int(info.get("total_live", 0) or 0)
            ez = float(info.get("expected_zimo_points", 0.0) or 0.0)
        except Exception:
            return False
        if live < 7:
            return False
        if ez < 2.0:
            return False
        return self._rng.random() < 0.5

    # ------------------------------------------------------------------- gang

    def _decide_gang(self, obs: PlayerObservation, acts: list[Action], kind: str):
        ms = self._my_missing(obs)
        melds = self._my_melds(obs)
        hand = list(obs.hand or [])
        k = max(1, len(get_active_opponents(obs)))
        wr = int(obs.wall_remaining or 0)

        try:
            s_now = self._sh(hand, melds, ms)
        except Exception:
            s_now = 4

        if kind == "GANG_AN":
            sevens = self._sevens_primary(hand, melds, ms)
        else:
            sevens = False

        ctx = None
        if kind == "GANG_BU":
            try:
                ctx = self._build_ctx(obs)
            except Exception:
                ctx = None

        if kind == "GANG_AN":
            need = 4
        elif kind == "GANG_MING":
            need = 3
        else:
            need = 1

        if kind == "GANG_AN":
            base_gain = 2.0 * k
        elif kind == "GANG_BU":
            base_gain = 1.0 * k + 2.0
        else:
            base_gain = 2.0 + 2.0

        best = None
        best_sc = 0.0

        for a in acts:
            tl = list(a.tiles or ())
            if not tl:
                continue
            t = tl[0]
            ts = _suit_safe(t)
            if ts is None:
                continue
            if ms and ts == ms:
                continue
            if hand.count(t) < need:
                continue

            if kind == "GANG_BU" and ctx is not None:
                maxth = 0.0
                for s in ctx["active"]:
                    th = ctx["threat"].get(s, 0.0)
                    if th > maxth:
                        maxth = th
                if maxth > 1.6 and wr <= 30:
                    continue
                opp_info = ctx["mode"]
                risky = False
                for s in ctx["active"]:
                    inf = opp_info.get(s)
                    if not inf:
                        continue
                    if inf.get("missing") and ts == inf["missing"]:
                        continue
                    if t in inf["disc"]:
                        continue
                    if ctx["visible"].get(t, 0) >= 3:
                        continue
                    if ctx["threat"].get(s, 0.0) >= 1.3:
                        risky = True
                        break
                if risky and wr <= 24:
                    continue

            h2 = list(hand)
            ok = True
            for _ in range(need):
                if t in h2:
                    h2.remove(t)
                else:
                    ok = False
                    break
            if not ok:
                continue

            nm = [{"type": m.get("type"), "tiles": list(m.get("tiles") or [])} for m in melds]
            if kind == "GANG_BU":
                done = False
                for m in nm:
                    if m.get("type") == "peng" and m.get("tiles") and m["tiles"][0] == t:
                        m["type"] = "gang_bu"
                        m["tiles"] = [t, t, t, t]
                        done = True
                        break
                if not done:
                    nm.append({"type": "gang_bu", "tiles": [t, t, t, t]})
            elif kind == "GANG_AN":
                nm.append({"type": "gang_an", "tiles": [t, t, t, t]})
            else:
                nm.append({"type": "gang_ming", "tiles": [t, t, t, t]})

            try:
                s_after = self._sh(h2, nm, ms)
            except Exception:
                s_after = s_now + 3

            diff = s_after - s_now
            sc = base_gain - 4.5 * diff + 2.0
            if diff <= 0:
                sc += 3.0
                if diff < 0:
                    sc += 8.0 * (-diff)
            if kind == "GANG_AN" and sevens and diff >= 0:
                sc -= 8.0
            if wr <= 0:
                sc -= 2.0
            if sc > best_sc:
                best_sc = sc
                best = a

        if best is None or best_sc <= 0.0:
            return None
        return best

    # ------------------------------------------------------------------- peng

    def _decide_peng(self, obs: PlayerObservation, acts: list[Action]):
        ms = self._my_missing(obs)
        melds = self._my_melds(obs)
        hand = list(obs.hand or [])
        try:
            s_now = self._sh(hand, melds, ms)
        except Exception:
            return None

        sevens = self._sevens_primary(hand, melds, ms)
        ms_left = 0
        if ms:
            for t in hand:
                if _suit_safe(t) == ms:
                    ms_left += 1

        best = None
        best_sc = 0.0
        for a in acts:
            tl = list(a.tiles or ())
            if not tl:
                continue
            t = tl[0]
            ts = _suit_safe(t)
            if ts is None:
                continue
            if ms and ts == ms:
                continue
            if hand.count(t) < 2:
                continue
            h2 = list(hand)
            h2.remove(t)
            h2.remove(t)
            nm = [{"type": m.get("type"), "tiles": list(m.get("tiles") or [])} for m in melds]
            nm.append({"type": "peng", "tiles": [t, t, t]})
            try:
                s_after = self._sh(h2, nm, ms)
            except Exception:
                continue

            diff = s_after - s_now
            if diff < 0:
                sc = 6.0 + 10.0 * (-diff)
            elif diff == 0:
                sc = 1.2
                if s_now <= 1:
                    sc += 2.0
            else:
                sc = -6.0 * diff - 1.0

            if sevens and diff >= 0:
                sc -= 6.0
            if ms_left >= 3:
                sc -= 3.0
            elif ms_left > 0:
                sc -= 1.0
            if sc > best_sc:
                best_sc = sc
                best = a

        if best is None or best_sc <= 0.0:
            return None
        return best

    # ------------------------------------------------------------- perception

    def _build_ctx(self, obs: PlayerObservation, visible: Counter | None = None) -> dict:
        if visible is None:
            visible = count_visible_public_tiles(obs)
        rc = obs.rule_context or {}
        dq = rc.get("ding_que") or {}
        shc = rc.get("seat_hand_counts") or {}
        winners = set(rc.get("winners") or [])
        try:
            active = [s for s in get_active_opponents(obs) if s != obs.seat]
        except Exception:
            active = []
        recent = obs.recent_public_actions or []

        mode: dict[int, dict] = {}
        for s in range(4):
            if s == obs.seat:
                continue
            try:
                disc = list(obs.discards.get(s) or [])
            except Exception:
                disc = []
            try:
                ml = list(obs.melds.get(s) or [])
            except Exception:
                ml = []
            m = dq.get(s) if isinstance(dq, dict) else None
            if m not in ("W", "T", "B"):
                m = None
            streak = 0
            for rec in reversed(recent):
                if not isinstance(rec, dict):
                    continue
                if rec.get("seat") != s:
                    continue
                if "tsumogiri" not in rec:
                    continue
                if rec.get("tsumogiri"):
                    streak += 1
                else:
                    break
            cleared = False
            if m is not None and len(disc) >= 2:
                tail = disc[-3:]
                cleared = True
                for x in tail:
                    if _suit_safe(x) == m:
                        cleared = False
                        break
            mode[s] = {
                "disc": disc,
                "melds": ml,
                "missing": m,
                "streak": streak,
                "cleared": cleared,
                "hand_count": shc.get(s) if isinstance(shc, dict) else None,
                "won": s in winners,
            }

        ctx = {"visible": visible, "active": active, "mode": mode, "threat": {}}
        for s in active:
            ctx["threat"][s] = self._threat(ctx, s)
        return ctx

    def _threat(self, ctx: dict, s: int) -> float:
        info = ctx["mode"].get(s)
        if not info or info.get("won"):
            return 0.0
        t = 0.22
        t += 0.55 * min(len(info["melds"]), 4)
        if info["cleared"]:
            t += 0.35
        t += 0.10 * min(info["streak"], 5)
        hc = info["hand_count"]
        if isinstance(hc, int):
            if hc <= 1:
                t += 1.3
            elif hc <= 4:
                t += 0.55
            elif hc <= 7:
                t += 0.28
        if len(info["disc"]) >= 9:
            t += 0.15
        return t

    def _tile_danger(self, ctx: dict, tile: str, info: dict) -> float:
        ts = _suit_safe(tile)
        r = _rank_safe(tile)
        if ts is None or r is None:
            return 0.0
        m = info.get("missing")
        if m is not None and ts == m:
            return 0.0
        disc = info["disc"]
        if tile in disc:
            return 0.02
        vis = ctx["visible"]
        if vis.get(tile, 0) >= 4:
            return 0.0

        d = 1.0
        dset = set(disc)
        if r - 3 >= 1 and ("%d%s" % (r - 3, ts)) in dset:
            d *= 0.62
        if r + 3 <= 9 and ("%d%s" % (r + 3, ts)) in dset:
            d *= 0.62
        for dd in (-1, 1):
            nr = r + dd
            if 1 <= nr <= 9:
                c = vis.get("%d%s" % (nr, ts), 0)
                if c >= 3:
                    d *= 0.78
                elif c == 2:
                    d *= 0.92
        if 3 <= r <= 7:
            d *= 1.12
        elif r == 1 or r == 9:
            d *= 0.85
        return d

    def _danger_total(self, ctx: dict, tile: str) -> float:
        tot = 0.0
        for s in ctx["active"]:
            th = ctx["threat"].get(s, 0.0)
            if th <= 0.0:
                continue
            info = ctx["mode"].get(s)
            if not info:
                continue
            tot += th * self._tile_danger(ctx, tile, info)
        return tot

    def _def_weight(self, obs: PlayerObservation, ctx: dict, sh: int) -> float:
        if not ctx["active"]:
            return 0.0
        maxth = 0.0
        for s in ctx["active"]:
            th = ctx["threat"].get(s, 0.0)
            if th > maxth:
                maxth = th
        if sh <= 0:
            base = 0.9
        elif sh == 1:
            base = 2.6
        else:
            base = 5.0
        base *= max(0.55, min(maxth, 2.0))
        wr = int(obs.wall_remaining or 0)
        if wr <= 0:
            base *= 2.4
        elif wr <= 12:
            base *= 1.6
        elif wr <= 30:
            base *= 1.2
        rc = obs.rule_context or {}
        try:
            ref = int(rc.get("my_refundable_gang_amount", 0) or 0)
        except Exception:
            ref = 0
        if ref > 0 and wr <= 24 and sh >= 1:
            base *= 0.65
        pg = rc.get("pending_gang_discard")
        if isinstance(pg, dict) and pg.get("seat") == obs.seat:
            base *= 2.2
        return base

    # ------------------------------------------------------------------ draw

    def _ukeire(
        self,
        h2: list[str],
        melds: Any,
        ms: Optional[str],
        visible: Counter,
        base_sh: int,
        msig: tuple,
    ) -> float:
        draws: set[str] = set()
        for t in h2:
            s = _suit_safe(t)
            r = _rank_safe(t)
            if s is None or r is None:
                continue
            for d in (-2, -1, 0, 1, 2):
                nr = r + d
                if 1 <= nr <= 9:
                    draws.add("%d%s" % (nr, s))

        tot = 0.0
        c = self._cache()
        for t in draws:
            ts = _suit_safe(t)
            if ts is None:
                continue
            if ms and ts == ms:
                continue
            v = visible.get(t, 0)
            if v >= 4:
                continue
            live = 4 - v
            h3 = h2 + [t]
            key = (tuple(sorted(h3)), msig, ms, 3)
            s3 = c.get(key)
            if s3 is None:
                try:
                    s3 = estimate_shanten(h3, melds, missing_suit=ms)
                except Exception:
                    s3 = base_sh
                c[key] = s3
            if s3 < base_sh:
                tot += live
        return tot

    # --------------------------------------------------------------- discard

    def _decide_discard(self, obs: PlayerObservation, acts: list[Action]):
        hand = list(obs.hand or [])
        ms = self._my_missing(obs)
        melds = self._my_melds(obs)
        visible = count_visible_public_tiles(obs)
        ctx = self._build_ctx(obs, visible)
        wr = int(obs.wall_remaining or 0)

        cands: list[tuple[str, Action]] = []
        seen: set[str] = set()
        for a in acts:
            tl = a.tiles or ()
            if not tl:
                continue
            t = tl[0]
            if t in seen:
                continue
            if t not in hand:
                continue
            seen.add(t)
            cands.append((t, a))
        if not cands:
            return acts[0]

        ms_c = [(t, a) for (t, a) in cands if ms and _suit_safe(t) == ms]
        pool = ms_c if ms_c else cands

        cats = Counter(hand)
        evals: list[tuple[int, float, str, Action, list[str]]] = []
        for t, a in pool:
            h2 = list(hand)
            h2.remove(t)
            try:
                sh = self._sh_direct(h2, melds, ms)
            except Exception:
                continue
            kv = self._keep_value(t, cats)
            evals.append((sh, kv, t, a, h2))
        if not evals:
            return acts[0]

        evals.sort(key=lambda x: (x[0], x[1]))
        best_sh = evals[0][0]

        limit = 4 if best_sh <= 0 else (3 if best_sh == 1 else 2)
        short = [e for e in evals if e[0] == best_sh][:limit]

        msig = self._meld_sig(melds)
        def_w = self._def_weight(obs, ctx, best_sh)

        best_act = None
        best_total = -1e18
        for sh, kv, t, a, h2 in short:
            sc = -1000.0 * sh
            if sh <= 0:
                try:
                    info = evaluate_tenpai_waits(h2, melds, visible, ms)
                except Exception:
                    info = None
                if isinstance(info, dict) and info.get("waits"):
                    live = float(info.get("total_live", 0) or 0)
                    ez = float(info.get("expected_zimo_points", 0.0) or 0.0)
                    ed = float(info.get("expected_dianpao_points", 0.0) or 0.0)
                    sc += min(live, 24.0) * 1.7 + ez * 2.0 + ed * 1.4
                else:
                    sc += 0.5
            else:
                sc += 4.0 * self._ukeire(h2, melds, ms, visible, sh, msig)

            sc -= self._danger_total(ctx, t) * def_w

            if wr <= 0 and sh > 0:
                sc += 0.0

            if sc > best_total:
                best_total = sc
                best_act = a

        if best_act is None:
            return short[0][3]
        return best_act
