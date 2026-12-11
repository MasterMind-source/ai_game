from __future__ import annotations

import random
from collections import Counter
from typing import Any

from majiang.core.types import Action, ActionType, DecisionResult, PlayerObservation
from majiang.players.base import SeatConfig
from majiang.players.scripted import BaseScriptedStrategy

from majiang.core.tiles import SUIT_CODES, sort_tiles, tile_rank, tile_suit
from majiang.core.hand_eval import count_gens, estimate_shanten
from majiang.players.scripted.toolkit import (
    count_visible_public_tiles,
    estimate_sichuan_win_points,
    evaluate_tenpai_waits,
    get_active_opponents,
)

_SUITS = ("W", "T", "B")


# ----------------------------------------------------------------------------
# 低层纯函数工具
# ----------------------------------------------------------------------------
def _safe_suit(t: Any) -> str:
    if not isinstance(t, str) or not t or t == "BACK":
        return ""
    try:
        return tile_suit(t)
    except Exception:
        return ""


def _safe_rank(t: Any) -> int:
    if not isinstance(t, str) or not t or t == "BACK":
        return 0
    try:
        return tile_rank(t)
    except Exception:
        return 0


def _remove(hand: list[str], tiles) -> list[str]:
    out = list(hand)
    for t in tiles:
        try:
            out.remove(t)
        except ValueError:
            pass
    return out


def _atype(act: Any) -> str:
    at = getattr(act, "action_type", None)
    name = getattr(at, "name", None)
    if isinstance(name, str):
        return name.upper()
    return str(at).rsplit(".", 1)[-1].upper()


def _tiles(act: Any) -> tuple:
    t = getattr(act, "tiles", None)
    if not t:
        return ()
    try:
        return tuple(t)
    except TypeError:
        return (t,)


def _meta(act: Any) -> dict:
    m = getattr(act, "metadata", None)
    return m if isinstance(m, dict) else {}


# ----------------------------------------------------------------------------
# 策略主体
# ----------------------------------------------------------------------------
class Strategy(BaseScriptedStrategy):
    strategy_id = "sichuan_custom"

    def __init__(self, config: SeatConfig, seed: int | None = None) -> None:
        super().__init__(config, seed=seed)
        self._rng = random.Random(seed)
        self._round_id: str | None = None
        self._state: dict[str, Any] = {}

    # ------------------------------------------------------------------ 入口
    async def decide(self, observation: PlayerObservation) -> DecisionResult:
        chosen = None
        try:
            chosen = self._choose(observation)
        except Exception:
            chosen = None
        if chosen is None:
            acts = list(getattr(observation, "legal_actions", ()) or ())
            chosen = acts[0] if acts else None
        try:
            return DecisionResult(action=chosen, reasoning_summary=None)
        except TypeError:
            return DecisionResult(action=chosen)

    # -------------------------------------------------------------- 调度主体
    def _choose(self, obs: PlayerObservation):
        rid = getattr(obs, "round_id", None)
        if rid != self._round_id:
            self._round_id = rid
            self._state = {}

        acts = list(getattr(obs, "legal_actions", ()) or ())
        if not acts:
            return None
        if len(acts) == 1:
            return acts[0]

        groups: dict[str, list] = {}
        for a in acts:
            groups.setdefault(_atype(a), []).append(a)

        if "SWAP_THREE" in groups:
            return self._pick_swap(obs, groups["SWAP_THREE"])
        if "DING_QUE" in groups:
            return self._pick_dingque(obs, groups["DING_QUE"])

        hu_declined = False
        if "HU" in groups:
            hu = self._pick_hu(obs, groups["HU"])
            if hu is not None:
                return hu
            hu_declined = True

        gang = self._pick_gang(obs, groups)
        if gang is not None:
            return gang

        if "PENG" in groups:
            peng = self._pick_peng(obs, groups["PENG"])
            if peng is not None:
                return peng

        if hu_declined and "PASS" in groups:
            return groups["PASS"][0]

        if "DISCARD" in groups:
            return self._pick_discard(obs, groups["DISCARD"])

        if "PASS" in groups:
            return groups["PASS"][0]
        return acts[0]

    # ------------------------------------------------------------ 公共访问器
    def _my_missing(self, obs: PlayerObservation) -> str | None:
        rc = getattr(obs, "rule_context", None) or {}
        dq = rc.get("ding_que") or {}
        try:
            q = dq.get(obs.seat)
        except Exception:
            q = None
        return q if q in _SUITS else None

    def _my_melds(self, obs: PlayerObservation) -> list[dict[str, Any]]:
        m = getattr(obs, "melds", None) or {}
        try:
            lst = m.get(obs.seat) or []
        except Exception:
            return []
        return [x for x in lst if isinstance(x, dict)]

    def _visible(self, obs: PlayerObservation) -> Counter:
        try:
            return count_visible_public_tiles(obs)
        except Exception:
            return Counter()

    def _active(self, obs: PlayerObservation) -> list[int]:
        try:
            return list(get_active_opponents(obs))
        except Exception:
            return [s for s in range(4) if s != getattr(obs, "seat", 0)]

    # ------------------------------------------------------------ 小结构打分
    def _pair_count(self, hand) -> int:
        return sum(v // 2 for v in Counter(hand).values())

    def _seq_potential(self, hand) -> int:
        c = Counter(hand)
        n = 0
        for t in c:
            s = _safe_suit(t)
            r = _safe_rank(t)
            if not s or r <= 0 or r >= 9:
                continue
            if f"{r + 1}{s}" in c:
                n += 1
        return n

    def _loose(self, t: str, hand) -> float:
        """牌的“有用度”，越低越适合丢弃。"""
        r = _safe_rank(t)
        s = _safe_suit(t)
        if r == 0 or s == "":
            return 99.0
        same = 0
        n1 = 0
        n2 = 0
        for x in hand:
            if x == t:
                same += 1
            if _safe_suit(x) == s:
                d = abs(_safe_rank(x) - r)
                if d == 1:
                    n1 += 1
                elif d == 2:
                    n2 += 1
        v = (same - 1) * 5.0 + n1 * 2.0 + n2 * 1.0
        if r in (1, 9):
            v -= 0.6
        elif r in (4, 5, 6):
            v += 0.3
        return v

    def _suit_quality(self, hand, s: str) -> float:
        tiles = [t for t in hand if _safe_suit(t) == s]
        if not tiles:
            return 0.0
        c = Counter(tiles)
        q = 0.0
        for n in c.values():
            q += (n - 1) * 2.0
        ranks = sorted(_safe_rank(t) for t in tiles)
        for i in range(len(ranks) - 1):
            d = ranks[i + 1] - ranks[i]
            if d == 1:
                q += 1.0
            elif d == 2:
                q += 0.5
        return q

    # --------------------------------------------------------------- 换三张
    def _pick_swap(self, obs: PlayerObservation, acts: list):
        hand = list(getattr(obs, "hand", ()) or ())
        cnt = Counter(_safe_suit(t) for t in hand)

        avail = [s for s in _SUITS if cnt.get(s, 0) >= 3]
        pref: dict[str, int] = {}
        idx = 0
        for s in sorted(avail, key=lambda x: (cnt.get(x, 0), x)):
            pref[s] = idx
            idx += 1
        for s in _SUITS:
            if s not in pref:
                pref[s] = idx
                idx += 1

        best = None
        best_key = None
        for a in acts:
            ts = _tiles(a)
            if len(ts) != 3:
                continue
            m = _meta(a)
            s0 = _safe_suit(ts[0])
            same = bool(m.get("mode") == "same_suit")
            if not same and s0:
                same = all(_safe_suit(t) == s0 for t in ts)
            cost = 0.0
            for t in ts:
                cost += self._loose(t, hand)
            key = (0 if same else 1, pref.get(s0, 9), cost)
            if best_key is None or key < best_key:
                best_key = key
                best = a
        return best if best is not None else acts[0]

    # ----------------------------------------------------------------- 定缺
    def _pick_dingque(self, obs: PlayerObservation, acts: list):
        hand = list(getattr(obs, "hand", ()) or ())
        cnt = Counter(_safe_suit(t) for t in hand)
        best = None
        best_key = None
        for a in acts:
            m = _meta(a)
            s = m.get("suit")
            if s not in _SUITS:
                ts = _tiles(a)
                s = _safe_suit(ts[0]) if ts else ""
            if s not in _SUITS:
                continue
            key = (cnt.get(s, 0), self._suit_quality(hand, s))
            if best_key is None or key < best_key:
                best_key = key
                best = a
        return best if best is not None else acts[0]

    # ------------------------------------------------------------------- 胡
    def _pick_hu(self, obs: PlayerObservation, hu_acts: list):
        rc = getattr(obs, "rule_context", None) or {}
        seat = getattr(obs, "seat", 0)
        hand = list(getattr(obs, "hand", ()) or ())
        melds = self._my_melds(obs)
        wall = int(getattr(obs, "wall_remaining", 0) or 0)
        k = len(self._active(obs))
        pend = rc.get("pending_gang_discard")
        pend_seat = pend.get("seat") if isinstance(pend, dict) else None

        best = None
        best_score = -1e18
        for a in hu_acts:
            m = _meta(a)
            kind = str(m.get("win_kind") or "zimo")
            ts = _tiles(a)
            full = list(hand)
            if kind != "zimo" and ts:
                full = hand + [ts[0]]
            pts = 1
            fan = 0
            try:
                res = estimate_sichuan_win_points(
                    sort_tiles(full),
                    melds,
                    is_zimo=(kind == "zimo"),
                    gang_shang_hua=(kind == "zimo" and pend_seat == seat),
                    gang_shang_pao=(kind != "zimo" and pend_seat is not None and pend_seat != seat),
                    rob_gang=(kind == "rob_gang"),
                    haidi=(wall <= 0),
                )
                pts = int(res.get("points") or 0)
                fan = int(res.get("total_fan") or 0)
            except Exception:
                pts = 1
                fan = 0

            sc = float(pts) * (max(1, k) if kind == "zimo" else 1.0)
            if kind == "zimo":
                sc += 1000.0
            if pend_seat is not None and pend_seat != seat:
                sc += 40.0
            if wall <= 0:
                sc += 40.0
            if sc > best_score:
                best_score = sc
                best = (a, kind, pts, fan)

        if best is None:
            return None

        a, kind, pts, fan = best
        if kind == "zimo":
            return a
        if pend_seat is not None and pend_seat != seat:
            return a
        if wall <= 8:
            return a
        if k <= 1:
            return a
        if fan >= 1 or pts >= 2:
            return a
        if wall > 38 and k >= 3 and self._should_chase(obs):
            return None
        return a

    def _should_chase(self, obs: PlayerObservation) -> bool:
        hand = list(getattr(obs, "hand", ()) or ())
        melds = self._my_melds(obs)
        q = self._my_missing(obs)
        try:
            sh = estimate_shanten(hand, melds, missing_suit=q)
        except Exception:
            return False
        if sh > 0:
            return False
        try:
            vis = self._visible(obs)
            info = evaluate_tenpai_waits(list(hand), melds, vis, q)
            live = int(info.get("total_live") or 0)
            mdp = float(info.get("max_dianpao_points") or 0.0)
        except Exception:
            return False
        return live >= 5 and mdp >= 4.0

    # ----------------------------------------------------------------- 杠
    def _pick_gang(self, obs: PlayerObservation, groups: dict):
        hand = list(getattr(obs, "hand", ()) or ())
        q = self._my_missing(obs)
        melds = self._my_melds(obs)
        wall = int(getattr(obs, "wall_remaining", 0) or 0)
        best = None
        best_val = -1e18
        for name in ("GANG_AN", "GANG_MING", "GANG_BU"):
            for a in groups.get(name, ()) or ():
                val = self._eval_gang(obs, name, a, hand, melds, q, wall)
                if val is not None and val > best_val:
                    best_val = val
                    best = a
        return best

    def _eval_gang(self, obs, name, a, hand, melds, q, wall):
        ts = _tiles(a)
        if not ts:
            return None
        t = ts[0]
        if _safe_suit(t) == "":
            return None
        if q and _safe_suit(t) == q:
            return None
        try:
            sh_before = estimate_shanten(hand, melds, missing_suit=q)
        except Exception:
            return None
        pairs = self._pair_count(hand)
        k = max(1, len(self._active(obs)))

        if name == "GANG_AN":
            if pairs >= 5:
                return None
            h2 = _remove(hand, [t, t, t, t])
            m2 = list(melds) + [{"type": "gang_an", "tiles": [t, t, t, t]}]
            try:
                sh_after = estimate_shanten(h2, m2, missing_suit=q)
            except Exception:
                return None
            if sh_after > sh_before:
                return None
            return 100.0 + 3.0 * k - 6.0 * sh_after

        if name == "GANG_MING":
            if pairs >= 5:
                return None
            h2 = _remove(hand, [t, t, t])
            m2 = list(melds) + [{"type": "gang_ming", "tiles": [t, t, t, t]}]
            try:
                sh_after = estimate_shanten(h2, m2, missing_suit=q)
            except Exception:
                return None
            if sh_after > sh_before:
                return None
            return 60.0 - 6.0 * sh_after

        if name == "GANG_BU":
            if wall <= 4:
                return None
            if sh_before > 1 and wall <= 18:
                return None
            d = self._tile_danger(obs, t)
            if d > 1.7 and wall <= 26:
                return None
            if wall <= 12 and d > 1.1:
                return None
            return 45.0 - 12.0 * d

        return None

    # ----------------------------------------------------------------- 碰
    def _pick_peng(self, obs: PlayerObservation, acts: list):
        hand = list(getattr(obs, "hand", ()) or ())
        q = self._my_missing(obs)
        melds = self._my_melds(obs)
        wall = int(getattr(obs, "wall_remaining", 0) or 0)
        k = len(self._active(obs))
        try:
            sh_before = estimate_shanten(hand, melds, missing_suit=q)
        except Exception:
            return None

        best = None
        best_val = -1e18
        for a in acts:
            ts = _tiles(a)
            if not ts:
                continue
            t = ts[0]
            if q and _safe_suit(t) == q:
                continue
            h2 = _remove(hand, [t, t])
            m2 = list(melds) + [{"type": "peng", "tiles": [t, t, t]}]
            try:
                sh_after = estimate_shanten(h2, m2, missing_suit=q)
            except Exception:
                continue

            gain = sh_before - sh_after
            accept = False
            if gain > 0:
                accept = True
            elif gain == 0:
                pairs = self._pair_count(h2)
                seqs = self._seq_potential(h2)
                if pairs >= 2 and seqs <= 2:
                    accept = True
                elif wall <= 26:
                    accept = True
                elif k <= 1:
                    accept = True
            if not accept:
                continue

            val = gain * 100.0 - 6.0 * sh_after
            if pairs := self._pair_count(h2):
                val += 4.0 * min(pairs, 4)
            if best is None or val > best_val:
                best_val = val
                best = a
        return best

    # ------------------------------------------------------------- 对手危险度
    def _opp_pressure(self, obs: PlayerObservation) -> dict[int, float]:
        rc = getattr(obs, "rule_context", None) or {}
        dq = rc.get("ding_que") or {}
        wall = int(getattr(obs, "wall_remaining", 0) or 0)
        discards = getattr(obs, "discards", None) or {}
        melds_all = getattr(obs, "melds", None) or {}
        opps = self._active(obs)

        streak: dict[int, int] = {}
        recent = getattr(obs, "recent_public_actions", None) or ()
        try:
            recs = list(recent)
        except Exception:
            recs = []
        for rec in reversed(recs):
            if not isinstance(rec, dict):
                break
            tag = str(rec.get("action") or rec.get("action_type") or rec.get("type") or "").lower()
            if "discard" not in tag:
                break
            if not rec.get("tsumogiri"):
                break
            s = rec.get("seat")
            if s is None:
                break
            streak[s] = streak.get(s, 0) + 1

        out: dict[int, float] = {}
        for o in opps:
            try:
                om = melds_all.get(o) or ()
            except Exception:
                om = ()
            try:
                od = discards.get(o) or ()
            except Exception:
                od = ()
            qo = dq.get(o)
            ndisc = 0
            for x in od:
                if _safe_suit(x) != qo:
                    ndisc += 1
            p = 0.08 + 0.10 * min(len(om), 3) + min(0.022 * ndisc, 0.26)
            p += min(0.04 * streak.get(o, 0), 0.16)
            if len(om) >= 3:
                p += 0.12
            if wall <= 24:
                p += 0.12
            if wall <= 10:
                p += 0.12
            if wall <= 0:
                p += 0.10
            out[o] = min(p, 0.80)
        return out

    def _tile_danger(self, obs: PlayerObservation, t: str, vis=None, pressure=None) -> float:
        if not isinstance(t, str) or t == "BACK":
            return 0.0
        rc = getattr(obs, "rule_context", None) or {}
        dq = rc.get("ding_que") or {}
        seat = getattr(obs, "seat", 0)
        suit = _safe_suit(t)
        rank = _safe_rank(t)
        if not suit or rank <= 0:
            return 0.0

        if vis is None:
            vis = self._visible(obs)
        if pressure is None:
            pressure = self._opp_pressure(obs)

        vc = int(vis.get(t, 0))
        if vc >= 4:
            return 0.0
        if vc >= 3:
            base = 0.16
        elif vc == 2:
            base = 0.55
        elif vc == 1:
            base = 0.85
        else:
            base = 1.0

        discards = getattr(obs, "discards", None) or {}
        total = 0.0
        for o, p in pressure.items():
            if o == seat:
                continue
            if dq.get(o) == suit:
                continue
            try:
                od = discards.get(o) or ()
            except Exception:
                od = ()
            if t in od:
                total += 0.10
                continue
            if rank in (4, 5, 6):
                f = 1.15
            elif rank in (3, 7):
                f = 1.05
            elif rank in (2, 8):
                f = 0.95
            else:
                f = 0.85
            if rank - 3 >= 1 and f"{rank - 3}{suit}" in od:
                f *= 0.85
            if rank + 3 <= 9 and f"{rank + 3}{suit}" in od:
                f *= 0.85
            total += p * base * f
        return total

    def _danger_weight(self, sh: int, k: int, wall: int, is_pending: bool) -> float:
        if sh <= 0:
            w = 26.0
        elif sh == 1:
            w = 55.0
        elif sh == 2:
            w = 85.0
        else:
            w = 110.0
        if is_pending:
            w *= 2.2
        if wall <= 8:
            w *= 1.6
        elif wall <= 20:
            w *= 1.25
        if k <= 1:
            w *= 0.6
        return w

    # ------------------------------------------------------------- 进张/价值
    def _ukeire(self, hand, visible, q) -> float:
        cnt = Counter(hand)
        cands = set()
        for t in cnt:
            s = _safe_suit(t)
            r = _safe_rank(t)
            if not s or r <= 0:
                continue
            for d in (-2, -1, 1, 2):
                nr = r + d
                if 1 <= nr <= 9:
                    cands.add(f"{nr}{s}")
        total = 0.0
        for c in cands:
            if q and _safe_suit(c) == q:
                continue
            live = 4 - int(visible.get(c, 0))
            if live <= 0:
                continue
            total += live * (1.0 if c in cnt else 0.8)
        return total

    def _value_bonus(self, hand, melds, q) -> float:
        b = 0.0
        c = Counter(_safe_suit(t) for t in hand)
        for s in _SUITS:
            if s == q:
                continue
            n = c.get(s, 0)
            if n >= 11:
                b += 200.0
            elif n >= 9:
                b += 110.0
            elif n >= 7:
                b += 45.0
        pairs = self._pair_count(hand)
        if pairs >= 5:
            b += 60.0 * (pairs - 4)
        if pairs >= 6:
            b += 120.0
        try:
            b += 25.0 * count_gens(hand, melds)
        except Exception:
            pass
        return b

    def _attack_score(self, obs, h2, melds, q, sh, visible, k, wall) -> float:
        if sh <= 0:
            try:
                info = evaluate_tenpai_waits(list(h2), melds, visible, q)
            except Exception:
                info = {}
            waits = info.get("waits") or []
            live = float(info.get("total_live") or 0.0)
            edp = float(info.get("expected_dianpao_points") or 0.0)
            ezp = float(info.get("expected_zimo_points") or 0.0)
            mdp = float(info.get("max_dianpao_points") or 0.0)
            if not waits:
                live = 0.0
            if live <= 0.5:
                return 1900.0 + mdp * 0.20
            ev = (edp + 0.55 * ezp * max(1, k)) * (live ** 0.55)
            return 3000.0 + ev * 2.0 + mdp * 0.35 + min(live, 8.0) * 6.0

        uke = self._ukeire(h2, visible, q)
        vb = self._value_bonus(h2, melds, q)
        if sh == 1:
            return 2000.0 + uke * 4.0 + vb * 0.5
        if sh == 2:
            return 1000.0 + uke * 3.0 + vb * 0.5
        return max(0.0, float(4 - sh)) * 100.0 + uke * 2.0

    # ----------------------------------------------------------------- 出牌
    def _pick_discard(self, obs: PlayerObservation, acts: list):
        hand = list(getattr(obs, "hand", ()) or ())
        q = self._my_missing(obs)
        melds = self._my_melds(obs)
        visible = self._visible(obs)
        pressure = self._opp_pressure(obs)
        wall = int(getattr(obs, "wall_remaining", 0) or 0)
        k = len(self._active(obs))
        rc = getattr(obs, "rule_context", None) or {}
        pend = rc.get("pending_gang_discard")
        is_pending = isinstance(pend, dict) and pend.get("seat") == getattr(obs, "seat", -1)

        cand: dict[str, Any] = {}
        for a in acts:
            ts = _tiles(a)
            if not ts:
                continue
            t = ts[0]
            if not isinstance(t, str) or t == "BACK":
                continue
            if t not in cand:
                cand[t] = a
        if not cand:
            return acts[0]

        # 强制先打缺门牌
        if q:
            forced = [t for t in cand if _safe_suit(t) == q]
            if forced:
                best_t = forced[0]
                best_v = 1e18
                for t in forced:
                    d = self._tile_danger(obs, t, visible, pressure)
                    v = d * 10.0 - self._loose(t, hand) * 0.05
                    if v < best_v:
                        best_v = v
                        best_t = t
                return cand[best_t]

        tiles = list(cand.keys())
        if len(tiles) > 10:
            tiles = sorted(tiles, key=lambda t: self._loose(t, hand))[:10]

        best_a = None
        best_score = -1e18
        for t in tiles:
            h2 = _remove(hand, [t])
            try:
                sh = estimate_shanten(h2, melds, missing_suit=q)
            except Exception:
                sh = 3
            score = self._attack_score(obs, h2, melds, q, sh, visible, k, wall)
            danger = self._tile_danger(obs, t, visible, pressure)
            w = self._danger_weight(sh, k, wall, is_pending)
            score -= danger * w
            score += self._rng.random() * 0.01
            if score > best_score:
                best_score = score
                best_a = cand[t]
        return best_a if best_a is not None else acts[0]
