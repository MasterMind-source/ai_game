from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy
from majiang.core.tiles import SUIT_CODES, tile_suit, tile_rank
from majiang.core.hand_eval import estimate_shanten
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    get_active_opponents,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
)


class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    # ------------------------------------------------------------------
    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}
        self._vis: Counter = Counter()
        self._act_opps: list[int] = []

    # ------------------------------ entry ------------------------------
    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        obs = observation
        if obs.round_id != self._round_id:
            self._round_id = obs.round_id
            self._state = {}

        acts = obs.legal_actions
        if not acts:
            return DecisionResult(action=None, reasoning_summary=None)
        if len(acts) == 1:
            return DecisionResult(action=acts[0], reasoning_summary=None)

        self._prepare(obs)

        by: dict[str, list[Any]] = {}
        for a in acts:
            k = self._atype(a)
            g = by.get(k)
            if g is None:
                by[k] = [a]
            else:
                g.append(a)

        pass_acts = by.get("PASS")
        try:
            g = by.get("SWAP_THREE")
            if g:
                return self._out(self._decide_swap(obs, g))
            g = by.get("DING_QUE")
            if g:
                return self._out(self._decide_dingque(obs, g))
            g = by.get("HU")
            if g:
                a = self._decide_hu(obs, g, pass_acts)
                if a is not None:
                    return self._out(a)
            g = by.get("GANG_AN")
            if g:
                a = self._decide_gang_an(obs, g)
                if a is not None:
                    return self._out(a)
            g = by.get("GANG_BU")
            if g:
                a = self._decide_gang_bu(obs, g)
                if a is not None:
                    return self._out(a)
            g = by.get("GANG_MING")
            if g:
                a = self._decide_gang_ming(obs, g)
                if a is not None:
                    return self._out(a)
            g = by.get("PENG")
            if g:
                a = self._decide_peng(obs, g)
                if a is not None:
                    return self._out(a)
            g = by.get("DISCARD")
            if g:
                return self._out(self._decide_discard(obs, g))
            if pass_acts:
                return self._out(pass_acts[0])
        except Exception:
            pass
        return DecisionResult(action=acts[0], reasoning_summary=None)

    # ---------------------------- plumbing ----------------------------
    @staticmethod
    def _out(a: Any) -> DecisionResult:
        return DecisionResult(action=a, reasoning_summary=None)

    @staticmethod
    def _atype(a: Any) -> str:
        at = getattr(a, "action_type", None)
        n = getattr(at, "name", None)
        if isinstance(n, str):
            return n.upper()
        s = str(at)
        i = s.rfind(".")
        return (s[i + 1:] if i >= 0 else s).upper()

    @staticmethod
    def _suit(t: str) -> str | None:
        try:
            return tile_suit(t)
        except Exception:
            return None

    @staticmethod
    def _rank(t: str) -> int:
        try:
            return tile_rank(t)
        except Exception:
            return 5

    def _missing(self, obs: PlayerObservation) -> str | None:
        rc = obs.rule_context or {}
        dq = rc.get("ding_que") or {}
        m = dq.get(obs.seat)
        if m in ("W", "T", "B"):
            return m
        return None

    def _my_melds(self, obs: PlayerObservation) -> list[dict[str, Any]]:
        ms = (obs.melds or {}).get(obs.seat) or []
        out: list[dict[str, Any]] = []
        for m in ms:
            try:
                out.append(dict(m))
            except Exception:
                continue
        return out

    def _prepare(self, obs: PlayerObservation) -> None:
        try:
            self._vis = count_visible_public_tiles(obs)
        except Exception:
            c: Counter = Counter()
            for t in (obs.hand or []):
                if t != "BACK":
                    c[t] += 1
            for dl in (obs.discards or {}).values():
                for t in (dl or []):
                    if t != "BACK":
                        c[t] += 1
            for ms in (obs.melds or {}).values():
                for m in (ms or []):
                    for t in (m.get("tiles") or []):
                        if t != "BACK":
                            c[t] += 1
            self._vis = c

        opps: list[int] = []
        try:
            a = get_active_opponents(obs)
            if a:
                opps = list(a)
        except Exception:
            opps = []
        if not opps:
            w = set((obs.rule_context or {}).get("winners") or [])
            opps = [s for s in range(4) if s != obs.seat and s not in w]
        self._act_opps = opps
        self._state.pop("risk", None)

    def _shanten(self, hand: list[str], melds: list[dict[str, Any]], missing: str | None) -> int:
        try:
            return int(
                estimate_shanten(
                    hand,
                    melds,
                    missing_suit=missing,
                    allow_seven_pairs=True,
                    allow_dragon_seven_pairs=True,
                )
            )
        except Exception:
            return 8

    def _tenpai_eval(self, h: list[str], melds: list[dict[str, Any]], missing: str | None):
        try:
            return evaluate_tenpai_waits(h, melds, self._vis, missing)
        except Exception:
            return None

    def _tile_conn(self, t: str, cnt: Counter) -> float:
        s = self._suit(t)
        if s is None:
            return -1e6
        r = self._rank(t)
        v = (cnt.get(t, 0) - 1) * 2.6
        for d in (1, 2):
            for rr in (r - d, r + d):
                if 1 <= rr <= 9 and cnt.get(f"{rr}{s}", 0) > 0:
                    v += 3.0 - d
        if r in (1, 9):
            v -= 0.3
        elif r in (4, 5, 6):
            v += 0.25
        return v

    def _drop_worst(self, h: list[str], missing: str | None) -> list[str]:
        cnt = Counter(h)
        best_t = None
        best_v = 1e18
        for t in cnt:
            if missing and self._suit(t) == missing:
                v = -1e6
            else:
                v = self._tile_conn(t, cnt)
            if v < best_v:
                best_v = v
                best_t = t
        hh = list(h)
        if best_t is not None:
            try:
                hh.remove(best_t)
            except ValueError:
                pass
        return hh

    # --------------------------- 换三张 --------------------------------
    def _decide_swap(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        if len(acts) == 1:
            return acts[0]
        hand = list(obs.hand or [])
        cnt = Counter(hand)
        sc_counts = {"W": 0, "T": 0, "B": 0}
        for t, n in cnt.items():
            s = self._suit(t)
            if s in sc_counts:
                sc_counts[s] += n
        val: dict[str, float] = {}
        for t in cnt:
            val[t] = self._tile_conn(t, cnt)

        suit_value: dict[str, float] = {"W": 0.0, "T": 0.0, "B": 0.0}
        for s in SUIT_CODES:
            sv = 0.0
            for t in cnt:
                if self._suit(t) == s:
                    sv += val[t]
            suit_value[s] = sv + sc_counts.get(s, 0) * 3.2

        best = None
        best_sc = -1e18
        for a in acts:
            ts = list(getattr(a, "tiles", ()) or ())
            if len(ts) != 3:
                continue
            try:
                suits = {self._suit(t) for t in ts}
            except Exception:
                continue
            sc = 0.0
            for t in ts:
                sc -= val.get(t, 0.0)
            if len(suits) == 1:
                s = next(iter(suits))
                sc -= suit_value.get(s, 0.0) * 1.1
                if sc_counts.get(s, 0) - 3 <= 0:
                    sc += 6.0
            else:
                sc -= 4.0
            sc += self._rng.random() * 0.02
            if sc > best_sc:
                best_sc = sc
                best = a
        return best if best is not None else acts[0]

    # ---------------------------- 定缺 --------------------------------
    def _decide_dingque(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        if len(acts) == 1:
            return acts[0]
        hand = list(obs.hand or [])
        cnt = Counter(hand)
        score: dict[str, float] = {}
        for s in SUIT_CODES:
            c = 0
            sv = 0.0
            for t, n in cnt.items():
                if self._suit(t) != s:
                    continue
                c += n
                r = self._rank(t)
                sv += (n - 1) * 2.2
                for d in (1, 2):
                    for rr in (r - d, r + d):
                        if 1 <= rr <= 9 and f"{rr}{s}" in cnt:
                            sv += (3.0 - d)
            score[s] = c * 100.0 + sv

        best = None
        best_sc = 1e18
        for a in acts:
            md = getattr(a, "metadata", None) or {}
            s = md.get("suit")
            if s is None:
                ts = list(getattr(a, "tiles", ()) or ())
                s = self._suit(ts[0]) if ts else None
            v = score.get(s, 1e9)
            if v < best_sc:
                best_sc = v
                best = a
        return best if best is not None else acts[0]

    # ------------------------------ 胡 ---------------------------------
    def _win_points(self, obs: PlayerObservation, a: Any) -> float:
        md = getattr(a, "metadata", None) or {}
        kind = md.get("win_kind", "dianpao")
        hand = list(obs.hand or [])
        melds = self._my_melds(obs)
        rc = obs.rule_context or {}
        ts = list(getattr(a, "tiles", ()) or ())
        if kind != "zimo":
            if ts and ts[0] != "BACK":
                hand = hand + [ts[0]]
        pg = rc.get("pending_gang_discard")
        gsp = bool(pg) and kind == "dianpao"
        gsh = bool(pg) and kind == "zimo" and pg.get("seat") == obs.seat
        try:
            r = estimate_sichuan_win_points(
                hand,
                melds,
                is_zimo=(kind == "zimo"),
                gang_shang_hua=gsh,
                gang_shang_pao=gsp,
                rob_gang=(kind == "rob_gang"),
                haidi=(obs.wall_remaining <= 0),
            )
            return float(r.get("points", 1) or 1)
        except Exception:
            return 1.0

    def _decline_hu(self, obs: PlayerObservation, act: Any, pts: float) -> bool:
        if pts >= 4.0:
            return False
        md = getattr(act, "metadata", None) or {}
        if md.get("win_kind") != "dianpao":
            return False
        if obs.wall_remaining <= 50:
            return False
        k = len(self._act_opps)
        if k < 3:
            return False
        cnt = Counter(t for t in (obs.hand or []) if t != "BACK")
        suits = set()
        pairs = 0
        gens = 0
        for t, n in cnt.items():
            suits.add(self._suit(t))
            if n >= 2:
                pairs += 1
            if n >= 4:
                gens += 1
        pot = 0
        if len(suits) <= 1:
            pot += 3
        if pairs >= 4:
            pot += 2
        pot += gens
        if pot < 4:
            return False
        return True

    def _decide_hu(self, obs: PlayerObservation, hu_acts: list[Any], pass_acts: list[Any] | None) -> Any:
        best = None
        best_pts = -1.0
        for a in hu_acts:
            p = self._win_points(obs, a)
            if p > best_pts:
                best_pts = p
                best = a
        if best is None:
            return hu_acts[0]
        try:
            if pass_acts and self._decline_hu(obs, best, best_pts):
                return pass_acts[0]
        except Exception:
            pass
        return best

    # ------------------------------ 杠 ---------------------------------
    def _decide_gang_an(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand or [])
        melds = self._my_melds(obs)
        missing = self._missing(obs)
        sh0 = self._shanten(hand, melds, missing)
        best = None
        best_score = -1e18
        for a in acts:
            ts = list(getattr(a, "tiles", ()) or ())
            if not ts:
                continue
            t = ts[0]
            if t == "BACK":
                continue
            if missing and self._suit(t) == missing:
                continue
            h2 = list(hand)
            n = 0
            for _ in range(4):
                if t in h2:
                    h2.remove(t)
                    n += 1
            if n < 4:
                continue
            nm = melds + [{"type": "gang_an", "tiles": [t, t, t, t]}]
            s = self._shanten(h2, nm, missing)
            if s > sh0:
                continue
            score = (sh0 - s) * 10.0 + 3.0 + self._rng.random() * 0.05
            if score > best_score:
                best_score = score
                best = a
        return best

    def _decide_gang_ming(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand or [])
        melds = self._my_melds(obs)
        missing = self._missing(obs)
        sh0 = self._shanten(hand, melds, missing)
        for a in acts:
            ts = list(getattr(a, "tiles", ()) or ())
            if not ts:
                continue
            t = ts[0]
            if t == "BACK":
                continue
            if missing and self._suit(t) == missing:
                continue
            h2 = list(hand)
            n = 0
            for _ in range(3):
                if t in h2:
                    h2.remove(t)
                    n += 1
            if n < 3:
                continue
            nm = melds + [{"type": "gang_ming", "tiles": [t, t, t, t]}]
            s = self._shanten(h2, nm, missing)
            if s <= sh0:
                return a
        return None

    def _meld_gang_bu(self, melds: list[dict[str, Any]], t: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        done = False
        for m in melds:
            ts = m.get("tiles") or []
            if (not done) and len(ts) == 3 and ts and ts[0] == t:
                nm = dict(m)
                nm["type"] = "gang_bu"
                nm["tiles"] = [t, t, t, t]
                out.append(nm)
                done = True
            else:
                out.append(dict(m))
        if not done:
            out.append({"type": "gang_bu", "tiles": [t, t, t, t]})
        return out

    def _rob_risk(self, obs: PlayerObservation, t: str) -> float:
        rc = obs.rule_context or {}
        dq = rc.get("ding_que") or {}
        s = self._suit(t)
        risk = self._state.get("risk") or {}
        r = 0.0
        for o in self._act_opps:
            if dq.get(o) == s:
                continue
            dl = (obs.discards or {}).get(o) or []
            if t in dl:
                continue
            r += float(risk.get(o, 0.2)) * 0.28
        return r

    def _decide_gang_bu(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        w = obs.wall_remaining
        if w <= 6:
            return None
        missing = self._missing(obs)
        for a in acts:
            ts = list(getattr(a, "tiles", ()) or ())
            if not ts:
                continue
            t = ts[0]
            if t == "BACK":
                continue
            if missing and self._suit(t) == missing:
                continue
            if w <= 14:
                rr = self._rob_risk(obs, t)
                if rr > 0.33:
                    continue
            return a
        return None

    # ------------------------------ 碰 ---------------------------------
    def _decide_peng(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand or [])
        melds = self._my_melds(obs)
        missing = self._missing(obs)
        sh0 = self._shanten(hand, melds, missing)
        for a in acts:
            ts = list(getattr(a, "tiles", ()) or ())
            if not ts:
                continue
            t = ts[0]
            if t == "BACK":
                continue
            if missing and self._suit(t) == missing:
                continue
            h2 = list(hand)
            n = 0
            for _ in range(2):
                if t in h2:
                    h2.remove(t)
                    n += 1
            if n < 2:
                continue
            nm = melds + [{"type": "peng", "tiles": [t, t, t]}]
            h3 = self._drop_worst(h2, missing)
            s = self._shanten(h3, nm, missing)
            if s > sh0:
                continue
            if s < sh0:
                return a
            cntc = Counter(h3)
            pairs = sum(1 for _, v in cntc.items() if v >= 2)
            gens = 0
            for _, v in cntc.items():
                if v >= 4:
                    gens += 1
            for m in nm:
                mts = [x for x in (m.get("tiles") or []) if x != "BACK"]
                if len(mts) >= 4:
                    gens += 1
            if pairs >= 2 or gens >= 1:
                return a
        return None

    # ----------------------------- 出牌 --------------------------------
    def _shape_score(self, h: list[str], missing: str | None) -> float:
        cnt = Counter(h)
        s = 0.0
        for t in cnt:
            if missing and self._suit(t) == missing:
                s -= 6.0 * cnt[t]
                continue
            s += self._tile_conn(t, cnt) * 0.6
        return s

    def _fan_bonus(self, h: list[str], melds: list[dict[str, Any]], missing: str | None) -> float:
        cnt = Counter(h)
        suits = set()
        pairs = 0
        gens = 0
        for t, n in cnt.items():
            su = self._suit(t)
            if missing and su == missing:
                continue
            suits.add(su)
            if n >= 2:
                pairs += 1
            if n >= 4:
                gens += 1
        for m in melds:
            mts = [x for x in (m.get("tiles") or []) if x != "BACK"]
            if len(mts) >= 4:
                gens += 1
            for t in mts:
                su = self._suit(t)
                if missing and su == missing:
                    continue
                suits.add(su)
        b = 0.0
        if len(suits) == 1:
            b += 4.0
        elif len(suits) == 2:
            b += 0.5
        if pairs >= 4:
            b += 2.5
        elif pairs >= 3:
            b += 1.0
        b += gens * 1.5
        return b

    def _ukeire(self, h: list[str], melds: list[dict[str, Any]], missing: str | None,
                base_sh: int, budget: list[int], cap: int = 4) -> float:
        if budget[0] <= 0:
            return 0.0
        vis = self._vis
        ds = set()
        for t in Counter(h):
            s = self._suit(t)
            if s is None:
                continue
            if missing and s == missing:
                continue
            r = self._rank(t)
            for d in (-2, -1, 0, 1, 2):
                rr = r + d
                if 1 <= rr <= 9:
                    ds.add(f"{rr}{s}")
        total = 0.0
        calls = 0
        for t in sorted(ds):
            if calls >= cap or budget[0] <= 0:
                break
            live = 4 - vis.get(t, 0)
            if live <= 0:
                continue
            budget[0] -= 1
            calls += 1
            if self._shanten(h + [t], melds, missing) < base_sh:
                total += float(live)
        return total

    def _aggr(self, obs: PlayerObservation, sh: int, k: int) -> float:
        a = 0.55
        if sh <= 0:
            a += 0.30
        elif sh == 1:
            a += 0.18
        elif sh == 2:
            a -= 0.08
        else:
            a -= 0.28
        w = obs.wall_remaining
        if w <= 8:
            a -= 0.42
        elif w <= 18:
            a -= 0.22
        elif w >= 50:
            a += 0.05
        rc = obs.rule_context or {}
        pg = rc.get("pending_gang_discard")
        if pg and pg.get("seat") == obs.seat:
            a -= 0.30
        if k <= 1:
            a -= 0.10
        return min(0.95, max(0.05, a))

    def _risk_table(self, obs: PlayerObservation) -> dict[int, float]:
        risk = self._state.get("risk")
        if risk is not None:
            return risk
        rc = obs.rule_context or {}
        counts = rc.get("seat_hand_counts") or {}
        risk = {}
        for o in self._act_opps:
            p = 0.10
            ms = (obs.melds or {}).get(o) or []
            p += 0.07 * len(ms)
            hc = counts.get(o)
            if isinstance(hc, int):
                if hc <= 2:
                    p += 0.25
                elif hc <= 4:
                    p += 0.12
            st = 0
            for a in reversed(obs.recent_public_actions or []):
                if a.get("seat") != o:
                    continue
                if a.get("tsumogiri") is True:
                    st += 1
                    if st >= 3:
                        break
                else:
                    break
            p += 0.04 * st
            risk[o] = min(0.85, max(0.04, p))
        self._state["risk"] = risk
        return risk

    def _danger(self, tile: str, obs: PlayerObservation, vis: Counter, active: list[int]) -> float:
        s = self._suit(tile)
        if s is None:
            return 0.0
        r = self._rank(tile)
        rc = obs.rule_context or {}
        dq = rc.get("ding_que") or {}
        risk = self._risk_table(obs)
        v = vis.get(tile, 0)
        wall = obs.wall_remaining
        d = 0.0
        for o in active:
            if dq.get(o) == s:
                continue
            dl = (obs.discards or {}).get(o) or []
            if tile in dl:
                continue
            p = risk.get(o, 0.2)
            b = 1.0
            if v >= 3:
                b *= 0.30
            elif v == 2:
                b *= 0.65
            elif v == 1:
                b *= 0.90
            if r in (4, 5):
                b *= 1.35
            elif r in (3, 6):
                b *= 1.15
            elif r in (1, 9):
                b *= 0.75
            if wall <= 20:
                b *= 1.15
            d += p * b
        return d

    def _decide_discard(self, obs: PlayerObservation, acts: list[Any]) -> Any:
        hand = list(obs.hand or [])
        melds = self._my_melds(obs)
        missing = self._missing(obs)
        vis = self._vis
        active = self._act_opps
        k = max(1, len(active))

        cands: list[tuple[str, Any]] = []
        seen = set()
        for a in acts:
            ts = list(getattr(a, "tiles", ()) or ())
            if not ts:
                continue
            t = ts[0]
            if t == "BACK" or t in seen:
                continue
            seen.add(t)
            cands.append((t, a))
        if not cands:
            return acts[0]

        if missing:
            forced = [(t, a) for (t, a) in cands if self._suit(t) == missing]
            if forced:
                best_a = forced[0][1]
                bv = -1e18
                for t, a in forced:
                    v = float(vis.get(t, 0))
                    r = self._rank(t)
                    if r in (1, 9):
                        v += 0.6
                    v -= self._danger(t, obs, vis, active) * 0.8
                    if v > bv:
                        bv = v
                        best_a = a
                return best_a

        infos: list[dict[str, Any]] = []
        for t, a in cands:
            h2 = list(hand)
            try:
                h2.remove(t)
            except ValueError:
                continue
            infos.append({"t": t, "a": a, "h": h2, "sh": self._shanten(h2, melds, missing)})
        if not infos:
            return acts[0]

        infos.sort(key=lambda x: x["sh"])
        best_sh = infos[0]["sh"]
        aggr = self._aggr(obs, best_sh, k)
        shw = 55.0 + 55.0 * aggr
        dw = 1.5 + 24.0 * (1.0 - aggr)
        limit = best_sh + (1 if aggr < 0.45 else 0)
        budget = [14]
        ev_calls = [2]

        best_a = infos[0]["a"]
        best_sc = -1e18
        for info in infos:
            if info["sh"] > limit:
                break
            t = info["t"]
            h2 = info["h"]
            sh = info["sh"]
            sc = -sh * shw
            if sh == 0:
                ev = None
                if ev_calls[0] > 0:
                    ev_calls[0] -= 1
                    ev = self._tenpai_eval(h2, melds, missing)
                if ev:
                    live = ev.get("total_live", 0) or 0
                    edp = ev.get("expected_dianpao_points", 0.0) or 0.0
                    ezp = ev.get("expected_zimo_points", 0.0) or 0.0
                    mdp = ev.get("max_dianpao_points", 0) or 0
                    sc += float(live) * 2.0 + (float(edp) + float(ezp)) * 0.6 + float(mdp) * 0.15
                else:
                    sc += self._ukeire(h2, melds, missing, sh, budget, cap=5) * 1.6
            elif sh == 1:
                sc += self._ukeire(h2, melds, missing, sh, budget, cap=4) * 1.5
            else:
                sc += self._shape_score(h2, missing) * 0.5
            sc += self._fan_bonus(h2, melds, missing) * 1.5
            sc -= self._danger(t, obs, vis, active) * dw
            sc += self._rng.random() * 0.05
            if sc > best_sc:
                best_sc = sc
                best_a = info["a"]
        return best_a
